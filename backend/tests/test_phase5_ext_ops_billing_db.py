"""Phase 5 Extension — Comprehensive Validation of Operations, POS Billing Arithmetic,
Customer Consent & Loyalty, Business Intelligence Isolation, SQLite Integrity, and RBAC."""

from __future__ import annotations

import json
import sqlite3
import sys
from datetime import datetime, timedelta, timezone
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path

from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from backend.app.config import Settings
from backend.app.main import create_app


def _make_app(tmp_path: Path, name: str = "phase5_ext.db"):
    cfg = Settings(
        app_env="test",
        sqlite_path=str(tmp_path / name),
        jwt_secret_key="phase5-ext-jwt-secret-key-at-least-32-bytes",
        credential_encryption_key="AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA=",
        cv_ingest_token="phase5-ext-cv-secret",
    )
    return create_app(cfg)


def _setup_workspace(client: TestClient, rest_name: str = "Saffron House", domain: str = "saffron.test"):
    res = client.post(
        "/api/auth/setup",
        json={
            "restaurant_name": rest_name,
            "admin_name": "Admin Owner",
            "admin_email": f"admin@{domain}",
            "admin_password": "Password123!",
            "receptionist_name": "Desk Host",
            "receptionist_email": f"host@{domain}",
            "receptionist_password": "Password123!",
        },
    )
    assert res.status_code in (200, 201), res.text
    admin_hdr = {"Authorization": f"Bearer {res.json()['access_token']}"}
    host_tok = client.post(
        "/api/auth/login",
        json={"email": f"host@{domain}", "password": "Password123!"},
    ).json()["access_token"]
    host_hdr = {"Authorization": f"Bearer {host_tok}"}
    return admin_hdr, host_hdr


def _paise(val_inr: float) -> int:
    return int((Decimal(str(val_inr)) * 100).quantize(Decimal("1"), rounding=ROUND_HALF_UP))


