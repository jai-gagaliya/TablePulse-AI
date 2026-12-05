"""Reservations management routes (linked with table RESERVED / OCCUPIED states)."""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import List

from fastapi import APIRouter, Depends, HTTPException, Request, status

from ..auth import get_current_user, require_role
from ..models import (
    ReservationCreate,
    ReservationPublic,
    ReservationStatus,
    ReservationStatusUpdate,
    StatusSource,
    TableStatus,
    UserPublic,
    UserRole,
)

router = APIRouter(prefix="/api/reservations", tags=["Reservations"])


def _to_public(row: dict, table_map: dict[str, str]) -> ReservationPublic:
    tid = row.get("table_id")
    return ReservationPublic(
        id=row["id"],
        restaurant_id=row["restaurant_id"],
        guest_name=row["guest_name"],
        party_size=int(row["party_size"]),
        reserved_for=row["reserved_for"],
        table_id=tid,
        table_number=table_map.get(tid) if tid else None,
        preferred_zone=row["preferred_zone"],
        phone=row.get("phone", ""),
        notes=row.get("notes", ""),
        status=ReservationStatus(row["status"]),
        created_at=row["created_at"],
    )


@router.get("", response_model=List[ReservationPublic])
async def list_reservations(
    request: Request,
    current_user: UserPublic = Depends(get_current_user),
) -> List[ReservationPublic]:
    store = request.app.state.store
    tables = {t["id"]: t["table_number"] for t in store.list_tables(current_user.restaurant_id)}
    return [_to_public(r, tables) for r in store.list_reservations(current_user.restaurant_id)]


@router.post("", response_model=ReservationPublic, status_code=status.HTTP_201_CREATED)
async def create_reservation(
    payload: ReservationCreate,
    request: Request,
    current_user: UserPublic = Depends(require_role(UserRole.ADMIN, UserRole.RECEPTIONIST)),
) -> ReservationPublic:
    store = request.app.state.store
    if payload.table_id:
        table = store.get_table(current_user.restaurant_id, payload.table_id)
        if not table:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Assigned table not found")
        if table["status"] == TableStatus.AVAILABLE.value:
            request.app.state.state_manager.transition_table_status(
                restaurant_id=current_user.restaurant_id,
                table_id=payload.table_id,
                new_status=TableStatus.RESERVED,
                source=StatusSource.MANUAL,
                notes=f"Reserved for {payload.guest_name} ({payload.reserved_for})",
                actor=f"{current_user.role.value}:{current_user.email}",
            )

    row = store.create_reservation(
        {
            "id": f"res_{uuid.uuid4().hex[:8]}",
            "restaurant_id": current_user.restaurant_id,
            "guest_name": payload.guest_name,
            "party_size": payload.party_size,
            "reserved_for": payload.reserved_for,
            "table_id": payload.table_id,
            "preferred_zone": payload.preferred_zone,
            "phone": payload.phone,
            "notes": payload.notes,
            "status": ReservationStatus.UPCOMING.value,
            "created_at": datetime.now(timezone.utc).isoformat(),
        }
    )
    tables = {t["id"]: t["table_number"] for t in store.list_tables(current_user.restaurant_id)}
    return _to_public(row, tables)


@router.patch("/{reservation_id}", response_model=ReservationPublic)
async def update_reservation_status(
    reservation_id: str,
    payload: ReservationStatusUpdate,
    request: Request,
    current_user: UserPublic = Depends(require_role(UserRole.ADMIN, UserRole.RECEPTIONIST)),
) -> ReservationPublic:
    store = request.app.state.store
    res = store.get_reservation(current_user.restaurant_id, reservation_id)
    if not res:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Reservation not found")

    current_res_status = res.get("status")
    allowed_next = {
        ReservationStatus.UPCOMING.value: {
            ReservationStatus.SEATED,
            ReservationStatus.CANCELLED,
            ReservationStatus.COMPLETED,
        },
        ReservationStatus.SEATED.value: {ReservationStatus.COMPLETED},
    }
    if payload.status not in allowed_next.get(current_res_status, set()):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Cannot transition reservation from {current_res_status} to {payload.status.value}",
        )

    target_table_id = payload.table_id or res.get("table_id")
    if target_table_id:
        tgt_tbl = store.get_table(current_user.restaurant_id, target_table_id)
        if not tgt_tbl:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Assigned table not found")
        if payload.status == ReservationStatus.SEATED and tgt_tbl["status"] not in {
            TableStatus.AVAILABLE.value,
            TableStatus.RESERVED.value,
        }:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"Table {tgt_tbl['table_number']} is currently {tgt_tbl['status']} and cannot be seated",
            )
    updates = {"status": payload.status.value}
    if payload.table_id is not None:
        updates["table_id"] = payload.table_id
    updated = store.update_reservation(current_user.restaurant_id, reservation_id, updates)

    if target_table_id:
        if payload.status == ReservationStatus.SEATED:
            request.app.state.state_manager.transition_table_status(
                restaurant_id=current_user.restaurant_id,
                table_id=target_table_id,
                new_status=TableStatus.OCCUPIED,
                source=StatusSource.MANUAL,
                detected_people_count=int(res["party_size"]),
                notes=f"Reserved party seated: {res['guest_name']}",
                actor=f"{current_user.role.value}:{current_user.email}",
            )
        elif payload.status in {ReservationStatus.CANCELLED, ReservationStatus.COMPLETED} and current_res_status == ReservationStatus.UPCOMING.value:
            other_upcoming = any(
                r["id"] != reservation_id
                and r.get("table_id") == target_table_id
                and r.get("status") == ReservationStatus.UPCOMING.value
                for r in store.list_reservations(current_user.restaurant_id)
            )
            tbl = store.get_table(current_user.restaurant_id, target_table_id)
            if tbl and tbl["status"] == TableStatus.RESERVED.value and not other_upcoming:
                request.app.state.state_manager.transition_table_status(
                    restaurant_id=current_user.restaurant_id,
                    table_id=target_table_id,
                    new_status=TableStatus.AVAILABLE,
                    source=StatusSource.MANUAL,
                    notes="Reservation cancelled" if payload.status == ReservationStatus.CANCELLED else "Reservation closed",
                    actor=f"{current_user.role.value}:{current_user.email}",
                )

    tables = {t["id"]: t["table_number"] for t in store.list_tables(current_user.restaurant_id)}
    return _to_public(updated, tables)  # type: ignore[arg-type]
