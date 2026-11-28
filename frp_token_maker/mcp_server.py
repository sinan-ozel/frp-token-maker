"""MCP tools (Streamable HTTP at ``/mcp``), mirroring the REST API."""

import base64
from collections.abc import Callable
from functools import partial

from anyio import to_thread
from fastmcp import FastMCP
from fastmcp.exceptions import ToolError
from fastmcp.tools import ToolResult
from mcp.types import ImageContent, TextContent

from .api import frame_url
from .maker import NotFoundError, TokenMaker, TokenOptions, decode_base64
from .models import (
    Frame,
    FrameList,
    FrameRequest,
    MakeTokensRequest,
    TokenSummary,
)
from .tokens import ImageTooLargeError, InvalidFrameError, InvalidImageError

INSTRUCTIONS = """\
Turns photos into round RPG tokens: every face found in a picture is put
in a frame, one transparent PNG per face. Call `make_tokens` with the
picture as `image_base64` (or an `upload_id` from the REST API's
`POST /api/v1/uploads`; `sample` is a built-in test photo). `list_frames`
shows the stock frames (`preview_frame` shows one); a custom frame can be
passed as `frame_base64`. For drawings or paintings where no face is
detected, lower `score_threshold` or set `no_face` to `whole_image`.
"""

PREVIEW_SIZE = 384


def _b64(data: bytes) -> str:
    return base64.b64encode(data).decode("ascii")


async def _run(fn: Callable, *args):
    """Run blocking work off the event loop, turning expected failures into
    tool errors the model can read."""
    try:
        return await to_thread.run_sync(partial(fn, *args))
    except (
        NotFoundError,
        InvalidFrameError,
        InvalidImageError,
        ImageTooLargeError,
    ) as e:
        raise ToolError(str(e)) from e


def build_mcp(maker: TokenMaker) -> FastMCP:
    mcp = FastMCP(maker.settings.server_name, instructions=INSTRUCTIONS)

    def tokens(input: MakeTokensRequest) -> tuple[TokenSummary, list]:
        if input.image_base64:
            image = maker.image_from_bytes(
                decode_base64(input.image_base64, "image_base64")
            )
        else:
            image = maker.image(input.upload_id)
        if input.frame_base64:
            try:
                frame = maker.frame_from_bytes(
                    decode_base64(input.frame_base64, "frame_base64")
                )
            except InvalidImageError as e:
                raise InvalidFrameError(f"frame_base64: {e}") from e
            frame_name = "custom"
        else:
            frame = maker.frame(input.frame)
            frame_name = input.frame
        opts = TokenOptions(
            **input.model_dump(
                exclude={"image_base64", "upload_id", "frame", "frame_base64"}
            )
        )
        result = maker.make_tokens(image, frame, opts)
        summary = TokenSummary(
            image_width=result.image_width,
            image_height=result.image_height,
            frame=frame_name,
            fit=input.fit,
            faces_detected=result.faces_detected,
            tokens=[info for info, _ in result.tokens],
        )
        images = [
            ImageContent(type="image", data=_b64(png), mimeType="image/png")
            for _, png in result.tokens
        ]
        return summary, images

    # Tools returning a ToolResult (to attach images) declare their
    # structured output explicitly, so clients can validate
    # structuredContent.
    @mcp.tool(output_schema=TokenSummary.model_json_schema())
    async def make_tokens(input: MakeTokensRequest) -> ToolResult:
        """Find every face in a picture and put each one in a round token
        frame.

        Returns a JSON summary (where each face is, its confidence and the
        token size) followed by one transparent PNG image per token, in the
        same order. No faces gives no images unless `no_face` is `whole_image`.
        """
        summary, images = await _run(tokens, input)
        return ToolResult(
            content=[
                TextContent(type="text", text=summary.model_dump_json()),
                *images,
            ],
            structured_content=summary.model_dump(),
        )

    @mcp.tool()
    async def list_frames() -> FrameList:
        """List the stock token frames (id, name, look, license)."""
        frames = [
            maker.frame_info(frame_id, frame_url(frame_id))
            for frame_id in maker.frames
        ]
        return FrameList(total=len(frames), frames=frames)

    @mcp.tool(output_schema=Frame.model_json_schema())
    async def preview_frame(input: FrameRequest) -> ToolResult:
        """Show one stock frame: its details and a small image of it."""
        info = await _run(
            maker.frame_info, input.frame_id, frame_url(input.frame_id)
        )
        png = await _run(maker.frame_png, input.frame_id, PREVIEW_SIZE)
        return ToolResult(
            content=[
                TextContent(type="text", text=info.model_dump_json()),
                ImageContent(
                    type="image", data=_b64(png), mimeType="image/png"
                ),
            ],
            structured_content=info.model_dump(),
        )

    return mcp
