"""Ultralytics YOLO person detector (COCO class 0 only, no facial recognition)."""

from __future__ import annotations

import logging
import threading
from pathlib import Path
from typing import List, Optional

import numpy as np

from .geometry import PersonBox

logger = logging.getLogger(__name__)


def resolve_model_path(model_path: str) -> str:
    """Resolve bare YOLO filenames into the local data/models cache directory."""
    if not Path(model_path).is_absolute() and "/" not in model_path:
        models_dir = Path(__file__).resolve().parents[1] / "data" / "models"
        models_dir.mkdir(parents=True, exist_ok=True)
        return str(models_dir / model_path)
    return model_path


class YOLOPersonDetector:
    """Runs YOLO object detection to locate people (class 0) in a dining-room frame."""

    PERSON_CLASS_ID = 0

    def __init__(
        self,
        model_path: str = "yolov8n.pt",
        confidence_threshold: float = 0.40,
        device: Optional[str] = None,
    ) -> None:
        self.model_path = model_path
        self.confidence_threshold = confidence_threshold
        self.device = device
        self._model = None
        self._load_lock = threading.Lock()
        self._predict_lock = threading.Lock()

    def load(self) -> None:
        if self._model is not None:
            return
        with self._load_lock:
            if self._model is not None:
                return
            from ultralytics import YOLO

            weights_arg = resolve_model_path(self.model_path)

            logger.info("Loading YOLO model: %s", weights_arg)
            self._model = YOLO(weights_arg)

    def detect_people(self, frame_bgr: np.ndarray) -> List[PersonBox]:
        """Detect people in a BGR OpenCV frame and return normalized [0..1] PersonBox objects."""
        if frame_bgr is None or frame_bgr.size == 0:
            return []
        self.load()
        assert self._model is not None

        h, w = frame_bgr.shape[:2]
        if h <= 0 or w <= 0:
            return []

        predict_kwargs = {
            "source": frame_bgr,
            "classes": [self.PERSON_CLASS_ID],
            "conf": self.confidence_threshold,
            "verbose": False,
        }
        if self.device:
            predict_kwargs["device"] = self.device

        with self._predict_lock:
            results = self._model.predict(**predict_kwargs)
        boxes_out: List[PersonBox] = []
        if not results:
            return boxes_out

        res = results[0]
        if res.boxes is None or len(res.boxes) == 0:
            return boxes_out

        xyxy = res.boxes.xyxy.cpu().numpy()
        confs = res.boxes.conf.cpu().numpy()
        for coords, conf in zip(xyxy, confs):
            x1, y1, x2, y2 = coords
            boxes_out.append(
                PersonBox(
                    x1=max(0.0, min(1.0, float(x1) / w)),
                    y1=max(0.0, min(1.0, float(y1) / h)),
                    x2=max(0.0, min(1.0, float(x2) / w)),
                    y2=max(0.0, min(1.0, float(y2) / h)),
                    confidence=float(conf),
                )
            )
        return boxes_out
