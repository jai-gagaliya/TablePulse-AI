"""Customer identity, phone normalization, DPDP-aligned consent, and profile aggregation service."""

from __future__ import annotations

import re
import uuid
from collections import defaultdict
from datetime import datetime, timezone
from decimal import Decimal, ROUND_HALF_UP
from typing import Any, Dict, List, Optional, Tuple

from fastapi import HTTPException, status

from ..models import (
    AgeGroup,
    BillItemPublic,
    BillPublic,
    ConsentStatus,
    ConsentWithdrawRequest,
    CustomerCreateRequest,
    CustomerPublic,
    CustomerUpdateRequest,
    PaymentMethod,
    PaymentStatus,
    UserPublic,
)
from ..storage.base import StorageBackend


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def inr_to_paise(amount: float | int | str | Decimal) -> int:
    d = Decimal(str(amount))
    return int((d * Decimal("100")).quantize(Decimal("1"), rounding=ROUND_HALF_UP))


def paise_to_inr(paise: int) -> float:
    return float((Decimal(int(paise)) / Decimal("100")).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))


def normalize_phone(raw: str) -> Tuple[str, str]:
    """Normalize mobile numbers (defaulting 10-digit Indian numbers to +91) to prevent duplicate profiles."""
    cleaned = re.sub(r"[^\d+]", "", (raw or "").strip())
    if not cleaned:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="Mobile number cannot be empty")
    if cleaned.startswith("+"):
        digits = re.sub(r"\D", "", cleaned[1:])
        if len(digits) < 8 or len(digits) > 15:
            raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="Invalid international phone number")
        norm = f"+{digits}"
    else:
        digits = re.sub(r"\D", "", cleaned)
        if len(digits) == 10:
            norm = f"+91{digits}"
        elif len(digits) == 11 and digits.startswith("0"):
            norm = f"+91{digits[1:]}"
        elif len(digits) == 12 and digits.startswith("91"):
            norm = f"+{digits}"
        elif 8 <= len(digits) <= 15:
            norm = f"+{digits}"
        else:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="Mobile number must have 10 local digits or valid country code (8–15 digits)",
            )
    if norm.startswith("+91") and len(norm) == 13:
        display = f"+91 {norm[3:8]} {norm[8:]}"
    else:
        display = norm
    return norm, display


def classify_loyalty_tier(total_visits: int, loyalty_cfg: Dict[str, int]) -> str:
    """Classify visit frequency based solely on recorded completed visits (never inferred satisfaction)."""
    occ_min = int(loyalty_cfg.get("occasional_min", 2))
    reg_min = int(loyalty_cfg.get("regular_min", 4))
    freq_min = int(loyalty_cfg.get("frequent_min", 7))
    if total_visits >= freq_min:
        return "Frequent"
    if total_visits >= reg_min:
        return "Regular"
    if total_visits >= occ_min:
        return "Occasional"
    return "New"


def to_customer_public(row: Dict[str, Any], loyalty_cfg: Dict[str, int]) -> CustomerPublic:
    visits = int(row.get("total_visits", 0))
    spent_paise = int(row.get("total_spent_paise", 0))
    avg_paise = int(round(spent_paise / visits)) if visits > 0 else 0
    return CustomerPublic(
        id=row["id"],
        restaurant_id=row["restaurant_id"],
        full_name=row["full_name"],
        phone_normalized=row["phone_normalized"],
        phone_display=row.get("phone_display") or row["phone_normalized"],
        age_group=AgeGroup(row["age_group"]) if row.get("age_group") else None,
        consent_status=ConsentStatus(row.get("consent_status", "GRANTED")),
        consent_updated_at=row["consent_updated_at"],
        first_visit_at=row.get("first_visit_at"),
        last_visit_at=row.get("last_visit_at"),
        total_visits=visits,
        total_spent_inr=paise_to_inr(spent_paise),
        average_bill_inr=paise_to_inr(avg_paise),
        loyalty_tier=classify_loyalty_tier(visits, loyalty_cfg),
        is_demo=bool(row.get("is_demo", False)),
        created_at=row["created_at"],
    )


