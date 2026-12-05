"""Stage B tests: TableDetector (YOLO segmentation + deduplication + contour auxiliary)."""

from __future__ import annotations

import cv2
import numpy as np

from cv_engine.table_detector import (
    TableDetection,
    TableDetector,
    deduplicate_table_detections,
    detect_tabletop_contours_fallback,
)


def test_deduplicate_overlapping_and_nested_table_boxes() -> None:
    t_main = TableDetection(
        bbox_xyxy=(100, 100, 300, 220),
        bbox_norm=(0.10, 0.10, 0.30, 0.22),
        polygon_norm=[(0.10, 0.10), (0.30, 0.10), (0.30, 0.22), (0.10, 0.22)],
        centroid_norm=(0.20, 0.16),
        width_norm=0.20,
        height_norm=0.12,
        area_norm=0.024,
        orientation_deg=0.0,
        confidence=0.78,
        source="yolo_seg",
    )
    t_dup_nested = TableDetection(
        bbox_xyxy=(110, 110, 290, 210),
        bbox_norm=(0.11, 0.11, 0.29, 0.21),
        polygon_norm=[(0.11, 0.11), (0.29, 0.11), (0.29, 0.21), (0.11, 0.21)],
        centroid_norm=(0.20, 0.16),
        width_norm=0.18,
        height_norm=0.10,
        area_norm=0.018,
        orientation_deg=0.0,
        confidence=0.41,
        source="yolo_seg",
    )
    t_neighbor = TableDetection(
        bbox_xyxy=(450, 100, 650, 220),
        bbox_norm=(0.45, 0.10, 0.65, 0.22),
        polygon_norm=[(0.45, 0.10), (0.65, 0.10), (0.65, 0.22), (0.45, 0.22)],
        centroid_norm=(0.55, 0.16),
        width_norm=0.20,
        height_norm=0.12,
        area_norm=0.024,
        orientation_deg=0.0,
        confidence=0.69,
        source="yolo_seg",
    )
    deduped = deduplicate_table_detections([t_dup_nested, t_main, t_neighbor])
    assert len(deduped) == 2
    assert abs(deduped[0].confidence - 0.78) < 1e-6
    assert abs(deduped[1].confidence - 0.69) < 1e-6


def test_yolo_seg_table_detector_on_cc_restaurant_frame() -> None:
    cap = cv2.VideoCapture("data/test_videos/Restoracio_en_Limo_CC_BY_SA_4.0.webm")
    assert cap.isOpened()
    cap.set(cv2.CAP_PROP_POS_FRAMES, 180)
    ok, frame = cap.read()
    cap.release()
    assert ok and frame is not None

    detector = TableDetector(model_path="yolov8s-seg.pt", confidence_threshold=0.22, imgsz=640)
    res = detector.detect(frame, include_context=True)

    assert len(res.tables) >= 2
    assert res.inference_ms > 0.0
    for tbl in res.tables:
        assert len(tbl.polygon_norm) >= 3
        assert 0.0 <= tbl.centroid_norm[0] <= 1.0
        assert 0.0 <= tbl.centroid_norm[1] <= 1.0
        assert tbl.width_norm > 0.0 and tbl.height_norm > 0.0
        assert -90.0 <= tbl.orientation_deg <= 90.0
        assert tbl.source == "yolo_seg"


def test_contour_fallback_detects_angled_overhead_tables() -> None:
    canvas = np.full((720, 1280, 3), 230, dtype=np.uint8)
    # Draw two distinct tabletop rectangles, one axis-aligned and one rotated ~30 deg
    cv2.rectangle(canvas, (140, 180), (340, 320), (110, 75, 45), -1)
    rect_pts = cv2.boxPoints(((820, 420), (220, 140), 28.0)).astype(np.int32)
    cv2.fillPoly(canvas, [rect_pts], (120, 82, 50))

    found = detect_tabletop_contours_fallback(canvas)
    assert len(found) == 2
    angles = sorted(abs(t.orientation_deg) % 90.0 for t in found)
    assert angles[0] < 5.0
    assert 15.0 <= angles[1] <= 45.0