def test_operations_floorplan_waitlist_reservations_layout_notifications(tmp_path: Path) -> None:
    app = _make_app(tmp_path, "ops.db")
    with TestClient(app) as client:
        admin_hdr, host_hdr = _setup_workspace(client)

        # 1. Multi-camera creation & RBAC guard
        r_host_cam = client.post(
            "/api/cameras",
            headers=host_hdr,
            json={"name": "Illegal Cam", "zone": "Main Dining", "source_type": "demo", "stream_url": "demo://main"},
        )
        assert r_host_cam.status_code == 403

        cam_main = client.post(
            "/api/cameras",
            headers=admin_hdr,
            json={
                "name": "Main Hall Cam",
                "zone": "Main Dining",
                "source_type": "rtsp",
                "stream_url": "rtsp://operator:TopSecret99@192.168.10.20:554/stream1",
                "fps_target": 4.0,
            },
        )
        assert cam_main.status_code == 201, cam_main.text
        cam_id = cam_main.json()["id"]
        assert "TopSecret99" not in json.dumps(cam_main.json())
        assert "***" in cam_main.json()["masked_stream_url"]

        cam_patio = client.post(
            "/api/cameras",
            headers=admin_hdr,
            json={"name": "Patio Cam", "zone": "Patio", "source_type": "demo", "stream_url": "demo://patio"},
        )
        assert cam_patio.status_code == 201
        assert len(client.get("/api/cameras", headers=host_hdr).json()) == 2

        # 2. Table creation validation: invalid camera_id rejected (404), duplicate table_number rejected (409)
        bad_cam_tbl = client.post(
            "/api/tables",
            headers=admin_hdr,
            json={"table_number": "T99", "capacity": 4, "zone": "Main Dining", "camera_id": "cam_missing"},
        )
        assert bad_cam_tbl.status_code == 404

        t1 = client.post(
            "/api/tables",
            headers=admin_hdr,
            json={"table_number": "T1", "capacity": 4, "zone": "Main Dining", "camera_id": cam_id, "floor_x": 15, "floor_y": 20},
        ).json()
        t2 = client.post(
            "/api/tables",
            headers=admin_hdr,
            json={"table_number": "T2", "capacity": 4, "zone": "Main Dining", "camera_id": cam_id, "floor_x": 38, "floor_y": 20},
        ).json()
        t3 = client.post(
            "/api/tables",
            headers=admin_hdr,
            json={"table_number": "T3", "capacity": 2, "zone": "Patio", "camera_id": cam_patio.json()["id"], "floor_x": 65, "floor_y": 20},
        ).json()

        dup_tbl = client.post(
            "/api/tables",
            headers=admin_hdr,
            json={"table_number": " t1 ", "capacity": 6, "zone": "Main Dining"},
        )
        assert dup_tbl.status_code == 409

        # 3. Reservation lifecycle & conflict protection
        res_t1 = client.post(
            "/api/reservations",
            headers=host_hdr,
            json={
                "guest_name": "Meera Nair",
                "party_size": 4,
                "reserved_for": (datetime.now(timezone.utc) + timedelta(hours=1)).isoformat(),
                "table_id": t1["id"],
                "preferred_zone": "Main Dining",
            },
        )
        assert res_t1.status_code == 201
        # Assigned AVAILABLE table becomes RESERVED
        assert client.get("/api/tables", headers=host_hdr).json()[0]["status"] == "RESERVED"

        # Waitlist walk-in cannot be seated onto RESERVED T1 (409 Conflict)
        wl_walkin = client.post(
            "/api/waitlist",
            headers=host_hdr,
            json={"guest_name": "Walkin Duo", "party_size": 2, "preferred_zone": "Any"},
        ).json()
        r_conflict = client.post(
            f"/api/waitlist/{wl_walkin['id']}/seat",
            headers=host_hdr,
            json={"table_id": t1["id"]},
        )
        assert r_conflict.status_code == 409

        # Seat Walkin Duo onto AVAILABLE T2 -> succeeds and marks T2 OCCUPIED
        r_seat_ok = client.post(
            f"/api/waitlist/{wl_walkin['id']}/seat",
            headers=host_hdr,
            json={"table_id": t2["id"]},
        )
        assert r_seat_ok.status_code == 200
        assert r_seat_ok.json()["status"] == "SEATED"

        # Another reservation cannot be seated onto already-OCCUPIED T2 (409 Conflict)
        res_t2 = client.post(
            "/api/reservations",
            headers=host_hdr,
            json={
                "guest_name": "Conflict Party",
                "party_size": 4,
                "reserved_for": (datetime.now(timezone.utc) + timedelta(hours=2)).isoformat(),
                "table_id": t2["id"],
            },
        ).json()
        r_res_conflict = client.patch(
            f"/api/reservations/{res_t2['id']}",
            headers=host_hdr,
            json={"status": "SEATED"},
        )
        assert r_res_conflict.status_code == 409

        # Seat valid Meera Nair reservation onto RESERVED T1 -> OCCUPIED, and repeat transition rejects (400)
        r_res_seat = client.patch(
            f"/api/reservations/{res_t1.json()['id']}",
            headers=host_hdr,
            json={"status": "SEATED"},
        )
        assert r_res_seat.status_code == 200
        assert r_res_seat.json()["status"] == "SEATED"

        r_res_repeat = client.patch(
            f"/api/reservations/{res_t1.json()['id']}",
            headers=host_hdr,
            json={"status": "CANCELLED"},
        )
        assert r_res_repeat.status_code == 400

        # Cancel conflict reservation leaves T2 untouched, test NEEDS_CLEANING -> AVAILABLE on T3
        r_clean = client.post(
            f"/api/tables/{t3['id']}/status",
            headers=host_hdr,
            json={"status": "NEEDS_CLEANING", "notes": "Manual check"},
        )
        assert r_clean.status_code == 200 and r_clean.json()["status"] == "NEEDS_CLEANING"
        r_avail = client.post(
            f"/api/tables/{t3['id']}/status",
            headers=host_hdr,
            json={"status": "AVAILABLE", "notes": "Sanitized"},
        )
        assert r_avail.status_code == 200 and r_avail.json()["status"] == "AVAILABLE"

        # 4. Autonomous table joining & separation integration via CV telemetry endpoint (/api/cv/layout-update)
        cv_hdr = {"X-CV-Token": "phase5-ext-cv-secret"}
        now_ev = datetime.now(timezone.utc).isoformat()
        join_ev = client.post(
            "/api/cv/layout-update",
            headers=cv_hdr,
            json={
                "camera_id": cam_id,
                "timestamp": now_ev,
                "logical_tables": [
                    {
                        "logical_id": "T1+T2",
                        "physical_ids": ["T1", "T2"],
                        "is_merged": True,
                        "layout_state": "JOINED",
                        "floor_x": 25.0,
                        "floor_y": 20.0,
                        "floor_w": 28.0,
                        "floor_h": 14.0,
                        "capacity": 8,
                        "detected_people_count": 7,
                    },
                ],
                "events": [
                    {
                        "event_type": "TABLE_JOINED",
                        "logical_id": "T1+T2",
                        "physical_ids": ["T1", "T2"],
                        "details": {"reason": "Autonomous merge detected T1+T2"},
                    }
                ],
            },
        )
        assert join_ev.status_code == 200, join_ev.text

        sep_ev = client.post(
            "/api/cv/layout-update",
            headers=cv_hdr,
            json={
                "camera_id": cam_id,
                "timestamp": (datetime.now(timezone.utc) + timedelta(seconds=5)).isoformat(),
                "logical_tables": [
                    {
                        "logical_id": "T1",
                        "physical_ids": ["T1"],
                        "is_merged": False,
                        "layout_state": "ACTIVE",
                        "floor_x": 15.0,
                        "floor_y": 20.0,
                        "floor_w": 12.0,
                        "floor_h": 12.0,
                        "capacity": 4,
                        "detected_people_count": 0,
                    },
                    {
                        "logical_id": "T2",
                        "physical_ids": ["T2"],
                        "is_merged": False,
                        "layout_state": "ACTIVE",
                        "floor_x": 38.0,
                        "floor_y": 20.0,
                        "floor_w": 12.0,
                        "floor_h": 12.0,
                        "capacity": 4,
                        "detected_people_count": 0,
                    },
                ],
                "events": [
                    {
                        "event_type": "TABLE_SEPARATED",
                        "logical_id": "T1",
                        "physical_ids": ["T1", "T2"],
                        "details": {"reason": "Autonomous separation detected"},
                    }
                ],
            },
        )
        assert sep_ev.status_code == 200, sep_ev.text

        notifs = client.get("/api/notifications", headers=host_hdr).json()
        assert len(notifs) >= 1
        layout_ev = client.get("/api/tables/layout-events", headers=host_hdr).json()
        ev_types = {e["event_type"] for e in layout_ev}
        assert "TABLE_JOINED" in ev_types and "TABLE_SEPARATED" in ev_types


