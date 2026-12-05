"""Business Overview, Customer Loyalty, Age Demographics, and Bills & Purchase Analytics service.

Every metric is strictly computed from stored bill, bill_item, customer, and occupancy_session records.
Simulated demo records (is_demo=1) are NEVER mixed with genuine restaurant records (is_demo=0).
"""

from __future__ import annotations

from collections import defaultdict
from datetime import datetime, timedelta, timezone
from decimal import Decimal, ROUND_HALF_UP
from typing import Any, Dict, List, Optional, Tuple

from fastapi import HTTPException, status

from ..storage.base import StorageBackend
from .customer_svc import classify_loyalty_tier, paise_to_inr

AGE_BUCKETS = [
    ("UNDER_18", "Under 18"),
    ("18_24", "18–24"),
    ("25_39", "25–39"),
    ("40_59", "40–59"),
    ("60_PLUS", "60+"),
]


def _parse_iso(ts: Optional[str]) -> Optional[datetime]:
    if not ts:
        return None
    try:
        dt = datetime.fromisoformat(ts.replace("Z", "+00:00"))
        return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
    except ValueError:
        return None


def resolve_reporting_window(
    period: str = "this_month",
    start_date: Optional[str] = None,
    end_date: Optional[str] = None,
    now: Optional[datetime] = None,
) -> Tuple[str, datetime, datetime]:
    now_dt = now or datetime.now(timezone.utc)
    today_start = now_dt.replace(hour=0, minute=0, second=0, microsecond=0)

    if period == "today":
        return "today", today_start, now_dt
    if period == "this_week":
        week_start = today_start - timedelta(days=today_start.weekday())
        return "this_week", week_start, now_dt
    if period == "this_month":
        month_start = today_start.replace(day=1)
        return "this_month", month_start, now_dt
    if period == "last_month":
        this_m_start = today_start.replace(day=1)
        prev_m_end = this_m_start - timedelta(microseconds=1)
        prev_m_start = prev_m_end.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
        return "last_month", prev_m_start, prev_m_end
    if period == "last_3_months":
        return "last_3_months", today_start - timedelta(days=90), now_dt
    if period == "last_6_months":
        return "last_6_months", today_start - timedelta(days=180), now_dt
    if period == "this_year":
        return "this_year", today_start.replace(month=1, day=1), now_dt
    if period == "custom":
        if not start_date or not end_date:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="Custom period requires both start_date and end_date.",
            )
        s_dt = _parse_iso(start_date if "T" in start_date else f"{start_date}T00:00:00+00:00")
        e_dt = _parse_iso(end_date if "T" in end_date else f"{end_date}T23:59:59+00:00")
        if not s_dt or not e_dt or s_dt > e_dt:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="Invalid custom date range.",
            )
        return "custom", s_dt, e_dt
    raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=f"Unsupported period: {period}")


def resolve_data_scope(store: StorageBackend, restaurant_id: str, requested_scope: str = "auto") -> Tuple[bool, str]:
    """Ensure simulated demo data and genuine transaction data are strictly isolated."""
    counts = store.count_intelligence_records(restaurant_id)
    rest = store.get_restaurant(restaurant_id)
    demo_mode = bool(rest and rest.get("demo_mode_active"))

    if requested_scope == "demo":
        return True, "DEMO DATA — SIMULATED"
    if requested_scope == "genuine":
        return False, "LIVE TRANSACTION DATA"

    # auto: prefer genuine data whenever genuine transactions/customers exist;
    # switch cleanly to demo scope when demo data is seeded and no genuine bills exist yet (or demo mode active without genuine bills).
    has_genuine = counts["genuine_bills"] > 0 or counts["genuine_customers"] > 0
    has_demo = counts["demo_bills"] > 0 or counts["demo_customers"] > 0
    if has_genuine and not demo_mode:
        return False, "LIVE TRANSACTION DATA"
    if demo_mode and has_demo and not has_genuine:
        return True, "DEMO DATA — SIMULATED"
    if not has_genuine and has_demo:
        return True, "DEMO DATA — SIMULATED"
    return False, "LIVE TRANSACTION DATA"


