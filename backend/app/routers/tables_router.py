"""Table CRUD, manual override controls, and live overview KPI endpoints."""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import List

from fastapi import APIRouter, Depends, HTTPException, Request, status

from ..auth import get_current_user, require_role
from ..models import (
    OverviewMetrics,
    StatusSource,
    TableCreate,
    TablePublic,
    TableStatus,
    TableStatusOverrideRequest,
    TableUpdate,
    UserPublic,
    UserRole,
)
from ..services.state_manager import to_table_public

router = APIRouter(tags=["Tables & Overview"])


@router.get("/api/dashboard/overview", response_model=OverviewMetrics)
async def get_overview(
    request: Request,
    current_user: UserPublic = Depends(get_current_user),
) -> OverviewMetrics:
    cv_runner = getattr(request.app.state, "cv_runner", None)
    cv_count = cv_runner.active_camera_count() if cv_runner else 0
    return request.app.state.state_manager.build_overview(current_user.restaurant_id, cv_active_cameras=cv_count)


@router.get("/api/tables", response_model=List[TablePublic])
async def list_tables(
    request: Request,
    current_user: UserPublic = Depends(get_current_user),
) -> List[TablePublic]:
    rows = request.app.state.store.list_tables(current_user.restaurant_id)
    return [to_table_public(r) for r in rows]


@router.get("/api/tables/layout-events")
async def list_layout_events(
    request: Request,
    current_user: UserPublic = Depends(get_current_user),
):
    """Return recent autonomous layout change events (joined, separated, relocated, discovered)."""
    layout_types = {"TABLE_JOINED", "TABLE_SEPARATED", "TABLE_MOVED", "TABLE_DISCOVERED", "TABLE_REMOVED"}
    all_events = request.app.state.store.list_events(current_user.restaurant_id, limit=100)
    return [ev for ev in all_events if ev.get("event_type") in layout_types]


@router.post("/api/tables", response_model=TablePublic, status_code=status.HTTP_201_CREATED)
async def create_table(
    payload: TableCreate,
    request: Request,
    current_user: UserPublic = Depends(require_role(UserRole.ADMIN)),
) -> TablePublic:
    store = request.app.state.store
    normalized_num = payload.table_number.strip()
    if not normalized_num:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Table number cannot be empty or whitespace",
        )
    if any(t["table_number"].strip().lower() == normalized_num.lower() for t in store.list_tables(current_user.restaurant_id)):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Table '{normalized_num}' already exists in this restaurant",
        )
    if payload.camera_id:
        cam = store.get_camera(current_user.restaurant_id, payload.camera_id)
        if not cam:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Assigned camera not found")
    now_iso = datetime.now(timezone.utc).isoformat()
    row = store.create_table(
        {
            "id": f"tbl_{uuid.uuid4().hex[:8]}",
            "restaurant_id": current_user.restaurant_id,
            "table_number": normalized_num,
            "capacity": payload.capacity,
            "zone": payload.zone,
            "floor_x": payload.floor_x,
            "floor_y": payload.floor_y,
            "floor_w": payload.floor_w,
            "floor_h": payload.floor_h,
            "camera_id": payload.camera_id,
            "occupancy_region": [p.model_dump() for p in payload.occupancy_region]
            if payload.occupancy_region
            else None,
            "status": TableStatus.AVAILABLE.value,
            "status_source": StatusSource.SYSTEM.value,
            "occupied_since": None,
            "detected_people_count": 0,
            "last_status_update": now_iso,
            "notes": "",
        }
    )
    pub = to_table_public(row)
    cv_runner = getattr(request.app.state, "cv_runner", None)
    if cv_runner and pub.camera_id:
        cv_runner.refresh_camera_rois(current_user.restaurant_id, pub.camera_id)
    await request.app.state.ws_manager.broadcast(current_user.restaurant_id, "table_created", pub.model_dump())
    return pub


