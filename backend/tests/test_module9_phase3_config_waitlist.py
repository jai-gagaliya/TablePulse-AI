"""Phase 3 tests: Waitlist RESERVED exclusion & Admin-controlled YOLO model config."""

from __future__ import annotations

import sqlite3
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from backend.app.config import Settings
from backend.app.main import create_app
from backend.app.storage.sqlite_store import SQLiteStorage


def test_waitlist_rejects_reserved_and_occupied_tables(tmp_path: Path) -> None:
    cfg = Settings(
        app_env="test",
        sqlite_path=str(tmp_path / "test_p3_wl.db"),
        jwt_secret_key="test-jwt-secret-key-at-least-32-bytes-long",
        credential_encryption_key="AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA=",
        cv_ingest_token="cv-secret",
    )
    app = create_app(cfg)
    with TestClient(app) as client:
        r_setup = client.post(
            "/api/auth/setup",
            json={
                "restaurant_name": "Pilot Cafe",
                "admin_name": "Admin",
                "admin_email": "admin@pilot.test",
                "admin_password": "Password123!",
            },
        )
        headers = {"Authorization": f"Bearer {r_setup.json()['access_token']}"}
        t_avail = client.post(
            "/api/tables",
            headers=headers,
            json={"table_number": "T1", "capacity": 4, "zone": "Main Dining"},
        ).json()
        t_res = client.post(
            "/api/tables",
            headers=headers,
            json={"table_number": "T2", "capacity": 4, "zone": "Main Dining"},
        ).json()

        # Reserve T2
        client.post(
            "/api/reservations",
            headers=headers,
            json={
                "guest_name": "VIP Booking",
                "party_size": 4,
                "reserved_for": (datetime.now(timezone.utc) + timedelta(minutes=20)).isoformat(),
                "table_id": t_res["id"],
                "preferred_zone": "Main Dining",
            },
        )

        wl = client.post(
            "/api/waitlist",
            headers=headers,
            json={"guest_name": "Walk-In Party", "party_size": 4, "preferred_zone": "Main Dining"},
        ).json()

        # Seating walk-in on RESERVED T2 must fail with 409 Conflict
        r_bad = client.post(
            f"/api/waitlist/{wl['id']}/seat",
            headers=headers,
            json={"table_id": t_res["id"]},
        )
        assert r_bad.status_code == 409

        # Seating walk-in on AVAILABLE T1 succeeds
        r_ok = client.post(
            f"/api/waitlist/{wl['id']}/seat",
            headers=headers,
            json={"table_id": t_avail["id"]},
        )
        assert r_ok.status_code == 200
        assert r_ok.json()["status"] == "SEATED"


def test_yolo_model_configuration_and_sqlite_migration(tmp_path: Path) -> None:
    db_path = tmp_path / "legacy.db"
    # Create legacy restaurants table WITHOUT yolo_model column to verify migration
    conn = sqlite3.connect(str(db_path))
    conn.execute(
        """
        CREATE TABLE restaurants (
            id TEXT PRIMARY KEY,
            name TEXT NOT NULL,
            zones_json TEXT NOT NULL,
            occupy_confirm_seconds REAL NOT NULL DEFAULT 5.0,
            vacate_confirm_seconds REAL NOT NULL DEFAULT 12.0,
            grace_period_seconds REAL NOT NULL DEFAULT 6.0,
            auto_needs_cleaning INTEGER NOT NULL DEFAULT 1,
            demo_mode_active INTEGER NOT NULL DEFAULT 0,
            created_at TEXT NOT NULL
        );
        """
    )
    conn.commit()
    conn.close()

    store = SQLiteStorage(str(db_path))
    store.initialize()
    cols = {r["name"] for r in store._get_conn().execute("PRAGMA table_info(restaurants)").fetchall()}
    assert "yolo_model" in cols
    store.close()

    cfg = Settings(
        app_env="test",
        sqlite_path=str(tmp_path / "test_p3_model.db"),
        jwt_secret_key="test-jwt-secret-key-at-least-32-bytes-long",
        credential_encryption_key="AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA=",
        cv_ingest_token="cv-secret",
    )
    app = create_app(cfg)
    with TestClient(app) as client:
        r_setup = client.post(
            "/api/auth/setup",
            json={
                "restaurant_name": "Model Config Bistro",
                "admin_name": "Admin",
                "admin_email": "admin@model.test",
                "admin_password": "Password123!",
            },
        )
        headers = {"Authorization": f"Bearer {r_setup.json()['access_token']}"}

        # Default model is yolov8s.pt
        s0 = client.get("/api/settings/restaurant", headers=headers).json()
        assert s0["yolo_model"] == "yolov8s.pt"

        # Invalid model name rejected
        r_inv = client.patch(
            "/api/settings/restaurant",
            headers=headers,
            json={"yolo_model": "arbitrary_weights.pt"},
        )
        assert r_inv.status_code == 422

        # Valid model update persists and flows to cv camera config
        s1 = client.patch(
            "/api/settings/restaurant",
            headers=headers,
            json={"yolo_model": "yolov8m.pt"},
        ).json()
        assert s1["yolo_model"] == "yolov8m.pt"

        cam = client.post(
            "/api/cameras",
            headers=headers,
            json={"name": "Cam1", "zone": "Main Dining", "source_type": "rtsp", "stream_url": "rtsp://10.0.0.2/1"},
        ).json()
        cv_cfg = client.get(
            f"/api/cv/camera-config/{cam['id']}",
            headers={"X-CV-Token": "cv-secret"},
        ).json()
        assert cv_cfg["yolo_model"] == "yolov8m.pt"
