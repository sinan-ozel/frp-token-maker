"""Request and response models shared by the REST API and the MCP tools."""

import json
from typing import Annotated, Literal

from pydantic import BaseModel, Field, model_validator

from .config import get_settings

# Per the repo convention: reject explicit nulls on required inputs, so
# `null` is a validation error rather than silently coerced.
NOT_NULL = {"not": {"type": "null"}}

SAMPLE_UPLOAD_ID = "sample"
DEFAULT_FRAME = "classic-fantasy"


def _stock_frame_ids() -> list[str]:
    """Stock frame ids from the manifest, to list them in the schema.

    Empty when the manifest is absent (e.g. when the package is imported
    outside the server image).
    """
    try:
        manifest = get_settings().frames_dir / "manifest.json"
        frames = json.loads(manifest.read_text())["frames"]
        return [f["id"] for f in frames]
    except (OSError, ValueError, KeyError):
        return []


STOCK_FRAME_IDS = _stock_frame_ids()
_STOCK_LIST = ", ".join(f"`{i}`" for i in STOCK_FRAME_IDS) or "see the list"

# No `pattern` on ids: pytest-openapi 0.3.1 expands patterns exhaustively
# (exrex), which never finishes for a 32-hex-digit upload id. Unknown ids
# are a 404 instead.

# ── Token options (same for REST and MCP) ───────────────────────────────────

FrameRef = Annotated[
    str,
    Field(
        min_length=1,
        max_length=64,
        description=(
            f"The frame: a stock frame id ({_STOCK_LIST}; see "
            "`GET /api/v1/frames` / `list_frames`), or the `upload_id` of an "
            "uploaded frame. A frame is a PNG with transparency: the "
            "transparent region around its centre is where the face goes."
        ),
    ),
]
Fit = Annotated[
    Literal["face_to_frame", "frame_to_face"],
    Field(
        description=(
            "How the face and the frame are sized relative to each other. "
            "`face_to_frame`: the token has the frame's size and the face is "
            "scaled into the frame's opening. `frame_to_face`: the frame is "
            "scaled so its opening matches the face crop's size in the "
            "photo, keeping the face at its original resolution."
        ),
    ),
]
NoFace = Annotated[
    Literal["skip", "whole_image"],
    Field(
        description=(
            "What to do when no face is found. `skip`: return no tokens. "
            "`whole_image`: make one token from the centred square crop of "
            "the whole picture (useful for drawn art the detector misses)."
        ),
    ),
]
MaxFaces = Annotated[
    int,
    Field(
        ge=1,
        le=50,
        description=(
            "At most this many tokens are made, from the most confidently "
            "detected faces."
        ),
    ),
]
Size = Annotated[
    int,
    Field(
        ge=0,
        le=2048,
        description=(
            "Resize each token so its longer side is this many pixels. 0 "
            "keeps the natural size (see `fit`)."
        ),
    ),
]
Margin = Annotated[
    float,
    Field(
        ge=0.0,
        le=2.0,
        description=(
            "Extra room around the detected face, as a fraction of the "
            "face's size on each side (0.35 shows the whole head). The crop "
            "is then squared up and kept inside the picture."
        ),
    ),
]
ScoreThreshold = Annotated[
    float,
    Field(
        gt=0.0,
        le=1.0,
        description=(
            "Minimum face-detector confidence. Lower it (e.g. 0.5) for "
            "paintings or small faces; raise it to drop false positives."
        ),
    ),
]
NmsThreshold = Annotated[
    float,
    Field(
        gt=0.0,
        le=1.0,
        description=(
            "Overlap threshold for merging duplicate detections of the same "
            "face (non-maximum suppression)."
        ),
    ),
]


class TokenRequest(BaseModel):
    """Make one token per face found in an uploaded picture."""

    image: str = Field(
        min_length=1,
        max_length=64,
        description=(
            "The `upload_id` of the picture (from `POST /api/v1/uploads`), "
            "or `sample` for the built-in sample photo."
        ),
        json_schema_extra=NOT_NULL,
    )
    frame: FrameRef = DEFAULT_FRAME
    fit: Fit = "face_to_frame"
    no_face: NoFace = "skip"
    max_faces: MaxFaces = 10
    size: Size = 0
    margin: Margin = 0.35
    score_threshold: ScoreThreshold = 0.7
    nms_threshold: NmsThreshold = 0.3


