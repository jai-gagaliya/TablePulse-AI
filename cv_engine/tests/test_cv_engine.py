"""Module 3 verification: Geometry, Temporal FSM, OpenCV stream probing, and genuine YOLO inference."""

from __future__ import annotations

import sys
from pathlib import Path

import cv2
import numpy as np

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from cv_engine.detector import YOLOPersonDetector
from cv_engine.geometry import PersonBox, associate_people_to_table, box_polygon_overlap_ratio
from cv_engine.pipeline import TableROI, analyze_frame_against_rois
from cv_engine.state_machine import ConfirmationPhase, TemporalOccupancyTracker
from cv_engine.stream_manager import grab_snapshot_jpeg, probe_camera_stream


def test_geometry_table_association_edge_cases() -> None:
    # Table T1 occupies [0.2, 0.3] -> [0.5, 0.7]
    table_poly = [(0.2, 0.3), (0.5, 0.3), (0.5, 0.7), (0.2, 0.7)]

    # 1. Multiple seated customers inside ROI
    seated_1 = PersonBox(0.22, 0.35, 0.32, 0.65, 0.92)
    seated_2 = PersonBox(0.36, 0.34, 0.46, 0.66, 0.89)

    # 2. Waiter standing in the aisle well outside T1
    waiter_aisle = PersonBox(0.62, 0.25, 0.72, 0.75, 0.90)

    # 3. Customer partially outside FOV at left edge of table (polygon near edge)
    edge_poly = [(0.0, 0.3), (0.2, 0.3), (0.2, 0.7), (0.0, 0.7)]
    partial_fov_guest = PersonBox(0.0, 0.38, 0.08, 0.68, 0.78)
    assert box_polygon_overlap_ratio(partial_fov_guest, edge_poly) > 0.9

    # 4. Partially obstructed guest (upper torso inside ROI, legs below ROI/occluded)
    occluded_guest = PersonBox(0.25, 0.25, 0.38, 0.85, 0.74)

    matched = associate_people_to_table([seated_1, seated_2, waiter_aisle], table_poly)
    assert len(matched) == 2

    matched_occ = associate_people_to_table([occluded_guest], table_poly)
    assert len(matched_occ) == 1


def test_temporal_fsm_waiter_vs_seated_and_temp_leave() -> None:
    tracker = TemporalOccupancyTracker(
        occupy_confirm_seconds=5.0,
        vacate_confirm_seconds=12.0,
        grace_period_seconds=6.0,
    )

    # Waiter stands near table for 3 seconds then leaves -> must stay VACANT
    for t in [0.0, 1.0, 2.0, 3.0]:
        ev = tracker.evaluate("t1", raw_people_count=1, avg_confidence=0.85, now_ts=t)
        assert ev.occupied is False
    # Leaves at t=9.5 (gap=6.5s > 6.0s configured grace)
    ev = tracker.evaluate("t1", raw_people_count=0, avg_confidence=0.0, now_ts=9.5)
    assert ev.occupied is False
    assert ev.phase == ConfirmationPhase.VACANT

    # Guests sit down at t=10.0 and stay through t=15.5 -> confirms OCCUPIED
    ev1 = tracker.evaluate("t1", raw_people_count=2, avg_confidence=0.9, now_ts=10.0)
    assert ev1.occupied is False
    assert ev1.phase == ConfirmationPhase.CONFIRMING_OCCUPIED

    ev2 = tracker.evaluate("t1", raw_people_count=2, avg_confidence=0.9, now_ts=15.5)
    assert ev2.occupied is True
    assert ev2.changed is True
    assert ev2.people_count == 2
    assert ev2.phase == ConfirmationPhase.OCCUPIED

    # Guest temporarily steps away for 5s (< 12s vacate window) then returns
    ev3 = tracker.evaluate("t1", raw_people_count=0, avg_confidence=0.0, now_ts=20.0)
    assert ev3.occupied is True
    assert ev3.phase == ConfirmationPhase.CONFIRMING_VACANT

    ev4 = tracker.evaluate("t1", raw_people_count=0, avg_confidence=0.0, now_ts=25.0)
    assert ev4.occupied is True  # still within 12s vacate window

    ev5 = tracker.evaluate("t1", raw_people_count=2, avg_confidence=0.88, now_ts=26.0)
    assert ev5.occupied is True
    assert ev5.phase == ConfirmationPhase.OCCUPIED

    # Guests permanently leave at t=40 -> confirmed vacant at t=52.5
    tracker.evaluate("t1", raw_people_count=0, avg_confidence=0.0, now_ts=40.0)
    ev_end = tracker.evaluate("t1", raw_people_count=0, avg_confidence=0.0, now_ts=52.5)
    assert ev_end.occupied is False
    assert ev_end.changed is True
    assert ev_end.phase == ConfirmationPhase.VACANT


