"""Phase 6 Dedicated Security, Privacy, RBAC, Multi-Tenant & SSRF Verification Suite."""

from __future__ import annotations

import os
import stat
import sys
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

import jwt
import pytest
from cryptography.fernet import Fernet
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from backend.app.auth import create_access_token, hash_password
from backend.app.config import Settings
from backend.app.main import create_app
from backend.app.models import UserPublic, UserRole


def _make_app(tmp_path: Path, name: str = "sec.db"):
    cfg = Settings(
        app_env="test",
        sqlite_path=str(tmp_path / name),
        jwt_secret_key="test-jwt-secret-key-at-least-32-bytes-long",
        credential_encryption_key=Fernet.generate_key().decode("utf-8"),
        cv_ingest_token="test-cv-ingest-token-at-least-24",
    )
    return create_app(cfg), cfg


def test_production_config_fails_closed_on_missing_or_weak_secrets(tmp_path: Path) -> None:
    db_file = str(tmp_path / "prod.db")
    with pytest.raises(RuntimeError, match="JWT_SECRET_KEY"):
        Settings(
            app_env="production",
            sqlite_path=db_file,
            jwt_secret_key="short",
            credential_encryption_key=Fernet.generate_key().decode("utf-8"),
            cv_ingest_token="valid-cv-token-at-least-24-chars",
        ).ensure_runtime_keys()

    with pytest.raises(RuntimeError, match="CREDENTIAL_ENCRYPTION_KEY"):
        Settings(
            app_env="production",
            sqlite_path=db_file,
            jwt_secret_key="a" * 40,
            credential_encryption_key="not-a-fernet-key",
            cv_ingest_token="valid-cv-token-at-least-24-chars",
        ).ensure_runtime_keys()

    with pytest.raises(RuntimeError, match="CV_INGEST_TOKEN"):
        Settings(
            app_env="production",
            sqlite_path=db_file,
            jwt_secret_key="a" * 40,
            credential_encryption_key=Fernet.generate_key().decode("utf-8"),
            cv_ingest_token="tiny",
        ).ensure_runtime_keys()

    with pytest.raises(RuntimeError, match="CORS"):
        Settings(
            app_env="production",
            sqlite_path=db_file,
            jwt_secret_key="a" * 40,
            credential_encryption_key=Fernet.generate_key().decode("utf-8"),
            cv_ingest_token="valid-cv-token-at-least-24-chars",
            cors_origins="https://app.example.com,*",
        ).ensure_runtime_keys()


