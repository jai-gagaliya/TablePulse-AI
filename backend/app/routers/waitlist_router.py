"""Waiting list management routes with predicted wait times and table seating."""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import List

from fastapi import APIRouter, Depends, HTTPException, Request, status

from ..auth import get_current_user, require_role
from ..models import (
    StatusSource,
    TableStatus,
    UserPublic,
    UserRole,
    WaitlistCreate,
    WaitlistEntryPublic,
    WaitlistSeatRequest,
    WaitlistStatus,
)
from ..services.waitlist_svc import build_waitlist_public

router = APIRouter(prefix="/api/waitlist", tags=["Waiting List"])


@router.get("", response_model=List[WaitlistEntryPublic])
async def list_waitlist(
    request: Request,
    current_user: UserPublic = Depends(get_current_user),
) -> List[WaitlistEntryPublic]:
    return build_waitlist_public(request.app.state.store, current_user.restaurant_id)


@router.post("", response_model=WaitlistEntryPublic, status_code=status.HTTP_201_CREATED)
async def add_to_waitlist(
    payload: WaitlistCreate,
    request: Request,
    current_user: UserPublic = Depends(require_role(UserRole.ADMIN, UserRole.RECEPTIONIST)),
) -> WaitlistEntryPublic:
    now_iso = datetime.now(timezone.utc).isoformat()
    entry = request.app.state.store.create_waitlist_entry(
        {
            "id": f"wl_{uuid.uuid4().hex[:8]}",
            "restaurant_id": current_user.restaurant_id,
            "guest_name": payload.guest_name,
            "party_size": payload.party_size,
            "preferred_zone": payload.preferred_zone,
            "phone": payload.phone,
            "notes": payload.notes,
            "arrived_at": now_iso,
            "status": WaitlistStatus.WAITING.value,
        }
    )
    await request.app.state.ws_manager.broadcast(
        current_user.restaurant_id, "waitlist_updated", {"entry_id": entry["id"], "status": "WAITING"}
    )
    overview = request.app.state.state_manager.build_overview(current_user.restaurant_id)
    await request.app.state.ws_manager.broadcast(
        current_user.restaurant_id, "overview_updated", overview.model_dump()
    )
    all_entries = build_waitlist_public(request.app.state.store, current_user.restaurant_id)
    return next(e for e in all_entries if e.id == entry["id"])


@router.post("/{entry_id}/seat", response_model=WaitlistEntryPublic)
async def seat_party(
    entry_id: str,
    payload: WaitlistSeatRequest,
    request: Request,
    current_user: UserPublic = Depends(require_role(UserRole.ADMIN, UserRole.RECEPTIONIST)),
) -> WaitlistEntryPublic:
    store = request.app.state.store
    entry = store.get_waitlist_entry(current_user.restaurant_id, entry_id)
    if not entry:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Waitlist entry not found")
    if entry["status"] not in {WaitlistStatus.WAITING.value, WaitlistStatus.READY.value}:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Party is not currently waiting")

    table = store.get_table(current_user.restaurant_id, payload.table_id)
    if not table:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Target table not found")
    if table["status"] != TableStatus.AVAILABLE.value:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Table {table['table_number']} is {table['status']} and cannot be assigned to a walk-in party",
        )

    now = datetime.now(timezone.utc)
    arrived = datetime.fromisoformat(entry["arrived_at"])
    if arrived.tzinfo is None:
        arrived = arrived.replace(tzinfo=timezone.utc)
    wait_min = max(0, int(round((now - arrived).total_seconds() / 60.0)))

    store.update_waitlist_entry(
        current_user.restaurant_id,
        entry_id,
        {
            "status": WaitlistStatus.SEATED.value,
            "seated_at": now.isoformat(),
            "assigned_table_id": payload.table_id,
            "wait_minutes_actual": wait_min,
        },
    )

    request.app.state.state_manager.transition_table_status(
        restaurant_id=current_user.restaurant_id,
        table_id=payload.table_id,
        new_status=TableStatus.OCCUPIED,
        source=StatusSource.MANUAL,
        detected_people_count=int(entry["party_size"]),
        notes=f"Seated from waitlist: {entry['guest_name']}",
        actor=f"{current_user.role.value}:{current_user.email}",
    )

    await request.app.state.ws_manager.broadcast(
        current_user.restaurant_id, "waitlist_updated", {"entry_id": entry_id, "status": "SEATED"}
    )
    all_entries = build_waitlist_public(store, current_user.restaurant_id)
    return next(e for e in all_entries if e.id == entry_id)


@router.post("/{entry_id}/cancel", response_model=WaitlistEntryPublic)
async def cancel_waitlist_entry(
    entry_id: str,
    request: Request,
    current_user: UserPublic = Depends(require_role(UserRole.ADMIN, UserRole.RECEPTIONIST)),
) -> WaitlistEntryPublic:
    store = request.app.state.store
    entry = store.get_waitlist_entry(current_user.restaurant_id, entry_id)
    if not entry:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Waitlist entry not found")
    store.update_waitlist_entry(
        current_user.restaurant_id,
        entry_id,
        {"status": WaitlistStatus.CANCELLED.value, "cancelled_at": datetime.now(timezone.utc).isoformat()},
    )
    await request.app.state.ws_manager.broadcast(
        current_user.restaurant_id, "waitlist_updated", {"entry_id": entry_id, "status": "CANCELLED"}
    )
    overview = request.app.state.state_manager.build_overview(current_user.restaurant_id)
    await request.app.state.ws_manager.broadcast(
        current_user.restaurant_id, "overview_updated", overview.model_dump()
    )
    all_entries = build_waitlist_public(store, current_user.restaurant_id)
    return next(e for e in all_entries if e.id == entry_id)
