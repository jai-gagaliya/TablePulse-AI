"""Isolated video-testing service for running the production CV engine on uploaded test footage.

Strictly separated from live CCTV cameras and production database schema:
- Stores uploaded test clips in data/test_videos/ (gitignored) with explicit delete controls.
- Runs the exact same YOLOPersonDetector, assign_people_to_tables, and TemporalOccupancyTracker
  pipeline used by live cameras.
- Supports MP4, AVI, MOV, and MKV uploads, annotated frame streaming, live table state updates,
  and occupancy timeline recording.
"""

from __future__ import annotations

import json
import logging
import os
import statistics
import sys
import threading
import time
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

import cv2
import numpy as np

ROOT_DIR = Path(__file__).resolve().parents[3]
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from cv_engine.detector import YOLOPersonDetector
from cv_engine.geometry import OccupancySensitivity, PersonBox, assign_people_to_tables
from cv_engine.layout_intelligence import LayoutStateEngine, LogicalTableState
from cv_engine.multi_cam_layout import attribute_physical_occupancy
from cv_engine.pipeline import TableROI
from cv_engine.state_machine import TemporalOccupancyTracker
from cv_engine.table_detector import TableDetector
from cv_engine.table_tracker import PhysicalTableTrack, SeedTableSpec, TableTracker

from ..services.ws_manager import WebSocketManager

logger = logging.getLogger(__name__)

ALLOWED_VIDEO_EXTENSIONS = {".mp4", ".avi", ".mov", ".mkv", ".webm"}
TEST_VIDEOS_DIR = ROOT_DIR / "data" / "test_videos"
VIDEO_OWNERS_FILE = TEST_VIDEOS_DIR / ".video_owners.json"


@dataclass
class VideoMetadata:
    id: str
    filename: str
    path: Path
    size_bytes: int
    width: int
    height: int
    fps: float
    frame_count: int
    duration_seconds: float
    uploaded_at: str
    restaurant_id: Optional[str] = None


@dataclass
class VideoTestTableState:
    table_id: str
    table_number: str
    polygon: List[Dict[str, float]]
    status: str = "AVAILABLE"  # AVAILABLE | OCCUPIED | NEEDS_CLEANING
    people_count: int = 0
    confidence: float = 0.0
    phase: str = "VACANT"
    reason: str = "initial"


@dataclass
class VideoTestSession:
    session_id: str
    video_id: str
    restaurant_id: str
    model_name: str
    confidence_threshold: float
    occupy_confirm_seconds: float
    vacate_confirm_seconds: float
    grace_period_seconds: float
    sensitivity: str
    playback_speed: float
    autonomous_layout: bool = False
    enable_contour_supplement: bool = False
    tables: Dict[str, VideoTestTableState] = field(default_factory=dict)
    logical_tables: List[Dict[str, Any]] = field(default_factory=list)
    timeline: List[Dict[str, Any]] = field(default_factory=list)
    layout_events: List[Dict[str, Any]] = field(default_factory=list)
    running: bool = False
    completed: bool = False
    error: Optional[str] = None
    frames_processed: int = 0
    total_frames: int = 0
    detected_people_last: int = 0
    detected_people_peak: int = 0
    processing_fps: float = 0.0
    avg_latency_ms: float = 0.0
    table_avg_latency_ms: float = 0.0
    join_confidence: float = 0.0
    latencies_ms: List[float] = field(default_factory=list)
    table_latencies_ms: List[float] = field(default_factory=list)
    confidences: List[float] = field(default_factory=list)
    latest_original_jpeg: Optional[bytes] = None
    latest_annotated_jpeg: Optional[bytes] = None
    _stop_event: threading.Event = field(default_factory=threading.Event)
    _thread: Optional[threading.Thread] = None
    _lock: threading.Lock = field(default_factory=threading.Lock)


