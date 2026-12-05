"""Real-time notification retrieval and read-state management."""

from __future__ import annotations

from typing import List

from fastapi import APIRouter, Depends, Request

from ..auth import get_current_user
from ..models import NotificationPublic, UserPublic
from ..services.state_manager import to_notification_public

router = APIRouter(prefix="/api/notifications", tags=["Notifications"])


@router.get("", response_model=List[NotificationPublic])
async def list_notifications(
    request: Request,
    limit: int = 50,
    current_user: UserPublic = Depends(get_current_user),
) -> List[NotificationPublic]:
    rows = request.app.state.store.list_notifications(current_user.restaurant_id, limit=min(200, max(1, limit)))
    return [to_notification_public(r) for r in rows]


@router.post("/mark-read")
async def mark_all_notifications_read(
    request: Request,
    current_user: UserPublic = Depends(get_current_user),
) -> dict:
    request.app.state.store.mark_notification_read(current_user.restaurant_id, None)
    return {"status": "ok"}


@router.post("/{notification_id}/read")
async def mark_single_notification_read(
    notification_id: str,
    request: Request,
    current_user: UserPublic = Depends(get_current_user),
) -> dict:
    request.app.state.store.mark_notification_read(current_user.restaurant_id, notification_id)
    return {"status": "ok"}
