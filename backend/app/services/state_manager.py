"""Authoritative restaurant state manager for table occupancy, sessions, notifications, and live WS updates."""

from __future__ import annotations

import threading
import time
import uuid
from datetime import datetime, timezone
from typing import Any, Callable, Dict, List, Optional

from ..models import (
    CameraStatus,
    NotificationPublic,
    NotificationType,
    OverviewMetrics,
    StatusSource,
    SystemMode,
    TablePublic,
    TableRegionPoint,
    TableStatus,
    WaitlistStatus,
)
from ..storage.base import StorageBackend
from .ws_manager import WebSocketManager


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _utc_iso() -> str:
    return _utc_now().isoformat()


def _parse_iso(ts: Optional[str]) -> Optional[datetime]:
    if not ts:
        return None
    try:
        dt = datetime.fromisoformat(ts)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt
    except ValueError:
        return None


def compute_duration_seconds(occupied_since: Optional[str], status: str) -> int:
    if status != TableStatus.OCCUPIED.value or not occupied_since:
        return 0
    started = _parse_iso(occupied_since)
    if not started:
        return 0
    return max(0, int((_utc_now() - started).total_seconds()))


def to_table_public(row: Dict[str, Any]) -> TablePublic:
    raw_reg = row.get("occupancy_region")
    region = [TableRegionPoint(**pt) for pt in raw_reg] if raw_reg else None
    return TablePublic(
        id=row["id"],
        restaurant_id=row["restaurant_id"],
        table_number=row["table_number"],
        capacity=row["capacity"],
        zone=row["zone"],
        floor_x=row["floor_x"],
        floor_y=row["floor_y"],
        floor_w=row["floor_w"],
        floor_h=row["floor_h"],
        camera_id=row.get("camera_id"),
        occupancy_region=region,
        status=TableStatus(row["status"]),
        status_source=StatusSource(row["status_source"]),
        occupied_since=row.get("occupied_since"),
        occupancy_duration_seconds=compute_duration_seconds(row.get("occupied_since"), row["status"]),
        detected_people_count=int(row.get("detected_people_count", 0)),
        last_status_update=row["last_status_update"],
        notes=row.get("notes", ""),
        is_merged=bool(row.get("is_merged", False)),
        constituent_physical_ids=list(row.get("constituent_physical_ids") or [row["table_number"]]),
        is_auto_detected=bool(row.get("is_auto_detected", False)),
        orientation_deg=float(row.get("orientation_deg", 0.0) or 0.0),
        occupancy_uncertain=bool(row.get("occupancy_uncertain", False)),
        layout_state=str(row.get("layout_state") or "ACTIVE"),
    )


def to_notification_public(row: Dict[str, Any]) -> NotificationPublic:
    return NotificationPublic(
        id=row["id"],
        restaurant_id=row["restaurant_id"],
        type=NotificationType(row["type"]),
        severity=row["severity"],
        title=row["title"],
        message=row["message"],
        table_id=row.get("table_id"),
        camera_id=row.get("camera_id"),
        is_read=bool(row.get("is_read", False)),
        source=StatusSource(row["source"]),
        created_at=row["created_at"],
    )


