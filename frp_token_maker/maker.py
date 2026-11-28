"""The token maker: uploads, stock frames and the face → token pipeline.

Shared by the REST API and the MCP tools. Uploads live in memory with a TTL
(fine for one replica); the built-in ``sample`` upload never expires.
"""

import base64
import binascii
import json
import logging
import threading
import time
import uuid
from collections import OrderedDict
from dataclasses import dataclass, field

import numpy as np
from PIL import Image

from . import models
from .config import Settings
from .faces import FaceDetector
from .tokens import (
    Box,
    InvalidFrameError,
    InvalidImageError,
    PreparedFrame,
    center_crop_box,
    compose_token,
    face_crop_box,
    has_alpha,
    open_image,
    png_bytes,
    prepare_frame,
)

logger = logging.getLogger(__name__)


class NotFoundError(LookupError):
    """No such upload or frame."""


@dataclass
class _Upload:
    data: bytes
    width: int
    height: int
    has_alpha: bool
    expires_at: float  # 0: never
    frame: PreparedFrame | None = None  # analysed lazily
    frame_error: str = ""


@dataclass(frozen=True)
class StockFrame:
    info: dict
    frame: PreparedFrame
    png: bytes


@dataclass
class TokenOptions:
    fit: str = "face_to_frame"
    no_face: str = "skip"
    max_faces: int = 10
    size: int = 0
    margin: float = 0.35
    score_threshold: float = 0.7
    nms_threshold: float = 0.3


@dataclass
class TokenResult:
    image_width: int
    image_height: int
    faces_detected: int
    tokens: list[tuple[models.TokenInfo, bytes]] = field(default_factory=list)


def _box(b: Box) -> models.Box:
    return models.Box(x=b.x, y=b.y, width=b.width, height=b.height)


def decode_base64(data: str, what: str) -> bytes:
    if "," in data[:100] and data.startswith("data:"):
        data = data.split(",", 1)[1]  # tolerate data: URLs
    try:
        return base64.b64decode(data, validate=True)
    except (binascii.Error, ValueError):
        raise InvalidImageError(f"{what} is not valid base64.") from None


