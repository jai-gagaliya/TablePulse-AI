"""Ultralytics YOLO person detector (COCO class 0 only, no facial recognition)."""

from __future__ import annotations

import logging
import math
import threading
from pathlib import Path
from typing import List, Optional, Sequence, Tuple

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


def _box_iou_p(a: PersonBox, b: PersonBox) -> float:
    ix1 = max(a.x1, b.x1)
    iy1 = max(a.y1, b.y1)
    ix2 = min(a.x2, b.x2)
    iy2 = min(a.y2, b.y2)
    inter = max(0.0, ix2 - ix1) * max(0.0, iy2 - iy1)
    if inter <= 0.0:
        return 0.0
    union = max(1e-9, a.area + b.area - inter)
    return inter / union


def _box_containment_p(inner: PersonBox, outer: PersonBox) -> float:
    ix1 = max(inner.x1, outer.x1)
    iy1 = max(inner.y1, outer.y1)
    ix2 = min(inner.x2, outer.x2)
    iy2 = min(inner.y2, outer.y2)
    inter = max(0.0, ix2 - ix1) * max(0.0, iy2 - iy1)
    return inter / max(1e-9, inner.area)


def deduplicate_person_boxes(
    boxes: Sequence[PersonBox],
    iou_threshold: float = 0.55,
    containment_threshold: float = 0.80,
) -> List[PersonBox]:
    """Suppress duplicate or nested lower-confidence person detections covering the same individual."""
    ordered = sorted(boxes, key=lambda b: b.confidence, reverse=True)
    kept: List[PersonBox] = []
    for cand in ordered:
        dup = False
        for existing in kept:
            if _box_iou_p(cand, existing) >= iou_threshold:
                dup = True
                break
            if _box_containment_p(cand, existing) >= containment_threshold or (
                _box_containment_p(existing, cand) >= 0.88 and cand.confidence < existing.confidence
            ):
                dup = True
                break
        if not dup:
            kept.append(cand)
    return kept


class YOLOPersonDetector:
    """Runs YOLO object detection to locate people (class 0) in a dining-room frame."""

    PERSON_CLASS_ID = 0

    def __init__(
        self,
        model_path: str = "yolov8n.pt",
        confidence_threshold: float = 0.40,
        device: Optional[str] = None,
        nms_iou: float = 0.50,
        dedup_containment: Optional[float] = 0.78,
        dedup_iou: Optional[float] = 0.50,
    ) -> None:
        self.model_path = model_path
        self.confidence_threshold = confidence_threshold
        self.device = device
        self.nms_iou = nms_iou
        self.dedup_containment = dedup_containment
        self.dedup_iou = dedup_iou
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
            "iou": self.nms_iou,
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
            x1, y1, x2, y2 = (float(c) for c in coords)
            conf_f = float(conf)
            if not all(math.isfinite(v) for v in (x1, y1, x2, y2, conf_f)):
                continue
            nx1 = max(0.0, min(1.0, x1 / w))
            ny1 = max(0.0, min(1.0, y1 / h))
            nx2 = max(0.0, min(1.0, x2 / w))
            ny2 = max(0.0, min(1.0, y2 / h))
            if nx2 <= nx1 or ny2 <= ny1:
                continue
            boxes_out.append(
                PersonBox(
                    x1=nx1,
                    y1=ny1,
                    x2=nx2,
                    y2=ny2,
                    confidence=conf_f,
                )
            )
        if self.dedup_containment is not None or self.dedup_iou is not None:
            boxes_out = deduplicate_person_boxes(
                boxes_out,
                iou_threshold=self.dedup_iou if self.dedup_iou is not None else 0.55,
                containment_threshold=self.dedup_containment if self.dedup_containment is not None else 0.80,
            )
        return boxes_out
