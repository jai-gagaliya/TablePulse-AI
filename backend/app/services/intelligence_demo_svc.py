"""Reproducible Seeded Indian Restaurant Demo Dataset & Simulation Engine.

Generates realistic synthetic Indian restaurant customers (500-1,000), 3-6 months of itemized bills,
anonymous transactions, optional age groups, discounts/taxes/refunds, and realistic dining-hour patterns.
Strictly tagged with is_demo=True and NEVER mixed with or allowed to delete genuine records.
"""

from __future__ import annotations

import random
import uuid
from datetime import datetime, timedelta, timezone
from decimal import Decimal, ROUND_HALF_UP
from typing import Any, Dict, List, Optional, Tuple

from ..models import AgeGroup, PaymentMethod, PaymentStatus, UserPublic
from ..storage.base import StorageBackend
from .customer_svc import log_audit, utc_now_iso

FIRST_NAMES = [
    "Aarav", "Aditi", "Ananya", "Arjun", "Bhavna", "Chirag", "Deepika", "Dev", "Diya", "Farhan",
    "Gaurav", "Harsh", "Ishaan", "Jhanvi", "Kabir", "Kavya", "Kiran", "Kunal", "Lakshmi", "Manish",
    "Meera", "Nikhil", "Neha", "Omkar", "Pallavi", "Pranav", "Priya", "Rahul", "Rhea", "Rohan",
    "Sakshi", "Samarth", "Sanya", "Siddharth", "Sneha", "Tanvi", "Varun", "Vidya", "Vikram", "Zoya",
]

LAST_NAMES = [
    "Agarwal", "Banerjee", "Bhat", "Chatterjee", "Chauhan", "Desai", "Deshmukh", "Gupta", "Iyer", "Jain",
    "Joshi", "Kapoor", "Khan", "Kulkarni", "Malhotra", "Mehta", "Menon", "Mishra", "Nair", "Patel",
    "Rao", "Reddy", "Sen", "Sharma", "Shetty", "Singh", "Subramanian", "Tiwari", "Verma", "Yadav",
]

# Realistic Indian restaurant menu catalog (price in paise)
INDIAN_MENU: List[Tuple[str, str, int]] = [
    # Starters & Chaat
    ("Paneer Tikka", "Starters & Chaat", 32000),
    ("Crispy Corn Chilli Pepper", "Starters & Chaat", 26000),
    ("Dahi Puri Platter", "Starters & Chaat", 18000),
    ("Tandoori Chicken Half", "Starters & Chaat", 39000),
    ("Hara Bhara Kabab", "Starters & Chaat", 27500),
    ("Mutton Seekh Kabab", "Starters & Chaat", 44000),
    # Curries & Mains
    ("Butter Chicken", "Curries & Mains", 45000),
    ("Paneer Butter Masala", "Curries & Mains", 38000),
    ("Dal Makhani", "Curries & Mains", 32000),
    ("Kadai Paneer", "Curries & Mains", 36000),
    ("Rogan Josh", "Curries & Mains", 52000),
    ("Palak Paneer", "Curries & Mains", 35000),
    ("Chole Bhature Plate", "Curries & Mains", 29000),
    ("Malai Kofta", "Curries & Mains", 37000),
    # Breads & Rice
    ("Butter Naan", "Breads & Rice", 7500),
    ("Garlic Naan", "Breads & Rice", 9500),
    ("Tandoori Roti", "Breads & Rice", 5000),
    ("Hyderabadi Chicken Dum Biryani", "Breads & Rice", 42000),
    ("Subz Dum Biryani", "Breads & Rice", 34000),
    ("Jeera Rice", "Breads & Rice", 21000),
    # Beverages
    ("Mango Lassi", "Beverages", 16000),
    ("Fresh Lime Soda", "Beverages", 12000),
    ("Masala Chai Pot", "Beverages", 11000),
    ("Filter Coffee", "Beverages", 10000),
    ("Nimbu Pani", "Beverages", 9500),
    # Desserts
    ("Gulab Jamun (2 pcs)", "Desserts", 14000),
    ("Rasmalai", "Desserts", 17000),
    ("Kesar Kulfi", "Desserts", 16000),
    ("Gajar Ka Halwa", "Desserts", 19000),
]

