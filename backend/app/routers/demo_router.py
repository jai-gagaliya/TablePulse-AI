"""DEMO MODE API routes — clearly isolated from live computer vision."""

from __future__ import annotations

from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel

from ..auth import get_current_user, require_role
from ..models import UserPublic, UserRole

router = APIRouter(prefix="/api/demo", tags=["Demo Mode"])


class DemoTableAction(BaseModel):
    table_id: Optional[str] = None
    party_size: Optional[int] = None
    needs_cleaning: bool = True


class DemoCameraAction(BaseModel):
    camera_id: Optional[str] = None


@router.get("/status")
async def demo_status(
    request: Request,
    current_user: UserPublic = Depends(get_current_user),
) -> dict:
    rest = request.app.state.store.get_restaurant(current_user.restaurant_id)
    return {
        "demo_mode_active": bool(rest and rest.get("demo_mode_active")),
        "auto_cycle_running": request.app.state.demo_service.is_auto_running(current_user.restaurant_id),
    }


@router.post("/activate")
async def activate_demo(
    request: Request,
    seed_sample_data: bool = True,
    current_user: UserPublic = Depends(require_role(UserRole.ADMIN, UserRole.RECEPTIONIST)),
) -> dict:
    return request.app.state.demo_service.activate(current_user.restaurant_id, seed_sample_data=seed_sample_data)


@router.post("/deactivate")
async def deactivate_demo(
    request: Request,
    current_user: UserPublic = Depends(require_role(UserRole.ADMIN, UserRole.RECEPTIONIST)),
) -> dict:
    return request.app.state.demo_service.deactivate(current_user.restaurant_id)


@router.post("/auto-cycle/start")
async def start_auto_cycle(
    request: Request,
    interval_seconds: float = 8.0,
    current_user: UserPublic = Depends(require_role(UserRole.ADMIN, UserRole.RECEPTIONIST)),
) -> dict:
    rest = request.app.state.store.get_restaurant(current_user.restaurant_id)
    if not rest or not rest.get("demo_mode_active"):
        request.app.state.demo_service.activate(current_user.restaurant_id, seed_sample_data=True)
    request.app.state.demo_service.start_auto_cycle(
        current_user.restaurant_id, interval_seconds=max(3.0, min(60.0, interval_seconds))
    )
    return {"auto_cycle_running": True}


@router.post("/auto-cycle/stop")
async def stop_auto_cycle(
    request: Request,
    current_user: UserPublic = Depends(require_role(UserRole.ADMIN, UserRole.RECEPTIONIST)),
) -> dict:
    request.app.state.demo_service.stop_auto_cycle(current_user.restaurant_id)
    return {"auto_cycle_running": False}


def _pick_table_by_status(request: Request, restaurant_id: str, preferred_statuses: set[str], table_id: Optional[str]):
    tables = request.app.state.store.list_tables(restaurant_id)
    if table_id:
        return next((t for t in tables if t["id"] == table_id), None)
    return next((t for t in tables if t["status"] in preferred_statuses), tables[0] if tables else None)


@router.post("/simulate/occupy")
async def simulate_occupy(
    payload: DemoTableAction,
    request: Request,
    current_user: UserPublic = Depends(require_role(UserRole.ADMIN, UserRole.RECEPTIONIST)),
) -> dict:
    target = _pick_table_by_status(
        request, current_user.restaurant_id, {"AVAILABLE", "RESERVED"}, payload.table_id
    )
    if not target:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="No table available to simulate")
    res = request.app.state.demo_service.simulate_table_occupy(
        current_user.restaurant_id, target["id"], payload.party_size
    )
    return {"simulated": True, "mode": "DEMO", "table": res.model_dump() if res else None}


@router.post("/simulate/vacate")
async def simulate_vacate(
    payload: DemoTableAction,
    request: Request,
    current_user: UserPublic = Depends(require_role(UserRole.ADMIN, UserRole.RECEPTIONIST)),
) -> dict:
    target = _pick_table_by_status(request, current_user.restaurant_id, {"OCCUPIED"}, payload.table_id)
    if not target:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="No occupied table to simulate departure")
    res = request.app.state.demo_service.simulate_table_vacate(
        current_user.restaurant_id, target["id"], needs_cleaning=payload.needs_cleaning
    )
    return {"simulated": True, "mode": "DEMO", "table": res.model_dump() if res else None}


@router.post("/simulate/needs-cleaning")
async def simulate_cleaning(
    payload: DemoTableAction,
    request: Request,
    current_user: UserPublic = Depends(require_role(UserRole.ADMIN, UserRole.RECEPTIONIST)),
) -> dict:
    target = _pick_table_by_status(
        request, current_user.restaurant_id, {"OCCUPIED", "AVAILABLE"}, payload.table_id
    )
    if not target:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="No table found")
    res = request.app.state.demo_service.simulate_table_cleaning(current_user.restaurant_id, target["id"])
    return {"simulated": True, "mode": "DEMO", "table": res.model_dump() if res else None}


@router.post("/simulate/camera-disconnect")
async def simulate_camera_disconnect(
    payload: DemoCameraAction,
    request: Request,
    current_user: UserPublic = Depends(require_role(UserRole.ADMIN, UserRole.RECEPTIONIST)),
) -> dict:
    cam = request.app.state.demo_service.simulate_camera_disconnect(current_user.restaurant_id, payload.camera_id)
    if not cam:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="No camera available to simulate disconnect")
    return {"simulated": True, "mode": "DEMO", "camera_id": cam["id"], "status": cam["status"]}


@router.post("/simulate/camera-reconnect")
async def simulate_camera_reconnect(
    payload: DemoCameraAction,
    request: Request,
    current_user: UserPublic = Depends(require_role(UserRole.ADMIN, UserRole.RECEPTIONIST)),
) -> dict:
    cam = request.app.state.demo_service.simulate_camera_reconnect(current_user.restaurant_id, payload.camera_id)
    if not cam:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="No camera available to reconnect")
    return {"simulated": True, "mode": "DEMO", "camera_id": cam["id"], "status": cam["status"]}
