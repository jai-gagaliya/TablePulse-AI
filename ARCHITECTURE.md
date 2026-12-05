# TablePulse AI — Architecture & Verification Log

## System Architecture

```
+-----------------------+       HTTP/WS (JWT)       +-----------------------------------+
|  React + TypeScript   | <=======================> |        FastAPI Backend            |
|  SaaS Dashboard       |                           |  - Auth & RBAC (Admin/Host)       |
|  - Floor Plan         |                           |  - StateManager & Notifications   |
|  - Camera ROI Editor  |                           |  - Waitlist & Analytics Engine    |
|  - Waitlist & Charts  |                           |  - Demo Mode Simulator (Isolated) |
+-----------------------+                           +-----------------+-----------------+
                                                                      ^
                                                                      | HTTP (X-CV-Token)
                                                                      | Table status & ROI config
                                                    +-----------------+-----------------+
                                                    |   Computer Vision Engine          |
                                                    |  - OpenCV RTSP / Video Reader     |
                                                    |  - Ultralytics YOLO Person Det.   |
                                                    |  - Table Polygon Association      |
                                                    |  - Temporal Confirmation FSM      |
                                                    +-----------------------------------+
                                                                      ^
                                                                      | RTSP / IP Camera / Video
                                                    +-----------------+-----------------+
                                                    |   CCTV / Dedicated IP Cameras     |
                                                    +-----------------------------------+
```

## Module Verification Log

### Module 1: Backend Core, Database Schema & Auth (RBAC) — Completed
- Implemented environment-driven `Settings` (`backend/app/config.py`) with zero hardcoded secrets.
- Implemented Fernet RTSP credential encryption & URL masking (`backend/app/services/crypto.py`).
- Implemented `StorageBackend` abstraction with durable SQLite WAL backend (`backend/app/storage/sqlite_store.py`) and optional Firestore adapter (`backend/app/storage/firestore_store.py`).
- Implemented PBKDF2-SHA256 password hashing, JWT auth, and Admin/Receptionist RBAC (`backend/app/auth.py`, `backend/app/routers/auth_router.py`).
- Verified with `pytest backend/tests/test_module1_auth.py` (2/2 passed).

### Module 2: Table Management, Real-Time State Machine, WebSockets & Notifications — Completed
- Implemented `WebSocketManager` with thread-safe broadcast (`backend/app/services/ws_manager.py`).
- Implemented `StateManager` managing table status transitions (`AVAILABLE`, `OCCUPIED`, `NEEDS_CLEANING`, `RESERVED`), occupancy session opening/closing, notification generation, waitlist ready-to-seat alerts, and audit events (`backend/app/services/state_manager.py`).
- Implemented `/api/tables`, `/api/dashboard/overview`, `/api/notifications`, `/api/cv/*`, and `/ws/live` WebSocket endpoint.
- Verified with `pytest backend/tests/` (3/3 passed).

### Module 3: Computer Vision Engine (OpenCV + YOLO + ROI + Temporal FSM) — Completed
- Implemented `YOLOPersonDetector` (COCO class 0 only, no facial recognition) (`cv_engine/detector.py`).
- Implemented polygon ROI association handling seated guests, passing waiters, partial FOV, and lower-body occlusion (`cv_engine/geometry.py`).
- Implemented `TemporalOccupancyTracker` finite state machine (`VACANT`, `CONFIRMING_OCCUPIED`, `OCCUPIED`, `CONFIRMING_VACANT`) (`cv_engine/state_machine.py`).
- Implemented OpenCV RTSP/video probing and `CameraPipelineWorker` (`cv_engine/stream_manager.py`, `cv_engine/pipeline.py`).
- Verified with `pytest cv_engine/tests/test_cv_engine.py` (3/3 passed including real `yolov8n.pt` inference).

### Module 4: Camera Management & Live CV Integration — Completed
- Implemented `/api/cameras` CRUD, Fernet encryption & URL masking, connectivity testing, JPEG snapshot capture, and live `CVRunnerService` start/stop/ROI hot-reload (`backend/app/routers/cameras_router.py`, `backend/app/services/cv_runner.py`).
- Verified end-to-end live CV worker on video stream transitioning table `AVAILABLE` -> `OCCUPIED` via YOLO (`pytest backend/tests/ cv_engine/tests/` — 7/7 passed).

### Module 5: Waiting List, Reservations & Data-Driven Analytics — Completed
- Implemented wait-time prediction engine using live occupancy + historical `occupancy_sessions` durations (`backend/app/services/waitlist_svc.py`).
- Implemented `/api/waitlist`, `/api/reservations`, and `/api/analytics` (real SQLite-derived occupancy %, avg duration, wait times, peak hours, table utilization, daily/weekly/monthly trends).
- Verified with `pytest backend/tests/ cv_engine/tests/` (8/8 passed).

