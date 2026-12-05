"""SQLite storage backend providing durable local persistence with WAL concurrency."""

from __future__ import annotations

import json
import os
import sqlite3
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Set

from .base import StorageBackend


class SQLiteStorage(StorageBackend):
    """Thread-safe SQLite repository implementing StorageBackend."""

    def __init__(self, db_path: str) -> None:
        self._db_path = db_path
        self._lock = threading.RLock()
        self._conn: Optional[sqlite3.Connection] = None

    def _enforce_restrictive_permissions(self) -> None:
        """Ensure the SQLite DB and its WAL/SHM sidecars are owner-read/write only (0o600)."""
        if not self._db_path or self._db_path == ":memory:":
            return
        for suffix in ("", "-wal", "-shm"):
            target = Path(f"{self._db_path}{suffix}")
            if target.exists():
                try:
                    os.chmod(target, 0o600)
                except OSError:
                    pass

    def _get_conn(self) -> sqlite3.Connection:
        if self._conn is None:
            Path(self._db_path).parent.mkdir(parents=True, exist_ok=True)
            self._conn = sqlite3.connect(self._db_path, check_same_thread=False)
            self._conn.row_factory = sqlite3.Row
            self._conn.execute("PRAGMA journal_mode=WAL;")
            self._conn.execute("PRAGMA foreign_keys=ON;")
            self._enforce_restrictive_permissions()
        return self._conn

    @staticmethod
    def _filter_cols(updates: Dict[str, Any], allowed: Set[str]) -> Dict[str, Any]:
        return {k: v for k, v in updates.items() if k in allowed}

    def close(self) -> None:
        with self._lock:
            if self._conn is not None:
                self._conn.close()
                self._conn = None

    def initialize(self) -> None:
        with self._lock:
            conn = self._get_conn()
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS restaurants (
                    id TEXT PRIMARY KEY,
                    name TEXT NOT NULL,
                    zones_json TEXT NOT NULL,
                    occupy_confirm_seconds REAL NOT NULL DEFAULT 5.0,
                    vacate_confirm_seconds REAL NOT NULL DEFAULT 12.0,
                    grace_period_seconds REAL NOT NULL DEFAULT 6.0,
                    auto_needs_cleaning INTEGER NOT NULL DEFAULT 1,
                    yolo_model TEXT NOT NULL DEFAULT 'yolov8s.pt',
                    demo_mode_active INTEGER NOT NULL DEFAULT 0,
                    created_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS users (
                    id TEXT PRIMARY KEY,
                    restaurant_id TEXT NOT NULL,
                    name TEXT NOT NULL,
                    email TEXT NOT NULL UNIQUE,
                    password_hash TEXT NOT NULL,
                    role TEXT NOT NULL,
                    is_active INTEGER NOT NULL DEFAULT 1,
                    created_at TEXT NOT NULL,
                    FOREIGN KEY (restaurant_id) REFERENCES restaurants(id) ON DELETE CASCADE
                );

                CREATE TABLE IF NOT EXISTS cameras (
                    id TEXT PRIMARY KEY,
                    restaurant_id TEXT NOT NULL,
                    name TEXT NOT NULL,
                    zone TEXT NOT NULL,
                    source_type TEXT NOT NULL,
                    encrypted_stream_url TEXT NOT NULL,
                    status TEXT NOT NULL,
                    is_active INTEGER NOT NULL DEFAULT 1,
                    fps_target REAL NOT NULL DEFAULT 4.0,
                    last_frame_at TEXT,
                    last_error TEXT,
                    created_at TEXT NOT NULL,
                    FOREIGN KEY (restaurant_id) REFERENCES restaurants(id) ON DELETE CASCADE
                );

                CREATE TABLE IF NOT EXISTS tables (
                    id TEXT PRIMARY KEY,
                    restaurant_id TEXT NOT NULL,
                    table_number TEXT NOT NULL,
                    capacity INTEGER NOT NULL,
                    zone TEXT NOT NULL,
                    floor_x REAL NOT NULL,
                    floor_y REAL NOT NULL,
                    floor_w REAL NOT NULL,
                    floor_h REAL NOT NULL,
                    camera_id TEXT,
                    occupancy_region_json TEXT,
                    status TEXT NOT NULL,
                    status_source TEXT NOT NULL,
                    occupied_since TEXT,
                    detected_people_count INTEGER NOT NULL DEFAULT 0,
                    last_status_update TEXT NOT NULL,
                    notes TEXT NOT NULL DEFAULT '',
                    FOREIGN KEY (restaurant_id) REFERENCES restaurants(id) ON DELETE CASCADE,
                    FOREIGN KEY (camera_id) REFERENCES cameras(id) ON DELETE SET NULL
                );

                CREATE TABLE IF NOT EXISTS occupancy_sessions (
                    id TEXT PRIMARY KEY,
                    restaurant_id TEXT NOT NULL,
                    table_id TEXT NOT NULL,
                    table_number TEXT NOT NULL,
                    started_at TEXT NOT NULL,
                    ended_at TEXT,
                    duration_seconds INTEGER,
                    party_size INTEGER NOT NULL DEFAULT 1,
                    source TEXT NOT NULL,
                    FOREIGN KEY (restaurant_id) REFERENCES restaurants(id) ON DELETE CASCADE
                );

                CREATE TABLE IF NOT EXISTS waitlist (
                    id TEXT PRIMARY KEY,
                    restaurant_id TEXT NOT NULL,
                    guest_name TEXT NOT NULL,
                    party_size INTEGER NOT NULL,
                    preferred_zone TEXT NOT NULL,
                    phone TEXT NOT NULL DEFAULT '',
                    notes TEXT NOT NULL DEFAULT '',
                    arrived_at TEXT NOT NULL,
                    seated_at TEXT,
                    cancelled_at TEXT,
                    status TEXT NOT NULL,
                    assigned_table_id TEXT,
                    wait_minutes_actual INTEGER
                );

                CREATE TABLE IF NOT EXISTS reservations (
                    id TEXT PRIMARY KEY,
                    restaurant_id TEXT NOT NULL,
                    guest_name TEXT NOT NULL,
                    party_size INTEGER NOT NULL,
                    reserved_for TEXT NOT NULL,
                    table_id TEXT,
                    preferred_zone TEXT NOT NULL,
                    phone TEXT NOT NULL DEFAULT '',
                    notes TEXT NOT NULL DEFAULT '',
                    status TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS notifications (
                    id TEXT PRIMARY KEY,
                    restaurant_id TEXT NOT NULL,
                    type TEXT NOT NULL,
                    severity TEXT NOT NULL,
                    title TEXT NOT NULL,
                    message TEXT NOT NULL,
                    table_id TEXT,
                    camera_id TEXT,
                    is_read INTEGER NOT NULL DEFAULT 0,
                    source TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS events (
                    id TEXT PRIMARY KEY,
                    restaurant_id TEXT NOT NULL,
                    event_type TEXT NOT NULL,
                    entity_type TEXT NOT NULL,
                    entity_id TEXT NOT NULL,
                    payload_json TEXT NOT NULL,
                    source TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS customers (
                    id TEXT PRIMARY KEY,
                    restaurant_id TEXT NOT NULL,
                    full_name TEXT NOT NULL,
                    phone_normalized TEXT NOT NULL,
                    phone_display TEXT NOT NULL DEFAULT '',
                    age_group TEXT,
                    consent_status TEXT NOT NULL DEFAULT 'GRANTED',
                    consent_updated_at TEXT NOT NULL,
                    first_visit_at TEXT,
                    last_visit_at TEXT,
                    total_visits INTEGER NOT NULL DEFAULT 0,
                    total_spent_paise INTEGER NOT NULL DEFAULT 0,
                    is_demo INTEGER NOT NULL DEFAULT 0,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    UNIQUE (restaurant_id, phone_normalized, is_demo),
                    FOREIGN KEY (restaurant_id) REFERENCES restaurants(id) ON DELETE CASCADE
                );

                CREATE TABLE IF NOT EXISTS customer_consents (
                    id TEXT PRIMARY KEY,
                    restaurant_id TEXT NOT NULL,
                    customer_id TEXT NOT NULL,
                    action TEXT NOT NULL,
                    purpose TEXT NOT NULL DEFAULT 'loyalty_purchase_history',
                    recorded_by TEXT NOT NULL,
                    notes TEXT NOT NULL DEFAULT '',
                    is_demo INTEGER NOT NULL DEFAULT 0,
                    created_at TEXT NOT NULL,
                    FOREIGN KEY (restaurant_id) REFERENCES restaurants(id) ON DELETE CASCADE
                );

                CREATE TABLE IF NOT EXISTS bills (
                    id TEXT PRIMARY KEY,
                    restaurant_id TEXT NOT NULL,
                    bill_number TEXT NOT NULL,
                    table_id TEXT,
                    table_number TEXT,
                    customer_id TEXT,
                    recorded_age_group TEXT,
                    party_size INTEGER,
                    gross_paise INTEGER NOT NULL,
                    discount_paise INTEGER NOT NULL DEFAULT 0,
                    tax_paise INTEGER NOT NULL DEFAULT 0,
                    refund_paise INTEGER NOT NULL DEFAULT 0,
                    net_paise INTEGER NOT NULL,
                    payment_method TEXT NOT NULL DEFAULT 'UPI',
                    payment_status TEXT NOT NULL DEFAULT 'PAID',
                    pos_external_id TEXT,
                    pos_source TEXT NOT NULL DEFAULT 'MANUAL_DRAWER',
                    closed_at TEXT NOT NULL,
                    is_demo INTEGER NOT NULL DEFAULT 0,
                    created_by TEXT NOT NULL DEFAULT '',
                    created_at TEXT NOT NULL,
                    FOREIGN KEY (restaurant_id) REFERENCES restaurants(id) ON DELETE CASCADE,
                    FOREIGN KEY (customer_id) REFERENCES customers(id) ON DELETE SET NULL
                );

                CREATE TABLE IF NOT EXISTS bill_items (
                    id TEXT PRIMARY KEY,
                    restaurant_id TEXT NOT NULL,
                    bill_id TEXT NOT NULL,
                    item_name TEXT NOT NULL,
                    category TEXT NOT NULL,
                    quantity INTEGER NOT NULL,
                    unit_price_paise INTEGER NOT NULL,
                    line_total_paise INTEGER NOT NULL,
                    is_demo INTEGER NOT NULL DEFAULT 0,
                    FOREIGN KEY (bill_id) REFERENCES bills(id) ON DELETE CASCADE
                );

                CREATE TABLE IF NOT EXISTS intelligence_audit_logs (
                    id TEXT PRIMARY KEY,
                    restaurant_id TEXT NOT NULL,
                    actor_user_id TEXT NOT NULL,
                    actor_email TEXT NOT NULL,
                    action TEXT NOT NULL,
                    target_type TEXT NOT NULL,
                    target_id TEXT NOT NULL,
                    details_json TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );

                CREATE INDEX IF NOT EXISTS idx_customers_rest_demo ON customers(restaurant_id, is_demo);
                CREATE INDEX IF NOT EXISTS idx_bills_rest_demo_closed ON bills(restaurant_id, is_demo, closed_at DESC);
                CREATE INDEX IF NOT EXISTS idx_bills_customer ON bills(customer_id);
                CREATE INDEX IF NOT EXISTS idx_bill_items_bill ON bill_items(bill_id);

                CREATE TABLE IF NOT EXISTS revoked_tokens (
                    jti TEXT PRIMARY KEY,
                    expires_at TEXT NOT NULL,
                    revoked_at TEXT NOT NULL
                );
                """
            )
            cols = {r["name"] for r in conn.execute("PRAGMA table_info(restaurants)").fetchall()}
            if "yolo_model" not in cols:
                conn.execute("ALTER TABLE restaurants ADD COLUMN yolo_model TEXT NOT NULL DEFAULT 'yolov8s.pt'")
            if "autonomous_layout_enabled" not in cols:
                conn.execute(
                    "ALTER TABLE restaurants ADD COLUMN autonomous_layout_enabled INTEGER NOT NULL DEFAULT 1"
                )
            if "loyalty_config_json" not in cols:
                conn.execute(
                    "ALTER TABLE restaurants ADD COLUMN loyalty_config_json TEXT NOT NULL DEFAULT "
                    "'{\"occasional_min\": 2, \"regular_min\": 4, \"frequent_min\": 7, \"dormant_days\": 60}'"
                )
            table_cols = {r["name"] for r in conn.execute("PRAGMA table_info(tables)").fetchall()}
            if "is_merged" not in table_cols:
                conn.execute("ALTER TABLE tables ADD COLUMN is_merged INTEGER NOT NULL DEFAULT 0")
            if "constituent_physical_ids_json" not in table_cols:
                conn.execute("ALTER TABLE tables ADD COLUMN constituent_physical_ids_json TEXT NOT NULL DEFAULT '[]'")
            if "is_auto_detected" not in table_cols:
                conn.execute("ALTER TABLE tables ADD COLUMN is_auto_detected INTEGER NOT NULL DEFAULT 0")
            if "orientation_deg" not in table_cols:
                conn.execute("ALTER TABLE tables ADD COLUMN orientation_deg REAL NOT NULL DEFAULT 0.0")
            if "occupancy_uncertain" not in table_cols:
                conn.execute("ALTER TABLE tables ADD COLUMN occupancy_uncertain INTEGER NOT NULL DEFAULT 0")
            if "layout_state" not in table_cols:
                conn.execute("ALTER TABLE tables ADD COLUMN layout_state TEXT NOT NULL DEFAULT 'ACTIVE'")
            conn.commit()
            self._enforce_restrictive_permissions()

    @staticmethod
    def _row_to_restaurant(row: sqlite3.Row) -> Dict[str, Any]:
        d = dict(row)
        d["zones"] = json.loads(d.pop("zones_json"))
        d["auto_needs_cleaning"] = bool(d["auto_needs_cleaning"])
        d["demo_mode_active"] = bool(d["demo_mode_active"])
        d["autonomous_layout_enabled"] = bool(d.get("autonomous_layout_enabled", 1))
        return d

    @staticmethod
    def _row_to_table(row: sqlite3.Row) -> Dict[str, Any]:
        d = dict(row)
        reg = d.pop("occupancy_region_json")
        d["occupancy_region"] = json.loads(reg) if reg else None
        phys_raw = d.pop("constituent_physical_ids_json", None)
        d["constituent_physical_ids"] = json.loads(phys_raw) if phys_raw else [d["table_number"]]
        d["is_merged"] = bool(d.get("is_merged", 0))
        d["is_auto_detected"] = bool(d.get("is_auto_detected", 0))
        d["orientation_deg"] = float(d.get("orientation_deg", 0.0) or 0.0)
        d["occupancy_uncertain"] = bool(d.get("occupancy_uncertain", 0))
        d["layout_state"] = d.get("layout_state") or "ACTIVE"
        return d

    def count_users(self) -> int:
        with self._lock:
            row = self._get_conn().execute("SELECT COUNT(*) AS cnt FROM users").fetchone()
            return int(row["cnt"])

    def get_default_restaurant(self) -> Optional[Dict[str, Any]]:
        with self._lock:
            row = self._get_conn().execute("SELECT * FROM restaurants ORDER BY created_at ASC LIMIT 1").fetchone()
            return self._row_to_restaurant(row) if row else None

    def get_restaurant(self, restaurant_id: str) -> Optional[Dict[str, Any]]:
        with self._lock:
            row = self._get_conn().execute("SELECT * FROM restaurants WHERE id = ?", (restaurant_id,)).fetchone()
            return self._row_to_restaurant(row) if row else None

    def create_restaurant(self, data: Dict[str, Any]) -> Dict[str, Any]:
        with self._lock:
            conn = self._get_conn()
            conn.execute(
                """
                INSERT INTO restaurants (
                    id, name, zones_json, occupy_confirm_seconds, vacate_confirm_seconds,
                    grace_period_seconds, auto_needs_cleaning, yolo_model, demo_mode_active, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    data["id"],
                    data["name"],
                    json.dumps(data["zones"]),
                    data.get("occupy_confirm_seconds", 5.0),
                    data.get("vacate_confirm_seconds", 12.0),
                    data.get("grace_period_seconds", 6.0),
                    int(data.get("auto_needs_cleaning", True)),
                    data.get("yolo_model", "yolov8s.pt"),
                    int(data.get("demo_mode_active", False)),
                    data["created_at"],
                ),
            )
            conn.commit()
            return self.get_restaurant(data["id"])  # type: ignore[return-value]

    def update_restaurant(self, restaurant_id: str, updates: Dict[str, Any]) -> Dict[str, Any]:
        allowed = {
            "name",
            "zones_json",
            "occupy_confirm_seconds",
            "vacate_confirm_seconds",
            "grace_period_seconds",
            "auto_needs_cleaning",
            "autonomous_layout_enabled",
            "yolo_model",
            "demo_mode_active",
            "loyalty_config_json",
        }
        with self._lock:
            mapped: Dict[str, Any] = {}
            for k, v in updates.items():
                if k == "zones":
                    mapped["zones_json"] = json.dumps(v)
                elif k in {"auto_needs_cleaning", "demo_mode_active", "autonomous_layout_enabled"}:
                    mapped[k] = int(bool(v))
                elif k in allowed:
                    mapped[k] = v
            if mapped:
                cols = ", ".join(f"{k} = ?" for k in mapped)
                vals = list(mapped.values()) + [restaurant_id]
                conn = self._get_conn()
                conn.execute(f"UPDATE restaurants SET {cols} WHERE id = ?", vals)
                conn.commit()
            row = self._get_conn().execute("SELECT * FROM restaurants WHERE id = ?", (restaurant_id,)).fetchone()
            return self._row_to_restaurant(row)

    def create_user(self, data: Dict[str, Any]) -> Dict[str, Any]:
        with self._lock:
            conn = self._get_conn()
            conn.execute(
                """
                INSERT INTO users (id, restaurant_id, name, email, password_hash, role, is_active, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    data["id"],
                    data["restaurant_id"],
                    data["name"],
                    data["email"].lower(),
                    data["password_hash"],
                    data["role"],
                    int(data.get("is_active", True)),
                    data["created_at"],
                ),
            )
            conn.commit()
            return self.get_user_by_id(data["id"])  # type: ignore[return-value]

    def get_user_by_email(self, email: str) -> Optional[Dict[str, Any]]:
        with self._lock:
            row = self._get_conn().execute("SELECT * FROM users WHERE email = ?", (email.lower(),)).fetchone()
            return dict(row) if row else None

    def get_user_by_id(self, user_id: str) -> Optional[Dict[str, Any]]:
        with self._lock:
            row = self._get_conn().execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
            return dict(row) if row else None

    def list_users(self, restaurant_id: str) -> List[Dict[str, Any]]:
        with self._lock:
            rows = self._get_conn().execute(
                "SELECT id, restaurant_id, name, email, role, is_active, created_at FROM users WHERE restaurant_id = ? ORDER BY created_at ASC",
                (restaurant_id,),
            ).fetchall()
            return [dict(r) for r in rows]

    def create_camera(self, data: Dict[str, Any]) -> Dict[str, Any]:
        with self._lock:
            conn = self._get_conn()
            conn.execute(
                """
                INSERT INTO cameras (
                    id, restaurant_id, name, zone, source_type, encrypted_stream_url,
                    status, is_active, fps_target, last_frame_at, last_error, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    data["id"],
                    data["restaurant_id"],
                    data["name"],
                    data["zone"],
                    data["source_type"],
                    data["encrypted_stream_url"],
                    data["status"],
                    int(data.get("is_active", True)),
                    data.get("fps_target", 4.0),
                    data.get("last_frame_at"),
                    data.get("last_error"),
                    data["created_at"],
                ),
            )
            conn.commit()
            return self.get_camera(data["restaurant_id"], data["id"])  # type: ignore[return-value]

    def list_cameras(self, restaurant_id: str) -> List[Dict[str, Any]]:
        with self._lock:
            rows = self._get_conn().execute(
                "SELECT * FROM cameras WHERE restaurant_id = ? ORDER BY created_at ASC",
                (restaurant_id,),
            ).fetchall()
            out = []
            for r in rows:
                d = dict(r)
                d["is_active"] = bool(d["is_active"])
                out.append(d)
            return out

    def get_camera(self, restaurant_id: str, camera_id: str) -> Optional[Dict[str, Any]]:
        with self._lock:
            row = self._get_conn().execute(
                "SELECT * FROM cameras WHERE restaurant_id = ? AND id = ?",
                (restaurant_id, camera_id),
            ).fetchone()
            if not row:
                return None
            d = dict(row)
            d["is_active"] = bool(d["is_active"])
            return d

    def get_camera_by_id(self, camera_id: str) -> Optional[Dict[str, Any]]:
        """Internal CV worker lookup resolving a camera and its owning restaurant_id."""
        with self._lock:
            row = self._get_conn().execute(
                "SELECT * FROM cameras WHERE id = ?",
                (camera_id,),
            ).fetchone()
            if not row:
                return None
            d = dict(row)
            d["is_active"] = bool(d["is_active"])
            return d

    def update_camera(self, restaurant_id: str, camera_id: str, updates: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        allowed = {"name", "zone", "source_type", "encrypted_stream_url", "status", "is_active", "fps_target", "last_frame_at", "last_error"}
        with self._lock:
            mapped = self._filter_cols(dict(updates), allowed)
            if "is_active" in mapped:
                mapped["is_active"] = int(bool(mapped["is_active"]))
            if mapped:
                cols = ", ".join(f"{k} = ?" for k in mapped)
                vals = list(mapped.values()) + [restaurant_id, camera_id]
                conn = self._get_conn()
                conn.execute(f"UPDATE cameras SET {cols} WHERE restaurant_id = ? AND id = ?", vals)
                conn.commit()
            return self.get_camera(restaurant_id, camera_id)

    def delete_camera(self, restaurant_id: str, camera_id: str) -> bool:
        with self._lock:
            conn = self._get_conn()
            cur = conn.execute(
                "DELETE FROM cameras WHERE restaurant_id = ? AND id = ?",
                (restaurant_id, camera_id),
            )
            conn.commit()
            return cur.rowcount > 0

    def create_table(self, data: Dict[str, Any]) -> Dict[str, Any]:
        with self._lock:
            conn = self._get_conn()
            reg = data.get("occupancy_region")
            phys_ids = data.get("constituent_physical_ids")
            if phys_ids is None:
                phys_ids = [data["table_number"]]
            conn.execute(
                """
                INSERT INTO tables (
                    id, restaurant_id, table_number, capacity, zone,
                    floor_x, floor_y, floor_w, floor_h, camera_id,
                    occupancy_region_json, status, status_source,
                    occupied_since, detected_people_count, last_status_update, notes,
                    is_merged, constituent_physical_ids_json, is_auto_detected,
                    orientation_deg, occupancy_uncertain, layout_state
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    data["id"],
                    data["restaurant_id"],
                    data["table_number"],
                    data["capacity"],
                    data["zone"],
                    data["floor_x"],
                    data["floor_y"],
                    data["floor_w"],
                    data["floor_h"],
                    data.get("camera_id"),
                    json.dumps(reg) if reg is not None else None,
                    data["status"],
                    data["status_source"],
                    data.get("occupied_since"),
                    data.get("detected_people_count", 0),
                    data["last_status_update"],
                    data.get("notes", ""),
                    int(bool(data.get("is_merged", False))),
                    json.dumps(list(phys_ids)),
                    int(bool(data.get("is_auto_detected", False))),
                    float(data.get("orientation_deg", 0.0)),
                    int(bool(data.get("occupancy_uncertain", False))),
                    data.get("layout_state", "ACTIVE"),
                ),
            )
            conn.commit()
            return self.get_table(data["restaurant_id"], data["id"])  # type: ignore[return-value]

    def list_tables(self, restaurant_id: str) -> List[Dict[str, Any]]:
        with self._lock:
            rows = self._get_conn().execute(
                "SELECT * FROM tables WHERE restaurant_id = ? ORDER BY table_number ASC",
                (restaurant_id,),
            ).fetchall()
            return [self._row_to_table(r) for r in rows]

    def get_table(self, restaurant_id: str, table_id: str) -> Optional[Dict[str, Any]]:
        with self._lock:
            row = self._get_conn().execute(
                "SELECT * FROM tables WHERE restaurant_id = ? AND id = ?",
                (restaurant_id, table_id),
            ).fetchone()
            return self._row_to_table(row) if row else None

    def update_table(self, restaurant_id: str, table_id: str, updates: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        allowed = {
            "table_number", "capacity", "zone", "floor_x", "floor_y", "floor_w", "floor_h",
            "camera_id", "occupancy_region_json", "status", "status_source", "occupied_since",
            "detected_people_count", "last_status_update", "notes", "is_merged",
            "constituent_physical_ids_json", "is_auto_detected", "orientation_deg",
            "occupancy_uncertain", "layout_state",
        }
        with self._lock:
            mapped: Dict[str, Any] = {}
            for k, v in updates.items():
                if k == "occupancy_region":
                    mapped["occupancy_region_json"] = json.dumps(v) if v is not None else None
                elif k == "constituent_physical_ids":
                    mapped["constituent_physical_ids_json"] = json.dumps(list(v)) if v is not None else "[]"
                elif k in {"is_merged", "is_auto_detected", "occupancy_uncertain"}:
                    mapped[k] = int(bool(v))
                elif k in allowed:
                    mapped[k] = v
            if mapped:
                cols = ", ".join(f"{k} = ?" for k in mapped)
                vals = list(mapped.values()) + [restaurant_id, table_id]
                conn = self._get_conn()
                conn.execute(f"UPDATE tables SET {cols} WHERE restaurant_id = ? AND id = ?", vals)
                conn.commit()
            return self.get_table(restaurant_id, table_id)

    def delete_table(self, restaurant_id: str, table_id: str) -> bool:
        with self._lock:
            conn = self._get_conn()
            cur = conn.execute(
                "DELETE FROM tables WHERE restaurant_id = ? AND id = ?",
                (restaurant_id, table_id),
            )
            conn.commit()
            return cur.rowcount > 0

    def open_occupancy_session(self, data: Dict[str, Any]) -> Dict[str, Any]:
        with self._lock:
            conn = self._get_conn()
            conn.execute(
                """
                INSERT INTO occupancy_sessions (
                    id, restaurant_id, table_id, table_number, started_at,
                    ended_at, duration_seconds, party_size, source
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    data["id"],
                    data["restaurant_id"],
                    data["table_id"],
                    data["table_number"],
                    data["started_at"],
                    None,
                    None,
                    data.get("party_size", 1),
                    data["source"],
                ),
            )
            conn.commit()
            return data

    def close_active_occupancy_session(
        self, restaurant_id: str, table_id: str, ended_at: str, duration_seconds: int
    ) -> Optional[Dict[str, Any]]:
        with self._lock:
            conn = self._get_conn()
            row = conn.execute(
                """
                SELECT * FROM occupancy_sessions
                WHERE restaurant_id = ? AND table_id = ? AND ended_at IS NULL
                ORDER BY started_at DESC LIMIT 1
                """,
                (restaurant_id, table_id),
            ).fetchone()
            if not row:
                return None
            conn.execute(
                "UPDATE occupancy_sessions SET ended_at = ?, duration_seconds = ? WHERE id = ?",
                (ended_at, max(0, duration_seconds), row["id"]),
            )
            conn.commit()
            updated = conn.execute("SELECT * FROM occupancy_sessions WHERE id = ?", (row["id"],)).fetchone()
            return dict(updated) if updated else None

    def list_occupancy_sessions(self, restaurant_id: str, since_iso: Optional[str] = None) -> List[Dict[str, Any]]:
        with self._lock:
            conn = self._get_conn()
            if since_iso:
                rows = conn.execute(
                    "SELECT * FROM occupancy_sessions WHERE restaurant_id = ? AND started_at >= ? ORDER BY started_at DESC",
                    (restaurant_id, since_iso),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM occupancy_sessions WHERE restaurant_id = ? ORDER BY started_at DESC",
                    (restaurant_id,),
                ).fetchall()
            return [dict(r) for r in rows]

    def create_waitlist_entry(self, data: Dict[str, Any]) -> Dict[str, Any]:
        with self._lock:
            conn = self._get_conn()
            conn.execute(
                """
                INSERT INTO waitlist (
                    id, restaurant_id, guest_name, party_size, preferred_zone,
                    phone, notes, arrived_at, seated_at, cancelled_at,
                    status, assigned_table_id, wait_minutes_actual
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    data["id"],
                    data["restaurant_id"],
                    data["guest_name"],
                    data["party_size"],
                    data["preferred_zone"],
                    data.get("phone", ""),
                    data.get("notes", ""),
                    data["arrived_at"],
                    None,
                    None,
                    data["status"],
                    None,
                    None,
                ),
            )
            conn.commit()
            return self.get_waitlist_entry(data["restaurant_id"], data["id"])  # type: ignore[return-value]

    def list_waitlist(self, restaurant_id: str, status: Optional[str] = None) -> List[Dict[str, Any]]:
        with self._lock:
            conn = self._get_conn()
            if status:
                rows = conn.execute(
                    "SELECT * FROM waitlist WHERE restaurant_id = ? AND status = ? ORDER BY arrived_at ASC",
                    (restaurant_id, status),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM waitlist WHERE restaurant_id = ? ORDER BY arrived_at ASC",
                    (restaurant_id,),
                ).fetchall()
            return [dict(r) for r in rows]

    def get_waitlist_entry(self, restaurant_id: str, entry_id: str) -> Optional[Dict[str, Any]]:
        with self._lock:
            row = self._get_conn().execute(
                "SELECT * FROM waitlist WHERE restaurant_id = ? AND id = ?",
                (restaurant_id, entry_id),
            ).fetchone()
            return dict(row) if row else None

    def update_waitlist_entry(self, restaurant_id: str, entry_id: str, updates: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        allowed = {"guest_name", "party_size", "preferred_zone", "phone", "notes", "seated_at", "cancelled_at", "status", "assigned_table_id", "wait_minutes_actual"}
        with self._lock:
            filtered = self._filter_cols(updates, allowed)
            if filtered:
                cols = ", ".join(f"{k} = ?" for k in filtered)
                vals = list(filtered.values()) + [restaurant_id, entry_id]
                conn = self._get_conn()
                conn.execute(f"UPDATE waitlist SET {cols} WHERE restaurant_id = ? AND id = ?", vals)
                conn.commit()
            return self.get_waitlist_entry(restaurant_id, entry_id)

    def create_reservation(self, data: Dict[str, Any]) -> Dict[str, Any]:
        with self._lock:
            conn = self._get_conn()
            conn.execute(
                """
                INSERT INTO reservations (
                    id, restaurant_id, guest_name, party_size, reserved_for,
                    table_id, preferred_zone, phone, notes, status, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    data["id"],
                    data["restaurant_id"],
                    data["guest_name"],
                    data["party_size"],
                    data["reserved_for"],
                    data.get("table_id"),
                    data["preferred_zone"],
                    data.get("phone", ""),
                    data.get("notes", ""),
                    data["status"],
                    data["created_at"],
                ),
            )
            conn.commit()
            return self.get_reservation(data["restaurant_id"], data["id"])  # type: ignore[return-value]

    def list_reservations(self, restaurant_id: str) -> List[Dict[str, Any]]:
        with self._lock:
            rows = self._get_conn().execute(
                "SELECT * FROM reservations WHERE restaurant_id = ? ORDER BY reserved_for ASC",
                (restaurant_id,),
            ).fetchall()
            return [dict(r) for r in rows]

    def get_reservation(self, restaurant_id: str, reservation_id: str) -> Optional[Dict[str, Any]]:
        with self._lock:
            row = self._get_conn().execute(
                "SELECT * FROM reservations WHERE restaurant_id = ? AND id = ?",
                (restaurant_id, reservation_id),
            ).fetchone()
            return dict(row) if row else None

    def update_reservation(
        self, restaurant_id: str, reservation_id: str, updates: Dict[str, Any]
    ) -> Optional[Dict[str, Any]]:
        allowed = {"guest_name", "party_size", "reserved_for", "table_id", "preferred_zone", "phone", "notes", "status"}
        with self._lock:
            filtered = self._filter_cols(updates, allowed)
            if filtered:
                cols = ", ".join(f"{k} = ?" for k in filtered)
                vals = list(filtered.values()) + [restaurant_id, reservation_id]
                conn = self._get_conn()
                conn.execute(f"UPDATE reservations SET {cols} WHERE restaurant_id = ? AND id = ?", vals)
                conn.commit()
            return self.get_reservation(restaurant_id, reservation_id)

    def create_notification(self, data: Dict[str, Any]) -> Dict[str, Any]:
        with self._lock:
            conn = self._get_conn()
            conn.execute(
                """
                INSERT INTO notifications (
                    id, restaurant_id, type, severity, title, message,
                    table_id, camera_id, is_read, source, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    data["id"],
                    data["restaurant_id"],
                    data["type"],
                    data["severity"],
                    data["title"],
                    data["message"],
                    data.get("table_id"),
                    data.get("camera_id"),
                    int(data.get("is_read", False)),
                    data["source"],
                    data["created_at"],
                ),
            )
            conn.commit()
            d = dict(data)
            d["is_read"] = bool(d.get("is_read", False))
            return d

    def list_notifications(self, restaurant_id: str, limit: int = 50) -> List[Dict[str, Any]]:
        with self._lock:
            rows = self._get_conn().execute(
                "SELECT * FROM notifications WHERE restaurant_id = ? ORDER BY created_at DESC LIMIT ?",
                (restaurant_id, limit),
            ).fetchall()
            out = []
            for r in rows:
                d = dict(r)
                d["is_read"] = bool(d["is_read"])
                out.append(d)
            return out

    def mark_notification_read(self, restaurant_id: str, notification_id: Optional[str] = None) -> None:
        with self._lock:
            conn = self._get_conn()
            if notification_id:
                conn.execute(
                    "UPDATE notifications SET is_read = 1 WHERE restaurant_id = ? AND id = ?",
                    (restaurant_id, notification_id),
                )
            else:
                conn.execute("UPDATE notifications SET is_read = 1 WHERE restaurant_id = ?", (restaurant_id,))
            conn.commit()

    def record_event(self, data: Dict[str, Any]) -> None:
        with self._lock:
            conn = self._get_conn()
            conn.execute(
                """
                INSERT INTO events (id, restaurant_id, event_type, entity_type, entity_id, payload_json, source, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    data["id"],
                    data["restaurant_id"],
                    data["event_type"],
                    data["entity_type"],
                    data["entity_id"],
                    json.dumps(data.get("payload", {})),
                    data["source"],
                    data["created_at"],
                ),
            )
            conn.commit()

    def list_events(self, restaurant_id: str, limit: int = 100) -> List[Dict[str, Any]]:
        with self._lock:
            rows = self._get_conn().execute(
                "SELECT * FROM events WHERE restaurant_id = ? ORDER BY created_at DESC LIMIT ?",
                (restaurant_id, limit),
            ).fetchall()
            out = []
            for r in rows:
                d = dict(r)
                d["payload"] = json.loads(d.pop("payload_json"))
                out.append(d)
            return out

    # ---------- Customer & Business Intelligence ----------

    @staticmethod
    def _default_loyalty_config() -> Dict[str, Any]:
        return {"occasional_min": 2, "regular_min": 4, "frequent_min": 7, "dormant_days": 60}

    def get_loyalty_config(self, restaurant_id: str) -> Dict[str, Any]:
        with self._lock:
            row = self._get_conn().execute(
                "SELECT loyalty_config_json FROM restaurants WHERE id = ?",
                (restaurant_id,),
            ).fetchone()
            if not row or not row["loyalty_config_json"]:
                return self._default_loyalty_config()
            try:
                parsed = json.loads(row["loyalty_config_json"])
                base = self._default_loyalty_config()
                base.update(parsed)
                return base
            except Exception:
                return self._default_loyalty_config()

    def update_loyalty_config(self, restaurant_id: str, config: Dict[str, Any]) -> Dict[str, Any]:
        with self._lock:
            conn = self._get_conn()
            conn.execute(
                "UPDATE restaurants SET loyalty_config_json = ? WHERE id = ?",
                (json.dumps(config), restaurant_id),
            )
            conn.commit()
            return self.get_loyalty_config(restaurant_id)

    @staticmethod
    def _row_to_customer(row: sqlite3.Row) -> Dict[str, Any]:
        d = dict(row)
        d["is_demo"] = bool(d.get("is_demo", 0))
        return d

    @staticmethod
    def _row_to_bill(row: sqlite3.Row) -> Dict[str, Any]:
        d = dict(row)
        d["is_demo"] = bool(d.get("is_demo", 0))
        return d

    def create_customer(self, data: Dict[str, Any]) -> Dict[str, Any]:
        with self._lock:
            conn = self._get_conn()
            conn.execute(
                """
                INSERT INTO customers (
                    id, restaurant_id, full_name, phone_normalized, phone_display,
                    age_group, consent_status, consent_updated_at, first_visit_at,
                    last_visit_at, total_visits, total_spent_paise, is_demo, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    data["id"],
                    data["restaurant_id"],
                    data["full_name"],
                    data["phone_normalized"],
                    data.get("phone_display", data["phone_normalized"]),
                    data.get("age_group"),
                    data.get("consent_status", "GRANTED"),
                    data["consent_updated_at"],
                    data.get("first_visit_at"),
                    data.get("last_visit_at"),
                    int(data.get("total_visits", 0)),
                    int(data.get("total_spent_paise", 0)),
                    int(bool(data.get("is_demo", False))),
                    data["created_at"],
                    data["updated_at"],
                ),
            )
            conn.commit()
            return self.get_customer(data["restaurant_id"], data["id"])  # type: ignore[return-value]

    def get_customer(self, restaurant_id: str, customer_id: str) -> Optional[Dict[str, Any]]:
        with self._lock:
            row = self._get_conn().execute(
                "SELECT * FROM customers WHERE restaurant_id = ? AND id = ?",
                (restaurant_id, customer_id),
            ).fetchone()
            return self._row_to_customer(row) if row else None

    def get_customer_by_phone(
        self, restaurant_id: str, phone_normalized: str, is_demo: bool = False
    ) -> Optional[Dict[str, Any]]:
        with self._lock:
            row = self._get_conn().execute(
                "SELECT * FROM customers WHERE restaurant_id = ? AND phone_normalized = ? AND is_demo = ?",
                (restaurant_id, phone_normalized, int(bool(is_demo))),
            ).fetchone()
            return self._row_to_customer(row) if row else None

    def list_customers(self, restaurant_id: str, is_demo: Optional[bool] = None) -> List[Dict[str, Any]]:
        with self._lock:
            if is_demo is None:
                rows = self._get_conn().execute(
                    "SELECT * FROM customers WHERE restaurant_id = ? ORDER BY last_visit_at DESC, created_at DESC",
                    (restaurant_id,),
                ).fetchall()
            else:
                rows = self._get_conn().execute(
                    "SELECT * FROM customers WHERE restaurant_id = ? AND is_demo = ? "
                    "ORDER BY last_visit_at DESC, created_at DESC",
                    (restaurant_id, int(bool(is_demo))),
                ).fetchall()
            return [self._row_to_customer(r) for r in rows]

    def update_customer(
        self, restaurant_id: str, customer_id: str, updates: Dict[str, Any]
    ) -> Optional[Dict[str, Any]]:
        allowed = {
            "full_name", "phone_normalized", "phone_display", "age_group",
            "consent_status", "consent_updated_at", "first_visit_at", "last_visit_at",
            "total_visits", "total_spent_paise", "updated_at",
        }
        with self._lock:
            if not self.get_customer(restaurant_id, customer_id):
                return None
            mapped = self._filter_cols(dict(updates), allowed)
            if mapped:
                cols = ", ".join(f"{k} = ?" for k in mapped)
                vals = list(mapped.values()) + [restaurant_id, customer_id]
                conn = self._get_conn()
                conn.execute(f"UPDATE customers SET {cols} WHERE restaurant_id = ? AND id = ?", vals)
                conn.commit()
            return self.get_customer(restaurant_id, customer_id)

    def record_customer_consent(self, data: Dict[str, Any]) -> Dict[str, Any]:
        with self._lock:
            conn = self._get_conn()
            conn.execute(
                """
                INSERT INTO customer_consents (
                    id, restaurant_id, customer_id, action, purpose, recorded_by, notes, is_demo, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    data["id"],
                    data["restaurant_id"],
                    data["customer_id"],
                    data["action"],
                    data.get("purpose", "loyalty_purchase_history"),
                    data["recorded_by"],
                    data.get("notes", ""),
                    int(bool(data.get("is_demo", False))),
                    data["created_at"],
                ),
            )
            conn.commit()
            d = dict(data)
            d["is_demo"] = bool(d.get("is_demo", False))
            return d

    def list_customer_consents(self, restaurant_id: str, customer_id: str) -> List[Dict[str, Any]]:
        with self._lock:
            rows = self._get_conn().execute(
                "SELECT * FROM customer_consents WHERE restaurant_id = ? AND customer_id = ? ORDER BY created_at DESC",
                (restaurant_id, customer_id),
            ).fetchall()
            out = []
            for r in rows:
                d = dict(r)
                d["is_demo"] = bool(d.get("is_demo", 0))
                out.append(d)
            return out

    def create_bill(self, bill_data: Dict[str, Any], items_data: List[Dict[str, Any]]) -> Dict[str, Any]:
        with self._lock:
            conn = self._get_conn()
            conn.execute(
                """
                INSERT INTO bills (
                    id, restaurant_id, bill_number, table_id, table_number, customer_id,
                    recorded_age_group, party_size, gross_paise, discount_paise, tax_paise,
                    refund_paise, net_paise, payment_method, payment_status,
                    pos_external_id, pos_source, closed_at, is_demo, created_by, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    bill_data["id"],
                    bill_data["restaurant_id"],
                    bill_data["bill_number"],
                    bill_data.get("table_id"),
                    bill_data.get("table_number"),
                    bill_data.get("customer_id"),
                    bill_data.get("recorded_age_group"),
                    bill_data.get("party_size"),
                    int(bill_data["gross_paise"]),
                    int(bill_data.get("discount_paise", 0)),
                    int(bill_data.get("tax_paise", 0)),
                    int(bill_data.get("refund_paise", 0)),
                    int(bill_data["net_paise"]),
                    bill_data.get("payment_method", "UPI"),
                    bill_data.get("payment_status", "PAID"),
                    bill_data.get("pos_external_id"),
                    bill_data.get("pos_source", "MANUAL_DRAWER"),
                    bill_data["closed_at"],
                    int(bool(bill_data.get("is_demo", False))),
                    bill_data.get("created_by", ""),
                    bill_data["created_at"],
                ),
            )
            conn.executemany(
                """
                INSERT INTO bill_items (
                    id, restaurant_id, bill_id, item_name, category, quantity,
                    unit_price_paise, line_total_paise, is_demo
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                [
                    (
                        it["id"],
                        it["restaurant_id"],
                        it["bill_id"],
                        it["item_name"],
                        it["category"],
                        int(it["quantity"]),
                        int(it["unit_price_paise"]),
                        int(it["line_total_paise"]),
                        int(bool(it.get("is_demo", False))),
                    )
                    for it in items_data
                ],
            )
            conn.commit()
            return self.get_bill(bill_data["restaurant_id"], bill_data["id"])  # type: ignore[return-value]

    def get_bill(self, restaurant_id: str, bill_id: str) -> Optional[Dict[str, Any]]:
        with self._lock:
            row = self._get_conn().execute(
                "SELECT * FROM bills WHERE restaurant_id = ? AND id = ?",
                (restaurant_id, bill_id),
            ).fetchone()
            return self._row_to_bill(row) if row else None

    def get_bill_by_pos_external_id(
        self, restaurant_id: str, pos_external_id: str, is_demo: bool = False
    ) -> Optional[Dict[str, Any]]:
        with self._lock:
            row = self._get_conn().execute(
                "SELECT * FROM bills WHERE restaurant_id = ? AND pos_external_id = ? AND is_demo = ?",
                (restaurant_id, pos_external_id, int(bool(is_demo))),
            ).fetchone()
            return self._row_to_bill(row) if row else None

    def list_bills(
        self,
        restaurant_id: str,
        is_demo: Optional[bool] = False,
        since_iso: Optional[str] = None,
        until_iso: Optional[str] = None,
    ) -> List[Dict[str, Any]]:
        with self._lock:
            clauses = ["restaurant_id = ?"]
            params: List[Any] = [restaurant_id]
            if is_demo is not None:
                clauses.append("is_demo = ?")
                params.append(int(bool(is_demo)))
            if since_iso:
                clauses.append("closed_at >= ?")
                params.append(since_iso)
            if until_iso:
                clauses.append("closed_at <= ?")
                params.append(until_iso)
            sql = f"SELECT * FROM bills WHERE {' AND '.join(clauses)} ORDER BY closed_at DESC"
            rows = self._get_conn().execute(sql, params).fetchall()
            return [self._row_to_bill(r) for r in rows]

    def list_bill_items(
        self,
        restaurant_id: str,
        is_demo: Optional[bool] = False,
        bill_ids: Optional[List[str]] = None,
    ) -> List[Dict[str, Any]]:
        with self._lock:
            if bill_ids is not None:
                if not bill_ids:
                    return []
                # Batch in chunks under SQLite variable limit
                out: List[Dict[str, Any]] = []
                conn = self._get_conn()
                for i in range(0, len(bill_ids), 400):
                    chunk = bill_ids[i : i + 400]
                    placeholders = ",".join("?" for _ in chunk)
                    rows = conn.execute(
                        f"SELECT * FROM bill_items WHERE restaurant_id = ? AND bill_id IN ({placeholders})",
                        [restaurant_id] + chunk,
                    ).fetchall()
                    out.extend(dict(r) for r in rows)
                return out
            clauses = ["restaurant_id = ?"]
            params: List[Any] = [restaurant_id]
            if is_demo is not None:
                clauses.append("is_demo = ?")
                params.append(int(bool(is_demo)))
            rows = self._get_conn().execute(
                f"SELECT * FROM bill_items WHERE {' AND '.join(clauses)}",
                params,
            ).fetchall()
            return [dict(r) for r in rows]

    def update_bill(self, restaurant_id: str, bill_id: str, updates: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        allowed = {"refund_paise", "payment_status", "customer_id"}
        with self._lock:
            if not self.get_bill(restaurant_id, bill_id):
                return None
            mapped = self._filter_cols(dict(updates), allowed)
            if mapped:
                cols = ", ".join(f"{k} = ?" for k in mapped)
                vals = list(mapped.values()) + [restaurant_id, bill_id]
                conn = self._get_conn()
                conn.execute(f"UPDATE bills SET {cols} WHERE restaurant_id = ? AND id = ?", vals)
                conn.commit()
            return self.get_bill(restaurant_id, bill_id)

    def unlink_customer_bills(self, restaurant_id: str, customer_id: str) -> int:
        with self._lock:
            conn = self._get_conn()
            cur = conn.execute(
                "UPDATE bills SET customer_id = NULL WHERE restaurant_id = ? AND customer_id = ?",
                (restaurant_id, customer_id),
            )
            conn.commit()
            return cur.rowcount

    def record_intelligence_audit(self, data: Dict[str, Any]) -> None:
        with self._lock:
            conn = self._get_conn()
            conn.execute(
                """
                INSERT INTO intelligence_audit_logs (
                    id, restaurant_id, actor_user_id, actor_email, action, target_type, target_id, details_json, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    data["id"],
                    data["restaurant_id"],
                    data["actor_user_id"],
                    data["actor_email"],
                    data["action"],
                    data["target_type"],
                    data["target_id"],
                    json.dumps(data.get("details", {})),
                    data["created_at"],
                ),
            )
            conn.commit()

    def list_intelligence_audit(self, restaurant_id: str, limit: int = 100) -> List[Dict[str, Any]]:
        with self._lock:
            rows = self._get_conn().execute(
                "SELECT * FROM intelligence_audit_logs WHERE restaurant_id = ? ORDER BY created_at DESC LIMIT ?",
                (restaurant_id, limit),
            ).fetchall()
            out = []
            for r in rows:
                d = dict(r)
                d["details"] = json.loads(d.pop("details_json"))
                out.append(d)
            return out

    def bulk_insert_demo_intelligence(
        self,
        restaurant_id: str,
        customers: List[Dict[str, Any]],
        consents: List[Dict[str, Any]],
        bills: List[Dict[str, Any]],
        bill_items: List[Dict[str, Any]],
    ) -> None:
        with self._lock:
            conn = self._get_conn()
            conn.executemany(
                """
                INSERT INTO customers (
                    id, restaurant_id, full_name, phone_normalized, phone_display,
                    age_group, consent_status, consent_updated_at, first_visit_at,
                    last_visit_at, total_visits, total_spent_paise, is_demo, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1, ?, ?)
                """,
                [
                    (
                        c["id"],
                        restaurant_id,
                        c["full_name"],
                        c["phone_normalized"],
                        c["phone_display"],
                        c.get("age_group"),
                        c.get("consent_status", "GRANTED"),
                        c["consent_updated_at"],
                        c.get("first_visit_at"),
                        c.get("last_visit_at"),
                        int(c.get("total_visits", 0)),
                        int(c.get("total_spent_paise", 0)),
                        c["created_at"],
                        c["updated_at"],
                    )
                    for c in customers
                ],
            )
            conn.executemany(
                """
                INSERT INTO customer_consents (
                    id, restaurant_id, customer_id, action, purpose, recorded_by, notes, is_demo, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, 1, ?)
                """,
                [
                    (
                        cn["id"],
                        restaurant_id,
                        cn["customer_id"],
                        cn["action"],
                        cn.get("purpose", "loyalty_purchase_history"),
                        cn["recorded_by"],
                        cn.get("notes", ""),
                        cn["created_at"],
                    )
                    for cn in consents
                ],
            )
            conn.executemany(
                """
                INSERT INTO bills (
                    id, restaurant_id, bill_number, table_id, table_number, customer_id,
                    recorded_age_group, party_size, gross_paise, discount_paise, tax_paise,
                    refund_paise, net_paise, payment_method, payment_status,
                    pos_external_id, pos_source, closed_at, is_demo, created_by, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1, ?, ?)
                """,
                [
                    (
                        b["id"],
                        restaurant_id,
                        b["bill_number"],
                        b.get("table_id"),
                        b.get("table_number"),
                        b.get("customer_id"),
                        b.get("recorded_age_group"),
                        b.get("party_size"),
                        int(b["gross_paise"]),
                        int(b.get("discount_paise", 0)),
                        int(b.get("tax_paise", 0)),
                        int(b.get("refund_paise", 0)),
                        int(b["net_paise"]),
                        b.get("payment_method", "UPI"),
                        b.get("payment_status", "PAID"),
                        b.get("pos_external_id"),
                        b.get("pos_source", "DEMO_SIM"),
                        b["closed_at"],
                        b.get("created_by", "demo_generator"),
                        b["created_at"],
                    )
                    for b in bills
                ],
            )
            conn.executemany(
                """
                INSERT INTO bill_items (
                    id, restaurant_id, bill_id, item_name, category, quantity,
                    unit_price_paise, line_total_paise, is_demo
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 1)
                """,
                [
                    (
                        it["id"],
                        restaurant_id,
                        it["bill_id"],
                        it["item_name"],
                        it["category"],
                        int(it["quantity"]),
                        int(it["unit_price_paise"]),
                        int(it["line_total_paise"]),
                    )
                    for it in bill_items
                ],
            )
            conn.commit()

    def delete_demo_intelligence(self, restaurant_id: str) -> Dict[str, int]:
        """Remove ONLY simulated demo intelligence rows (is_demo = 1); never touch genuine records."""
        with self._lock:
            conn = self._get_conn()
            c_items = conn.execute(
                "DELETE FROM bill_items WHERE restaurant_id = ? AND is_demo = 1", (restaurant_id,)
            ).rowcount
            c_bills = conn.execute(
                "DELETE FROM bills WHERE restaurant_id = ? AND is_demo = 1", (restaurant_id,)
            ).rowcount
            c_consents = conn.execute(
                "DELETE FROM customer_consents WHERE restaurant_id = ? AND is_demo = 1", (restaurant_id,)
            ).rowcount
            c_customers = conn.execute(
                "DELETE FROM customers WHERE restaurant_id = ? AND is_demo = 1", (restaurant_id,)
            ).rowcount
            conn.commit()
            return {
                "deleted_bill_items": c_items,
                "deleted_bills": c_bills,
                "deleted_consents": c_consents,
                "deleted_customers": c_customers,
            }

    def count_intelligence_records(self, restaurant_id: str) -> Dict[str, int]:
        with self._lock:
            conn = self._get_conn()
            return {
                "genuine_customers": int(
                    conn.execute(
                        "SELECT COUNT(*) FROM customers WHERE restaurant_id = ? AND is_demo = 0", (restaurant_id,)
                    ).fetchone()[0]
                ),
                "genuine_bills": int(
                    conn.execute(
                        "SELECT COUNT(*) FROM bills WHERE restaurant_id = ? AND is_demo = 0", (restaurant_id,)
                    ).fetchone()[0]
                ),
                "demo_customers": int(
                    conn.execute(
                        "SELECT COUNT(*) FROM customers WHERE restaurant_id = ? AND is_demo = 1", (restaurant_id,)
                    ).fetchone()[0]
                ),
                "demo_bills": int(
                    conn.execute(
                        "SELECT COUNT(*) FROM bills WHERE restaurant_id = ? AND is_demo = 1", (restaurant_id,)
                    ).fetchone()[0]
                ),
                "demo_bill_items": int(
                    conn.execute(
                        "SELECT COUNT(*) FROM bill_items WHERE restaurant_id = ? AND is_demo = 1", (restaurant_id,)
                    ).fetchone()[0]
                ),
            }

    def revoke_token(self, jti: str, expires_at: str) -> None:
        now_iso = datetime.now(timezone.utc).isoformat()
        with self._lock:
            conn = self._get_conn()
            conn.execute(
                "DELETE FROM revoked_tokens WHERE expires_at < ?",
                (now_iso,),
            )
            conn.execute(
                "INSERT OR REPLACE INTO revoked_tokens (jti, expires_at, revoked_at) VALUES (?, ?, ?)",
                (jti, expires_at, now_iso),
            )
            conn.commit()

    def is_token_revoked(self, jti: str) -> bool:
        if not jti:
            return False
        with self._lock:
            row = self._get_conn().execute(
                "SELECT 1 FROM revoked_tokens WHERE jti = ?",
                (jti,),
            ).fetchone()
            return row is not None
