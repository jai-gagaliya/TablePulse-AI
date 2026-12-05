"""Billing & POS-ready transaction ingestion service.

Decouples bill ingestion/calculation (from manual drawer close or future POS connectors) from analytics computations.
Strictly respects consent: never creates customer profiles without explicit customer consent or from age group alone.
"""

from __future__ import annotations

import threading
import uuid
from decimal import Decimal, ROUND_HALF_UP
from typing import Any, Dict, List, Optional

_POS_BILLING_LOCK = threading.RLock()

from fastapi import HTTPException, status

from ..models import (
    AgeGroup,
    BillCreateRequest,
    BillItemPublic,
    BillPublic,
    BillRefundRequest,
    ConsentStatus,
    POSBillImportRequest,
    PaymentMethod,
    PaymentStatus,
    StatusSource,
    TableStatus,
    UserPublic,
)
from ..storage.base import StorageBackend
from .customer_svc import (
    inr_to_paise,
    log_audit,
    normalize_phone,
    paise_to_inr,
    recalculate_customer_aggregates,
    utc_now_iso,
)
from .state_manager import StateManager


def get_pos_integration_status() -> Dict[str, Any]:
    """Honest status report: external POS systems are not currently connected; ingestion contract is ready."""
    return {
        "connected": False,
        "mode": "standby_ingestion_ready",
        "provider": None,
        "supported_sources": ["MANUAL_DRAWER", "POS_IMPORT"],
        "ingestion_endpoint": "/api/intelligence/pos/import",
        "notes": (
            "TablePulse AI operates an internal itemized bill ledger with an idempotent POS import contract. "
            "No live third-party POS webhook is currently connected."
        ),
    }


def _to_bill_public(
    bill: Dict[str, Any],
    items: List[Dict[str, Any]],
    customer_row: Optional[Dict[str, Any]] = None,
) -> BillPublic:
    has_cust = customer_row is not None and customer_row.get("consent_status") == ConsentStatus.GRANTED.value
    return BillPublic(
        id=bill["id"],
        restaurant_id=bill["restaurant_id"],
        bill_number=bill["bill_number"],
        table_id=bill.get("table_id"),
        table_number=bill.get("table_number"),
        customer_id=bill.get("customer_id") if has_cust else None,
        customer_name=customer_row["full_name"] if has_cust else None,
        customer_phone_display=customer_row.get("phone_display") if has_cust else None,
        recorded_age_group=AgeGroup(bill["recorded_age_group"]) if bill.get("recorded_age_group") else None,
        party_size=bill.get("party_size"),
        gross_inr=paise_to_inr(int(bill["gross_paise"])),
        discount_inr=paise_to_inr(int(bill.get("discount_paise", 0))),
        tax_inr=paise_to_inr(int(bill.get("tax_paise", 0))),
        refund_inr=paise_to_inr(int(bill.get("refund_paise", 0))),
        net_inr=paise_to_inr(int(bill["net_paise"])),
        payment_method=PaymentMethod(bill.get("payment_method", "UPI")),
        payment_status=PaymentStatus(bill.get("payment_status", "PAID")),
        pos_external_id=bill.get("pos_external_id"),
        pos_source=bill.get("pos_source", "MANUAL_DRAWER"),
        closed_at=bill["closed_at"],
        is_demo=bool(bill.get("is_demo", False)),
        items=[
            BillItemPublic(
                id=it["id"],
                item_name=it["item_name"],
                category=it["category"],
                quantity=int(it["quantity"]),
                unit_price_inr=paise_to_inr(int(it["unit_price_paise"])),
                line_total_inr=paise_to_inr(int(it["line_total_paise"])),
            )
            for it in items
        ],
    )


def ingest_bill(
    store: StorageBackend,
    restaurant_id: str,
    payload: BillCreateRequest | POSBillImportRequest,
    actor: UserPublic,
    state_manager: Optional[StateManager] = None,
    is_demo: bool = False,
) -> BillPublic:
    """Validate items & decimals, handle optional consented customer linkage, and record the bill cleanly."""
    with _POS_BILLING_LOCK:
        return _ingest_bill_locked(store, restaurant_id, payload, actor, state_manager, is_demo)