class VideoTestingService:
    """Manages isolated test video uploads, ROI editing frames, and live CV test runs."""

    def __init__(self, ws_manager: WebSocketManager) -> None:
        self._ws = ws_manager
        self._videos: Dict[str, VideoMetadata] = {}
        self._regions_by_video: Dict[str, List[Dict[str, Any]]] = {}
        self._sessions: Dict[str, VideoTestSession] = {}
        self._detectors: Dict[str, YOLOPersonDetector] = {}
        self._table_detectors: Dict[str, TableDetector] = {}
        self._lock = threading.Lock()
        TEST_VIDEOS_DIR.mkdir(parents=True, exist_ok=True)
        self._scan_existing_videos()

    def _load_owners(self) -> Dict[str, Dict[str, Any]]:
        if not VIDEO_OWNERS_FILE.exists():
            return {}
        try:
            data = json.loads(VIDEO_OWNERS_FILE.read_text(encoding="utf-8"))
            return data if isinstance(data, dict) else {}
        except Exception:
            return {}

    def _save_owners(self, owners: Dict[str, Dict[str, Any]]) -> None:
        try:
            VIDEO_OWNERS_FILE.write_text(json.dumps(owners, indent=2), encoding="utf-8")
            os.chmod(VIDEO_OWNERS_FILE, 0o600)
        except OSError:
            logger.warning("Unable to persist video ownership manifest")

    def _scan_existing_videos(self) -> None:
        """Index any pre-existing test videos under data/test_videos/ while restoring ownership."""
        owners = self._load_owners()
        changed = False
        existing_filenames = set()
        for p in sorted(TEST_VIDEOS_DIR.iterdir()):
            if p.is_file() and p.suffix.lower() in ALLOWED_VIDEO_EXTENSIONS:
                existing_filenames.add(p.name)
                entry = owners.get(p.name)
                vid_id = str(entry["id"]) if entry and entry.get("id") else f"vid_{p.stem[:12]}"
                meta = self._probe_file(p, vid_id=vid_id)
                if meta:
                    if entry:
                        meta.restaurant_id = entry.get("restaurant_id")
                    self._videos[meta.id] = meta
        for fname in list(owners.keys()):
            if fname not in existing_filenames:
                owners.pop(fname, None)
                changed = True
        if changed:
            self._save_owners(owners)

    def _probe_file(self, path: Path, vid_id: str) -> Optional[VideoMetadata]:
        cap = cv2.VideoCapture(str(path))
        try:
            if not cap.isOpened():
                return None
            w = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH) or 0)
            h = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT) or 0)
            fps = float(cap.get(cv2.CAP_PROP_FPS) or 0.0)
            cnt = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
            dur = (cnt / fps) if (fps > 0 and cnt > 0) else 0.0
            return VideoMetadata(
                id=vid_id,
                filename=path.name,
                path=path,
                size_bytes=path.stat().st_size,
                width=w,
                height=h,
                fps=round(fps, 2),
                frame_count=cnt,
                duration_seconds=round(dur, 2),
                uploaded_at=datetime.now(timezone.utc).isoformat(),
            )
        finally:
            cap.release()

    @staticmethod
    def _is_video_visible(meta: VideoMetadata, restaurant_id: Optional[str]) -> bool:
        if restaurant_id is None or meta.restaurant_id is None:
            return True
        return meta.restaurant_id == restaurant_id

    def list_videos(self, restaurant_id: Optional[str] = None) -> List[Dict[str, Any]]:
        with self._lock:
            out = []
            for v in self._videos.values():
                if not v.path.exists() or not self._is_video_visible(v, restaurant_id):
                    continue
                out.append(
                    {
                        "id": v.id,
                        "filename": v.filename,
                        "size_bytes": v.size_bytes,
                        "width": v.width,
                        "height": v.height,
                        "fps": v.fps,
                        "frame_count": v.frame_count,
                        "duration_seconds": v.duration_seconds,
                        "uploaded_at": v.uploaded_at,
                        "is_shared": v.restaurant_id is None,
                        "regions": self._regions_by_video.get(v.id, []),
                    }
                )
            return out

    def save_uploaded_video(
        self, original_filename: str, content: bytes, restaurant_id: Optional[str] = None
    ) -> Dict[str, Any]:
        ext = Path(original_filename).suffix.lower()
        if ext not in ALLOWED_VIDEO_EXTENSIONS:
            raise ValueError(f"Unsupported video format '{ext}'. Allowed: {sorted(ALLOWED_VIDEO_EXTENSIONS)}")

        vid_id = f"vid_{uuid.uuid4().hex[:10]}"
        safe_stem = "".join(c if c.isalnum() or c in "-_" else "_" for c in Path(original_filename).stem)[:40]
        dest = TEST_VIDEOS_DIR / f"{vid_id}_{safe_stem}{ext}"
        dest.write_bytes(content)

        meta = self._probe_file(dest, vid_id=vid_id)
        if not meta or meta.width == 0 or meta.height == 0:
            dest.unlink(missing_ok=True)
            raise ValueError("Uploaded file could not be decoded as a valid video stream.")
        meta.restaurant_id = restaurant_id

        with self._lock:
            self._videos[vid_id] = meta
            if restaurant_id is not None:
                owners = self._load_owners()
                owners[dest.name] = {"id": vid_id, "restaurant_id": restaurant_id}
                self._save_owners(owners)
        return {
            "id": meta.id,
            "filename": meta.filename,
            "size_bytes": meta.size_bytes,
            "width": meta.width,
            "height": meta.height,
            "fps": meta.fps,
            "frame_count": meta.frame_count,
            "duration_seconds": meta.duration_seconds,
            "uploaded_at": meta.uploaded_at,
            "is_shared": restaurant_id is None,
            "regions": [],
        }

    def delete_video(self, video_id: str, restaurant_id: Optional[str] = None) -> bool:
        with self._lock:
            existing = self._videos.get(video_id)
            if not existing or not self._is_video_visible(existing, restaurant_id):
                return False
            # Pre-indexed shared samples (restaurant_id=None) cannot be deleted by tenant-scoped deletion when another restaurant owns them;
            # uploaded videos with matching restaurant_id (or matching default) are deleted cleanly.
            if restaurant_id is not None and existing.restaurant_id is None:
                return False
            meta = self._videos.pop(video_id, None)
            self._regions_by_video.pop(video_id, None)
            sessions = [s for s in self._sessions.values() if s.video_id == video_id]
            if meta:
                owners = self._load_owners()
                if owners.pop(meta.filename, None) is not None:
                    self._save_owners(owners)
        for s in sessions:
            self.stop_session(s.session_id)
        if not meta:
            return False
        meta.path.unlink(missing_ok=True)
        return True

    def get_frame_jpeg(
        self, video_id: str, frame_index: int = 0, restaurant_id: Optional[str] = None
    ) -> Optional[bytes]:
        with self._lock:
            meta = self._videos.get(video_id)
        if not meta or not meta.path.exists() or not self._is_video_visible(meta, restaurant_id):
            return None
        cap = cv2.VideoCapture(str(meta.path))
        try:
            if not cap.isOpened():
                return None
            total = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
            target = max(0, min(max(0, total - 1), frame_index)) if total > 0 else 0
            cap.set(cv2.CAP_PROP_POS_FRAMES, target)
            ok, frame = cap.read()
            if not ok or frame is None:
                return None
            ok_enc, buf = cv2.imencode(".jpg", frame, [int(cv2.IMWRITE_JPEG_QUALITY), 85])
            return bytes(buf) if ok_enc else None
        finally:
            cap.release()

    def set_video_regions(
        self, video_id: str, regions: List[Dict[str, Any]], restaurant_id: Optional[str] = None
    ) -> List[Dict[str, Any]]:
        with self._lock:
            meta = self._videos.get(video_id)
            if not meta or not self._is_video_visible(meta, restaurant_id):
                raise KeyError("Video not found")
            self._regions_by_video[video_id] = regions
            return regions

    def _get_detector(self, model_name: str, conf: float) -> YOLOPersonDetector:
        key = f"{model_name}:{conf:.2f}"
        with self._lock:
            det = self._detectors.get(key)
            if det is None:
                det = YOLOPersonDetector(model_path=model_name, confidence_threshold=conf)
                self._detectors[key] = det
            return det

    def _get_table_detector(self, enable_contour: bool = False) -> TableDetector:
        key = f"yolov8s-seg.pt:{int(enable_contour)}"
        with self._lock:
            td = self._table_detectors.get(key)
            if td is None:
                td = TableDetector(
                    model_path="yolov8s-seg.pt",
                    confidence_threshold=0.22,
                    imgsz=640,
                    enable_contour_supplement=enable_contour,
                )
                self._table_detectors[key] = td
            return td

    def start_session(
        self,
        restaurant_id: str,
        video_id: str,
        regions: Optional[List[Dict[str, Any]]] = None,
        model_name: str = "yolov8s.pt",
        confidence_threshold: float = 0.40,
        occupy_confirm_seconds: float = 2.0,
        vacate_confirm_seconds: float = 4.0,
        grace_period_seconds: float = 2.0,
        sensitivity: str = "balanced",
        playback_speed: float = 1.0,
        autonomous_layout: bool = False,
        enable_contour_supplement: bool = False,
    ) -> Dict[str, Any]:
        with self._lock:
            meta = self._videos.get(video_id)
            if not meta or not self._is_video_visible(meta, restaurant_id):
                raise KeyError("Video not found")
            if regions is not None:
                self._regions_by_video[video_id] = regions
            active_regions = regions if regions is not None else self._regions_by_video.get(video_id, [])

        if not autonomous_layout and not active_regions:
            raise ValueError("Define at least one table region before starting occupancy detection.")

        # Stop any previously running video-test sessions for this restaurant
        with self._lock:
            to_stop = [
                existing_id
                for existing_id, sess in self._sessions.items()
                if sess.running and sess.restaurant_id == restaurant_id
            ]
        for existing_id in to_stop:
            self.stop_session(existing_id, restaurant_id=restaurant_id)

        session_id = f"vtest_{uuid.uuid4().hex[:8]}"
        tbl_states: Dict[str, VideoTestTableState] = {}
        for idx, reg in enumerate(active_regions):
            poly = reg.get("polygon") or []
            if len(poly) < 3:
                continue
            tid = str(reg.get("table_id") or f"vt_{idx + 1}")
            tnum = str(reg.get("table_number") or f"T{idx + 1}")
            tbl_states[tid] = VideoTestTableState(
                table_id=tid,
                table_number=tnum,
                polygon=poly,
            )

        session = VideoTestSession(
            session_id=session_id,
            video_id=video_id,
            restaurant_id=restaurant_id,
            model_name=model_name,
            confidence_threshold=confidence_threshold,
            occupy_confirm_seconds=occupy_confirm_seconds,
            vacate_confirm_seconds=vacate_confirm_seconds,
            grace_period_seconds=grace_period_seconds,
            sensitivity=sensitivity,
            playback_speed=max(0.25, min(4.0, playback_speed)),
            autonomous_layout=autonomous_layout,
            enable_contour_supplement=enable_contour_supplement,
            tables=tbl_states,
            total_frames=meta.frame_count,
            running=True,
        )
        with self._lock:
            self._sessions[session_id] = session
            # Bound stopped session history to prevent unbounded in-memory growth
            stopped_ids = [sid for sid, s in self._sessions.items() if not s.running and sid != session_id]
            for stale_sid in stopped_ids[:-20]:
                self._sessions.pop(stale_sid, None)

        th = threading.Thread(
            target=self._run_video_session,
            args=(session, meta),
            name=f"vtest-{session_id}",
            daemon=True,
        )
        session._thread = th
        th.start()
        return self.get_session_snapshot(session_id)  # type: ignore[return-value]

    def stop_session(self, session_id: str, restaurant_id: Optional[str] = None) -> Optional[Dict[str, Any]]:
        with self._lock:
            session = self._sessions.get(session_id)
        if not session or (restaurant_id is not None and session.restaurant_id != restaurant_id):
            return None
        session._stop_event.set()
        if session._thread and session._thread.is_alive():
            session._thread.join(timeout=3.0)
        session.running = False
        return self.get_session_snapshot(session_id, restaurant_id=restaurant_id)

    def stop_all(self) -> None:
        with self._lock:
            ids = list(self._sessions.keys())
        for sid in ids:
            self.stop_session(sid)

    def get_session_snapshot(self, session_id: str, restaurant_id: Optional[str] = None) -> Optional[Dict[str, Any]]:
        with self._lock:
            s = self._sessions.get(session_id)
        if not s or (restaurant_id is not None and s.restaurant_id != restaurant_id):
            return None
        with s._lock:
            avg_conf = round(statistics.mean(s.confidences), 3) if s.confidences else 0.0
            return {
                "session_id": s.session_id,
                "video_id": s.video_id,
                "model_name": s.model_name,
                "confidence_threshold": s.confidence_threshold,
                "sensitivity": s.sensitivity,
                "autonomous_layout": s.autonomous_layout,
                "running": s.running,
                "completed": s.completed,
                "error": s.error,
                "frames_processed": s.frames_processed,
                "total_frames": s.total_frames,
                "detected_people_last": s.detected_people_last,
                "detected_people_peak": s.detected_people_peak,
                "avg_confidence": avg_conf,
                "processing_fps": round(s.processing_fps, 2),
                "avg_latency_ms": round(s.avg_latency_ms, 2),
                "table_avg_latency_ms": round(s.table_avg_latency_ms, 2),
                "join_confidence": round(s.join_confidence, 3),
                "tables": [
                    {
                        "table_id": t.table_id,
                        "table_number": t.table_number,
                        "status": t.status,
                        "people_count": t.people_count,
                        "confidence": round(t.confidence, 3),
                        "phase": t.phase,
                        "reason": t.reason,
                    }
                    for t in s.tables.values()
                ],
                "logical_tables": list(s.logical_tables),
                "layout_events": list(s.layout_events),
                "timeline": list(s.timeline),
                "ground_truth_labeled": False,
                "testing_label": (
                    "Autonomous Layout + Occupancy CV"
                    if s.autonomous_layout
                    else "Unlabelled Exploratory Video Test"
                ),
            }

    def get_annotated_jpeg(self, session_id: str, restaurant_id: Optional[str] = None) -> Optional[bytes]:
        with self._lock:
            s = self._sessions.get(session_id)
        if not s or (restaurant_id is not None and s.restaurant_id != restaurant_id):
            return None
        with s._lock:
            return s.latest_annotated_jpeg

    def get_original_jpeg(self, session_id: str, restaurant_id: Optional[str] = None) -> Optional[bytes]:
        with self._lock:
            s = self._sessions.get(session_id)
        if not s or (restaurant_id is not None and s.restaurant_id != restaurant_id):
            return None
        with s._lock:
            return s.latest_original_jpeg

    def _render_annotated(
        self,
        frame: np.ndarray,
        people: List[PersonBox],
        rois: List[TableROI],
        table_states: Dict[str, VideoTestTableState],
        physical_tracks: Optional[List[PhysicalTableTrack]] = None,
        logical_tables: Optional[List[LogicalTableState]] = None,
        join_confidence: float = 0.0,
        autonomous_layout: bool = False,
    ) -> Optional[bytes]:
        vis = frame.copy()
        h, w = vis.shape[:2]
        if w > 960 and w > 0:
            scale = 960 / float(w)
            vis = cv2.resize(vis, (960, int(h * scale)), interpolation=cv2.INTER_AREA)
            h, w = vis.shape[:2]

        # Draw physical table detections first (cyan/sky) when in autonomous layout mode
        if autonomous_layout and physical_tracks:
            for tr in physical_tracks:
                pts = np.array([[int(px * w), int(py * h)] for px, py in tr.polygon_norm], dtype=np.int32)
                if len(pts) >= 3:
                    cv2.polylines(vis, [pts], isClosed=True, color=(235, 180, 50), thickness=2)
                    x_lbl = int(tr.bbox_norm[0] * w)
                    y_lbl = max(24, int(tr.bbox_norm[1] * h) - 6)
                    cv2.putText(
                        vis,
                        f"Phys {tr.physical_id} ({tr.confidence:.2f})",
                        (x_lbl, y_lbl),
                        cv2.FONT_HERSHEY_SIMPLEX,
                        0.45,
                        (235, 180, 50),
                        1,
                    )

        for roi in rois:
            st = table_states.get(roi.table_id)
            color = (16, 185, 129)  # green available
            if st and st.status == "OCCUPIED":
                color = (68, 68, 239)  # BGR red
            elif st and st.status == "NEEDS_CLEANING":
                color = (11, 158, 245)  # BGR amber
            pts = np.array([[int(px * w), int(py * h)] for px, py in roi.polygon], dtype=np.int32)
            if len(pts) >= 3:
                thickness = 3 if (autonomous_layout and "+" in roi.table_number) else 2
                cv2.polylines(vis, [pts], isClosed=True, color=color, thickness=thickness)
                label = f"{roi.table_number}: {st.status if st else 'AVAILABLE'}"
                cv2.putText(
                    vis,
                    label,
                    (int(pts[0][0]), max(42 if autonomous_layout else 18, int(pts[0][1]) + 16)),
                    cv2.FONT_HERSHEY_SIMPLEX,
                    0.52,
                    color,
                    2,
                )

        for p in people:
            x1, y1, x2, y2 = int(p.x1 * w), int(p.y1 * h), int(p.x2 * w), int(p.y2 * h)
            cv2.rectangle(vis, (x1, y1), (x2, y2), (235, 99, 37), 2)
            cv2.putText(
                vis,
                f"person {p.confidence:.2f}",
                (x1, max(14, y1 - 4)),
                cv2.FONT_HERSHEY_SIMPLEX,
                0.45,
                (235, 99, 37),
                1,
            )

        if autonomous_layout:
            logical_names = ", ".join(l.logical_id for l in (logical_tables or [])) or "Scanning..."
            phys_names = ", ".join(t.physical_id for t in (physical_tracks or [])) or "None"
            cv2.rectangle(vis, (0, 0), (w, 28), (15, 23, 42), -1)
            hud = f"LOGICAL: [{logical_names}]  |  PHYSICAL: [{phys_names}]  |  JOIN CONF: {join_confidence:.2f}"
            cv2.putText(vis, hud, (10, 19), cv2.FONT_HERSHEY_SIMPLEX, 0.48, (248, 250, 252), 1)

        ok, buf = cv2.imencode(".jpg", vis, [int(cv2.IMWRITE_JPEG_QUALITY), 80])
        return bytes(buf) if ok else None

    def _run_video_session(self, session: VideoTestSession, meta: VideoMetadata) -> None:
        cap = cv2.VideoCapture(str(meta.path))
        try:
            if not cap.isOpened():
                with session._lock:
                    session.error = "Unable to open uploaded video file"
                return

            detector = self._get_detector(session.model_name, session.confidence_threshold)
            table_detector = (
                self._get_table_detector(enable_contour=session.enable_contour_supplement)
                if session.autonomous_layout
                else None
            )
            tracker = TemporalOccupancyTracker(
                occupy_confirm_seconds=session.occupy_confirm_seconds,
                vacate_confirm_seconds=session.vacate_confirm_seconds,
                grace_period_seconds=session.grace_period_seconds,
            )
            try:
                sens = OccupancySensitivity(session.sensitivity)
            except ValueError:
                sens = OccupancySensitivity.BALANCED

            rois = [
                TableROI(
                    table_id=t.table_id,
                    table_number=t.table_number,
                    polygon=[(float(pt["x"]), float(pt["y"])) for pt in t.polygon],
                )
                for t in session.tables.values()
                if len(t.polygon) >= 3
            ]
            table_polys = {r.table_id: r.polygon for r in rois}

            table_tracker: Optional[TableTracker] = None
            layout_engine: Optional[LayoutStateEngine] = None
            if session.autonomous_layout:
                seeds = []
                for r in rois:
                    xs = [p[0] for p in r.polygon]
                    ys = [p[1] for p in r.polygon]
                    if xs and ys:
                        seeds.append(SeedTableSpec(physical_id=r.table_number, bbox_norm=(min(xs), min(ys), max(xs), max(ys)), capacity=4))
                table_tracker = TableTracker(camera_id="vtest", seed_tables=seeds or None, min_confirm_frames=2)
                layout_engine = LayoutStateEngine(
                    camera_id="vtest",
                    merge_confirm_seconds=max(1.5, min(3.5, session.occupy_confirm_seconds)),
                    separate_confirm_seconds=max(1.5, min(3.5, session.vacate_confirm_seconds)),
                    min_confirm_observations=2,
                )

            video_fps = meta.fps if meta.fps > 1.0 else 25.0
            sample_step = max(1, int(round(video_fps / 5.0)))  # analyze ~5 video frames per video-second

            frame_idx = 0
            t_session_start = time.perf_counter()

            while not session._stop_event.is_set():
                ok, frame = cap.read()
                if not ok or frame is None:
                    break

                if frame_idx % sample_step == 0:
                    video_ts = frame_idx / video_fps
                    t0 = time.perf_counter()
                    people = detector.detect_people(frame)

                    phys_tracks: List[PhysicalTableTrack] = []
                    logical_states: List[LogicalTableState] = []
                    frame_layout_events = []
                    join_conf = 0.0

                    if session.autonomous_layout and table_detector and table_tracker and layout_engine:
                        tframe = table_detector.detect(frame, include_context=True)
                        session.table_latencies_ms.append(tframe.inference_ms)
                        p_norm = [(p.x1, p.y1, p.x2, p.y2, p.confidence) for p in people]
                        phys_tracks = table_tracker.update(tframe.tables, now_ts=video_ts, person_boxes_norm=p_norm)
                        logical_states, frame_layout_events = layout_engine.update(
                            phys_tracks, now_ts=video_ts, person_boxes_norm=p_norm
                        )
                        scores = [ps.last_score for ps in layout_engine._pair_states.values()]
                        join_conf = max(scores) if scores else 0.0
                        rois = [
                            TableROI(
                                table_id=f"auto_{lt.logical_id}",
                                table_number=lt.logical_id,
                                polygon=lt.occupancy_polygon_norm,
                            )
                            for lt in logical_states
                            if len(lt.occupancy_polygon_norm) >= 3
                        ]
                        table_polys = {r.table_id: r.polygon for r in rois}

                    assignments = assign_people_to_tables(
                        people=people,
                        table_polygons=table_polys,
                        sensitivity=sens,
                        posture_filter=True,
                    )

                    with session._lock:
                        if session.autonomous_layout:
                            prev_by_num = {t.table_number: t for t in session.tables.values()}
                            next_tables: Dict[str, VideoTestTableState] = {}
                            logical_payloads: List[Dict[str, Any]] = []
                            now_iso = datetime.now(timezone.utc).isoformat()
                            for lt in logical_states:
                                tid = f"auto_{lt.logical_id}"
                                matched = assignments.get(tid, [])
                                avg_conf = sum(p.confidence for p in matched) / len(matched) if matched else 0.0
                                if tid not in prev_by_num and lt.logical_id not in prev_by_num and len(matched) > 0:
                                    inherited = any(
                                        p_st.status == "OCCUPIED"
                                        and (
                                            p_num in lt.physical_ids
                                            or any(pid in lt.physical_ids for pid in p_num.split("+"))
                                        )
                                        for p_num, p_st in prev_by_num.items()
                                    )
                                    if inherited:
                                        tracker.seed_occupied(tid, len(matched), video_ts)
                                ev = tracker.evaluate(
                                    table_id=tid,
                                    raw_people_count=len(matched),
                                    avg_confidence=avg_conf,
                                    now_ts=video_ts,
                                )
                                prev_st = prev_by_num.get(lt.logical_id)
                                prev_status = prev_st.status if prev_st else ("OCCUPIED" if len(matched) > 0 and ev.occupied else "AVAILABLE")
                                new_status = (
                                    "OCCUPIED"
                                    if ev.occupied
                                    else ("NEEDS_CLEANING" if prev_status == "OCCUPIED" else prev_status)
                                )
                                st_obj = VideoTestTableState(
                                    table_id=tid,
                                    table_number=lt.logical_id,
                                    polygon=[{"x": pt[0], "y": pt[1]} for pt in lt.occupancy_polygon_norm],
                                    status=new_status,
                                    people_count=ev.people_count,
                                    confidence=ev.confidence,
                                    phase=ev.phase.value,
                                    reason=ev.reason,
                                )
                                next_tables[tid] = st_obj
                                if new_status != prev_status and prev_st is not None:
                                    session.timeline.append(
                                        {
                                            "video_time_seconds": round(video_ts, 2),
                                            "table_id": tid,
                                            "table_number": lt.logical_id,
                                            "from_status": prev_status,
                                            "to_status": new_status,
                                            "people_count": ev.people_count,
                                            "confidence": round(ev.confidence, 3),
                                            "reason": ev.reason,
                                        }
                                    )
                                attr = attribute_physical_occupancy(lt, people, sens)
                                logical_payloads.append(
                                    {
                                        "id": tid,
                                        "restaurant_id": session.restaurant_id,
                                        "table_number": lt.logical_id,
                                        "capacity": lt.capacity,
                                        "zone": "Video Test",
                                        "floor_x": lt.floor_x,
                                        "floor_y": lt.floor_y,
                                        "floor_w": lt.floor_w,
                                        "floor_h": lt.floor_h,
                                        "camera_id": None,
                                        "occupancy_region": st_obj.polygon,
                                        "status": new_status,
                                        "status_source": "AI_CV",
                                        "occupied_since": now_iso if new_status == "OCCUPIED" else None,
                                        "occupancy_duration_seconds": 0,
                                        "detected_people_count": ev.people_count,
                                        "last_status_update": now_iso,
                                        "notes": "",
                                        "is_merged": lt.is_merged,
                                        "constituent_physical_ids": list(lt.physical_ids),
                                        "is_auto_detected": True,
                                        "orientation_deg": lt.orientation_deg,
                                        "occupancy_uncertain": attr.uncertain,
                                        "layout_state": lt.layout_state,
                                    }
                                )
                            if logical_states:
                                tracker.prune_tables(next_tables.keys())
                                session.tables = next_tables
                            session.logical_tables = logical_payloads
                            session.join_confidence = join_conf
                            if session.table_latencies_ms:
                                session.table_avg_latency_ms = statistics.mean(session.table_latencies_ms)
                            for lev in frame_layout_events:
                                lev_dict = {
                                    "video_time_seconds": round(video_ts, 2),
                                    "event_type": lev.event_type,
                                    "logical_id": lev.logical_id,
                                    "physical_ids": list(lev.physical_ids),
                                    "reason": lev.reason,
                                }
                                session.layout_events.append(lev_dict)
                                session.timeline.append(
                                    {
                                        "video_time_seconds": round(video_ts, 2),
                                        "table_id": f"auto_{lev.logical_id}",
                                        "table_number": lev.logical_id,
                                        "from_status": "LAYOUT",
                                        "to_status": lev.event_type,
                                        "people_count": len(lev.physical_ids),
                                        "confidence": round(join_conf, 3),
                                        "reason": lev.reason,
                                    }
                                )
                        else:
                            for roi in rois:
                                matched = assignments.get(roi.table_id, [])
                                avg_conf = sum(p.confidence for p in matched) / len(matched) if matched else 0.0
                                ev = tracker.evaluate(
                                    table_id=roi.table_id,
                                    raw_people_count=len(matched),
                                    avg_confidence=avg_conf,
                                    now_ts=video_ts,
                                )
                                ts_state = session.tables[roi.table_id]
                                prev_status = ts_state.status
                                new_status = (
                                    "OCCUPIED"
                                    if ev.occupied
                                    else ("NEEDS_CLEANING" if prev_status == "OCCUPIED" else prev_status)
                                )
                                ts_state.status = new_status
                                ts_state.people_count = ev.people_count
                                ts_state.confidence = ev.confidence
                                ts_state.phase = ev.phase.value
                                ts_state.reason = ev.reason

                                if new_status != prev_status:
                                    session.timeline.append(
                                        {
                                            "video_time_seconds": round(video_ts, 2),
                                            "table_id": roi.table_id,
                                            "table_number": roi.table_number,
                                            "from_status": prev_status,
                                            "to_status": new_status,
                                            "people_count": ev.people_count,
                                            "confidence": round(ev.confidence, 3),
                                            "reason": ev.reason,
                                        }
                                    )

                        lat_ms = (time.perf_counter() - t0) * 1000.0
                        session.latencies_ms.append(lat_ms)
                        for p in people:
                            session.confidences.append(p.confidence)
                        session.frames_processed += 1
                        session.detected_people_last = len(people)
                        session.detected_people_peak = max(session.detected_people_peak, len(people))
                        elapsed_wall = max(0.001, time.perf_counter() - t_session_start)
                        session.processing_fps = session.frames_processed / elapsed_wall
                        session.avg_latency_ms = statistics.mean(session.latencies_ms)
                        ok_orig, buf_orig = cv2.imencode(".jpg", frame, [int(cv2.IMWRITE_JPEG_QUALITY), 75])
                        if ok_orig:
                            session.latest_original_jpeg = bytes(buf_orig)
                        session.latest_annotated_jpeg = self._render_annotated(
                            frame,
                            people,
                            rois,
                            session.tables,
                            physical_tracks=phys_tracks,
                            logical_tables=logical_states,
                            join_confidence=join_conf,
                            autonomous_layout=session.autonomous_layout,
                        )

                    snap = self.get_session_snapshot(session.session_id)
                    if snap:
                        self._ws.broadcast_threadsafe(session.restaurant_id, "video_test_update", snap)

                    # Pace gently so the user can watch live transitions & annotated stream
                    pace_sleep = (sample_step / video_fps) / session.playback_speed - (time.perf_counter() - t0)
                    if pace_sleep > 0.01:
                        session._stop_event.wait(min(0.4, pace_sleep))

                frame_idx += 1

        except Exception as exc:
            logger.exception("Video test session %s failed", session.session_id)
            with session._lock:
                session.error = str(exc)
        finally:
            cap.release()
            with session._lock:
                session.running = False
                session.completed = not session._stop_event.is_set() and session.error is None
            snap = self.get_session_snapshot(session.session_id)
            if snap:
                self._ws.broadcast_threadsafe(session.restaurant_id, "video_test_update", snap)
