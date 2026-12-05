"""Encrypted WAL-consistent SQLite backup, integrity verification, and safe restore utilities."""

from __future__ import annotations

import base64
import gzip
import hashlib
import json
import os
import sqlite3
import stat
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict

from cryptography.fernet import Fernet, InvalidToken


CORE_TABLES = (
    "restaurants",
    "users",
    "cameras",
    "tables",
    "occupancy_sessions",
    "waitlist",
    "reservations",
    "notifications",
    "events",
    "customers",
    "customer_consents",
    "bills",
    "bill_items",
    "intelligence_audit_logs",
    "revoked_tokens",
)


def _require_fernet(backup_key: str) -> Fernet:
    key = (backup_key or "").strip()
    if not key:
        raise ValueError("BACKUP_ENCRYPTION_KEY must be set to a valid Fernet key.")
    try:
        return Fernet(key.encode("utf-8"))
    except Exception as exc:
        raise ValueError("Invalid BACKUP_ENCRYPTION_KEY format (expected URL-safe base64 Fernet key).") from exc


def _chmod_600(path: Path) -> None:
    try:
        os.chmod(path, 0o600)
    except OSError:
        pass


def create_encrypted_backup(db_path: Path, out_dir: Path, backup_key: str) -> Dict[str, Any]:
    """Create an online WAL-consistent, gzip-compressed, Fernet-encrypted SQLite backup with 0o600 permissions."""
    fernet = _require_fernet(backup_key)
    src = Path(db_path).resolve()
    if not src.exists():
        raise FileNotFoundError(f"Source database not found: {src}")

    target_dir = Path(out_dir).resolve()
    target_dir.mkdir(parents=True, exist_ok=True)
    try:
        os.chmod(target_dir, 0o700)
    except OSError:
        pass

    ts = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    out_file = target_dir / f"{src.stem}_backup_{ts}.tpbak"

    fd, tmp_snap_str = tempfile.mkstemp(prefix=".snap_", suffix=".db", dir=str(target_dir))
    os.close(fd)
    tmp_snap = Path(tmp_snap_str)
    _chmod_600(tmp_snap)

    out_fd, tmp_out_str = tempfile.mkstemp(prefix=".enc_", suffix=".tpbak", dir=str(target_dir))
    os.close(out_fd)
    tmp_out = Path(tmp_out_str)
    _chmod_600(tmp_out)

    try:
        # Use sqlite3 Online Backup API so WAL transactions flush cleanly into an atomic snapshot.
        # Keep the snapshot in DELETE journal mode so restored files are standalone without stale WAL/SHM headers.
        src_conn = sqlite3.connect(str(src), check_same_thread=False)
        src_conn.execute("PRAGMA query_only=ON;")
        dst_conn = sqlite3.connect(str(tmp_snap), check_same_thread=False)
        try:
            src_conn.backup(dst_conn)
            dst_conn.execute("PRAGMA journal_mode=DELETE;")
            dst_conn.commit()
        finally:
            dst_conn.close()
            src_conn.close()
            for suffix in ("", "-wal", "-shm"):
                sidecar = Path(f"{src}{suffix}")
                if sidecar.exists():
                    _chmod_600(sidecar)

        raw_bytes = tmp_snap.read_bytes()
        source_sha256 = hashlib.sha256(raw_bytes).hexdigest()
        gz_bytes = gzip.compress(raw_bytes, compresslevel=6)

        created_at = datetime.now(timezone.utc).isoformat()
        envelope = {
            "format": "tablepulse-sqlite-backup-v1",
            "created_at": created_at,
            "source_filename": src.name,
            "source_sha256": source_sha256,
            "sqlite_gzip_b64": base64.b64encode(gz_bytes).decode("ascii"),
        }
        ciphertext = fernet.encrypt(json.dumps(envelope).encode("utf-8"))
        tmp_out.write_bytes(ciphertext)
        _chmod_600(tmp_out)
        tmp_out.replace(out_file)
        _chmod_600(out_file)
    finally:
        tmp_snap.unlink(missing_ok=True)
        tmp_out.unlink(missing_ok=True)

    return {
        "backup_path": str(out_file),
        "size_bytes": out_file.stat().st_size,
        "permissions": oct(stat.S_IMODE(out_file.stat().st_mode)),
        "source_sha256": source_sha256,
        "created_at": created_at,
    }