def log_audit(
    store: StorageBackend,
    restaurant_id: str,
    actor: UserPublic,
    action: str,
    target_type: str,
    target_id: str,
    details: Optional[Dict[str, Any]] = None,
) -> None:
    store.record_intelligence_audit(
        {
            "id": f"aud_{uuid.uuid4().hex[:12]}",
            "restaurant_id": restaurant_id,
            "actor_user_id": actor.id,
            "actor_email": actor.email,
            "action": action,
            "target_type": target_type,
            "target_id": target_id,
            "details": details or {},
            "created_at": utc_now_iso(),
        }
    )


def recalculate_customer_aggregates(
    store: StorageBackend, restaurant_id: str, customer_id: str, is_demo: bool = False
) -> Optional[Dict[str, Any]]:
    """Derive visits, spend, first & most recent visit directly from stored bills."""
    cust = store.get_customer(restaurant_id, customer_id)
    if not cust:
        return None
    bills = [
        b
        for b in store.list_bills(restaurant_id, is_demo=is_demo)
        if b.get("customer_id") == customer_id
    ]
    if not bills:
        return store.update_customer(
            restaurant_id,
            customer_id,
            {
                "total_visits": 0,
                "total_spent_paise": 0,
                "first_visit_at": None,
                "last_visit_at": None,
                "updated_at": utc_now_iso(),
            },
        )
    active_bills = [
        b
        for b in bills
        if b.get("payment_status") != PaymentStatus.REFUNDED.value
        and (int(b.get("net_paise", 0)) == 0 or int(b.get("refund_paise", 0)) < int(b.get("net_paise", 0)))
    ]
    dates = sorted(b["closed_at"] for b in active_bills if b.get("closed_at"))
    # Exclude fully refunded bills from positive visit revenue and visit counts
    net_spent = sum(max(0, int(b.get("net_paise", 0)) - int(b.get("refund_paise", 0))) for b in active_bills)
    return store.update_customer(
        restaurant_id,
        customer_id,
        {
            "total_visits": len(active_bills),
            "total_spent_paise": net_spent,
            "first_visit_at": dates[0] if dates else None,
            "last_visit_at": dates[-1] if dates else None,
            "updated_at": utc_now_iso(),
        },
    )


def create_customer_with_consent(
    store: StorageBackend,
    restaurant_id: str,
    payload: CustomerCreateRequest,
    actor: UserPublic,
    is_demo: bool = False,
) -> CustomerPublic:
    if not payload.consent_granted:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Explicit customer consent is required before creating an identifiable customer profile.",
        )
    phone_norm, phone_disp = normalize_phone(payload.phone)
    existing = store.get_customer_by_phone(restaurant_id, phone_norm, is_demo=is_demo)
    if existing:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="A consented customer profile with this mobile number already exists.",
        )
    now_iso = utc_now_iso()
    cust_id = f"cust_{uuid.uuid4().hex[:10]}"
    row = store.create_customer(
        {
            "id": cust_id,
            "restaurant_id": restaurant_id,
            "full_name": payload.full_name.strip(),
            "phone_normalized": phone_norm,
            "phone_display": phone_disp,
            "age_group": payload.age_group.value if payload.age_group else None,
            "consent_status": ConsentStatus.GRANTED.value,
            "consent_updated_at": now_iso,
            "first_visit_at": None,
            "last_visit_at": None,
            "total_visits": 0,
            "total_spent_paise": 0,
            "is_demo": is_demo,
            "created_at": now_iso,
            "updated_at": now_iso,
        }
    )
    store.record_customer_consent(
        {
            "id": f"cns_{uuid.uuid4().hex[:10]}",
            "restaurant_id": restaurant_id,
            "customer_id": cust_id,
            "action": "GRANTED",
            "purpose": "loyalty_purchase_history",
            "recorded_by": actor.email,
            "notes": payload.consent_notes or "Explicit customer opt-in recorded",
            "is_demo": is_demo,
            "created_at": now_iso,
        }
    )
    log_audit(store, restaurant_id, actor, "CUSTOMER_CREATED", "customer", cust_id, {"consent": "GRANTED"})
    cfg = store.get_loyalty_config(restaurant_id)
    return to_customer_public(row, cfg)