class MakeTokensRequest(BaseModel):
    """Make one token per face found in a picture (MCP).

    Give the picture either inline (`image_base64`) or as an `upload_id` from
    the REST API, not both.
    """

    image_base64: str = Field(
        "",
        max_length=40_000_000,
        description=(
            "The picture (PNG, JPEG or WebP), base64-encoded. Leave empty "
            "when using `upload_id`."
        ),
    )
    upload_id: str = Field(
        "",
        max_length=64,
        description=(
            "The `upload_id` of a picture uploaded with `POST "
            "/api/v1/uploads`, or `sample` for the built-in sample photo. "
            "Leave empty when using `image_base64`."
        ),
    )
    frame: FrameRef = DEFAULT_FRAME
    frame_base64: str = Field(
        "",
        max_length=40_000_000,
        description=(
            "A custom frame, as a base64-encoded PNG with a transparent "
            "opening in the middle. Overrides `frame` when given."
        ),
    )
    fit: Fit = "face_to_frame"
    no_face: NoFace = "skip"
    max_faces: MaxFaces = 10
    size: Size = 512
    margin: Margin = 0.35
    score_threshold: ScoreThreshold = 0.7
    nms_threshold: NmsThreshold = 0.3

    @model_validator(mode="after")
    def _one_image(self) -> "MakeTokensRequest":
        if bool(self.image_base64) == bool(self.upload_id):
            raise ValueError("give exactly one of image_base64 and upload_id")
        return self


class FrameRequest(BaseModel):
    """Identifies one stock frame."""

    frame_id: str = Field(
        min_length=1,
        max_length=64,
        description="Id of a stock frame, e.g. `classic-fantasy`.",
        json_schema_extra=NOT_NULL,
    )


# ── Responses ───────────────────────────────────────────────────────────────


class Box(BaseModel):
    """A rectangle in pixels."""

    x: int = Field(description="Left edge.")
    y: int = Field(description="Top edge.")
    width: int = Field(description="Width.")
    height: int = Field(description="Height.")


class TokenInfo(BaseModel):
    """One token: which part of the picture it shows."""

    index: int = Field(description="0-based position in `tokens`.")
    source: str = Field(
        description=(
            "`face` (a detected face) or `whole_image` (no face was found "
            "and `no_face` was `whole_image`)."
        )
    )
    score: float = Field(
        description="Face-detector confidence (0 for `whole_image`)."
    )
    face: Box = Field(
        description=(
            "The detected face in the picture (the whole crop for "
            "`whole_image`)."
        )
    )
    crop: Box = Field(
        description="The square region of the picture used for the token."
    )
    width: int = Field(description="Token width in pixels.")
    height: int = Field(description="Token height in pixels.")


class Token(TokenInfo):
    """One token, with its image."""

    image_base64: str = Field(
        description="The token: a base64-encoded RGBA PNG, transparent "
        "outside the frame."
    )


class TokenResponse(BaseModel):
    """Tokens made from one picture, most confident face first."""

    image_width: int = Field(description="Width of the picture in pixels.")
    image_height: int = Field(description="Height of the picture in pixels.")
    frame: str = Field(description="The frame used (id or upload id).")
    fit: str = Field(description="The fit mode used.")
    faces_detected: int = Field(
        description=(
            "Number of faces found (may exceed the number of tokens when "
            "capped by `max_faces`)."
        )
    )
    tokens: list[Token] = Field(description="The tokens.")


class TokenSummary(BaseModel):
    """Tokens made from one picture (the images are returned as separate image
    content, in the same order)."""

    image_width: int = Field(description="Width of the picture in pixels.")
    image_height: int = Field(description="Height of the picture in pixels.")
    frame: str = Field(description="The frame used (id or `custom`).")
    fit: str = Field(description="The fit mode used.")
    faces_detected: int = Field(
        description=(
            "Number of faces found (may exceed the number of tokens when "
            "capped by `max_faces`)."
        )
    )
    tokens: list[TokenInfo] = Field(
        description="The tokens, in the same order as the images."
    )


class Upload(BaseModel):
    """A stored picture or frame."""

    upload_id: str = Field(
        description="Pass this as `image` or `frame` to make tokens."
    )
    width: int = Field(description="Width in pixels.")
    height: int = Field(description="Height in pixels.")
    has_transparency: bool = Field(
        description="Whether the image has an alpha channel (frames need one)."
    )
    expires_in: int = Field(
        description="Seconds until the upload is deleted (0: never)."
    )


class Frame(BaseModel):
    """A stock frame."""

    id: str = Field(description="Frame id, to pass as `frame`.")
    name: str = Field(description="Display name.")
    description: str = Field(description="What it looks like.")
    width: int = Field(description="Width in pixels.")
    height: int = Field(description="Height in pixels.")
    opening: Box = Field(
        description="Bounding box of the transparent opening the face fills."
    )
    license: str = Field(description="SPDX license id of the artwork.")
    author: str = Field(description="Who made the artwork.")
    source_url: str = Field(description="Where the artwork comes from.")
    image_url: str = Field(description="REST URL of the frame PNG.")


class FrameList(BaseModel):
    """All stock frames."""

    total: int = Field(description="Number of frames.")
    frames: list[Frame] = Field(description="The frames.")


class Health(BaseModel):
    """Server health."""

    status: str = Field(description="`ok`.")
    version: str = Field(description="Server version.")
    frames: int = Field(description="Number of stock frames loaded.")


class ErrorResponse(BaseModel):
    """An error."""

    detail: str = Field(description="Human-readable explanation.")