def test_pos_billing_decimal_gst_refunds_idempotency_and_invalid_table(tmp_path: Path) -> None:
    app = _make_app(tmp_path, "billing.db")
    with TestClient(app) as client:
        admin_hdr, host_hdr = _setup_workspace(client)
        tbl = client.post(
            "/api/tables",
            headers=admin_hdr,
            json={"table_number": "T5", "capacity": 4, "zone": "Main Dining"},
        ).json()

        # 1. Invalid table_id rejected with 404 (no dangling foreign key)
        r_bad_tbl = client.post(
            "/api/intelligence/bills",
            headers=host_hdr,
            json={
                "table_id": "tbl_nonexistent",
                "items": [{"item_name": "Masala Dosa", "category": "Mains", "quantity": 1, "unit_price_inr": 180.0}],
            },
        )
        assert r_bad_tbl.status_code == 404

        # 2. Exact Decimal integer-paise arithmetic:
        # 2 * 349.50 = 699.00; 1 * 125.75 = 125.75 => gross = 824.75 (82475 paise)
        # discount = 100.25 (10025 paise) => taxable = 724.50 (72450 paise)
        # 5% tax = 724.50 * 0.05 = 36.225 -> ROUND_HALF_UP = 36.23 (3623 paise)
        # net = 724.50 + 36.23 = 760.73
        r_bill1 = client.post(
            "/api/intelligence/bills",
            headers=host_hdr,
            json={
                "table_id": tbl["id"],
                "party_size": 3,
                "items": [
                    {"item_name": "Paneer Tikka", "category": "Starters", "quantity": 2, "unit_price_inr": 349.50},
                    {"item_name": "Filter Coffee", "category": "Beverages", "quantity": 1, "unit_price_inr": 125.75},
                ],
                "discount_inr": 100.25,
                "tax_rate_pct": 5.0,
                "payment_method": "UPI",
                "mark_table_needs_cleaning": True,
                "customer": {
                    "customer_name": "Arjun Mehta",
                    "phone": "+91 98201-44556",
                    "age_group": "25_39",
                    "consent_granted": True,
                },
            },
        )
        assert r_bill1.status_code == 201, r_bill1.text
        b1 = r_bill1.json()
        assert b1["gross_inr"] == 824.75
        assert b1["discount_inr"] == 100.25
        assert b1["tax_inr"] == 36.23
        assert b1["net_inr"] == 760.73
        assert b1["table_number"] == "T5"
        cust_id = b1["customer_id"]
        assert cust_id is not None

        # Check table automatically moved to NEEDS_CLEANING after settlement
        assert client.get("/api/tables", headers=host_hdr).json()[0]["status"] == "NEEDS_CLEANING"

        # 3. Discount exceeding gross is safely clamped to gross (zero tax, zero net) + test all remaining payment methods
        for pm in ("CARD", "CASH", "WALLET"):
            r_pm = client.post(
                "/api/intelligence/bills",
                headers=host_hdr,
                json={
                    "items": [{"item_name": "Lassi", "category": "Beverages", "quantity": 1, "unit_price_inr": 100.0}],
                    "discount_inr": 500.0 if pm == "CARD" else 0.0,
                    "tax_rate_pct": 18.0,
                    "payment_method": pm,
                },
            )
            assert r_pm.status_code == 201
            if pm == "CARD":
                assert r_pm.json()["discount_inr"] == 100.0
                assert r_pm.json()["tax_inr"] == 0.0
                assert r_pm.json()["net_inr"] == 0.0
            else:
                assert r_pm.json()["tax_inr"] == 18.0
                assert r_pm.json()["net_inr"] == 118.0

        # 4. POS idempotency by pos_external_id (Admin-only endpoint -> host rejected 403)
        imp_payload = {
            "pos_external_id": "PETPOOJA_INV_7781",
            "pos_source": "Petpooja",
            "table_id": tbl["id"],
            "items": [{"item_name": "Biryani", "category": "Mains", "quantity": 1, "unit_price_inr": 350.0}],
            "tax_rate_pct": 5.0,
            "payment_method": "CARD",
        }
        assert client.post("/api/intelligence/pos/import", headers=host_hdr, json=imp_payload).status_code == 403
        imp1 = client.post("/api/intelligence/pos/import", headers=admin_hdr, json=imp_payload)
        assert imp1.status_code == 201, imp1.text
        bills_count_before = client.get(
            "/api/intelligence/bills", headers=admin_hdr, params={"period": "this_month", "data_scope": "genuine"}
        ).json()["total"]

        imp2 = client.post("/api/intelligence/pos/import", headers=admin_hdr, json=imp_payload)
        assert imp2.status_code in (200, 201), imp2.text
        assert imp2.json()["id"] == imp1.json()["id"]
        bills_count_after = client.get(
            "/api/intelligence/bills", headers=admin_hdr, params={"period": "this_month", "data_scope": "genuine"}
        ).json()["total"]
        assert bills_count_after == bills_count_before

        # 5. Partial refund -> excess refund rejected -> full remaining refund removes voided visit from customer total_visits!
        r_ref_over = client.post(
            f"/api/intelligence/bills/{b1['id']}/refund",
            headers=admin_hdr,
            json={"refund_amount_inr": 800.0, "reason": "Too high"},
        )
        assert r_ref_over.status_code == 400

        r_ref_partial = client.post(
            f"/api/intelligence/bills/{b1['id']}/refund",
            headers=admin_hdr,
            json={"refund_amount_inr": 200.73, "reason": "Spill compensation"},
        )
        assert r_ref_partial.status_code == 200
        assert r_ref_partial.json()["payment_status"] == "PARTIAL_REFUND"
        assert r_ref_partial.json()["refund_inr"] == 200.73

        prof_mid = client.get(f"/api/intelligence/customers/{cust_id}", headers=admin_hdr).json()
        assert prof_mid["customer"]["total_visits"] == 1
        assert prof_mid["customer"]["total_spent_inr"] == 560.0

        r_ref_full = client.post(
            f"/api/intelligence/bills/{b1['id']}/refund",
            headers=admin_hdr,
            json={"refund_amount_inr": 560.0, "reason": "Full void"},
        )
        assert r_ref_full.status_code == 200
        assert r_ref_full.json()["payment_status"] == "REFUNDED"
        assert r_ref_full.json()["refund_inr"] == 760.73

        prof_after_void = client.get(f"/api/intelligence/customers/{cust_id}", headers=admin_hdr).json()
        assert prof_after_void["customer"]["total_visits"] == 0
        assert prof_after_void["customer"]["total_spent_inr"] == 0.0
        assert prof_after_void["customer"]["first_visit_at"] is None
        assert prof_after_void["customer"]["last_visit_at"] is None