### Module 6: Isolated Demo Mode — Completed
- Implemented `DemoService` and `/api/demo/*` endpoints (`backend/app/services/demo_svc.py`, `backend/app/routers/demo_router.py`) strictly separated from `CVRunnerService` and `YOLOPersonDetector`.
- Seeds 12 sample tables across 4 zones, 2 demo cameras, sample waitlist, reservations, and historical sessions; provides explicit simulation controls (`occupy`, `vacate`, `needs-cleaning`, `camera-disconnect`, `camera-reconnect`, `auto-cycle`) labeled `[DEMO]`.
- Verified with `pytest backend/tests/ cv_engine/tests/` (9/9 passed).

### Module 7: React + TypeScript SaaS Dashboard — Completed
- Built Linear/Stripe-inspired light-mode UI (`frontend/src/`) with React 19, TypeScript, Tailwind CSS v4, Lucide icons, and Recharts.
- Implemented live WebSocket state sync, role-based navigation (Admin vs Receptionist), interactive spatial/grid Floor Plan, native `<dialog>` Table Detail Drawer, Visual Camera Table ROI Editor, Waiting List with clearly labeled predicted wait times, Reservations, Recharts Analytics, Settings, and isolated Demo Mode controls.
- Verified with `tsc -b && vite build` (0 TypeScript errors, bundle built cleanly).

### Module 8: Full-Stack Integration & Documentation — Completed
- Verified all 9 backend and Computer Vision automated tests (`pytest backend/tests/ cv_engine/tests/ -v` — 9/9 passed).
- Verified live running stack end-to-end across Vite (`http://127.0.0.1:5173`) proxying REST and `/ws/live` WebSockets to FastAPI (`http://127.0.0.1:8000`).
- Documented setup, RTSP camera integration, standalone CV worker, Demo Mode, and known limitations in `README.md`.

### Phase 2 & 2A: Engineering Fixes, Video Testing Sandbox & Model Validation — Completed
- Fixed 1-to-1 person-to-table disambiguation, OpenCV non-convex polygon rasterization, inner seated-core + posture-aware waiter filtering (`cv_engine/geometry.py`), configurable `grace_period_seconds` without 2.5s cap (`cv_engine/state_machine.py`), RTSP `cap.grab()` frame draining & FFmpeg timeouts (`cv_engine/stream_manager.py`, `cv_engine/pipeline.py`), thread-safe YOLO initialization (`cv_engine/detector.py`), and `StateManager` SQLite heartbeat throttling + live `cv_active_cameras` in WS broadcasts (`backend/app/services/state_manager.py`).
- Added isolated Admin **Video Testing Sandbox** (`backend/app/services/video_testing_svc.py`, `backend/app/routers/video_test_router.py`, `frontend/src/pages/VideoTestingPage.tsx`) supporting MP4/AVI/MOV/MKV uploads, frame scrubbing, ROI drawing, annotated detection playback, live table states, and transition timelines.
- Verified with `pytest backend/tests/ cv_engine/tests/ -v` (17/17 passed), `npm run build`, multi-model benchmarks (`yolov8n.pt` / `yolov8s.pt` / `yolov8m.pt`), and Playwright visual verification across 1440px, 1280px, 768px, and 390px viewports.

### Phase 3: Stability, Accuracy & Pilot Preparation — Completed
- Fixed mobile system mode visibility (`SystemModeBadge` responsive compact label at `< 640px`), mobile floor plan defaults (`Cards` view on `< 640px` + horizontal scroll for `Floor Map`), and strict `AVAILABLE`-only walk-in table assignment (`WaitlistPage.tsx` + `409 Conflict` server check in `waitlist_router.py`).
- Promoted `yolov8s.pt` as recommended default across `.env.example`, `backend/app/config.py`, `cv_engine/config.py`, and `restaurants.yolo_model` (with SQLite forward migration and Admin Settings selector; no mid-stream live model switching).
- Verified with `pytest backend/tests/ cv_engine/tests/ -v` (20/20 passed), `npm run build`, extended 60s stability suite, `Restoracio_en_Limo_CC_BY_SA_4.0.webm` exploratory validation, and Playwright 4-viewport verification.

### Phases 4, 5, 6 & Final Release Readiness — Canonical Documentation
For the complete architecture, autonomous table tracking & joining/separation pipelines, POS/customer intelligence modules, security hardening, and verified validation reports across later phases, see:
- [`docs/architecture.md`](docs/architecture.md)
- [`docs/cv-pipeline.md`](docs/cv-pipeline.md)
- [`docs/table-layout-intelligence.md`](docs/table-layout-intelligence.md)
- [`docs/phase5-error-analysis.md`](docs/phase5-error-analysis.md)
- [`docs/phase5-improvement-report.md`](docs/phase5-improvement-report.md)
- [`docs/full-system-validation-report.md`](docs/full-system-validation-report.md)
- [`docs/final-release-audit.md`](docs/final-release-audit.md)








