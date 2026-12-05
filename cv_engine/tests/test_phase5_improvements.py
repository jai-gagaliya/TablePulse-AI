"""Phase 5 regression tests for Stage B–E CV improvements (dedup, polygon hull, FSM fast-lock, velocity damping)."""

from __future__ import annotations

import sys
from pathlib import Path

import cv2
import numpy as np

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from cv_engine.detector import deduplicate_person_boxes  # noqa: E402
from cv_engine.geometry import PersonBox  # noqa: E402
from cv_engine.state_machine import ConfirmationPhase, TemporalOccupancyTracker  # noqa: E402
from cv_engine.table_detector import TableDetection, TableDetector  # noqa: E402
from cv_engine.table_tracker import SeedTableSpec, TableTracker  # noqa: E402


def _det(x1: float, y1: float, x2: float, y2: float, conf: float = 0.85) -> TableDetection:
    w, h = abs(x2 - x1), abs(y2 - y1)
    return TableDetection(
        bbox_xyxy=(x1 * 1000, y1 * 1000, x2 * 1000, y2 * 1000),
        bbox_norm=(x1, y1, x2, y2),
        polygon_norm=[(x1, y1), (x2, y1), (x2, y2), (x1, y2)],
        centroid_norm=(0.5 * (x1 + x2), 0.5 * (y1 + y2)),
        width_norm=max(w, h),
        height_norm=min(w, h),
        area_norm=w * h,
        orientation_deg=0.0,
        confidence=conf,
        source="yolo_seg",
    )


def test_deduplicate_person_boxes_suppresses_nested_and_overlapping() -> None:
    full = PersonBox(0.20, 0.20, 0.34, 0.55, confidence=0.88)
    nested_torso = PersonBox(0.21, 0.21, 0.33, 0.42, confidence=0.52)
    dup_shifted = PersonBox(0.21, 0.22, 0.35, 0.54, confidence=0.45)
    distinct = PersonBox(0.60, 0.20, 0.72, 0.55, confidence=0.81)

    kept = deduplicate_person_boxes([nested_torso, full, dup_shifted, distinct], iou_threshold=0.50, containment_threshold=0.78)
    assert len(kept) == 2
    assert kept[0].confidence == 0.88
    assert kept[1].confidence == 0.81


def test_seated_fast_confirm_and_inherit_occupancy() -> None:
    fsm = TemporalOccupancyTracker(
        occupy_confirm_seconds=2.5,
        vacate_confirm_seconds=4.0,
        grace_period_seconds=2.0,
        seated_fast_confirm_seconds=1.0,
        seated_fast_confirm_min_conf=0.65,
    )
    # Low-confidence candidate should still wait full 2.5s
    fsm.evaluate("T1", 1, 0.42, 0.0)
    ev_low = fsm.evaluate("T1", 1, 0.42, 1.2)
    assert ev_low.occupied is False
    assert ev_low.phase == ConfirmationPhase.CONFIRMING_OCCUPIED

    # High-confidence candidate confirms cleanly at >= 1.0s
    fsm.evaluate("T2", 1, 0.78, 0.0)
    ev_fast = fsm.evaluate("T2", 1, 0.78, 1.1)
    assert ev_fast.occupied is True
    assert ev_fast.phase == ConfirmationPhase.OCCUPIED

    # Occupancy inheritance transfers cleanly across joined logical ID
    fsm.inherit_occupancy(["T2", "T3"], "T2+T3", people_count=2, now_ts=1.5)
    ev_join = fsm.evaluate("T2+T3", 2, 0.78, 1.6)
    assert ev_join.occupied is True


def test_tracker_velocity_damping_prevents_id_swap_and_occluded_seeds() -> None:
    seeds = [
        SeedTableSpec("T1", (0.20, 0.36, 0.36, 0.60), capacity=4),
        SeedTableSpec("T2", (0.64, 0.36, 0.80, 0.60), capacity=4),
    ]
    tracker = TableTracker(
        camera_id="cam_test",
        seed_tables=seeds,
        min_confirm_frames=2,
        damp_occluded_velocity=True,
        materialize_occluded_seeds=True,
    )
    # T1 & T2 initialized, then slide inward toward center
    for ts, x1, x2 in [(0.0, 0.20, 0.64), (0.5, 0.20, 0.64), (1.0, 0.26, 0.58), (1.5, 0.32, 0.52)]:
        tracks = tracker.update([_det(x1, 0.36, x1 + 0.16, 0.60), _det(x2, 0.36, x2 + 0.16, 0.60)], now_ts=ts)
    assert [t.physical_id for t in tracks] == ["T1", "T2"]

    # T2 misses detections while only T1 (left side) is visible across multiple frames
    for ts in [2.0, 2.5, 3.0, 3.5]:
        tracks = tracker.update([_det(0.32, 0.36, 0.48, 0.60)], now_ts=ts)
    by_id = {t.physical_id: t for t in tracks}
    assert by_id["T1"].state == "ACTIVE"
    assert by_id["T2"].state == "OCCLUDED"
    assert by_id["T1"].centroid_norm[0] < by_id["T2"].centroid_norm[0]

    # Separate back out -> physical IDs must NOT swap (T1 remains left, T2 remains right)
    tracks = tracker.update([_det(0.20, 0.36, 0.36, 0.60), _det(0.64, 0.36, 0.80, 0.60)], now_ts=4.0)
    by_id = {t.physical_id: t for t in tracks}
    assert by_id["T1"].centroid_norm[0] < 0.40
    assert by_id["T2"].centroid_norm[0] > 0.60


def test_seeded_table_materializes_only_when_person_occluded() -> None:
    seeds = [
        SeedTableSpec("T1", (0.15, 0.35, 0.33, 0.60), capacity=4),
        SeedTableSpec("T2", (0.65, 0.35, 0.83, 0.60), capacity=4),
    ]
    tracker = TableTracker("cam_occ", seed_tables=seeds, materialize_occluded_seeds=True)

    # Empty frame -> no phantom occluded seed tracks created when no person overlaps
    empty_tracks = tracker.update([], now_ts=0.0, person_boxes_norm=[])
    assert empty_tracks == []

    # Seated diner over T1 -> T1 materializes cleanly as OCCLUDED without waiting for YOLO table hit
    tracks = tracker.update([], now_ts=0.25, person_boxes_norm=[(0.18, 0.32, 0.30, 0.56, 0.90)])
    assert [t.physical_id for t in tracks] == ["T1"]
    assert tracks[0].state == "OCCLUDED"


def test_table_detector_additive_contour_suppresses_waiter_bridge() -> None:
    from datasets.synthetic.generator.sprites import load_anonymized_person_sprites  # noqa: E402

    canvas = np.full((720, 1280, 3), 235, dtype=np.uint8)
    # Two separate vertical tables with an anonymized standing waiter bridging the middle aisle gap
    cv2.rectangle(canvas, (540, 125), (740, 285), (105, 72, 42), -1)
    cv2.rectangle(canvas, (540, 440), (740, 600), (105, 72, 42), -1)
    standing_sprites, _ = load_anonymized_person_sprites()
    assert standing_sprites
    sprite = cv2.resize(standing_sprites[0], (66, 210))
    canvas[255:465, 607:673] = sprite

    td = TableDetector("yolov8s-seg.pt", 0.22, additive_contour_supplement=True)
    res = td.detect(canvas, include_context=True)
    assert len(res.person_boxes_norm) >= 1
    # No single combined vertical contour spanning y=0.17..0.83 should appear as a giant bridge
    assert all((t.bbox_norm[3] - t.bbox_norm[1]) < 0.45 for t in res.tables)
