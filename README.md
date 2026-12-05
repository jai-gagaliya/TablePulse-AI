# TablePulse AI

**Computer Vision & Intelligent Restaurant Operations Research Platform**

TablePulse AI is a research and software engineering platform built to study real-time restaurant table occupancy estimation, persistent physical table tracking, autonomous layout understanding (dynamic table joining, separation, and relocation), and privacy-aware hospitality analytics.

> **Research & Engineering Context:** This repository is developed for academic learning, technical research, and software engineering portfolio demonstration. While it includes production-style engineering safeguards and modular subsystems, real-world restaurant benchmark datasets and large-scale production validation are documented as planned work rather than completed claims.

---

## Problem Statement

Traditional restaurant floor management systems rely on manual host updates or static, manually calibrated camera regions of interest (ROIs). In practice, dining rooms—especially casual and high-turnover restaurants—frequently rearrange tables:
1. Two or more individual tables (`T1`, `T2`) are pushed together to seat larger parties (`T1+T2`).
2. Combined tables are separated back into individual units (`T1`, `T2`) once the party leaves.
3. Tables shift position or angle during service.
4. Passing staff, temporary guest absences, and partial occlusion introduce false triggers in naive frame-by-frame detectors.

TablePulse AI investigates how combining person detection, instance-level tabletop segmentation, persistent bipartite table tracking, and temporal finite-state filtering enables autonomous floor-plan updates directly from overhead or angled video feeds.

---

## Core Objectives

- **Temporal Occupancy Estimation:** Separate seated guests from passing staff and transient departures using geometric ROI association and per-table confirmation state machines.
- **Persistent Physical Identity Tracking:** Maintain stable table identities (`T1`, `T2`, ...) across motion, partial occlusion, and merged-table configurations without spawning spurious IDs.
- **Autonomous Table-Layout Intelligence:** Detect and temporally confirm table joining (`T1+T2`, `T1+T2+T3`), separation, and relocation, automatically synchronizing logical tables and WebSocket floor plans.
- **Integrated Operations & Intelligence:** Connect live occupancy state to a spatial floor-plan dashboard, waiting-list predictions, reservations, and consent-managed customer & billing analytics.
- **Privacy & Security by Design:** Perform ephemeral frame inference without storing raw CCTV recordings to disk, avoid facial recognition/biometrics, encrypt stored camera URLs, and enforce strict tenant/role isolation.

---

## Main Features

- **Computer Vision Engine (`cv_engine/`):**
  - Person detection via Ultralytics YOLO (`yolov8s.pt` default, configurable `yolov8n.pt` / `yolov8m.pt`) strictly limited to COCO class `0` (`person`).
  - Table detection/segmentation (`yolov8s-seg.pt`, COCO class `60` `dining table` + class `56` `chair` context + OpenCV contour fallback) with nested/overlapping box deduplication.
  - Polygon ROI association supporting non-convex shapes, 1-to-1 person-to-table assignment, seated-core scoring, and posture-aware waiter filtering.
  - Per-table `TemporalOccupancyTracker` FSM (`VACANT`, `CONFIRMING_OCCUPIED`, `OCCUPIED`, `CONFIRMING_VACANT`) with configurable confirmation and grace windows.
  - `TableTracker`, `LayoutStateEngine`, and `MultiCameraLayoutCoordinator` for persistent IDs, edge proximity & collinearity checks, multi-table joining/separation, and multi-camera ID allocation.