def test_auth_token_validation_logout_revocation_rate_limit_and_sqlite_mode(tmp_path: Path) -> None:
    app, cfg = _make_app(tmp_path, "auth_sec.db")
    with TestClient(app) as client:
        # DB file created with restrictive 0o600 permissions
        mode = stat.S_IMODE(os.stat(tmp_path / "auth_sec.db").st_mode)
        assert mode == 0o600

        r = client.post(
            "/api/auth/setup",
            json={
                "restaurant_name": "Sec Bistro",
                "admin_name": "Admin",
                "admin_email": "admin@sec.test",
                "admin_password": "StrongPassword1!",
                "receptionist_name": "Host",
                "receptionist_email": "host@sec.test",
                "receptionist_password": "HostPassword1!",
            },
        )
        assert r.status_code == 201
        tok = r.json()["access_token"]
        user_obj = UserPublic(**r.json()["user"])

        # 1. Invalid / tampered / expired tokens fail 401
        assert client.get("/api/auth/me").status_code == 401
        assert client.get("/api/auth/me", headers={"Authorization": "Bearer invalid.jwt.token"}).status_code == 401

        expired_jwt = jwt.encode(
            {
                "sub": user_obj.id,
                "jti": "exp123",
                "restaurant_id": user_obj.restaurant_id,
                "email": user_obj.email,
                "role": "admin",
                "iat": 1000,
                "exp": int((datetime.now(timezone.utc) - timedelta(minutes=5)).timestamp()),
            },
            cfg.jwt_secret_key,
            algorithm="HS256",
        )
        assert client.get("/api/auth/me", headers={"Authorization": f"Bearer {expired_jwt}"}).status_code == 401

        # 2. Logout revokes token across BOTH REST and WebSocket
        assert client.get("/api/auth/me", headers={"Authorization": f"Bearer {tok}"}).status_code == 200
        out = client.post("/api/auth/logout", headers={"Authorization": f"Bearer {tok}"})
        assert out.status_code == 200
        assert client.get("/api/auth/me", headers={"Authorization": f"Bearer {tok}"}).status_code == 401
        with pytest.raises(WebSocketDisconnect):
            with client.websocket_connect(f"/ws/live?token={tok}"):
                pass

        # 3. Brute-force rate limiter returns 429 with Retry-After after repeated failed logins
        for _ in range(8):
            bad = client.post("/api/auth/login", json={"email": "admin@sec.test", "password": "WrongPassword"})
            assert bad.status_code == 401
        locked = client.post("/api/auth/login", json={"email": "admin@sec.test", "password": "StrongPassword1!"})
        assert locked.status_code == 429
        assert "retry-after" in {k.lower() for k in locked.headers.keys()}

        # 4. Deactivated user token rejected across both REST and WebSocket
        host_login = client.post("/api/auth/login", json={"email": "host@sec.test", "password": "HostPassword1!"})
        assert host_login.status_code == 200
        host_tok = host_login.json()["access_token"]
        host_id = host_login.json()["user"]["id"]
        with app.state.store._get_conn() as conn:
            conn.execute("UPDATE users SET is_active = 0 WHERE id = ?", (host_id,))
        assert client.get("/api/auth/me", headers={"Authorization": f"Bearer {host_tok}"}).status_code == 401
        with pytest.raises(WebSocketDisconnect):
            with client.websocket_connect(f"/ws/live?token={host_tok}"):
                pass


