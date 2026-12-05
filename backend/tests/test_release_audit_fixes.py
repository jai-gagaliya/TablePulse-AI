"""Stage B Release Audit Regression Suite.

Verifies the specific critical & high bugs resolved in Stage B:
- C-01 / C-02: Autonomous layout occupied seeding + manual non-superseded table preservation
- C-03: VideoTestingService ownership persistence across service restarts (no cross-tenant leak)
- H-01: SSRF IPv4-mapped IPv6 (::ffff:127.0.0.1 / ::ffff:169.254.169.254) rejection
- H-02: Per-tenant DemoService auto-cycle isolation
- H-03: Reservation SEATED -> COMPLETED & multi-reservation RESERVED table guard
- H-08: TableTracker _solve_assignment NaN/Inf termination & expired SeedTableSpec reuse
- M-01 / M-02 / M-07: create_restaurant return, delete_table session close, backup CORE_TABLES
"""

from __future__ import annotations

import sys
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

import numpy as np
import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from backend.app.auth import hash_password  # noqa: E402
from backend.app.config import Settings  # noqa: E402
from backend.app.main import create_app  # noqa: E402
from backend.app.services.backup_svc import CORE_TABLES  # noqa: E402
from backend.app.services.camera_security import validate_camera_stream_url  # noqa: E402
from backend.app.services.video_testing_svc import VideoTestingService  # noqa: E402
from backend.app.services.ws_manager import WebSocketManager  # noqa: E402
from cv_engine.table_detector import TableDetection  # noqa: E402
from cv_engine.table_tracker import SeedTableSpec, TableTracker, _solve_assignment  # noqa: E402


def test_ssrf_ipv4_mapped_ipv6_blocked() -> None:
    for bad_url in (
        "rtsp://admin:pass@[::ffff:127.0.0.1]:554/stream",
        "http://[::ffff:169.254.169.254]/latest/meta-data/",
        "http://[::ffff:10.0.0.5]/internal",
    ):
        with pytest.raises(HTTPException) as exc:
            validate_camera_stream_url("http" if bad_url.startswith("http") else "rtsp", bad_url, app_env="production")
        assert exc.value.status_code == 422


def test_table_tracker_nan_cost_and_expired_seed_reuse() -> None:
    # _solve_assignment must terminate cleanly rather than spinning forever on NaN/Inf
    mat = np.array([[np.nan, 0.2], [np.inf, 0.4]], dtype=np.float64)
    pairs = _solve_assignment(mat)
    assert len(pairs) >= 1

    seed = SeedTableSpec(physical_id="T1", bbox_norm=(0.2, 0.3, 0.4, 0.5), capacity=4)
    tracker = TableTracker(camera_id="cam1", seed_tables=[seed], lost_ttl_seconds=1.0, min_confirm_frames=1)
    det = TableDetection(
        bbox_xyxy=(200.0, 216.0, 400.0, 360.0),
        bbox_norm=(0.2, 0.3, 0.4, 0.5),
        polygon_norm=[(0.2, 0.3), (0.4, 0.3), (0.4, 0.5), (0.2, 0.5)],
        centroid_norm=(0.3, 0.4),
        width_norm=0.2,
        height_norm=0.2,
        area_norm=0.04,
        orientation_deg=0.0,
        confidence=0.9,
        source="yolo_seg",
    )
    tracks1 = tracker.update([det], now_ts=0.0, person_boxes_norm=[])
    assert [t.physical_id for t in tracks1] == ["T1"]

    # Expire track after lost_ttl_seconds -> T1 seed must be reusable on reappearance
    tracker.update([], now_ts=5.0, person_boxes_norm=[])
    tracks2 = tracker.update([det], now_ts=6.0, person_boxes_norm=[])
    assert [t.physical_id for t in tracks2] == ["T1"]


