"""Dedicated table detection and segmentation subsystem (decoupled from person occupancy).

Evaluates physical dining tables from CCTV/video frames using YOLO detection/segmentation
(`yolov8s-seg.pt` by default, or fallback YOLO models), deduplicates nested/overlapping boxes,
extracts oriented table geometry (polygon, centroid, oriented dimensions, angle), and optionally
refines boundaries when tabletops are partially occluded.
"""

from __future__ import annotations

import math
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, List, Optional, Sequence, Tuple

import cv2
import numpy as np

from .detector import PersonBox, resolve_model_path


COCO_PERSON_CLASS_ID = 0
COCO_CHAIR_CLASS_ID = 56
COCO_DINING_TABLE_CLASS_ID = 60


@dataclass(frozen=True)
class TableDetection:
    """Single detected physical table surface in both pixel and normalized [0..1] coordinates."""

    bbox_xyxy: Tuple[float, float, float, float]
    bbox_norm: Tuple[float, float, float, float]
    polygon_norm: List[Tuple[float, float]]
    centroid_norm: Tuple[float, float]
    width_norm: float
    height_norm: float
    area_norm: float
    orientation_deg: float
    confidence: float
    source: str = "yolo_seg"
    nearby_chair_count: int = 0


@dataclass
class TableFrameDetections:
    """All table-layout-relevant cues extracted from one frame."""

    tables: List[TableDetection]
    chair_boxes_norm: List[Tuple[float, float, float, float, float]]
    person_boxes_norm: List[Tuple[float, float, float, float, float]]
    inference_ms: float
    model_name: str
    frame_width: int
    frame_height: int


def _box_iou_norm(a: Tuple[float, float, float, float], b: Tuple[float, float, float, float]) -> float:
    ix1 = max(a[0], b[0])
    iy1 = max(a[1], b[1])
    ix2 = min(a[2], b[2])
    iy2 = min(a[3], b[3])
    iw = max(0.0, ix2 - ix1)
    ih = max(0.0, iy2 - iy1)
    inter = iw * ih
    if inter <= 0.0:
        return 0.0
    area_a = max(1e-9, (a[2] - a[0]) * (a[3] - a[1]))
    area_b = max(1e-9, (b[2] - b[0]) * (b[3] - b[1]))
    return inter / max(1e-9, area_a + area_b - inter)


def _containment_ratio(inner: Tuple[float, float, float, float], outer: Tuple[float, float, float, float]) -> float:
    ix1 = max(inner[0], outer[0])
    iy1 = max(inner[1], outer[1])
    ix2 = min(inner[2], outer[2])
    iy2 = min(inner[3], outer[3])
    inter = max(0.0, ix2 - ix1) * max(0.0, iy2 - iy1)
    area_inner = max(1e-9, (inner[2] - inner[0]) * (inner[3] - inner[1]))
    return inter / area_inner


def deduplicate_table_detections(
    detections: Sequence[TableDetection],
    iou_threshold: float = 0.45,
    containment_threshold: float = 0.78,
) -> List[TableDetection]:
    """Suppress duplicate/nested YOLO dining-table detections pointing to the same physical table."""
    ordered = sorted(detections, key=lambda d: d.confidence, reverse=True)
    kept: List[TableDetection] = []
    for cand in ordered:
        duplicate = False
        for existing in kept:
            if _box_iou_norm(cand.bbox_norm, existing.bbox_norm) >= iou_threshold:
                duplicate = True
                break
            # Suppress a lower-confidence box largely contained inside (or swallowing) an already-kept box
            c_in_e = _containment_ratio(cand.bbox_norm, existing.bbox_norm)
            e_in_c = _containment_ratio(existing.bbox_norm, cand.bbox_norm)
            if c_in_e >= containment_threshold or (e_in_c >= 0.88 and cand.confidence < existing.confidence):
                duplicate = True
                break
        if not duplicate:
            kept.append(cand)
    return kept


