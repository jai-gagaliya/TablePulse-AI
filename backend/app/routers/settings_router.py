"""Restaurant settings routes (admin-controlled configuration, readable by staff)."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request, status

from ..auth import get_current_user, require_role
from ..models import RestaurantPublic, RestaurantSettingsUpdate, UserPublic, UserRole

router = APIRouter(prefix="/api/settings", tags=["Restaurant Settings"])


def _to_restaurant_public(row: dict) -> RestaurantPublic:
    return RestaurantPublic(
        id=row["id"],
        name=row["name"],
        zones=row["zones"],
        occupy_confirm_seconds=row["occupy_confirm_seconds"],
        vacate_confirm_seconds=row["vacate_confirm_seconds"],
        grace_period_seconds=row["grace_period_seconds"],
        auto_needs_cleaning=row["auto_needs_cleaning"],
        autonomous_layout_enabled=bool(row.get("autonomous_layout_enabled", True)),
        yolo_model=row.get("yolo_model", "yolov8s.pt"),
        demo_mode_active=row["demo_mode_active"],
        privacy_no_video_storage=True,
        privacy_no_facial_recognition=True,
    )


@router.get("/restaurant", response_model=RestaurantPublic)
async def get_restaurant_settings(
    request: Request,
    current_user: UserPublic = Depends(get_current_user),
) -> RestaurantPublic:
    row = request.app.state.store.get_restaurant(current_user.restaurant_id)
    if not row:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Restaurant not found")
    return _to_restaurant_public(row)


@router.patch("/restaurant", response_model=RestaurantPublic)
async def update_restaurant_settings(
    payload: RestaurantSettingsUpdate,
    request: Request,
    current_user: UserPublic = Depends(require_role(UserRole.ADMIN)),
) -> RestaurantPublic:
    updates = payload.model_dump(exclude_none=True, exclude={"privacy_retention_seconds"})
    updated = request.app.state.store.update_restaurant(current_user.restaurant_id, updates)
    cv_runner = getattr(request.app.state, "cv_runner", None)
    if cv_runner:
        for cam in request.app.state.store.list_cameras(current_user.restaurant_id):
            cv_runner.refresh_camera_rois(current_user.restaurant_id, cam["id"])
    return _to_restaurant_public(updated)