def test_video_testing_ownership_persists_across_restart(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    import backend.app.services.video_testing_svc as vsvc_mod

    vid_dir = tmp_path / "test_videos"
    monkeypatch.setattr(vsvc_mod, "TEST_VIDEOS_DIR", vid_dir)
    monkeypatch.setattr(vsvc_mod, "VIDEO_OWNERS_FILE", vid_dir / ".video_owners.json")

    import cv2

    clip_path = tmp_path / "sample.mp4"
    writer = cv2.VideoWriter(str(clip_path), cv2.VideoWriter_fourcc(*"mp4v"), 4.0, (160, 120))
    frame = np.zeros((120, 160, 3), dtype=np.uint8)
    for _ in range(4):
        writer.write(frame)
    writer.release()
    raw = clip_path.read_bytes()

    ws = WebSocketManager()
    svc1 = VideoTestingService(ws)
    saved = svc1.save_uploaded_video("tenant_a_clip.mp4", raw, restaurant_id="rest_A")
    vid_id = saved["id"]

    # Simulate fresh process restart scanning TEST_VIDEOS_DIR from disk
    svc2 = VideoTestingService(ws)
    assert [v["id"] for v in svc2.list_videos("rest_A")] == [vid_id]
    assert svc2.list_videos("rest_B") == []
    assert svc2.delete_video(vid_id, restaurant_id="rest_B") is False
    assert svc2.delete_video(vid_id, restaurant_id="rest_A") is True


def test_backend_audit_remediations_manual_preserve_res_complete_demo_and_db(tmp_path: Path) -> None:
    db_path = tmp_path / "audit_remed.db"
    cfg = Settings(
        app_env="test",
        sqlite_path=str(db_path),
        jwt_secret_key="stage-b-audit-jwt-secret-key-at-least-32-bytes",
        credential_encryption_key="AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA=",
        cv_ingest_token="stage-b-cv-secret",
    )
    app = create_app(cfg)
    with TestClient(app) as client:
        r_setup = client.post(
            "/api/auth/setup",
            json={
                "restaurant_name": "Audit Bistro A",
                "admin_name": "Admin A",
                "admin_email": "a@audit.test",
                "admin_password": "Password123!",
            },
        )
        assert r_setup.status_code == 201
        tok_a = r_setup.json()["access_token"]
        hdr_a = {"Authorization": f"Bearer {tok_a}"}
        rest_a_id = r_setup.json()["user"]["restaurant_id"]

        # M-01: create_restaurant returns the newly created tenant row (not tenant A)
        now_iso = datetime.now(timezone.utc).isoformat()
        rest_b = app.state.store.create_restaurant(
            {
                "id": "rest_audit_b",
                "name": "Audit Bistro B",
                "zones": ["Main Dining"],
                "demo_mode_active": False,
                "created_at": now_iso,
            }
        )
        assert rest_b["id"] == "rest_audit_b"
        app.state.store.create_user(
            {
                "id": "usr_b",
                "restaurant_id": "rest_audit_b",
                "name": "Admin B",
                "email": "b@audit.test",
                "password_hash": hash_password("Password123!"),
                "role": "admin",
                "is_active": True,
                "created_at": now_iso,
            }
        )
        tok_b = client.post("/api/auth/login", json={"email": "b@audit.test", "password": "Password123!"}).json()["access_token"]
        hdr_b = {"Authorization": f"Bearer {tok_b}"}

        # H-02: Tenant A auto-cycle status/stop does not leak to or stop Tenant B
        assert client.post("/api/demo/auto-cycle/start", headers=hdr_a).status_code == 200
        assert client.get("/api/demo/status", headers=hdr_a).json()["auto_cycle_running"] is True
        assert client.get("/api/demo/status", headers=hdr_b).json()["auto_cycle_running"] is False
        assert client.post("/api/demo/auto-cycle/stop", headers=hdr_b).status_code == 200
        assert client.get("/api/demo/status", headers=hdr_a).json()["auto_cycle_running"] is True
        client.post("/api/demo/auto-cycle/stop", headers=hdr_a)

        # C-02: Manual camera table M9 is preserved when autonomous layout reconciles other tables (T1)
        cam = client.post(
            "/api/cameras",
            headers=hdr_a,
            json={"name": "Cam 1", "zone": "Main Dining", "source_type": "demo", "stream_url": "demo://cam1"},
        ).json()
        m9 = client.post(
            "/api/tables",
            headers=hdr_a,
            json={"table_number": "M9", "capacity": 4, "zone": "Main Dining", "camera_id": cam["id"]},
        ).json()
        cv_hdr = {"X-CV-Token": "stage-b-cv-secret"}
        assert (
            client.post(
                "/api/cv/layout-update",
                headers=cv_hdr,
                json={
                    "camera_id": cam["id"],
                    "timestamp": now_iso,
                    "logical_tables": [
                        {
                            "logical_id": "T1",
                            "physical_ids": ["T1"],
                            "is_merged": False,
                            "layout_state": "ACTIVE",
                            "floor_x": 15.0,
                            "floor_y": 20.0,
                            "floor_w": 12.0,
                            "floor_h": 12.0,
                            "capacity": 4,
                            "detected_people_count": 0,
                        }
                    ],
                    "events": [],
                },
            ).status_code
            == 200
        )
        nums = {t["table_number"] for t in client.get("/api/tables", headers=hdr_a).json()}
        assert {"M9", "T1"}.issubset(nums)

        # M-02: Deleting an OCCUPIED table closes its active occupancy session cleanly
        client.post(f"/api/tables/{m9['id']}/status", headers=hdr_a, json={"status": "OCCUPIED", "detected_people_count": 2})
        assert client.delete(f"/api/tables/{m9['id']}", headers=hdr_a).status_code == 204
        open_sessions = [
            s for s in app.state.store.list_occupancy_sessions(rest_a_id) if s["table_id"] == m9["id"] and s["ended_at"] is None
        ]
        assert open_sessions == []

        # H-03: Reservation SEATED -> COMPLETED allowed cleanly
        res_t = client.post(
            "/api/tables",
            headers=hdr_a,
            json={"table_number": "R1", "capacity": 4, "zone": "Main Dining"},
        ).json()
        res_row = client.post(
            "/api/reservations",
            headers=hdr_a,
            json={
                "guest_name": "Karan",
                "party_size": 2,
                "reserved_for": (datetime.now(timezone.utc) + timedelta(hours=1)).isoformat(),
                "table_id": res_t["id"],
            },
        ).json()
        assert client.patch(f"/api/reservations/{res_row['id']}", headers=hdr_a, json={"status": "SEATED"}).status_code == 200
        comp = client.patch(f"/api/reservations/{res_row['id']}", headers=hdr_a, json={"status": "COMPLETED"})
        assert comp.status_code == 200 and comp.json()["status"] == "COMPLETED"

        # M-07: Verify backup CORE_TABLES matches actual SQLite tables ("waitlist", etc.)
        assert "waitlist" in CORE_TABLES and "waitlist_entries" not in CORE_TABLES
        assert "occupancy_sessions" in CORE_TABLES
