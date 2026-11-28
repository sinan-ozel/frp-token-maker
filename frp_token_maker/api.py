"""REST API (``/api/v1``).

pytest-openapi calls every JSON endpoint and compares the response with the
examples below (key sets, types and list lengths), so they must describe the
server as shipped: the built-in ``sample`` upload (one face) and the stock
frames in ``frames/manifest.json``.
"""

import base64
from typing import Annotated

from fastapi import (
    APIRouter,
    Body,
    Depends,
    File,
    HTTPException,
    Path,
    Query,
    Request,
    Response,
    UploadFile,
)
from fastapi.exceptions import RequestValidationError
from starlette.concurrency import run_in_threadpool

from .maker import TokenMaker, TokenOptions
from .models import (
    DEFAULT_FRAME,
    STOCK_FRAME_IDS,
    ErrorResponse,
    FrameList,
    Token,
    TokenRequest,
    TokenResponse,
    Upload,
)
from .tokens import InvalidFrameError, InvalidImageError

router = APIRouter(prefix="/api/v1")

TOKEN_REQUEST_EXAMPLE = {
    "image": "sample",
    "frame": DEFAULT_FRAME,
    "size": 256,
    "score_threshold": 0.5,
}

_BOX = {"x": 0, "y": 0, "width": 0, "height": 0}

TOKEN_EXAMPLE = {
    "image_width": 768,
    "image_height": 768,
    "frame": DEFAULT_FRAME,
    "fit": "face_to_frame",
    "faces_detected": 1,
    "tokens": [
        {
            "index": 0,
            "source": "face",
            "score": 0.89,
            "face": {"x": 190, "y": 160, "width": 380, "height": 470},
            "crop": {"x": 0, "y": 0, "width": 768, "height": 768},
            "width": 256,
            "height": 256,
            "image_base64": "iVBORw0KGgoAAAANSUhEUgAAAQAAAAEACAYAAAB...",
        }
    ],
}

FRAMES_EXAMPLE = {
    "total": len(STOCK_FRAME_IDS),
    "frames": [
        {
            "id": frame_id,
            "name": frame_id.replace("-", " ").title(),
            "description": "What the frame looks like.",
            "width": 1024,
            "height": 1024,
            "opening": {"x": 130, "y": 130, "width": 764, "height": 764},
            "license": "CC0-1.0",
            "author": "frp-token-maker contributors (procedurally generated)",
            "source_url": "https://github.com/sinan-ozel/frp-token-maker",
            "image_url": f"/api/v1/frames/{frame_id}/image",
        }
        for frame_id in STOCK_FRAME_IDS
    ],
}

UPLOAD_EXAMPLE = {
    "upload_id": "3f2a9c0d8b7e4f6a9d1c2b3a4e5f6071",
    "width": 768,
    "height": 768,
    "has_transparency": False,
    "expires_in": 3600,
}


def _json_example(example: dict, description: str) -> dict:
    return {
        "description": description,
        "content": {"application/json": {"example": example}},
    }


def _error(description: str, example: str) -> dict:
    return {
        "model": ErrorResponse,
        "description": description,
        "content": {"application/json": {"example": {"detail": example}}},
    }


_PNG_RESPONSE = {
    "description": "The frame as an RGBA PNG.",
    "content": {
        "image/png": {
            "schema": {
                "type": "string",
                "format": "binary",
                "description": "PNG bytes.",
            }
        }
    },
}


def frame_url(frame_id: str) -> str:
    """Root-relative REST URL of a stock frame's PNG."""
    return f"{router.prefix}/frames/{frame_id}/image"


def get_maker(request: Request) -> TokenMaker:
    return request.app.state.maker


MakerDep = Annotated[TokenMaker, Depends(get_maker)]


def _invalid(field: str, exc: Exception) -> RequestValidationError:
    """Report unusable image content like a request validation error, so every
    422 has FastAPI's documented shape."""
    return RequestValidationError(
        [
            {
                "loc": ("body", field),
                "msg": str(exc),
                "type": "value_error",
                "input": None,
            }
        ]
    )