def _age_distribution(records_age: List[Optional[str]]) -> Dict[str, Any]:
    """Calculate percentages strictly from known age records; keep Unknown separate."""
    counts = {code: 0 for code, _ in AGE_BUCKETS}
    unknown_count = 0
    for age in records_age:
        if age and age in counts:
            counts[age] += 1
        else:
            unknown_count += 1
    known_total = sum(counts.values())
    total_records = known_total + unknown_count

    distribution = []
    for code, label in AGE_BUCKETS:
        cnt = counts[code]
        pct = round((cnt / known_total) * 100.0, 1) if known_total > 0 else 0.0
        distribution.append(
            {
                "code": code,
                "label": label,
                "count": cnt,
                "pct_of_known": pct,
                "is_unknown": False,
            }
        )
    return {
        "known_total": known_total,
        "unknown_count": unknown_count,
        "total_records": total_records,
        "buckets": distribution,
        "unknown_bucket": {
            "code": "UNKNOWN",
            "label": "Unknown / Not provided",
            "count": unknown_count,
            "pct_of_known": None,
            "is_unknown": True,
        },
        "note": (
            f"Percentages calculated across {known_total} record(s) with voluntarily recorded age group. "
            f"{unknown_count} record(s) had unknown/unprovided age."
        ),
    }


def _compute_financials(bills: List[Dict[str, Any]]) -> Dict[str, Any]:
    gross_p = sum(int(b.get("gross_paise", 0)) for b in bills)
    disc_p = sum(int(b.get("discount_paise", 0)) for b in bills)
    tax_p = sum(int(b.get("tax_paise", 0)) for b in bills)
    refund_p = sum(int(b.get("refund_paise", 0)) for b in bills)
    net_after_refund_list = [max(0, int(b.get("net_paise", 0)) - int(b.get("refund_paise", 0))) for b in bills]
    net_p = sum(net_after_refund_list)
    bill_count = len(bills)
    avg_p = int((Decimal(net_p) / Decimal(bill_count)).quantize(Decimal("1"), rounding=ROUND_HALF_UP)) if bill_count else 0
    highest_p = max(net_after_refund_list) if bill_count else 0
    lowest_p = min(net_after_refund_list) if bill_count else 0

    return {
        "bill_count": bill_count,
        "gross_sales_inr": paise_to_inr(gross_p),
        "discounts_inr": paise_to_inr(disc_p),
        "taxes_inr": paise_to_inr(tax_p),
        "refunds_inr": paise_to_inr(refund_p),
        "net_revenue_inr": paise_to_inr(net_p),
        "average_bill_inr": paise_to_inr(avg_p),
        "highest_bill_inr": paise_to_inr(highest_p),
        "lowest_bill_inr": paise_to_inr(lowest_p),
    }


def _compute_product_metrics(items: List[Dict[str, Any]], bill_count: int) -> Dict[str, Any]:
    item_agg: Dict[Tuple[str, str], Dict[str, Any]] = {}
    cat_agg: Dict[str, Dict[str, Any]] = {}
    total_qty = 0

    for it in items:
        qty = int(it["quantity"])
        rev_p = int(it["line_total_paise"])
        total_qty += qty
        k = (it["item_name"], it["category"])
        if k not in item_agg:
            item_agg[k] = {"item_name": it["item_name"], "category": it["category"], "quantity": 0, "revenue_paise": 0}
        item_agg[k]["quantity"] += qty
        item_agg[k]["revenue_paise"] += rev_p

        cat = it["category"]
        if cat not in cat_agg:
            cat_agg[cat] = {"category": cat, "quantity": 0, "revenue_paise": 0}
        cat_agg[cat]["quantity"] += qty
        cat_agg[cat]["revenue_paise"] += rev_p

    items_list = [
        {
            "item_name": v["item_name"],
            "category": v["category"],
            "quantity": v["quantity"],
            "revenue_inr": paise_to_inr(v["revenue_paise"]),
        }
        for v in item_agg.values()
    ]
    most_ordered = sorted(items_list, key=lambda x: (x["quantity"], x["revenue_inr"]), reverse=True)
    least_ordered = sorted(items_list, key=lambda x: (x["quantity"], x["revenue_inr"]))
    categories = sorted(
        [
            {
                "category": v["category"],
                "quantity": v["quantity"],
                "revenue_inr": paise_to_inr(v["revenue_paise"]),
            }
            for v in cat_agg.values()
        ],
        key=lambda x: (x["revenue_inr"], x["quantity"]),
        reverse=True,
    )
    avg_items_per_bill = round(total_qty / bill_count, 2) if bill_count > 0 else 0.0
    return {
        "total_items_sold": total_qty,
        "avg_items_per_bill": avg_items_per_bill,
        "most_ordered_items": most_ordered,
        "least_ordered_items": least_ordered,
        "categories": categories,
    }


