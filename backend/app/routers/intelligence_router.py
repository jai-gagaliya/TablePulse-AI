"""Customer & Business Intelligence, POS-ready Billing, Consent, and Demo Dataset API routes."""

from __future__ import annotations

from collections import defaultdict
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status

from ..auth import require_role
from ..models import (
    AgeGroup,
    BillCreateRequest,
    BillItemPublic,
    BillPublic,
    BillRefundRequest,
    ConsentWithdrawRequest,
    CustomerCreateRequest,
    CustomerPublic,
    CustomerUpdateRequest,
    DemoDataGenerateRequest,
    DemoDataResetRequest,
    LoyaltyConfig,
    POSBillImportRequest,
    PaymentMethod,
    PaymentStatus,
    UserPublic,
    UserRole,
)
from ..services.customer_svc import (
    create_customer_with_consent,
    get_customer_profile_detail,
    lookup_customer_by_phone,
    paise_to_inr,
    to_customer_public,
    update_customer_profile,
    withdraw_consent_and_anonymize,
)
from ..services.intelligence_demo_svc import INDIAN_MENU, generate_demo_dataset, reset_demo_dataset
from ..services.intelligence_svc import (
    compute_business_overview,
    compute_loyalty_analytics,
    compute_purchase_analytics,
    resolve_data_scope,
    resolve_reporting_window,
)
from ..services.pos_ingestion_svc import apply_bill_refund, get_pos_integration_status, ingest_bill

router = APIRouter(prefix="/api/intelligence", tags=["Customer & Business Intelligence"])


# ---------- Staff Billing & Menu Helper (Admin + Receptionist) ----------


@router.get("/menu")
async def get_standard_menu_catalog(
    current_user: UserPublic = Depends(require_role(UserRole.ADMIN, UserRole.RECEPTIONIST)),
) -> List[Dict[str, Any]]:
    """Quick menu catalog used by the bill-closing drawer (staff may also add any custom item)."""
    return [
        {"item_name": name, "category": cat, "unit_price_inr": paise_to_inr(price_p)}
        for name, cat, price_p in INDIAN_MENU
    ]


@router.get("/customers/lookup")
async def lookup_customer(
    request: Request,
    phone: str = Query(min_length=6, max_length=32),
    data_scope: str = Query(default="genuine", pattern="^(auto|genuine|demo)$"),
    current_user: UserPublic = Depends(require_role(UserRole.ADMIN, UserRole.RECEPTIONIST)),
) -> Dict[str, Any]:
    store = request.app.state.store
    is_demo, _ = resolve_data_scope(store, current_user.restaurant_id, data_scope)
    found = lookup_customer_by_phone(
        store, current_user.restaurant_id, phone, current_user, is_demo=is_demo
    )
    return {"found": found is not None, "customer": found.model_dump() if found else None}


@router.post("/customers", response_model=CustomerPublic, status_code=status.HTTP_201_CREATED)
async def create_customer(
    payload: CustomerCreateRequest,
    request: Request,
    current_user: UserPublic = Depends(require_role(UserRole.ADMIN, UserRole.RECEPTIONIST)),
) -> CustomerPublic:
    return create_customer_with_consent(
        request.app.state.store, current_user.restaurant_id, payload, current_user, is_demo=False
    )


@router.post("/bills", response_model=BillPublic, status_code=status.HTTP_201_CREATED)
async def close_table_bill(
    payload: BillCreateRequest,
    request: Request,
    current_user: UserPublic = Depends(require_role(UserRole.ADMIN, UserRole.RECEPTIONIST)),
) -> BillPublic:
    """Close/record a bill from table drawer. Never requires customer identity or forced consent."""
    return ingest_bill(
        store=request.app.state.store,
        restaurant_id=current_user.restaurant_id,
        payload=payload,
        actor=current_user,
        state_manager=request.app.state.state_manager,
        is_demo=False,
    )


# ---------- Admin Customer Database & Consent Controls ----------


