"""Phase 6.1 Security Remediation Verification: DB Perms, Secrets, Security Headers, Trusted Proxy & Encrypted Backup/Restore."""

from __future__ import annotations

import os
import sqlite3
import stat
import subprocess
import sys
import uuid
from datetime import datetime, timezone
from pathlib import Path

import pytest
from cryptography.fernet import Fernet
from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from backend.app.auth import hash_password  # noqa: E402
from backend.app.config import Settings  # noqa: E402
from backend.app.main import create_app  # noqa: E402
from backend.app.services.backup_svc import (  # noqa: E402
    create_encrypted_backup,
    restore_encrypted_backup,
    verify_sqlite_database,
)
from backend.app.services.crypto import CredentialVault  # noqa: E402
from backend.app.storage.sqlite_store import SQLiteStorage  # noqa: E402


def test_sqlite_tightens_existing_db_wal_and_shm_permissions_preserving_data(tmp_path: Path) -> None:
    db_file = tmp_path / "existing.db"
    store = SQLiteStorage(str(db_file))
    store.initialize()
    now_iso = datetime.now(timezone.utc).isoformat()
    store.create_restaurant(
        {
            "id": "rest_keep",
            "name": "Existing Bistro",
            "zones": ["Main"],
            "occupy_confirm_seconds": 3.0,
            "vacate_confirm_seconds": 9.0,
            "grace_period_seconds": 4.0,
            "auto_needs_cleaning": False,
            "yolo_model": "yolov8n.pt",
            "demo_mode_active": False,
            "created_at": now_iso,
        }
    )
    store.close()

    # Simulate legacy permissive 0644 files on main DB + WAL/SHM sidecars
    wal_file = Path(f"{db_file}-wal")
    shm_file = Path(f"{db_file}-shm")
    wal_file.touch(exist_ok=True)
    shm_file.touch(exist_ok=True)
    for p in (db_file, wal_file, shm_file):
        os.chmod(p, 0o644)

    # Re-opening and initializing must tighten all 3 files to 0o600 WITHOUT recreating/wiping data
    store2 = SQLiteStorage(str(db_file))
    store2.initialize()
    try:
        kept = store2.get_restaurant("rest_keep")
        assert kept is not None and kept["name"] == "Existing Bistro"
        for p in (db_file, wal_file, shm_file):
            if p.exists():
                assert stat.S_IMODE(os.stat(p).st_mode) == 0o600
    finally:
        store2.close()


def test_production_secret_validation_rejects_placeholders_reuse_and_dev_fallback(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)
    db_file = str(tmp_path / "prod.db")
    fernet_k = Fernet.generate_key().decode("utf-8")

    # Even if a .runtime_keys file exists on disk, production must NEVER use it as fallback
    data_dir = tmp_path / "data"
    data_dir.mkdir(parents=True, exist_ok=True)
    (data_dir / ".runtime_keys").write_text(f"JWT_SECRET_KEY={'z'*48}\n", encoding="utf-8")

    # 1. Placeholder string rejected
    with pytest.raises(RuntimeError, match="JWT_SECRET_KEY"):
        Settings(
            app_env="production",
            sqlite_path=db_file,
            jwt_secret_key="replace-with-random-secret-at-least-32-chars",
            credential_encryption_key=fernet_k,
            cv_ingest_token="real-cv-token-at-least-24-chars",
        ).ensure_runtime_keys()

    # 2. Shared / identical keys rejected (must be independent)
    shared_key = Fernet.generate_key().decode("utf-8")  # >= 44 chars
    with pytest.raises(RuntimeError, match="independent"):
        Settings(
            app_env="production",
            sqlite_path=db_file,
            jwt_secret_key=shared_key,
            credential_encryption_key=shared_key,
            cv_ingest_token="independent-cv-token-24chars",
        ).ensure_runtime_keys()

    # 3. Wildcard TRUSTED_PROXY_IPS rejected
    with pytest.raises(RuntimeError, match="TRUSTED_PROXY_IPS"):
        Settings(
            app_env="production",
            sqlite_path=db_file,
            jwt_secret_key="a" * 40,
            credential_encryption_key=fernet_k,
            cv_ingest_token="independent-cv-token-24chars",
            trusted_proxy_ips="*",
        ).ensure_runtime_keys()

    # 4. Invalid or reused BACKUP_ENCRYPTION_KEY rejected
    with pytest.raises(RuntimeError, match="BACKUP_ENCRYPTION_KEY"):
        Settings(
            app_env="production",
            sqlite_path=db_file,
            jwt_secret_key="a" * 40,
            credential_encryption_key=fernet_k,
            cv_ingest_token="independent-cv-token-24chars",
            backup_encryption_key=fernet_k,
        ).ensure_runtime_keys()


