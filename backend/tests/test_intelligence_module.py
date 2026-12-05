"""Comprehensive test suite for Customer & Business Intelligence, Billing, Consent, Migrations, RBAC, and Demo Generator."""

from __future__ import annotations

import sqlite3
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from backend.app.config import Settings
from backend.app.main import create_app
from backend.app.storage.sqlite_store import SQLiteStorage


def _make_app(tmp_path: Path, name: str = "intel.db"):
    cfg = Settings(
        app_env="test",
        sqlite_path=str(tmp_path / name),
        jwt_secret_key="test-jwt-secret-key-at-least-32-bytes-long",
        credential_encryption_key="AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA=",
        cv_ingest_token="cv-secret",
    )
    return create_app(cfg)


def _setup_users(client: TestClient) -> tuple[dict, dict]:
    r = client.post(
        "/api/auth/setup",
        json={
            "restaurant_name": "Spice Symphony",
            "admin_name": "Owner",
            "admin_email": "owner@spice.test",
            "admin_password": "Password123!",
            "receptionist_name": "Host",
            "receptionist_email": "host@spice.test",
            "receptionist_password": "Password123!",
        },
    )
    assert r.status_code in (200, 201), r.text
    admin_hdr = {"Authorization": f"Bearer {r.json()['access_token']}"}
    host_tok = client.post(
        "/api/auth/login",
        json={"email": "host@spice.test", "password": "Password123!"},
    ).json()["access_token"]
    host_hdr = {"Authorization": f"Bearer {host_tok}"}
    return admin_hdr, host_hdr


