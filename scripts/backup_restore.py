#!/usr/bin/env python3
"""Encrypted SQLite backup, safe restore, and integrity verification CLI."""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from backend.app.services.backup_svc import (  # noqa: E402
    create_encrypted_backup,
    restore_encrypted_backup,
    verify_sqlite_database,
)


def _get_backup_key() -> str:
    load_dotenv(ROOT / ".env", override=False)
    key = os.getenv("BACKUP_ENCRYPTION_KEY", "").strip()
    if not key:
        raise SystemExit(
            "ERROR: BACKUP_ENCRYPTION_KEY is not set in environment or .env. "
            "Generate one with Fernet.generate_key() and export it before running backups."
        )
    return key


def main() -> None:
    parser = argparse.ArgumentParser(description="TablePulse AI encrypted SQLite backup and recovery CLI")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_bak = sub.add_parser("backup", help="Create an encrypted WAL-consistent database backup")
    p_bak.add_argument("--db", default=str(ROOT / "data" / "tablepulse.db"), help="Source SQLite DB path")
    p_bak.add_argument("--out-dir", default=str(ROOT / "backups"), help="Output directory for .tpbak archives")

    p_res = sub.add_parser("restore", help="Decrypt and restore an encrypted backup to a target DB path")
    p_res.add_argument("--backup", required=True, help="Path to .tpbak encrypted archive")
    p_res.add_argument("--dest", required=True, help="Target SQLite path (should be a test path unless recovering offline)")
    p_res.add_argument("--overwrite", action="store_true", help="Allow overwriting an existing destination file")

    p_ver = sub.add_parser("verify", help="Verify SQLite integrity and table counts without modifying data")
    p_ver.add_argument("--db", required=True, help="SQLite DB path to inspect")

    args = parser.parse_args()
    if args.cmd == "backup":
        res = create_encrypted_backup(Path(args.db), Path(args.out_dir), _get_backup_key())
        print(json.dumps(res, indent=2))
    elif args.cmd == "restore":
        res = restore_encrypted_backup(
            Path(args.backup),
            Path(args.dest),
            _get_backup_key(),
            allow_overwrite=bool(args.overwrite),
        )
        print(json.dumps(res, indent=2))
    elif args.cmd == "verify":
        res = verify_sqlite_database(Path(args.db))
        print(json.dumps(res, indent=2))


if __name__ == "__main__":
    main()
