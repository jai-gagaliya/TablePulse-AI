"""Camera management, connectivity testing, snapshot capture, and CV worker control."""

from __future__ import annotations

import sys
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import List

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status

ROOT_DIR = Path(__file__).resolve().parents[3]
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from cv_engine.stream_manager import probe_camera_stream

from ..auth import get_current_user, require_role
from ..models import (
    CameraConnectivityResult,
    CameraCreate,
    CameraPublic,
    CameraStatus,
    CameraUpdate,
    StatusSource,
    UserPublic,
    UserRole,
)
from ..services.camera_security import validate_camera_stream_url
from ..services.crypto import mask_stream_url

router = APIRouter(prefix="/api/cameras", tags=["Cameras"])


def _to_camera_public(row: dict, request: Request, table_counts: dict[str, int]) -> CameraPublic:
    vault = request.app.state.vault
    cv_runner = getattr(request.app.state, "cv_runner", None)
    try:
        decrypted = vault.decrypt(row["encrypted_stream_url"])
        masked = mask_stream_url(decrypted)
    except Exception:
        masked = "rtsp://***:***@configured-stream"

    return CameraPublic(
        id=row["id"],
        restaurant_id=row["restaurant_id"],
        name=row["name"],
        zone=row["zone"],
        source_type=row["source_type"],
        masked_stream_url=masked,
        status=CameraStatus(row["status"]),
        is_active=bool(row["is_active"]),
        fps_target=float(row.get("fps_target", 4.0)),
        last_frame_at=row.get("last_frame_at"),
        last_error=row.get("last_error"),
        assigned_table_count=table_counts.get(row["id"], 0),
        cv_running=cv_runner.is_camera_running(row["id"]) if cv_runner else False,
        created_at=row["created_at"],
    )


def _table_counts_by_camera(request: Request, restaurant_id: str) -> dict[str, int]:
    counts: dict[str, int] = {}
    for t in request.app.state.store.list_tables(restaurant_id):
        cid = t.get("camera_id")
        if cid:
            counts[cid] = counts.get(cid, 0) + 1
    return counts


@router.get("", response_model=List[CameraPublic])
async def list_cameras(
    request: Request,
    current_user: UserPublic = Depends(get_current_user),
) -> List[CameraPublic]:
    rows = request.app.state.store.list_cameras(current_user.restaurant_id)
    counts = _table_counts_by_camera(request, current_user.restaurant_id)
    return [_to_camera_public(r, request, counts) for r in rows]


@router.post("", response_model=CameraPublic, status_code=status.HTTP_201_CREATED)
async def create_camera(
    payload: CameraCreate,
    request: Request,
    current_user: UserPublic = Depends(require_role(UserRole.ADMIN)),
) -> CameraPublic:
    safe_url = validate_camera_stream_url(
        payload.source_type.value,
        payload.stream_url,
        app_env=request.app.state.settings.app_env,
    )
    encrypted = request.app.state.vault.encrypt(safe_url)
    now = datetime.now(timezone.utc).isoformat()
    initial_status = CameraStatus.DEMO.value if payload.source_type.value == "demo" else CameraStatus.DISCONNECTED.value
    row = request.app.state.store.create_camera(
        {
            "id": f"cam_{uuid.uuid4().hex[:8]}",
            "restaurant_id": current_user.restaurant_id,
            "name": payload.name,
            "zone": payload.zone,
            "source_type": payload.source_type.value,
            "encrypted_stream_url": encrypted,
            "status": initial_status,
            "is_active": True,
            "fps_target": payload.fps_target,
            "last_frame_at": None,
            "last_error": None,
            "created_at": now,
        }
    )
    counts = _table_counts_by_camera(request, current_user.restaurant_id)
    return _to_camera_public(row, request, counts)


@router.patch("/{camera_id}", response_model=CameraPublic)
async def update_camera(
    camera_id: str,
    payload: CameraUpdate,
    request: Request,
    current_user: UserPublic = Depends(require_role(UserRole.ADMIN)),
) -> CameraPublic:
    prev = request.app.state.store.get_camera(current_user.restaurant_id, camera_id)
    if not prev:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Camera not found")
    effective_source = payload.source_type.value if payload.source_type is not None else prev["source_type"]
    updates = {}
    if payload.name is not None:
        updates["name"] = payload.name
    if payload.zone is not None:
        updates["zone"] = payload.zone
    if payload.source_type is not None:
        updates["source_type"] = payload.source_type.value
    if payload.stream_url is not None:
        safe_url = validate_camera_stream_url(
            effective_source,
            payload.stream_url,
            app_env=request.app.state.settings.app_env,
        )
        updates["encrypted_stream_url"] = request.app.state.vault.encrypt(safe_url)
    if payload.fps_target is not None:
        updates["fps_target"] = payload.fps_target
    if payload.is_active is not None:
        updates["is_active"] = payload.is_active

    row = request.app.state.store.update_camera(current_user.restaurant_id, camera_id, updates)
    if not row:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Camera not found")
    counts = _table_counts_by_camera(request, current_user.restaurant_id)
    return _to_camera_public(row, request, counts)


