"""Image decoding, frame analysis, face cropping and token compositing.

A frame is an RGBA image. Its *opening* is the transparent (alpha < 128) region
connected to the centre, grown by about 1% so the picture slides under the
ring's inner edge. A square crop of the picture is scaled to cover the
opening's bounding box, masked to the opening, and the frame is alpha-
composited on top. Everything outside the frame stays transparent, so any frame
shape works.
"""

import io
from dataclasses import dataclass

import cv2
import numpy as np
from PIL import Image, ImageOps, UnidentifiedImageError

MAX_TOKEN_SIDE = 4096
# Opening must cover at least this fraction of the frame's area.
MIN_OPENING_FRACTION = 0.01


class InvalidImageError(ValueError):
    """The bytes are not a usable picture."""


class ImageTooLargeError(ValueError):
    """The picture has more pixels than the server accepts."""


class InvalidFrameError(ValueError):
    """The image cannot be used as a frame."""


@dataclass(frozen=True)
class Box:
    """A rectangle in pixels."""

    x: int
    y: int
    width: int
    height: int


@dataclass(frozen=True)
class PreparedFrame:
    """A frame with its opening located."""

    image: Image.Image  # RGBA
    mask: Image.Image  # "L": 255 inside the (grown) opening
    opening: Box


def open_image(data: bytes, max_pixels: int) -> Image.Image:
    """Decode a picture, honouring its EXIF orientation."""
    try:
        img = Image.open(io.BytesIO(data))
        width, height = img.size
        if width * height > max_pixels:
            raise ImageTooLargeError(
                f"Image is {width}x{height} pixels; the limit is "
                f"{max_pixels} pixels."
            )
        img.load()
    except ImageTooLargeError:
        raise
    except Image.DecompressionBombError:
        raise ImageTooLargeError(
            f"Image is too large; the limit is {max_pixels} pixels."
        ) from None
    except (UnidentifiedImageError, OSError):
        raise InvalidImageError(
            "Not a readable image (expected PNG, JPEG or WebP)."
        ) from None
    return ImageOps.exif_transpose(img)


def has_alpha(img: Image.Image) -> bool:
    return img.mode in ("RGBA", "LA", "PA") or "transparency" in img.info


def png_bytes(img: Image.Image) -> bytes:
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def prepare_frame(img: Image.Image) -> PreparedFrame:
    """Locate a frame's opening; raise InvalidFrameError if it has none."""
    rgba = img.convert("RGBA")
    width, height = rgba.size
    alpha = np.asarray(rgba.getchannel("A"))
    clear = (alpha < 128).astype(np.uint8)
    cy, cx = height // 2, width // 2
    if not clear[cy, cx]:
        raise InvalidFrameError(
            "The frame's centre is opaque: a frame needs a transparent "
            "opening in the middle (a PNG with an alpha channel)."
        )
    _, labels = cv2.connectedComponents(clear, connectivity=4)
    opening = labels == labels[cy, cx]
    if (
        opening[0, :].any()
        or opening[-1, :].any()
        or opening[:, 0].any()
        or opening[:, -1].any()
    ):
        raise InvalidFrameError(
            "The frame's transparent centre reaches the image edge: the "
            "opening must be enclosed by the frame."
        )
    if opening.sum() < MIN_OPENING_FRACTION * width * height:
        raise InvalidFrameError(
            "The frame's transparent opening is too small (under 1% of the "
            "image)."
        )
    grow = max(1, round(0.01 * min(width, height)))
    kernel = cv2.getStructuringElement(
        cv2.MORPH_ELLIPSE, (2 * grow + 1, 2 * grow + 1)
    )
    grown = cv2.dilate(opening.astype(np.uint8) * 255, kernel)
    ys, xs = np.nonzero(grown)
    box = Box(
        x=int(xs.min()),
        y=int(ys.min()),
        width=int(xs.max() - xs.min() + 1),
        height=int(ys.max() - ys.min() + 1),
    )
    return PreparedFrame(
        image=rgba, mask=Image.fromarray(grown, "L"), opening=box
    )


def face_crop_box(
    x: float,
    y: float,
    w: float,
    h: float,
    margin: float,
    img_w: int,
    img_h: int,
) -> Box:
    """Square crop around a face: padded by ``margin`` of the face size on each
    side, centred slightly above the face's centre (to include hair), shrunk to
    fit and shifted to stay inside the picture."""
    side = max(w, h) * (1 + 2 * margin)
    side = max(1, min(round(side), img_w, img_h))
    cx = x + w / 2
    cy = y + h / 2 - 0.1 * h
    left = min(max(0, round(cx - side / 2)), img_w - side)
    top = min(max(0, round(cy - side / 2)), img_h - side)
    return Box(x=left, y=top, width=side, height=side)


def center_crop_box(img_w: int, img_h: int) -> Box:
    side = min(img_w, img_h)
    return Box(
        x=(img_w - side) // 2, y=(img_h - side) // 2, width=side, height=side
    )


def compose_token(
    crop: Image.Image, frame: PreparedFrame, fit: str, size: int
) -> Image.Image:
    """Put a square RGB crop into the frame and return the RGBA token.

    ``face_to_frame`` renders at the frame's size; ``frame_to_face`` scales the
    frame so its opening matches the crop's size. ``size`` > 0 then resizes the
    token so its longer side is ``size``.
    """
    fw, fh = frame.image.size
    if fit == "frame_to_face":
        scale = crop.width / max(frame.opening.width, frame.opening.height)
        scale = min(scale, MAX_TOKEN_SIDE / max(fw, fh))
    else:
        scale = 1.0
    if scale != 1.0:
        tw, th = max(1, round(fw * scale)), max(1, round(fh * scale))
        frame_img = frame.image.resize((tw, th), Image.LANCZOS)
        mask = frame.mask.resize((tw, th), Image.BILINEAR)
    else:
        tw, th = fw, fh
        frame_img, mask = frame.image, frame.mask
    ox = round(frame.opening.x * scale)
    oy = round(frame.opening.y * scale)
    ow = max(1, min(tw - ox, round(frame.opening.width * scale)))
    oh = max(1, min(th - oy, round(frame.opening.height * scale)))

    # Scale the square crop to cover the opening's box, then centre-crop.
    side = max(ow, oh)
    face = crop.convert("RGB").resize((side, side), Image.LANCZOS)
    left, top = (side - ow) // 2, (side - oh) // 2
    face = face.crop((left, top, left + ow, top + oh))

    token = Image.new("RGBA", (tw, th), (0, 0, 0, 0))
    face_rgba = face.convert("RGBA")
    face_rgba.putalpha(mask.crop((ox, oy, ox + ow, oy + oh)))
    token.paste(face_rgba, (ox, oy))
    token.alpha_composite(frame_img)

    if size:
        ratio = size / max(tw, th)
        token = token.resize(
            (max(1, round(tw * ratio)), max(1, round(th * ratio))),
            Image.LANCZOS,
        )
    return token
