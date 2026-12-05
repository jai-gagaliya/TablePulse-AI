# System Architecture

This document describes the implemented software architecture of **TablePulse AI** across its Computer Vision engine, FastAPI backend, persistence layer, React frontend, and deployment/security boundaries.

---

## 1. Repository Layout

```text
TablePulse-AI/
├── backend/
│   ├── app/
│   │   ├── main.py                  # FastAPI app factory, middleware, /ws/live WebSocket
│   │   ├── config.py                # Pydantic Settings + fail-closed production key checks
│   │   ├── auth.py                  # PBKDF2-SHA256 hashing, JWT + jti revocation, RBAC, LoginRateLimiter
│   │   ├── models.py                # Pydantic request/response schemas & enums
│   │   ├── routers/                 # Modular REST API endpoints (12 routers)
│   │   ├── services/                # Business logic, CV runner, state manager, backup, security
│   │   └── storage/                 # StorageBackend ABC, SQLiteStorage (WAL), FirestoreStorage
│   ├── requirements.txt
│   └── tests/                       # Backend API, E2E, intelligence, & security test suites
├── cv_engine/
│   ├── config.py                    # CVConfig dataclasses from env vars
│   ├── detector.py                  # YOLOPersonDetector (COCO class 0 only)
│   ├── table_detector.py            # TableDetector (YOLO-Seg + contour fallback + dedup)
│   ├── table_tracker.py             # Persistent PhysicalTableTrack + Hungarian bipartite matcher
│   ├── geometry.py                  # 1-to-1 person-to-polygon ROI association & waiter filter
│   ├── state_machine.py             # TemporalOccupancyTracker debouncing FSM
│   ├── layout_intelligence.py       # LayoutStateEngine (join/split/move hysteresis + naming)
│   ├── multi_cam_layout.py          # MultiCameraLayoutCoordinator + physical occupancy attribution
│   ├── stream_manager.py            # OpenCV RTSP/video capture, timeout config, snapshots
│   ├── pipeline.py                  # CameraPipelineWorker + standalone CLI worker
│   └── tests/                       # CV unit, stability, and Phase 4 evaluation tests
├── frontend/                        # React 19 + TypeScript + Vite + Tailwind CSS v4 + Recharts
├── deploy/                          # Reference Nginx & Caddy TLS reverse-proxy configs
├── docs/                            # Architecture, CV pipeline, benchmarks, experiments, security runbook
├── scripts/                         # Local password reset helper & encrypted SQLite backup/restore CLI
├── benchmarks/                      # Benchmark outputs/scripts directory documentation
├── datasets/                        # Dataset inventory & reproducibility documentation
├── start_local.sh                   # Local dual-process dev launcher (FastAPI + Vite)
├── .env.example                     # Safe environment variable template
└── LICENSE
```

---

## 2. Backend Layer (`backend/app/`)

### Application Entry & Middleware ([backend/app/main.py](../backend/app/main.py))
`create_app(settings)` initializes storage, cryptographic vault, state manager, WebSocket hub, in-process CV runner, isolated demo service, and video testing service inside FastAPI's `lifespan` context manager.

Request processing passes through:
1. `ProxyHeadersMiddleware` (`uvicorn.middleware.proxy_headers`), constrained strictly to `TRUSTED_PROXY_IPS` (default `127.0.0.1,::1`) so spoofed `X-Forwarded-For` / `X-Forwarded-Proto` headers from untrusted peers are ignored.
2. `SecurityHeadersMiddleware`, setting `X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`, `Referrer-Policy`, `Permissions-Policy`, `Content-Security-Policy`, and `Strict-Transport-Security` (when `APP_ENV=production` over `https`).
3. `CORSMiddleware` configured via explicit `CORS_ORIGINS`.

### REST Routers (`backend/app/routers/`)
- `auth_router.py`: Workspace bootstrap (`/api/auth/setup`), rate-limited `/api/auth/login`, `/api/auth/logout` (token `jti` revocation), `/api/auth/me`, and Admin staff management (`/api/auth/users`).
- `cameras_router.py`: Camera CRUD with SSRF URL validation, Fernet encryption, stream probing (`/test`), snapshot capture (`/snapshot`), ROI saves, and CV worker lifecycle (`/start`, `/stop`).
- `tables_router.py`: Manual/logical table listing, status overrides (`AVAILABLE`, `OCCUPIED`, `NEEDS_CLEANING`, `RESERVED`), region updates, and deletion.
- `cv_ingest_router.py`: External CV worker telemetry endpoints (`/api/cv/update`, `/api/cv/layout-update`, `/api/cv/camera-health`) authenticated via constant-time `X-CV-Token`.
- `waitlist_router.py` & `reservations_router.py`: Queue management, `waitlist_svc.py` turnover wait-time prediction, walk-in seating (`409` if target table is not `AVAILABLE`), and reservation scheduling.
- `analytics_router.py` & `intelligence_router.py`: Occupancy analytics (`analytics_svc.py`) plus Customer & Business Intelligence (`customer_svc.py`, `pos_ingestion_svc.py`, `intelligence_svc.py`, `intelligence_demo_svc.py`).
- `video_test_router.py`: Admin-only isolated Video Testing sandbox (`/api/video-test/*`) with tenant isolation and 150 MB chunked upload cap.
- `demo_router.py`: Isolated Demo Mode simulation endpoints (`/api/demo/*`).
- `settings_router.py` & `notifications_router.py`: Restaurant timing/YOLO settings and operational notification read/acknowledge APIs.

