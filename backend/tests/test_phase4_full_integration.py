"""Phase 4 Comprehensive End-to-End Integration & Responsive UI Verification.

Tests the genuine live stack end-to-end without mocks:
1. Synthetic Restaurant Generator -> Real MP4 videos
2. Real Uvicorn FastAPI backend (isolated tmp_path SQLite DB, never touching data/tablepulse.db)
3. Real Vite Preview built React frontend + WebSocket (/ws/live)
4. Playwright headless Chromium user journeys:
   - Workspace admin bootstrap/setup UI
   - Real CameraPipelineWorker(video_file) running synthetic occupancy & layout videos -> /ws/live -> live UI DOM updates without manual reload
   - Waitlist party creation + 409 busy-table conflict check + seating + POS bill closure -> Intelligence KPI update
   - Multi-viewport responsiveness audit (1440x900 desktop, 768x1024 tablet, 390x844 mobile) verifying zero console/page/HTTP errors and zero horizontal overflow
"""

from __future__ import annotations

import json
import os
import socket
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
    get_scenario_by_id,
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


def test_full_stack_synthetic_cv_ws_billing_and_responsive_ui(tmp_path: Path) -> None:
    playwright_sync = pytest.importorskip("playwright.sync_api")
    dist_dir = ROOT / "frontend" / "dist"
    if not dist_dir.exists():
        pytest.skip("frontend/dist missing — run `cd frontend && npm run build` first.")

    # 1. Generate two deterministic synthetic videos into tmp_path
    gen = SyntheticRestaurantGenerator()
    synth_dir = tmp_path / "synthetic_videos"

    # Video A: Diner seated at T1 (0..8.0s) so cold YOLO model warmup never misses initial occupancy, then vacates (8.8..16.0s)
    occ_cfg = SceneConfig(
        scenario_id="E2E_occupancy_lifecycle",
        title="E2E occupancy lifecycle",
        description="P1 seated at T1 then leaves while T2 remains available.",
        restaurant_size=RestaurantSize.SMALL,
        duration_s=16.0,
        fps=4.0,
        seed=404,
        tables=[
            TableSchedule("T1", [TableKeyframe(0.0, 0.28, 0.48, 0.20, 0.27, 0.0, "T1")]),
            TableSchedule("T2", [TableKeyframe(0.0, 0.72, 0.48, 0.20, 0.27, 0.0, "T2")]),
        ],
        people=[
            PersonSchedule(
                "P1",
                0,
                0.16,
                [
                    PersonKeyframe(0.0, 0.28, 0.43, True, "seated", "T1", "T1"),
                    PersonKeyframe(8.0, 0.28, 0.43, True, "seated", "T1", "T1"),
                    PersonKeyframe(8.8, 0.06, 0.14, False, "walking", None, None),
                    PersonKeyframe(16.0, 0.06, 0.14, False, "walking", None, None),
                ],
            )
        ],
    )
    occ_art = gen.generate(occ_cfg, synth_dir)

    # Video B: Deterministic synthetic autonomous table join (2 empty tables slide edge-to-edge and stay joined)
    layout_cfg = SceneConfig(
        scenario_id="E2E_autonomous_join",
        title="E2E autonomous table join",
        description="Two adjacent Patio tables start separate (0..2s) then slide flush together (2.8..12s).",
        restaurant_size=RestaurantSize.SMALL,
        duration_s=12.0,
        fps=4.0,
        seed=405,
        tables=[
            TableSchedule(
                "J1",
                [
                    TableKeyframe(0.0, 0.25, 0.48, 0.20, 0.27, 0.0, "J1"),
                    TableKeyframe(1.5, 0.25, 0.48, 0.20, 0.27, 0.0, "J1"),
                    TableKeyframe(2.6, 0.405, 0.48, 0.20, 0.27, 0.0, "J1+J2"),
                    TableKeyframe(12.0, 0.405, 0.48, 0.20, 0.27, 0.0, "J1+J2"),
                ],
            ),
            TableSchedule(
                "J2",
                [
                    TableKeyframe(0.0, 0.75, 0.48, 0.20, 0.27, 0.0, "J2"),
                    TableKeyframe(1.5, 0.75, 0.48, 0.20, 0.27, 0.0, "J2"),
                    TableKeyframe(2.6, 0.595, 0.48, 0.20, 0.27, 0.0, "J2"),
                    TableKeyframe(12.0, 0.595, 0.48, 0.20, 0.27, 0.0, "J2"),
                ],
            ),
        ],
        people=[],
    )
    layout_art = gen.generate(layout_cfg, synth_dir)

    # 2. Launch isolated backend (Uvicorn) & Vite preview frontend
    api_port = _free_port()
    ui_port = _free_port()
    db_path = tmp_path / "e2e_full_stack.db"

    backend_env = _clean_env(
        {
            "PYTHONPATH": str(ROOT),
            "APP_ENV": "test",
            "SQLITE_PATH": str(db_path),
            "JWT_SECRET_KEY": "phase4-e2e-jwt-secret-key-min-32-chars",
            "CREDENTIAL_ENCRYPTION_KEY": "AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA=",
            "BACKUP_ENCRYPTION_KEY": "AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA=",
            "CV_INGEST_TOKEN": "phase4-e2e-cv-token",
            "CORS_ORIGINS": f"http://127.0.0.1:{ui_port},http://localhost:{ui_port}",
            "CV_OCCUPY_CONFIRM_SECONDS": "0.8",
            "CV_VACATE_CONFIRM_SECONDS": "1.2",
            "CV_GRACE_PERIOD_SECONDS": "0.8",
            "CV_LAYOUT_SCAN_INTERVAL": "0.5",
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

            page.on(
                "console",
                lambda msg: console_errors.append(msg.text) if msg.type == "error" else None,
            )
            page.on("pageerror", lambda err: page_errors.append(str(err)))
            page.on(
                "response",
                lambda resp: http_errors.append((resp.status, resp.url)) if resp.status >= 400 else None,
            )

            # A. Setup workspace through real UI
            page.goto(f"http://127.0.0.1:{ui_port}", wait_until="networkidle")
            page.fill("#setup-rest", "Phase 4 Synthetic Bistro")
            page.fill("#setup-admin-name", "E2E Admin")
            page.fill("#setup-admin-email", "e2e@tablepulse.test")
            page.fill("#setup-admin-pw", "StrongPass123!")
            page.click('button:has-text("Initialize Workspace")')

            page.wait_for_selector('h1:has-text("Operations Overview")', timeout=15000)
            page.wait_for_selector('text=Live Sync', timeout=15000)

            # Navigate to Live Floor Plan (Cards view) and keep browser open (NO reload)
            page.click('aside nav[aria-label="Primary"] button[aria-label="Live Floor Plan"]')
            page.wait_for_selector('h1:has-text("Live Restaurant Floor Plan")', timeout=10000)
            page.click('button:has-text("Cards")')

            # Retrieve JWT from browser localStorage to configure camera + tables via backend API
            token = page.evaluate("() => localStorage.getItem('tablepulse_jwt')")
            assert token, "Expected JWT token after workspace setup"

            def api_call(method: str, path: str, body: dict | None = None) -> dict:
                res = page.evaluate(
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
                return res

            # Tune fast confirmation windows on workspace settings so E2E video transitions cleanly
            patch_res = api_call(
                "PATCH",
                "/api/settings/restaurant",
                {
                    "occupy_confirm_seconds": 1.0,
                    "vacate_confirm_seconds": 2.0,
                    "grace_period_seconds": 1.0,
                },
            )
            assert patch_res["status"] == 200, patch_res

            # B. Synthetic Video A -> CameraPipelineWorker -> /ws/live -> Live React UI DOM!
            cam_res = api_call(
                "POST",
                "/api/cameras",
                {
                    "name": "E2E Occupancy Cam",
                    "zone": "Main Dining",
                    "source_type": "video_file",
                    "stream_url": occ_art["video_path"],
                    "fps_target": 5.0,
                },
            )
            assert cam_res["status"] in (200, 201), cam_res
            cam_id = cam_res["body"]["id"]

            t1_res = api_call(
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
            )
            t2_res = api_call(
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
            )
            assert t1_res["status"] in (200, 201) and t2_res["status"] in (200, 201)
            t1_id = t1_res["body"]["id"]
            t2_id = t2_res["body"]["id"]

            # Live WebSocket should already render E1 & E2 cards without reload!
            e1_card = page.locator("button", has_text="E1").filter(has_text="Main Dining")
            e2_card = page.locator("button", has_text="E2").filter(has_text="Main Dining")
            e1_card.wait_for(state="visible", timeout=10000)
            e2_card.wait_for(state="visible", timeout=10000)

            start_cam = api_call("POST", f"/api/cameras/{cam_id}/start-cv")
            assert start_cam["status"] == 200, start_cam

            # Assert E1 updates LIVE in browser DOM to Occupied via /ws/live (zero manual reload!)
            try:
                e1_occupied = page.locator("button", has_text="E1").filter(has_text="Occupied")
                e1_occupied.wait_for(state="visible", timeout=40000)

                # E2 remains Available; wait for E1 to vacate later in Video A -> Available
                e1_vacated = page.locator("button", has_text="E1").filter(has_text="Available")
                e1_vacated.wait_for(state="visible", timeout=40000)
            except Exception:
                print("\n--- DEBUG /api/tables (Video A) ---", api_call("GET", "/api/tables"))
                print("\n--- DEBUG /api/cameras (Video A) ---", api_call("GET", "/api/cameras"))
                print("\n--- DEBUG uvicorn.log tail ---\n", (tmp_path / "uvicorn.log").read_text(encoding="utf-8")[-3000:])
                raise
            api_call("POST", f"/api/cameras/{cam_id}/stop-cv")

            # C. Controlled Autonomous Layout Video -> CameraPipelineWorker -> Joined card live in UI!
            p42_src = ROOT / "data" / "test_videos" / "phase4_2_join_separate.mp4"
            join_vid_path = str(p42_src) if p42_src.exists() else layout_art["video_path"]
            cam_lay = api_call(
                "POST",
                "/api/cameras",
                {
                    "name": "E2E Autonomous Layout Cam",
                    "zone": "Patio",
                    "source_type": "video_file",
                    "stream_url": join_vid_path,
                    "fps_target": 5.0,
                },
            )
            assert cam_lay["status"] in (200, 201), cam_lay
            cam_lay_id = cam_lay["body"]["id"]
            assert api_call("POST", f"/api/cameras/{cam_lay_id}/start-cv")["status"] == 200

            # Wait for autonomous TABLE_JOINED logical table ("Joined: ...") in live UI DOM
            try:
                joined_card = page.locator("button", has_text="Joined:")
                joined_card.wait_for(state="visible", timeout=35000)
            except Exception:
                print("\n--- DEBUG /api/tables (Video B) ---", api_call("GET", "/api/tables"))
                print("\n--- DEBUG /api/tables/layout-events ---", api_call("GET", "/api/tables/layout-events"))
                print("\n--- DEBUG uvicorn.log tail ---\n", (tmp_path / "uvicorn.log").read_text(encoding="utf-8")[-3000:])
                raise
            api_call("POST", f"/api/cameras/{cam_lay_id}/stop-cv")

            # D. Waitlist conflict (409) + Seating + POS Bill Closing + Intelligence UI
            # Fetch live tables after autonomous join/split and ensure two usable tables exist
            live_tables = api_call("GET", "/api/tables")["body"]
            avail_tables = [t for t in live_tables if t["status"] == "AVAILABLE"]
            while len(avail_tables) < 2:
                idx = len(avail_tables) + 1
                created = api_call(
                    "POST",
                    "/api/tables",
                    {"table_number": f"W{idx}", "capacity": 4, "zone": "Lounge", "floor_x": 15 * idx, "floor_y": 75},
                )
                assert created["status"] in (200, 201), created
                avail_tables.append(created["body"])
            busy_tbl, free_tbl = avail_tables[0], avail_tables[1]
            t1_id = busy_tbl["id"]
            t2_id = free_tbl["id"]
            t2_num = free_tbl["table_number"]

            # Occupy busy_tbl manually so waitlist seat conflict returns 409; keep free_tbl Available
            assert api_call("POST", f"/api/tables/{t1_id}/status", {"status": "OCCUPIED", "detected_people_count": 2})["status"] == 200
            wl_res = api_call(
                "POST",
                "/api/waitlist",
                {"guest_name": "E2E Walkin", "party_size": 3, "preferred_zone": "Main Dining"},
            )
            assert wl_res["status"] in (200, 201), wl_res
            wl_id = wl_res["body"]["id"]

            # Verify busy-table seating conflict via direct API (keeps browser console 100% clean)
            req = urllib.request.Request(
                f"http://127.0.0.1:{api_port}/api/waitlist/{wl_id}/seat",
                data=json.dumps({"table_id": t1_id}).encode("utf-8"),
                headers={"Content-Type": "application/json", "Authorization": f"Bearer {token}"},
                method="POST",
            )
            opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
            with pytest.raises(urllib.error.HTTPError) as exc_info:
                opener.open(req, timeout=5.0)
            assert exc_info.value.code == 409

            # Seat onto Available E2 through UI or API & close POS bill
            seat_ok = api_call("POST", f"/api/waitlist/{wl_id}/seat", {"table_id": t2_id})
            assert seat_ok["status"] == 200, seat_ok

            bill_res = api_call(
                "POST",
                "/api/intelligence/bills",
                {
                    "table_id": t2_id,
                    "table_number": t2_num,
                    "party_size": 3,
                    "items": [
                        {"item_name": "Paneer Tikka", "category": "Starters", "quantity": 2, "unit_price_inr": 300.0},
                    ],
                    "discount_inr": 0.0,
                    "tax_rate_pct": 5.0,
                    "payment_method": "UPI",
                    "mark_table_needs_cleaning": True,
                },
            )
            assert bill_res["status"] == 201, bill_res

            # Verify free_tbl switched to Needs Cleaning in live Floor Plan DOM
            page.locator("button", has_text=t2_num).filter(has_text="Needs Cleaning").wait_for(state="visible", timeout=10000)

            # Navigate to Intelligence UI and verify closed bill revenue (`630` = 600 + 5% tax) reflects cleanly
            page.click('aside nav[aria-label="Primary"] button[aria-label="Intelligence"]')
            page.wait_for_selector("text=630", timeout=10000)

            # E. Multi-Viewport Responsiveness Check across Desktop, Tablet, Mobile
            desktop_tabs = ["Overview", "Live Floor Plan", "Intelligence", "Waiting List", "Reservations", "Analytics", "Settings"]
            for tab in desktop_tabs:
                page.click(f'aside nav[aria-label="Primary"] button[aria-label="{tab}"]')
                page.wait_for_timeout(180)
                overflow = page.evaluate("() => document.documentElement.scrollWidth - window.innerWidth")
                assert overflow <= 1, f"Horizontal overflow on Desktop ({tab}): {overflow}px"

            for vp_name, vp_size in [("Tablet", {"width": 768, "height": 1024}), ("Mobile", {"width": 390, "height": 844})]:
                page.set_viewport_size(vp_size)
                page.wait_for_timeout(150)
                for tab in ["Overview", "Live Floor Plan", "Waiting List", "Intelligence", "Settings"]:
                    page.click('button[aria-label="Open navigation menu"]')
                    drawer = page.locator('div[role="dialog"][aria-label="Navigation menu"]')
                    drawer.wait_for(state="visible", timeout=5000)
                    drawer.locator(f'button:has-text("{tab}")').click()
                    page.wait_for_timeout(200)
                    overflow = page.evaluate("() => document.documentElement.scrollWidth - window.innerWidth")
                    assert overflow <= 1, f"Horizontal overflow on {vp_name} ({tab}): {overflow}px"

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