def test_customer_consent_loyalty_tiers_bi_isolation_and_demo_reset(tmp_path: Path) -> None:
    db_path = tmp_path / "bi_integrity.db"
    cfg = Settings(
        app_env="test",
        sqlite_path=str(db_path),
        jwt_secret_key="phase5-ext-jwt-secret-key-at-least-32-bytes",
        credential_encryption_key="AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA=",
        cv_ingest_token="phase5-ext-cv-secret",
    )
    app = create_app(cfg)
    with TestClient(app) as client:
        admin_hdr, host_hdr = _setup_workspace(client)

        # Configure clean loyalty tier thresholds: 1=New, 2-3=Occasional, 4-5=Regular, >=6=Frequent
        r_cfg = client.patch(
            "/api/intelligence/loyalty-config",
            headers=admin_hdr,
            json={"occasional_min": 2, "regular_min": 4, "frequent_min": 6, "dormant_days": 30},
        )
        assert r_cfg.status_code == 200, r_cfg.text

        # Genuine returning consented guest Priya Sharma
        for i in range(4):
            r = client.post(
                "/api/intelligence/bills",
                headers=host_hdr,
                json={
                    "items": [{"item_name": "Thali", "category": "Mains", "quantity": 1, "unit_price_inr": 400.0}],
                    "tax_rate_pct": 5.0,
                    "payment_method": "UPI",
                    "customer": {
                        "customer_name": "Priya Sharma",
                        "phone": "+91 98111-22334" if i % 2 == 0 else "9811122334",
                        "age_group": "25_39" if i == 0 else None,
                        "consent_granted": True,
                    },
                },
            )
            assert r.status_code == 201

        # Anonymous guest (consent_granted=False) NEVER creates profile or infers age
        r_anon = client.post(
            "/api/intelligence/bills",
            headers=host_hdr,
            json={
                "items": [{"item_name": "Chai", "category": "Beverages", "quantity": 2, "unit_price_inr": 50.0}],
                "tax_rate_pct": 5.0,
                "payment_method": "CASH",
                "customer": {"customer_name": "No Consent", "phone": "9999900000", "consent_granted": False},
            },
        )
        assert r_anon.status_code == 201
        assert r_anon.json()["customer_id"] is None
        assert r_anon.json()["recorded_age_group"] is None

        # Phone lookup works regardless of +91 formatting
        lookup = client.get("/api/intelligence/customers/lookup", headers=host_hdr, params={"phone": "9811122334"}).json()
        assert lookup["found"] is True
        assert lookup["customer"]["full_name"] == "Priya Sharma"
        assert lookup["customer"]["total_visits"] == 4
        assert lookup["customer"]["loyalty_tier"] == "Regular"
        cust_id = lookup["customer"]["id"]

        # No duplicate customer rows created for Priya (Receptionist restricted from browsing full DB: 403)
        assert client.get("/api/intelligence/customers", headers=host_hdr, params={"data_scope": "genuine"}).status_code == 403
        cust_list = client.get("/api/intelligence/customers", headers=admin_hdr, params={"data_scope": "genuine"}).json()
        assert cust_list["total"] == 1

        ov_pre_withdraw = client.get(
            "/api/intelligence/overview", headers=admin_hdr, params={"period": "this_month", "data_scope": "genuine"}
        ).json()
        assert ov_pre_withdraw["customer_metrics"]["anonymous_transactions"] == 1
        assert ov_pre_withdraw["customer_metrics"]["active_identified_customers"] == 1

        # Withdraw consent -> anonymizes PII, unlinks bills (now 5 anonymous), keeps net revenue intact (1785)
        w = client.post(
            f"/api/intelligence/customers/{cust_id}/withdraw-consent",
            headers=admin_hdr,
            json={"reason": "Customer requested deletion"},
        )
        assert w.status_code == 200
        assert w.json()["anonymized"] is True
        assert w.json()["consent_status"] == "WITHDRAWN"
        assert w.json()["unlinked_bills_retained_for_accounting"] == 4
        withdrawn_lookup = client.get(
            "/api/intelligence/customers/lookup", headers=host_hdr, params={"phone": "9811122334"}
        ).json()
        assert withdrawn_lookup["found"] is False

        ov_real_before = client.get(
            "/api/intelligence/overview", headers=admin_hdr, params={"period": "this_month", "data_scope": "genuine"}
        ).json()
        assert ov_real_before["financial_metrics"]["net_revenue_inr"] == 1785.0
        assert ov_real_before["customer_metrics"]["anonymous_transactions"] == 5

        # Generate synthetic/simulated intelligence data -> isolated from genuine scope
        gen_demo = client.post(
            "/api/intelligence/demo-data/generate",
            headers=admin_hdr,
            json={"months": 3, "customer_count": 500, "seed": 2026, "regenerate": False},
        )
        assert gen_demo.status_code == 200, gen_demo.text
        assert gen_demo.json()["generated_customers"] == 500
        assert gen_demo.json()["generated_total_bills"] > 0
        first_demo_bills = gen_demo.json()["generated_total_bills"]

        # Regenerating with same seed yields identical deterministic counts
        regen_demo = client.post(
            "/api/intelligence/demo-data/generate",
            headers=admin_hdr,
            json={"months": 3, "customer_count": 500, "seed": 2026, "regenerate": True},
        )
        assert regen_demo.status_code == 200, regen_demo.text
        assert regen_demo.json()["generated_total_bills"] == first_demo_bills

        ov_real_during = client.get(
            "/api/intelligence/overview", headers=admin_hdr, params={"period": "this_month", "data_scope": "genuine"}
        ).json()
        assert ov_real_during["financial_metrics"]["net_revenue_inr"] == 1785.0

        ov_sim = client.get(
            "/api/intelligence/overview", headers=admin_hdr, params={"period": "last_3_months", "data_scope": "demo"}
        ).json()
        assert ov_sim["financial_metrics"]["bill_count"] > 0

        # Reset simulated data without confirm=True rejects (400), with confirm=True removes ONLY simulated rows
        assert (
            client.post("/api/intelligence/demo-data/reset", headers=admin_hdr, json={"confirm": False}).status_code
            == 400
        )
        rst = client.post("/api/intelligence/demo-data/reset", headers=admin_hdr, json={"confirm": True})
        assert rst.status_code == 200, rst.text
        ov_real_after = client.get(
            "/api/intelligence/overview", headers=admin_hdr, params={"period": "this_month", "data_scope": "genuine"}
        ).json()
        assert ov_real_after["financial_metrics"]["net_revenue_inr"] == 1785.0
        assert ov_real_after["financial_metrics"]["bill_count"] == 5

    # Verify SQLite foreign-key integrity directly on disk
    with sqlite3.connect(db_path) as conn:
        conn.execute("PRAGMA foreign_keys=ON;")
        fk_violations = conn.execute("PRAGMA foreign_key_check;").fetchall()
        assert fk_violations == [], f"SQLite FK violations found: {fk_violations}"


