"""Admin-only routes for the isolated Video Testing Module (MP4, AVI, MOV, MKV)."""

from __future__ import annotations

from typing import List, Optional

from fastapi import APIRouter, Depends, File, HTTPException, Request, Response, UploadFile, status
from pydantic import BaseModel, Field

from ..auth import require_role
from ..models import UserPublic, UserRole

router = APIRouter(prefix="/api/video-test", tags=["Video Testing"])


class VideoRegionItem(BaseModel):
    table_id: str
    table_number: str
    polygon: List[dict] = Field(min_length=3)


class VideoRegionsUpdate(BaseModel):
    regions: List[VideoRegionItem]


class VideoSessionStartRequest(BaseModel):
    video_id: str
    regions: Optional[List[VideoRegionItem]] = None
    model_name: str = Field(default="yolov8n.pt", pattern="^yolov8[nsm]\\.pt$")
    confidence_threshold: float = Field(default=0.40, ge=0.1, le=0.95)
    occupy_confirm_seconds: float = Field(default=2.0, ge=0.5, le=30.0)
    vacate_confirm_seconds: float = Field(default=4.0, ge=0.5, le=60.0)
    grace_period_seconds: float = Field(default=2.0, ge=0.0, le=30.0)
    sensitivity: str = Field(default="balanced", pattern="^(strict|balanced|high)$")
    playback_speed: float = Field(default=1.0, ge=0.25, le=4.0)
    autonomous_layout: bool = False
    enable_contour_supplement: bool = False


@router.get("/videos")
async def list_test_videos(
    request: Request,
    current_user: UserPublic = Depends(require_role(UserRole.ADMIN)),
) -> list:
    return request.app.state.video_testing.list_videos(restaurant_id=current_user.restaurant_id)


@router.post("/videos", status_code=status.HTTP_201_CREATED)
async def upload_test_video(
    request: Request,
    file: UploadFile = File(...),
    current_user: UserPublic = Depends(require_role(UserRole.ADMIN)),
) -> dict:
    max_bytes = 150 * 1024 * 1024
    chunks: list[bytes] = []
    total = 0
    while True:
        chunk = await file.read(1024 * 1024)
        if not chunk:
            break
        total += len(chunk)
        if total > max_bytes:
            raise HTTPException(status_code=413, detail="Test video exceeds 150 MB upload limit")
        chunks.append(chunk)
    content = b"".join(chunks)
    try:
        return request.app.state.video_testing.save_uploaded_video(
            file.filename or "upload.mp4",
            content,
            restaurant_id=current_user.restaurant_id,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.delete("/videos/{video_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_test_video(
    video_id: str,
    request: Request,
    current_user: UserPublic = Depends(require_role(UserRole.ADMIN)),
) -> None:
    if not request.app.state.video_testing.delete_video(video_id, restaurant_id=current_user.restaurant_id):
        raise HTTPException(status_code=404, detail="Test video not found")


@router.get("/videos/{video_id}/frame")
async def get_video_preview_frame(
    video_id: str,
    request: Request,
    frame_index: int = 0,
    current_user: UserPublic = Depends(require_role(UserRole.ADMIN)),
) -> Response:
    jpg = request.app.state.video_testing.get_frame_jpeg(
        video_id, frame_index=frame_index, restaurant_id=current_user.restaurant_id
    )
    if not jpg:
        raise HTTPException(status_code=404, detail="Unable to read frame from video")
    return Response(content=jpg, media_type="image/jpeg", headers={"Cache-Control": "no-store"})


@router.put("/videos/{video_id}/regions")
async def save_video_regions(
    video_id: str,
    payload: VideoRegionsUpdate,
    request: Request,
    current_user: UserPublic = Depends(require_role(UserRole.ADMIN)),
) -> dict:
    try:
        saved = request.app.state.video_testing.set_video_regions(
            video_id,
            [r.model_dump() for r in payload.regions],
            restaurant_id=current_user.restaurant_id,
        )
        return {"video_id": video_id, "regions": saved}
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="Test video not found") from exc


@router.post("/sessions/start")
async def start_video_test_session(
    payload: VideoSessionStartRequest,
    request: Request,
    current_user: UserPublic = Depends(require_role(UserRole.ADMIN)),
) -> dict:
    try:
        return request.app.state.video_testing.start_session(
            restaurant_id=current_user.restaurant_id,
            video_id=payload.video_id,
            regions=[r.model_dump() for r in payload.regions] if payload.regions is not None else None,
            model_name=payload.model_name,
            confidence_threshold=payload.confidence_threshold,
            occupy_confirm_seconds=payload.occupy_confirm_seconds,
            vacate_confirm_seconds=payload.vacate_confirm_seconds,
            grace_period_seconds=payload.grace_period_seconds,
            sensitivity=payload.sensitivity,
            playback_speed=payload.playback_speed,
            autonomous_layout=payload.autonomous_layout,
            enable_contour_supplement=payload.enable_contour_supplement,
        )
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="Test video not found") from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/sessions/{session_id}/stop")
async def stop_video_test_session(
    session_id: str,
    request: Request,
    current_user: UserPublic = Depends(require_role(UserRole.ADMIN)),
) -> dict:
    snap = request.app.state.video_testing.stop_session(session_id, restaurant_id=current_user.restaurant_id)
    if not snap:
        raise HTTPException(status_code=404, detail="Video test session not found")
    return snap


@router.get("/sessions/{session_id}")
async def get_video_test_session(
    session_id: str,
    request: Request,
    current_user: UserPublic = Depends(require_role(UserRole.ADMIN)),
) -> dict:
    snap = request.app.state.video_testing.get_session_snapshot(session_id, restaurant_id=current_user.restaurant_id)
    if not snap:
        raise HTTPException(status_code=404, detail="Video test session not found")
    return snap


@router.get("/sessions/{session_id}/annotated")
async def get_annotated_frame(
    session_id: str,
    request: Request,
    current_user: UserPublic = Depends(require_role(UserRole.ADMIN)),
) -> Response:
    jpg = request.app.state.video_testing.get_annotated_jpeg(session_id, restaurant_id=current_user.restaurant_id)
    if not jpg:
        raise HTTPException(status_code=404, detail="No annotated frame available yet")
    return Response(content=jpg, media_type="image/jpeg", headers={"Cache-Control": "no-store"})


@router.get("/sessions/{session_id}/original")
async def get_original_frame(
    session_id: str,
    request: Request,
    current_user: UserPublic = Depends(require_role(UserRole.ADMIN)),
) -> Response:
    jpg = request.app.state.video_testing.get_original_jpeg(session_id, restaurant_id=current_user.restaurant_id)
    if not jpg:
        raise HTTPException(status_code=404, detail="No original frame available yet")
    return Response(content=jpg, media_type="image/jpeg", headers={"Cache-Control": "no-store"})
