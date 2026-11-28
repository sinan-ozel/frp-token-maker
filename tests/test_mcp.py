"""MCP tools: the same pipeline as the REST API, images as ImageContent."""

import base64

import pytest
from mcp.types import ImageContent

from .conftest import open_png

pytestmark = pytest.mark.anyio

TOOLS = {"make_tokens", "list_frames", "preview_frame"}


def _b64(data: bytes) -> str:
    return base64.b64encode(data).decode("ascii")


async def _call(client, tool: str, **arguments):
    """Structured content and images of one tool call."""
    result = await client.call_tool(tool, {"input": arguments})
    images = [c for c in result.content if isinstance(c, ImageContent)]
    return result.structured_content, images


async def test_lists_tools(mcp_client):
    async with mcp_client as client:
        names = {tool.name for tool in await client.list_tools()}
    assert TOOLS <= names


async def test_make_tokens_inline_image(mcp_client, one_face):
    async with mcp_client as client:
        summary, images = await _call(
            client,
            "make_tokens",
            image_base64=_b64(one_face),
            score_threshold=0.5,
        )
    assert summary["faces_detected"] == 1
    (token,) = summary["tokens"]
    (image,) = images
    assert image.mime_type == "image/png"
    img = open_png(base64.b64decode(image.data))
    assert img.mode == "RGBA"
    assert img.size == (token["width"], token["height"]) == (512, 512)
    assert img.getpixel((0, 0))[3] == 0


async def test_make_tokens_two_faces(mcp_client, two_faces):
    async with mcp_client as client:
        summary, images = await _call(
            client,
            "make_tokens",
            image_base64=_b64(two_faces),
            score_threshold=0.5,
            size=128,
            frame="arcanapunk",
        )
    assert summary["frame"] == "arcanapunk"
    assert len(summary["tokens"]) == len(images) == 2


async def test_make_tokens_from_upload_with_custom_frame(
    mcp_client, custom_frame
):
    async with mcp_client as client:
        summary, images = await _call(
            client,
            "make_tokens",
            upload_id="sample",
            frame_base64=_b64(custom_frame),
            score_threshold=0.5,
            size=0,
        )
    assert summary["frame"] == "custom"
    (image,) = images
    assert open_png(base64.b64decode(image.data)).size == (300, 300)


async def test_make_tokens_no_face(mcp_client, no_face):
    async with mcp_client as client:
        skipped, none = await _call(
            client, "make_tokens", image_base64=_b64(no_face)
        )
        whole, one = await _call(
            client,
            "make_tokens",
            image_base64=_b64(no_face),
            no_face="whole_image",
        )
    assert skipped["tokens"] == [] and none == []
    assert whole["tokens"][0]["source"] == "whole_image" and len(one) == 1


async def test_make_tokens_errors(mcp_tools, one_face):
    both = await mcp_tools(
        "make_tokens",
        input={"image_base64": _b64(one_face), "upload_id": "sample"},
    )
    assert "exactly one" in both["error"]
    neither = await mcp_tools("make_tokens", input={})
    assert "error" in neither
    opaque = await mcp_tools(
        "make_tokens",
        input={"upload_id": "sample", "frame_base64": _b64(one_face)},
    )
    assert "opaque" in opaque["error"]
    garbage = await mcp_tools(
        "make_tokens", input={"image_base64": "not base64!"}
    )
    assert "base64" in garbage["error"]
    missing = await mcp_tools("make_tokens", input={"upload_id": "0" * 32})
    assert "0" * 32 in missing["error"]


async def test_list_frames(mcp_tools):
    result = await mcp_tools("list_frames")
    ids = {f["id"] for f in result["frames"]}
    assert {"classic-fantasy", "steampunk", "arcanapunk"} <= ids


async def test_preview_frame(mcp_client, mcp_tools):
    async with mcp_client as client:
        info, (image,) = await _call(
            client, "preview_frame", frame_id="classic-fantasy"
        )
    assert info["id"] == "classic-fantasy"
    assert open_png(base64.b64decode(image.data)).size == (384, 384)
    missing = await mcp_tools("preview_frame", input={"frame_id": "nope"})
    assert "nope" in missing["error"]