def test_real_yolo_detection_and_video_stream(tmp_path: Path) -> None:
    """Verify genuine Ultralytics YOLO inference + OpenCV VideoCapture on a real photograph/video."""
    import ultralytics

    assets_dir = Path(ultralytics.__file__).parent / "assets"
    zidane = assets_dir / "zidane.jpg"
    bus = assets_dir / "bus.jpg"
    img_path = zidane if zidane.exists() else bus
    assert img_path.exists(), f"Expected ultralytics bundled sample image in {assets_dir}"

    frame = cv2.imread(str(img_path))
    assert frame is not None
    h, w = frame.shape[:2]

    # Create a real MP4 video file with people frames followed by empty frames
    video_path = tmp_path / "dining_sample.mp4"
    writer = cv2.VideoWriter(str(video_path), cv2.VideoWriter_fourcc(*"mp4v"), 5.0, (w, h))
    for _ in range(5):
        writer.write(frame)
    empty_frame = np.full((h, w, 3), 235, dtype=np.uint8)
    for _ in range(5):
        writer.write(empty_frame)
    writer.release()

    # Probe and snapshot using stream_manager
    probe = probe_camera_stream(str(video_path))
    assert probe.connected is True
    assert probe.width == w and probe.height == h

    bad_probe = probe_camera_stream("rtsp://invalid:pass@127.0.0.1:59999/nonexistent")
    assert bad_probe.connected is False

    snap = grab_snapshot_jpeg(str(video_path))
    assert snap is not None and len(snap) > 1000

    # Run genuine YOLO person detection + ROI + temporal confirmation
    detector = YOLOPersonDetector(model_path="yolov8n.pt", confidence_threshold=0.35)
    people = detector.detect_people(frame)
    assert len(people) >= 1, "YOLO should detect at least 1 person in bundled asset"

    # Define a table ROI covering where the detected person is, and an empty corner ROI
    p0 = people[0]
    cx, cy = p0.center
    table_occupied_roi = TableROI(
        table_id="tbl_occ",
        table_number="T1",
        polygon=[
            (max(0.0, cx - 0.15), max(0.0, cy - 0.2)),
            (min(1.0, cx + 0.15), max(0.0, cy - 0.2)),
            (min(1.0, cx + 0.15), min(1.0, cy + 0.2)),
            (max(0.0, cx - 0.15), min(1.0, cy + 0.2)),
        ],
    )
    table_empty_roi = TableROI(
        table_id="tbl_empty",
        table_number="T2",
        polygon=[(0.0, 0.0), (0.05, 0.0), (0.05, 0.05), (0.0, 0.05)],
    )

    tracker = TemporalOccupancyTracker(occupy_confirm_seconds=2.0, vacate_confirm_seconds=3.0)
    _, evals1 = analyze_frame_against_rois(frame, detector, [table_occupied_roi, table_empty_roi], tracker, now_ts=0.0)
    assert evals1[0].occupied is False  # confirming
    _, evals2 = analyze_frame_against_rois(frame, detector, [table_occupied_roi, table_empty_roi], tracker, now_ts=2.5)
    assert evals2[0].occupied is True
    assert evals2[0].people_count >= 1
    assert evals2[1].occupied is False

    # Feed empty frame -> confirms vacant after 3.0s
    analyze_frame_against_rois(empty_frame, detector, [table_occupied_roi, table_empty_roi], tracker, now_ts=10.0)
    _, evals4 = analyze_frame_against_rois(empty_frame, detector, [table_occupied_roi, table_empty_roi], tracker, now_ts=13.5)
    assert evals4[0].occupied is False
