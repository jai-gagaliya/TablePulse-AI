"""End-to-end Computer Vision occupancy pipeline connecting OpenCV + YOLO -> Backend API."""

from __future__ import annotations

import argparse
import logging
import os
import threading
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

import cv2
import httpx
import numpy as np

from .config import CVConfig
from .detector import YOLOPersonDetector
from .geometry import (
    OccupancySensitivity,
    Point,
    PersonBox,
    assign_people_to_tables,
)
from .layout_intelligence import LayoutEvent, LogicalTableState
from .multi_cam_layout import (
    MultiCameraLayoutCoordinator,
    PhysicalOccupancyAttribution,
    attribute_physical_occupancy,
)
from .state_machine import TableEvaluation, TemporalOccupancyTracker
from .stream_manager import open_camera_capture
from .table_detector import TableDetector

logger = logging.getLogger(__name__)


@dataclass
class TableROI:
    table_id: str
    table_number: str
    polygon: List[Point]
    initial_occupied: bool = False
    initial_people_count: int = 0


def parse_table_rois(raw_tables: Sequence[Dict[str, Any]]) -> List[TableROI]:
    rois: List[TableROI] = []
    for t in raw_tables:
        pts = t.get("occupancy_region")
        if not pts or len(pts) < 3:
            continue
        poly: List[Point] = [(float(p["x"]), float(p["y"])) for p in pts]
        rois.append(
            TableROI(
                table_id=t["id"],
                table_number=t.get("table_number", t["id"]),
                polygon=poly,
            )
        )
    return rois


def analyze_frame_against_rois(
    frame_bgr: np.ndarray,
    detector: YOLOPersonDetector,
    rois: Sequence[TableROI],
    tracker: TemporalOccupancyTracker,
    now_ts: float,
    min_overlap_ratio: float = 0.24,
    sensitivity: OccupancySensitivity = OccupancySensitivity.BALANCED,
    posture_filter: bool = True,
) -> Tuple[List[PersonBox], List[TableEvaluation]]:
    """
    Run YOLO person detection on one frame, perform 1-to-1 person-to-table ROI assignment,
    and update the temporal confirmation FSM per table.
    """
    people = detector.detect_people(frame_bgr)
    table_polys = {roi.table_id: roi.polygon for roi in rois}
    assignments = assign_people_to_tables(
        people=people,
        table_polygons=table_polys,
        min_overlap_ratio=min_overlap_ratio,
        sensitivity=sensitivity,
        posture_filter=posture_filter,
    )
    evaluations: List[TableEvaluation] = []
    for roi in rois:
        matched = assignments.get(roi.table_id, [])
        avg_conf = sum(p.confidence for p in matched) / len(matched) if matched else 0.0
        ev = tracker.evaluate(
            table_id=roi.table_id,
            raw_people_count=len(matched),
            avg_confidence=avg_conf,
            now_ts=now_ts,
        )
        evaluations.append(ev)
    return people, evaluations


