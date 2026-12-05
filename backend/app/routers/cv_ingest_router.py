"""Internal Computer Vision Engine ingestion and configuration endpoints."""

from __future__ import annotations

from typing import Any, Dict, List

from fastapi import APIRouter, Depends, HTTPException, Request, status

from ..auth import verify_cv_ingest_token
from ..models import CVBatchUpdateRequest, CVCameraHealthRequest, CVLayoutUpdateRequest, StatusSource
from ..services.camera_security import validate_camera_stream_url

router = APIRouter(prefix="/api/cv", tags=["CV Ingest"], dependencies=[Depends(verify_cv_ingest_token)])


@router.get("/camera-config/{camera_id}")
async def get_cv_camera_config(camera_id: str, request: Request) -> Dict[str, Any]:
    """Return decrypted stream URL (internal CV worker only) + assigned table ROIs + confirmation timings."""
    store = request.app.state.store
    cam = store.get_camera_by_id(camera_id)
    if not cam:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Camera not found")
    restaurant = store.get_restaurant(cam["restaurant_id"])
    if not restaurant:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Restaurant not found")

    tables = [
        {
            "id": t["id"],
            "table_number": t["table_number"],
            "capacity": t["capacity"],
            "occupancy_region": t["occupancy_region"],
        }
        for t in store.list_tables(restaurant["id"])
        if t.get("camera_id") == camera_id and t.get("occupancy_region")
    ]
    try:
        stream_url = request.app.state.vault.decrypt(cam["encrypted_stream_url"])
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Unable to decrypt configured camera stream credentials",
        ) from exc
    validate_camera_stream_url(
        cam["source_type"], stream_url, app_env=request.app.state.settings.app_env
    )
    return {
        "camera_id": cam["id"],
        "restaurant_id": restaurant["id"],
        "source_type": cam["source_type"],
        "stream_url": stream_url,
        "fps_target": cam["fps_target"],
        "yolo_model": restaurant.get("yolo_model", request.app.state.settings.cv_yolo_model),
        "occupy_confirm_seconds": restaurant["occupy_confirm_seconds"],
        "vacate_confirm_seconds": restaurant["vacate_confirm_seconds"],
        "grace_period_seconds": restaurant["grace_period_seconds"],
        "tables": tables,
    }


@router.post("/update")
async def ingest_cv_update(payload: CVBatchUpdateRequest, request: Request) -> Dict[str, Any]:
    """Receive table occupancy state updates computed by the Computer Vision Engine."""
    store = request.app.state.store
    cam = store.get_camera_by_id(payload.camera_id)
    if not cam:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Camera not found")
    restaurant_id = cam["restaurant_id"]

    updated = request.app.state.state_manager.apply_cv_batch(
        restaurant_id=restaurant_id,
        camera_id=payload.camera_id,
        detections=[d.model_dump() for d in payload.tables],
        person_boxes=payload.person_boxes,
        timestamp=payload.timestamp,
    )
    return {"status": "ok", "updated_tables": [t.id for t in updated]}


@router.post("/camera-health")
async def ingest_camera_health(payload: CVCameraHealthRequest, request: Request) -> Dict[str, Any]:
    store = request.app.state.store
    cam = store.get_camera_by_id(payload.camera_id)
    if not cam:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Camera not found")
    updated = request.app.state.state_manager.update_camera_health(
        restaurant_id=cam["restaurant_id"],
        camera_id=payload.camera_id,
        new_status=payload.status,
        message=payload.message,
        source=StatusSource.AI_CV,
    )
    if not updated:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Camera not found")
    return {"status": "ok", "camera_status": updated["status"]}


@router.post("/layout-update")
async def ingest_cv_layout_update(payload: CVLayoutUpdateRequest, request: Request) -> Dict[str, Any]:
    """Receive autonomous physical/logical table layout updates from CV engine."""
    store = request.app.state.store
    cam = store.get_camera_by_id(payload.camera_id)
    if not cam:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Camera not found")
    restaurant_id = cam["restaurant_id"]

    tables_dict = [t.model_dump() for t in payload.logical_tables]
    reconciled = request.app.state.state_manager.apply_layout_update(
        restaurant_id=restaurant_id,
        camera_id=payload.camera_id,
        logical_tables=tables_dict,
        events=payload.events,
        zone_default=cam.get("zone"),
    )
    return {"status": "ok", "logical_tables": [t.table_number for t in reconciled]}
