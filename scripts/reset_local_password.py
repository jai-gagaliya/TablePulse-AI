"""Safe local-only password reset tool for TablePulse AI SQLite development databases.

Refuses to run when APP_ENV=production. Never logs or prints password values.
"""

from __future__ import annotations

import argparse
import getpass
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from backend.app.auth import hash_password
from backend.app.config import get_settings
from backend.app.storage.sqlite_store import SQLiteStorage


def main() -> int:
    parser = argparse.ArgumentParser(description="Reset a local development user password in TablePulse AI.")
    parser.add_argument("--email", required=True, help="Existing user email (e.g. owner@layout.test)")
    parser.add_argument(
        "--password",
        default=None,
        help="New password (min 6 chars). If omitted, prompts securely without echoing.",
    )
    args = parser.parse_args()

    cfg = get_settings()
    if cfg.app_env.lower() == "production" or os.getenv("APP_ENV", "").lower() == "production":
        print("ERROR: Refusing to run local password reset when APP_ENV=production.", file=sys.stderr)
        return 1

    if cfg.db_backend.lower() != "sqlite":
        print(f"ERROR: Only sqlite backend is supported by this local helper (got {cfg.db_backend}).", file=sys.stderr)
        return 1

    new_password = args.password
    if not new_password:
        p1 = getpass.getpass("New password (min 6 chars): ")
        p2 = getpass.getpass("Confirm new password: ")
        if p1 != p2:
            print("ERROR: Passwords do not match.", file=sys.stderr)
            return 1
        new_password = p1

    if len(new_password) < 6:
        print("ERROR: Password must be at least 6 characters.", file=sys.stderr)
        return 1

    store = SQLiteStorage(cfg.sqlite_path)
    store.initialize()
    try:
        user = store.get_user_by_email(args.email)
        if not user:
            print(f"ERROR: No user found with email '{args.email}' in {cfg.sqlite_path}.", file=sys.stderr)
            return 1

        new_hash = hash_password(new_password)
        with store._lock:
            conn = store._get_conn()
            conn.execute("UPDATE users SET password_hash = ? WHERE id = ?", (new_hash, user["id"]))
            conn.commit()

        print(f"Updated password for local user '{user['email']}' (role={user['role']}) in {cfg.sqlite_path}.")
        return 0
    finally:
        store.close()


if __name__ == "__main__":
    raise SystemExit(main())