class CameraPipelineWorker:
    """
    Runs continuous frame analysis for one camera (RTSP or looping/single video file)
    and pushes occupancy updates to the FastAPI backend.
    """

    def __init__(
        self,
        camera_id: str,
        stream_url: str,
        source_type: str,
        rois: List[TableROI],
        detector: YOLOPersonDetector,
        config: CVConfig,
        on_batch: Optional[Callable[[str, List[PersonBox], List[TableEvaluation], Tuple[int, int]], None]] = None,
        on_health: Optional[Callable[[str, str, Optional[str]], None]] = None,
        loop_video_file: bool = True,
        table_detector: Optional[TableDetector] = None,
        layout_coordinator: Optional[MultiCameraLayoutCoordinator] = None,
        on_layout: Optional[
            Callable[
                [str, List[LogicalTableState], List[LayoutEvent], Dict[str, PhysicalOccupancyAttribution]],
                List[TableROI],
            ]
        ] = None,
    ) -> None:
        self.camera_id = camera_id
        self.stream_url = stream_url
        self.source_type = source_type
        self.rois = rois
        self.detector = detector
        self.config = config
        self.on_batch = on_batch
        self.on_health = on_health
        self.loop_video_file = loop_video_file
        self.table_detector = table_detector
        self.layout_coordinator = layout_coordinator
        self.on_layout = on_layout

        self.tracker = TemporalOccupancyTracker(
            occupy_confirm_seconds=config.occupy_confirm_seconds,
            vacate_confirm_seconds=config.vacate_confirm_seconds,
            grace_period_seconds=config.grace_period_seconds,
            confirm_grace_seconds=config.confirm_grace_seconds,
        )
        self._state_lock = threading.RLock()
        self._stop_event = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self._latest_jpeg: Optional[bytes] = None
        self._latest_lock = threading.Lock()
        self._last_person_boxes: List[PersonBox] = []

    def update_rois(
        self,
        rois: List[TableROI],
        occupy_confirm_seconds: float,
        vacate_confirm_seconds: float,
        grace_period_seconds: float,
    ) -> None:
        with self._state_lock:
            self.rois = rois
            self.tracker.update_timings(occupy_confirm_seconds, vacate_confirm_seconds, grace_period_seconds)

    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._stop_event.clear()
        self._thread = threading.Thread(target=self._run_loop, name=f"cv-{self.camera_id}", daemon=True)
        self._thread.start()

    def stop(self, timeout: float = 5.0) -> None:
        self._stop_event.set()
        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=timeout)

    def is_running(self) -> bool:
        return bool(self._thread and self._thread.is_alive() and not self._stop_event.is_set())

    def get_latest_annotated_jpeg(self) -> Optional[bytes]:
        with self._latest_lock:
            return self._latest_jpeg

    def _encode_preview(self, frame: np.ndarray, people: List[PersonBox]) -> None:
        """Render non-identifying bounding boxes + table ROI polygons in memory for admin preview."""
        vis = frame.copy()
        h, w = vis.shape[:2]
        if w > 960 and w > 0:
            scale = 960 / float(w)
            vis = cv2.resize(vis, (960, int(h * scale)), interpolation=cv2.INTER_AREA)
            h, w = vis.shape[:2]

        for roi in self.rois:
            pts = np.array([[int(px * w), int(py * h)] for px, py in roi.polygon], dtype=np.int32)
            if len(pts) >= 3:
                cv2.polylines(vis, [pts], isClosed=True, color=(37, 99, 235), thickness=2)
                cv2.putText(
                    vis,
                    roi.table_number,
                    tuple(pts[0]),
                    cv2.FONT_HERSHEY_SIMPLEX,
                    0.55,
                    (37, 99, 235),
                    2,
                )

        for p in people:
            x1, y1, x2, y2 = int(p.x1 * w), int(p.y1 * h), int(p.x2 * w), int(p.y2 * h)
            cv2.rectangle(vis, (x1, y1), (x2, y2), (16, 185, 129), 2)
            cv2.putText(
                vis,
                f"person {p.confidence:.2f}",
                (x1, max(16, y1 - 6)),
                cv2.FONT_HERSHEY_SIMPLEX,
                0.45,
                (16, 185, 129),
                1,
            )

        ok, buf = cv2.imencode(".jpg", vis, [int(cv2.IMWRITE_JPEG_QUALITY), 80])
        if ok:
            with self._latest_lock:
                self._latest_jpeg = bytes(buf)

    def _push_health(self, status: str, message: Optional[str]) -> None:
        if self.on_health:
            self.on_health(self.camera_id, status, message)
            return
        if not self.config.cv_ingest_token:
            return
        try:
            httpx.post(
                f"{self.config.backend_url}/api/cv/camera-health",
                headers={"X-CV-Token": self.config.cv_ingest_token},
                json={
                    "camera_id": self.camera_id,
                    "status": status,
                    "message": message,
                    "timestamp": datetime.now(timezone.utc).isoformat(),
                },
                timeout=5.0,
            )
        except Exception as exc:
            logger.warning("Failed to push camera health for %s: %s", self.camera_id, exc)

    def _push_batch(
        self,
        people: List[PersonBox],
        evals: List[TableEvaluation],
        dims: Tuple[int, int],
    ) -> None:
        if self.on_batch:
            self.on_batch(self.camera_id, people, evals, dims)
            return
        if not self.config.cv_ingest_token:
            return
        try:
            httpx.post(
                f"{self.config.backend_url}/api/cv/update",
                headers={"X-CV-Token": self.config.cv_ingest_token},
                json={
                    "camera_id": self.camera_id,
                    "timestamp": datetime.now(timezone.utc).isoformat(),
                    "frame_width": dims[0],
                    "frame_height": dims[1],
                    "person_boxes": [p.to_list() for p in people],
                    "tables": [
                        {
                            "table_id": ev.table_id,
                            "occupied": ev.occupied,
                            "people_count": ev.people_count,
                            "confidence": round(ev.confidence, 3),
                            "reason": ev.reason,
                        }
                        for ev in evals
                    ],
                },
                timeout=5.0,
            )
        except Exception as exc:
            logger.warning("Failed to push CV batch for %s: %s", self.camera_id, exc)

    def _run_loop(self) -> None:
        frame_interval = 1.0 / max(0.5, self.config.target_fps)
        try:
            sensitivity = OccupancySensitivity(self.config.occupancy_sensitivity)
        except ValueError:
            sensitivity = OccupancySensitivity.BALANCED
        reported_connected = False

        while not self._stop_event.is_set():
            cap = open_camera_capture(self.stream_url, source_type=self.source_type)
            if not cap.isOpened():
                cap.release()
                self._push_health("DISCONNECTED", "Unable to open camera stream; retrying...")
                reported_connected = False
                self._stop_event.wait(3.0)
                continue

            video_fps = float(cap.get(cv2.CAP_PROP_FPS) or 0.0)
            if video_fps <= 1.0 or video_fps > 120.0:
                video_fps = 25.0

            last_process_ts = 0.0
            last_layout_ts = 0.0
            last_layout_signature: Tuple[Tuple[str, float, float, float, float, str], ...] = ()
            ended_nonloop_video = False
            try:
                while not self._stop_event.is_set():
                    now = time.monotonic()

                    if self.source_type == "video_file":
                        if last_process_ts > 0.0 and (now - last_process_ts) < frame_interval:
                            time.sleep(min(0.02, frame_interval - (now - last_process_ts)))
                            continue
                        # Advance video file proportionally to real elapsed time so playback is not slowed down
                        if last_process_ts > 0.0:
                            frames_to_skip = min(60, max(0, int(round((now - last_process_ts) * video_fps)) - 1))
                            for _ in range(frames_to_skip):
                                if not cap.grab():
                                    break
                        ok, frame = cap.read()
                        if not ok or frame is None:
                            if self.loop_video_file:
                                cap.set(cv2.CAP_PROP_POS_FRAMES, 0)
                                ok2, frame2 = cap.read()
                                if ok2 and frame2 is not None:
                                    frame = frame2
                                else:
                                    self._push_health("ERROR", "Video file ended or unreadable")
                                    reported_connected = False
                                    break
                            else:
                                self._push_health("DISCONNECTED", "Video file playback completed")
                                reported_connected = False
                                ended_nonloop_video = True
                                break
                    else:
                        # Live RTSP/HTTP stream: continuously grab to drain decode buffer between inferences
                        if not cap.grab():
                            self._push_health("DISCONNECTED", "Camera stream interrupted")
                            reported_connected = False
                            break
                        if last_process_ts > 0.0 and (now - last_process_ts) < frame_interval:
                            time.sleep(0.005)
                            continue
                        ok, frame = cap.retrieve()
                        if not ok or frame is None:
                            self._push_health("DISCONNECTED", "Failed to retrieve decoded frame")
                            reported_connected = False
                            break

                    frame_ts = time.monotonic()

                    if not reported_connected:
                        self._push_health("CONNECTED", None)
                        reported_connected = True

                    h, w = frame.shape[:2]
                    with self._state_lock:
                        people, evals = analyze_frame_against_rois(
                            frame_bgr=frame,
                            detector=self.detector,
                            rois=list(self.rois),
                            tracker=self.tracker,
                            now_ts=frame_ts,
                            min_overlap_ratio=self.config.min_overlap_ratio,
                            sensitivity=sensitivity,
                            posture_filter=self.config.posture_filter_enabled,
                        )

                    # Autonomous physical table detection, tracking & dynamic floor-plan updates
                    if (
                        self.config.autonomous_layout_enabled
                        and self.table_detector is not None
                        and self.layout_coordinator is not None
                        and (frame_ts - last_layout_ts) >= max(0.4, self.config.layout_scan_interval_seconds)
                    ):
                        last_layout_ts = frame_ts
                        try:
                            table_frame = self.table_detector.detect(frame, include_context=True)
                            p_norm = [(p.x1, p.y1, p.x2, p.y2, p.confidence) for p in people]
                            logical_tables, layout_events = self.layout_coordinator.process_camera_frame(
                                self.camera_id,
                                table_frame.tables,
                                now_ts=frame_ts,
                                person_boxes_norm=p_norm,
                            )
                            attrs = (
                                {
                                    lt.logical_id: attribute_physical_occupancy(lt, people, sensitivity)
                                    for lt in logical_tables
                                }
                                if logical_tables
                                else {}
                            )
                            sig = tuple(
                                (
                                    lt.logical_id,
                                    round(lt.floor_x, 1),
                                    round(lt.floor_y, 1),
                                    round(lt.floor_w, 1),
                                    round(lt.floor_h, 1),
                                    f"{lt.layout_state}:{'U' if attrs.get(lt.logical_id) and attrs[lt.logical_id].uncertain else 'C'}",
                                )
                                for lt in logical_tables
                            )
                            if logical_tables and (layout_events or sig != last_layout_signature):
                                last_layout_signature = sig
                                if self.on_layout:
                                    updated_rois = self.on_layout(self.camera_id, logical_tables, layout_events, attrs)
                                    if updated_rois:
                                        with self._state_lock:
                                            self.tracker.prune_tables({r.table_id for r in updated_rois})
                                            for r in updated_rois:
                                                if r.initial_occupied and r.initial_people_count > 0:
                                                    self.tracker.seed_occupied(
                                                        r.table_id, r.initial_people_count, frame_ts
                                                    )
                                            self.rois = updated_rois
                        except Exception as exc:
                            logger.warning("Autonomous layout scan failed for %s: %s", self.camera_id, exc)

                    # Record completion timestamp after Frame-0 model warmup so Frame 1 doesn't skip past short videos
                    last_process_ts = time.monotonic()
                    self._last_person_boxes = people
                    self._encode_preview(frame, people)
                    self._push_batch(people, evals, (w, h))
            except Exception as exc:
                logger.exception("Unhandled error in CV worker for %s: %s", self.camera_id, exc)
                self._push_health("ERROR", str(exc))
            finally:
                cap.release()
            if ended_nonloop_video:
                break
            if not self._stop_event.is_set():
                self._stop_event.wait(2.0)