def test_customer_consent_dedup_profile_and_anonymous_billing(tmp_path: Path) -> None:
    app = _make_app(tmp_path, "cust_bill.db")
    with TestClient(app) as client:
        admin_hdr, host_hdr = _setup_users(client)

        # 1. Cannot create customer profile without explicit consent
        r_no_consent = client.post(
            "/api/intelligence/customers",
            headers=host_hdr,
            json={
                "full_name": "Rohan Kapoor",
                "phone": "9876543210",
                "consent_granted": False,
            },
        )
        assert r_no_consent.status_code == 400

        # 2. Create customer with consent -> normalizes Indian mobile cleanly
        r_cust = client.post(
            "/api/intelligence/customers",
            headers=host_hdr,
            json={
                "full_name": "Rohan Kapoor",
                "phone": "98765 43210",
                "age_group": "25_39",
                "consent_granted": True,
            },
        )
        assert r_cust.status_code == 201, r_cust.text
        cust = r_cust.json()
        assert cust["phone_normalized"] == "+919876543210"
        cust_id = cust["id"]

        # 3. Duplicate prevention for same normalized phone (+91 prefix variation)
        r_dup = client.post(
            "/api/intelligence/customers",
            headers=admin_hdr,
            json={
                "full_name": "Rohan K",
                "phone": "+919876543210",
                "consent_granted": True,
            },
        )
        assert r_dup.status_code == 409

        # 4. Lookup by phone works across formatting variants
        r_lookup = client.get("/api/intelligence/customers/lookup?phone=09876543210", headers=host_hdr)
        assert r_lookup.status_code == 200
        assert r_lookup.json()["found"] is True
        assert r_lookup.json()["customer"]["id"] == cust_id

        # 5. Update customer profile (admin only)
        assert client.patch(
            f"/api/intelligence/customers/{cust_id}",
            headers=host_hdr,
            json={"full_name": "Blocked"},
        ).status_code == 403

        r_upd = client.patch(
            f"/api/intelligence/customers/{cust_id}",
            headers=admin_hdr,
            json={"full_name": "Rohan S. Kapoor", "age_group": "40_59"},
        )
        assert r_upd.status_code == 200
        assert r_upd.json()["full_name"] == "Rohan S. Kapoor"
        assert r_upd.json()["age_group"] == "40_59"

        # 6. Close 2 identified bills via billing endpoint + test POS idempotency
        for idx in range(2):
            rb = client.post(
                "/api/intelligence/bills",
                headers=host_hdr,
                json={
                    "table_number": "T1",
                    "party_size": 2,
                    "items": [
                        {"item_name": "Butter Chicken", "category": "Curries & Mains", "quantity": 1, "unit_price_inr": 450},
                        {"item_name": "Butter Naan", "category": "Breads & Rice", "quantity": 2, "unit_price_inr": 75},
                    ],
                    "discount_inr": 50 if idx == 0 else 0,
                    "tax_rate_pct": 5.0,
                    "payment_method": "UPI",
                    "customer": {
                        "customer_name": "Rohan S. Kapoor",
                        "phone": "9876543210",
                        "consent_granted": True,
                    },
                },
            )
            assert rb.status_code == 201, rb.text

        # Bill 1: gross=600, disc=50 -> taxable=550, tax=27.50 -> net=577.50
        # Bill 2: gross=600, disc=0 -> taxable=600, tax=30.00 -> net=630.00
        # Total spent = 1207.50
        prof = client.get(f"/api/intelligence/customers/{cust_id}", headers=admin_hdr).json()
        assert prof["customer"]["total_visits"] == 2
        assert prof["customer"]["total_spent_inr"] == 1207.5
        assert prof["customer"]["loyalty_tier"] == "Occasional"
        assert prof["frequent_items"][0]["item_name"] in {"Butter Chicken", "Butter Naan"}
        assert len(prof["bills"]) == 2

        # 7. Anonymous billing & age-group-alone MUST NOT create customer profile
        r_anon1 = client.post(
            "/api/intelligence/bills",
            headers=host_hdr,
            json={
                "table_number": "T2",
                "items": [{"item_name": "Masala Chai Pot", "category": "Beverages", "quantity": 2, "unit_price_inr": 110}],
                "tax_rate_pct": 5.0,
                "customer": {
                    "phone": "9998887776",
                    "age_group": "18_24",
                    "consent_granted": False,  # Provided phone & age WITHOUT consent -> remain strictly anonymous!
                },
            },
        )
        assert r_anon1.status_code == 201
        assert r_anon1.json()["customer_id"] is None
        assert r_anon1.json()["recorded_age_group"] == "18_24"

        r_anon2 = client.post(
            "/api/intelligence/bills",
            headers=host_hdr,
            json={
                "table_number": "T3",
                "items": [{"item_name": "Mango Lassi", "category": "Beverages", "quantity": 1, "unit_price_inr": 160}],
                "tax_rate_pct": 5.0,
            },
        )
        assert r_anon2.status_code == 201
        assert r_anon2.json()["customer_id"] is None
        assert r_anon2.json()["recorded_age_group"] is None

        # Only 1 customer exists in DB
        custs = client.get("/api/intelligence/customers", headers=admin_hdr).json()
        assert custs["total"] == 1

        # 8. POS Idempotency check
        pos_payload = {
            "pos_external_id": "EXT-9901",
            "bill_number": "POS-9901",
            "items": [{"item_name": "Dal Makhani", "category": "Curries & Mains", "quantity": 1, "unit_price_inr": 320}],
            "tax_rate_pct": 5.0,
        }
        p1 = client.post("/api/intelligence/pos/import", headers=admin_hdr, json=pos_payload)
        p2 = client.post("/api/intelligence/pos/import", headers=admin_hdr, json=pos_payload)
        assert p1.status_code == 201 and p2.status_code == 201
        assert p1.json()["id"] == p2.json()["id"]

        # 9. RBAC check: receptionist cannot view overview / loyalty / customers / audit
        assert client.get("/api/intelligence/overview", headers=host_hdr).status_code == 403
        assert client.get("/api/intelligence/loyalty", headers=host_hdr).status_code == 403
        assert client.get("/api/intelligence/customers", headers=host_hdr).status_code == 403