- **FastAPI Backend (`backend/app/`):**
  - REST API + authenticated `/ws/live` WebSocket hub (`WebSocketManager` & `StateManager`).
  - PBKDF2-SHA256 authentication, HS256 JWTs with `jti` revocation (`POST /api/auth/logout`), login brute-force rate limiting, and `admin` vs `receptionist` RBAC.
  - Fernet-encrypted RTSP credentials (`CredentialVault`), URL masking, SSRF protections (including IPv4-mapped IPv6 validation), and fail-closed production secret checks.
  - Waiting list wait-time prediction engine (`waitlist_svc.py`), reservation status management (`UPCOMING -> SEATED -> COMPLETED` / `CANCELLED`), and conflict-guarded table seating (`409 Conflict`).
  - Integer-paise (`Decimal` `ROUND_HALF_UP`) POS billing & idempotent import (`/api/intelligence/pos/import`), GST calculation, multi-method payment ledger (`UPI`, `CARD`, `CASH`, `WALLET`), partial/full refunds, and post-settlement `NEEDS_CLEANING` table state transitions (`pos_ingestion_svc.py`).
  - Customer intelligence (`customer_svc.py`, `intelligence_svc.py`) with normalized phone deduplication, DPDP-aligned opt-in consent capture/withdrawal/anonymization, configurable loyalty tiers (`New`, `Occasional`, `Regular`, `Frequent`), and reproducible seeded synthetic dataset simulation (`is_demo = 1`).
  - Encrypted SQLite WAL backup and recovery CLI (`scripts/backup_restore.py`).
  - **Isolated Admin Video Testing Sandbox** (`video_testing_svc.py`, tenant-scoped ownership persisted across restarts) and **Isolated Demo Mode** (`demo_svc.py`, per-tenant auto-cycle isolation).
- **React + TypeScript Dashboard (`frontend/src/`):**
  - Responsive floor-plan map & card views, table detail drawer (with occupancy timer, waitlist quick-seat, and inline POS checkout), visual ROI calibration editor, live annotated video testing sandbox, waiting list, reservations, operational Recharts analytics, and 4-tab customer/business intelligence dashboards.

---

## Technology Stack

| Layer | Technologies |
| :--- | :--- |
| **Computer Vision** | Python 3.9+ (3.11+ recommended for pilot/production), OpenCV (`opencv-python-headless`), Ultralytics YOLOv8 (`yolov8n.pt`, `yolov8s.pt`, `yolov8m.pt`, `yolov8s-seg.pt`), NumPy |
| **Backend API** | FastAPI, Uvicorn, Pydantic v2, PyJWT, `cryptography` (Fernet), SQLite (`WAL` mode; optional Firestore storage adapter) |
| **Frontend UI** | React 19, TypeScript, Vite, Tailwind CSS v4, Recharts, Lucide Icons |
| **Testing & Tooling** | Pytest, FastAPI `TestClient`, Playwright, `pip-audit`, Nginx / Caddy reverse-proxy configs (`deploy/`) |

---

## System Architecture Overview

```text
+-----------------------+      HTTPS / WSS (JWT)     +-----------------------------------+
|  React + TypeScript   | <========================> |          FastAPI Backend          |
|  Operations Dashboard |                            |  - Auth, JWT Revocation & RBAC    |
|  - Spatial Floor Plan |                            |  - StateManager & WebSocketHub    |
|  - Video Test Sandbox |                            |  - Waitlist & Billing Intel       |
|  - Customer Analytics |                            |  - Isolated Demo & Backup Svc     |
+-----------------------+                            +-----------------+-----------------+
                                                                       ^
                                                                       | In-process or HTTP (X-CV-Token)
                                                     +-----------------+-----------------+
                                                     |      Computer Vision Engine       |
                                                     |  - StreamManager (RTSP / Video)   |
                                                     |  - YOLOPersonDetector (Class 0)   |
                                                     |  - TableDetector (YOLO-Seg + CV)  |
                                                     |  - TableTracker & LayoutEngine    |
                                                     |  - Geometry + Temporal Occupancy  |
                                                     +-----------------+-----------------+
                                                                       ^
                                                                       | RTSP / Local Video Upload
                                                     +-----------------+-----------------+
                                                     |   IP Cameras or Video Sandbox     |
                                                     +-----------------------------------+
```