def lookup_customer_by_phone(
    store: StorageBackend,
    restaurant_id: str,
    raw_phone: str,
    actor: UserPublic,
    is_demo: bool = False,
) -> Optional[CustomerPublic]:
    phone_norm, _ = normalize_phone(raw_phone)
    row = store.get_customer_by_phone(restaurant_id, phone_norm, is_demo=is_demo)
    log_audit(store, restaurant_id, actor, "CUSTOMER_LOOKUP", "customer", row["id"] if row else "none", {"found": bool(row)})
    if not row or row.get("consent_status") != ConsentStatus.GRANTED.value:
        return None
    cfg = store.get_loyalty_config(restaurant_id)
    return to_customer_public(row, cfg)


def get_customer_profile_detail(
    store: StorageBackend,
    restaurant_id: str,
    customer_id: str,
    actor: UserPublic,
) -> Dict[str, Any]:
    row = store.get_customer(restaurant_id, customer_id)
    if not row:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Customer profile not found")

    cfg = store.get_loyalty_config(restaurant_id)
    customer_pub = to_customer_public(row, cfg)
    is_demo = bool(row.get("is_demo", False))
    bills = [
        b
        for b in store.list_bills(restaurant_id, is_demo=is_demo)
        if b.get("customer_id") == customer_id
    ]
    bill_ids = [b["id"] for b in bills]
    all_items = store.list_bill_items(restaurant_id, is_demo=is_demo, bill_ids=bill_ids)
    items_by_bill: Dict[str, List[BillItemPublic]] = defaultdict(list)
    item_freq: Dict[Tuple[str, str], Dict[str, Any]] = {}

    for it in all_items:
        pub_it = BillItemPublic(
            id=it["id"],
            item_name=it["item_name"],
            category=it["category"],
            quantity=int(it["quantity"]),
            unit_price_inr=paise_to_inr(int(it["unit_price_paise"])),
            line_total_inr=paise_to_inr(int(it["line_total_paise"])),
        )
        items_by_bill[it["bill_id"]].append(pub_it)
        key = (it["item_name"], it["category"])
        if key not in item_freq:
            item_freq[key] = {"item_name": it["item_name"], "category": it["category"], "quantity": 0, "revenue_paise": 0}
        item_freq[key]["quantity"] += int(it["quantity"])
        item_freq[key]["revenue_paise"] += int(it["line_total_paise"])

    bills_pub: List[BillPublic] = []
    for b in bills:
        bills_pub.append(
            BillPublic(
                id=b["id"],
                restaurant_id=b["restaurant_id"],
                bill_number=b["bill_number"],
                table_id=b.get("table_id"),
                table_number=b.get("table_number"),
                customer_id=b.get("customer_id"),
                customer_name=customer_pub.full_name,
                customer_phone_display=customer_pub.phone_display,
                recorded_age_group=AgeGroup(b["recorded_age_group"]) if b.get("recorded_age_group") else None,
                party_size=b.get("party_size"),
                gross_inr=paise_to_inr(int(b["gross_paise"])),
                discount_inr=paise_to_inr(int(b.get("discount_paise", 0))),
                tax_inr=paise_to_inr(int(b.get("tax_paise", 0))),
                refund_inr=paise_to_inr(int(b.get("refund_paise", 0))),
                net_inr=paise_to_inr(int(b["net_paise"])),
                payment_method=PaymentMethod(b.get("payment_method", "UPI")),
                payment_status=PaymentStatus(b.get("payment_status", "PAID")),
                pos_external_id=b.get("pos_external_id"),
                pos_source=b.get("pos_source", "MANUAL_DRAWER"),
                closed_at=b["closed_at"],
                is_demo=bool(b.get("is_demo", False)),
                items=items_by_bill.get(b["id"], []),
            )
        )

    frequent_items = sorted(
        [
            {
                "item_name": v["item_name"],
                "category": v["category"],
                "quantity": v["quantity"],
                "total_spent_inr": paise_to_inr(v["revenue_paise"]),
            }
            for v in item_freq.values()
        ],
        key=lambda x: (x["quantity"], x["total_spent_inr"]),
        reverse=True,
    )

    consents = store.list_customer_consents(restaurant_id, customer_id)
    log_audit(store, restaurant_id, actor, "CUSTOMER_PROFILE_VIEW", "customer", customer_id)
    return {
        "customer": customer_pub.model_dump(),
        "bills": [bp.model_dump() for bp in bills_pub],
        "frequent_items": frequent_items[:15],
        "consent_history": consents,
    }


