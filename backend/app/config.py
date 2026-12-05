"""Application configuration loaded exclusively from environment variables."""

from __future__ import annotations

import os
import secrets
from functools import lru_cache
from pathlib import Path
from typing import List

from cryptography.fernet import Fernet
from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

ROOT_DIR = Path(__file__).resolve().parents[2]
DATA_DIR = ROOT_DIR / "data"


class Settings(BaseSettings):
    """Typed application settings populated from environment / .env."""

    model_config = SettingsConfigDict(
        env_file=str(ROOT_DIR / ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_name: str = "TablePulse AI"
    app_env: str = "development"
    host: str = "0.0.0.0"
    port: int = 8000

    # Security keys (never hardcoded; generated ephemerally or persisted in data/.dev_keys if unset in dev)
    jwt_secret_key: str = Field(default="")
    credential_encryption_key: str = Field(default="")
    cv_ingest_token: str = Field(default="")
    backup_encryption_key: str = Field(default="")
    jwt_algorithm: str = "HS256"
    jwt_expire_minutes: int = 720  # 12 hours

    # Storage
    db_backend: str = "sqlite"
    sqlite_path: str = str(DATA_DIR / "tablepulse.db")
    firebase_project_id: str = ""
    google_application_credentials: str = ""

    # CORS & Reverse Proxy Trust
    cors_origins: str = "http://localhost:5173,http://127.0.0.1:5173"
    trusted_proxy_ips: str = "127.0.0.1,::1"

    # CV defaults (synchronized with .env.example)
    cv_yolo_model: str = "yolov8s.pt"
    cv_confidence_threshold: float = 0.40
    cv_occupy_confirm_seconds: float = 5.0
    cv_vacate_confirm_seconds: float = 12.0
    cv_grace_period_seconds: float = 6.0
    cv_confirm_grace_seconds: float = 6.0
    cv_target_fps: float = 4.0
    cv_min_overlap_ratio: float = 0.24
    cv_occupancy_sensitivity: str = "balanced"
    cv_posture_filter: bool = True
    cv_autonomous_layout: bool = True
    cv_table_model: str = "yolov8s-seg.pt"
    cv_table_confidence: float = 0.24
    cv_layout_scan_interval: float = 1.2

    @property
    def cors_origin_list(self) -> List[str]:
        return [origin.strip() for origin in self.cors_origins.split(",") if origin.strip()]

    @property
    def trusted_proxy_list(self) -> List[str]:
        return [ip.strip() for ip in self.trusted_proxy_ips.split(",") if ip.strip()]

    @staticmethod
    def _looks_like_placeholder(value: str) -> bool:
        lower = value.strip().lower()
        return any(
            marker in lower
            for marker in ("changeme", "replace-with", "replace_with", "dev-secret", "insecure", "example", "default-secret")
        )

    def ensure_runtime_keys(self) -> None:
        """
        Ensure cryptographic keys exist without hardcoding secrets in source code.
        - In production (APP_ENV=production): fail closed if secrets are missing/weak/shared/placeholder or CORS/proxy trusts '*'.
        - In development/test: persist locally under data/.runtime_keys (0o600, gitignored) if unset.
        """
        is_prod = self.app_env.lower() == "production"
        if is_prod:
            if not self.jwt_secret_key or len(self.jwt_secret_key) < 32 or self._looks_like_placeholder(self.jwt_secret_key):
                raise RuntimeError("PRODUCTION SECURITY ERROR: JWT_SECRET_KEY must be a non-placeholder secret (>= 32 chars).")
            if not self.credential_encryption_key:
                raise RuntimeError("PRODUCTION SECURITY ERROR: CREDENTIAL_ENCRYPTION_KEY must be set.")
            try:
                Fernet(self.credential_encryption_key.encode("utf-8"))
            except Exception as exc:
                raise RuntimeError("PRODUCTION SECURITY ERROR: Invalid CREDENTIAL_ENCRYPTION_KEY (Fernet).") from exc
            if not self.cv_ingest_token or len(self.cv_ingest_token) < 24 or self._looks_like_placeholder(self.cv_ingest_token):
                raise RuntimeError("PRODUCTION SECURITY ERROR: CV_INGEST_TOKEN must be a non-placeholder secret (>= 24 chars).")
            if len({self.jwt_secret_key, self.credential_encryption_key, self.cv_ingest_token}) != 3:
                raise RuntimeError(
                    "PRODUCTION SECURITY ERROR: JWT_SECRET_KEY, CREDENTIAL_ENCRYPTION_KEY, and CV_INGEST_TOKEN must be independent."
                )
            if self.backup_encryption_key:
                try:
                    Fernet(self.backup_encryption_key.encode("utf-8"))
                except Exception as exc:
                    raise RuntimeError("PRODUCTION SECURITY ERROR: Invalid BACKUP_ENCRYPTION_KEY (Fernet).") from exc
                if self.backup_encryption_key in {self.jwt_secret_key, self.credential_encryption_key, self.cv_ingest_token}:
                    raise RuntimeError("PRODUCTION SECURITY ERROR: BACKUP_ENCRYPTION_KEY must be independent from app keys.")
            if not self.cors_origin_list or any(origin == "*" for origin in self.cors_origin_list):
                raise RuntimeError("PRODUCTION SECURITY ERROR: Explicit CORS_ORIGINS without wildcard '*' is required in production.")
            if any(proxy == "*" for proxy in self.trusted_proxy_list):
                raise RuntimeError("PRODUCTION SECURITY ERROR: Wildcard '*' in TRUSTED_PROXY_IPS is forbidden in production.")
            return

        DATA_DIR.mkdir(parents=True, exist_ok=True)
        key_file = DATA_DIR / ".runtime_keys"
        stored: dict[str, str] = {}
        if key_file.exists():
            for line in key_file.read_text(encoding="utf-8").splitlines():
                if "=" in line:
                    k, v = line.split("=", 1)
                    stored[k.strip()] = v.strip()

        updated = False
        if not self.jwt_secret_key:
            self.jwt_secret_key = stored.get("JWT_SECRET_KEY") or secrets.token_urlsafe(48)
            if "JWT_SECRET_KEY" not in stored:
                stored["JWT_SECRET_KEY"] = self.jwt_secret_key
                updated = True

        if not self.credential_encryption_key:
            self.credential_encryption_key = stored.get("CREDENTIAL_ENCRYPTION_KEY") or Fernet.generate_key().decode("utf-8")
            if "CREDENTIAL_ENCRYPTION_KEY" not in stored:
                stored["CREDENTIAL_ENCRYPTION_KEY"] = self.credential_encryption_key
                updated = True

        if not self.cv_ingest_token:
            self.cv_ingest_token = stored.get("CV_INGEST_TOKEN") or secrets.token_urlsafe(32)
            if "CV_INGEST_TOKEN" not in stored:
                stored["CV_INGEST_TOKEN"] = self.cv_ingest_token
                updated = True

        if updated:
            key_file.write_text(
                "\n".join(f"{k}={v}" for k, v in stored.items()) + "\n",
                encoding="utf-8",
            )
            os.chmod(key_file, 0o600)


@lru_cache
def get_settings() -> Settings:
    settings = Settings()
    settings.ensure_runtime_keys()
    return settings