def test_security_headers_and_trusted_proxy_header_enforcement(tmp_path: Path) -> None:
    fernet_k = Fernet.generate_key().decode("utf-8")

    # 1. Default TRUSTED_PROXY_IPS="127.0.0.1,::1" ignores spoofed X-Forwarded-Proto/For from untrusted "testclient"
    untrusted_cfg = Settings(
        app_env="production",
        sqlite_path=str(tmp_path / "proxy1.db"),
        jwt_secret_key="k" * 40,
        credential_encryption_key=fernet_k,
        cv_ingest_token="cv" * 16,
        cors_origins="https://pilot.local",
        trusted_proxy_ips="127.0.0.1,::1",
    )
    app1 = create_app(untrusted_cfg)
    with TestClient(app1) as client1:
        r1 = client1.get(
            "/api/health",
            headers={"X-Forwarded-Proto": "https", "X-Forwarded-For": "203.0.113.99"},
        )
        assert r1.status_code == 200
        assert r1.headers.get("x-content-type-options") == "nosniff"
        assert r1.headers.get("x-frame-options") == "DENY"
        assert "default-src 'self'" in r1.headers.get("content-security-policy", "")
        # Spoofed X-Forwarded-Proto from untrusted peer must NOT activate HTTPS/HSTS handling
        assert "strict-transport-security" not in {k.lower() for k in r1.headers.keys()}

    # 2. When proxy peer IP IS configured as trusted, X-Forwarded-Proto: https activates HSTS and client IP forwarding
    trusted_cfg = Settings(
        app_env="production",
        sqlite_path=str(tmp_path / "proxy2.db"),
        jwt_secret_key="m" * 40,
        credential_encryption_key=fernet_k,
        cv_ingest_token="cv2_" + "x" * 24,
        cors_origins="https://pilot.local",
        trusted_proxy_ips="testclient",
    )
    app2 = create_app(trusted_cfg)
    with TestClient(app2) as client2:
        r2 = client2.get(
            "/api/health",
            headers={"X-Forwarded-Proto": "https", "X-Forwarded-For": "198.51.100.42"},
        )
        assert r2.status_code == 200
        assert r2.headers.get("strict-transport-security") == "max-age=31536000; includeSubDomains"