def _avg_days_between_visits(bills_for_customers: Dict[str, List[datetime]]) -> Optional[float]:
    intervals: List[float] = []
    for dts in bills_for_customers.values():
        if len(dts) < 2:
            continue
        sorted_dts = sorted(dts)
        for i in range(1, len(sorted_dts)):
            delta_days = (sorted_dts[i] - sorted_dts[i - 1]).total_seconds() / 86400.0
            if delta_days >= 0:
                intervals.append(delta_days)
    return round(sum(intervals) / len(intervals), 1) if intervals else None


def compute_business_overview(
    store: StorageBackend,
    restaurant_id: str,
    period: str = "this_month",
    start_date: Optional[str] = None,
    end_date: Optional[str] = None,
    data_scope: str = "auto",
) -> Dict[str, Any]:
    p_name, win_start, win_end = resolve_reporting_window(period, start_date, end_date)
    is_demo, data_label = resolve_data_scope(store, restaurant_id, data_scope)
    loyalty_cfg = store.get_loyalty_config(restaurant_id)

    all_customers = [
        c
        for c in store.list_customers(restaurant_id, is_demo=is_demo)
        if c.get("consent_status") == "GRANTED"
    ]
    cust_by_id = {c["id"]: c for c in all_customers}

    period_bills = store.list_bills(
        restaurant_id,
        is_demo=is_demo,
        since_iso=win_start.isoformat(),
        until_iso=win_end.isoformat(),
    )
    bill_ids = [b["id"] for b in period_bills]
    period_items = store.list_bill_items(restaurant_id, is_demo=is_demo, bill_ids=bill_ids)

    financials = _compute_financials(period_bills)
    products = _compute_product_metrics(period_items, financials["bill_count"])

    # Separate identified vs anonymous transactions cleanly
    identified_bills = [b for b in period_bills if b.get("customer_id") and b["customer_id"] in cust_by_id]
    anonymous_bills = [b for b in period_bills if not b.get("customer_id")]

    active_cust_ids = {b["customer_id"] for b in identified_bills}
    new_cust_in_period = 0
    returning_cust_in_period = 0
    period_cust_ages: List[Optional[str]] = []
    period_cust_spend_paise = 0
    bill_cust_dates: Dict[str, List[datetime]] = defaultdict(list)

    # Lifetime spend / visit dates for avg interval across active/all customers
    for cid in active_cust_ids:
        c = cust_by_id[cid]
        period_cust_ages.append(c.get("age_group"))
        first_dt = _parse_iso(c.get("first_visit_at"))
        if first_dt and win_start <= first_dt <= win_end and int(c.get("total_visits", 0)) <= 1:
            new_cust_in_period += 1
        elif first_dt and win_start <= first_dt <= win_end:
            # First visited inside period and came back multiple times
            new_cust_in_period += 1
            returning_cust_in_period += 1
        else:
            returning_cust_in_period += 1

    # Also compute clearer mutually exclusive period cohort split:
    # visited once vs returning (>= 2 visits lifetime) among period active customers
    active_repeat_customers = sum(1 for cid in active_cust_ids if int(cust_by_id[cid].get("total_visits", 0)) >= 2)
    repeat_visit_pct = (
        round((active_repeat_customers / len(active_cust_ids)) * 100.0, 1) if active_cust_ids else 0.0
    )

    for b in identified_bills:
        period_cust_spend_paise += max(0, int(b.get("net_paise", 0)) - int(b.get("refund_paise", 0)))
        dt = _parse_iso(b.get("closed_at"))
        if dt and b.get("customer_id"):
            bill_cust_dates[b["customer_id"]].append(dt)

    avg_spend_per_ident = (
        paise_to_inr(int(round(period_cust_spend_paise / len(active_cust_ids))))
        if active_cust_ids
        else 0.0
    )

    party_sizes = [int(b["party_size"]) for b in period_bills if b.get("party_size")]
    bills_guest_count = sum(party_sizes)

    # Demographics: both per unique active customer AND per period transaction (never conflated!)
    bill_ages = [b.get("recorded_age_group") for b in period_bills]
    age_by_customers = _age_distribution(period_cust_ages)
    age_by_transactions = _age_distribution(bill_ages)

    # Revenue trend (daily & weekly)
    daily_buckets: Dict[str, Dict[str, Any]] = {}
    weekly_buckets: Dict[str, Dict[str, Any]] = {}
    hourly_bills: Dict[int, Dict[str, Any]] = {h: {"revenue_paise": 0, "bills": 0} for h in range(24)}

    for b in period_bills:
        dt = _parse_iso(b.get("closed_at"))
        if not dt:
            continue
        net_p = max(0, int(b.get("net_paise", 0)) - int(b.get("refund_paise", 0)))
        dkey = dt.strftime("%Y-%m-%d")
        if dkey not in daily_buckets:
            daily_buckets[dkey] = {"date": dkey, "revenue_paise": 0, "bills": 0}
        daily_buckets[dkey]["revenue_paise"] += net_p
        daily_buckets[dkey]["bills"] += 1

        iso_year, iso_wk, _ = dt.isocalendar()
        wkey = f"{iso_year}-W{iso_wk:02d}"
        if wkey not in weekly_buckets:
            weekly_buckets[wkey] = {"week": wkey, "revenue_paise": 0, "bills": 0}
        weekly_buckets[wkey]["revenue_paise"] += net_p
        weekly_buckets[wkey]["bills"] += 1

        hourly_bills[dt.hour]["revenue_paise"] += net_p
        hourly_bills[dt.hour]["bills"] += 1

    daily_trends = [
        {
            "date": k,
            "revenue_inr": paise_to_inr(daily_buckets[k]["revenue_paise"]),
            "bills": daily_buckets[k]["bills"],
        }
        for k in sorted(daily_buckets.keys())
    ]
    weekly_trends = [
        {
            "week": k,
            "revenue_inr": paise_to_inr(weekly_buckets[k]["revenue_paise"]),
            "bills": weekly_buckets[k]["bills"],
        }
        for k in sorted(weekly_buckets.keys())
    ]

    # Integration with existing TablePulse CV occupancy & floor capacity
    tables = store.list_tables(restaurant_id)
    occ_sessions = store.list_occupancy_sessions(restaurant_id, since_iso=win_start.isoformat())
    occ_in_win = []
    hourly_occ: Dict[int, Dict[str, int]] = {h: {"sessions": 0, "guests": 0} for h in range(24)}
    occ_durs_min: List[float] = []
    for s in occ_sessions:
        st = _parse_iso(s.get("started_at"))
        if not st or st > win_end:
            continue
        occ_in_win.append(s)
        hourly_occ[st.hour]["sessions"] += 1
        hourly_occ[st.hour]["guests"] += int(s.get("party_size") or 1)
        if s.get("duration_seconds") is not None:
            occ_durs_min.append(float(s["duration_seconds"]) / 60.0)

    peak_hours_combined = [
        {
            "hour": f"{h:02d}:00",
            "bills": hourly_bills[h]["bills"],
            "revenue_inr": paise_to_inr(hourly_bills[h]["revenue_paise"]),
            "occupancy_sessions": hourly_occ[h]["sessions"],
            "occupancy_guests": hourly_occ[h]["guests"],
        }
        for h in range(24)
    ]

    total_seating_capacity = sum(int(t.get("capacity", 0)) for t in tables)
    avg_occ_duration_min = round(sum(occ_durs_min) / len(occ_durs_min), 1) if occ_durs_min else 0.0

    # Returning-customer loyalty tier breakdown across historical database
    tier_counts = {"New": 0, "Occasional": 0, "Regular": 0, "Frequent": 0}
    for c in all_customers:
        tier_counts[classify_loyalty_tier(int(c.get("total_visits", 0)), loyalty_cfg)] += 1

    return {
        "period": p_name,
        "window_start": win_start.isoformat(),
        "window_end": win_end.isoformat(),
        "is_simulated": is_demo,
        "data_label": data_label,
        "data_scope": "demo" if is_demo else "genuine",
        "financial_metrics": financials,
        "customer_metrics": {
            "total_identified_customers_historical": len(all_customers),
            "active_identified_customers": len(active_cust_ids),
            "new_identified_customers": new_cust_in_period,
            "returning_identified_customers": active_repeat_customers,
            "identified_transactions": len(identified_bills),
            "anonymous_transactions": len(anonymous_bills),
            "customers_served_from_bills": bills_guest_count if party_sizes else None,
            "party_recorded_bills": len(party_sizes),
            "repeat_visit_pct": repeat_visit_pct,
            "avg_spending_per_identified_customer_inr": avg_spend_per_ident,
            "tier_summary": tier_counts,
        },
        "product_metrics": {
            "total_items_sold": products["total_items_sold"],
            "avg_items_per_bill": products["avg_items_per_bill"],
            "top_items": products["most_ordered_items"][:10],
            "top_categories": products["categories"],
        },
        "trends": {
            "daily_revenue": daily_trends,
            "weekly_revenue": weekly_trends,
        },
        "age_demographics": {
            "by_unique_active_customers": age_by_customers,
            "by_transactions": age_by_transactions,
        },
        "table_operations_integration": {
            "note": (
                "Table occupancy comes strictly from CV/table sessions and never identifies individuals or assumes "
                "every seated session produces a matching bill."
            ),
            "total_tables": len(tables),
            "total_seating_capacity": total_seating_capacity,
            "occupancy_sessions_in_period": len(occ_in_win),
            "avg_occupancy_duration_minutes": avg_occ_duration_min,
            "hourly_combined": peak_hours_combined,
        },
    }


