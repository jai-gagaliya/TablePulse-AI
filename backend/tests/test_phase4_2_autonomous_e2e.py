"""Phase 4.2 End-to-End Integration Tests: Autonomous Table Join/Separation, WebSocket Live Floor Plan & Occupancy History."""

from __future__ import annotations

import shutil
import sys
import time
from pathlib import Path

from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from backend.app.config import Settings
from backend.app.main import create_app

PHASE4_2_VIDEO = ROOT / "data" / "test_videos" / "phase4_2_join_separate.mp4"


def _create_isolated_app(tmp_path: Path, name: str):
    cfg = Settings(
        app_env="test",
        sqlite_path=str(tmp_path / f"{name}.db"),
        jwt_secret_key="test-jwt-secret-key-at-least-32-bytes-long",
        credential_encryption_key="AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA=",
        cv_ingest_token="cv-secret",
        cv_occupy_confirm_seconds=1.2,
        cv_vacate_confirm_seconds=1.5,
        cv_grace_period_seconds=1.5,
    )
    return create_app(cfg)


def _setup_admin(client: TestClient) -> tuple[str, dict]:
    resp = client.post(
        "/api/auth/setup",
        json={
            "restaurant_name": "Phase 4.2 Integration Bistro",
            "admin_name": "Admin",
            "admin_email": "admin@p42.test",
            "admin_password": "Password123!",
        },
    )
    assert resp.status_code in (200, 201), resp.text
    token = resp.json()["access_token"]
    return token, {"Authorization": f"Bearer {token}"}


def test_video_testing_autonomous_join_separation_and_original_frame_api(tmp_path: Path) -> None:
    """Verify VideoTestingService(autonomous_layout=True) detects T1+T2 join & split on phase4_2_join_separate.mp4."""
    assert PHASE4_2_VIDEO.exists(), f"Missing Phase 4.2 video at {PHASE4_2_VIDEO}"
    app = _create_isolated_app(tmp_path, "video_test_p42")

    with TestClient(app) as client:
        _, headers = _setup_admin(client)
        up = client.post(
            "/api/video-test/videos",
            headers=headers,
            files={"file": ("phase4_2_join_separate.mp4", PHASE4_2_VIDEO.read_bytes(), "video/mp4")},
        )
        assert up.status_code in (200, 201), up.text
        vid_id = up.json()["id"]

        try:
            start = client.post(
                "/api/video-test/sessions/start",
                headers=headers,
                json={
                    "video_id": vid_id,
                    "regions": [],
                    "model_name": "yolov8s.pt",
                    "confidence_threshold": 0.25,
                    "sensitivity": "balanced",
                    "occupy_confirm_seconds": 1.5,
                    "vacate_confirm_seconds": 2.0,
                    "grace_period_seconds": 2.0,
                    "playback_speed": 2.0,
                    "posture_filter": True,
                    "autonomous_layout": True,
                    "enable_contour_supplement": False,
                },
            )
            assert start.status_code == 200, start.text
            session_id = start.json()["session_id"]

            seen_joined = False
            seen_separated = False
            saw_dual_frames = False
            final_snap = None

            deadline = time.time() + 45.0
            while time.time() < deadline:
                r = client.get(f"/api/video-test/sessions/{session_id}", headers=headers)
                assert r.status_code == 200
                snap = r.json()
                final_snap = snap
                tl_reasons = " ".join(
                    f"{ev.get('to_status', '')} {ev.get('reason', '')}" for ev in snap.get("timeline", [])
                )
                if "TABLE_JOINED" in tl_reasons:
                    seen_joined = True
                if "TABLE_SEPARATED" in tl_reasons:
                    seen_separated = True

                # Verify both /annotated and /original JPEG endpoints return distinct valid JPEGs
                if not saw_dual_frames and snap.get("frames_processed", 0) >= 2:
                    fr_ann = client.get(f"/api/video-test/sessions/{session_id}/annotated", headers=headers)
                    fr_orig = client.get(f"/api/video-test/sessions/{session_id}/original", headers=headers)
                    if fr_ann.status_code == 200 and fr_orig.status_code == 200:
                        assert fr_ann.headers["content-type"].startswith("image/jpeg")
                        assert fr_orig.headers["content-type"].startswith("image/jpeg")
                        assert fr_ann.content != fr_orig.content
                        saw_dual_frames = True

                if snap.get("completed") or snap.get("error"):
                    break
                time.sleep(0.25)

            assert final_snap is not None
            assert not final_snap.get("error"), final_snap.get("error")
            assert final_snap.get("completed") is True
            assert seen_joined, f"Expected TABLE_JOINED event in timeline, got {final_snap.get('timeline')}"
            assert seen_separated, f"Expected TABLE_SEPARATED event in timeline, got {final_snap.get('timeline')}"
            assert saw_dual_frames, "Expected /annotated and /original to serve distinct JPEG images"
            logical_ids = [t["table_number"] for t in final_snap.get("logical_tables", [])]
            assert "T1" in logical_ids and "T2" in logical_ids, (
                f"Expected restored T1 & T2 after separation, got {logical_ids}"
            )
        finally:
            client.delete(f"/api/video-test/videos/{vid_id}", headers=headers)


