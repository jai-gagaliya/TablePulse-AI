"""Authentication, initial restaurant setup, and user management routes."""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import List

from fastapi import APIRouter, Depends, HTTPException, Request, status

from ..auth import (
    DUMMY_PASSWORD_HASH,
    bearer_scheme,
    create_access_token,
    decode_access_token,
    get_current_user,
    hash_password,
    login_rate_limiter,
    require_role,
    verify_password,
)
from ..models import (
    BootstrapStatusResponse,
    CreateUserRequest,
    LoginRequest,
    SetupRequest,
    TokenResponse,
    UserPublic,
    UserRole,
)

router = APIRouter(prefix="/api/auth", tags=["Authentication"])


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _to_user_public(row: dict) -> UserPublic:
    return UserPublic(
        id=row["id"],
        restaurant_id=row["restaurant_id"],
        name=row["name"],
        email=row["email"],
        role=UserRole(row["role"]),
        is_active=bool(row["is_active"]),
        created_at=row["created_at"],
    )


@router.get("/bootstrap-status", response_model=BootstrapStatusResponse)
async def bootstrap_status(request: Request) -> BootstrapStatusResponse:
    store = request.app.state.store
    initialized = store.count_users() > 0
    restaurant = store.get_default_restaurant()
    return BootstrapStatusResponse(
        initialized=initialized,
        restaurant_name=restaurant["name"] if restaurant else None,
        demo_mode_active=bool(restaurant["demo_mode_active"]) if restaurant else False,
    )


@router.post("/setup", response_model=TokenResponse, status_code=status.HTTP_201_CREATED)
async def initial_setup(payload: SetupRequest, request: Request) -> TokenResponse:
    """Create the initial restaurant tenant and first administrator (only allowed when 0 users exist)."""
    store = request.app.state.store
    if store.count_users() > 0:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="System already initialized. Please sign in with an existing account.",
        )

    now = _utc_now()
    restaurant = store.get_default_restaurant()
    if not restaurant:
        restaurant = store.create_restaurant(
            {
                "id": f"rest_{uuid.uuid4().hex[:10]}",
                "name": payload.restaurant_name,
                "zones": ["Main Dining", "Window Booths", "Patio", "Bar Lounge"],
                "occupy_confirm_seconds": request.app.state.settings.cv_occupy_confirm_seconds,
                "vacate_confirm_seconds": request.app.state.settings.cv_vacate_confirm_seconds,
                "grace_period_seconds": request.app.state.settings.cv_grace_period_seconds,
                "auto_needs_cleaning": True,
                "yolo_model": request.app.state.settings.cv_yolo_model,
                "demo_mode_active": False,
                "created_at": now,
            }
        )

    admin_row = store.create_user(
        {
            "id": f"usr_{uuid.uuid4().hex[:10]}",
            "restaurant_id": restaurant["id"],
            "name": payload.admin_name,
            "email": payload.admin_email,
            "password_hash": hash_password(payload.admin_password),
            "role": UserRole.ADMIN.value,
            "is_active": True,
            "created_at": now,
        }
    )

    if payload.receptionist_email and payload.receptionist_password:
        store.create_user(
            {
                "id": f"usr_{uuid.uuid4().hex[:10]}",
                "restaurant_id": restaurant["id"],
                "name": payload.receptionist_name or "Front Desk Host",
                "email": payload.receptionist_email,
                "password_hash": hash_password(payload.receptionist_password),
                "role": UserRole.RECEPTIONIST.value,
                "is_active": True,
                "created_at": now,
            }
        )

    user_pub = _to_user_public(admin_row)
    return TokenResponse(
        access_token=create_access_token(user_pub, settings=request.app.state.settings),
        user=user_pub,
    )


@router.post("/login", response_model=TokenResponse)
async def login(payload: LoginRequest, request: Request) -> TokenResponse:
    client_ip = request.client.host if request.client else "unknown"
    limiter = getattr(request.app.state, "login_rate_limiter", login_rate_limiter)
    limiter.check_allowed(client_ip, payload.email)

    store = request.app.state.store
    user_row = store.get_user_by_email(payload.email)
    valid_pw = (
        verify_password(payload.password, user_row["password_hash"])
        if user_row
        else verify_password(payload.password, DUMMY_PASSWORD_HASH) and False
    )
    if not user_row or not valid_pw:
        limiter.record_failure(client_ip, payload.email)
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid email or password",
        )
    if not user_row["is_active"]:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Account is deactivated",
        )
    limiter.record_success(client_ip, payload.email)
    user_pub = _to_user_public(user_row)
    return TokenResponse(
        access_token=create_access_token(user_pub, settings=request.app.state.settings),
        user=user_pub,
    )


@router.post("/logout")
async def logout(
    request: Request,
    current_user: UserPublic = Depends(get_current_user),
) -> dict:
    """Revoke the active JWT token immediately across REST and WebSocket endpoints."""
    auth_header = request.headers.get("Authorization", "")
    if auth_header.lower().startswith("bearer "):
        token = auth_header.split(" ", 1)[1].strip()
        payload = decode_access_token(token, settings=request.app.state.settings)
        jti = payload.get("jti")
        exp = payload.get("exp")
        if jti:
            exp_iso = (
                datetime.fromtimestamp(int(exp), tz=timezone.utc).isoformat()
                if exp
                else _utc_now()
            )
            request.app.state.store.revoke_token(jti, exp_iso)
    return {"status": "logged_out", "user_id": current_user.id}


@router.get("/me", response_model=UserPublic)
async def get_me(current_user: UserPublic = Depends(get_current_user)) -> UserPublic:
    return current_user


@router.get("/users", response_model=List[UserPublic])
async def list_staff(
    request: Request,
    current_user: UserPublic = Depends(require_role(UserRole.ADMIN)),
) -> List[UserPublic]:
    rows = request.app.state.store.list_users(current_user.restaurant_id)
    return [_to_user_public(r) for r in rows]


@router.post("/users", response_model=UserPublic, status_code=status.HTTP_201_CREATED)
async def create_staff_user(
    payload: CreateUserRequest,
    request: Request,
    current_user: UserPublic = Depends(require_role(UserRole.ADMIN)),
) -> UserPublic:
    store = request.app.state.store
    if store.get_user_by_email(payload.email):
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Email already registered")
    row = store.create_user(
        {
            "id": f"usr_{uuid.uuid4().hex[:10]}",
            "restaurant_id": current_user.restaurant_id,
            "name": payload.name,
            "email": payload.email,
            "password_hash": hash_password(payload.password),
            "role": payload.role.value,
            "is_active": True,
            "created_at": _utc_now(),
        }
    )
    return _to_user_public(row)