class StateManager:
    """Coordinates database state transitions, occupancy session tracking, alerts, and WebSocket pushes."""

    def __init__(
        self,
        store: StorageBackend,
        ws_manager: WebSocketManager,
        active_cv_count_fn: Optional[Callable[[], int]] = None,
        heartbeat_interval_seconds: float = 10.0,
    ) -> None:
        self._store = store
        self._ws = ws_manager
        self._active_cv_count_fn = active_cv_count_fn
        self._heartbeat_interval_seconds = heartbeat_interval_seconds
        self._last_camera_heartbeat: Dict[str, float] = {}
        self._lock = threading.RLock()

    def set_active_cv_count_fn(self, fn: Callable[[], int]) -> None:
        self._active_cv_count_fn = fn

    def build_overview(self, restaurant_id: str, cv_active_cameras: Optional[int] = None) -> OverviewMetrics:
        if cv_active_cameras is None:
            cv_active_cameras = self._active_cv_count_fn() if self._active_cv_count_fn else 0
        restaurant = self._store.get_restaurant(restaurant_id)
        tables = self._store.list_tables(restaurant_id)
        cameras = self._store.list_cameras(restaurant_id)
        waiting = self._store.list_waitlist(restaurant_id, status=WaitlistStatus.WAITING.value)
        ready = self._store.list_waitlist(restaurant_id, status=WaitlistStatus.READY.value)
        active_waitlist = waiting + ready

        avail = sum(1 for t in tables if t["status"] == TableStatus.AVAILABLE.value)
        occ = sum(1 for t in tables if t["status"] == TableStatus.OCCUPIED.value)
        clean = sum(1 for t in tables if t["status"] == TableStatus.NEEDS_CLEANING.value)
        res = sum(1 for t in tables if t["status"] == TableStatus.RESERVED.value)

        customers_seated = 0
        for t in tables:
            if t["status"] == TableStatus.OCCUPIED.value:
                det = int(t.get("detected_people_count", 0))
                customers_seated += det if det > 0 else min(2, int(t["capacity"]))

        customers_waiting = sum(int(w["party_size"]) for w in active_waitlist)

        demo_active = bool(restaurant and restaurant.get("demo_mode_active"))
        real_cams = [c for c in cameras if c.get("source_type") != "demo"]
        connected_cams = sum(1 for c in real_cams if c["status"] == CameraStatus.CONNECTED.value)
        errored_cams = sum(
            1
            for c in real_cams
            if c.get("is_active") and c["status"] in {CameraStatus.DISCONNECTED.value, CameraStatus.ERROR.value}
        )

        if demo_active:
            mode = SystemMode.DEMO
        elif errored_cams > 0:
            mode = SystemMode.DEGRADED
        elif connected_cams > 0 or cv_active_cameras > 0:
            mode = SystemMode.LIVE_CAMERA
        else:
            mode = SystemMode.IDLE

        return OverviewMetrics(
            total_tables=len(tables),
            available_tables=avail,
            occupied_tables=occ,
            cleaning_tables=clean,
            reserved_tables=res,
            customers_seated=customers_seated,
            customers_waiting=customers_waiting,
            waiting_parties=len(active_waitlist),
            system_mode=mode,
            demo_mode_active=demo_active,
            connected_cameras=connected_cams,
            total_cameras=len(real_cams),
            cv_active_cameras=cv_active_cameras,
        )

    def _emit_notification(
        self,
        restaurant_id: str,
        notif_type: NotificationType,
        severity: str,
        title: str,
        message: str,
        source: StatusSource,
        table_id: Optional[str] = None,
        camera_id: Optional[str] = None,
    ) -> NotificationPublic:
        row = self._store.create_notification(
            {
                "id": f"ntf_{uuid.uuid4().hex[:10]}",
                "restaurant_id": restaurant_id,
                "type": notif_type.value,
                "severity": severity,
                "title": title,
                "message": message,
                "table_id": table_id,
                "camera_id": camera_id,
                "is_read": False,
                "source": source.value,
                "created_at": _utc_iso(),
            }
        )
        pub = to_notification_public(row)
        self._ws.broadcast_threadsafe(restaurant_id, "notification_created", pub.model_dump())
        return pub

    def _notify_matching_waitlist(
        self,
        restaurant_id: str,
        table_row: Dict[str, Any],
        source: StatusSource,
    ) -> None:
        """Alert receptionist if a waiting party matches a newly available table."""
        waiting_list = self._store.list_waitlist(restaurant_id, status=WaitlistStatus.WAITING.value)
        cap = int(table_row["capacity"])
        zone = table_row["zone"]
        for entry in waiting_list:
            pref = entry.get("preferred_zone", "Any")
            if int(entry["party_size"]) <= cap and (pref in {"Any", "", zone}):
                self._store.update_waitlist_entry(
                    restaurant_id,
                    entry["id"],
                    {"status": WaitlistStatus.READY.value},
                )
                self._emit_notification(
                    restaurant_id=restaurant_id,
                    notif_type=NotificationType.GUEST_READY,
                    severity="success",
                    title=f"Ready to seat: {entry['guest_name']} ({entry['party_size']})",
                    message=f"Table {table_row['table_number']} ({zone}, {cap} seats) is now available for {entry['guest_name']}.",
                    source=source,
                    table_id=table_row["id"],
                )
                self._ws.broadcast_threadsafe(
                    restaurant_id,
                    "waitlist_updated",
                    {"entry_id": entry["id"], "status": WaitlistStatus.READY.value},
                )
                break

    def transition_table_status(
        self,
        restaurant_id: str,
        table_id: str,
        new_status: TableStatus,
        source: StatusSource,
        detected_people_count: Optional[int] = None,
        notes: Optional[str] = None,
        actor: str = "system",
    ) -> Optional[TablePublic]:
        with self._lock:
            return self._transition_table_status_locked(
                restaurant_id,
                table_id,
                new_status,
                source,
                detected_people_count=detected_people_count,
                notes=notes,
                actor=actor,
            )

    def _transition_table_status_locked(
        self,
        restaurant_id: str,
        table_id: str,
        new_status: TableStatus,
        source: StatusSource,
        detected_people_count: Optional[int] = None,
        notes: Optional[str] = None,
        actor: str = "system",
    ) -> Optional[TablePublic]:
        table = self._store.get_table(restaurant_id, table_id)
        if not table:
            return None

        old_status = TableStatus(table["status"])
        now = _utc_now()
        now_iso = now.isoformat()

        updates: Dict[str, Any] = {
            "last_status_update": now_iso,
            "status_source": source.value,
        }
        if detected_people_count is not None:
            updates["detected_people_count"] = detected_people_count
        if notes is not None:
            updates["notes"] = notes

        status_changed = old_status != new_status
        if status_changed:
            updates["status"] = new_status.value

            # Closing an occupancy session if leaving OCCUPIED
            if old_status == TableStatus.OCCUPIED:
                started = _parse_iso(table.get("occupied_since"))
                duration_sec = max(0, int((now - started).total_seconds())) if started else 0
                self._store.close_active_occupancy_session(
                    restaurant_id,
                    table_id,
                    ended_at=now_iso,
                    duration_seconds=duration_sec,
                )
                updates["occupied_since"] = None
                if detected_people_count is None:
                    updates["detected_people_count"] = 0

            # Opening an occupancy session if entering OCCUPIED
            if new_status == TableStatus.OCCUPIED:
                updates["occupied_since"] = now_iso
                party_est = (
                    detected_people_count
                    if (detected_people_count is not None and detected_people_count > 0)
                    else min(2, int(table["capacity"]))
                )
                if detected_people_count is None:
                    updates["detected_people_count"] = party_est
                self._store.open_occupancy_session(
                    {
                        "id": f"ses_{uuid.uuid4().hex[:10]}",
                        "restaurant_id": restaurant_id,
                        "table_id": table_id,
                        "table_number": table["table_number"],
                        "started_at": now_iso,
                        "party_size": party_est,
                        "source": source.value,
                    }
                )

        updated_row = self._store.update_table(restaurant_id, table_id, updates)
        if not updated_row:
            return None

        table_pub = to_table_public(updated_row)
        self._ws.broadcast_threadsafe(restaurant_id, "table_updated", table_pub.model_dump())

        if status_changed:
            self._store.record_event(
                {
                    "id": f"evt_{uuid.uuid4().hex[:10]}",
                    "restaurant_id": restaurant_id,
                    "event_type": "TABLE_STATUS_CHANGED",
                    "entity_type": "table",
                    "entity_id": table_id,
                    "payload": {
                        "table_number": table["table_number"],
                        "from": old_status.value,
                        "to": new_status.value,
                        "actor": actor,
                    },
                    "source": source.value,
                    "created_at": now_iso,
                }
            )

            prefix = "[DEMO] " if source == StatusSource.DEMO_SIM else ""
            if new_status == TableStatus.AVAILABLE:
                self._emit_notification(
                    restaurant_id=restaurant_id,
                    notif_type=NotificationType.TABLE_AVAILABLE,
                    severity="success",
                    title=f"{prefix}Table {table['table_number']} is now available",
                    message=f"{table['zone']} • {table['capacity']} seats ready for guests.",
                    source=source,
                    table_id=table_id,
                )
                self._notify_matching_waitlist(restaurant_id, updated_row, source)
            elif new_status == TableStatus.OCCUPIED:
                self._emit_notification(
                    restaurant_id=restaurant_id,
                    notif_type=NotificationType.TABLE_OCCUPIED,
                    severity="info",
                    title=f"{prefix}Table {table['table_number']} occupied",
                    message=f"Detected {table_pub.detected_people_count} guest(s) in {table['zone']}.",
                    source=source,
                    table_id=table_id,
                )
            elif new_status == TableStatus.NEEDS_CLEANING:
                self._emit_notification(
                    restaurant_id=restaurant_id,
                    notif_type=NotificationType.NEEDS_CLEANING,
                    severity="warning",
                    title=f"{prefix}Table {table['table_number']} needs cleaning",
                    message=f"Guests departed from {table['zone']}. Mark available once reset.",
                    source=source,
                    table_id=table_id,
                )

            overview = self.build_overview(restaurant_id)
            self._ws.broadcast_threadsafe(restaurant_id, "overview_updated", overview.model_dump())
        elif (
            old_status == TableStatus.OCCUPIED
            and detected_people_count is not None
            and detected_people_count != int(table.get("detected_people_count", 0))
        ):
            overview = self.build_overview(restaurant_id)
            self._ws.broadcast_threadsafe(restaurant_id, "overview_updated", overview.model_dump())

        return table_pub

    def apply_cv_batch(
        self,
        restaurant_id: str,
        camera_id: str,
        detections: List[Dict[str, Any]],
        person_boxes: List[List[float]],
        timestamp: str,
    ) -> List[TablePublic]:
        """Process real CV detection outputs for tables linked to a camera."""
        with self._lock:
            return self._apply_cv_batch_locked(restaurant_id, camera_id, detections, person_boxes, timestamp)

    def _apply_cv_batch_locked(
        self,
        restaurant_id: str,
        camera_id: str,
        detections: List[Dict[str, Any]],
        person_boxes: List[List[float]],
        timestamp: str,
    ) -> List[TablePublic]:
        restaurant = self._store.get_restaurant(restaurant_id)
        auto_clean = bool(restaurant.get("auto_needs_cleaning", True)) if restaurant else True

        cam = self._store.get_camera(restaurant_id, camera_id)
        now_mono = time.monotonic()
        last_hb = self._last_camera_heartbeat.get(camera_id, 0.0)
        already_connected = bool(
            cam and cam["status"] == CameraStatus.CONNECTED.value and not cam.get("last_error")
        )
        if not already_connected or (now_mono - last_hb) >= self._heartbeat_interval_seconds:
            self._store.update_camera(
                restaurant_id,
                camera_id,
                {"last_frame_at": timestamp, "status": CameraStatus.CONNECTED.value, "last_error": None},
            )
            self._last_camera_heartbeat[camera_id] = now_mono

        updated_tables: List[TablePublic] = []
        for det in detections:
            table_id = det["table_id"]
            table = self._store.get_table(restaurant_id, table_id)
            if not table:
                continue

            current_status = TableStatus(table["status"])
            occupied = bool(det["occupied"])
            people_count = int(det.get("people_count", 0))

            if occupied:
                if current_status in {TableStatus.AVAILABLE, TableStatus.RESERVED}:
                    res = self.transition_table_status(
                        restaurant_id,
                        table_id,
                        TableStatus.OCCUPIED,
                        source=StatusSource.AI_CV,
                        detected_people_count=max(1, people_count),
                        actor="cv_engine",
                    )
                    if res:
                        updated_tables.append(res)
                elif current_status == TableStatus.OCCUPIED and people_count != int(table.get("detected_people_count", 0)):
                    res = self.transition_table_status(
                        restaurant_id,
                        table_id,
                        TableStatus.OCCUPIED,
                        source=StatusSource.AI_CV,
                        detected_people_count=max(1, people_count),
                        actor="cv_engine",
                    )
                    if res:
                        updated_tables.append(res)
                # If NEEDS_CLEANING and someone briefly enters (e.g. busser/staff cleaning),
                # keep NEEDS_CLEANING until receptionist marks clean or clears it.
            else:
                if current_status == TableStatus.OCCUPIED:
                    target = TableStatus.NEEDS_CLEANING if auto_clean else TableStatus.AVAILABLE
                    res = self.transition_table_status(
                        restaurant_id,
                        table_id,
                        target,
                        source=StatusSource.AI_CV,
                        detected_people_count=0,
                        actor="cv_engine",
                    )
                    if res:
                        updated_tables.append(res)

        self._ws.broadcast_threadsafe(
            restaurant_id,
            "cv_overlay",
            {
                "camera_id": camera_id,
                "timestamp": timestamp,
                "person_count": len(person_boxes),
                "person_boxes": person_boxes,
            },
        )
        return updated_tables

    def update_camera_health(
        self,
        restaurant_id: str,
        camera_id: str,
        new_status: CameraStatus,
        message: Optional[str] = None,
        source: StatusSource = StatusSource.AI_CV,
    ) -> Optional[Dict[str, Any]]:
        cam = self._store.get_camera(restaurant_id, camera_id)
        if not cam:
            return None

        old_status = CameraStatus(cam["status"])
        updates: Dict[str, Any] = {
            "status": new_status.value,
            "last_error": message if new_status in {CameraStatus.DISCONNECTED, CameraStatus.ERROR} else None,
        }
        if new_status == CameraStatus.CONNECTED:
            updates["last_frame_at"] = _utc_iso()

        updated = self._store.update_camera(restaurant_id, camera_id, updates)
        if old_status != new_status:
            prefix = "[DEMO] " if source == StatusSource.DEMO_SIM else ""
            if new_status in {CameraStatus.DISCONNECTED, CameraStatus.ERROR}:
                self._emit_notification(
                    restaurant_id=restaurant_id,
                    notif_type=NotificationType.CAMERA_DISCONNECTED,
                    severity="error",
                    title=f"{prefix}Camera disconnected: {cam['name']}",
                    message=message or f"Lost video feed in {cam['zone']}. Check RTSP stream.",
                    source=source,
                    camera_id=camera_id,
                )
            elif new_status == CameraStatus.CONNECTED and old_status in {
                CameraStatus.DISCONNECTED,
                CameraStatus.ERROR,
                CameraStatus.CONNECTING,
            }:
                self._emit_notification(
                    restaurant_id=restaurant_id,
                    notif_type=NotificationType.CAMERA_RECONNECTED,
                    severity="success",
                    title=f"{prefix}Camera connected: {cam['name']}",
                    message=f"Live feed restored for {cam['zone']}.",
                    source=source,
                    camera_id=camera_id,
                )

            self._ws.broadcast_threadsafe(
                restaurant_id,
                "camera_health",
                {
                    "camera_id": camera_id,
                    "status": new_status.value,
                    "message": message,
                },
            )
            overview = self.build_overview(restaurant_id)
            self._ws.broadcast_threadsafe(restaurant_id, "overview_updated", overview.model_dump())

        return updated

    def apply_layout_update(
        self,
        restaurant_id: str,
        camera_id: str,
        logical_tables: List[Dict[str, Any]],
        events: Optional[List[Dict[str, Any]]] = None,
        zone_default: Optional[str] = None,
    ) -> List[TablePublic]:
        """Reconcile autonomously detected logical tables (including joins/splits/moves) into storage & WS."""
        with self._lock:
            return self._apply_layout_update_locked(restaurant_id, camera_id, logical_tables, events, zone_default)

    def _apply_layout_update_locked(
        self,
        restaurant_id: str,
        camera_id: str,
        logical_tables: List[Dict[str, Any]],
        events: Optional[List[Dict[str, Any]]] = None,
        zone_default: Optional[str] = None,
    ) -> List[TablePublic]:
        events = events or []
        cam = self._store.get_camera(restaurant_id, camera_id)
        default_zone = zone_default or (cam["zone"] if cam else "Main Dining")
        now_dt = _utc_now()
        now_iso = now_dt.isoformat()

        existing_rows = [
            t for t in self._store.list_tables(restaurant_id) if t.get("camera_id") == camera_id
        ]
        by_number = {t["table_number"]: t for t in existing_rows}
        target_numbers = {lt["logical_id"] for lt in logical_tables}
        claimed_physical_ids: set[str] = set()
        for lt in logical_tables:
            claimed_physical_ids.update(lt.get("physical_ids") or [lt["logical_id"]])

        # Close open occupancy sessions & remove superseded rows (merged/split or retired auto-detected rows),
        # while preserving manually created camera tables whose physical IDs were not merged/split.
        superseded_rows = []
        for t in existing_rows:
            if t["table_number"] in target_numbers:
                continue
            row_phys = set(t.get("constituent_physical_ids") or [t["table_number"]])
            if t.get("is_auto_detected", False) or bool(row_phys & claimed_physical_ids):
                superseded_rows.append(t)
        superseded_by_phys: Dict[str, Dict[str, Any]] = {}
        for row in superseded_rows:
            phys_list = row.get("constituent_physical_ids") or [row["table_number"]]
            for pid in phys_list:
                superseded_by_phys[pid] = row

        for row in superseded_rows:
            if row["status"] == TableStatus.OCCUPIED.value:
                started = _parse_iso(row.get("occupied_since"))
                dur = max(0, int((now_dt - started).total_seconds())) if started else 0
                self._store.close_active_occupancy_session(restaurant_id, row["id"], now_iso, dur)
            self._store.delete_table(restaurant_id, row["id"])

        reconciled: List[TablePublic] = []
        for lt in logical_tables:
            lid = str(lt["logical_id"])
            phys_ids = list(lt.get("physical_ids") or [lid])
            region_pts = [
                {"x": float(px), "y": float(py)} for px, py in lt.get("occupancy_polygon_norm", [])
            ]
            uncertain = bool(lt.get("occupancy_uncertain", False))
            per_phys_counts: Dict[str, int] = dict(lt.get("per_physical_counts") or {})
            attr_people = sum(per_phys_counts.values()) if per_phys_counts else int(lt.get("detected_people_count", 0))

            existing = by_number.get(lid)
            if existing is not None:
                # Persistent logical identity: smoothly update coordinates/geometry in place
                updates: Dict[str, Any] = {
                    "floor_x": float(lt["floor_x"]),
                    "floor_y": float(lt["floor_y"]),
                    "floor_w": float(lt["floor_w"]),
                    "floor_h": float(lt["floor_h"]),
                    "capacity": int(lt["capacity"]),
                    "occupancy_region": region_pts or existing.get("occupancy_region"),
                    "is_merged": bool(lt.get("is_merged", len(phys_ids) > 1)),
                    "constituent_physical_ids": phys_ids,
                    "is_auto_detected": True,
                    "orientation_deg": float(lt.get("orientation_deg", 0.0)),
                    "occupancy_uncertain": uncertain,
                    "layout_state": str(lt.get("layout_state", "ACTIVE")),
                }
                row = self._store.update_table(restaurant_id, existing["id"], updates)
                if row:
                    reconciled.append(to_table_public(row))
                continue

            # New logical row formed by join (T1+T2), separation (T1, T2), or autonomous discovery
            ancestor_rows = [superseded_by_phys[pid] for pid in phys_ids if pid in superseded_by_phys]
            # Evaluate initial occupancy carefully per constituent without merging historical logs
            new_status = TableStatus.AVAILABLE.value
            new_people = 0
            occupied_since: Optional[str] = None
            source_val = StatusSource.AI_CV.value

            if per_phys_counts:
                relevant_people = (
                    int(lt.get("detected_people_count", 0))
                    if len(phys_ids) > 1
                    else int(per_phys_counts.get(phys_ids[0], 0))
                )
            else:
                relevant_people = attr_people

            if relevant_people > 0:
                new_status = TableStatus.OCCUPIED.value
                new_people = relevant_people
                prev_occupied = [
                    a.get("occupied_since")
                    for a in ancestor_rows
                    if a.get("status") == TableStatus.OCCUPIED.value and a.get("occupied_since")
                ]
                occupied_since = min(prev_occupied) if prev_occupied else now_iso
            elif len(phys_ids) > 1 and any(a.get("status") == TableStatus.OCCUPIED.value for a in ancestor_rows):
                # Preserve confirmed occupancy across join even if attribution returned 0 on the transition frame
                if int(lt.get("detected_people_count", 0)) == 0:
                    new_status = TableStatus.OCCUPIED.value
                    new_people = sum(int(a.get("detected_people_count", 0)) for a in ancestor_rows) or 1
                    prev_occupied = [
                        a.get("occupied_since")
                        for a in ancestor_rows
                        if a.get("status") == TableStatus.OCCUPIED.value and a.get("occupied_since")
                    ]
                    occupied_since = min(prev_occupied) if prev_occupied else now_iso
            elif len(phys_ids) == 1 and ancestor_rows and ancestor_rows[0].get("status") == TableStatus.RESERVED.value:
                new_status = TableStatus.RESERVED.value
                source_val = ancestor_rows[0].get("status_source", StatusSource.MANUAL.value)

            zone_val = ancestor_rows[0]["zone"] if ancestor_rows else default_zone
            new_row = self._store.create_table(
                {
                    "id": f"tbl_{uuid.uuid4().hex[:8]}",
                    "restaurant_id": restaurant_id,
                    "table_number": lid,
                    "capacity": int(lt["capacity"]),
                    "zone": zone_val,
                    "floor_x": float(lt["floor_x"]),
                    "floor_y": float(lt["floor_y"]),
                    "floor_w": float(lt["floor_w"]),
                    "floor_h": float(lt["floor_h"]),
                    "camera_id": camera_id,
                    "occupancy_region": region_pts or None,
                    "status": new_status,
                    "status_source": source_val,
                    "occupied_since": occupied_since,
                    "detected_people_count": new_people,
                    "last_status_update": now_iso,
                    "notes": f"Merged physical tables: {', '.join(phys_ids)}" if len(phys_ids) > 1 else "",
                    "is_merged": bool(lt.get("is_merged", len(phys_ids) > 1)),
                    "constituent_physical_ids": phys_ids,
                    "is_auto_detected": True,
                    "orientation_deg": float(lt.get("orientation_deg", 0.0)),
                    "occupancy_uncertain": uncertain,
                    "layout_state": str(lt.get("layout_state", "ACTIVE")),
                }
            )
            if new_status == TableStatus.OCCUPIED.value:
                self._store.open_occupancy_session(
                    {
                        "id": f"occ_{uuid.uuid4().hex[:10]}",
                        "restaurant_id": restaurant_id,
                        "table_id": new_row["id"],
                        "table_number": lid,
                        "started_at": occupied_since or now_iso,
                        "party_size": max(1, new_people),
                        "source": StatusSource.AI_CV.value,
                    }
                )
            reconciled.append(to_table_public(new_row))

        for ev in events:
            ev_type = str(ev.get("event_type", "LAYOUT_CHANGED"))
            lid = str(ev.get("logical_id", ""))
            reason = str(ev.get("reason", ""))
            self._store.record_event(
                {
                    "id": f"evt_{uuid.uuid4().hex[:10]}",
                    "restaurant_id": restaurant_id,
                    "event_type": ev_type,
                    "entity_type": "layout",
                    "entity_id": lid or camera_id,
                    "payload": ev,
                    "source": StatusSource.AI_CV.value,
                    "created_at": now_iso,
                }
            )
            if ev_type in {"TABLE_JOINED", "TABLE_SEPARATED"}:
                self._emit_notification(
                    restaurant_id=restaurant_id,
                    notif_type=NotificationType.SYSTEM,
                    severity="info",
                    title=f"Layout updated: {lid}",
                    message=reason,
                    source=StatusSource.AI_CV,
                    camera_id=camera_id,
                )

        all_tables = [to_table_public(r) for r in self._store.list_tables(restaurant_id)]
        self._ws.broadcast_threadsafe(
            restaurant_id,
            "layout_updated",
            {
                "camera_id": camera_id,
                "tables": [t.model_dump() for t in reconciled],
                "events": events,
                "timestamp": now_iso,
            },
        )
        self._ws.broadcast_threadsafe(
            restaurant_id,
            "tables_snapshot",
            [t.model_dump() for t in all_tables],
        )
        overview = self.build_overview(restaurant_id)
        self._ws.broadcast_threadsafe(restaurant_id, "overview_updated", overview.model_dump())
        return reconciled
