# Phase 5 Extension — Full-System Validation & Optimisation Report

> **Scope & Honesty Statement:** This report documents end-to-end validation and targeted bug remediation across the complete **TablePulse AI** software stack (restaurant operations, POS billing arithmetic, customer privacy/loyalty intelligence, SQLite integrity, RBAC/security boundaries, responsive React UI across 4 viewports, and live CV integration) extending the completed Phase 5 computer vision work ([`docs/phase5-error-analysis.md`](phase5-error-analysis.md) and [`docs/phase5-improvement-report.md`](phase5-improvement-report.md)). All tests executed against isolated temporary SQLite databases (`tmp_path`) and deterministic synthetic camera inputs without modifying `data/tablepulse.db` or claiming real-world production restaurant deployment.

Related documentation:
- [Phase 5 CV Error Analysis](phase5-error-analysis.md)
- [Phase 5 CV Improvement & Ablation Report](phase5-improvement-report.md)
- [Phase 4 Synthetic Validation Report](synthetic-validation-report.md)
- [System Architecture](architecture.md)
- [Pilot Security Runbook](PILOT_SECURITY_RUNBOOK.md)

---

## 1. Executive Summary

- **Total Verified Automated Test Suite:** **`71 passed, 0 failed, 0 skipped`** in `111.20s` across `backend/tests/` and `cv_engine/tests/` (preserving all `62` prior tests, `5` Phase 5 Extension full-system & 4-viewport tests, and `4` new Stage B release-audit regression tests in [`backend/tests/test_release_audit_fixes.py`](../backend/tests/test_release_audit_fixes.py)).
- **Frontend Production Build:** Verified clean TypeScript compilation (`tsc -b`) and Vite bundle (`frontend/dist/`, `2066 modules transformed`, built in `1.77s`).
- **Clean Environment Boot Check:** Verified fresh FastAPI Uvicorn boot against an isolated empty SQLite database (`GET /api/health` -> `ok`), initial `/api/auth/setup`, seeded `500`-customer / `2,111`-bill demo generation, and `PRAGMA foreign_key_check == []` (`0` violations).
- **Stage B Bugs Discovered & Remediated:** See [`docs/final-release-audit.md`](final-release-audit.md) for the complete severity-categorized audit and fixed items (`C-01`..`C-05`, `H-01`..`H-05`, `H-07`..`H-08`, `H-10`..`H-16`, `M-01`..`M-03`, `M-07`).
- **4-Viewport Live UI Audit (`36` page/viewport checks):** `0px` horizontal overflow (`<= 1px`) across all `9` primary pages at `1440x900` (Desktop), `1280x800` (Laptop), `768x1024` (Tablet), and `390x844` (Mobile), with `0` console errors, `0` uncaught `pageerror` exceptions, and `0` unexpected `>= 400` HTTP responses. *(Note: `TableDetailDrawer` mobile status badge wrapping and form error alerts on `ReservationsPage`, `SettingsPage`, `AnalyticsPage`, `WaitlistPage`, `DemoControlBar`, `CameraManagementPage`, and `VideoTestingPage` were hardened directly in Stage B after the audit.)*

---

## 2. Preserved Phase 5 Computer Vision Summary (`PHASE5_ABL` & `PHASE5_PERF`)

All Phase 5 CV code (`cv_engine/detector.py`, `cv_engine/table_detector.py`, `cv_engine/state_machine.py`, `cv_engine/table_tracker.py`) and benchmark results remain completely intact:

