"""Module 8 verification: Isolated Video Testing upload, ROI mapping, detection timeline & cleanup."""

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


def test_video_testing_upload_detection_and_cleanup(tmp_path: Path) -> None:
    import ultralytics

    assets_dir = Path(ultralytics.__file__).parent / "assets"
    img = cv2.imread(str(assets_dir / "zidane.jpg"))
    assert img is not None
    h, w = img.shape[:2]

    sample_mp4 = tmp_path / "sample_dining.mp4"
    writer = cv2.VideoWriter(str(sample_mp4), cv2.VideoWriter_fourcc(*"mp4v"), 10.0, (w, h))
    for _ in range(30):
        writer.write(img)
    writer.release()

    cfg = Settings(
        app_env="test",
        sqlite_path=str(tmp_path / "test_mod8.db"),
        jwt_secret_key="test-jwt-secret-key-at-least-32-bytes-long",
        credential_encryption_key="AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA=",
        cv_ingest_token="cv-secret",
    )
    app = create_app(cfg)
    with TestClient(app) as client:
        r_setup = client.post(
            "/api/auth/setup",
            json={
                "restaurant_name": "Video Test Kitchen",
                "admin_name": "Admin",
                "admin_email": "admin@vtest.test",
                "admin_password": "Password123!",
                "receptionist_name": "Host",
                "receptionist_email": "host@vtest.test",
                "receptionist_password": "Password123!",
            },
        )
        admin_headers = {"Authorization": f"Bearer {r_setup.json()['access_token']}"}
        host_token = client.post(
            "/api/auth/login",
            json={"email": "host@vtest.test", "password": "Password123!"},
        ).json()["access_token"]
        host_headers = {"Authorization": f"Bearer {host_token}"}

        # Receptionist is forbidden from video testing module
        assert client.get("/api/video-test/videos", headers=host_headers).status_code == 403

        # Reject invalid extension
        r_bad = client.post(
            "/api/video-test/videos",
            headers=admin_headers,
            files={"file": ("malware.exe", b"not-a-video", "application/octet-stream")},
        )
        assert r_bad.status_code == 400

        # Upload valid MP4
        r_up = client.post(
            "/api/video-test/videos",
            headers=admin_headers,
            files={"file": ("sample_dining.mp4", sample_mp4.read_bytes(), "video/mp4")},
        )
        assert r_up.status_code == 201
        vid = r_up.json()
        vid_id = vid["id"]
        assert vid["width"] == w and vid["height"] == h

        # Fetch preview frame
        r_frame = client.get(f"/api/video-test/videos/{vid_id}/frame?frame_index=0", headers=admin_headers)
        assert r_frame.status_code == 200
        assert r_frame.headers["content-type"] == "image/jpeg"

        # Save ROI & start detection
        regions = [
            {
                "table_id": "vt_1",
                "table_number": "T1",
                "polygon": [
                    {"x": 0.05, "y": 0.05},
                    {"x": 0.95, "y": 0.05},
                    {"x": 0.95, "y": 0.95},
                    {"x": 0.05, "y": 0.95},
                ],
            }
        ]
        r_start = client.post(
            "/api/video-test/sessions/start",
            headers=admin_headers,
            json={
                "video_id": vid_id,
                "regions": regions,
                "model_name": "yolov8n.pt",
                "confidence_threshold": 0.35,
                "occupy_confirm_seconds": 0.8,
                "vacate_confirm_seconds": 2.0,
                "playback_speed": 4.0,
            },
        )
        assert r_start.status_code == 200
        sid = r_start.json()["session_id"]

        deadline = time.time() + 10.0
        snap = None
        while time.time() < deadline:
            snap = client.get(f"/api/video-test/sessions/{sid}", headers=admin_headers).json()
            if snap["completed"]:
                break
            time.sleep(0.2)

        assert snap is not None
        assert snap["completed"] is True
        assert snap["frames_processed"] >= 3
        assert snap["detected_people_peak"] >= 1
        assert snap["ground_truth_labeled"] is False
        assert any(t["to_status"] == "OCCUPIED" for t in snap["timeline"])

        # Annotated frame available
        r_ann = client.get(f"/api/video-test/sessions/{sid}/annotated", headers=admin_headers)
        assert r_ann.status_code == 200
        assert r_ann.headers["content-type"] == "image/jpeg"

        # Delete uploaded test video
        r_del = client.delete(f"/api/video-test/videos/{vid_id}", headers=admin_headers)
        assert r_del.status_code == 204
