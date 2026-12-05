"""Data-driven restaurant analytics computed strictly from stored occupancy & waitlist records."""

from __future__ import annotations

from collections import defaultdict
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List

from ..models import AnalyticsResponse, TableStatus
from ..storage.base import StorageBackend


def _parse_iso(ts: str | None) -> datetime | None:
    if not ts:
        return None
    try:
        dt = datetime.fromisoformat(ts)
        return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
    except ValueError:
        return None


def compute_analytics(store: StorageBackend, restaurant_id: str, period: str = "daily") -> AnalyticsResponse:
    now = datetime.now(timezone.utc)
    if period == "weekly":
        window_start = now - timedelta(days=7)
        window_hours = 7 * 24.0
    elif period == "monthly":
        window_start = now - timedelta(days=30)
        window_hours = 30 * 24.0
    else:
        period = "daily"
        window_start = now - timedelta(days=1)
        window_hours = 24.0

    tables = store.list_tables(restaurant_id)
    sessions = store.list_occupancy_sessions(restaurant_id, since_iso=window_start.isoformat())
    waitlist = store.list_waitlist(restaurant_id)

    # Filter waitlist within period
    period_waitlist = []
    for w in waitlist:
        arr = _parse_iso(w.get("arrived_at"))
        if arr and arr >= window_start:
            period_waitlist.append(w)

    # Durations & customers served
    durations_min: List[float] = []
    customers_served = 0
    table_session_counts: Dict[str, int] = defaultdict(int)
    table_occupied_seconds: Dict[str, float] = defaultdict(float)
    hour_counts: Dict[int, Dict[str, int]] = {h: {"sessions": 0, "guests": 0} for h in range(24)}
    trend_buckets: Dict[str, Dict[str, Any]] = {}

    for s in sessions:
        started = _parse_iso(s.get("started_at"))
        if not started:
            continue
        ended = _parse_iso(s.get("ended_at"))
        if ended and s.get("duration_seconds") is not None:
            dur_sec = float(s["duration_seconds"])
        else:
            dur_sec = max(0.0, (now - started).total_seconds())

        if dur_sec > 0:
            durations_min.append(dur_sec / 60.0)

        party = int(s.get("party_size") or 1)
        customers_served += party
        tid = s["table_id"]
        table_session_counts[tid] += 1
        table_occupied_seconds[tid] += dur_sec

        hr = started.hour
        hour_counts[hr]["sessions"] += 1
        hour_counts[hr]["guests"] += party

        if period == "daily":
            bucket_key = started.strftime("%H:00")
        else:
            bucket_key = started.strftime("%Y-%m-%d")
        if bucket_key not in trend_buckets:
            trend_buckets[bucket_key] = {"label": bucket_key, "sessions": 0, "guests": 0, "avg_duration_min": 0.0, "_dur_sum": 0.0}
        trend_buckets[bucket_key]["sessions"] += 1
        trend_buckets[bucket_key]["guests"] += party
        trend_buckets[bucket_key]["_dur_sum"] += dur_sec / 60.0

    avg_occ_dur = round(sum(durations_min) / len(durations_min), 1) if durations_min else 0.0

    # Overall occupancy %: use live snapshot blend if few historical hours, or total occupied table-hours / available table-hours
    num_tables = max(1, len(tables))
    total_table_seconds = sum(table_occupied_seconds.values())
    if sessions:
        # Compute over active span since first session in window (bounded by window_hours) to remain informative on day 1
        earliest = min((_parse_iso(s["started_at"]) or now) for s in sessions)
        observed_span_sec = max(3600.0, min(window_hours * 3600.0, (now - earliest).total_seconds()))
        occ_pct = round(min(100.0, (total_table_seconds / (num_tables * observed_span_sec)) * 100.0), 1)
    else:
        occ_now = sum(1 for t in tables if t["status"] == TableStatus.OCCUPIED.value)
        occ_pct = round((occ_now / num_tables) * 100.0, 1) if tables else 0.0

    wait_minutes = [
        float(w["wait_minutes_actual"])
        for w in period_waitlist
        if w.get("wait_minutes_actual") is not None
    ]
    avg_wait = round(sum(wait_minutes) / len(wait_minutes), 1) if wait_minutes else 0.0

    peak_hours = [
        {"hour": f"{h:02d}:00", "sessions": hour_counts[h]["sessions"], "guests": hour_counts[h]["guests"]}
        for h in range(24)
    ]

    table_utilization = []
    for t in tables:
        tid = t["id"]
        mins = round(table_occupied_seconds[tid] / 60.0, 1)
        table_utilization.append(
            {
                "table_id": tid,
                "table_number": t["table_number"],
                "zone": t["zone"],
                "capacity": t["capacity"],
                "sessions": table_session_counts[tid],
                "occupied_minutes": mins,
            }
        )
    table_utilization.sort(key=lambda x: x["occupied_minutes"], reverse=True)

    trend_series = []
    for key in sorted(trend_buckets.keys()):
        b = trend_buckets[key]
        cnt = b["sessions"]
        trend_series.append(
            {
                "label": b["label"],
                "sessions": cnt,
                "guests": b["guests"],
                "avg_duration_min": round(b["_dur_sum"] / cnt, 1) if cnt else 0.0,
            }
        )

    note = (
        f"Calculated from {len(sessions)} recorded occupancy session(s) and {len(wait_minutes)} seated waitlist party record(s)."
        if sessions or wait_minutes
        else "No completed or active occupancy sessions recorded in this period yet."
    )

    return AnalyticsResponse(
        period=period,
        overall_occupancy_pct=occ_pct,
        avg_occupancy_duration_minutes=avg_occ_dur,
        avg_wait_time_minutes=avg_wait,
        customers_served=customers_served,
        total_sessions=len(sessions),
        peak_hours=peak_hours,
        table_utilization=table_utilization,
        trend_series=trend_series,
        data_note=note,
    )