def test_rbac_cv_token_ssrf_sqli_and_upload_protections(tmp_path: Path) -> None:
    app, _ = _make_app(tmp_path, "rbac_ssrf.db")
    with TestClient(app) as client:
        r = client.post(
            "/api/auth/setup",
            json={
                "restaurant_name": "SSRF Test Kitchen",
                "admin_name": "Admin",
                "admin_email": "admin@rb.test",
                "admin_password": "Password123!",
                "receptionist_name": "Host",
                "receptionist_email": "host@rb.test",
                "receptionist_password": "Password123!",
            },
        )
        admin_hdr = {"Authorization": f"Bearer {r.json()['access_token']}"}
        host_tok = client.post("/api/auth/login", json={"email": "host@rb.test", "password": "Password123!"}).json()["access_token"]
        host_hdr = {"Authorization": f"Bearer {host_tok}"}

        # 1. Server-side RBAC: receptionist blocked from all admin endpoints
        admin_only_gets = [
            "/api/auth/users",
            "/api/analytics",
            "/api/intelligence/customers",
            "/api/intelligence/overview",
            "/api/intelligence/loyalty",
            "/api/intelligence/purchase-analytics",
            "/api/intelligence/bills",
            "/api/intelligence/demo-data/status",
            "/api/video-test/videos",
        ]
        for ep in admin_only_gets:
            assert client.get(ep, headers=host_hdr).status_code == 403, f"RBAC failed on {ep}"

        assert client.post("/api/intelligence/demo-data/generate", headers=host_hdr, json={}).status_code == 403
        assert client.post("/api/intelligence/demo-data/reset", headers=host_hdr, json={"confirm": True}).status_code == 403
        assert client.post("/api/cameras", headers=host_hdr, json={"name": "C", "zone": "Patio", "source_type": "rtsp", "stream_url": "rtsp://192.168.1.50/1"}).status_code == 403

        # 2. CV ingest endpoints reject missing / wrong X-CV-Token
        assert client.post("/api/cv/update", json={"camera_id": "c1", "timestamp": "2026-01-01T00:00:00Z", "tables": []}).status_code == 401
        assert client.post("/api/cv/update", headers={"X-CV-Token": "wrong-token"}, json={"camera_id": "c1", "timestamp": "2026-01-01T00:00:00Z", "tables": []}).status_code == 401

        # 3. SSRF & Local File Read blocking on Camera endpoints
        ssrf_payloads = [
            ("rtsp", "http://169.254.169.254/latest/meta-data/"),
            ("rtsp", "http://metadata.google.internal/computeMetadata/v1/"),
            ("rtsp", "http://127.0.0.1:8000/api/health"),
            ("rtsp", "http://localhost:8000/api/health"),
            ("rtsp", "file:///etc/passwd"),
            ("rtsp", "rtsp://169.254.10.1:554/stream"),
            ("video_file", "../../data/tablepulse.db"),
            ("video_file", "/etc/passwd"),
            ("video_file", "file:///Users/test/video.mp4"),
        ]
        for src, bad_url in ssrf_payloads:
            res = client.post(
                "/api/cameras",
                headers=admin_hdr,
                json={"name": "Bad Cam", "zone": "Patio", "source_type": src, "stream_url": bad_url},
            )
            assert res.status_code == 422, f"Expected SSRF/path block for {src}:{bad_url}, got {res.status_code}"

        # 4. SQL Injection resistance in customer search, bill search & phone normalization
        client.post(
            "/api/intelligence/bills",
            headers=host_hdr,
            json={
                "items": [{"item_name": "Chai", "category": "Beverages", "quantity": 1, "unit_price_inr": 50}],
                "customer": {"customer_name": "Robert'); DROP TABLE customers;--", "phone": "9812345678", "consent_granted": True},
            },
        )
        sqli_search = client.get("/api/intelligence/customers?search=' OR '1'='1", headers=admin_hdr)
        assert sqli_search.status_code == 200
        assert sqli_search.json()["total"] == 0  # Literal string search, did NOT dump DB!
        # Table intact and literal customer safely stored
        all_c = client.get("/api/intelligence/customers", headers=admin_hdr)
        assert all_c.status_code == 200 and all_c.json()["total"] == 1

        # 5. Disguised non-video upload rejected cleanly
        bad_up = client.post(
            "/api/video-test/videos",
            headers=admin_hdr,
            files={"file": ("payload.mp4", b"#!/bin/sh\nrm -rf /\n", "video/mp4")},
        )
        assert bad_up.status_code == 400