For deeper documentation, see:
- [docs/architecture.md](docs/architecture.md) — 6-layer system architecture diagram, backend/frontend communication, persistence, and security boundaries.
- [docs/table-layout-intelligence.md](docs/table-layout-intelligence.md) — Autonomous table tracking, joining (`T1+T2`), separation, anti-false-merge rules, and occupancy preservation diagram.
- [docs/cv-pipeline.md](docs/cv-pipeline.md) — Detailed walkthrough of the computer vision pipeline and module APIs.
- [docs/model-benchmarks.md](docs/model-benchmarks.md) — Benchmark methodology, measured CPU latency/memory comparisons (`unlabelled_real`), synthetic multi-model accuracy/scaling, and pending `labelled_real` accuracy status.
- [docs/synthetic-validation-report.md](docs/synthetic-validation-report.md) — 20-scenario deterministic synthetic CV evaluation (`SYNTH20`), concurrency scaling (`SCALE`), candid failure analysis, and full-stack Playwright UI verification.
- [docs/phase5-error-analysis.md](docs/phase5-error-analysis.md) — Stage A root-cause error decomposition across table segmentation, person detection, temporal occupancy, and physical tracking.
- [docs/phase5-improvement-report.md](docs/phase5-improvement-report.md) — Phase 5 CV engineering improvements, controlled 8-config ablation matrix, per-scenario regressions, and multi-camera performance trade-offs.
- [docs/full-system-validation-report.md](docs/full-system-validation-report.md) — Phase 5 Extension full-system validation covering operations, integer-paise POS billing, customer consent & BI isolation, SQLite integrity, RBAC/security boundaries, bug fixes, and 4-viewport Playwright validation.
- [docs/final-release-audit.md](docs/final-release-audit.md) — Complete Stage A technical release audit categorized by severity (Critical, High, Medium, Low) across backend, CV engine, frontend, configuration, and documentation.
- [docs/final-demo-guide.md](docs/final-demo-guide.md) — Step-by-step repeatable end-to-end demonstration walkthrough using synthetic scenes and simulated datasets.
- [docs/FINAL_RELEASE_CHECKLIST.md](docs/FINAL_RELEASE_CHECKLIST.md) — Final public GitHub release verification checklist and sign-off status.
- [docs/experiments.md](docs/experiments.md) — Executed synthetic suites and planned empirical experiments.
- [docs/evaluation-methodology.md](docs/evaluation-methodology.md) — Formal metrics (Precision/Recall/F1/IoU/AP, transition latency, IDF1, ID switches) and experimental validity safeguards.
- [docs/dataset.md](docs/dataset.md) — Dataset licensing, splits, annotations, and reproducibility notes.
- [docs/technical-report.md](docs/technical-report.md) — Technical report outline.
- [docs/PILOT_SECURITY_RUNBOOK.md](docs/PILOT_SECURITY_RUNBOOK.md) — Security operations, secret rotation, TLS proxy, and backup/recovery procedures.

---

## Setup Instructions

Detailed step-by-step Mac/local setup is available in [LOCAL_SETUP.md](LOCAL_SETUP.md).

### 1. Environment Configuration
```bash
cp .env.example .env
```
If `.env` is omitted in local `development` mode, `Settings.ensure_runtime_keys()` generates keys automatically into gitignored `data/.runtime_keys` (`0o600`). In `APP_ENV=production`, startup fails closed unless independent environment secrets are configured.

### 2. Python & Node Dependencies
```bash
python3 -m venv .venv
source .venv/bin/activate
pip install --upgrade pip
pip install -r backend/requirements.txt -r cv_engine/requirements.txt

# Required once for running full-stack Playwright browser E2E tests
.venv/bin/playwright install chromium

cd frontend && npm install && cd ..
```

### 3. Run Locally
One-command startup (FastAPI on `127.0.0.1:8000`, Vite dev server on `127.0.0.1:5173`):
```bash
./start_local.sh
```
Or run backend and frontend separately:
```bash
# Terminal 1 (Backend)
env -u HTTP_PROXY -u HTTPS_PROXY -u http_proxy -u https_proxy \
  ULTRALYTICS_AUTOINSTALL=false \
  .venv/bin/uvicorn backend.app.main:app --host 127.0.0.1 --port 8000 --reload

# Terminal 2 (Frontend)
cd frontend && npm run dev
```

*(Note: `data/tablepulse.db` is auto-created and initialized on first launch, presenting the initial Restaurant & Admin Setup screen when empty. Model weights such as `yolov8s.pt` and `yolov8s-seg.pt` are resolved from gitignored `data/models/` and downloaded automatically on first run if not already cached locally.)*

### 4. Repeatable End-to-End Demo
Follow [docs/final-demo-guide.md](docs/final-demo-guide.md) for a step-by-step walkthrough covering Demo Mode, seeded Business Intelligence generation, synthetic video detection, persistent table identity, autonomous joining/separation, waitlist seating conflicts (`409 Conflict`), and GST POS checkout without real CCTV or PII.

---

## Testing Instructions

