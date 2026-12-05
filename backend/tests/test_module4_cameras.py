"""Module 4 verification: Camera management, credential protection, snapshots, and live CV runner E2E."""

from __future__ import annotations

import sys
import time
from pathlib import Path

import cv2
from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from backend.app.config import Settings
from backend.app.main import create_app


def test_camera_management_and_live_cv_worker_e2e(tmp_path: Path) -> None:
    import ultralytics

    assets_dir = Path(ultralytics.__file__).parent / "assets"
    img_path = assets_dir / "zidane.jpg"
    frame = cv2.imread(str(img_path))
    assert frame is not None
    h, w = frame.shape[:2]

    video_path = tmp_path / "live_dining_feed.mp4"
    writer = cv2.VideoWriter(str(video_path), cv2.VideoWriter_fourcc(*"mp4v"), 5.0, (w, h))
    for _ in range(15):
        writer.write(frame)
    writer.release()

    cfg = Settings(
        app_env="test",
        sqlite_path=str(tmp_path / "test_mod4.db"),
        jwt_secret_key="test-jwt-secret-key-at-least-32-bytes-long",
        credential_encryption_key="AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA=",
        cv_ingest_token="cv-secret-token",
        cv_occupy_confirm_seconds=1.0,
        cv_vacate_confirm_seconds=2.0,
        cv_grace_period_seconds=1.0,
    )
    app = create_app(cfg)
    with TestClient(app) as client:
        r_setup = client.post(
            "/api/auth/setup",
            json={
                "restaurant_name": "Olive & Oak",
                "admin_name": "Admin",
                "admin_email": "admin@olive.test",
                "admin_password": "Password123!",
                "receptionist_name": "Host",
                "receptionist_email": "host@olive.test",
                "receptionist_password": "Password123!",
            },
        )
        admin_token = r_setup.json()["access_token"]
        host_token = client.post(
            "/api/auth/login",
            json={"email": "host@olive.test", "password": "Password123!"},
        ).json()["access_token"]

        # 1. Add unreachable RTSP camera -> credentials masked, honest failure on test
        r_rtsp = client.post(
            "/api/cameras",
            headers={"Authorization": f"Bearer {admin_token}"},
            json={
                "name": "Patio CCTV",
                "zone": "Patio",
                "source_type": "rtsp",
                "stream_url": "rtsp://admin:TopSecret99@127.0.0.1:59998/stream1",
            },
        )
        assert r_rtsp.status_code == 201
        cam_rtsp = r_rtsp.json()
        assert "TopSecret99" not in cam_rtsp["masked_stream_url"]
        assert "rtsp://***:***@" in cam_rtsp["masked_stream_url"]

        # Receptionist forbidden from adding cameras
        r_forbid = client.post(
            "/api/cameras",
            headers={"Authorization": f"Bearer {host_token}"},
            json={
                "name": "Hack Cam",
                "zone": "Patio",
                "source_type": "rtsp",
                "stream_url": "rtsp://127.0.0.1/1",
            },
        )
        assert r_forbid.status_code == 403

        r_test_fail = client.post(
            f"/api/cameras/{cam_rtsp['id']}/test",
            headers={"Authorization": f"Bearer {admin_token}"},
        )
        assert r_test_fail.status_code == 200
        assert r_test_fail.json()["connected"] is False

        # 2. Add real video_file stream camera -> test & snapshot succeed
        r_cam = client.post(
            "/api/cameras",
            headers={"Authorization": f"Bearer {admin_token}"},
            json={
                "name": "Main Dining Cam 1",
                "zone": "Main Dining",
                "source_type": "video_file",
                "stream_url": str(video_path),
                "fps_target": 5.0,
            },
        )
        assert r_cam.status_code == 201
        cam_id = r_cam.json()["id"]

        r_test_ok = client.post(
            f"/api/cameras/{cam_id}/test",
            headers={"Authorization": f"Bearer {admin_token}"},
        )
        assert r_test_ok.status_code == 200
        assert r_test_ok.json()["connected"] is True

        r_snap = client.get(
            f"/api/cameras/{cam_id}/snapshot",
            headers={"Authorization": f"Bearer {admin_token}"},
        )
        assert r_snap.status_code == 200
        assert r_snap.headers["content-type"] == "image/jpeg"
        assert len(r_snap.content) > 1000

        # 3. Create table T1 with full-frame ROI covering detected people, start live CV worker
        r_tbl = client.post(
            "/api/tables",
            headers={"Authorization": f"Bearer {admin_token}"},
            json={
                "table_number": "T1",
                "capacity": 4,
                "zone": "Main Dining",
                "camera_id": cam_id,
                "occupancy_region": [
                    {"x": 0.05, "y": 0.05},
                    {"x": 0.95, "y": 0.05},
                    {"x": 0.95, "y": 0.95},
                    {"x": 0.05, "y": 0.95},
                ],
            },
        )
        assert r_tbl.status_code == 201
        tbl_id = r_tbl.json()["id"]

        r_start = client.post(
            f"/api/cameras/{cam_id}/start-cv",
            headers={"Authorization": f"Bearer {admin_token}"},
        )
        assert r_start.status_code == 200
        assert r_start.json()["cv_running"] is True

        # Wait up to 6s for genuine YOLO + temporal confirmation (1.0s) to mark T1 OCCUPIED
        deadline = time.time() + 8.0
        occupied_detected = False
        while time.time() < deadline:
            tables = client.get("/api/tables", headers={"Authorization": f"Bearer {host_token}"}).json()
            if tables[0]["status"] == "OCCUPIED" and tables[0]["status_source"] == "AI_CV":
                occupied_detected = True
                assert tables[0]["detected_people_count"] >= 1
                break
            time.sleep(0.25)

        client.post(f"/api/cameras/{cam_id}/stop-cv", headers={"Authorization": f"Bearer {admin_token}"})
        assert occupied_detected, "Live CV worker did not transition T1 to OCCUPIED within timeout"
