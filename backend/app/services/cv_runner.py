"""Manages in-process Computer Vision pipeline workers for configured RTSP / video cameras."""

from __future__ import annotations

import logging
import sys
import threading
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, List, Optional, Tuple

ROOT_DIR = Path(__file__).resolve().parents[3]
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from cv_engine.config import CVConfig
from cv_engine.detector import YOLOPersonDetector
from cv_engine.geometry import PersonBox
from cv_engine.layout_intelligence import LayoutEvent, LogicalTableState
from cv_engine.multi_cam_layout import MultiCameraLayoutCoordinator, PhysicalOccupancyAttribution
from cv_engine.pipeline import CameraPipelineWorker, TableROI, parse_table_rois
from cv_engine.state_machine import TableEvaluation
from cv_engine.stream_manager import grab_snapshot_jpeg
from cv_engine.table_detector import TableDetector
from cv_engine.table_tracker import SeedTableSpec

from ..config import Settings
from ..models import CameraStatus, StatusSource, TableStatus
from ..storage.base import StorageBackend
from .camera_security import validate_camera_stream_url
from .crypto import CredentialVault
from .state_manager import StateManager

logger = logging.getLogger(__name__)


class CVRunnerService:
    """Coordinates YOLO + OpenCV workers per camera and pushes results directly to StateManager."""

    def __init__(
        self,
        store: StorageBackend,
        vault: CredentialVault,
        state_manager: StateManager,
        settings: Settings,
    ) -> None:
        self._store = store
        self._vault = vault
        self._state_manager = state_manager
        self._settings = settings
        self._workers: Dict[str, CameraPipelineWorker] = {}
        self._lock = threading.RLock()
        self._detectors: Dict[str, YOLOPersonDetector] = {}
        self._table_detectors: Dict[str, TableDetector] = {}
        self._layout_coordinators: Dict[str, MultiCameraLayoutCoordinator] = {}
        self._state_manager.set_active_cv_count_fn(self.active_camera_count)

    def _get_table_detector(self, model_name: str = "yolov8s-seg.pt") -> TableDetector:
        with self._lock:
            td = self._table_detectors.get(model_name)
            if td is None:
                td = TableDetector(model_path=model_name, confidence_threshold=0.24, imgsz=640)
                self._table_detectors[model_name] = td
            return td

    def _get_layout_coordinator(self, restaurant_id: str) -> MultiCameraLayoutCoordinator:
        with self._lock:
            coord = self._layout_coordinators.get(restaurant_id)
            if coord is None:
                coord = MultiCameraLayoutCoordinator()
                self._layout_coordinators[restaurant_id] = coord
            return coord

    def _get_detector(self, model_name: str) -> YOLOPersonDetector:
        with self._lock:
            det = self._detectors.get(model_name)
            if det is None:
                det = YOLOPersonDetector(
                    model_path=model_name,
                    confidence_threshold=self._settings.cv_confidence_threshold,
                )
                self._detectors[model_name] = det
            return det

    def active_camera_count(self) -> int:
        with self._lock:
            return sum(1 for w in self._workers.values() if w.is_running())

    def is_camera_running(self, camera_id: str) -> bool:
        with self._lock:
            w = self._workers.get(camera_id)
            return bool(w and w.is_running())

    def _load_camera_rois(self, restaurant_id: str, camera_id: str) -> List[TableROI]:
        tables = [
            t
            for t in self._store.list_tables(restaurant_id)
            if t.get("camera_id") == camera_id and t.get("occupancy_region")
        ]
        return parse_table_rois(tables)

    def start_camera(self, restaurant_id: str, camera_id: str) -> bool:
        cam = self._store.get_camera(restaurant_id, camera_id)
        if not cam or cam.get("source_type") == "demo":
            return False

        try:
            stream_url = self._vault.decrypt(cam["encrypted_stream_url"])
        except Exception:
            self._store.update_camera(
                restaurant_id,
                camera_id,
                {"status": CameraStatus.ERROR.value, "last_error": "Unable to decrypt camera credentials"},
            )
            return False
        validate_camera_stream_url(cam["source_type"], stream_url, app_env=self._settings.app_env)

        restaurant = self._store.get_restaurant(restaurant_id)
        rois = self._load_camera_rois(restaurant_id, camera_id)

        model_name = (
            restaurant.get("yolo_model")
            if (restaurant and restaurant.get("yolo_model"))
            else self._settings.cv_yolo_model
        )
        autonomous_layout = (
            bool(restaurant.get("autonomous_layout_enabled", self._settings.cv_autonomous_layout))
            if restaurant
            else self._settings.cv_autonomous_layout
        )
        cfg = CVConfig(
            model_name=model_name,
            confidence_threshold=self._settings.cv_confidence_threshold,
            occupy_confirm_seconds=float(
                restaurant["occupy_confirm_seconds"] if restaurant else self._settings.cv_occupy_confirm_seconds
            ),
            vacate_confirm_seconds=float(
                restaurant["vacate_confirm_seconds"] if restaurant else self._settings.cv_vacate_confirm_seconds
            ),
            grace_period_seconds=float(
                restaurant["grace_period_seconds"] if restaurant else self._settings.cv_grace_period_seconds
            ),
            confirm_grace_seconds=self._settings.cv_confirm_grace_seconds,
            target_fps=float(cam.get("fps_target", self._settings.cv_target_fps)),
            min_overlap_ratio=self._settings.cv_min_overlap_ratio,
            occupancy_sensitivity=self._settings.cv_occupancy_sensitivity,
            posture_filter_enabled=self._settings.cv_posture_filter,
            autonomous_layout_enabled=autonomous_layout,
            table_model_name=self._settings.cv_table_model,
            table_confidence_threshold=self._settings.cv_table_confidence,
            layout_scan_interval_seconds=self._settings.cv_layout_scan_interval,
        )

        # Build physical table seeds from existing camera-linked tables so IDs stay consistent
        seed_specs: List[SeedTableSpec] = []
        for tbl in self._store.list_tables(restaurant_id):
            if tbl.get("camera_id") != camera_id:
                continue
            reg = tbl.get("occupancy_region")
            if reg and len(reg) >= 3:
                xs = [float(p["x"]) for p in reg]
                ys = [float(p["y"]) for p in reg]
                bbox = (min(xs), min(ys), max(xs), max(ys))
            else:
                fx = max(0.0, (float(tbl["floor_x"]) - 4.0) / 90.0)
                fy = max(0.0, (float(tbl["floor_y"]) - 6.0) / 86.0)
                fw = float(tbl["floor_w"]) / 90.0
                fh = float(tbl["floor_h"]) / 86.0
                bbox = (fx, fy, min(1.0, fx + fw), min(1.0, fy + fh))
            phys_ids = tbl.get("constituent_physical_ids") or [tbl["table_number"]]
            if len(phys_ids) == 1:
                seed_specs.append(
                    SeedTableSpec(
                        physical_id=str(phys_ids[0]),
                        bbox_norm=bbox,
                        capacity=int(tbl["capacity"]),
                        source_table_id=str(tbl["id"]),
                    )
                )

        coordinator = self._get_layout_coordinator(restaurant_id)
        coordinator.register_camera(camera_id, seed_tables=seed_specs)

        def on_batch(
            cid: str,
            people: List[PersonBox],
            evals: List[TableEvaluation],
            dims: Tuple[int, int],
        ) -> None:
            self._state_manager.apply_cv_batch(
                restaurant_id=restaurant_id,
                camera_id=cid,
                detections=[
                    {
                        "table_id": ev.table_id,
                        "occupied": ev.occupied,
                        "people_count": ev.people_count,
                        "confidence": ev.confidence,
                        "reason": ev.reason,
                    }
                    for ev in evals
                ],
                person_boxes=[p.to_list() for p in people],
                timestamp=datetime.now(timezone.utc).isoformat(),
            )

        def on_layout(
            cid: str,
            logical_tables: List[LogicalTableState],
            layout_events: List[LayoutEvent],
            attributions: Dict[str, PhysicalOccupancyAttribution],
        ) -> List[TableROI]:
            payload_tables = []
            for lt in logical_tables:
                attr = attributions.get(lt.logical_id)
                payload_tables.append(
                    {
                        "logical_id": lt.logical_id,
                        "physical_ids": list(lt.physical_ids),
                        "is_merged": lt.is_merged,
                        "layout_state": lt.layout_state,
                        "floor_x": lt.floor_x,
                        "floor_y": lt.floor_y,
                        "floor_w": lt.floor_w,
                        "floor_h": lt.floor_h,
                        "orientation_deg": lt.orientation_deg,
                        "capacity": lt.capacity,
                        "occupancy_polygon_norm": lt.occupancy_polygon_norm,
                        "occupancy_uncertain": bool(attr.uncertain) if attr else False,
                        "per_physical_counts": dict(attr.per_physical_counts) if attr else {},
                        "detected_people_count": int(attr.total_people) if attr else 0,
                    }
                )
            payload_events = [
                {
                    "event_type": ev.event_type,
                    "logical_id": ev.logical_id,
                    "physical_ids": list(ev.physical_ids),
                    "reason": ev.reason,
                    "camera_id": ev.camera_id,
                    "timestamp": ev.timestamp,
                }
                for ev in layout_events
            ]
            reconciled = self._state_manager.apply_layout_update(
                restaurant_id=restaurant_id,
                camera_id=cid,
                logical_tables=payload_tables,
                events=payload_events,
                zone_default=cam.get("zone"),
            )
            return [
                TableROI(
                    table_id=t.id,
                    table_number=t.table_number,
                    polygon=[(p.x, p.y) for p in t.occupancy_region],
                    initial_occupied=(t.status == TableStatus.OCCUPIED),
                    initial_people_count=int(t.detected_people_count or 0),
                )
                for t in reconciled
                if t.occupancy_region and len(t.occupancy_region) >= 3
            ]

        def on_health(cid: str, status_str: str, message: Optional[str]) -> None:
            try:
                cam_status = CameraStatus(status_str)
            except ValueError:
                cam_status = CameraStatus.ERROR
            if cam_status in {CameraStatus.DISCONNECTED, CameraStatus.ERROR}:
                coordinator.mark_camera_disconnected(cid, time.monotonic())
            elif cam_status == CameraStatus.CONNECTED:
                coordinator.mark_camera_connected(cid)
            self._state_manager.update_camera_health(
                restaurant_id=restaurant_id,
                camera_id=cid,
                new_status=cam_status,
                message=message,
                source=StatusSource.AI_CV,
            )

        detector = self._get_detector(model_name)
        table_detector = (
            self._get_table_detector(cfg.table_model_name)
            if autonomous_layout
            else None
        )
        with self._lock:
            existing = self._workers.pop(camera_id, None)
        if existing:
            existing.stop()

        worker = CameraPipelineWorker(
            camera_id=camera_id,
            stream_url=stream_url,
            source_type=cam["source_type"],
            rois=rois,
            detector=detector,
            config=cfg,
            on_batch=on_batch,
            on_health=on_health,
            table_detector=table_detector,
            layout_coordinator=coordinator if autonomous_layout else None,
            on_layout=on_layout if autonomous_layout else None,
        )
        with self._lock:
            self._workers[camera_id] = worker
            worker.start()

        self._store.update_camera(restaurant_id, camera_id, {"status": CameraStatus.CONNECTING.value})
        return True

    def stop_camera(self, camera_id: str) -> None:
        with self._lock:
            worker = self._workers.pop(camera_id, None)
        if worker:
            worker.stop()

    def refresh_camera_rois(self, restaurant_id: str, camera_id: str) -> None:
        with self._lock:
            worker = self._workers.get(camera_id)
        if not worker:
            return
        restaurant = self._store.get_restaurant(restaurant_id)
        rois = self._load_camera_rois(restaurant_id, camera_id)
        if restaurant:
            worker.update_rois(
                rois,
                float(restaurant["occupy_confirm_seconds"]),
                float(restaurant["vacate_confirm_seconds"]),
                float(restaurant["grace_period_seconds"]),
            )

    def get_snapshot_jpeg(self, restaurant_id: str, camera_id: str) -> Optional[bytes]:
        with self._lock:
            worker = self._workers.get(camera_id)
        if worker and worker.is_running():
            latest = worker.get_latest_annotated_jpeg()
            if latest:
                return latest
        cam = self._store.get_camera(restaurant_id, camera_id)
        if not cam or cam.get("source_type") == "demo":
            return None
        try:
            stream_url = self._vault.decrypt(cam["encrypted_stream_url"])
        except Exception:
            return None
        validate_camera_stream_url(cam["source_type"], stream_url, app_env=self._settings.app_env)
        return grab_snapshot_jpeg(stream_url)

    def stop_all(self) -> None:
        with self._lock:
            workers = list(self._workers.values())
            self._workers.clear()
        for w in workers:
            w.stop()