@router.get("/customers")
async def list_customers(
    request: Request,
    search: str = Query(default=""),
    age_group: Optional[str] = Query(default=None),
    sort_by: str = Query(default="last_visit", pattern="^(last_visit|total_visits|total_spent)$"),
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    data_scope: str = Query(default="auto", pattern="^(auto|genuine|demo)$"),
    current_user: UserPublic = Depends(require_role(UserRole.ADMIN)),
) -> Dict[str, Any]:
    store = request.app.state.store
    is_demo, data_label = resolve_data_scope(store, current_user.restaurant_id, data_scope)
    cfg = store.get_loyalty_config(current_user.restaurant_id)

    rows = [
        r
        for r in store.list_customers(current_user.restaurant_id, is_demo=is_demo)
        if r.get("consent_status") == "GRANTED"
    ]

    q = search.strip().lower()
    if q:
        rows = [
            r
            for r in rows
            if q in r.get("full_name", "").lower()
            or q in r.get("phone_normalized", "").lower()
            or q in r.get("phone_display", "").lower()
        ]
    if age_group:
        if age_group == "UNKNOWN":
            rows = [r for r in rows if not r.get("age_group")]
        else:
            rows = [r for r in rows if r.get("age_group") == age_group]

    if sort_by == "total_visits":
        rows.sort(key=lambda r: (int(r.get("total_visits", 0)), r.get("last_visit_at") or ""), reverse=True)
    elif sort_by == "total_spent":
        rows.sort(key=lambda r: (int(r.get("total_spent_paise", 0)), r.get("last_visit_at") or ""), reverse=True)
    else:
        rows.sort(key=lambda r: r.get("last_visit_at") or r.get("created_at") or "", reverse=True)

    total = len(rows)
    sliced = rows[offset : offset + limit]
    return {
        "total": total,
        "limit": limit,
        "offset": offset,
        "is_simulated": is_demo,
        "data_label": data_label,
        "items": [to_customer_public(r, cfg).model_dump() for r in sliced],
    }


@router.get("/customers/{customer_id}")
async def get_customer_profile(
    customer_id: str,
    request: Request,
    current_user: UserPublic = Depends(require_role(UserRole.ADMIN)),
) -> Dict[str, Any]:
    return get_customer_profile_detail(
        request.app.state.store, current_user.restaurant_id, customer_id, current_user
    )


@router.patch("/customers/{customer_id}", response_model=CustomerPublic)
async def update_customer(
    customer_id: str,
    payload: CustomerUpdateRequest,
    request: Request,
    current_user: UserPublic = Depends(require_role(UserRole.ADMIN)),
) -> CustomerPublic:
    return update_customer_profile(
        request.app.state.store, current_user.restaurant_id, customer_id, payload, current_user
    )


@router.post("/customers/{customer_id}/withdraw-consent")
async def withdraw_customer_consent(
    customer_id: str,
    payload: ConsentWithdrawRequest,
    request: Request,
    current_user: UserPublic = Depends(require_role(UserRole.ADMIN)),
) -> Dict[str, Any]:
    return withdraw_consent_and_anonymize(
        request.app.state.store, current_user.restaurant_id, customer_id, payload, current_user
    )


# ---------- Bills History, Detail, Refund & POS-Ready Ingestion ----------


@router.get("/pos/status")
async def pos_status(
    current_user: UserPublic = Depends(require_role(UserRole.ADMIN)),
) -> Dict[str, Any]:
    return get_pos_integration_status()


@router.post("/pos/import", response_model=BillPublic, status_code=status.HTTP_201_CREATED)
async def import_pos_bill(
    payload: POSBillImportRequest,
    request: Request,
    current_user: UserPublic = Depends(require_role(UserRole.ADMIN)),
) -> BillPublic:
    """POS-ready idempotent bill & bill-items ingestion endpoint."""
    return ingest_bill(
        store=request.app.state.store,
        restaurant_id=current_user.restaurant_id,
        payload=payload,
        actor=current_user,
        state_manager=None,
        is_demo=False,
    )