| Subsystem | Metric | Phase 4 Baseline (`E0`) | Phase 5 Improved (`E5` YOLO-Only / `E6` Full) |
| :--- | :--- | :---: | :---: |
| **Person Detection (`yolov8s.pt`)** | Precision / Recall / F1 | `91.83% / 93.14% / 92.48%` | **`97.09% / 95.19% / 96.13%`** |
| **Table Segmentation (`yolov8s-seg.pt`)** | Mean Box Recall / Poly Recall@0.50 | `46.63% / 0.16%` | **`63.10% / 52.34%`** (`E5`), **`90.20% / 79.44%`** (`E6`) |
| **Occupancy Estimation (`TemporalOccupancyTracker`)** | Precision / Recall / F1 | `98.59% / 76.40% / 86.09%` | **`98.69% / 82.48% / 89.86%`** |
| **Physical Table Tracking (`TableTracker`)** | Mean IDF1 (`IDSw` / `Frag`) | `59.24%` (`2` / `1`) | `98.47%` (`1` / `3`) (`E5`), **`99.22%` (`0` / `1`)** (`E6`) |
| **Autonomous Layout Events (`SYNTH20`)** | Joins / Separations | `1/4` joins, `1/2` seps | `1/4` / `0/2` (`E5`), **`3/4` / `1/2`** (`E6`) |

---

## 3. Bugs Discovered & Fixes Implemented