class TokenMaker:
    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self.detector = FaceDetector(
            settings.model_path, settings.detect_max_side
        )
        self._uploads: OrderedDict[str, _Upload] = OrderedDict()
        self._lock = threading.Lock()
        self.frames = self._load_stock_frames()
        self._add_upload(
            settings.sample_image.read_bytes(),
            upload_id=models.SAMPLE_UPLOAD_ID,
            ttl=0,
        )

    # ── stock frames ──────────────────────────────────────────────────────

    def _load_stock_frames(self) -> dict[str, StockFrame]:
        frames_dir = self.settings.frames_dir
        manifest = json.loads((frames_dir / "manifest.json").read_text())
        frames = {}
        for info in manifest["frames"]:
            data = (frames_dir / info["file"]).read_bytes()
            img = open_image(data, self.settings.max_image_pixels)
            frames[info["id"]] = StockFrame(
                info=info, frame=prepare_frame(img), png=data
            )
        logger.info("Loaded %d stock frames", len(frames))
        return frames

    def stock_frame(self, frame_id: str) -> StockFrame:
        try:
            return self.frames[frame_id]
        except KeyError:
            raise NotFoundError(f"No stock frame '{frame_id}'.") from None

    def frame_info(self, frame_id: str, image_url: str) -> models.Frame:
        stock = self.stock_frame(frame_id)
        width, height = stock.frame.image.size
        return models.Frame(
            id=stock.info["id"],
            name=stock.info["name"],
            description=stock.info.get("description", ""),
            width=width,
            height=height,
            opening=_box(stock.frame.opening),
            license=stock.info["license"],
            author=stock.info["author"],
            source_url=stock.info.get("source_url", ""),
            image_url=image_url,
        )

    def frame_png(self, frame_id: str, size: int = 0) -> bytes:
        stock = self.stock_frame(frame_id)
        if not size:
            return stock.png
        img = stock.frame.image
        ratio = size / max(img.size)
        return png_bytes(
            img.resize(
                (
                    max(1, round(img.width * ratio)),
                    max(1, round(img.height * ratio)),
                ),
                Image.LANCZOS,
            )
        )

    # ── uploads ───────────────────────────────────────────────────────────

    def _expire(self) -> None:
        now = time.monotonic()
        for key in [
            k for k, u in self._uploads.items() if 0 < u.expires_at < now
        ]:
            del self._uploads[key]

    def _add_upload(
        self, data: bytes, upload_id: str = "", ttl: int | None = None
    ) -> tuple[str, _Upload]:
        img = open_image(data, self.settings.max_image_pixels)
        ttl = self.settings.upload_ttl_seconds if ttl is None else ttl
        upload = _Upload(
            data=data,
            width=img.width,
            height=img.height,
            has_alpha=has_alpha(img),
            expires_at=time.monotonic() + ttl if ttl else 0,
        )
        upload_id = upload_id or uuid.uuid4().hex
        with self._lock:
            self._expire()
            self._uploads[upload_id] = upload
            # Evict the oldest expiring uploads beyond the cap.
            expiring = [k for k, u in self._uploads.items() if u.expires_at]
            for key in expiring[
                : max(0, len(expiring) - self.settings.max_uploads)
            ]:
                del self._uploads[key]
        return upload_id, upload

    def add_upload(self, data: bytes) -> models.Upload:
        upload_id, upload = self._add_upload(data)
        return models.Upload(
            upload_id=upload_id,
            width=upload.width,
            height=upload.height,
            has_transparency=upload.has_alpha,
            expires_in=self.settings.upload_ttl_seconds,
        )

    def _upload(self, upload_id: str) -> _Upload:
        with self._lock:
            self._expire()
            upload = self._uploads.get(upload_id)
        if upload is None:
            raise NotFoundError(
                f"No upload '{upload_id}' (uploads expire after "
                f"{self.settings.upload_ttl_seconds} s)."
            )
        return upload

    def image(self, upload_id: str) -> Image.Image:
        upload = self._upload(upload_id)
        return open_image(upload.data, self.settings.max_image_pixels)

    def frame(self, frame_ref: str) -> PreparedFrame:
        """A stock frame by id, or an uploaded frame by upload id."""
        if frame_ref in self.frames:
            return self.frames[frame_ref].frame
        try:
            upload = self._upload(frame_ref)
        except NotFoundError:
            raise NotFoundError(
                f"No stock frame or upload '{frame_ref}'."
            ) from None
        if upload.frame is None and not upload.frame_error:
            try:
                upload.frame = prepare_frame(
                    open_image(upload.data, self.settings.max_image_pixels)
                )
            except InvalidFrameError as e:
                upload.frame_error = str(e)
        if upload.frame_error:
            raise InvalidFrameError(upload.frame_error)
        return upload.frame

    def frame_from_bytes(self, data: bytes) -> PreparedFrame:
        return prepare_frame(open_image(data, self.settings.max_image_pixels))

    def image_from_bytes(self, data: bytes) -> Image.Image:
        return open_image(data, self.settings.max_image_pixels)

    # ── tokens ────────────────────────────────────────────────────────────

    def make_tokens(
        self, image: Image.Image, frame: PreparedFrame, opts: TokenOptions
    ) -> TokenResult:
        rgb = image.convert("RGB")
        width, height = rgb.size
        faces = self.detector.detect(
            np.asarray(rgb), opts.score_threshold, opts.nms_threshold
        )
        result = TokenResult(
            image_width=width, image_height=height, faces_detected=len(faces)
        )
        crops: list[tuple[str, float, Box, Box]] = []
        for face in faces[: opts.max_faces]:
            face_box = Box(
                x=round(face.x),
                y=round(face.y),
                width=round(face.width),
                height=round(face.height),
            )
            crop = face_crop_box(
                face.x,
                face.y,
                face.width,
                face.height,
                opts.margin,
                width,
                height,
            )
            crops.append(("face", face.score, face_box, crop))
        if not crops and opts.no_face == "whole_image":
            crop = center_crop_box(width, height)
            crops.append(("whole_image", 0.0, crop, crop))

        for index, (source, score, face_box, crop) in enumerate(crops):
            region = rgb.crop(
                (crop.x, crop.y, crop.x + crop.width, crop.y + crop.height)
            )
            token = compose_token(region, frame, opts.fit, opts.size)
            info = models.TokenInfo(
                index=index,
                source=source,
                score=round(score, 4),
                face=_box(face_box),
                crop=_box(crop),
                width=token.width,
                height=token.height,
            )
            result.tokens.append((info, png_bytes(token)))
        return result