@router.get("/bills")
async def list_bills(
    request: Request,
    period: str = Query(default="this_month"),
    start_date: Optional[str] = Query(default=None),
    end_date: Optional[str] = Query(default=None),
    search: str = Query(default=""),
    category: Optional[str] = Query(default=None),
    payment_status: Optional[str] = Query(default=None),
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    data_scope: str = Query(default="auto", pattern="^(auto|genuine|demo)$"),
    current_user: UserPublic = Depends(require_role(UserRole.ADMIN)),
) -> Dict[str, Any]:
    store = request.app.state.store
    is_demo, data_label = resolve_data_scope(store, current_user.restaurant_id, data_scope)
    _, win_start, win_end = resolve_reporting_window(period, start_date, end_date)

    bills = store.list_bills(
        current_user.restaurant_id,
        is_demo=is_demo,
        since_iso=win_start.isoformat(),
        until_iso=win_end.isoformat(),
    )
    customers = {
        c["id"]: c
        for c in store.list_customers(current_user.restaurant_id, is_demo=is_demo)
        if c.get("consent_status") == "GRANTED"
    }
    q = search.strip().lower()

    # Fast path: when not filtering by category or item text, filter & paginate bills BEFORE fetching bill_items
    if not category and not q:
        filtered_bills = [
            b for b in bills if not payment_status or b.get("payment_status") == payment_status
        ]
        total = len(filtered_bills)
        page_bills = filtered_bills[offset : offset + limit]
        page_items = store.list_bill_items(
            current_user.restaurant_id, is_demo=is_demo, bill_ids=[b["id"] for b in page_bills]
        )
        items_by_bill: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
        for it in page_items:
            items_by_bill[it["bill_id"]].append(it)
        page = [(b, items_by_bill.get(b["id"], []), customers.get(b["customer_id"]) if b.get("customer_id") else None) for b in page_bills]
    else:
        bills_pre = [
            b for b in bills if not payment_status or b.get("payment_status") == payment_status
        ]
        all_items = store.list_bill_items(
            current_user.restaurant_id, is_demo=is_demo, bill_ids=[b["id"] for b in bills_pre]
        )
        items_by_bill = defaultdict(list)
        for it in all_items:
            items_by_bill[it["bill_id"]].append(it)

        filtered = []
        for b in bills_pre:
            b_items = items_by_bill.get(b["id"], [])
            cust = customers.get(b["customer_id"]) if b.get("customer_id") else None
            if category and not any(it["category"] == category for it in b_items):
                continue
            if q:
                item_str = " ".join(it["item_name"].lower() for it in b_items)
                cname = cust["full_name"].lower() if cust else ""
                if (
                    q not in b["bill_number"].lower()
                    and q not in item_str
                    and q not in cname
                    and q not in (b.get("table_number") or "").lower()
                ):
                    continue
            filtered.append((b, b_items, cust))

        total = len(filtered)
        page = filtered[offset : offset + limit]
    serialized: List[Dict[str, Any]] = []
    for b, b_items, cust in page:
        serialized.append(
            BillPublic(
                id=b["id"],
                restaurant_id=b["restaurant_id"],
                bill_number=b["bill_number"],
                table_id=b.get("table_id"),
                table_number=b.get("table_number"),
                customer_id=b.get("customer_id") if cust else None,
                customer_name=cust["full_name"] if cust else None,
                customer_phone_display=cust.get("phone_display") if cust else None,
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
                items=[
                    BillItemPublic(
                        id=it["id"],
                        item_name=it["item_name"],
                        category=it["category"],
                        quantity=int(it["quantity"]),
                        unit_price_inr=paise_to_inr(int(it["unit_price_paise"])),
                        line_total_inr=paise_to_inr(int(it["line_total_paise"])),
                    )
                    for it in b_items
                ],
            ).model_dump()
        )
    return {
        "total": total,
        "limit": limit,
        "offset": offset,
        "is_simulated": is_demo,
        "data_label": data_label,
        "items": serialized,
    }


@router.get("/bills/{bill_id}", response_model=BillPublic)
async def get_bill_detail(
    bill_id: str,
    request: Request,
    current_user: UserPublic = Depends(require_role(UserRole.ADMIN)),
) -> BillPublic:
    store = request.app.state.store
    b = store.get_bill(current_user.restaurant_id, bill_id)
    if not b:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Bill not found")
    is_demo = bool(b.get("is_demo", False))
    b_items = store.list_bill_items(current_user.restaurant_id, is_demo=is_demo, bill_ids=[bill_id])
    cust = store.get_customer(current_user.restaurant_id, b["customer_id"]) if b.get("customer_id") else None
    has_cust = cust is not None and cust.get("consent_status") == "GRANTED"
    return BillPublic(
        id=b["id"],
        restaurant_id=b["restaurant_id"],
        bill_number=b["bill_number"],
        table_id=b.get("table_id"),
        table_number=b.get("table_number"),
        customer_id=b.get("customer_id") if has_cust else None,
        customer_name=cust["full_name"] if has_cust else None,
        customer_phone_display=cust.get("phone_display") if has_cust else None,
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
        is_demo=is_demo,
        items=[
            BillItemPublic(
                id=it["id"],
                item_name=it["item_name"],
                category=it["category"],
                quantity=int(it["quantity"]),
                unit_price_inr=paise_to_inr(int(it["unit_price_paise"])),
                line_total_inr=paise_to_inr(int(it["line_total_paise"])),
            )
            for it in b_items
        ],
    )


@router.post("/bills/{bill_id}/refund", response_model=BillPublic)
async def refund_bill(
    bill_id: str,
    payload: BillRefundRequest,
    request: Request,
    current_user: UserPublic = Depends(require_role(UserRole.ADMIN)),
) -> BillPublic:
    return apply_bill_refund(
        request.app.state.store, current_user.restaurant_id, bill_id, payload, current_user
    )


# ---------- Business Overview, Loyalty & Purchase Analytics ----------