def test_camera_worker_autonomous_join_split_ws_and_occupancy_history(tmp_path: Path, monkeypatch) -> None:
    """Verify real CameraPipelineWorker(video_file) -> StateManager -> /ws/live + occupancy_sessions separation."""
    from cv_engine.config import CVConfig

    monkeypatch.setattr(CVConfig, "layout_scan_interval_seconds", 0.5)
    assert PHASE4_2_VIDEO.exists(), f"Missing Phase 4.2 video at {PHASE4_2_VIDEO}"
    app = _create_isolated_app(tmp_path, "cam_worker_p42")
    local_vid = tmp_path / "phase4_2_join_separate.mp4"
    shutil.copy2(PHASE4_2_VIDEO, local_vid)

    with TestClient(app) as client:
        token, headers = _setup_admin(client)
        rest = app.state.store.get_default_restaurant()
        assert rest is not None
        rid = rest["id"]

        with client.websocket_connect(f"/ws/live?token={token}") as ws:
            snap_msg = ws.receive_json()
            assert snap_msg["type"] == "snapshot"

            # Pre-warm YOLO person + table-seg models so video_file wall-clock pacing doesn't lose initial frames
            app.state.cv_runner._get_detector("yolov8s.pt")
            app.state.cv_runner._get_table_detector("yolov8s-seg.pt")

            # Add real video_file camera — triggers CVRunnerService CameraPipelineWorker when started via /start-cv
            cam_resp = client.post(
                "/api/cameras",
                headers=headers,
                json={
                    "name": "Phase 4.2 Autonomous Overhead",
                    "zone": "Main Hall",
                    "source_type": "video_file",
                    "stream_url": str(local_vid),
                    "fps_target": 5.0,
                },
            )
            assert cam_resp.status_code in (200, 201), cam_resp.text
            cam_id = cam_resp.json()["id"]

            # Start real CameraPipelineWorker via /start-cv
            start_cv = client.post(f"/api/cameras/{cam_id}/start-cv", headers=headers)
            assert start_cv.status_code == 200, start_cv.text

            seen_ws_layout = []
            seen_merged_tbl = False
            seen_restored_split = False

            try:
                deadline = time.time() + 48.0
                while time.time() < deadline:
                    layout_evs = client.get("/api/tables/layout-events", headers=headers).json()
                    ev_types = [e["event_type"] for e in layout_evs]
                    cam_tables = [t for t in client.get("/api/tables", headers=headers).json() if t.get("camera_id") == cam_id]
                    nums = {t["table_number"] for t in cam_tables}
                    if "T1+T2" in nums or "TABLE_JOINED" in ev_types:
                        seen_merged_tbl = True
                    if seen_merged_tbl and ("T1" in nums and "T2" in nums and "TABLE_SEPARATED" in ev_types):
                        seen_restored_split = True
                        break
                    time.sleep(0.35)
            finally:
                app.state.cv_runner.stop_camera(cam_id)

            layout_events = client.get("/api/tables/layout-events", headers=headers).json()
            ev_types = [e["event_type"] for e in layout_events]
            assert "TABLE_JOINED" in ev_types, f"CameraPipelineWorker missed TABLE_JOINED: {layout_events}"
            assert seen_merged_tbl, "Expected merged logical table T1+T2 in live DB state"
            assert seen_restored_split, f"Expected T1+T2 to separate back into T1 and T2: {layout_events}"

            # Drain WS queue messages until we confirm layout_updated broadcasts reached /ws/live
            for _ in range(150):
                msg = ws.receive_json()
                if msg.get("type") == "layout_updated":
                    seen_ws_layout.append(msg)
                    ev_in_ws = [e.get("event_type") for e in msg.get("data", {}).get("events", [])]
                    if "TABLE_SEPARATED" in ev_in_ws or len(seen_ws_layout) >= 3:
                        break

            assert len(seen_ws_layout) >= 1, "Expected live /ws/live layout_updated broadcasts from CameraPipelineWorker"

            # Verify physical/logical occupancy histories remain distinct (no cross-table log corruption)
            sessions = app.state.store.list_occupancy_sessions(rid)
            for sess in sessions:
                assert sess["table_number"] in ("T1", "T2", "T1+T2")
                if sess.get("ended_at"):
                    assert sess["duration_seconds"] >= 0