def verify_sqlite_database(db_path: Path) -> Dict[str, Any]:
    """Run SQLite PRAGMA integrity_check and collect table row counts cleanly in read-only mode."""
    target = Path(db_path).resolve()
    if not target.exists():
        raise FileNotFoundError(f"Database file not found: {target}")

    conn = sqlite3.connect(f"file:{target}?mode=ro", uri=True, check_same_thread=False)
    try:
        conn.row_factory = sqlite3.Row
        integrity_rows = [r[0] for r in conn.execute("PRAGMA integrity_check;").fetchall()]
        existing_tables = {
            r[0]
            for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
        }
        counts: Dict[str, int] = {}
        for tbl in CORE_TABLES:
            if tbl in existing_tables:
                counts[tbl] = int(conn.execute(f"SELECT COUNT(*) FROM {tbl}").fetchone()[0])
    finally:
        conn.close()

    return {
        "db_path": str(target),
        "permissions": oct(stat.S_IMODE(target.stat().st_mode)),
        "integrity_ok": integrity_rows == ["ok"],
        "integrity_details": integrity_rows,
        "table_counts": counts,
    }


def restore_encrypted_backup(
    backup_path: Path,
    dest_db_path: Path,
    backup_key: str,
    *,
    allow_overwrite: bool = False,
) -> Dict[str, Any]:
    """Decrypt, checksum-verify, and restore a .tpbak archive into dest_db_path with 0o600 permissions."""
    fernet = _require_fernet(backup_key)
    archive = Path(backup_path).resolve()
    dest = Path(dest_db_path).resolve()

    if not archive.exists():
        raise FileNotFoundError(f"Encrypted backup archive not found: {archive}")
    if dest.exists() and not allow_overwrite:
        raise FileExistsError(
            f"Destination database already exists ({dest}). Refusing to overwrite without explicit allow_overwrite=True."
        )

    try:
        plaintext = fernet.decrypt(archive.read_bytes())
    except InvalidToken as exc:
        raise ValueError("Backup decryption failed: wrong BACKUP_ENCRYPTION_KEY or tampered archive.") from exc

    envelope = json.loads(plaintext.decode("utf-8"))
    if envelope.get("format") != "tablepulse-sqlite-backup-v1":
        raise ValueError("Unsupported backup archive format.")

    gz_bytes = base64.b64decode(envelope["sqlite_gzip_b64"].encode("ascii"))
    raw_bytes = gzip.decompress(gz_bytes)
    actual_sha256 = hashlib.sha256(raw_bytes).hexdigest()
    if actual_sha256 != envelope.get("source_sha256"):
        raise ValueError("Restored SQLite SHA-256 checksum mismatch; archive may be corrupted.")

    dest.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_dest_str = tempfile.mkstemp(prefix=".restore_", suffix=".db", dir=str(dest.parent))
    os.close(fd)
    tmp_dest = Path(tmp_dest_str)
    try:
        tmp_dest.write_bytes(raw_bytes)
        _chmod_600(tmp_dest)
        tmp_dest.replace(dest)
        _chmod_600(dest)
    finally:
        tmp_dest.unlink(missing_ok=True)

    verification = verify_sqlite_database(dest)
    if not verification["integrity_ok"]:
        raise RuntimeError(f"Restored database failed PRAGMA integrity_check: {verification['integrity_details']}")

    return {
        "restored_path": str(dest),
        "permissions": verification["permissions"],
        "source_sha256": actual_sha256,
        "backup_created_at": envelope.get("created_at"),
        "integrity_ok": verification["integrity_ok"],
        "table_counts": verification["table_counts"],
    }