def test_age_demographics_refunds_loyalty_and_consent_withdrawal(tmp_path: Path) -> None:
    app = _make_app(tmp_path, "demo_analytics.db")
    with TestClient(app) as client:
        admin_hdr, host_hdr = _setup_users(client)

        # Create 5 customers covering all 5 known age brackets + 1 known customer with 5 visits ("Regular")
        ages = ["UNDER_18", "18_24", "25_39", "40_59", "60_PLUS"]
        cid_frequent = None
        last_bill_id = None
        for i, ag in enumerate(ages):
            phone = f"912345678{i}"
            visits = 5 if i == 2 else 1
            for _ in range(visits):
                rb = client.post(
                    "/api/intelligence/bills",
                    headers=host_hdr,
                    json={
                        "items": [{"item_name": "Paneer Tikka", "category": "Starters & Chaat", "quantity": 1, "unit_price_inr": 300}],
                        "discount_inr": 0,
                        "tax_rate_pct": 5.0,
                        "customer": {
                            "customer_name": f"Guest {i}",
                            "phone": phone,
                            "age_group": ag,
                            "consent_granted": True,
                        },
                    },
                )
                assert rb.status_code == 201
                if i == 2:
                    cid_frequent = rb.json()["customer_id"]
                    last_bill_id = rb.json()["id"]

        # Add 2 anonymous bills with unknown age group
        for _ in range(2):
            rb_anon = client.post(
                "/api/intelligence/bills",
                headers=host_hdr,
                json={
                    "items": [{"item_name": "Jeera Rice", "category": "Breads & Rice", "quantity": 1, "unit_price_inr": 200}],
                    "tax_rate_pct": 5.0,
                },
            )
            assert rb_anon.status_code == 201

        # Apply partial refund on one bill (315 -> refund 100)
        ref = client.post(
            f"/api/intelligence/bills/{last_bill_id}/refund",
            headers=admin_hdr,
            json={"refund_amount_inr": 100, "reason": "Dish delayed"},
        )
        assert ref.status_code == 200
        assert ref.json()["payment_status"] == "PARTIAL_REFUND"
        assert ref.json()["refund_inr"] == 100.0

        ov = client.get("/api/intelligence/overview?period=this_month", headers=admin_hdr).json()
        assert ov["is_simulated"] is False
        assert ov["customer_metrics"]["active_identified_customers"] == 5
        assert ov["customer_metrics"]["anonymous_transactions"] == 2
        assert ov["customer_metrics"]["identified_transactions"] == 9

        # Unique customer age %: 5 known -> strictly 20.0% each, unknown_count=0 on customers
        cust_age = ov["age_demographics"]["by_unique_active_customers"]
        assert cust_age["known_total"] == 5
        assert cust_age["unknown_count"] == 0
        for b in cust_age["buckets"]:
            assert b["pct_of_known"] == 20.0

        # Transaction age %: 9 known bills vs 2 unknown bills -> 25_39 has 5/9 = 55.6%, unknown_count = 2
        tx_age = ov["age_demographics"]["by_transactions"]
        assert tx_age["known_total"] == 9
        assert tx_age["unknown_count"] == 2
        b25 = next(x for x in tx_age["buckets"] if x["code"] == "25_39")
        assert b25["pct_of_known"] == 55.6

        # Financials check: 9 * 300 + 2 * 200 = 3100 gross, 155 tax, 100 refund => 3155.0 net
        fin = ov["financial_metrics"]
        assert fin["gross_sales_inr"] == 3100.0
        assert fin["taxes_inr"] == 155.0
        assert fin["refunds_inr"] == 100.0
        assert fin["net_revenue_inr"] == 3155.0

        # Loyalty & threshold config check
        loy = client.get("/api/intelligence/loyalty?period=this_month", headers=admin_hdr).json()
        assert loy["historical_summary"]["customers_4_6_visits"] == 1
        assert loy["historical_summary"]["tier_distribution"]["Regular"] == 1

        # Past window (last_month) has 0 bills -> confirms date filtering affects all metrics
        ov_last = client.get("/api/intelligence/overview?period=last_month", headers=admin_hdr).json()
        assert ov_last["financial_metrics"]["bill_count"] == 0
        assert ov_last["customer_metrics"]["active_identified_customers"] == 0

        # Withdraw consent -> anonymizes PII cleanly while retaining financial bill total for accounting!
        wd = client.post(
            f"/api/intelligence/customers/{cid_frequent}/withdraw-consent",
            headers=admin_hdr,
            json={"reason": "Guest requested erasure"},
        )
        assert wd.status_code == 200
        assert wd.json()["anonymized"] is True
        assert wd.json()["unlinked_bills_retained_for_accounting"] == 5

        ov_after = client.get("/api/intelligence/overview?period=this_month", headers=admin_hdr).json()
        # Accounting net revenue remains intact (3155.0), identified customer count drops to 4!
        assert ov_after["financial_metrics"]["net_revenue_inr"] == 3155.0
        assert ov_after["customer_metrics"]["active_identified_customers"] == 4