def main() -> None:
    """Standalone CLI runner for a configured camera in the backend."""
    parser = argparse.ArgumentParser(description="TablePulse AI Computer Vision Worker")
    parser.add_argument("--camera-id", required=True, help="Camera ID registered in the backend")
    parser.add_argument("--backend-url", default=os.getenv("BACKEND_URL", "http://127.0.0.1:8000"))
    parser.add_argument("--cv-token", default=os.getenv("CV_INGEST_TOKEN", ""))
    args = parser.parse_args()

    logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
    if not args.cv_token:
        raise SystemExit("CV_INGEST_TOKEN or --cv-token is required.")

    resp = httpx.get(
        f"{args.backend_url}/api/cv/camera-config/{args.camera_id}",
        headers={"X-CV-Token": args.cv_token},
        timeout=10.0,
    )
    resp.raise_for_status()
    cam_cfg = resp.json()

    cfg = CVConfig(
        model_name=str(cam_cfg.get("yolo_model", "yolov8s.pt")),
        backend_url=args.backend_url,
        cv_ingest_token=args.cv_token,
        target_fps=float(cam_cfg.get("fps_target", 4.0)),
        occupy_confirm_seconds=float(cam_cfg.get("occupy_confirm_seconds", 5.0)),
        vacate_confirm_seconds=float(cam_cfg.get("vacate_confirm_seconds", 12.0)),
        grace_period_seconds=float(cam_cfg.get("grace_period_seconds", 6.0)),
    )
    detector = YOLOPersonDetector(model_path=cfg.model_name, confidence_threshold=cfg.confidence_threshold)
    rois = parse_table_rois(cam_cfg.get("tables", []))

    worker = CameraPipelineWorker(
        camera_id=args.camera_id,
        stream_url=cam_cfg["stream_url"],
        source_type=cam_cfg.get("source_type", "rtsp"),
        rois=rois,
        detector=detector,
        config=cfg,
    )
    worker.start()
    logger.info("CV worker running for camera %s with %d table ROIs. Press Ctrl+C to stop.", args.camera_id, len(rois))
    try:
        while True:
            time.sleep(1.0)
    except KeyboardInterrupt:
        logger.info("Stopping CV worker...")
        worker.stop()


if __name__ == "__main__":
    main()
