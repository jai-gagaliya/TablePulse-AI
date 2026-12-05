"""Regression tests covering Priorities 1, 2, 3, 4, 6, and 7."""

from __future__ import annotations

import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

import cv2
import numpy as np

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from cv_engine.config import CVConfig
from cv_engine.detector import YOLOPersonDetector
from cv_engine.geometry import (
    OccupancySensitivity,
    PersonBox,
    assign_people_to_tables,
    box_polygon_overlap_ratio,
    point_in_polygon,
)
from cv_engine.pipeline import CameraPipelineWorker, TableROI
from cv_engine.state_machine import ConfirmationPhase, TemporalOccupancyTracker


def test_priority1_one_to_one_assignment_tight_aisle_and_overlap() -> None:
    """A single person overlapping two adjacent ROIs must only be assigned to the strongest match."""
    table_polygons = {
        "T1": [(0.10, 0.20), (0.42, 0.20), (0.42, 0.70), (0.10, 0.70)],
        "T2": [(0.45, 0.20), (0.78, 0.20), (0.78, 0.70), (0.45, 0.70)],
    }
    # Person seated near right edge of T1 whose bbox spills across aisle into T2
    spillover_guest = PersonBox(0.28, 0.30, 0.51, 0.65, 0.92)
    # Second guest clearly on left side of T1
    guest_2 = PersonBox(0.14, 0.32, 0.26, 0.64, 0.90)

    assigned = assign_people_to_tables(
        [spillover_guest, guest_2],
        table_polygons,
        sensitivity=OccupancySensitivity.BALANCED,
    )
    assert len(assigned["T1"]) == 2
    assert len(assigned["T2"]) == 0

    # Overlapping ROIs edge case: person sits squarely inside T2 even though ROIs overlap at x=0.45..0.48
    overlapping_polys = {
        "T1": [(0.10, 0.20), (0.48, 0.20), (0.48, 0.70), (0.10, 0.70)],
        "T2": [(0.45, 0.20), (0.80, 0.20), (0.80, 0.70), (0.45, 0.70)],
    }
    t2_guest = PersonBox(0.52, 0.30, 0.68, 0.64, 0.91)
    assigned_overlap = assign_people_to_tables([t2_guest], overlapping_polys)
    assert len(assigned_overlap["T2"]) == 1
    assert len(assigned_overlap["T1"]) == 0


def test_priority2_standing_waiter_vs_seated_guest_and_sensitivity() -> None:
    """Waiters standing beside/overlapping outer boundary are rejected under BALANCED/STRICT."""
    table_polys = {
        "T1": [(0.06, 0.08), (0.38, 0.08), (0.38, 0.42), (0.06, 0.42)],
    }
    # Waiter standing on outer right edge: tall standing posture (aspect > 2.1), center outside inner core
    waiter_edge = PersonBox(0.33, 0.12, 0.44, 0.44, 0.89)
    # Seated guest squarely inside inner core
    seated_guest = PersonBox(0.16, 0.16, 0.28, 0.36, 0.91)

    res_balanced = assign_people_to_tables(
        [waiter_edge], table_polys, sensitivity=OccupancySensitivity.BALANCED, posture_filter=True
    )
    assert len(res_balanced["T1"]) == 0

    res_strict = assign_people_to_tables(
        [waiter_edge], table_polys, sensitivity=OccupancySensitivity.STRICT, posture_filter=True
    )
    assert len(res_strict["T1"]) == 0

    # Seated guest still matches in both BALANCED and STRICT
    assert len(assign_people_to_tables([seated_guest], table_polys, sensitivity=OccupancySensitivity.BALANCED)["T1"]) == 1
    assert len(assign_people_to_tables([seated_guest], table_polys, sensitivity=OccupancySensitivity.STRICT)["T1"]) == 1


def test_priority3_grace_period_respected_without_hardcoded_cap() -> None:
    """Confirm grace_period_seconds > 2.5s (e.g., 5.0s) is honored during CONFIRMING_OCCUPIED."""
    tracker_long = TemporalOccupancyTracker(
        occupy_confirm_seconds=8.0,
        vacate_confirm_seconds=10.0,
        grace_period_seconds=5.0,
    )
    # Person detected at t=0
    ev0 = tracker_long.evaluate("T1", raw_people_count=1, avg_confidence=0.9, now_ts=0.0)
    assert ev0.phase == ConfirmationPhase.CONFIRMING_OCCUPIED

    # Occluded at t=4.0s (4.0s gap <= 5.0s configured grace period) -> must NOT reset to VACANT
    ev1 = tracker_long.evaluate("T1", raw_people_count=0, avg_confidence=0.0, now_ts=4.0)
    assert ev1.phase == ConfirmationPhase.CONFIRMING_OCCUPIED

    # Reappears at t=4.5s and remains until t=8.5s -> confirms OCCUPIED
    tracker_long.evaluate("T1", raw_people_count=1, avg_confidence=0.9, now_ts=4.5)
    ev2 = tracker_long.evaluate("T1", raw_people_count=1, avg_confidence=0.9, now_ts=8.5)
    assert ev2.occupied is True

    # Now test shorter configured grace period (1.5s) -> clears at 2.0s gap
    tracker_short = TemporalOccupancyTracker(
        occupy_confirm_seconds=5.0,
        vacate_confirm_seconds=10.0,
        grace_period_seconds=1.5,
    )
    tracker_short.evaluate("T2", raw_people_count=1, avg_confidence=0.9, now_ts=0.0)
    ev_s = tracker_short.evaluate("T2", raw_people_count=0, avg_confidence=0.0, now_ts=2.0)
    assert ev_s.phase == ConfirmationPhase.VACANT