def test_phase5_ext_security_cross_tenant_and_ws_revocation(tmp_path: Path) -> None:
    app = _make_app(tmp_path, "security_ext.db")
    with TestClient(app) as client:
        # Restaurant A setup
        admin_a, host_a = _setup_workspace(client, "Alpha Bistro", "alpha.test")
        cam_a = client.post(
            "/api/cameras",
            headers=admin_a,
            json={"name": "Alpha Cam", "zone": "Main Dining", "source_type": "demo", "stream_url": "demo://alpha"},
        ).json()
        tbl_a = client.post(
            "/api/tables",
            headers=admin_a,
            json={"table_number": "A1", "capacity": 4, "zone": "Main Dining", "camera_id": cam_a["id"]},
        ).json()

        # Create direct second restaurant B in store & user B to prove cross-tenant isolation
        now_iso = datetime.now(timezone.utc).isoformat()
        rest_b = app.state.store.create_restaurant(
            {
                "id": "rest_beta0001",
                "name": "Beta Grill",
                "zones": ["Main Dining"],
                "occupy_confirm_seconds": 5.0,
                "vacate_confirm_seconds": 12.0,
                "grace_period_seconds": 6.0,
                "auto_needs_cleaning": True,
                "yolo_model": "yolov8s.pt",
                "demo_mode_active": False,
                "created_at": now_iso,
            }
        )
        from backend.app.auth import hash_password

        app.state.store.create_user(
            {
                "id": "usr_beta_admin",
                "restaurant_id": "rest_beta0001",
                "name": "Beta Admin",
                "email": "admin@beta.test",
                "password_hash": hash_password("Password123!"),
                "role": "admin",
                "is_active": True,
                "created_at": now_iso,
            }
        )
        beta_tok = client.post(
            "/api/auth/login", json={"email": "admin@beta.test", "password": "Password123!"}
        ).json()["access_token"]
        beta_hdr = {"Authorization": f"Bearer {beta_tok}"}

        # Cross-tenant attempts by Beta Admin against Alpha resources -> must 404
        assert client.post(
            "/api/tables",
            headers=beta_hdr,
            json={"table_number": "B1", "capacity": 4, "zone": "Main Dining", "camera_id": cam_a["id"]},
        ).status_code == 404

        assert client.post(
            "/api/intelligence/bills",
            headers=beta_hdr,
            json={
                "table_id": tbl_a["id"],
                "items": [{"item_name": "Steak", "category": "Mains", "quantity": 1, "unit_price_inr": 500.0}],
            },
        ).status_code == 404

        # Logout revokes token jti for both HTTP and WS
        assert client.post("/api/auth/logout", headers=host_hdr_from(host_a)).status_code == 200
        assert client.get("/api/tables", headers=host_a).status_code == 401

        raw_host_tok = host_a["Authorization"].split(" ", 1)[1]
        ws_denied = False
        try:
            with client.websocket_connect(f"/ws/live?token={raw_host_tok}") as ws:
                ws.receive_text()
        except Exception:
            ws_denied = True
        assert ws_denied is True


def host_hdr_from(hdr: dict) -> dict:
    return dict(hdr)