AGE_WEIGHTED_POOL: List[Optional[str]] = (
    [AgeGroup.UNDER_18.value] * 5
    + [AgeGroup.AGE_18_24.value] * 18
    + [AgeGroup.AGE_25_39.value] * 35
    + [AgeGroup.AGE_40_59.value] * 16
    + [AgeGroup.AGE_60_PLUS.value] * 6
    + [None] * 20  # ~20% unknown / unprovided age groups
)

PAYMENT_METHOD_POOL = [
    PaymentMethod.UPI.value,
    PaymentMethod.UPI.value,
    PaymentMethod.UPI.value,
    PaymentMethod.CARD.value,
    PaymentMethod.CARD.value,
    PaymentMethod.CASH.value,
    PaymentMethod.WALLET.value,
]

TABLE_LABELS = ["T1", "T2", "T3", "T4", "T5", "T6", "W1", "W2", "W3", "P1", "P2", "B1"]


def _weighted_hour(rng: random.Random) -> int:
    # Realistic Indian lunch (12–15) & dinner (19–22) peaks
    choices = [11, 12, 13, 14, 15, 16, 17, 18, 19, 20, 21, 22, 23]
    weights = [3, 10, 14, 12, 6, 3, 4, 7, 15, 20, 18, 11, 4]
    return rng.choices(choices, weights=weights, k=1)[0]


