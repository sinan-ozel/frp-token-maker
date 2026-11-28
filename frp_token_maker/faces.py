"""YuNet face detection (OpenCV's ``FaceDetectorYN``, MIT-licensed model from
opencv_zoo).

CPU-only and fast; the ONNX model is downloaded into the image at build time.
Large pictures are downscaled for detection only; boxes are reported in the
original picture's pixels.
"""

import threading
from dataclasses import dataclass
from pathlib import Path

import cv2
import numpy as np

_MAX_CACHED_DETECTORS = 16


@dataclass(frozen=True)
class Face:
    """A detected face, in original-picture pixels."""

    x: float
    y: float
    width: float
    height: float
    score: float


class FaceDetector:
    """Thread-safe wrapper around ``cv2.FaceDetectorYN``."""

    def __init__(self, model_path: Path, max_side: int) -> None:
        if not model_path.exists():
            raise FileNotFoundError(f"Missing YuNet model: {model_path}")
        self.model_path = model_path
        self.max_side = max_side
        # Detector instances bake in the thresholds at create() time, so
        # keep one per (score, nms) pair.
        self._detectors: dict[tuple[float, float], cv2.FaceDetectorYN] = {}
        # One OpenCV DNN net is not documented as safe for concurrent
        # detect() calls; REST and MCP can call in at the same time.
        self._lock = threading.Lock()

    def _detector(self, score: float, nms: float) -> "cv2.FaceDetectorYN":
        key = (score, nms)
        detector = self._detectors.get(key)
        if detector is None:
            if len(self._detectors) >= _MAX_CACHED_DETECTORS:
                self._detectors.clear()
            detector = cv2.FaceDetectorYN.create(
                model=str(self.model_path),
                config="",
                input_size=(320, 320),
                score_threshold=score,
                nms_threshold=nms,
                top_k=5000,
            )
            self._detectors[key] = detector
        return detector

    def detect(
        self, rgb: np.ndarray, score_threshold: float, nms_threshold: float
    ) -> list[Face]:
        """Faces in an RGB (H, W, 3) uint8 array, most confident first."""
        height, width = rgb.shape[:2]
        scale = min(1.0, self.max_side / max(width, height))
        bgr = cv2.cvtColor(rgb, cv2.COLOR_RGB2BGR)
        if scale < 1.0:
            bgr = cv2.resize(
                bgr,
                (max(1, round(width * scale)), max(1, round(height * scale))),
                interpolation=cv2.INTER_AREA,
            )
        h, w = bgr.shape[:2]
        with self._lock:
            detector = self._detector(score_threshold, nms_threshold)
            detector.setInputSize((w, h))
            _, rows = detector.detect(bgr)
        faces = [
            Face(
                x=float(row[0]) / scale,
                y=float(row[1]) / scale,
                width=float(row[2]) / scale,
                height=float(row[3]) / scale,
                score=float(row[14]),
            )
            for row in (rows if rows is not None else [])
            if row[2] > 0 and row[3] > 0
        ]
        return sorted(faces, key=lambda f: f.score, reverse=True)