def test_demo_data_generator_seed_reproducibility_and_safe_reset(tmp_path: Path) -> None:
    app = _make_app(tmp_path, "demo_sim.db")
    with TestClient(app) as client:
        admin_hdr, host_hdr = _setup_users(client)

        # Create 1 genuine customer & genuine bill BEFORE demo generation
        g_bill = client.post(
            "/api/intelligence/bills",
            headers=host_hdr,
            json={
                "items": [{"item_name": "Filter Coffee", "category": "Beverages", "quantity": 1, "unit_price_inr": 100}],
                "tax_rate_pct": 5.0,
                "customer": {
                    "customer_name": "Genuine Patron",
                    "phone": "9811122233",
                    "age_group": "25_39",
                    "consent_granted": True,
                },
            },
        )
        assert g_bill.status_code == 201

        # Generate 520 synthetic customers over 3 months with seed 123
        gen1 = client.post(
            "/api/intelligence/demo-data/generate",
            headers=admin_hdr,
            json={"seed": 123, "customer_count": 520, "months": 3, "regenerate": False},
        )
        assert gen1.status_code == 200, gen1.text
        d1 = gen1.json()
        assert d1["status"] == "generated"
        assert d1["generated_customers"] == 520
        assert d1["generated_anonymous_bills"] >= 100
        assert d1["generated_total_bills"] > d1["generated_customers"]

        # Demo overview with data_scope=demo marks is_simulated=True and NEVER mixes the genuine ₹105 Filter Coffee bill!
        ov_demo = client.get("/api/intelligence/overview?period=last_3_months&data_scope=demo", headers=admin_hdr).json()
        assert ov_demo["is_simulated"] is True
        assert ov_demo["data_label"] == "DEMO DATA — SIMULATED"
        assert ov_demo["customer_metrics"]["anonymous_transactions"] > 0

        ov_genuine = client.get("/api/intelligence/overview?period=this_month&data_scope=genuine", headers=admin_hdr).json()
        assert ov_genuine["is_simulated"] is False
        assert ov_genuine["financial_metrics"]["bill_count"] == 1
        assert ov_genuine["financial_metrics"]["net_revenue_inr"] == 105.0

        # Reproducibility: regenerate with same seed 123 produces identical counts & net revenue
        gen2 = client.post(
            "/api/intelligence/demo-data/generate",
            headers=admin_hdr,
            json={"seed": 123, "customer_count": 520, "months": 3, "regenerate": True},
        )
        assert gen2.status_code == 200
        assert gen2.json()["generated_total_bills"] == d1["generated_total_bills"]
        ov_demo2 = client.get("/api/intelligence/overview?period=last_3_months&data_scope=demo", headers=admin_hdr).json()
        assert ov_demo2["financial_metrics"]["net_revenue_inr"] == ov_demo["financial_metrics"]["net_revenue_inr"]

        # Reset requires confirm=true
        assert client.post("/api/intelligence/demo-data/reset", headers=admin_hdr, json={"confirm": False}).status_code == 400

        rst = client.post("/api/intelligence/demo-data/reset", headers=admin_hdr, json={"confirm": True})
        assert rst.status_code == 200
        assert rst.json()["deleted_customers"] == 520

        # Genuine data completely preserved!
        counts = client.get("/api/intelligence/demo-data/status", headers=admin_hdr).json()
        assert counts["demo_customers"] == 0
        assert counts["demo_bills"] == 0
        assert counts["genuine_customers"] == 1
        assert counts["genuine_bills"] == 1


def test_sqlite_migration_preserves_legacy_database(tmp_path: Path) -> None:
    db_file = tmp_path / "legacy.db"
    conn = sqlite3.connect(db_file)
    conn.executescript(
        """
        CREATE TABLE restaurants (
            id TEXT PRIMARY KEY,
            name TEXT NOT NULL,
            zones_json TEXT NOT NULL,
            occupy_confirm_seconds REAL NOT NULL DEFAULT 5.0,
            vacate_confirm_seconds REAL NOT NULL DEFAULT 12.0,
            grace_period_seconds REAL NOT NULL DEFAULT 6.0,
            auto_needs_cleaning INTEGER NOT NULL DEFAULT 1,
            demo_mode_active INTEGER NOT NULL DEFAULT 0,
            created_at TEXT NOT NULL
        );
        CREATE TABLE tables (
            id TEXT PRIMARY KEY, restaurant_id TEXT NOT NULL, table_number TEXT NOT NULL,
            capacity INTEGER NOT NULL, zone TEXT NOT NULL, floor_x REAL NOT NULL,
            floor_y REAL NOT NULL, floor_w REAL NOT NULL, floor_h REAL NOT NULL,
            camera_id TEXT, occupancy_region_json TEXT, status TEXT NOT NULL,
            status_source TEXT NOT NULL, occupied_since TEXT,
            detected_people_count INTEGER NOT NULL DEFAULT 0, last_status_update TEXT NOT NULL,
            notes TEXT NOT NULL DEFAULT ''
        );
        INSERT INTO restaurants (id, name, zones_json, created_at)
        VALUES ('rest_1', 'Legacy Dhaba', '["Main Dining"]', '2026-01-01T00:00:00Z');
        """
    )
    conn.commit()
    conn.close()

    store = SQLiteStorage(str(db_file))
    store.initialize()
    rest = store.get_default_restaurant()
    assert rest is not None
    assert rest["name"] == "Legacy Dhaba"
    cfg = store.get_loyalty_config("rest_1")
    assert cfg["frequent_min"] == 7
    store.close()