def generate_demo_dataset(
    store: StorageBackend,
    restaurant_id: str,
    actor: UserPublic,
    seed: int = 42,
    customer_count: int = 650,
    months: int = 4,
    regenerate: bool = False,
) -> Dict[str, Any]:
    """Generate a deterministic relational demo dataset strictly scoped to is_demo=1."""
    existing_counts = store.count_intelligence_records(restaurant_id)
    if existing_counts["demo_customers"] > 0 or existing_counts["demo_bills"] > 0:
        if not regenerate:
            return {
                "status": "already_exists",
                "seed": seed,
                **existing_counts,
                "message": "Simulated demo dataset already exists. Use regenerate=true or reset first.",
            }
        store.delete_demo_intelligence(restaurant_id)

    rng = random.Random(seed)
    now_dt = datetime.now(timezone.utc)
    span_days = months * 30
    window_start = now_dt - timedelta(days=span_days)

    customers_rows: List[Dict[str, Any]] = []
    consents_rows: List[Dict[str, Any]] = []
    bills_rows: List[Dict[str, Any]] = []
    bill_items_rows: List[Dict[str, Any]] = []

    cust_bills_meta: Dict[str, Dict[str, Any]] = {}
    used_phones: set[str] = set()

    for idx in range(customer_count):
        # Strictly synthetic fictional range (+91 90000 xxxxx / 90001 xxxxx test pool)
        phone_digits = 9000000000 + idx * 13 + rng.randint(0, 9)
        while str(phone_digits) in used_phones:
            phone_digits += 1
        used_phones.add(str(phone_digits))
        phone_norm = f"+91{phone_digits}"
        phone_disp = f"+91 {str(phone_digits)[:5]} {str(phone_digits)[5:]}"

        full_name = f"{rng.choice(FIRST_NAMES)} {rng.choice(LAST_NAMES)}"
        age_group = rng.choice(AGE_WEIGHTED_POOL)
        cust_id = f"cust_demo_{seed}_{idx + 1:04d}"

        # Visit segment distribution: ~36% New(1), ~32% Occasional(2-3), ~20% Regular(4-6), ~12% Frequent(7-12)
        seg_roll = rng.random()
        if seg_roll < 0.36:
            target_visits = 1
        elif seg_roll < 0.68:
            target_visits = rng.randint(2, 3)
        elif seg_roll < 0.88:
            target_visits = rng.randint(4, 6)
        else:
            target_visits = rng.randint(7, 11)

        fav_items = rng.sample(INDIAN_MENU, k=rng.randint(2, 4))
        created_at = (window_start + timedelta(days=rng.randint(0, max(1, span_days - 5)))).isoformat()

        cust_bills_meta[cust_id] = {
            "id": cust_id,
            "full_name": full_name,
            "phone_normalized": phone_norm,
            "phone_display": phone_disp,
            "age_group": age_group,
            "fav_items": fav_items,
            "target_visits": target_visits,
            "created_at": created_at,
            "dates": [],
            "spent_paise": 0,
        }
        consents_rows.append(
            {
                "id": f"cns_demo_{seed}_{idx + 1:04d}",
                "customer_id": cust_id,
                "action": "GRANTED",
                "purpose": "loyalty_purchase_history",
                "recorded_by": f"demo_seed:{seed}",
                "notes": "Synthetic demo opt-in for TablePulse demo environment",
                "created_at": created_at,
            }
        )

    bill_seq = 1

    def _build_bill(
        closed_dt: datetime,
        customer_id: Optional[str],
        age_group: Optional[str],
        fav_items: Optional[List[Tuple[str, str, int]]],
    ) -> None:
        nonlocal bill_seq
        bill_id = f"bill_demo_{seed}_{bill_seq:05d}"
        bill_num = f"DEMO-{closed_dt.strftime('%Y%m')}-{bill_seq:05d}"
        bill_seq += 1

        party_size = rng.choices([1, 2, 3, 4, 5, 6, 8], weights=[8, 34, 20, 22, 8, 5, 3], k=1)[0]
        num_items = rng.randint(2, min(8, 2 + party_size + 1))

        chosen_items: Dict[str, Tuple[str, str, int, int]] = {}
        for _ in range(num_items):
            if fav_items and rng.random() < 0.52:
                iname, cat, unit_p = rng.choice(fav_items)
            else:
                iname, cat, unit_p = rng.choice(INDIAN_MENU)
            qty = 1 if unit_p >= 20000 else rng.randint(1, max(1, min(4, party_size)))
            if iname in chosen_items:
                prev = chosen_items[iname]
                chosen_items[iname] = (iname, cat, prev[2] + qty, unit_p)
            else:
                chosen_items[iname] = (iname, cat, qty, unit_p)

        gross_p = 0
        for item_idx, (iname, cat, qty, unit_p) in enumerate(chosen_items.values()):
            line_p = qty * unit_p
            gross_p += line_p
            bill_items_rows.append(
                {
                    "id": f"bi_demo_{seed}_{bill_seq:05d}_{item_idx}",
                    "bill_id": bill_id,
                    "item_name": iname,
                    "category": cat,
                    "quantity": qty,
                    "unit_price_paise": unit_p,
                    "line_total_paise": line_p,
                }
            )

        discount_p = 0
        if rng.random() < 0.14 and gross_p >= 50000:
            pct = rng.choice([5, 10, 15])
            discount_p = int(
                (Decimal(gross_p) * Decimal(pct) / Decimal(100)).quantize(Decimal("1"), rounding=ROUND_HALF_UP)
            )
        taxable_p = gross_p - discount_p
        tax_p = int((Decimal(taxable_p) * Decimal("5") / Decimal("100")).quantize(Decimal("1"), rounding=ROUND_HALF_UP))
        net_p = taxable_p + tax_p

        refund_p = 0
        pay_status = PaymentStatus.PAID.value
        r_roll = rng.random()
        if r_roll < 0.012:
            refund_p = net_p
            pay_status = PaymentStatus.REFUNDED.value
        elif r_roll < 0.025:
            refund_p = int(net_p * 0.25)
            pay_status = PaymentStatus.PARTIAL_REFUND.value

        closed_iso = closed_dt.isoformat()
        bills_rows.append(
            {
                "id": bill_id,
                "bill_number": bill_num,
                "table_id": None,
                "table_number": rng.choice(TABLE_LABELS),
                "customer_id": customer_id,
                "recorded_age_group": age_group,
                "party_size": party_size,
                "gross_paise": gross_p,
                "discount_paise": discount_p,
                "tax_paise": tax_p,
                "refund_paise": refund_p,
                "net_paise": net_p,
                "payment_method": rng.choice(PAYMENT_METHOD_POOL),
                "payment_status": pay_status,
                "pos_external_id": f"DEMO_POS_{seed}_{bill_seq}",
                "pos_source": "DEMO_SIM",
                "closed_at": closed_iso,
                "created_by": f"demo_seed:{seed}",
                "created_at": closed_iso,
            }
        )
        if customer_id:
            meta = cust_bills_meta[customer_id]
            meta["dates"].append(closed_iso)
            meta["spent_paise"] += max(0, net_p - refund_p)

    def _sample_visit_datetime(earliest: datetime, latest: datetime) -> datetime:
        span_sec = max(3600, int((latest - earliest).total_seconds()))
        for _ in range(4):
            cand = earliest + timedelta(seconds=rng.randint(0, span_sec))
            # Slightly higher acceptance on Fri/Sat/Sun weekends
            if cand.weekday() >= 4 or rng.random() < 0.65:
                hr = _weighted_hour(rng)
                minute = rng.randint(0, 59)
                cand = cand.replace(hour=hr, minute=minute, second=rng.randint(0, 59), microsecond=0)
                if cand > now_dt:
                    cand = now_dt - timedelta(minutes=rng.randint(15, 240))
                return cand
        hr = _weighted_hour(rng)
        cand = earliest + timedelta(seconds=rng.randint(0, span_sec))
        cand = cand.replace(hour=hr, minute=rng.randint(0, 59), second=0, microsecond=0)
        return min(cand, now_dt)

    # 1. Identified customer visits
    for cust_id, meta in cust_bills_meta.items():
        first_dt = datetime.fromisoformat(meta["created_at"])
        for v_i in range(meta["target_visits"]):
            if v_i == 0:
                dt = _sample_visit_datetime(first_dt, min(now_dt, first_dt + timedelta(days=12)))
            else:
                dt = _sample_visit_datetime(first_dt, now_dt)
            _build_bill(dt, cust_id, meta["age_group"], meta["fav_items"])

        dates_sorted = sorted(meta["dates"])
        customers_rows.append(
            {
                "id": cust_id,
                "full_name": meta["full_name"],
                "phone_normalized": meta["phone_normalized"],
                "phone_display": meta["phone_display"],
                "age_group": meta["age_group"],
                "consent_status": "GRANTED",
                "consent_updated_at": meta["created_at"],
                "first_visit_at": dates_sorted[0] if dates_sorted else None,
                "last_visit_at": dates_sorted[-1] if dates_sorted else None,
                "total_visits": len(dates_sorted),
                "total_spent_paise": meta["spent_paise"],
                "created_at": meta["created_at"],
                "updated_at": dates_sorted[-1] if dates_sorted else meta["created_at"],
            }
        )

    # 2. Anonymous walk-in bills (~30% of identified visit count, zero customer profile!)
    anon_count = max(120, int(len(bills_rows) * 0.35))
    for _ in range(anon_count):
        dt = _sample_visit_datetime(window_start, now_dt)
        # Most anonymous guests leave age unprovided; ~30% choose an optional age bracket anonymously
        anon_age = rng.choice(AGE_WEIGHTED_POOL) if rng.random() < 0.30 else None
        _build_bill(dt, None, anon_age, None)

    store.bulk_insert_demo_intelligence(
        restaurant_id=restaurant_id,
        customers=customers_rows,
        consents=consents_rows,
        bills=bills_rows,
        bill_items=bill_items_rows,
    )

    log_audit(
        store,
        restaurant_id,
        actor,
        "DEMO_DATASET_GENERATED",
        "intelligence_demo",
        f"seed_{seed}",
        {
            "seed": seed,
            "customers": len(customers_rows),
            "bills": len(bills_rows),
            "bill_items": len(bill_items_rows),
            "months": months,
        },
    )

    return {
        "status": "generated",
        "seed": seed,
        "months": months,
        "generated_customers": len(customers_rows),
        "generated_identified_bills": len(bills_rows) - anon_count,
        "generated_anonymous_bills": anon_count,
        "generated_total_bills": len(bills_rows),
        "generated_bill_items": len(bill_items_rows),
        "generated_at": utc_now_iso(),
    }


def reset_demo_dataset(
    store: StorageBackend,
    restaurant_id: str,
    actor: UserPublic,
) -> Dict[str, Any]:
    deleted = store.delete_demo_intelligence(restaurant_id)
    log_audit(
        store,
        restaurant_id,
        actor,
        "DEMO_DATASET_RESET",
        "intelligence_demo",
        restaurant_id,
        deleted,
    )
    return {"status": "reset", **deleted}
