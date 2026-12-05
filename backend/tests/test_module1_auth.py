"""Module 1 verification: Config, SQLite persistence, CredentialVault, Auth & RBAC."""

from __future__ import annotations

import sys
from pathlib import Path

from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from backend.app.config import Settings
from backend.app.main import create_app
from backend.app.services.crypto import CredentialVault, mask_stream_url


def test_credential_vault_and_masking() -> None:
    from cryptography.fernet import Fernet

    vault = CredentialVault(Fernet.generate_key().decode("utf-8"))
    raw = "rtsp://camadmin:SuperSecret99@192.168.1.44:554/Streaming/Channels/101"
    encrypted = vault.encrypt(raw)
    assert "SuperSecret99" not in encrypted
    assert vault.decrypt(encrypted) == raw

    masked = mask_stream_url(raw)
    assert "SuperSecret99" not in masked
    assert "camadmin" not in masked
    assert masked == "rtsp://***:***@192.168.1.44:554/Streaming/Channels/101"


def test_bootstrap_auth_and_rbac(tmp_path: Path) -> None:
    db_file = tmp_path / "test_mod1.db"
    cfg = Settings(
        app_env="test",
        sqlite_path=str(db_file),
        jwt_secret_key="test-jwt-secret-key-at-least-32-bytes-long",
        credential_encryption_key="AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA=",
        cv_ingest_token="test-cv-token",
    )
    app = create_app(cfg)
    with TestClient(app) as client:
        # Health & uninitialized status
        r = client.get("/api/health")
        assert r.status_code == 200
        assert r.json()["status"] == "ok"

        r = client.get("/api/auth/bootstrap-status")
        assert r.status_code == 200
        assert r.json()["initialized"] is False

        # Setup admin + receptionist
        r = client.post(
            "/api/auth/setup",
            json={
                "restaurant_name": "Bistro Lumina",
                "admin_name": "Alice Manager",
                "admin_email": "alice@lumina.test",
                "admin_password": "AdminPass123!",
                "receptionist_name": "Bob Host",
                "receptionist_email": "bob@lumina.test",
                "receptionist_password": "HostPass123!",
            },
        )
        assert r.status_code == 201
        admin_token = r.json()["access_token"]
        assert r.json()["user"]["role"] == "admin"

        # Cannot re-run setup once initialized
        r2 = client.post(
            "/api/auth/setup",
            json={
                "restaurant_name": "Other",
                "admin_name": "Eve",
                "admin_email": "eve@lumina.test",
                "admin_password": "Password123!",
            },
        )
        assert r2.status_code == 409

        # Login as receptionist
        r_rec = client.post(
            "/api/auth/login",
            json={"email": "bob@lumina.test", "password": "HostPass123!"},
        )
        assert r_rec.status_code == 200
        rec_token = r_rec.json()["access_token"]
        assert r_rec.json()["user"]["role"] == "receptionist"

        # Receptionist cannot list/create users or update restaurant settings
        r_forbid = client.get(
            "/api/auth/users",
            headers={"Authorization": f"Bearer {rec_token}"},
        )
        assert r_forbid.status_code == 403

        r_forbid2 = client.patch(
            "/api/settings/restaurant",
            headers={"Authorization": f"Bearer {rec_token}"},
            json={"name": "Hacked"},
        )
        assert r_forbid2.status_code == 403

        # Admin can list users and update settings
        r_users = client.get(
            "/api/auth/users",
            headers={"Authorization": f"Bearer {admin_token}"},
        )
        assert r_users.status_code == 200
        assert len(r_users.json()) == 2

        r_upd = client.patch(
            "/api/settings/restaurant",
            headers={"Authorization": f"Bearer {admin_token}"},
            json={"occupy_confirm_seconds": 7.5},
        )
        assert r_upd.status_code == 200
        assert r_upd.json()["occupy_confirm_seconds"] == 7.5
