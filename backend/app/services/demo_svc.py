"""Isolated DEMO MODE service.

Strictly separated from the real OpenCV/YOLO computer vision pipeline.
All events generated here are tagged with StatusSource.DEMO_SIM and never masquerade as live AI CV.
"""

from __future__ import annotations

import logging
import random
import threading
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional

from ..models import CameraStatus, ReservationStatus, StatusSource, TableStatus, WaitlistStatus
from ..storage.base import StorageBackend
from .crypto import CredentialVault
from .state_manager import StateManager
from .ws_manager import WebSocketManager

DEMO_TABLES_TEMPLATE = [
    # Main Dining (6 tables)
    {"table_number": "T1", "capacity": 4, "zone": "Main Dining", "floor_x": 8, "floor_y": 14, "floor_w": 15, "floor_h": 16, "status": "OCCUPIED", "people": 3},
    {"table_number": "T2", "capacity": 4, "zone": "Main Dining", "floor_x": 28, "floor_y": 14, "floor_w": 15, "floor_h": 16, "status": "AVAILABLE", "people": 0},
    {"table_number": "T3", "capacity": 6, "zone": "Main Dining", "floor_x": 48, "floor_y": 14, "floor_w": 18, "floor_h": 16, "status": "OCCUPIED", "people": 5},
    {"table_number": "T4", "capacity": 4, "zone": "Main Dining", "floor_x": 8, "floor_y": 40, "floor_w": 15, "floor_h": 16, "status": "NEEDS_CLEANING", "people": 0},
    {"table_number": "T5", "capacity": 4, "zone": "Main Dining", "floor_x": 28, "floor_y": 40, "floor_w": 15, "floor_h": 16, "status": "OCCUPIED", "people": 4},
    {"table_number": "T6", "capacity": 8, "zone": "Main Dining", "floor_x": 48, "floor_y": 40, "floor_w": 18, "floor_h": 18, "status": "RESERVED", "people": 0},
    # Window Booths (3 tables)
    {"table_number": "W1", "capacity": 2, "zone": "Window Booths", "floor_x": 74, "floor_y": 12, "floor_w": 16, "floor_h": 14, "status": "AVAILABLE", "people": 0},
    {"table_number": "W2", "capacity": 2, "zone": "Window Booths", "floor_x": 74, "floor_y": 32, "floor_w": 16, "floor_h": 14, "status": "OCCUPIED", "people": 2},
    {"table_number": "W3", "capacity": 4, "zone": "Window Booths", "floor_x": 74, "floor_y": 52, "floor_w": 16, "floor_h": 16, "status": "AVAILABLE", "people": 0},
    # Patio & Bar Lounge (3 tables)
    {"table_number": "P1", "capacity": 4, "zone": "Patio", "floor_x": 8, "floor_y": 70, "floor_w": 16, "floor_h": 18, "status": "OCCUPIED", "people": 3},
    {"table_number": "P2", "capacity": 4, "zone": "Patio", "floor_x": 30, "floor_y": 70, "floor_w": 16, "floor_h": 18, "status": "AVAILABLE", "people": 0},
    {"table_number": "B1", "capacity": 2, "zone": "Bar Lounge", "floor_x": 54, "floor_y": 70, "floor_w": 14, "floor_h": 16, "status": "NEEDS_CLEANING", "people": 0},
]


