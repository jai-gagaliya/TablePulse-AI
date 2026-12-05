"""Data-driven operational analytics routes (Admin access)."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query, Request

from ..auth import require_role
from ..models import AnalyticsResponse, UserPublic, UserRole
from ..services.analytics_svc import compute_analytics

router = APIRouter(prefix="/api/analytics", tags=["Analytics"])


@router.get("", response_model=AnalyticsResponse)
async def get_analytics(
    request: Request,
    period: str = Query(default="daily", pattern="^(daily|weekly|monthly)$"),
    current_user: UserPublic = Depends(require_role(UserRole.ADMIN)),
) -> AnalyticsResponse:
    return compute_analytics(request.app.state.store, current_user.restaurant_id, period=period)