@router.post(
    "/uploads",
    status_code=201,
    response_model=Upload,
    summary="Upload a picture or frame",
    description=(
        "Store a picture (PNG, JPEG or WebP) to make tokens from, or a "
        "frame (a PNG with a transparent opening in the middle). Returns "
        "an `upload_id` to pass as `image` or `frame` to `POST /tokens`. "
        "Uploads are kept in memory and expire after `expires_in` seconds."
    ),
    responses={
        201: _json_example(UPLOAD_EXAMPLE, "Stored."),
        413: _error("The file is too large.", "File is larger than 25 MB."),
    },
)
async def create_upload(
    maker: MakerDep,
    file: Annotated[
        UploadFile,
        File(description="The image file (PNG, JPEG or WebP)."),
    ],
) -> Upload:
    limit = maker.settings.max_upload_bytes
    data = await file.read(limit + 1)
    if len(data) > limit:
        raise HTTPException(
            413, f"File is larger than {limit // (1024 * 1024)} MB."
        )
    try:
        return await run_in_threadpool(maker.add_upload, data)
    except InvalidImageError as e:
        raise _invalid("file", e) from e


@router.post(
    "/tokens",
    response_model=TokenResponse,
    summary="Make tokens",
    description=(
        "Find every face in an uploaded picture and put each one in the "
        "frame: one RGBA PNG token per face, most confident first. "
        "Synchronous; takes well under a second for typical photos. Use "
        "`image: sample` to try it without uploading anything."
    ),
    responses={
        200: _json_example(TOKEN_EXAMPLE, "The tokens."),
        404: _error(
            "Unknown or expired upload, or unknown frame.",
            "No upload '3f2a9c0d8b7e4f6a9d1c2b3a4e5f6071' (uploads expire "
            "after 3600 s).",
        ),
        413: _error(
            "The picture has too many pixels.",
            "Image is 20000x20000 pixels; the limit is 50000000 pixels.",
        ),
    },
)
async def make_tokens(
    maker: MakerDep,
    request: Annotated[
        TokenRequest,
        Body(
            openapi_examples={
                "sample": {
                    "summary": "The built-in sample photo, classic frame",
                    "value": TOKEN_REQUEST_EXAMPLE,
                }
            }
        ),
    ],
) -> TokenResponse:
    def run() -> TokenResponse:
        try:
            frame = maker.frame(request.frame)
        except InvalidFrameError as e:
            raise _invalid("frame", e) from e
        image = maker.image(request.image)
        opts = TokenOptions(**request.model_dump(exclude={"image", "frame"}))
        result = maker.make_tokens(image, frame, opts)
        return TokenResponse(
            image_width=result.image_width,
            image_height=result.image_height,
            frame=request.frame,
            fit=request.fit,
            faces_detected=result.faces_detected,
            tokens=[
                Token(
                    **info.model_dump(),
                    image_base64=base64.b64encode(png).decode("ascii"),
                )
                for info, png in result.tokens
            ],
        )

    return await run_in_threadpool(run)


@router.get(
    "/frames",
    response_model=FrameList,
    summary="List stock frames",
    description="The built-in frames, with their license and attribution.",
    responses={200: _json_example(FRAMES_EXAMPLE, "The frames.")},
)
def list_frames(maker: MakerDep) -> FrameList:
    frames = [
        maker.frame_info(frame_id, frame_url(frame_id))
        for frame_id in maker.frames
    ]
    return FrameList(total=len(frames), frames=frames)


FrameIdPath = Annotated[
    str,
    Path(
        min_length=1,
        max_length=64,
        description="Id of a stock frame, e.g. `classic-fantasy`.",
    ),
]


@router.get(
    "/frames/{frame_id}/image",
    response_class=Response,
    summary="Get a frame image",
    description="The stock frame as an RGBA PNG.",
    responses={
        200: _PNG_RESPONSE,
        404: _error("No such frame.", "No stock frame 'nope'."),
    },
)
async def get_frame_image(
    maker: MakerDep,
    frame_id: FrameIdPath,
    size: Annotated[
        int,
        Query(
            ge=0,
            le=2048,
            description="Resize so the longer side is this many pixels; 0 "
            "returns the original.",
        ),
    ] = 0,
) -> Response:
    png = await run_in_threadpool(maker.frame_png, frame_id, size)
    return Response(
        png,
        media_type="image/png",
        headers={"Cache-Control": "public, max-age=86400"},
    )