@router.patch("/api/tables/{table_id}", response_model=TablePublic)
async def update_table(
    table_id: str,
    payload: TableUpdate,
    request: Request,
    current_user: UserPublic = Depends(require_role(UserRole.ADMIN)),
) -> TablePublic:
    store = request.app.state.store
    prev = store.get_table(current_user.restaurant_id, table_id)
    if not prev:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Table not found")
    updates = payload.model_dump(exclude_none=True)
    if "camera_id" in payload.model_fields_set and payload.camera_id is None:
        updates["camera_id"] = None
    if "table_number" in updates and updates["table_number"] is not None:
        normalized_num = updates["table_number"].strip()
        if not normalized_num:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="Table number cannot be empty or whitespace",
            )
        if any(
            t["id"] != table_id and t["table_number"].strip().lower() == normalized_num.lower()
            for t in store.list_tables(current_user.restaurant_id)
        ):
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"Table '{normalized_num}' already exists in this restaurant",
            )
        updates["table_number"] = normalized_num
    if "camera_id" in updates and updates["camera_id"]:
        cam = store.get_camera(current_user.restaurant_id, updates["camera_id"])
        if not cam:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Assigned camera not found")
    if "occupancy_region" in updates and payload.occupancy_region is not None:
        updates["occupancy_region"] = [p.model_dump() for p in payload.occupancy_region]
    row = store.update_table(current_user.restaurant_id, table_id, updates)
    if not row:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Table not found")
    pub = to_table_public(row)
    cv_runner = getattr(request.app.state, "cv_runner", None)
    if cv_runner:
        if prev and prev.get("camera_id") and prev.get("camera_id") != pub.camera_id:
            cv_runner.refresh_camera_rois(current_user.restaurant_id, prev["camera_id"])
        if pub.camera_id:
            cv_runner.refresh_camera_rois(current_user.restaurant_id, pub.camera_id)
    await request.app.state.ws_manager.broadcast(current_user.restaurant_id, "table_updated", pub.model_dump())
    return pub


@router.delete("/api/tables/{table_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_table(
    table_id: str,
    request: Request,
    current_user: UserPublic = Depends(require_role(UserRole.ADMIN)),
) -> None:
    store = request.app.state.store
    existing = store.get_table(current_user.restaurant_id, table_id)
    if not existing:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Table not found")
    if existing.get("status") == TableStatus.OCCUPIED.value:
        now_dt = datetime.now(timezone.utc)
        started_str = existing.get("occupied_since")
        dur_sec = 0
        if started_str:
            try:
                started_dt = datetime.fromisoformat(started_str)
                if started_dt.tzinfo is None:
                    started_dt = started_dt.replace(tzinfo=timezone.utc)
                dur_sec = max(0, int((now_dt - started_dt).total_seconds()))
            except Exception:
                dur_sec = 0
        store.close_active_occupancy_session(
            current_user.restaurant_id, table_id, now_dt.isoformat(), dur_sec
        )
    deleted = store.delete_table(current_user.restaurant_id, table_id)
    if not deleted:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Table not found")
    cv_runner = getattr(request.app.state, "cv_runner", None)
    if cv_runner and existing.get("camera_id"):
        cv_runner.refresh_camera_rois(current_user.restaurant_id, existing["camera_id"])
    await request.app.state.ws_manager.broadcast(current_user.restaurant_id, "table_deleted", {"id": table_id})
    overview = request.app.state.state_manager.build_overview(current_user.restaurant_id)
    await request.app.state.ws_manager.broadcast(current_user.restaurant_id, "overview_updated", overview.model_dump())


@router.post("/api/tables/{table_id}/status", response_model=TablePublic)
async def manual_override_table_status(
    table_id: str,
    payload: TableStatusOverrideRequest,
    request: Request,
    current_user: UserPublic = Depends(require_role(UserRole.ADMIN, UserRole.RECEPTIONIST)),
) -> TablePublic:
    """Manual status override (e.g., mark cleaning done, set reserved, or correct AI)."""
    updated = request.app.state.state_manager.transition_table_status(
        restaurant_id=current_user.restaurant_id,
        table_id=table_id,
        new_status=payload.status,
        source=StatusSource.MANUAL,
        detected_people_count=payload.detected_people_count,
        notes=payload.notes,
        actor=f"{current_user.role.value}:{current_user.email}",
    )
    if not updated:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Table not found")
    return updated
