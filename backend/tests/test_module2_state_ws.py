"""Module 2 verification: Table state machine, occupancy sessions, notifications, and live WebSockets."""

from __future__ import annotations

import sys
from datetime import datetime, timezone
from pathlib import Path

from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from backend.app.config import Settings
from backend.app.main import create_app


def _make_app(tmp_path: Path):
    cfg = Settings(
        app_env="test",
        sqlite_path=str(tmp_path / "test_mod2.db"),
        jwt_secret_key="test-jwt-secret-key-at-least-32-bytes-long",
        credential_encryption_key="AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA=",
        cv_ingest_token="cv-secret-token",
    )
    return create_app(cfg)


def test_table_lifecycle_cv_ingest_and_websocket(tmp_path: Path) -> None:
    app = _make_app(tmp_path)
    with TestClient(app) as client:
        # Setup restaurant & users
        r_setup = client.post(
            "/api/auth/setup",
            json={
                "restaurant_name": "Harbor Kitchen",
                "admin_name": "Admin",
                "admin_email": "admin@harbor.test",
                "admin_password": "Password123!",
                "receptionist_name": "Host",
                "receptionist_email": "host@harbor.test",
                "receptionist_password": "Password123!",
            },
        )
        assert r_setup.status_code == 201
        admin_token = r_setup.json()["access_token"]
        rest_id = r_setup.json()["user"]["restaurant_id"]

        r_host = client.post(
            "/api/auth/login",
            json={"email": "host@harbor.test", "password": "Password123!"},
        )
        host_token = r_host.json()["access_token"]

        # Create a camera directly in store for CV ingest linkage
        cam = app.state.store.create_camera(
            {
                "id": "cam_main_01",
                "restaurant_id": rest_id,
                "name": "Main Dining Cam",
                "zone": "Main Dining",
                "source_type": "rtsp",
                "encrypted_stream_url": app.state.vault.encrypt("rtsp://user:pass@10.0.0.5:554/1"),
                "status": "CONNECTED",
                "is_active": True,
                "fps_target": 4.0,
                "created_at": datetime.now(timezone.utc).isoformat(),
            }
        )
        assert cam["id"] == "cam_main_01"

        # Admin creates table T1 linked to camera
        r_tbl = client.post(
            "/api/tables",
            headers={"Authorization": f"Bearer {admin_token}"},
            json={
                "table_number": "T1",
                "capacity": 4,
                "zone": "Main Dining",
                "floor_x": 15,
                "floor_y": 20,
                "camera_id": "cam_main_01",
                "occupancy_region": [
                    {"x": 0.1, "y": 0.2},
                    {"x": 0.4, "y": 0.2},
                    {"x": 0.4, "y": 0.6},
                    {"x": 0.1, "y": 0.6},
                ],
            },
        )
        assert r_tbl.status_code == 201
        table_id = r_tbl.json()["id"]
        assert r_tbl.json()["status"] == "AVAILABLE"

        # Connect WebSocket as receptionist
        with client.websocket_connect(f"/ws/live?token={host_token}") as ws:
            snap = ws.receive_json()
            assert snap["type"] == "snapshot"
            assert snap["data"]["overview"]["total_tables"] == 1
            assert snap["data"]["overview"]["available_tables"] == 1

            # CV engine reports table T1 occupied by 3 people
            r_cv = client.post(
                "/api/cv/update",
                headers={"X-CV-Token": "cv-secret-token"},
                json={
                    "camera_id": "cam_main_01",
                    "timestamp": datetime.now(timezone.utc).isoformat(),
                    "frame_width": 1280,
                    "frame_height": 720,
                    "person_boxes": [[0.15, 0.25, 0.25, 0.55, 0.91]],
                    "tables": [
                        {
                            "table_id": table_id,
                            "occupied": True,
                            "people_count": 3,
                            "confidence": 0.91,
                            "reason": "3 persons confirmed in ROI",
                        }
                    ],
                },
            )
            assert r_cv.status_code == 200
            assert table_id in r_cv.json()["updated_tables"]

            # Drain the 4 WS messages emitted by apply_cv_batch:
            # table_updated, notification_created, overview_updated, cv_overlay
            seen_types = []
            for _ in range(4):
                msg = ws.receive_json()
                seen_types.append(msg["type"])
                if msg["type"] == "table_updated":
                    assert msg["data"]["status"] == "OCCUPIED"
                    assert msg["data"]["status_source"] == "AI_CV"
                    assert msg["data"]["detected_people_count"] == 3
            assert "table_updated" in seen_types
            assert "notification_created" in seen_types
            assert "overview_updated" in seen_types
            assert "cv_overlay" in seen_types

        # CV engine reports guests departed -> NEEDS_CLEANING
        r_cv_vacate = client.post(
            "/api/cv/update",
            headers={"X-CV-Token": "cv-secret-token"},
            json={
                "camera_id": "cam_main_01",
                "timestamp": datetime.now(timezone.utc).isoformat(),
                "tables": [
                    {
                        "table_id": table_id,
                        "occupied": False,
                        "people_count": 0,
                        "confidence": 0.95,
                        "reason": "ROI empty beyond vacate confirmation period",
                    }
                ],
            },
        )
        assert r_cv_vacate.status_code == 200

        tables_now = client.get("/api/tables", headers={"Authorization": f"Bearer {host_token}"}).json()
        assert tables_now[0]["status"] == "NEEDS_CLEANING"

        # Receptionist marks table cleaned -> AVAILABLE
        r_clean = client.post(
            f"/api/tables/{table_id}/status",
            headers={"Authorization": f"Bearer {host_token}"},
            json={"status": "AVAILABLE", "notes": "Cleaned and sanitized"},
        )
        assert r_clean.status_code == 200
        assert r_clean.json()["status"] == "AVAILABLE"
        assert r_clean.json()["status_source"] == "MANUAL"

        # Occupancy session was opened and closed
        sessions = app.state.store.list_occupancy_sessions(rest_id)
        assert len(sessions) == 1
        assert sessions[0]["ended_at"] is not None

        # Notifications recorded
        notifs = client.get("/api/notifications", headers={"Authorization": f"Bearer {host_token}"}).json()
        notif_types = {n["type"] for n in notifs}
        assert {"TABLE_OCCUPIED", "NEEDS_CLEANING", "TABLE_AVAILABLE"}.issubset(notif_types)