def test_strict_multi_tenant_isolation_between_restaurants(tmp_path: Path) -> None:
    app, cfg = _make_app(tmp_path, "multitenant.db")
    with TestClient(app) as client:
        # Tenant A setup via bootstrap
        ra = client.post(
            "/api/auth/setup",
            json={
                "restaurant_name": "Tenant A Bistro",
                "admin_name": "Admin A",
                "admin_email": "a@tenant.test",
                "admin_password": "Password123!",
            },
        )
        assert ra.status_code == 201
        tok_a = ra.json()["access_token"]
        hdr_a = {"Authorization": f"Bearer {tok_a}"}
        rest_a_id = ra.json()["user"]["restaurant_id"]

        # Seed independent Tenant B directly in SQLite storage + issue genuine JWT for Admin B
        store = app.state.store
        now_iso = datetime.now(timezone.utc).isoformat()
        rest_b_id = f"rest_b_{uuid.uuid4().hex[:6]}"
        store.create_restaurant(
            {
                "id": rest_b_id,
                "name": "Tenant B Kitchen",
                "zones": ["Patio"],
                "occupy_confirm_seconds": 3.0,
                "vacate_confirm_seconds": 9.0,
                "grace_period_seconds": 4.0,
                "auto_needs_cleaning": False,
                "yolo_model": "yolov8n.pt",
                "demo_mode_active": True,
                "created_at": now_iso,
            }
        )
        user_b_row = store.create_user(
            {
                "id": f"usr_b_{uuid.uuid4().hex[:6]}",
                "restaurant_id": rest_b_id,
                "name": "Admin B",
                "email": "b@tenant.test",
                "password_hash": hash_password("Password123!"),
                "role": "admin",
                "is_active": True,
                "created_at": now_iso,
            }
        )
        user_b = UserPublic(
            id=user_b_row["id"],
            restaurant_id=rest_b_id,
            name=user_b_row["name"],
            email=user_b_row["email"],
            role=UserRole.ADMIN,
            is_active=True,
            created_at=now_iso,
        )
        tok_b = create_access_token(user_b, settings=cfg)
        hdr_b = {"Authorization": f"Bearer {tok_b}"}

        # Tenant B creates sensitive records (customer, bill, camera with secret RTSP pass, table, video)
        b_bill = client.post(
            "/api/intelligence/bills",
            headers=hdr_b,
            json={
                "items": [{"item_name": "Biryani", "category": "Breads & Rice", "quantity": 1, "unit_price_inr": 420}],
                "customer": {"customer_name": "Secret Guest B", "phone": "9988776655", "consent_granted": True},
            },
        )
        assert b_bill.status_code == 201
        b_cust_id = b_bill.json()["customer_id"]
        b_bill_id = b_bill.json()["id"]

        b_cam = client.post(
            "/api/cameras",
            headers=hdr_b,
            json={"name": "Cam B", "zone": "Patio", "source_type": "rtsp", "stream_url": "rtsp://root:CamB_Secret@192.168.50.10:554/ch1"},
        )
        assert b_cam.status_code == 201
        b_cam_id = b_cam.json()["id"]

        b_tbl = client.post(
            "/api/tables",
            headers=hdr_b,
            json={"table_number": "B1", "capacity": 4, "zone": "Patio", "floor_x": 10, "floor_y": 10},
        )
        assert b_tbl.status_code == 201
        b_tbl_id = b_tbl.json()["id"]

        # 1. Settings & Demo Isolation (verify Tenant A does NOT see Tenant B's settings or demo_mode_active=True)
        set_a = client.get("/api/settings/restaurant", headers=hdr_a).json()
        set_b = client.get("/api/settings/restaurant", headers=hdr_b).json()
        assert set_a["id"] == rest_a_id and set_a["name"] == "Tenant A Bistro" and set_a["demo_mode_active"] is False
        assert set_b["id"] == rest_b_id and set_b["name"] == "Tenant B Kitchen" and set_b["demo_mode_active"] is True

        # 2. Tenant A cannot list, inspect, modify, or delete Tenant B's customers, bills, analytics, cameras, or tables
        assert client.get("/api/intelligence/customers", headers=hdr_a).json()["total"] == 0
        assert client.get(f"/api/intelligence/customers/{b_cust_id}", headers=hdr_a).status_code == 404
        assert client.patch(f"/api/intelligence/customers/{b_cust_id}", headers=hdr_a, json={"full_name": "Steal"}).status_code == 404
        assert client.post(f"/api/intelligence/customers/{b_cust_id}/withdraw-consent", headers=hdr_a, json={"reason": "x"}).status_code == 404
        assert client.get("/api/intelligence/customers/lookup?phone=9988776655", headers=hdr_a).json()["found"] is False

        assert client.get("/api/intelligence/bills", headers=hdr_a).json()["total"] == 0
        assert client.get(f"/api/intelligence/bills/{b_bill_id}", headers=hdr_a).status_code == 404
        assert client.post(f"/api/intelligence/bills/{b_bill_id}/refund", headers=hdr_a, json={"refund_amount_inr": 10, "reason": "x"}).status_code == 404
        assert client.get("/api/intelligence/overview", headers=hdr_a).json()["financial_metrics"]["net_revenue_inr"] == 0.0

        assert client.get("/api/cameras", headers=hdr_a).json() == []
        assert client.patch(f"/api/cameras/{b_cam_id}", headers=hdr_a, json={"name": "Pwn"}).status_code == 404
        assert client.delete(f"/api/cameras/{b_cam_id}", headers=hdr_a).status_code == 404
        assert client.post(f"/api/cameras/{b_cam_id}/test", headers=hdr_a).status_code == 404
        assert client.get(f"/api/cameras/{b_cam_id}/snapshot", headers=hdr_a).status_code == 404
        # Confirm Tenant B's camera is STILL intact after Tenant A tried DELETE!
        assert len(client.get("/api/cameras", headers=hdr_b).json()) == 1

        assert client.get("/api/tables", headers=hdr_a).json() == []
        assert client.post(f"/api/tables/{b_tbl_id}/status", headers=hdr_a, json={"status": "OCCUPIED"}).status_code == 404
        assert client.delete(f"/api/tables/{b_tbl_id}", headers=hdr_a).status_code == 404

        # 3. WebSocket isolation: Tenant B mutation broadcasts ONLY to Tenant B WS, never Tenant A WS!
        with client.websocket_connect(f"/ws/live?token={tok_a}") as ws_a:
            snap_a = ws_a.receive_json()
            assert snap_a["type"] == "snapshot" and snap_a["data"]["tables"] == []

            with client.websocket_connect(f"/ws/live?token={tok_b}") as ws_b:
                snap_b = ws_b.receive_json()
                assert snap_b["type"] == "snapshot" and len(snap_b["data"]["tables"]) == 1

                # Tenant B mutates table B1 -> ws_b receives table_updated; ws_a receives ONLY pong to its ping (no cross-tenant event!)
                client.post(f"/api/tables/{b_tbl_id}/status", headers=hdr_b, json={"status": "RESERVED"})
                ev_b = ws_b.receive_json()
                assert ev_b["type"] == "table_updated" and ev_b["data"]["id"] == b_tbl_id

                ws_a.send_text("ping")
                msg_a = ws_a.receive_json()
                assert msg_a["type"] == "pong"

        # 4. Aggregate analytics endpoints must never leak customer PII (names or phone numbers)
        for ep in ("/api/analytics", "/api/intelligence/overview"):
            body_a = client.get(ep, headers=hdr_a).text
            body_b = client.get(ep, headers=hdr_b).text
            for body in (body_a, body_b):
                assert "Secret Guest B" not in body
                assert "9988776655" not in body

        # 5. Video Testing tenant isolation: Tenant B's uploaded video is hidden from Tenant A
        import cv2
        import numpy as np

        vid_path = tmp_path / "tiny_b.mp4"
        writer = cv2.VideoWriter(str(vid_path), cv2.VideoWriter_fourcc(*"mp4v"), 5.0, (64, 64))
        for _ in range(3):
            writer.write(np.zeros((64, 64, 3), dtype=np.uint8))
        writer.release()

        up_b = client.post(
            "/api/video-test/videos",
            headers=hdr_b,
            files={"file": ("tenant_b_clip.mp4", vid_path.read_bytes(), "video/mp4")},
        )
        assert up_b.status_code == 201
        b_vid_id = up_b.json()["id"]
        try:
            a_vid_ids = {v["id"] for v in client.get("/api/video-test/videos", headers=hdr_a).json()}
            b_vid_ids = {v["id"] for v in client.get("/api/video-test/videos", headers=hdr_b).json()}
            assert b_vid_id not in a_vid_ids
            assert b_vid_id in b_vid_ids
            assert client.get(f"/api/video-test/videos/{b_vid_id}/frame", headers=hdr_a).status_code == 404
            assert client.put(f"/api/video-test/videos/{b_vid_id}/regions", headers=hdr_a, json={"regions": []}).status_code == 404
            assert client.delete(f"/api/video-test/videos/{b_vid_id}", headers=hdr_a).status_code == 404
            assert client.get(f"/api/video-test/videos/{b_vid_id}/frame", headers=hdr_b).status_code == 200
        finally:
            client.delete(f"/api/video-test/videos/{b_vid_id}", headers=hdr_b)
