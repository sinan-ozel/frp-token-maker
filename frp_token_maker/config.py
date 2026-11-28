"""Runtime configuration, read once from environment variables."""

import os
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

_PACKAGE_DIR = Path(__file__).resolve().parent


@dataclass(frozen=True)
class Settings:
    """Server settings; see the README's Configuration table."""

    server_name: str
    host: str
    port: int
    model_path: Path
    frames_dir: Path
    sample_image: Path
    upload_ttl_seconds: int
    max_uploads: int
    max_upload_bytes: int
    max_image_pixels: int
    detect_max_side: int


@lru_cache
def get_settings() -> Settings:
    """Read settings from the environment (cached for the process)."""
    return Settings(
        server_name=os.environ.get("SERVER_NAME", "frp-token-maker"),
        host=os.environ.get("HOST", "0.0.0.0"),
        port=int(os.environ.get("PORT", "8000")),
        model_path=Path(
            os.environ.get(
                "MODEL_PATH", "/app/models/face_detection_yunet_2023mar.onnx"
            )
        ),
        frames_dir=Path(os.environ.get("FRAMES_DIR", "/app/frames")),
        sample_image=Path(
            os.environ.get("SAMPLE_IMAGE", _PACKAGE_DIR / "assets/sample.png")
        ),
        upload_ttl_seconds=int(os.environ.get("UPLOAD_TTL_SECONDS", "3600")),
        max_uploads=int(os.environ.get("MAX_UPLOADS", "200")),
        max_upload_bytes=int(
            os.environ.get("MAX_UPLOAD_BYTES", str(25 * 1024 * 1024))
        ),
        max_image_pixels=int(
            os.environ.get("MAX_IMAGE_PIXELS", str(50_000_000))
        ),
        detect_max_side=int(os.environ.get("DETECT_MAX_SIDE", "1920")),
    )