class DemoService:
    """Manages demonstration floor plan seeding and explicitly labeled simulated events."""

    def __init__(
        self,
        store: StorageBackend,
        vault: CredentialVault,
        state_manager: StateManager,
        ws_manager: WebSocketManager,
    ) -> None:
        self._store = store
        self._vault = vault
        self._state = state_manager
        self._ws = ws_manager
        self._cycle_lock = threading.Lock()
        self._auto_cycles: Dict[str, tuple[threading.Event, threading.Thread]] = {}
        self._logger = logging.getLogger(__name__)

    def is_auto_running(self, restaurant_id: Optional[str] = None) -> bool:
        with self._cycle_lock:
            if restaurant_id is not None:
                entry = self._auto_cycles.get(restaurant_id)
                return bool(entry and entry[1].is_alive() and not entry[0].is_set())
            return any(th.is_alive() and not ev.is_set() for ev, th in self._auto_cycles.values())

    def activate(self, restaurant_id: str, seed_sample_data: bool = True) -> Dict[str, Any]:
        self._store.update_restaurant(restaurant_id, {"demo_mode_active": True})
        if seed_sample_data and len(self._store.list_tables(restaurant_id)) == 0:
            self.seed_sample_floor_plan(restaurant_id)
        overview = self._state.build_overview(restaurant_id)
        self._ws.broadcast_threadsafe(restaurant_id, "overview_updated", overview.model_dump())
        return {"demo_mode_active": True, "auto_cycle_running": self.is_auto_running(restaurant_id)}

    def deactivate(self, restaurant_id: str) -> Dict[str, Any]:
        self.stop_auto_cycle(restaurant_id)
        self._store.update_restaurant(restaurant_id, {"demo_mode_active": False})
        overview = self._state.build_overview(restaurant_id)
        self._ws.broadcast_threadsafe(restaurant_id, "overview_updated", overview.model_dump())
        return {"demo_mode_active": False, "auto_cycle_running": False}

    def seed_sample_floor_plan(self, restaurant_id: str) -> None:
        now = datetime.now(timezone.utc)
        now_iso = now.isoformat()

        # Create 2 demo pseudo-cameras if none exist
        existing_cams = self._store.list_cameras(restaurant_id)
        cam_main_id = None
        cam_patio_id = None
        if not existing_cams:
            cam1 = self._store.create_camera(
                {
                    "id": f"cam_demo_{uuid.uuid4().hex[:6]}",
                    "restaurant_id": restaurant_id,
                    "name": "[DEMO] Main Hall Overhead",
                    "zone": "Main Dining",
                    "source_type": "demo",
                    "encrypted_stream_url": self._vault.encrypt("demo://simulated-main-hall"),
                    "status": CameraStatus.DEMO.value,
                    "is_active": True,
                    "fps_target": 4.0,
                    "last_frame_at": now_iso,
                    "last_error": None,
                    "created_at": now_iso,
                }
            )
            cam2 = self._store.create_camera(
                {
                    "id": f"cam_demo_{uuid.uuid4().hex[:6]}",
                    "restaurant_id": restaurant_id,
                    "name": "[DEMO] Patio & Window Cam",
                    "zone": "Patio",
                    "source_type": "demo",
                    "encrypted_stream_url": self._vault.encrypt("demo://simulated-patio"),
                    "status": CameraStatus.DEMO.value,
                    "is_active": True,
                    "fps_target": 4.0,
                    "last_frame_at": now_iso,
                    "last_error": None,
                    "created_at": now_iso,
                }
            )
            cam_main_id = cam1["id"]
            cam_patio_id = cam2["id"]

        created_tables: List[Dict[str, Any]] = []
        for idx, tpl in enumerate(DEMO_TABLES_TEMPLATE):
            is_occ = tpl["status"] == TableStatus.OCCUPIED.value
            started_dt = now - timedelta(minutes=random.randint(8, 38)) if is_occ else None
            cam_id = cam_main_id if tpl["zone"] in {"Main Dining", "Bar Lounge"} else cam_patio_id
            tbl = self._store.create_table(
                {
                    "id": f"tbl_demo_{idx+1:02d}_{uuid.uuid4().hex[:4]}",
                    "restaurant_id": restaurant_id,
                    "table_number": tpl["table_number"],
                    "capacity": tpl["capacity"],
                    "zone": tpl["zone"],
                    "floor_x": tpl["floor_x"],
                    "floor_y": tpl["floor_y"],
                    "floor_w": tpl["floor_w"],
                    "floor_h": tpl["floor_h"],
                    "camera_id": cam_id,
                    "occupancy_region": [
                        {"x": 0.1 + (idx % 3) * 0.28, "y": 0.15 + (idx // 3) * 0.2},
                        {"x": 0.32 + (idx % 3) * 0.28, "y": 0.15 + (idx // 3) * 0.2},
                        {"x": 0.32 + (idx % 3) * 0.28, "y": 0.32 + (idx // 3) * 0.2},
                        {"x": 0.1 + (idx % 3) * 0.28, "y": 0.32 + (idx // 3) * 0.2},
                    ],
                    "status": tpl["status"],
                    "status_source": StatusSource.DEMO_SIM.value,
                    "occupied_since": started_dt.isoformat() if started_dt else None,
                    "detected_people_count": tpl["people"],
                    "last_status_update": now_iso,
                    "notes": "Demo sample table",
                }
            )
            created_tables.append(tbl)

            if is_occ and started_dt:
                self._store.open_occupancy_session(
                    {
                        "id": f"ses_demo_{uuid.uuid4().hex[:8]}",
                        "restaurant_id": restaurant_id,
                        "table_id": tbl["id"],
                        "table_number": tbl["table_number"],
                        "started_at": started_dt.isoformat(),
                        "party_size": tpl["people"],
                        "source": StatusSource.DEMO_SIM.value,
                    }
                )

        # Seed a few historical completed sessions on non-occupied tables so active sessions stay open
        for ago_hours, dur_min, party, tbl_idx in [(4, 42, 4, 1), (3, 36, 2, 3), (2, 54, 5, 6), (1, 31, 3, 8)]:
            t = created_tables[tbl_idx]
            st = now - timedelta(hours=ago_hours)
            en = st + timedelta(minutes=dur_min)
            self._store.open_occupancy_session(
                {
                    "id": f"ses_hist_{uuid.uuid4().hex[:8]}",
                    "restaurant_id": restaurant_id,
                    "table_id": t["id"],
                    "table_number": t["table_number"],
                    "started_at": st.isoformat(),
                    "party_size": party,
                    "source": StatusSource.DEMO_SIM.value,
                }
            )
            self._store.close_active_occupancy_session(
                restaurant_id, t["id"], ended_at=en.isoformat(), duration_seconds=dur_min * 60
            )

        # Seed sample waitlist if empty
        if not self._store.list_waitlist(restaurant_id):
            sample_wl = [
                ("Elena Vance", 4, "Main Dining", 11),
                ("Jordan Patel", 2, "Window Booths", 6),
                ("Liam & Maya", 6, "Any", 3),
            ]
            for name, size, zone, mins_ago in sample_wl:
                self._store.create_waitlist_entry(
                    {
                        "id": f"wl_{uuid.uuid4().hex[:8]}",
                        "restaurant_id": restaurant_id,
                        "guest_name": name,
                        "party_size": size,
                        "preferred_zone": zone,
                        "phone": "",
                        "notes": "Demo waiting party",
                        "arrived_at": (now - timedelta(minutes=mins_ago)).isoformat(),
                        "status": WaitlistStatus.WAITING.value,
                    }
                )

        # Seed sample upcoming reservations if empty
        if not self._store.list_reservations(restaurant_id):
            reserved_tbl = next((t for t in created_tables if t["table_number"] == "T6"), None)
            self._store.create_reservation(
                {
                    "id": f"res_{uuid.uuid4().hex[:8]}",
                    "restaurant_id": restaurant_id,
                    "guest_name": "Kensington Birthday Group",
                    "party_size": 7,
                    "reserved_for": (now + timedelta(minutes=25)).isoformat(),
                    "table_id": reserved_tbl["id"] if reserved_tbl else None,
                    "preferred_zone": "Main Dining",
                    "phone": "",
                    "notes": "Corner 8-top requested",
                    "status": ReservationStatus.UPCOMING.value,
                    "created_at": now_iso,
                }
            )

    def simulate_table_occupy(self, restaurant_id: str, table_id: str, party_size: Optional[int] = None) -> Any:
        tbl = self._store.get_table(restaurant_id, table_id)
        if not tbl:
            return None
        guests = party_size or max(1, min(int(tbl["capacity"]), random.randint(2, int(tbl["capacity"]))))
        return self._state.transition_table_status(
            restaurant_id=restaurant_id,
            table_id=table_id,
            new_status=TableStatus.OCCUPIED,
            source=StatusSource.DEMO_SIM,
            detected_people_count=guests,
            notes="Simulated occupancy event (DEMO MODE)",
            actor="demo_simulator",
        )

    def simulate_table_vacate(self, restaurant_id: str, table_id: str, needs_cleaning: bool = True) -> Any:
        target = TableStatus.NEEDS_CLEANING if needs_cleaning else TableStatus.AVAILABLE
        return self._state.transition_table_status(
            restaurant_id=restaurant_id,
            table_id=table_id,
            new_status=target,
            source=StatusSource.DEMO_SIM,
            detected_people_count=0,
            notes="Simulated guest departure (DEMO MODE)",
            actor="demo_simulator",
        )

    def simulate_table_cleaning(self, restaurant_id: str, table_id: str) -> Any:
        return self._state.transition_table_status(
            restaurant_id=restaurant_id,
            table_id=table_id,
            new_status=TableStatus.NEEDS_CLEANING,
            source=StatusSource.DEMO_SIM,
            detected_people_count=0,
            notes="Simulated cleaning alert (DEMO MODE)",
            actor="demo_simulator",
        )

    def simulate_camera_disconnect(self, restaurant_id: str, camera_id: Optional[str] = None) -> Any:
        cams = self._store.list_cameras(restaurant_id)
        target = next((c for c in cams if c["id"] == camera_id), cams[0] if cams else None)
        if not target:
            return None
        return self._state.update_camera_health(
            restaurant_id=restaurant_id,
            camera_id=target["id"],
            new_status=CameraStatus.DISCONNECTED,
            message="Simulated camera feed loss (DEMO MODE)",
            source=StatusSource.DEMO_SIM,
        )

    def simulate_camera_reconnect(self, restaurant_id: str, camera_id: Optional[str] = None) -> Any:
        cams = self._store.list_cameras(restaurant_id)
        target = next((c for c in cams if c["id"] == camera_id), cams[0] if cams else None)
        if not target:
            return None
        restored_status = CameraStatus.DEMO if target["source_type"] == "demo" else CameraStatus.CONNECTED
        return self._state.update_camera_health(
            restaurant_id=restaurant_id,
            camera_id=target["id"],
            new_status=restored_status,
            message=None,
            source=StatusSource.DEMO_SIM,
        )

    def start_auto_cycle(self, restaurant_id: str, interval_seconds: float = 8.0) -> None:
        self.stop_auto_cycle(restaurant_id)
        stop_ev = threading.Event()

        def _loop() -> None:
            while not stop_ev.wait(interval_seconds):
                try:
                    rest = self._store.get_restaurant(restaurant_id)
                    if not rest or not rest.get("demo_mode_active"):
                        break
                    tables = self._store.list_tables(restaurant_id)
                    if not tables:
                        continue
                    t = random.choice(tables)
                    st = t["status"]
                    if st == TableStatus.AVAILABLE.value:
                        self.simulate_table_occupy(restaurant_id, t["id"])
                    elif st == TableStatus.OCCUPIED.value:
                        self.simulate_table_vacate(restaurant_id, t["id"], needs_cleaning=True)
                    elif st == TableStatus.NEEDS_CLEANING.value:
                        self.simulate_table_vacate(restaurant_id, t["id"], needs_cleaning=False)
                except Exception:
                    self._logger.exception("Demo auto-cycle step failed for %s", restaurant_id)

        th = threading.Thread(target=_loop, name=f"demo-auto-{restaurant_id[:8]}", daemon=True)
        with self._cycle_lock:
            self._auto_cycles[restaurant_id] = (stop_ev, th)
        th.start()

    def stop_auto_cycle(self, restaurant_id: Optional[str] = None) -> None:
        with self._cycle_lock:
            if restaurant_id is not None:
                entry = self._auto_cycles.pop(restaurant_id, None)
                targets = [entry] if entry else []
            else:
                targets = list(self._auto_cycles.values())
                self._auto_cycles.clear()
        for ev, _ in targets:
            ev.set()
        for _, th in targets:
            if th.is_alive():
                th.join(timeout=2.0)