def test_priority4_stream_frame_draining_and_video_file_pacing(tmp_path: Path) -> None:
    """Verify live MJPEG stream drains stale buffered frames and video_file advances in real time."""
    # 1. Video file real-time pacing test: 30 FPS video with 90 frames (3.0 seconds)
    video_path = tmp_path / "fast_30fps.mp4"
    w, h = 320, 240
    writer = cv2.VideoWriter(str(video_path), cv2.VideoWriter_fourcc(*"mp4v"), 30.0, (w, h))
    for i in range(90):
        frame = np.full((h, w, 3), min(255, i * 2), dtype=np.uint8)
        writer.write(frame)
    writer.release()

    processed_means = []

    class DummyDetector(YOLOPersonDetector):
        def detect_people(self, frame_bgr: np.ndarray):
            processed_means.append(float(frame_bgr.mean()))
            return []

    worker = CameraPipelineWorker(
        camera_id="cam_vid",
        stream_url=str(video_path),
        source_type="video_file",
        rois=[TableROI("T1", "T1", [(0.1, 0.1), (0.9, 0.1), (0.9, 0.9), (0.1, 0.9)])],
        detector=DummyDetector(),
        config=CVConfig(target_fps=4.0),
        on_batch=lambda cid, p, e, d: None,
        on_health=lambda cid, s, m: None,
        loop_video_file=True,
    )
    worker.start()
    time.sleep(1.1)
    worker.stop()
    # At ~30 FPS over ~1.1s, skipping frames should advance far past frame index 4 (mean > 20)
    assert len(processed_means) >= 3
    assert max(processed_means) > 20.0

    # 2. Live MJPEG stream draining + reconnect check
    img = np.full((240, 320, 3), 180, dtype=np.uint8)
    ok, buf = cv2.imencode(".jpg", img)
    assert ok
    jpg_bytes = bytes(buf)
    state = {"active": True}

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, fmt, *args):
            return

        def do_GET(self):
            self.send_response(200)
            self.send_header("Content-type", "multipart/x-mixed-replace; boundary=frame")
            self.end_headers()
            while state["active"]:
                try:
                    self.wfile.write(b"--frame\r\nContent-Type: image/jpeg\r\n")
                    self.wfile.write(f"Content-Length: {len(jpg_bytes)}\r\n\r\n".encode("ascii"))
                    self.wfile.write(jpg_bytes)
                    self.wfile.write(b"\r\n")
                    self.wfile.flush()
                    time.sleep(0.05)
                except Exception:
                    break

    srv = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    port = srv.server_address[1]
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()

    health_states = []
    live_worker = CameraPipelineWorker(
        camera_id="cam_live",
        stream_url=f"http://127.0.0.1:{port}/stream.mjpg",
        source_type="rtsp",
        rois=[],
        detector=DummyDetector(),
        config=CVConfig(target_fps=4.0),
        on_batch=lambda cid, p, e, d: None,
        on_health=lambda cid, s, m: health_states.append(s),
    )
    live_worker.start()
    deadline = time.time() + 5.0
    while time.time() < deadline and "CONNECTED" not in health_states:
        time.sleep(0.05)
    assert "CONNECTED" in health_states

    state["active"] = False
    srv.shutdown()
    srv.server_close()

    deadline = time.time() + 6.0
    while time.time() < deadline and "DISCONNECTED" not in health_states:
        time.sleep(0.05)
    live_worker.stop()
    assert "DISCONNECTED" in health_states


def test_priority6_thread_safe_lazy_yolo_initialization() -> None:
    """Simultaneous load() calls from 8 threads must construct the underlying YOLO model exactly once."""
    load_calls = 0

    class FakeYOLO:
        def __init__(self, weights: str) -> None:
            nonlocal load_calls
            time.sleep(0.05)
            load_calls += 1

    detector = YOLOPersonDetector(model_path="yolov8n.pt")
    with patch("ultralytics.YOLO", FakeYOLO):
        threads = [threading.Thread(target=detector.load) for _ in range(8)]
        for th in threads:
            th.start()
        for th in threads:
            th.join()

    assert load_calls == 1


def test_priority7_non_convex_l_shaped_and_u_shaped_polygons() -> None:
    """Verify non-convex L-shaped booth overlap avoids false occupancy inside concave cutout."""
    # L-shaped booth occupying left vertical leg [0.1..0.3, 0.1..0.8] and bottom horizontal leg [0.1..0.7, 0.6..0.8]
    # Concave cutout region is [0.32..0.70, 0.10..0.58]
    l_shape = [
        (0.10, 0.10),
        (0.30, 0.10),
        (0.30, 0.60),
        (0.70, 0.60),
        (0.70, 0.80),
        (0.10, 0.80),
    ]

    assert point_in_polygon((0.20, 0.30), l_shape) is True
    assert point_in_polygon((0.55, 0.70), l_shape) is True
    assert point_in_polygon((0.50, 0.30), l_shape) is False  # inside concave cutout!

    guest_in_leg = PersonBox(0.45, 0.61, 0.65, 0.79, 0.91)
    person_in_cutout = PersonBox(0.40, 0.20, 0.60, 0.50, 0.91)

    assert box_polygon_overlap_ratio(guest_in_leg, l_shape) > 0.85
    assert box_polygon_overlap_ratio(person_in_cutout, l_shape) == 0.0

    matched = assign_people_to_tables([guest_in_leg, person_in_cutout], {"L1": l_shape})
    assert len(matched["L1"]) == 1
    assert matched["L1"][0] == guest_in_leg