def _canonical_rect_geometry(
    pts_norm: np.ndarray,
) -> Tuple[Tuple[float, float], float, float, float]:
    """Return (centroid_xy, major_w, minor_h, canonical_angle_deg in [0, 90)) from normalized polygon points."""
    if len(pts_norm) < 3:
        return (0.5, 0.5), 0.0, 0.0, 0.0
    # Scale to a virtual 1000x1000 plane for numerical stability in OpenCV minAreaRect
    scaled = (pts_norm * 1000.0).astype(np.float32)
    rect = cv2.minAreaRect(scaled)
    (cx, cy), (rw, rh), angle = rect
    if rw < rh:
        major_w, minor_h = rh, rw
        angle = angle + 90.0
    else:
        major_w, minor_h = rw, rh
    # Fold angle modulo 180 into (-90, 90]
    angle = ((angle + 90.0) % 180.0) - 90.0
    if angle <= -89.999:
        angle = 90.0
    return (
        (float(cx / 1000.0), float(cy / 1000.0)),
        float(major_w / 1000.0),
        float(minor_h / 1000.0),
        float(angle),
    )


def _polygon_area_norm(pts: Sequence[Tuple[float, float]]) -> float:
    if len(pts) < 3:
        return 0.0
    arr = np.asarray(pts, dtype=np.float32)
    return float(cv2.contourArea(arr))


def _rect_to_poly_norm(bbox_norm: Tuple[float, float, float, float]) -> List[Tuple[float, float]]:
    x1, y1, x2, y2 = bbox_norm
    return [(x1, y1), (x2, y1), (x2, y2), (x1, y2)]


def detect_tabletop_contours_fallback(
    frame_bgr: np.ndarray,
    min_area_norm: float = 0.008,
    max_area_norm: float = 0.25,
) -> List[TableDetection]:
    """Lightweight geometric quad/tabletop contour detector useful when camera is overhead or for synthetic tests.

    Never used to fabricate detections; operates strictly as an auxiliary geometric detector on pixel edges
    for clear overhead views or controlled benchmarks when YOLO returns zero tables or when explicitly chosen.
    """
    h, w = frame_bgr.shape[:2]
    if h <= 0 or w <= 0:
        return []
    gray = cv2.cvtColor(frame_bgr, cv2.COLOR_BGR2GRAY)
    blur = cv2.GaussianBlur(gray, (5, 5), 0)
    edges = cv2.Canny(blur, 45, 130)
    kernel = cv2.getStructuringElement(cv2.MORPH_RECT, (5, 5))
    closed = cv2.morphologyEx(edges, cv2.MORPH_CLOSE, kernel, iterations=2)
    contours, _ = cv2.findContours(closed, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)

    frame_area = float(w * h)
    detections: List[TableDetection] = []
    for cnt in contours:
        area = cv2.contourArea(cnt)
        area_norm = area / frame_area
        if area_norm < min_area_norm or area_norm > max_area_norm:
            continue
        peri = cv2.arcLength(cnt, True)
        if peri <= 0:
            continue
        approx = cv2.approxPolyDP(cnt, 0.03 * peri, True)
        if len(approx) < 4 or len(approx) > 10:
            continue
        x, y, bw, bh = cv2.boundingRect(cnt)
        (_, _), (mrw, mrh), _ = cv2.minAreaRect(cnt)
        mr_area = max(1.0, float(mrw * mrh))
        rect_fill = area / mr_area
        if rect_fill < 0.65:
            continue
        aspect = max(mrw, mrh) / max(1.0, float(min(mrw, mrh)))
        if aspect > 4.5:
            continue
        pts_norm = [(float(pt[0][0] / w), float(pt[0][1] / h)) for pt in approx]
        centroid, maj_w, min_h, angle = _canonical_rect_geometry(np.asarray(pts_norm, dtype=np.float32))
        bbox_norm = (x / w, y / h, (x + bw) / w, (y + bh) / h)
        detections.append(
            TableDetection(
                bbox_xyxy=(float(x), float(y), float(x + bw), float(y + bh)),
                bbox_norm=bbox_norm,
                polygon_norm=pts_norm,
                centroid_norm=centroid,
                width_norm=maj_w,
                height_norm=min_h,
                area_norm=float(area_norm),
                orientation_deg=angle,
                confidence=round(min(0.85, 0.45 + 0.4 * rect_fill), 3),
                source="contour",
            )
        )
    return deduplicate_table_detections(detections)


