"""Phase 5 Extension — True End-to-End Live Chain & 4-Viewport Playwright UI Audit.

Exercises the complete genuine stack without mocks:
  Synthetic Camera Video -> CV Worker -> /ws/live Table State -> Waitlist Conflict & Seating
  -> Multi-Item GST POS Billing -> Table Needs Cleaning -> Returning Customer Lookup
  -> Business Intelligence Dashboard & All 9 UI Pages across 4 Viewports (1440x900, 1280x800, 768x1024, 390x844).
"""

from __future__ import annotations

import json
import os
import socket
import sqlite3
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Dict, List, Tuple

import pytest

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from datasets.synthetic.generator import (  # noqa: E402
    RestaurantSize,
    SceneConfig,
    SyntheticRestaurantGenerator,
    TableSchedule,
    PersonSchedule,
)
from datasets.synthetic.generator.models import PersonKeyframe, TableKeyframe  # noqa: E402


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def _clean_env(extra: Dict[str, str]) -> Dict[str, str]:
    env = dict(os.environ)
    for k in ("HTTP_PROXY", "HTTPS_PROXY", "http_proxy", "https_proxy", "ALL_PROXY", "all_proxy"):
        env.pop(k, None)
    env.update(extra)
    return env


def _wait_http_ok(url: str, timeout_s: float = 30.0) -> None:
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    deadline = time.time() + timeout_s
    last_err = ""
    while time.time() < deadline:
        try:
            with opener.open(url, timeout=2.0) as resp:
                if 200 <= resp.status < 400:
                    return
        except Exception as exc:  # noqa: BLE001
            last_err = str(exc)
        time.sleep(0.25)
    raise RuntimeError(f"Service at {url} did not become ready within {timeout_s}s: {last_err}")