def _ingest_bill_locked(
    store: StorageBackend,
    restaurant_id: str,
    payload: BillCreateRequest | POSBillImportRequest,
    actor: UserPublic,
    state_manager: Optional[StateManager] = None,
    is_demo: bool = False,
) -> BillPublic:
    pos_ext_id = getattr(payload, "pos_external_id", None)
    pos_source = getattr(payload, "pos_source", "MANUAL_DRAWER")
    if pos_ext_id:
        existing_pos = store.get_bill_by_pos_external_id(restaurant_id, pos_ext_id, is_demo=is_demo)
        if existing_pos:
            ex_items = store.list_bill_items(restaurant_id, is_demo=is_demo, bill_ids=[existing_pos["id"]])
            cust = (
                store.get_customer(restaurant_id, existing_pos["customer_id"])
                if existing_pos.get("customer_id")
                else None
            )
            return _to_bill_public(existing_pos, ex_items, cust)

    now_iso = utc_now_iso()
    closed_at = payload.closed_at or now_iso
    bill_id = f"bill_{uuid.uuid4().hex[:12]}"

    # Exact integer-paise calculation via Decimal
    gross_paise = 0
    prepared_items: List[Dict[str, Any]] = []
    for item in payload.items:
        unit_p = inr_to_paise(item.unit_price_inr)
        line_p = unit_p * int(item.quantity)
        gross_paise += line_p
        prepared_items.append(
            {
                "id": f"bi_{uuid.uuid4().hex[:12]}",
                "restaurant_id": restaurant_id,
                "bill_id": bill_id,
                "item_name": item.item_name.strip(),
                "category": item.category.strip(),
                "quantity": int(item.quantity),
                "unit_price_paise": unit_p,
                "line_total_paise": line_p,
                "is_demo": is_demo,
            }
        )

    discount_paise = min(gross_paise, inr_to_paise(payload.discount_inr))
    taxable_paise = max(0, gross_paise - discount_paise)
    tax_paise = int(
        (Decimal(taxable_paise) * Decimal(str(payload.tax_rate_pct)) / Decimal("100")).quantize(
            Decimal("1"), rounding=ROUND_HALF_UP
        )
    )
    net_paise = taxable_paise + tax_paise

    # Validate and resolve table_number if table_id passed
    table_number = payload.table_number
    if payload.table_id:
        tbl = store.get_table(restaurant_id, payload.table_id)
        if not tbl:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Assigned table not found",
            )
        if not table_number:
            table_number = tbl.get("table_number")

    # Resolve optional customer identity strictly gated on explicit phone + consent
    customer_id: Optional[str] = None
    customer_row: Optional[Dict[str, Any]] = None
    recorded_age_group: Optional[str] = None

    if payload.customer is not None:
        if payload.customer.age_group is not None:
            recorded_age_group = payload.customer.age_group.value

        raw_phone = (payload.customer.phone or "").strip()
        if raw_phone and payload.customer.consent_granted:
            phone_norm, phone_disp = normalize_phone(raw_phone)
            existing_cust = store.get_customer_by_phone(restaurant_id, phone_norm, is_demo=is_demo)
            if existing_cust:
                customer_id = existing_cust["id"]
                updates: Dict[str, Any] = {"updated_at": now_iso}
                if existing_cust.get("consent_status") != ConsentStatus.GRANTED.value:
                    updates["consent_status"] = ConsentStatus.GRANTED.value
                    updates["consent_updated_at"] = now_iso
                if payload.customer.age_group and not existing_cust.get("age_group"):
                    updates["age_group"] = payload.customer.age_group.value
                customer_row = store.update_customer(restaurant_id, customer_id, updates)
            else:
                cust_id = f"cust_{uuid.uuid4().hex[:10]}"
                cust_name = (payload.customer.customer_name or "").strip() or f"Guest {phone_norm[-4:]}"
                customer_row = store.create_customer(
                    {
                        "id": cust_id,
                        "restaurant_id": restaurant_id,
                        "full_name": cust_name,
                        "phone_normalized": phone_norm,
                        "phone_display": phone_disp,
                        "age_group": recorded_age_group,
                        "consent_status": ConsentStatus.GRANTED.value,
                        "consent_updated_at": now_iso,
                        "first_visit_at": closed_at,
                        "last_visit_at": closed_at,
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
                        "notes": "Consent provided during bill closing",
                        "is_demo": is_demo,
                        "created_at": now_iso,
                    }
                )
                customer_id = cust_id

    bill_number = getattr(payload, "bill_number", None) or f"INV-{closed_at[:10].replace('-', '')}-{uuid.uuid4().hex[:5].upper()}"
    refund_paise = net_paise if payload.payment_status == PaymentStatus.REFUNDED else 0

    bill_row = store.create_bill(
        {
            "id": bill_id,
            "restaurant_id": restaurant_id,
            "bill_number": bill_number,
            "table_id": payload.table_id,
            "table_number": table_number,
            "customer_id": customer_id,
            "recorded_age_group": recorded_age_group,
            "party_size": payload.party_size,
            "gross_paise": gross_paise,
            "discount_paise": discount_paise,
            "tax_paise": tax_paise,
            "refund_paise": refund_paise,
            "net_paise": net_paise,
            "payment_method": payload.payment_method.value,
            "payment_status": payload.payment_status.value,
            "pos_external_id": pos_ext_id,
            "pos_source": pos_source,
            "closed_at": closed_at,
            "is_demo": is_demo,
            "created_by": actor.email,
            "created_at": now_iso,
        },
        prepared_items,
    )

    if customer_id:
        customer_row = recalculate_customer_aggregates(store, restaurant_id, customer_id, is_demo=is_demo)

    # Optionally update linked operational table state via StateManager without disrupting existing lifecycle
    if state_manager and payload.table_id and (payload.mark_table_needs_cleaning or payload.mark_table_available):
        target_status = (
            TableStatus.NEEDS_CLEANING if payload.mark_table_needs_cleaning else TableStatus.AVAILABLE
        )
        state_manager.transition_table_status(
            restaurant_id=restaurant_id,
            table_id=payload.table_id,
            new_status=target_status,
            source=StatusSource.MANUAL,
            detected_people_count=0,
            notes=f"Bill {bill_number} closed",
            actor=f"{actor.role.value}:{actor.email}",
        )

    return _to_bill_public(bill_row, prepared_items, customer_row)