@router.delete("/{camera_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_camera(
    camera_id: str,
    request: Request,
    current_user: UserPublic = Depends(require_role(UserRole.ADMIN)),
) -> None:
    cam = request.app.state.store.get_camera(current_user.restaurant_id, camera_id)
    if not cam:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Camera not found")
    cv_runner = getattr(request.app.state, "cv_runner", None)
    if cv_runner:
        cv_runner.stop_camera(camera_id)
    deleted = request.app.state.store.delete_camera(current_user.restaurant_id, camera_id)
    if not deleted:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Camera not found")


@router.post("/{camera_id}/test", response_model=CameraConnectivityResult)
async def test_camera_connectivity(
    camera_id: str,
    request: Request,
    current_user: UserPublic = Depends(require_role(UserRole.ADMIN)),
) -> CameraConnectivityResult:
    cam = request.app.state.store.get_camera(current_user.restaurant_id, camera_id)
    if not cam:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Camera not found")

    if cam["source_type"] == "demo":
        return CameraConnectivityResult(
            camera_id=camera_id,
            connected=False,
            status=CameraStatus.DEMO,
            message="Simulated demo camera. Connect a real RTSP stream or video file for live CV.",
        )

    stream_url = validate_camera_stream_url(
        cam["source_type"],
        request.app.state.vault.decrypt(cam["encrypted_stream_url"]),
        app_env=request.app.state.settings.app_env,
    )
    probe = probe_camera_stream(stream_url)
    new_status = CameraStatus.CONNECTED if probe.connected else CameraStatus.DISCONNECTED
    request.app.state.state_manager.update_camera_health(
        restaurant_id=current_user.restaurant_id,
        camera_id=camera_id,
        new_status=new_status,
        message=None if probe.connected else probe.message,
        source=StatusSource.SYSTEM,
    )
    return CameraConnectivityResult(
        camera_id=camera_id,
        connected=probe.connected,
        status=new_status,
        message=probe.message,
        resolution=f"{probe.width}x{probe.height}" if probe.width and probe.height else None,
        fps=round(probe.fps, 2) if probe.fps else None,
    )


@router.get("/{camera_id}/snapshot")
async def get_camera_snapshot(
    camera_id: str,
    request: Request,
    current_user: UserPublic = Depends(require_role(UserRole.ADMIN)),
) -> Response:
    cam = request.app.state.store.get_camera(current_user.restaurant_id, camera_id)
    if not cam:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Camera not found")

    cv_runner = request.app.state.cv_runner
    jpeg_bytes = cv_runner.get_snapshot_jpeg(current_user.restaurant_id, camera_id)
    if not jpeg_bytes:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Unable to capture frame from camera stream. Verify camera connectivity.",
        )
    return Response(
        content=jpeg_bytes,
        media_type="image/jpeg",
        headers={"Cache-Control": "no-store, max-age=0"},
    )


@router.post("/{camera_id}/start-cv", response_model=CameraPublic)
async def start_camera_cv(
    camera_id: str,
    request: Request,
    current_user: UserPublic = Depends(require_role(UserRole.ADMIN)),
) -> CameraPublic:
    cam = request.app.state.store.get_camera(current_user.restaurant_id, camera_id)
    if not cam:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Camera not found")
    if cam["source_type"] == "demo":
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Cannot start real CV worker on a DEMO pseudo-camera.",
        )
    started = request.app.state.cv_runner.start_camera(current_user.restaurant_id, camera_id)
    if not started:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Unable to start CV worker")
    updated = request.app.state.store.get_camera(current_user.restaurant_id, camera_id)
    counts = _table_counts_by_camera(request, current_user.restaurant_id)
    return _to_camera_public(updated, request, counts)


@router.post("/{camera_id}/stop-cv", response_model=CameraPublic)
async def stop_camera_cv(
    camera_id: str,
    request: Request,
    current_user: UserPublic = Depends(require_role(UserRole.ADMIN)),
) -> CameraPublic:
    cam = request.app.state.store.get_camera(current_user.restaurant_id, camera_id)
    if not cam:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Camera not found")
    request.app.state.cv_runner.stop_camera(camera_id)
    counts = _table_counts_by_camera(request, current_user.restaurant_id)
    return _to_camera_public(cam, request, counts)