Run the complete automated backend + computer vision suite (all tests covering CV geometry, temporal FSM, table tracking, layout joining/splitting, multi-camera deduplication, auth, RBAC, multi-tenancy, SSRF, backup/restore, and end-to-end video testing):
```bash
PYTHONPATH=. env -u HTTP_PROXY -u HTTPS_PROXY -u http_proxy -u https_proxy \
  .venv/bin/pytest backend/tests/ cv_engine/tests/ -v
```
Currently observed suite result: **71 passed, 0 failed, 0 skipped** (`backend/tests/` and `cv_engine/tests/`, including synthetic dataset generation, schema validation, Phase 5 CV regression tests, Stage B release-audit security/layout/tracker fixes, and 4-viewport Playwright full-stack UI verification).

Build and verify the frontend production bundle:
```bash
cd frontend && npm run build
```

Run dependency vulnerability scans and reproducible CV benchmarks:
```bash
.venv/bin/pip-audit
cd frontend && npm audit --omit=dev

# Reproducible YOLO speed/RAM & synthetic validation benchmarks (outputs saved in gitignored benchmarks/outputs/)
PYTHONPATH=. .venv/bin/python scripts/benchmarks/run_benchmark.py --config benchmarks/configs/sample_benchmark.json --charts
PYTHONPATH=. .venv/bin/python scripts/evaluation/evaluate_pipeline.py layout-suite
PYTHONPATH=. .venv/bin/python scripts/evaluation/run_synthetic_suite.py
PYTHONPATH=. .venv/bin/python scripts/benchmarks/run_synthetic_scale_benchmark.py
PYTHONPATH=. .venv/bin/python scripts/evaluation/run_phase5_ablations.py
PYTHONPATH=. .venv/bin/python scripts/benchmarks/run_phase5_perf_comparison.py
```

---

## Evaluation Summary (Synthetic vs. Real-World Boundary)

All accuracy, segmentation, tracking, and layout metrics are measured strictly under controlled **`synthetic`** evaluation (`SYNTH20`: `20` parametric scenarios `S01`–`S20`, `780` frames, `seed = 100`) and exploratory **`unlabelled_real`** speed/RAM benchmarks (`Restoracio_en_Limo_CC_BY_SA_4.0.webm`). Ground-truth real-world dining-room accuracy (**`labelled_real`**) remains **`NOT EVALUATED`**:

| Subsystem (Synthetic `SYNTH20`) | Phase 4 Baseline (`E0`) | Phase 5 Improved (`E5` YOLO-Only / `E6` Full) |
| :--- | :---: | :---: |
| **Person Detection (`yolov8s.pt`)** F1 | `92.48%` | **`96.13%`** (`97.09%` P / `95.19%` R) |
| **Table Segmentation (`yolov8s-seg.pt`)** Recall / PolyR@50 | `46.63%` / `0.16%` | **`63.10% / 52.34%`** (`E5`), **`90.20% / 79.44%`** (`E6`) |
| **Occupancy Estimation (`TemporalOccupancyTracker`)** F1 | `86.09%` | **`89.86%`** (`98.69%` P / `82.48%` R) |
| **Physical Table Tracking (`TableTracker`)** IDF1 (`IDSw`) | `59.24%` (`2` switches) | `98.47%` (`1` sw) (`E5`), **`99.22%`** (`0` sw) (`E6`) |
| **Autonomous Join / Separation Events** | `1/4` joins, `1/2` seps | **`3/4` joins, `1/2` seps** (`E6`) |

See [docs/phase5-improvement-report.md](docs/phase5-improvement-report.md) and [docs/model-benchmarks.md](docs/model-benchmarks.md) for full latency/memory scaling across `1`/`2`/`4` concurrent streams and candid regression analysis.

---

## Recommended Portfolio Screenshots

To showcase the live UI clearly in a portfolio or release notes (capture live frames following [docs/final-demo-guide.md](docs/final-demo-guide.md); no fabricated screenshots are committed here):
1. **Operations Overview + Spatial Floor Plan (`OverviewPage` / `LiveFloorPlanPage`):** Live status badges (`AVAILABLE`, `OCCUPIED`, `NEEDS_CLEANING`, `RESERVED`), KPI strip, and `Demo Mode` controls.
2. **External Video Testing Sandbox (`VideoTestingPage`):** Side-by-side original and annotated YOLOv8 person + tabletop polygon frame with live occupancy timeline and `TABLE_JOINED` / `TABLE_SEPARATED` events.
3. **Table Detail Drawer Checkout (`TableDetailDrawer`):** Live duration timer, waiting-list quick seat, GST multi-item bill drawer, and returning customer opt-in consent.
4. **Customer & Business Intelligence (`IntelligencePage`):** Revenue trends chart, returning customer inspection modal (`Customer Database`), loyalty visit buckets, and item/category analytics.

