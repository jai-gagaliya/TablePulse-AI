"""Regression tests for Priority 5: StateManager DB throttling & accurate cv_active_cameras."""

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


def test_priority5_heartbeat_throttling_and_cv_active_cameras_in_ws(tmp_path: Path) -> None:
    cfg = Settings(
        app_env="test",
        sqlite_path=str(tmp_path / "test_p5.db"),
        jwt_secret_key="test-jwt-secret-key-at-least-32-bytes-long",
        credential_encryption_key="AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA=",
        cv_ingest_token="cv-secret",
    )
    app = create_app(cfg)
    with TestClient(app) as client:
        r_setup = client.post(
            "/api/auth/setup",
            json={
                "restaurant_name": "Throttle Test Bistro",
                "admin_name": "Admin",
                "admin_email": "admin@throttle.test",
                "admin_password": "Password123!",
            },
        )
        token = r_setup.json()["access_token"]
        rest_id = r_setup.json()["user"]["restaurant_id"]
        headers = {"Authorization": f"Bearer {token}"}

        cam = client.post(
            "/api/cameras",
            headers=headers,
            json={
                "name": "Cam 1",
                "zone": "Main Dining",
                "source_type": "rtsp",
                "stream_url": "rtsp://user:pass@10.0.0.10:554/1",
            },
        ).json()
        tbl = client.post(
            "/api/tables",
            headers=headers,
            json={"table_number": "T1", "capacity": 4, "zone": "Main Dining", "camera_id": cam["id"]},
        ).json()

        # Simulate 1 active CV runner reported by CVRunnerService
        app.state.state_manager.set_active_cv_count_fn(lambda: 1)

        # Spy on store.update_camera calls
        orig_update_cam = app.state.store.update_camera
        cam_write_count = 0

        def counted_update_camera(rid: str, cid: str, updates: dict):
            nonlocal cam_write_count
            cam_write_count += 1
            return orig_update_cam(rid, cid, updates)

        app.state.store.update_camera = counted_update_camera

        # Connect WebSocket and send 10 rapid CV batches while camera is already CONNECTED
        with client.websocket_connect(f"/ws/live?token={token}") as ws:
            snap = ws.receive_json()
            assert snap["type"] == "snapshot"
            assert snap["data"]["overview"]["cv_active_cameras"] == 1

            for idx in range(10):
                r_cv = client.post(
                    "/api/cv/update",
                    headers={"X-CV-Token": "cv-secret"},
                    json={
                        "camera_id": cam["id"],
                        "timestamp": datetime.now(timezone.utc).isoformat(),
                        "person_boxes": [[0.2, 0.2, 0.3, 0.5, 0.9]],
                        "tables": [
                            {
                                "table_id": tbl["id"],
                                "occupied": True,
                                "people_count": 1,
                                "confidence": 0.9,
                                "reason": "confirmed",
                            }
                        ],
                    },
                )
                assert r_cv.status_code == 200

            # Verify overview_updated emitted on transition preserved cv_active_cameras == 1
            overview_msgs = []
            for _ in range(4):
                msg = ws.receive_json()
                if msg["type"] == "overview_updated":
                    overview_msgs.append(msg["data"])
            assert len(overview_msgs) >= 1
            assert overview_msgs[0]["cv_active_cameras"] == 1

        # First batch transitions DISCONNECTED -> CONNECTED (1 write), next 9 batches throttled (<10s) -> 0 extra writes!
        assert cam_write_count == 1
