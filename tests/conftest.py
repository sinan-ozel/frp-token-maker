import json
from io import BytesIO
from pathlib import Path

import httpx
import pytest
from fastmcp import Client
from fastmcp.client.transports import StreamableHttpTransport
from fastmcp.exceptions import ToolError
from PIL import Image, ImageDraw

FIXTURES = Path(__file__).parent / "fixtures"


def png(img: Image.Image) -> bytes:
    buf = BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def open_png(data: bytes) -> Image.Image:
    img = Image.open(BytesIO(data))
    img.load()
    return img


@pytest.fixture(scope="session")
def base_url(request) -> str:
    try:
        url = request.config.getoption("--mcp-tools")
    except ValueError:
        url = None
    return (url or "http://mcp-server:8000").rstrip("/")


@pytest.fixture
def api(base_url):
    with httpx.Client(base_url=f"{base_url}/api/v1", timeout=60) as client:
        yield client


@pytest.fixture(scope="session")
def one_face() -> bytes:
    """A synthetic portrait (768x768, one face scoring ~0.89)."""
    return (FIXTURES / "faces.png").read_bytes()


@pytest.fixture(scope="session")
def two_faces(one_face) -> bytes:
    """The portrait twice, side by side (1536x768, two faces)."""
    face = open_png(one_face).convert("RGB")
    both = Image.new("RGB", (face.width * 2, face.height))
    both.paste(face, (0, 0))
    both.paste(face, (face.width, 0))
    return png(both)


@pytest.fixture(scope="session")
def no_face() -> bytes:
    """A plain grey picture with nothing to detect (400x300)."""
    return png(Image.new("RGB", (400, 300), (128, 128, 128)))


@pytest.fixture(scope="session")
def custom_frame() -> bytes:
    """A 300x300 red ring: transparent outside and in a round opening."""
    img = Image.new("RGBA", (300, 300), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)
    draw.ellipse([10, 10, 290, 290], fill=(200, 30, 30, 255))
    draw.ellipse([50, 50, 250, 250], fill=(0, 0, 0, 0))
    return png(img)


@pytest.fixture(scope="session")
def open_frame() -> bytes:
    """A transparent square with an opaque bar: the 'opening' is not
    enclosed."""
    img = Image.new("RGBA", (200, 200), (0, 0, 0, 0))
    ImageDraw.Draw(img).rectangle([0, 0, 199, 20], fill=(0, 0, 0, 255))
    return png(img)


@pytest.fixture
def upload(api):
    def _upload(data: bytes, name: str = "picture.png") -> dict:
        response = api.post(
            "/uploads", files={"file": (name, data, "image/png")}
        )
        assert response.status_code == 201, response.text
        return response.json()

    return _upload


@pytest.fixture
def mcp_client(base_url):
    """A raw FastMCP client, for inspecting non-JSON content (images)."""
    return Client(StreamableHttpTransport(f"{base_url}/mcp"))


@pytest.fixture(scope="session")
def mcp_tools(base_url):
    url = base_url + "/mcp"

    async def call(tool_name: str, **kwargs) -> dict:
        try:
            async with Client(url) as client:
                result = await client.call_tool(tool_name, kwargs)
        except ToolError as e:
            return {"error": str(e)}
        if result.structured_content is not None:
            return result.structured_content
        for item in result.content:
            if hasattr(item, "text"):
                try:
                    return json.loads(item.text)
                except json.JSONDecodeError:
                    return {"text": item.text}
        return {}

    return call