class TableDetector:
    """Thread-safe dedicated table detection & segmentation detector using Ultralytics YOLO."""

    def __init__(
        self,
        model_path: str = "yolov8s-seg.pt",
        confidence_threshold: float = 0.25,
        imgsz: int = 640,
        device: Optional[str] = None,
        enable_contour_supplement: bool = False,
        convex_mask_hull: bool = True,
        sliver_box_completion: bool = True,
        chair_corroborated_low_conf: bool = True,
        low_conf_floor: float = 0.08,
        additive_contour_supplement: bool = False,
    ) -> None:
        self.model_path = resolve_model_path(model_path)
        self.model_name = Path(model_path).name
        self.confidence_threshold = confidence_threshold
        self.imgsz = imgsz
        self.device = device
        self.enable_contour_supplement = enable_contour_supplement
        self.convex_mask_hull = convex_mask_hull
        self.sliver_box_completion = sliver_box_completion
        self.chair_corroborated_low_conf = chair_corroborated_low_conf
        self.low_conf_floor = max(0.03, min(confidence_threshold, low_conf_floor))
        self.additive_contour_supplement = additive_contour_supplement
        self._model = None
        self._load_lock = threading.Lock()
        self._predict_lock = threading.Lock()

    def _ensure_loaded(self) -> None:
        if self._model is not None:
            return
        with self._load_lock:
            if self._model is not None:
                return
            from ultralytics import YOLO

            self._model = YOLO(self.model_path)

    def detect(
        self,
        frame_bgr: np.ndarray,
        include_context: bool = True,
    ) -> TableFrameDetections:
        """Detect tables (and optionally chairs/people context) from a BGR frame."""
        if frame_bgr is None or frame_bgr.size == 0:
            return TableFrameDetections([], [], [], 0.0, self.model_name, 0, 0)

        self._ensure_loaded()
        h, w = frame_bgr.shape[:2]
        classes = (
            [COCO_PERSON_CLASS_ID, COCO_CHAIR_CLASS_ID, COCO_DINING_TABLE_CLASS_ID]
            if include_context
            else [COCO_DINING_TABLE_CLASS_ID]
        )

        query_conf = self.low_conf_floor if self.chair_corroborated_low_conf else self.confidence_threshold
        t0 = time.perf_counter()
        with self._predict_lock:
            results = self._model.predict(
                source=frame_bgr,
                classes=classes,
                conf=query_conf,
                imgsz=self.imgsz,
                device=self.device,
                verbose=False,
            )
        inference_ms = (time.perf_counter() - t0) * 1000.0

        tables_raw: List[TableDetection] = []
        chairs_norm: List[Tuple[float, float, float, float, float]] = []
        people_norm: List[Tuple[float, float, float, float, float]] = []

        if results:
            res = results[0]
            boxes = res.boxes
            masks = getattr(res, "masks", None)
            mask_polys = masks.xyn if masks is not None and getattr(masks, "xyn", None) is not None else None

            if boxes is not None and len(boxes) > 0:
                xyxy_arr = boxes.xyxy.cpu().numpy()
                conf_arr = boxes.conf.cpu().numpy()
                cls_arr = boxes.cls.cpu().numpy()

                for idx, (coords, conf_val, cls_val) in enumerate(zip(xyxy_arr, conf_arr, cls_arr)):
                    cls_id = int(cls_val)
                    x1, y1, x2, y2 = float(coords[0]), float(coords[1]), float(coords[2]), float(coords[3])
                    x1n, y1n = max(0.0, min(1.0, x1 / w)), max(0.0, min(1.0, y1 / h))
                    x2n, y2n = max(0.0, min(1.0, x2 / w)), max(0.0, min(1.0, y2 / h))
                    if x2n <= x1n or y2n <= y1n:
                        continue
                    conf_f = float(conf_val)

                    # Keep chairs & people at primary structural confidences so low_conf_floor doesn't flood context
                    if cls_id == COCO_CHAIR_CLASS_ID:
                        if conf_f >= min(0.18, self.confidence_threshold):
                            chairs_norm.append((x1n, y1n, x2n, y2n, conf_f))
                        continue
                    if cls_id == COCO_PERSON_CLASS_ID:
                        if conf_f >= 0.35:
                            people_norm.append((x1n, y1n, x2n, y2n, conf_f))
                        continue
                    if cls_id != COCO_DINING_TABLE_CLASS_ID:
                        continue

                    area_box = (x2n - x1n) * (y2n - y1n)
                    # Ignore pathological full-frame or tiny noise predictions
                    if area_box < 0.002 or area_box > 0.72:
                        continue

                    poly_norm: List[Tuple[float, float]] = []
                    source = "yolo_box"
                    if mask_polys is not None and idx < len(mask_polys) and len(mask_polys[idx]) >= 3:
                        raw_poly = np.asarray(mask_polys[idx], dtype=np.float32)
                        scaled_poly = (raw_poly * 1000.0).astype(np.float32)
                        if self.convex_mask_hull:
                            scaled_poly = cv2.convexHull(scaled_poly).reshape(-1, 2)
                        peri = cv2.arcLength(scaled_poly, True)
                        approx = cv2.approxPolyDP(scaled_poly, max(4.0, 0.025 * peri), True)
                        pts = (approx.reshape(-1, 2) / 1000.0).clip(0.0, 1.0)
                        if len(pts) >= 3:
                            poly_norm = [(float(px), float(py)) for px, py in pts]
                            source = "yolo_seg"

                    if self.sliver_box_completion:
                        hull_area = _polygon_area_norm(poly_norm) if len(poly_norm) >= 3 else 0.0
                        if hull_area < 0.45 * area_box:
                            poly_norm = _rect_to_poly_norm((x1n, y1n, x2n, y2n))

                    if len(poly_norm) < 3:
                        poly_norm = _rect_to_poly_norm((x1n, y1n, x2n, y2n))

                    poly_arr = np.asarray(poly_norm, dtype=np.float32)
                    centroid, maj_w, min_h, angle = _canonical_rect_geometry(poly_arr)
                    poly_area = max(1e-6, _polygon_area_norm(poly_norm))

                    tables_raw.append(
                        TableDetection(
                            bbox_xyxy=(x1, y1, x2, y2),
                            bbox_norm=(x1n, y1n, x2n, y2n),
                            polygon_norm=poly_norm,
                            centroid_norm=centroid,
                            width_norm=maj_w,
                            height_norm=min_h,
                            area_norm=poly_area,
                            orientation_deg=angle,
                            confidence=conf_f,
                            source=source,
                        )
                    )

        # Filter low-confidence table candidates unless corroborated by structural context
        # AND non-fragmenting relative to higher-confidence YOLO detections
        if self.chair_corroborated_low_conf:
            high_conf_tables = [t for t in tables_raw if t.confidence >= self.confidence_threshold]
            corroborated: List[TableDetection] = list(high_conf_tables)
            for tbl in tables_raw:
                if tbl.confidence >= self.confidence_threshold:
                    continue
                # Suppress low-conf edge slivers overlapping a stronger table detection (prevents phantom T3 splits)
                if any(
                    _box_iou_norm(tbl.bbox_norm, hc.bbox_norm) >= 0.05
                    or _containment_ratio(tbl.bbox_norm, hc.bbox_norm) >= 0.15
                    for hc in high_conf_tables
                ):
                    continue
                tx1, ty1, tx2, ty2 = tbl.bbox_norm
                pad_x = max(0.04, 0.25 * (tx2 - tx1))
                pad_y = max(0.04, 0.25 * (ty2 - ty1))
                nearby_ch = sum(
                    1
                    for cx1, cy1, cx2, cy2, _ in chairs_norm
                    if (tx1 - pad_x) <= 0.5 * (cx1 + cx2) <= (tx2 + pad_x)
                    and (ty1 - pad_y) <= 0.5 * (cy1 + cy2) <= (ty2 + pad_y)
                )
                person_occ = any(
                    _box_iou_norm(tbl.bbox_norm, (px1, py1, px2, py2)) >= 0.12
                    for px1, py1, px2, py2, _ in people_norm
                )
                if nearby_ch >= 2 or (person_occ and nearby_ch >= 1):
                    corroborated.append(tbl)
            tables_raw = corroborated

        deduped = deduplicate_table_detections(tables_raw)

        # Annotate nearby chairs per table as structural corroboration metadata
        enriched: List[TableDetection] = []
        for tbl in deduped:
            tx1, ty1, tx2, ty2 = tbl.bbox_norm
            pad_x = max(0.04, 0.25 * (tx2 - tx1))
            pad_y = max(0.04, 0.25 * (ty2 - ty1))
            nearby = 0
            for cx1, cy1, cx2, cy2, _ in chairs_norm:
                ccx = 0.5 * (cx1 + cx2)
                ccy = 0.5 * (cy1 + cy2)
                if (tx1 - pad_x) <= ccx <= (tx2 + pad_x) and (ty1 - pad_y) <= ccy <= (ty2 + pad_y):
                    nearby += 1
            enriched.append(
                TableDetection(
                    bbox_xyxy=tbl.bbox_xyxy,
                    bbox_norm=tbl.bbox_norm,
                    polygon_norm=tbl.polygon_norm,
                    centroid_norm=tbl.centroid_norm,
                    width_norm=tbl.width_norm,
                    height_norm=tbl.height_norm,
                    area_norm=tbl.area_norm,
                    orientation_deg=tbl.orientation_deg,
                    confidence=tbl.confidence,
                    source=tbl.source,
                    nearby_chair_count=nearby,
                )
            )

        if self.additive_contour_supplement:
            cnt_cands = detect_tabletop_contours_fallback(frame_bgr)
            for cand in cnt_cands:
                # Skip contours overlapping OR swallowing an existing YOLO table (prevents multi-table edge bridging)
                if any(
                    _box_iou_norm(cand.bbox_norm, e.bbox_norm) >= 0.25
                    or _containment_ratio(cand.bbox_norm, e.bbox_norm) >= 0.65
                    or _containment_ratio(e.bbox_norm, cand.bbox_norm) >= 0.45
                    for e in enriched
                ):
                    continue
                if any(_box_iou_norm(cand.bbox_norm, (px1, py1, px2, py2)) >= 0.55 for px1, py1, px2, py2, _ in people_norm):
                    continue
                # Suppress large contours bridged across aisles by a tall standing passerby/waiter
                if cand.area_norm >= 0.06 and any(
                    ((py2 - py1) / max(1e-6, px2 - px1)) >= 1.95
                    and _containment_ratio((px1, py1, px2, py2), cand.bbox_norm) >= 0.55
                    for px1, py1, px2, py2, _ in people_norm
                ):
                    continue
                enriched.append(cand)
        elif self.enable_contour_supplement and not enriched:
            enriched = detect_tabletop_contours_fallback(frame_bgr)

        return TableFrameDetections(
            tables=enriched,
            chair_boxes_norm=chairs_norm,
            person_boxes_norm=people_norm,
            inference_ms=round(inference_ms, 2),
            model_name=self.model_name,
            frame_width=w,
            frame_height=h,
        )

    def detect_people_from_frame(self, frame_bgr: np.ndarray) -> List[PersonBox]:
        """Optional helper returning normalized [0..1] PersonBox objects."""
        if frame_bgr is None or frame_bgr.size == 0:
            return []
        frame_res = self.detect(frame_bgr, include_context=True)
        return [
            PersonBox(
                x1=x1,
                y1=y1,
                x2=x2,
                y2=y2,
                confidence=conf,
            )
            for x1, y1, x2, y2, conf in frame_res.person_boxes_norm
        ]