| # | Area & Location | Root Cause Discovered | Remediation Implemented & Verified |
| :---: | :--- | :--- | :--- |
| **1** | **Full-Refund Customer Visit Count**<br>[`backend/app/services/customer_svc.py`](../backend/app/services/customer_svc.py#L161-L179) | `recalculate_customer_aggregates()` computed `total_visits = len(bills)` and date bounds across all bills, counting 100%-refunded voided bills (`REFUNDED`) toward customer visit frequency and loyalty tier promotion. | Filtered `active_bills` excluding bills with `payment_status == REFUNDED` or `refund_paise >= net_paise` (when `net_paise > 0`), updating `total_visits`, `total_spent_paise`, `first_visit_at`, and `last_visit_at`. |
| **2** | **Missing Table Foreign-Key Validation in POS Billing**<br>[`backend/app/services/pos_ingestion_svc.py`](../backend/app/services/pos_ingestion_svc.py#L154-L166) | `ingest_bill()` only looked up `payload.table_id` when `table_number` was omitted and never rejected nonexistent or cross-tenant `table_id` values. | Explicitly validates `store.get_table(restaurant_id, payload.table_id)` whenever `payload.table_id` is supplied, returning `404 Not Found` for nonexistent or cross-tenant tables. |
| **3** | **Reservation Seating Conflict & Terminal State Guards**<br>[`backend/app/routers/reservations_router.py`](../backend/app/routers/reservations_router.py#L101-L129) | `update_reservation_status()` allowed seating a reservation onto an already-`OCCUPIED` or `NEEDS_CLEANING` table and allowed mutating terminal (`SEATED`/`CANCELLED`) reservations. | Rejects transitions on non-`UPCOMING` reservations with `400 Bad Request`, and requires `tgt_tbl["status"] in {"AVAILABLE", "RESERVED"}` before seating (`409 Conflict` otherwise). |
| **4** | **Table Creation/Update Validation**<br>[`backend/app/routers/tables_router.py`](../backend/app/routers/tables_router.py#L58-L135) | `create_table()` and `update_table()` neither checked duplicate `table_number` within a restaurant nor verified `camera_id` ownership (allowing `500 IntegrityError` on bad `camera_id` or cross-tenant `camera_id` references). | Validates case-insensitive `table_number` uniqueness per restaurant (`409 Conflict`) and validates `store.get_camera(restaurant_id, camera_id)` (`404 Not Found`). |
| **5** | **Silent Form Error States & E2E Cold-Warmup Timing**<br>[`frontend/src/pages/ReservationsPage.tsx`](../frontend/src/pages/ReservationsPage.tsx), [`frontend/src/pages/SettingsPage.tsx`](../frontend/src/pages/SettingsPage.tsx), [`backend/tests/test_phase4_full_integration.py`](../backend/tests/test_phase4_full_integration.py#L329-L338) | `ReservationsPage` and `SettingsPage` submission handlers lacked `try/catch` UI error alerts (`409`/`400` responses caused unhandled rejections); `test_phase4_full_integration.py` `25s` timeout could miss Loop 2 when cold YOLO warmup skipped Video A's `0..8s` window. | Added accessible `role="alert"` error banners and `try/catch` handling in both React pages, and widened the DOM wait timeout in `test_phase4_full_integration.py` from `25s` to `40s` while keeping every functional assertion intact. |

---

## 4. Subsystem Validation Results (`test_phase5_ext_ops_billing_db.py`)

All `4` backend & database validation suites passed (`4 passed in 2.09s` standalone and within the `67`-test full run):

1. **Restaurant Operations & Layout Coordination (`test_operations_floorplan_waitlist_reservations_layout_notifications`):**
   - Verified multi-camera provisioning (`RTSP` + `Demo`), stream credential masking (`***`, plaintext credentials never serialized), and receptionist rejection (`403 Forbidden`) on `POST /api/cameras`.
   - Verified table creation checks (`404` on unknown `camera_id`, `409` on duplicate `"T1"` / `" t1 "`), waitlist `409 Conflict` on `RESERVED`/`OCCUPIED` tables, reservation `409 Conflict` when seating onto `OCCUPIED` `T2`, `400` rejection on terminal reservation edits, and `NEEDS_CLEANING -> AVAILABLE` transitions.
   - Verified autonomous `TABLE_JOINED` (`T1+T2`) and `TABLE_SEPARATED` ingestion via `POST /api/cv/layout-update` updating floor-plan layout events and generating operator notifications.

2. **POS & Billing Precision (`test_pos_billing_decimal_gst_refunds_idempotency_and_invalid_table`):**
   - Verified `404` rejection on invalid `table_id` (`tbl_nonexistent`).
   - Verified exact `Decimal` integer-paise arithmetic (`ROUND_HALF_UP`): `2 x 349.50 + 1 x 125.75 = 824.75` gross, `100.25` discount -> `724.50` taxable -> `5%` GST (`36.225 -> 36.23`) -> `760.73` net, plus automatic `NEEDS_CLEANING` transition on bill settlement.
   - Verified excess-discount clamping (`discount_inr=500 > gross=100 -> discount=100, tax=0, net=0`), `18%` GST calculation, and all `4` payment methods (`UPI`, `CARD`, `CASH`, `WALLET`).
   - Verified idempotent `/api/intelligence/pos/import` deduplication on `pos_external_id` (`PETPOOJA_INV_7781`) returning identical bill IDs without double-counting revenue.
   - Verified refund boundaries (`400` on excess refund, `PARTIAL_REFUND` preserving `1` visit, full remaining `REFUNDED` resetting customer `total_visits=0`, `total_spent_inr=0.0`, `first_visit_at=None`, `last_visit_at=None`).

3. **Customer Consent, Loyalty Tiers, BI Isolation & SQLite Integrity (`test_customer_consent_loyalty_tiers_bi_isolation_and_demo_reset`):**
   - Verified configurable loyalty tiers (`New`, `Occasional`, `Regular`, `Frequent`), phone normalization (`+91 98111-22334` vs `9811122334`) preventing duplicate customer creation, anonymous bills (`consent_granted=False`) never creating profiles or inferring `age_group`, and receptionist `403` restriction on `/api/intelligence/customers` list browsing (lookup only).
   - Verified DPDP consent withdrawal (`withdraw-consent`) unlinking `4` customer bills cleanly (`anonymous_transactions: 1 -> 5`) while preserving accounting revenue (`₹1,785.00`).
   - Verified seeded synthetic Indian dataset generation (`customer_count=500`, `seed=2026`), deterministic seed regeneration (`generated_total_bills` identical across runs), `genuine` vs `demo` scope isolation, reset confirmation guard (`confirm=False -> 400`), clean simulated-only deletion (`confirm=True`), and `PRAGMA foreign_key_check` returning `[]` (`0` violations).

4. **Security & Access Control (`test_phase5_ext_security_cross_tenant_and_ws_revocation` + `test_phase6_security.py` + `test_phase6_1_remediation.py`):**
   - Verified cross-tenant rejection (`404 Not Found`) when a second restaurant admin attempts to bind a table to Tenant A's `camera_id` or post a bill to Tenant A's `table_id`.
   - Verified immediate `jti` revocation on `POST /api/auth/logout` rejecting subsequent HTTP (`401`) and WebSocket `/ws/live?token=...` connections.
   - Confirmed production database file permissions `data/tablepulse.db*` and `data/.runtime_keys` remain `0o600` (`-rw-------`) and excluded via `.gitignore`.

---

## 5. True Full-Stack Live Chain & 4-Viewport UI Validation (`test_phase5_ext_full_chain_ui.py`)

Executed against genuine isolated Uvicorn + built React Vite Preview (`frontend/dist/`) + headless Playwright Chromium (`1 passed in 19.61s`):

1. **Live Workflow Verified End-to-End Without Mocks:**
   - **Synthetic Camera -> CV Worker -> `/ws/live`:** Generated deterministic dining scene (`E1` seated guest, `E2` free) -> started real `CameraPipelineWorker` -> observed `E1` update **live** to `Occupied` in the floor-plan DOM without page reload.
   - **Waiting List & Conflict Protection:** Added `Ananya Rao` through the Waiting List UI form -> verified `409 Conflict` when seating on CV-occupied `E1` -> seated onto `E2`.
   - **POS Billing -> Table State -> Returning Customer -> BI UI:** Closed Bill 1 (`₹600` gross, `₹50` discount, `5%` GST -> `₹577.50` net, voluntary `25_39` age group + consent) -> observed `E2` switch to `Needs Cleaning` -> clicked `Mark Available` in Table Detail Drawer -> closed returning Bill 2 (`₹420.00` net, normalized phone) -> verified Business Overview (`₹997.50`), Customer Database (`Ananya Rao`, `Occasional`, `Inspect` modal showing `Butter Chicken` + bills), Loyalty breakdown, and Bills & Products tabs.
   - **SQLite Post-Run Check:** `PRAGMA foreign_key_check == []` (`0` violations).

2. **4-Viewport Responsive & Console/HTTP Audit (`36/36` Checks Clean):**

| Page Route / Tab | Desktop (`1440x900`) | Laptop (`1280x800`) | Tablet (`768x1024`) | Mobile (`390x844`) | Horizontal Overflow | Console / Page / HTTP >=400 Errors |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: |
| **Overview** | Pass | Pass | Pass | Pass | `<= 1px` (`0`) | `0 / 0 / 0` |
| **Live Floor Plan** | Pass | Pass | Pass | Pass | `<= 1px` (`0`) | `0 / 0 / 0` |
| **Intelligence** (4 Subtabs) | Pass | Pass | Pass | Pass | `<= 1px` (`0`) | `0 / 0 / 0` |
| **Camera Management** | Pass | Pass | Pass | Pass | `<= 1px` (`0`) | `0 / 0 / 0` |
| **Video Testing** | Pass | Pass | Pass | Pass | `<= 1px` (`0`) | `0 / 0 / 0` |
| **Waiting List** | Pass | Pass | Pass | Pass | `<= 1px` (`0`) | `0 / 0 / 0` |
| **Reservations** | Pass | Pass | Pass | Pass | `<= 1px` (`0`) | `0 / 0 / 0` |
| **Analytics** | Pass | Pass | Pass | Pass | `<= 1px` (`0`) | `0 / 0 / 0` |
| **Settings** | Pass | Pass | Pass | Pass | `<= 1px` (`0`) | `0 / 0 / 0` |

---

## 6. Scientific & Operational Scope Boundary

- **Verified Automatically:** Full software logic, Paise-precision GST arithmetic, customer consent/anonymization, SQLite WAL foreign-key integrity, RBAC/multi-tenant boundaries, IPv4-mapped IPv6 SSRF blocking, restarted Video Sandbox tenant ownership, live autonomous join/split occupancy seeding, synthetic video-to-WebSocket occupancy transitions, and 4-viewport responsive DOM behavior (`71 passed, 0 failed`, clean empty-DB startup verified).
- **Remaining Outside Scope (Not Claimed):** Real-world RTSP CCTV field accuracy (`labelled_real` dataset remains pending physical multi-camera collection), live multi-camera runtime homography fusion via `get_unified_layout()`, full Firestore production query parity beyond SQLite default, and commercial third-party cloud POS webhook credentials (standalone ingestion contracts via `/api/intelligence/pos/import` are verified locally).