def apply_bill_refund(
    store: StorageBackend,
    restaurant_id: str,
    bill_id: str,
    payload: BillRefundRequest,
    actor: UserPublic,
) -> BillPublic:
    with _POS_BILLING_LOCK:
        return _apply_bill_refund_locked(store, restaurant_id, bill_id, payload, actor)


def _apply_bill_refund_locked(
    store: StorageBackend,
    restaurant_id: str,
    bill_id: str,
    payload: BillRefundRequest,
    actor: UserPublic,
) -> BillPublic:
    bill = store.get_bill(restaurant_id, bill_id)
    if not bill:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Bill not found")

    net_paise = int(bill["net_paise"])
    cur_refund = int(bill.get("refund_paise", 0))
    add_refund = inr_to_paise(payload.refund_amount_inr)
    if cur_refund + add_refund > net_paise:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Refund amount exceeds remaining collected bill total.",
        )

    new_refund = cur_refund + add_refund
    new_status = (
        PaymentStatus.REFUNDED.value
        if new_refund >= net_paise
        else PaymentStatus.PARTIAL_REFUND.value
    )
    updated = store.update_bill(
        restaurant_id,
        bill_id,
        {"refund_paise": new_refund, "payment_status": new_status},
    )
    is_demo = bool(bill.get("is_demo", False))
    if bill.get("customer_id"):
        recalculate_customer_aggregates(store, restaurant_id, bill["customer_id"], is_demo=is_demo)
    log_audit(
        store,
        restaurant_id,
        actor,
        "BILL_REFUNDED",
        "bill",
        bill_id,
        {"added_refund_paise": add_refund, "total_refund_paise": new_refund, "reason": payload.reason},
    )
    items = store.list_bill_items(restaurant_id, is_demo=is_demo, bill_ids=[bill_id])
    cust = store.get_customer(restaurant_id, bill["customer_id"]) if bill.get("customer_id") else None
    return _to_bill_public(updated, items, cust)  # type: ignore[arg-type]
