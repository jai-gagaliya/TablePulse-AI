"""Waiting list management and predictive wait-time estimation based on live + historical occupancy."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Dict, List, Tuple

from ..models import TableStatus, WaitlistEntryPublic, WaitlistStatus
from ..storage.base import StorageBackend


def _parse_iso(ts: str | None) -> datetime | None:
    if not ts:
        return None
    try:
        dt = datetime.fromisoformat(ts)
        return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
    except ValueError:
        return None


def compute_historical_avg_dining_minutes(store: StorageBackend, restaurant_id: str) -> Tuple[float, int]:
    sessions = store.list_occupancy_sessions(restaurant_id)
    durations = [
        int(s["duration_seconds"]) / 60.0
        for s in sessions
        if s.get("ended_at") and s.get("duration_seconds") is not None and int(s["duration_seconds"]) > 0
    ]
    if not durations:
        return 45.0, 0
    return sum(durations) / len(durations), len(durations)


def estimate_wait_for_entry(
    entry: Dict[str, Any],
    tables: List[Dict[str, Any]],
    avg_dining_minutes: float,
    historical_sample_count: int,
    queue_position: int,
) -> Tuple[int, str, List[str]]:
    """
    Predict wait time in minutes (never guaranteed) from:
    - Currently available matching tables
    - Tables needing cleaning (~4 min turnover)
    - Currently occupied tables' elapsed duration vs historical dining duration
    - Parties ahead in queue
    """
    party_size = int(entry["party_size"])
    pref_zone = entry.get("preferred_zone", "Any")

    matching = [
        t
        for t in tables
        if int(t["capacity"]) >= party_size and (pref_zone in {"Any", "", t["zone"]})
    ]
    if not matching:
        matching = [t for t in tables if int(t["capacity"]) >= party_size]

    available_ids = [t["id"] for t in matching if t["status"] == TableStatus.AVAILABLE.value]
    if available_ids and queue_position == 0:
        return (
            0,
            f"Prediction: {len(available_ids)} matching table(s) currently available",
            available_ids,
        )

    cleaning_count = sum(1 for t in matching if t["status"] == TableStatus.NEEDS_CLEANING.value)
    if cleaning_count > queue_position:
        return (
            4,
            "Prediction: matching table currently being cleaned (~4 min)",
            available_ids,
        )

    now = datetime.now(timezone.utc)
    remaining_estimates: List[float] = []
    for t in matching:
        if t["status"] == TableStatus.AVAILABLE.value:
            remaining_estimates.append(0.0)
        elif t["status"] == TableStatus.NEEDS_CLEANING.value:
            remaining_estimates.append(4.0)
        elif t["status"] == TableStatus.OCCUPIED.value:
            started = _parse_iso(t.get("occupied_since"))
            elapsed_min = max(0.0, (now - started).total_seconds() / 60.0) if started else 0.0
            remaining = max(5.0, avg_dining_minutes - elapsed_min)
            remaining_estimates.append(remaining)

    if not remaining_estimates:
        basis = (
            f"Prediction based on {avg_dining_minutes:.0f}m historical avg ({historical_sample_count} sessions)"
            if historical_sample_count > 0
            else "Prediction using default 45m dining cycle (no completed sessions yet)"
        )
        return max(10, int(avg_dining_minutes) + queue_position * 10), basis, available_ids

    remaining_estimates.sort()
    idx = min(queue_position, len(remaining_estimates) - 1)
    est = int(round(remaining_estimates[idx] + max(0, queue_position - idx) * 8))

    if historical_sample_count > 0:
        basis = (
            f"Prediction from live occupancy & {avg_dining_minutes:.0f}m historical avg "
            f"({historical_sample_count} completed sessions)"
        )
    else:
        basis = "Prediction from live occupancy & 45m baseline turnover (awaiting completed sessions)"
    return max(1, est), basis, available_ids


def build_waitlist_public(store: StorageBackend, restaurant_id: str) -> List[WaitlistEntryPublic]:
    entries = store.list_waitlist(restaurant_id)
    tables = store.list_tables(restaurant_id)
    avg_min, sample_count = compute_historical_avg_dining_minutes(store, restaurant_id)

    active_idx = 0
    out: List[WaitlistEntryPublic] = []
    for e in entries:
        is_active = e["status"] in {WaitlistStatus.WAITING.value, WaitlistStatus.READY.value}
        if is_active:
            est_min, basis, avail_ids = estimate_wait_for_entry(
                e, tables, avg_min, sample_count, active_idx
            )
            active_idx += 1
        else:
            est_min = int(e.get("wait_minutes_actual") or 0)
            basis = "Actual recorded wait time"
            avail_ids = []

        out.append(
            WaitlistEntryPublic(
                id=e["id"],
                restaurant_id=e["restaurant_id"],
                guest_name=e["guest_name"],
                party_size=int(e["party_size"]),
                preferred_zone=e["preferred_zone"],
                phone=e.get("phone", ""),
                notes=e.get("notes", ""),
                arrived_at=e["arrived_at"],
                seated_at=e.get("seated_at"),
                status=WaitlistStatus(e["status"]),
                assigned_table_id=e.get("assigned_table_id"),
                estimated_wait_minutes=est_min,
                is_prediction=is_active,
                prediction_basis=basis,
                matching_available_tables=avail_ids,
            )
        )
    return out