def test_encrypted_sqlite_backup_restore_and_consistency(tmp_path: Path) -> None:
    db_file = tmp_path / "live_pilot.db"
    backup_dir = tmp_path / "backups"
    restored_db = tmp_path / "restored_verify.db"

    backup_key = Fernet.generate_key().decode("utf-8")
    cred_key = Fernet.generate_key().decode("utf-8")
    vault = CredentialVault(cred_key)

    store = SQLiteStorage(str(db_file))
    store.initialize()
    now_iso = datetime.now(timezone.utc).isoformat()

    # Seed realistic relational data across restaurants, users, cameras, tables, customers & bills
    rest_id = "rest_pilot"
    store.create_restaurant(
        {
            "id": rest_id,
            "name": "Pilot Restaurant",
            "zones": ["Indoor"],
            "occupy_confirm_seconds": 3.0,
            "vacate_confirm_seconds": 9.0,
            "grace_period_seconds": 4.0,
            "auto_needs_cleaning": False,
            "yolo_model": "yolov8s.pt",
            "demo_mode_active": False,
            "created_at": now_iso,
        }
    )
    store.create_user(
        {
            "id": "usr_pilot",
            "restaurant_id": rest_id,
            "name": "Pilot Admin",
            "email": "admin@pilot.local",
            "password_hash": hash_password("StrongPilotPass1!"),
            "role": "admin",
            "is_active": True,
            "created_at": now_iso,
        }
    )
    store.create_camera(
        {
            "id": "cam_pilot",
            "restaurant_id": rest_id,
            "name": "Dining Cam 1",
            "zone": "Indoor",
            "source_type": "rtsp",
            "encrypted_stream_url": vault.encrypt("rtsp://viewer:CamPass99@192.168.10.21:554/stream1"),
            "status": "ONLINE",
            "is_active": True,
            "fps_target": 4.0,
            "created_at": now_iso,
        }
    )
    cust = store.create_customer(
        {
            "id": "cust_pilot",
            "restaurant_id": rest_id,
            "full_name": "Asha Nair",
            "phone_display": "9876501234",
            "phone_normalized": "9876501234",
            "age_group": "25-34",
            "consent_status": "GRANTED",
            "consent_updated_at": now_iso,
            "total_visits": 1,
            "total_spent_paise": 65000,
            "first_visit_at": now_iso,
            "last_visit_at": now_iso,
            "is_demo": False,
            "created_at": now_iso,
            "updated_at": now_iso,
        }
    )
    store.create_bill(
        {
            "id": "bill_pilot",
            "restaurant_id": rest_id,
            "customer_id": cust["id"],
            "table_id": None,
            "table_number": "T1",
            "bill_number": "INV-PILOT-001",
            "gross_paise": 65000,
            "discount_paise": 0,
            "tax_paise": 0,
            "refund_paise": 0,
            "net_paise": 65000,
            "payment_method": "UPI",
            "payment_status": "PAID",
            "closed_at": now_iso,
            "is_demo": False,
            "created_by": "usr_pilot",
            "created_at": now_iso,
        },
        [
            {
                "id": f"bi_{uuid.uuid4().hex[:8]}",
                "restaurant_id": rest_id,
                "bill_id": "bill_pilot",
                "item_name": "Masala Dosa",
                "category": "Mains",
                "quantity": 2,
                "unit_price_paise": 32500,
                "line_total_paise": 65000,
                "is_demo": False,
            }
        ],
    )

    try:
        # 1. Online WAL-safe encrypted backup while live DB connection remains open
        bak_meta = create_encrypted_backup(db_file, backup_dir, backup_key)
        bak_path = Path(bak_meta["backup_path"])
        assert bak_path.exists()
        assert stat.S_IMODE(os.stat(bak_path).st_mode) == 0o600

        # 2. Raw archive must be encrypted (not readable as SQLite)
        with pytest.raises(sqlite3.DatabaseError):
            c_bad = sqlite3.connect(str(bak_path))
            c_bad.execute("SELECT * FROM sqlite_master;").fetchall()
            c_bad.close()

        # 3. Wrong key & tampered bytes rejected
        wrong_key = Fernet.generate_key().decode("utf-8")
        with pytest.raises(ValueError, match="decryption failed"):
            restore_encrypted_backup(bak_path, restored_db, wrong_key)

        tampered = tmp_path / "tampered.tpbak"
        raw_ct = bytearray(bak_path.read_bytes())
        raw_ct[-5] ^= 0xFF
        tampered.write_bytes(bytes(raw_ct))
        with pytest.raises(ValueError, match="decryption failed"):
            restore_encrypted_backup(tampered, restored_db, backup_key)

        # 4. Safe restore into a SEPARATE test DB preserves consistency and 0o600 permissions
        res_meta = restore_encrypted_backup(bak_path, restored_db, backup_key)
        assert res_meta["integrity_ok"] is True
        assert stat.S_IMODE(os.stat(restored_db).st_mode) == 0o600
        assert res_meta["table_counts"]["restaurants"] == 1
        assert res_meta["table_counts"]["users"] == 1
        assert res_meta["table_counts"]["cameras"] == 1
        assert res_meta["table_counts"]["customers"] == 1
        assert res_meta["table_counts"]["bills"] == 1
        assert res_meta["table_counts"]["bill_items"] == 1

        # Verify restored encrypted camera secret & customer record match
        restored_store = SQLiteStorage(str(restored_db))
        try:
            cam_row = restored_store.get_camera(rest_id, "cam_pilot")
            assert cam_row is not None
            assert vault.decrypt(cam_row["encrypted_stream_url"]) == "rtsp://viewer:CamPass99@192.168.10.21:554/stream1"
            cust_row = restored_store.get_customer(rest_id, "cust_pilot")
            assert cust_row is not None and cust_row["full_name"] == "Asha Nair"
        finally:
            restored_store.close()

        # 5. Refuses to accidentally overwrite an existing destination DB without explicit allow_overwrite
        with pytest.raises(FileExistsError):
            restore_encrypted_backup(bak_path, db_file, backup_key)

        # 6. Verify CLI script works cleanly on temp paths
        env = dict(os.environ, BACKUP_ENCRYPTION_KEY=backup_key)
        cli_db = tmp_path / "cli_restored.db"
        proc = subprocess.run(
            [
                sys.executable,
                str(ROOT / "scripts" / "backup_restore.py"),
                "restore",
                "--backup",
                str(bak_path),
                "--dest",
                str(cli_db),
            ],
            env=env,
            capture_output=True,
            text=True,
            check=True,
        )
        assert '"integrity_ok": true' in proc.stdout
        assert verify_sqlite_database(cli_db)["integrity_ok"] is True
    finally:
        store.close()