@router.get("/overview")
async def intelligence_overview(
    request: Request,
    period: str = Query(default="this_month"),
    start_date: Optional[str] = Query(default=None),
    end_date: Optional[str] = Query(default=None),
    data_scope: str = Query(default="auto", pattern="^(auto|genuine|demo)$"),
    current_user: UserPublic = Depends(require_role(UserRole.ADMIN)),
) -> Dict[str, Any]:
    return compute_business_overview(
        request.app.state.store,
        current_user.restaurant_id,
        period=period,
        start_date=start_date,
        end_date=end_date,
        data_scope=data_scope,
    )


@router.get("/loyalty")
async def intelligence_loyalty(
    request: Request,
    period: str = Query(default="this_month"),
    start_date: Optional[str] = Query(default=None),
    end_date: Optional[str] = Query(default=None),
    data_scope: str = Query(default="auto", pattern="^(auto|genuine|demo)$"),
    current_user: UserPublic = Depends(require_role(UserRole.ADMIN)),
) -> Dict[str, Any]:
    return compute_loyalty_analytics(
        request.app.state.store,
        current_user.restaurant_id,
        period=period,
        start_date=start_date,
        end_date=end_date,
        data_scope=data_scope,
    )


@router.get("/loyalty-config")
async def get_loyalty_config(
    request: Request,
    current_user: UserPublic = Depends(require_role(UserRole.ADMIN)),
) -> Dict[str, Any]:
    return request.app.state.store.get_loyalty_config(current_user.restaurant_id)


@router.patch("/loyalty-config")
async def update_loyalty_config(
    payload: LoyaltyConfig,
    request: Request,
    current_user: UserPublic = Depends(require_role(UserRole.ADMIN)),
) -> Dict[str, Any]:
    if not (payload.occasional_min < payload.regular_min < payload.frequent_min):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Thresholds must strictly increase: occasional_min < regular_min < frequent_min",
        )
    return request.app.state.store.update_loyalty_config(current_user.restaurant_id, payload.model_dump())


@router.get("/purchase-analytics")
async def intelligence_purchase_analytics(
    request: Request,
    period: str = Query(default="this_month"),
    start_date: Optional[str] = Query(default=None),
    end_date: Optional[str] = Query(default=None),
    category: Optional[str] = Query(default=None),
    data_scope: str = Query(default="auto", pattern="^(auto|genuine|demo)$"),
    current_user: UserPublic = Depends(require_role(UserRole.ADMIN)),
) -> Dict[str, Any]:
    return compute_purchase_analytics(
        request.app.state.store,
        current_user.restaurant_id,
        period=period,
        start_date=start_date,
        end_date=end_date,
        category=category,
        data_scope=data_scope,
    )


@router.get("/audit-logs")
async def get_intelligence_audit_logs(
    request: Request,
    limit: int = Query(default=50, ge=1, le=200),
    current_user: UserPublic = Depends(require_role(UserRole.ADMIN)),
) -> List[Dict[str, Any]]:
    return request.app.state.store.list_intelligence_audit(current_user.restaurant_id, limit=limit)


# ---------- Simulated Demo Dataset Controls (Admin Only, Strict Isolation) ----------


@router.get("/demo-data/status")
async def demo_dataset_status(
    request: Request,
    current_user: UserPublic = Depends(require_role(UserRole.ADMIN)),
) -> Dict[str, Any]:
    counts = request.app.state.store.count_intelligence_records(current_user.restaurant_id)
    rest = request.app.state.store.get_restaurant(current_user.restaurant_id)
    return {
        **counts,
        "demo_dataset_present": counts["demo_customers"] > 0 or counts["demo_bills"] > 0,
        "demo_mode_active": bool(rest and rest.get("demo_mode_active")),
    }


@router.post("/demo-data/generate")
async def generate_demo_data_endpoint(
    payload: DemoDataGenerateRequest,
    request: Request,
    current_user: UserPublic = Depends(require_role(UserRole.ADMIN)),
) -> Dict[str, Any]:
    return generate_demo_dataset(
        store=request.app.state.store,
        restaurant_id=current_user.restaurant_id,
        actor=current_user,
        seed=payload.seed,
        customer_count=payload.customer_count,
        months=payload.months,
        regenerate=payload.regenerate,
    )


@router.post("/demo-data/reset")
async def reset_demo_data_endpoint(
    payload: DemoDataResetRequest,
    request: Request,
    current_user: UserPublic = Depends(require_role(UserRole.ADMIN)),
) -> Dict[str, Any]:
    if not payload.confirm:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Resetting simulated demo data requires confirm=true. Genuine data is never affected.",
        )
    return reset_demo_dataset(request.app.state.store, current_user.restaurant_id, current_user)