def update_customer_profile(
    store: StorageBackend,
    restaurant_id: str,
    customer_id: str,
    payload: CustomerUpdateRequest,
    actor: UserPublic,
) -> CustomerPublic:
    row = store.get_customer(restaurant_id, customer_id)
    if not row:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Customer profile not found")
    updates: Dict[str, Any] = {"updated_at": utc_now_iso()}
    if payload.full_name is not None:
        updates["full_name"] = payload.full_name.strip()
    if payload.clear_age_group:
        updates["age_group"] = None
    elif payload.age_group is not None:
        updates["age_group"] = payload.age_group.value
    updated = store.update_customer(restaurant_id, customer_id, updates)
    log_audit(store, restaurant_id, actor, "CUSTOMER_UPDATED", "customer", customer_id, {"fields": list(updates.keys())})
    return to_customer_public(updated, store.get_loyalty_config(restaurant_id))  # type: ignore[arg-type]


def withdraw_consent_and_anonymize(
    store: StorageBackend,
    restaurant_id: str,
    customer_id: str,
    payload: ConsentWithdrawRequest,
    actor: UserPublic,
) -> Dict[str, Any]:
    """Withdraw customer profiling consent, unlink historical bills (retaining non-PII financial accounting), and anonymize PII."""
    row = store.get_customer(restaurant_id, customer_id)
    if not row:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Customer profile not found")

    now_iso = utc_now_iso()
    unlinked_bills = store.unlink_customer_bills(restaurant_id, customer_id)
    store.update_customer(
        restaurant_id,
        customer_id,
        {
            "full_name": "Anonymized Customer",
            "phone_normalized": f"anon_{customer_id}",
            "phone_display": "",
            "age_group": None,
            "consent_status": ConsentStatus.WITHDRAWN.value,
            "consent_updated_at": now_iso,
            "updated_at": now_iso,
        },
    )
    store.record_customer_consent(
        {
            "id": f"cns_{uuid.uuid4().hex[:10]}",
            "restaurant_id": restaurant_id,
            "customer_id": customer_id,
            "action": "WITHDRAWN_AND_ANONYMIZED",
            "purpose": "loyalty_purchase_history",
            "recorded_by": actor.email,
            "notes": payload.reason,
            "is_demo": bool(row.get("is_demo", False)),
            "created_at": now_iso,
        }
    )
    log_audit(
        store,
        restaurant_id,
        actor,
        "CONSENT_WITHDRAWN_ANONYMIZED",
        "customer",
        customer_id,
        {"unlinked_accounting_bills": unlinked_bills, "reason": payload.reason},
    )
    return {
        "customer_id": customer_id,
        "consent_status": ConsentStatus.WITHDRAWN.value,
        "anonymized": True,
        "unlinked_bills_retained_for_accounting": unlinked_bills,
    }