---

## Privacy & Security Considerations

*Engineering safeguards implemented in code (not independently audited or legally certified):*

- **No Facial Recognition or Biometrics:** The CV pipeline filters YOLO strictly to COCO class `0` (`person`) bounding boxes (`YOLOPersonDetector.PERSON_CLASS_ID = 0`) and never runs identity/face recognition.
- **No Continuous CCTV Recording:** Frames are decoded into volatile memory for real-time inference; uploaded test clips exist only in the isolated admin Video Testing sandbox (tenant-owned across restarts).
- **Credential & Database Security:** Camera RTSP credentials are Fernet-encrypted at rest (`CredentialVault`), masked in API responses, protected against SSRF (including IPv4-mapped IPv6 and runtime stream validation), and stored in `0o600` SQLite files with encrypted online backups (`scripts/backup_restore.py`).
- **Consent-Aware Customer Records:** Customer intelligence records support explicit consent capture, consent withdrawal, and PII anonymization without deleting aggregate ledger accounting.

---

## Current Limitations

- **Unlabeled Real-World Benchmark Gap:** Annotated real-world dining-room CCTV accuracy (`labelled_real`) has **not been evaluated**. Autonomous layout logic (`Stage B–H`) and end-to-end join/separation pipelines have been verified strictly on deterministic synthetic geometry sequences (`SYNTH20`) and controlled video clips, with speed/RAM profiling only on an unlabelled CC-BY-SA restaurant clip.
- **Unified Multi-Camera Fusion Not Yet Live-Calibrated:** While `MultiCameraLayoutCoordinator.get_unified_layout()` and spatial transforms exist and pass unit tests (`cv_engine/tests/test_stage_e_multi_cam_layout.py`), unified multi-camera layout fusion across overlapping views is **not yet integrated into live multi-camera CV calibration** inside `CVRunnerService`.
- **2D Normalized Geometry Without Mandatory Homography:** By default, proximity and table area estimation operate in normalized image coordinates `[0..1]`; severe perspective foreshortening across wide-angle lenses degrades metric distance accuracy unless `CameraFloorTransform` / calibrated homography is supplied.
- **Not Commercially Deployed or Independently Certified:** This repository is a research and engineering portfolio platform, not a commercially deployed or independently audited/certified system.
- **Single-Worker Process State:** `LoginRateLimiter` and `VideoTestingService` store active session/limiter state in memory; multi-worker deployment requires externalizing state (e.g., Redis).
- **Python Runtime Constraint on Older macOS Hosts:** Python 3.9 is EOL; security-patched 2026 releases of several Python dependencies require Python `>= 3.10` / `>= 3.11` (see [docs/PILOT_SECURITY_RUNBOOK.md](docs/PILOT_SECURITY_RUNBOOK.md)).
- **Browser Token Transport:** The frontend prototype stores JWTs in `localStorage` and authenticates WebSockets via query parameter rather than `HttpOnly; Secure; SameSite=Strict` cookies.

---

## Future Research Directions

1. **Annotated Multi-Venue Restaurant Benchmark Dataset:** Curate a benchmark dataset covering overhead/angled dining rooms, diverse lighting, tablecloth/material variation, and labeled table join/split events.
2. **Domain Fine-Tuning of Tabletop Segmentation:** Evaluate fine-tuned segmentation/OBB (oriented bounding box) weights against zero-shot COCO `dining table` (`class 60`) weights under heavy plate/tablecloth clutter.
3. **Homography-Aware Ground-Plane Projection:** Estimate camera-to-floor homographies to measure physical metric table spacing (centimeters rather than normalized image units) and automate cross-camera fusion.
4. **Graph-Based Temporal Layout Inference:** Model table adjacency as a dynamic spatio-temporal graph to improve robustness during multi-person occlusion over extended meal durations.

---

## License

Released under the [MIT License](LICENSE).