def test_phase5_ext_complete_chain_and_4viewport_ui_audit(tmp_path: Path) -> None:
    playwright_sync = pytest.importorskip("playwright.sync_api")
    dist_dir = ROOT / "frontend" / "dist"
    if not dist_dir.exists():
        pytest.skip("frontend/dist missing — run `cd frontend && npm run build` first.")

    # 1. Generate deterministic synthetic camera video (P1 seated at T1 throughout; T2 stays empty)
    gen = SyntheticRestaurantGenerator()
    synth_dir = tmp_path / "synthetic_videos"
    scene = SceneConfig(
        scenario_id="P5EXT_live_chain",
        title="Phase 5 Ext Full Chain",
        description="Person seated at E1 while E2 remains free for waitlist seating & POS checkout.",
        restaurant_size=RestaurantSize.SMALL,
        duration_s=12.0,
        fps=4.0,
        seed=505,
        tables=[
            TableSchedule("E1", [TableKeyframe(0.0, 0.28, 0.48, 0.20, 0.27, 0.0, "E1")]),
            TableSchedule("E2", [TableKeyframe(0.0, 0.72, 0.48, 0.20, 0.27, 0.0, "E2")]),
        ],
        people=[
            PersonSchedule(
                "P1",
                0,
                0.16,
                [
                    PersonKeyframe(0.0, 0.28, 0.43, True, "seated", "E1", "E1"),
                    PersonKeyframe(12.0, 0.28, 0.43, True, "seated", "E1", "E1"),
                ],
            )
        ],
    )
    art = gen.generate(scene, synth_dir)

    # 2. Launch genuine isolated Uvicorn + Vite Preview
    api_port = _free_port()
    ui_port = _free_port()
    db_path = tmp_path / "phase5_ext_ui.db"

    backend_env = _clean_env(
        {
            "PYTHONPATH": str(ROOT),
            "APP_ENV": "test",
            "SQLITE_PATH": str(db_path),
            "JWT_SECRET_KEY": "phase5-ext-ui-jwt-secret-key-at-least-32",
            "CREDENTIAL_ENCRYPTION_KEY": "AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA=",
            "BACKUP_ENCRYPTION_KEY": "AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA=",
            "CV_INGEST_TOKEN": "phase5-ext-ui-cv-token",
            "CORS_ORIGINS": f"http://127.0.0.1:{ui_port},http://localhost:{ui_port}",
            "CV_OCCUPY_CONFIRM_SECONDS": "0.8",
            "CV_VACATE_CONFIRM_SECONDS": "1.2",
            "CV_GRACE_PERIOD_SECONDS": "0.8",
            "CV_TARGET_FPS": "5.0",
        }
    )
    ui_env = _clean_env(
        {
            "VITE_BACKEND_URL": f"http://127.0.0.1:{api_port}",
            "VITE_WS_URL": f"ws://127.0.0.1:{api_port}",
        }
    )

    api_log = (tmp_path / "uvicorn.log").open("w", encoding="utf-8")
    ui_log = (tmp_path / "vite.log").open("w", encoding="utf-8")

    api_proc = subprocess.Popen(
        [sys.executable, "-m", "uvicorn", "backend.app.main:app", "--host", "127.0.0.1", "--port", str(api_port)],
        cwd=str(ROOT),
        env=backend_env,
        stdout=api_log,
        stderr=subprocess.STDOUT,
    )
    ui_proc = subprocess.Popen(
        ["npx", "vite", "preview", "--host", "127.0.0.1", "--port", str(ui_port), "--strictPort"],
        cwd=str(ROOT / "frontend"),
        env=ui_env,
        stdout=ui_log,
        stderr=subprocess.STDOUT,
    )

    try:
        _wait_http_ok(f"http://127.0.0.1:{api_port}/api/auth/bootstrap-status", timeout_s=35.0)
        _wait_http_ok(f"http://127.0.0.1:{ui_port}", timeout_s=25.0)

        with playwright_sync.sync_playwright() as p:
            browser = p.chromium.launch(headless=True)
            context = browser.new_context(viewport={"width": 1440, "height": 900})
            page = context.new_page()

            console_errors: List[str] = []
            page_errors: List[str] = []
            http_errors: List[Tuple[int, str]] = []

            page.on("console", lambda msg: console_errors.append(msg.text) if msg.type == "error" else None)
            page.on("pageerror", lambda err: page_errors.append(str(err)))
            page.on("response", lambda resp: http_errors.append((resp.status, resp.url)) if resp.status >= 400 else None)

            # A. Initial Workspace Setup in UI
            page.goto(f"http://127.0.0.1:{ui_port}", wait_until="networkidle")
            page.fill("#setup-rest", "TablePulse Flagship Dining")
            page.fill("#setup-admin-name", "Operations Director")
            page.fill("#setup-admin-email", "director@flagship.test")
            page.fill("#setup-admin-pw", "StrongPass123!")
            page.click('button:has-text("Initialize Workspace")')

            page.wait_for_selector('h1:has-text("Operations Overview")', timeout=15000)
            page.wait_for_selector('text=Live Sync', timeout=15000)

            token = page.evaluate("() => localStorage.getItem('tablepulse_jwt')")
            assert token

            def api_call(method: str, path: str, body: dict | None = None) -> dict:
                return page.evaluate(
                    """async ({method, path, body, token}) => {
                        const r = await fetch(path, {
                            method,
                            headers: {
                                'Content-Type': 'application/json',
                                'Authorization': 'Bearer ' + token,
                            },
                            body: body ? JSON.stringify(body) : undefined,
                        });
                        const txt = await r.text();
                        return { status: r.status, body: txt ? JSON.parse(txt) : null };
                    }""",
                    {"method": method, "path": path, "body": body, "token": token},
                )

            # Configure fast CV confirmation windows (minimum allowed: 1.0 / 2.0 / 1.0)
            assert api_call(
                "PATCH",
                "/api/settings/restaurant",
                {"occupy_confirm_seconds": 1.0, "vacate_confirm_seconds": 2.0, "grace_period_seconds": 1.0},
            )["status"] == 200

            # Navigate to Live Floor Plan Cards view before CV starts
            page.click('aside nav[aria-label="Primary"] button[aria-label="Live Floor Plan"]')
            page.wait_for_selector('h1:has-text("Live Restaurant Floor Plan")', timeout=10000)
            page.click('button:has-text("Cards")')

            # B. Synthetic Camera -> CV Worker -> /ws/live -> E1 Occupied live in UI!
            cam = api_call(
                "POST",
                "/api/cameras",
                {
                    "name": "Main Synthetic Cam",
                    "zone": "Main Dining",
                    "source_type": "video_file",
                    "stream_url": art["video_path"],
                    "fps_target": 5.0,
                },
            )
            assert cam["status"] == 201
            cam_id = cam["body"]["id"]

            t1 = api_call(
                "POST",
                "/api/tables",
                {
                    "table_number": "E1",
                    "capacity": 4,
                    "zone": "Main Dining",
                    "floor_x": 20,
                    "floor_y": 30,
                    "camera_id": cam_id,
                    "occupancy_region": [
                        {"x": 0.16, "y": 0.28},
                        {"x": 0.40, "y": 0.28},
                        {"x": 0.40, "y": 0.68},
                        {"x": 0.16, "y": 0.68},
                    ],
                },
            )["body"]
            t2 = api_call(
                "POST",
                "/api/tables",
                {
                    "table_number": "E2",
                    "capacity": 4,
                    "zone": "Main Dining",
                    "floor_x": 60,
                    "floor_y": 30,
                    "camera_id": cam_id,
                    "occupancy_region": [
                        {"x": 0.60, "y": 0.28},
                        {"x": 0.84, "y": 0.28},
                        {"x": 0.84, "y": 0.68},
                        {"x": 0.60, "y": 0.68},
                    ],
                },
            )["body"]

            assert api_call("POST", f"/api/cameras/{cam_id}/start-cv")["status"] == 200
            page.locator("button", has_text="E1").filter(has_text="Occupied").wait_for(state="visible", timeout=25000)
            api_call("POST", f"/api/cameras/{cam_id}/stop-cv")

            # C. Waiting List UI: Add Ananya Rao -> busy-table 409 check -> Seat onto E2
            page.click('aside nav[aria-label="Primary"] button[aria-label="Waiting List"]')
            page.wait_for_selector('h1:has-text("Waiting List")', timeout=10000)
            page.fill("#wl-name", "Ananya Rao")
            page.fill("#wl-size", "2")
            page.fill("#wl-phone", "+91 98450-11223")
            page.click('button:has-text("Add to Queue")')
            page.locator('div[aria-label="Active waiting list"] :text("Ananya Rao")').wait_for(
                state="visible", timeout=10000
            )

            wl_rows = api_call("GET", "/api/waitlist")["body"]
            ananya_wl = next(w for w in wl_rows if w["guest_name"] == "Ananya Rao")

            # Direct HTTP check that seating onto CV-occupied E1 is rejected with 409 Conflict
            req_409 = urllib.request.Request(
                f"http://127.0.0.1:{api_port}/api/waitlist/{ananya_wl['id']}/seat",
                data=json.dumps({"table_id": t1["id"]}).encode("utf-8"),
                headers={"Content-Type": "application/json", "Authorization": f"Bearer {token}"},
                method="POST",
            )
            opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
            with pytest.raises(urllib.error.HTTPError) as exc_409:
                opener.open(req_409, timeout=5.0)
            assert exc_409.value.code == 409

            # Seat Ananya Rao onto available E2
            assert api_call("POST", f"/api/waitlist/{ananya_wl['id']}/seat", {"table_id": t2["id"]})["status"] == 200

            # D. Multi-Item Discounted GST POS Bill + Consenting Customer -> Table Needs Cleaning -> Mark Clean via UI Drawer
            # Bill 1: Butter Chicken (420) + 2x Garlic Naan (90) = 600; discount 50 => 550; +5% GST (27.50) => 577.50
            b1 = api_call(
                "POST",
                "/api/intelligence/bills",
                {
                    "table_id": t2["id"],
                    "party_size": 2,
                    "items": [
                        {"item_name": "Butter Chicken", "category": "Mains", "quantity": 1, "unit_price_inr": 420.0},
                        {"item_name": "Garlic Naan", "category": "Breads", "quantity": 2, "unit_price_inr": 90.0},
                    ],
                    "discount_inr": 50.0,
                    "tax_rate_pct": 5.0,
                    "payment_method": "UPI",
                    "mark_table_needs_cleaning": True,
                    "customer": {
                        "customer_name": "Ananya Rao",
                        "phone": "+91 98450-11223",
                        "age_group": "25_39",
                        "consent_granted": True,
                    },
                },
            )
            assert b1["status"] == 201, b1

            page.click('aside nav[aria-label="Primary"] button[aria-label="Live Floor Plan"]')
            page.click('button:has-text("Cards")')
            e2_cleaning = page.locator("button", has_text="E2").filter(has_text="Needs Cleaning")
            e2_cleaning.wait_for(state="visible", timeout=10000)

            # Complete table cleaning in UI Table Detail Drawer
            e2_cleaning.click()
            page.click('button:has-text("Mark Available")')
            page.locator("button", has_text="E2").filter(has_text="Available").wait_for(state="visible", timeout=10000)
            page.keyboard.press("Escape")

            # Returning Customer Second Visit (phone without +91): 400 + 5% = 420.00 -> Total 997.50, 2 visits (Occasional)
            b2 = api_call(
                "POST",
                "/api/intelligence/bills",
                {
                    "table_id": t2["id"],
                    "party_size": 2,
                    "items": [
                        {"item_name": "Butter Chicken", "category": "Mains", "quantity": 1, "unit_price_inr": 350.0},
                        {"item_name": "Masala Chai", "category": "Beverages", "quantity": 1, "unit_price_inr": 50.0},
                    ],
                    "discount_inr": 0.0,
                    "tax_rate_pct": 5.0,
                    "payment_method": "CARD",
                    "customer": {
                        "customer_name": "Ananya Rao",
                        "phone": "9845011223",
                        "consent_granted": True,
                    },
                },
            )
            assert b2["status"] == 201, b2

            # E. Customer History & Business Intelligence UI Verification
            page.click('aside nav[aria-label="Primary"] button[aria-label="Intelligence"]')
            page.wait_for_selector('h1:has-text("Customer & Business Intelligence")', timeout=10000)
            page.wait_for_selector("text=997.5", timeout=10000)

            page.click('button[role="tab"]:has-text("Customer Database")')
            page.wait_for_selector("text=Ananya Rao", timeout=10000)
            page.wait_for_selector("text=Occasional", timeout=5000)
            page.click('button:has-text("Inspect")')
            page.wait_for_selector("text=Butter Chicken", timeout=5000)
            page.keyboard.press("Escape")

            page.click('button[role="tab"]:has-text("Customer Loyalty")')
            page.wait_for_selector("text=Historical Customer Visit Frequency Breakdown", timeout=10000)

            page.click('button[role="tab"]:has-text("Bills & Purchase Analytics")')
            page.wait_for_selector("text=Garlic Naan", timeout=10000)

            # F. Comprehensive 4-Viewport Audit across ALL 9 pages (1440x900, 1280x800, 768x1024, 390x844)
            all_pages = [
                ("Overview", "Operations Overview"),
                ("Live Floor Plan", "Live Restaurant Floor Plan"),
                ("Intelligence", "Customer & Business Intelligence"),
                ("Camera Management", "Camera Management & Table Regions"),
                ("Video Testing", "External Video Testing Sandbox"),
                ("Waiting List", "Waiting List"),
                ("Reservations", "Reservations"),
                ("Analytics", "Operational Analytics"),
                ("Settings", "Restaurant & AI Settings"),
            ]

            for vp_name, vp_size in [
                ("Desktop", {"width": 1440, "height": 900}),
                ("Laptop", {"width": 1280, "height": 800}),
                ("Tablet", {"width": 768, "height": 1024}),
                ("Mobile", {"width": 390, "height": 844}),
            ]:
                page.set_viewport_size(vp_size)
                page.wait_for_timeout(150)
                use_drawer = vp_size["width"] < 1024
                for nav_label, heading_text in all_pages:
                    if use_drawer:
                        page.click('button[aria-label="Open navigation menu"]')
                        drawer = page.locator('div[role="dialog"][aria-label="Navigation menu"]')
                        drawer.wait_for(state="visible", timeout=5000)
                        drawer.locator(f'button:has-text("{nav_label}")').click()
                    else:
                        page.click(f'aside nav[aria-label="Primary"] button[aria-label="{nav_label}"]')
                    page.wait_for_selector(f'h1:has-text("{heading_text}")', timeout=10000)
                    page.wait_for_timeout(180)
                    overflow = page.evaluate("() => document.documentElement.scrollWidth - window.innerWidth")
                    assert overflow <= 1, f"Horizontal overflow on {vp_name} ({nav_label}): {overflow}px"

            assert console_errors == [], f"Console errors observed: {console_errors}"
            assert page_errors == [], f"Uncaught page errors observed: {page_errors}"
            assert http_errors == [], f"Unexpected HTTP >= 400 responses observed: {http_errors}"

            browser.close()
    finally:
        for proc in (ui_proc, api_proc):
            proc.terminate()
            try:
                proc.wait(timeout=8)
            except subprocess.TimeoutExpired:
                proc.kill()
        api_log.close()
        ui_log.close()

    with sqlite3.connect(db_path) as conn:
        conn.execute("PRAGMA foreign_keys=ON;")
        fk_violations = conn.execute("PRAGMA foreign_key_check;").fetchall()
        assert fk_violations == [], f"SQLite FK violations found: {fk_violations}"