---

## 3. State Management & Real-Time WebSockets

- **`StateManager` ([backend/app/services/state_manager.py](../backend/app/services/state_manager.py)):**
  - Single source of truth mediating CV inference results, autonomous layout transitions (`apply_autonomous_layout`), manual table actions, occupancy session logging (`occupancy_sessions`), audit events, and waitlist-ready notifications.
  - Throttles camera heartbeat writes to SQLite to avoid write amplification on every frame.
- **`WebSocketManager` ([backend/app/services/ws_manager.py](../backend/app/services/ws_manager.py)):**
  - Tracks active WebSocket connections partitioned by `restaurant_id`.
  - Uses `asyncio.run_coroutine_threadsafe` (`broadcast_threadsafe`) so background CV worker threads publish `table_updated`, `tables_snapshot`, `layout_updated`, `overview_updated`, `camera_health`, `waitlist_updated`, `notification_created`, `cv_overlay`, and `video_test_update` events safely without blocking FastAPI's event loop.
  - Authenticates `/ws/live?token=<jwt>` on handshake by verifying JWT signature, `jti` revocation table, active database user status, and `restaurant_id` membership.

---

## 4. Persistence Layer (`backend/app/storage/`)

`StorageBackend` ([backend/app/storage/base.py](../backend/app/storage/base.py)) defines an abstract repository interface implemented by:
- **`SQLiteStorage` ([backend/app/storage/sqlite_store.py](../backend/app/storage/sqlite_store.py)):** Default zero-dependency backend using `PRAGMA journal_mode=WAL`, foreign-key enforcement, column whitelists on dynamic updates, and `0o600` file permission enforcement on DB, `-wal`, and `-shm` files. Core tables include `restaurants`, `users`, `cameras`, `tables`, `occupancy_sessions`, `waitlist`, `reservations`, `notifications`, `events`, `customers`, `customer_consents`, `bills`, `bill_items`, `intelligence_audit_logs`, and `revoked_tokens`.
- **`FirestoreStorage` ([backend/app/storage/firestore_store.py](../backend/app/storage/firestore_store.py)):** Optional cloud parity adapter (implemented, not tested against live GCP production Firestore).

Encrypted SQLite backups are implemented in [backend/app/services/backup_svc.py](../backend/app/services/backup_svc.py) and [scripts/backup_restore.py](../scripts/backup_restore.py) using SQLite's online `Connection.backup()` API, gzip compression, SHA-256 verification, and Fernet encryption (`BACKUP_ENCRYPTION_KEY`).

---

## 5. Frontend Architecture (`frontend/src/`)

- **State & Realtime Sync (`context/AppContext.tsx`, `api/client.ts`):** Holds authenticated user state, fetches initial tenant snapshots, maintains an authenticated `/ws/live` WebSocket client with auto-reconnect and keepalive pings, and handles `/api/auth/logout`.
- **Views (`pages/` & `components/`):**
  - `AppShell.tsx`: Responsive navigation shell distinguishing Admin vs Receptionist views and `LIVE_CAMERA` / `DEMO` / `DEGRADED` / `IDLE` system modes.
  - `FloorPlanCanvas.tsx` & `TableDetailDrawer.tsx`: Spatial 2D map + mobile card views showing live occupancy, merged logical tables (`T1+T2`), uncertainty flags, seated counts, and table actions.
  - `CameraManagementPage.tsx`: Camera registration, masked stream status, connectivity test, interactive ROI polygon calibration on snapshots, and CV start/stop.
  - `VideoTestingPage.tsx`: Uploaded clip scrubbing, region authoring, YOLO model/sensitivity tuning, dual original-vs-annotated MJPEG-style frame polling, and timeline event inspection.
  - `WaitlistPage.tsx`, `ReservationsPage.tsx`, `AnalyticsPage.tsx`, `IntelligencePage.tsx`, `SettingsPage.tsx`.

---

## 6. Security Boundary Summary

| Concern | Mechanism | Source Reference |
| :--- | :--- | :--- |
| Password Storage | PBKDF2-SHA256, 200,000 iterations, 16-byte random salt | [backend/app/auth.py](../backend/app/auth.py) |
| Session & Revocation | HS256 JWT with UUID `jti`, SQLite `revoked_tokens` table, `/api/auth/logout` | [backend/app/auth.py](../backend/app/auth.py), [auth_router.py](../backend/app/routers/auth_router.py) |
| Brute-Force Protection | Sliding-window `LoginRateLimiter` + constant-time `DUMMY_PASSWORD_HASH` | [backend/app/auth.py](../backend/app/auth.py) |
| Tenant & Role Isolation | Server-side `restaurant_id` scoping + `require_role(UserRole.ADMIN)` | Routers & `StorageBackend` |
| Camera Stream SSRF | Blocks metadata IPs (`169.254.0.0/16`), `file://`, `..` traversal, HTTP private/loopback in prod | [camera_security.py](../backend/app/services/camera_security.py) |
| RTSP Credentials | Fernet encryption at rest (`CREDENTIAL_ENCRYPTION_KEY`) + URL masking in DTOs | [crypto.py](../backend/app/services/crypto.py) |
| Production Secrets | Fail-closed startup validation (`APP_ENV=production`) rejecting missing/placeholder/reused keys | [config.py](../backend/app/config.py) |
