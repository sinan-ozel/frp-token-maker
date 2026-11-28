"""One ASGI app serving the REST API (``/api/v1``, documented at
``/openapi.json`` and ``/docs``) and the MCP server (``/mcp``)."""

import logging

import uvicorn
from fastapi import FastAPI, Request
from fastapi.openapi.utils import get_openapi
from fastapi.responses import JSONResponse

from . import __version__
from .api import router
from .config import get_settings
from .maker import NotFoundError, TokenMaker
from .mcp_server import build_mcp
from .models import Health
from .tokens import ImageTooLargeError

DESCRIPTION = """\
Turns photos into round RPG tokens: upload a picture, and every face in it
is put in a token frame (stock or your own), one transparent PNG per face.
The same operations are exposed as MCP tools at `/mcp` (Streamable HTTP).
"""

# Descriptions for the schemas FastAPI generates itself, which have none;
# pytest-openapi requires every schema field to be described.
_BUILTIN_DESCRIPTIONS = {
    "HTTPValidationError": {
        "": "The request did not validate, or an image was unusable.",
        "detail": "One entry per validation problem.",
    },
    "ValidationError": {
        "": "One validation problem.",
        "loc": "Where the problem is: `body`/`path`/`query`, then the "
        "field path.",
        "msg": "Human-readable explanation.",
        "type": "Machine-readable error type.",
        "input": "The offending input value.",
        "ctx": "Extra context about the error.",
    },
}


class _SuppressMCPUnionValidation(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        return not record.getMessage().startswith("Failed to validate request:")


logging.getLogger().addFilter(_SuppressMCPUnionValidation())


def _openapi(app: FastAPI) -> dict:
    if app.openapi_schema:
        return app.openapi_schema
    schema = get_openapi(
        title=app.title,
        version=app.version,
        description=app.description,
        routes=app.routes,
    )
    components = schema.get("components", {}).get("schemas", {})
    for name, descriptions in _BUILTIN_DESCRIPTIONS.items():
        component = components.get(name)
        if not component:
            continue
        component.setdefault("description", descriptions[""])
        for prop, prop_schema in component.get("properties", {}).items():
            if prop in descriptions:
                prop_schema.setdefault("description", descriptions[prop])
    # The multipart body model FastAPI derives from the upload route.
    for name, component in components.items():
        if name.startswith("Body_"):
            component.setdefault("description", "Multipart form fields.")
    app.openapi_schema = schema
    return schema


def create_app() -> FastAPI:
    settings = get_settings()
    maker = TokenMaker(settings)
    mcp_app = build_mcp(maker).http_app(path="/mcp")

    app = FastAPI(
        title=settings.server_name,
        version=__version__,
        description=DESCRIPTION,
        lifespan=mcp_app.lifespan,
    )
    app.state.maker = maker

    @app.exception_handler(NotFoundError)
    async def _not_found(request: Request, exc: NotFoundError):
        return JSONResponse({"detail": str(exc)}, status_code=404)

    @app.exception_handler(ImageTooLargeError)
    async def _too_large(request: Request, exc: ImageTooLargeError):
        return JSONResponse({"detail": str(exc)}, status_code=413)

    app.include_router(router)

    @app.get(
        "/healthz",
        response_model=Health,
        summary="Health check",
        description="Liveness. The face model and stock frames are loaded "
        "at startup, so a running server is ready.",
        responses={
            200: {
                "description": "Healthy.",
                "content": {
                    "application/json": {
                        "example": {
                            "status": "ok",
                            "version": __version__,
                            "frames": len(maker.frames),
                        }
                    }
                },
            },
        },
    )
    async def healthz() -> Health:
        return Health(
            status="ok", version=__version__, frames=len(maker.frames)
        )

    # Last: the MCP app is mounted at the root (it serves only /mcp), so
    # it must come after every API route.
    app.mount("/", mcp_app)
    app.openapi = lambda: _openapi(app)
    return app


app = create_app()


def run() -> None:
    settings = get_settings()
    uvicorn.run(
        app,
        host=settings.host,
        port=settings.port,
        proxy_headers=True,
        forwarded_allow_ips="*",
    )


if __name__ == "__main__":
    run()
