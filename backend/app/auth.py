"""Authentication, password hashing (PBKDF2-SHA256), JWT tokens, and RBAC dependencies."""

from __future__ import annotations

import hashlib
import hmac
import os
import threading
import time
import uuid
from collections import defaultdict, deque
from datetime import datetime, timedelta, timezone
from typing import Callable, Deque, Dict

import jwt
from fastapi import Depends, HTTPException, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from .config import get_settings
from .models import UserPublic, UserRole

bearer_scheme = HTTPBearer(auto_error=False)


def hash_password(password: str) -> str:
    salt = os.urandom(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, 200_000)
    return f"pbkdf2_sha256$200000${salt.hex()}${digest.hex()}"


def verify_password(password: str, stored_hash: str) -> bool:
    try:
        algo, iter_str, salt_hex, digest_hex = stored_hash.split("$")
        if algo != "pbkdf2_sha256":
            return False
        iterations = int(iter_str)
        salt = bytes.fromhex(salt_hex)
        expected = bytes.fromhex(digest_hex)
        actual = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, iterations)
        return hmac.compare_digest(actual, expected)
    except Exception:
        return False


def create_access_token(user: UserPublic, settings=None) -> str:
    cfg = settings or get_settings()
    now = datetime.now(timezone.utc)
    payload = {
        "sub": user.id,
        "jti": uuid.uuid4().hex,
        "restaurant_id": user.restaurant_id,
        "email": user.email,
        "role": user.role.value,
        "iat": int(now.timestamp()),
        "exp": int((now + timedelta(minutes=cfg.jwt_expire_minutes)).timestamp()),
    }
    return jwt.encode(payload, cfg.jwt_secret_key, algorithm=cfg.jwt_algorithm)


# Pre-computed dummy hash for constant-time login mitigation when email is absent
DUMMY_PASSWORD_HASH = hash_password("tablepulse-dummy-timing-constant-pad")


class LoginRateLimiter:
    """In-memory sliding-window brute-force protector per (IP, email) and per IP."""

    def __init__(self, max_per_identity: int = 8, max_per_ip: int = 16, window_seconds: int = 300) -> None:
        self._max_id = max_per_identity
        self._max_ip = max_per_ip
        self._window = window_seconds
        self._lock = threading.Lock()
        self._by_id: Dict[str, Deque[float]] = defaultdict(deque)
        self._by_ip: Dict[str, Deque[float]] = defaultdict(deque)

    def _prune(self, dq: Deque[float], now: float) -> None:
        cutoff = now - self._window
        while dq and dq[0] < cutoff:
            dq.popleft()

    def check_allowed(self, ip: str, email: str) -> None:
        now = time.monotonic()
        id_key = f"{ip}:{email.strip().lower()}"
        with self._lock:
            dq_id = self._by_id[id_key]
            dq_ip = self._by_ip[ip]
            self._prune(dq_id, now)
            self._prune(dq_ip, now)
            if len(dq_id) >= self._max_id or len(dq_ip) >= self._max_ip:
                oldest = dq_id[0] if len(dq_id) >= self._max_id else dq_ip[0]
                retry_after = max(1, int(self._window - (now - oldest)))
                raise HTTPException(
                    status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                    detail="Too many failed login attempts. Please wait before retrying.",
                    headers={"Retry-After": str(retry_after)},
                )

    def record_failure(self, ip: str, email: str) -> None:
        now = time.monotonic()
        id_key = f"{ip}:{email.strip().lower()}"
        with self._lock:
            self._prune(self._by_id[id_key], now)
            self._prune(self._by_ip[ip], now)
            self._by_id[id_key].append(now)
            self._by_ip[ip].append(now)

    def record_success(self, ip: str, email: str) -> None:
        id_key = f"{ip}:{email.strip().lower()}"
        with self._lock:
            self._by_id.pop(id_key, None)


login_rate_limiter = LoginRateLimiter()


def decode_access_token(token: str, settings=None) -> dict:
    cfg = settings or get_settings()
    try:
        return jwt.decode(token, cfg.jwt_secret_key, algorithms=[cfg.jwt_algorithm])
    except jwt.PyJWTError as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired authentication token",
        ) from exc


async def get_current_user(
    request: Request,
    credentials: HTTPAuthorizationCredentials = Depends(bearer_scheme),
) -> UserPublic:
    if not credentials or not credentials.credentials:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication required",
        )
    payload = decode_access_token(credentials.credentials, settings=request.app.state.settings)
    store = request.app.state.store
    jti = payload.get("jti", "")
    if jti and store.is_token_revoked(jti):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Token has been revoked. Please sign in again.",
        )
    user_row = store.get_user_by_id(payload["sub"])
    if not user_row or not user_row["is_active"]:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="User account not found or inactive",
        )
    return UserPublic(
        id=user_row["id"],
        restaurant_id=user_row["restaurant_id"],
        name=user_row["name"],
        email=user_row["email"],
        role=UserRole(user_row["role"]),
        is_active=bool(user_row["is_active"]),
        created_at=user_row["created_at"],
    )


def require_role(*roles: UserRole) -> Callable:
    async def _role_checker(user: UserPublic = Depends(get_current_user)) -> UserPublic:
        if user.role not in roles:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"Requires one of roles: {[r.value for r in roles]}",
            )
        return user

    return _role_checker


def verify_cv_ingest_token(request: Request) -> None:
    """Verify internal service token sent by the Computer Vision Engine."""
    settings = request.app.state.settings
    token = request.headers.get("X-CV-Token", "")
    if not token or not hmac.compare_digest(token, settings.cv_ingest_token):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid CV ingest token",
        )