def compute_loyalty_analytics(
    store: StorageBackend,
    restaurant_id: str,
    period: str = "this_month",
    start_date: Optional[str] = None,
    end_date: Optional[str] = None,
    data_scope: str = "auto",
) -> Dict[str, Any]:
    p_name, win_start, win_end = resolve_reporting_window(period, start_date, end_date)
    is_demo, data_label = resolve_data_scope(store, restaurant_id, data_scope)
    loyalty_cfg = store.get_loyalty_config(restaurant_id)
    dormant_days = int(loyalty_cfg.get("dormant_days", 60))
    now_dt = datetime.now(timezone.utc)

    all_customers = [
        c
        for c in store.list_customers(restaurant_id, is_demo=is_demo)
        if c.get("consent_status") == "GRANTED"
    ]
    cust_by_id = {c["id"]: c for c in all_customers}

    # Historical bills grouped per customer for interval & declining-frequency metrics
    all_bills = store.list_bills(restaurant_id, is_demo=is_demo)
    bills_by_cust: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
    for b in all_bills:
        if b.get("customer_id") and b["customer_id"] in cust_by_id:
            bills_by_cust[b["customer_id"]].append(b)

    period_bills = [
        b
        for b in all_bills
        if b.get("customer_id") in cust_by_id
        and (_parse_iso(b.get("closed_at")) is not None)
        and win_start <= (_parse_iso(b.get("closed_at")) or now_dt) <= win_end
    ]
    active_cust_ids = {b["customer_id"] for b in period_bills}

    new_in_period = 0
    returning_in_period = 0
    for cid in active_cust_ids:
        c = cust_by_id[cid]
        f_dt = _parse_iso(c.get("first_visit_at"))
        if f_dt and f_dt >= win_start and int(c.get("total_visits", 0)) == 1:
            new_in_period += 1
        elif int(c.get("total_visits", 0)) >= 2:
            returning_in_period += 1
        else:
            new_in_period += 1

    occ_min = int(loyalty_cfg.get("occasional_min", 2))
    reg_min = int(loyalty_cfg.get("regular_min", 4))
    freq_min = int(loyalty_cfg.get("frequent_min", 7))

    visits_1 = 0
    visits_2_3 = 0
    visits_4_6 = 0
    visits_over_6 = 0
    tier_distribution = {"New": 0, "Occasional": 0, "Regular": 0, "Frequent": 0}

    not_returned_recently: List[Dict[str, Any]] = []
    declining_customers: List[Dict[str, Any]] = []
    cust_dates_all: Dict[str, List[datetime]] = {}
    total_visits_all = 0
    total_spend_all_paise = 0

    for c in all_customers:
        v = int(c.get("total_visits", 0))
        sp = int(c.get("total_spent_paise", 0))
        total_visits_all += v
        total_spend_all_paise += sp

        tier = classify_loyalty_tier(v, loyalty_cfg)
        tier_distribution[tier] += 1

        if v <= 1:
            visits_1 += 1
        elif 2 <= v <= 3:
            visits_2_3 += 1
        elif 4 <= v <= 6:
            visits_4_6 += 1
        else:
            visits_over_6 += 1

        last_dt = _parse_iso(c.get("last_visit_at"))
        c_bills = bills_by_cust.get(c["id"], [])
        c_dts = sorted([d for d in (_parse_iso(cb.get("closed_at")) for cb in c_bills) if d is not None])
        if c_dts:
            cust_dates_all[c["id"]] = c_dts

        if last_dt:
            days_since = max(0, int((now_dt - last_dt).total_seconds() // 86400))
            if v >= 2 and days_since >= dormant_days:
                not_returned_recently.append(
                    {
                        "customer_id": c["id"],
                        "full_name": c["full_name"],
                        "phone_display": c.get("phone_display", ""),
                        "total_visits": v,
                        "total_spent_inr": paise_to_inr(sp),
                        "last_visit_at": c.get("last_visit_at"),
                        "days_since_last_visit": days_since,
                        "loyalty_tier": tier,
                    }
                )

        if len(c_dts) >= 3:
            prior_gaps = [
                (c_dts[i] - c_dts[i - 1]).total_seconds() / 86400.0
                for i in range(1, len(c_dts) - 1)
            ]
            avg_prior_gap = sum(prior_gaps) / len(prior_gaps) if prior_gaps else 0.0
            gap_since_last = (now_dt - c_dts[-1]).total_seconds() / 86400.0
            if avg_prior_gap >= 1.0 and gap_since_last > max(21.0, avg_prior_gap * 1.8):
                declining_customers.append(
                    {
                        "customer_id": c["id"],
                        "full_name": c["full_name"],
                        "phone_display": c.get("phone_display", ""),
                        "total_visits": v,
                        "historical_avg_gap_days": round(avg_prior_gap, 1),
                        "days_since_last_visit": round(gap_since_last, 1),
                        "loyalty_tier": tier,
                    }
                )

    not_returned_recently.sort(key=lambda x: (x["total_visits"], x["days_since_last_visit"]), reverse=True)
    declining_customers.sort(key=lambda x: x["days_since_last_visit"], reverse=True)

    # Top ordered items strictly among returning customers (>= 2 visits)
    returning_ids = {c["id"] for c in all_customers if int(c.get("total_visits", 0)) >= 2}
    ret_bill_ids = [b["id"] for b in period_bills if b.get("customer_id") in returning_ids]
    ret_items = store.list_bill_items(restaurant_id, is_demo=is_demo, bill_ids=ret_bill_ids)
    ret_prod = _compute_product_metrics(ret_items, len(ret_bill_ids))

    hist_count = len(all_customers)
    active_count = len(active_cust_ids)
    repeat_pct_period = round((returning_in_period / active_count) * 100.0, 1) if active_count else 0.0
    repeat_pct_hist = round(((hist_count - visits_1) / hist_count) * 100.0, 1) if hist_count else 0.0

    return {
        "period": p_name,
        "window_start": win_start.isoformat(),
        "window_end": win_end.isoformat(),
        "is_simulated": is_demo,
        "data_label": data_label,
        "loyalty_config": loyalty_cfg,
        "threshold_descriptions": {
            "New": f"1 recorded visit (< {occ_min})",
            "Occasional": f"{occ_min}–{reg_min - 1} recorded visits",
            "Regular": f"{reg_min}–{freq_min - 1} recorded visits",
            "Frequent": f">= {freq_min} recorded visits",
        },
        "period_summary": {
            "active_identified_customers": active_count,
            "new_identified_customers": new_in_period,
            "returning_identified_customers": returning_in_period,
            "repeat_visit_pct": repeat_pct_period,
        },
        "historical_summary": {
            "total_identified_customers": hist_count,
            "repeat_visit_pct": repeat_pct_hist,
            "customers_1_visit": visits_1,
            "customers_2_3_visits": visits_2_3,
            "customers_4_6_visits": visits_4_6,
            "customers_over_6_visits": visits_over_6,
            "tier_distribution": tier_distribution,
            "avg_visits_per_customer": round(total_visits_all / hist_count, 2) if hist_count else 0.0,
            "avg_spending_per_customer_inr": paise_to_inr(int(round(total_spend_all_paise / hist_count)))
            if hist_count
            else 0.0,
            "avg_days_between_visits": _avg_days_between_visits(cust_dates_all),
        },
        "not_returned_recently_count": len(not_returned_recently),
        "not_returned_recently": not_returned_recently[:25],
        "declining_frequency_count": len(declining_customers),
        "declining_frequency_customers": declining_customers[:25],
        "returning_customer_top_items": ret_prod["most_ordered_items"][:10],
        "methodology_note": (
            "Visit categories reflect recorded transaction counts only, not guest satisfaction. "
            "Inactivity tracking flags returning guests unseen beyond the configured threshold without assuming permanent churn."
        ),
    }


def compute_purchase_analytics(
    store: StorageBackend,
    restaurant_id: str,
    period: str = "this_month",
    start_date: Optional[str] = None,
    end_date: Optional[str] = None,
    category: Optional[str] = None,
    data_scope: str = "auto",
) -> Dict[str, Any]:
    p_name, win_start, win_end = resolve_reporting_window(period, start_date, end_date)
    is_demo, data_label = resolve_data_scope(store, restaurant_id, data_scope)

    period_bills = store.list_bills(
        restaurant_id,
        is_demo=is_demo,
        since_iso=win_start.isoformat(),
        until_iso=win_end.isoformat(),
    )
    bill_ids = [b["id"] for b in period_bills]
    all_items = store.list_bill_items(restaurant_id, is_demo=is_demo, bill_ids=bill_ids)
    available_categories = sorted({it["category"] for it in all_items})

    filtered_items = [it for it in all_items if not category or it["category"] == category]
    if category:
        matching_bill_ids = {it["bill_id"] for it in filtered_items}
        bills_for_fin = [b for b in period_bills if b["id"] in matching_bill_ids]
    else:
        bills_for_fin = period_bills

    financials = _compute_financials(bills_for_fin)
    products = _compute_product_metrics(filtered_items, financials["bill_count"])

    daily_rev: Dict[str, int] = defaultdict(int)
    weekly_rev: Dict[str, int] = defaultdict(int)
    monthly_rev: Dict[str, int] = defaultdict(int)
    payment_methods: Dict[str, Dict[str, Any]] = {}

    for b in bills_for_fin:
        dt = _parse_iso(b.get("closed_at"))
        net_p = max(0, int(b.get("net_paise", 0)) - int(b.get("refund_paise", 0)))
        if dt:
            daily_rev[dt.strftime("%Y-%m-%d")] += net_p
            iy, iw, _ = dt.isocalendar()
            weekly_rev[f"{iy}-W{iw:02d}"] += net_p
            monthly_rev[dt.strftime("%Y-%m")] += net_p
        pm = b.get("payment_method", "UPI")
        if pm not in payment_methods:
            payment_methods[pm] = {"method": pm, "bills": 0, "revenue_paise": 0}
        payment_methods[pm]["bills"] += 1
        payment_methods[pm]["revenue_paise"] += net_p

    return {
        "period": p_name,
        "category_filter": category,
        "available_categories": available_categories,
        "window_start": win_start.isoformat(),
        "window_end": win_end.isoformat(),
        "is_simulated": is_demo,
        "data_label": data_label,
        "financials": financials,
        "financial_note": (
            "Net revenue reflects Gross Sales - Discounts + Taxes - Refunds across actual recorded bills. "
            "Profit is omitted because ingredient cost (COGS) and operating expenses are not tracked."
        ),
        "products": products,
        "revenue_series": {
            "daily": [{"label": k, "revenue_inr": paise_to_inr(daily_rev[k])} for k in sorted(daily_rev.keys())],
            "weekly": [{"label": k, "revenue_inr": paise_to_inr(weekly_rev[k])} for k in sorted(weekly_rev.keys())],
            "monthly": [{"label": k, "revenue_inr": paise_to_inr(monthly_rev[k])} for k in sorted(monthly_rev.keys())],
        },
        "payment_methods": [
            {
                "method": v["method"],
                "bills": v["bills"],
                "revenue_inr": paise_to_inr(v["revenue_paise"]),
            }
            for v in sorted(payment_methods.values(), key=lambda x: x["revenue_paise"], reverse=True)
        ],
    }
