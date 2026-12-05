# System Architecture

This document presents the verified technical architecture of **TablePulse AI**, derived directly from the implemented codebase across `cv_engine/`, `backend/app/`, and `frontend/src/`.

> **Scope Note:** Real-time computer vision directly feeds table occupancy, table layout updates, camera health, and the isolated Video Testing sandbox. Waitlist management, reservations, billing ledger analytics, Customer & Business Intelligence, and Demo Mode operate independently through FastAPI REST/storage services without requiring live camera streams.

---

## 1. End-to-End Architecture Diagram

```mermaid
flowchart TB
    %% Layer A: Input Layer
    subgraph L_IN["A. Input Layer"]
        CAM_RTSP["External CCTV / IP Cameras<br/>(RTSP / RTSPS / HTTP Streams)"]
        CAM_CFG["Camera Configuration & Secrets<br/>(cameras_router.py + CredentialVault Fernet + camera_security.py SSRF Guard)"]
        VID_UP["Uploaded Test Videos & Sandbox<br/>(video_test_router.py + data/test_videos/)"]
    end

    %% Layer B: Video Processing Layer
    subgraph L_VP["B. Video Processing Layer (cv_engine/stream_manager.py & pipeline.py)"]
        CAP["open_camera_capture()<br/>(OpenCV FFmpeg TCP + open/read timeouts)"]
        DRAIN["Buffer Drain & Frame Pacing<br/>(CAP_PROP_BUFFERSIZE=1, cap.grab(), cap.retrieve())"]
        SNAP["grab_snapshot_jpeg() & _encode_preview()<br/>(In-memory JPEG previews; no CCTV disk recording)"]
    end

    %% Layer C: Computer Vision Layer
    subgraph L_CV["C. Computer Vision Layer (cv_engine/)"]
        DET_P["YOLOPersonDetector<br/>(detector.py — COCO class 0 person only, no face recognition)"]
        DET_T["TableDetector<br/>(table_detector.py — yolov8s-seg.pt COCO 60 table + 56 chair + contour fallback)"]
        GEOM_T["deduplicate_table_detections()<br/>(Normalized polygons, centroids, orientation_deg)"]
        ASSOC["assign_people_to_tables() & score_person_for_table()<br/>(geometry.py — 1-to-1 match, OpenCV fillPoly, seated-core & posture filter)"]
        FSM["TemporalOccupancyTracker<br/>(state_machine.py — VACANT / CONFIRMING_OCCUPIED / OCCUPIED / CONFIRMING_VACANT)"]
    end

    %% Layer D: Autonomous Layout Intelligence Layer
    subgraph L_LAY["D. Autonomous Layout Intelligence Layer (cv_engine/)"]
        TRK["TableTracker<br/>(table_tracker.py — Hungarian assignment, EMA smoothing, occlusion & composite continuity)"]
        ENG["LayoutStateEngine<br/>(layout_intelligence.py — Edge gap, collinearity, aisle guard, join/split hysteresis)"]
        LOG_ID["Logical Table Synthesis<br/>(T1, T2 ↔ T1+T2, T1+T2+T3 sorted union IDs + expanded polygons)"]
        MULTI["MultiCameraLayoutCoordinator<br/>(multi_cam_layout.py — Global ID allocator, shared_coverage_group dedup, attribute_physical_occupancy)"]
    end

    %% Layer E: Backend & Application Layer
    subgraph L_BE["E. Backend & Application Layer (backend/app/)"]
        FASTAPI["FastAPI App & Security Middleware<br/>(main.py — ProxyHeadersMiddleware, SecurityHeadersMiddleware, CORSMiddleware)"]
        AUTH["Auth, Revocation & RBAC<br/>(auth.py, auth_router.py — PBKDF2-SHA256, HS256 JWT + jti revocation, LoginRateLimiter)"]
        CV_SVC["CVRunnerService & cv_ingest_router.py<br/>(In-process workers + X-CV-Token HTTP ingestion)"]
        VID_SVC["VideoTestingService<br/>(video_testing_svc.py — Tenant-isolated sandbox runs)"]
        STATE["StateManager<br/>(state_manager.py — Occupancy FSM persistence, apply_layout_update, session history preservation)"]
        WS["WebSocketManager<br/>(ws_manager.py — /ws/live tenant-scoped broadcasts)"]
        OPS_SVC["Non-CV Domain & Operations Services<br/>(waitlist_svc.py, reservations, analytics_svc.py, customer_svc.py, pos_ingestion_svc.py, intelligence_svc.py, demo_svc.py, backup_svc.py)"]
        STORE["StorageBackend (base.py)<br/>(SQLiteStorage WAL 0o600 default | FirestoreStorage optional adapter)"]
    end

    %% Layer F: Frontend Layer
    subgraph L_FE["F. Frontend Layer (frontend/src/)"]
        CTX["AppProvider & API Client<br/>(AppContext.tsx, client.ts — Bearer JWT REST + /ws/live client)"]
        UI_LIVE["Live Floor Plan & Monitoring Views<br/>(OverviewPage, LiveFloorPlanPage, FloorPlanCanvas, TableDetailDrawer)"]
        UI_CAM["Camera & Video Sandbox Admin Views<br/>(CameraManagementPage ROI Editor, VideoTestingPage)"]
        UI_OPS["Operational & Business Intelligence Views<br/>(WaitlistPage, ReservationsPage, AnalyticsPage, IntelligencePage, SettingsPage, DemoControlBar)"]
    end

    %% Connections: Input -> Video Processing
    CAM_RTSP --> CAP
    CAM_CFG -->|Decrypted stream URL & FPS config| CAP
    VID_UP -->|Sandbox MP4/AVI/MOV/MKV/WEBM| VID_SVC
    VID_UP -.->|video_file camera mode| CAP

    %% Connections: Video Processing -> CV & Layout
    CAP --> DRAIN
    DRAIN --> DET_P
    DRAIN --> DET_T
    DRAIN --> SNAP

    %% Connections: CV Layer internal
    DET_T --> GEOM_T
    GEOM_T --> TRK
    DET_P --> ASSOC
    DET_P -.->|Person context for aisle guard & attribution| ENG
    TRK --> ENG
    ENG --> LOG_ID
    LOG_ID --> MULTI
    MULTI -->|Updated logical ROIs & per-physical attribution| ASSOC
    ASSOC --> FSM

    %% Connections: CV & Layout -> Backend
    FSM -->|Table occupancy evaluations & person boxes| CV_SVC
    MULTI -->|Logical tables & LayoutEvent diffs| CV_SVC
    CAP -->|Stream health CONNECTED/DISCONNECTED/ERROR| CV_SVC
    CV_SVC --> STATE
    SNAP -.->|On-demand preview JPEG| CAM_CFG

    %% Connections: Video Sandbox isolation
    VID_SVC -->|Runs isolated DET_P, DET_T, MULTI, FSM -> video_test_update| WS

    %% Connections: Backend internal
    FASTAPI --> AUTH
    AUTH --> FASTAPI
    STATE --> STORE
    STATE --> WS
    OPS_SVC --> STORE
    OPS_SVC -.->|Manual table status / waitlist / demo updates| STATE
    CAM_CFG --> STORE

    %% Connections: Backend <-> Frontend
    WS -->|"/ws/live (snapshot, table_updated, layout_updated, tables_snapshot, overview_updated, camera_health, cv_overlay, notification_created, waitlist_updated, video_test_update)"| CTX
    FASTAPI <-->|HTTPS / JSON REST APIs| CTX
    CTX --> UI_LIVE
    CTX --> UI_CAM
    CTX --> UI_OPS
```

---

## 2. Layer-by-Layer Explanation

### A. Input Layer
- **External CCTV / IP Cameras:** Live RTSP, RTSPS, or HTTP camera feeds on the local restaurant network.
- **Camera Configuration & Secrets ([cameras_router.py](../backend/app/routers/cameras_router.py), [crypto.py](../backend/app/services/crypto.py), [camera_security.py](../backend/app/services/camera_security.py)):** Administrators register streams (`rtsp`, `video_file`, or `demo`). Stream URLs are validated by `validate_camera_stream_url()` to block cloud instance metadata IPs (`169.254.169.254`, `metadata.google.internal`), `file://` schemes, `..` traversal, and disallowed loopback/private HTTP targets in production, then Fernet-encrypted at rest (`CredentialVault`) and masked (`rtsp://***:***@host`) in API responses.
- **Uploaded Video Files ([video_test_router.py](../backend/app/routers/video_test_router.py)):** Admin-only sandbox accepts `.mp4`, `.avi`, `.mov`, `.mkv`, `.webm` clips up to a 150 MB streamed limit for isolated evaluation.

### B. Video Processing Layer ([cv_engine/stream_manager.py](../cv_engine/stream_manager.py), [cv_engine/pipeline.py](../cv_engine/pipeline.py))
- `open_camera_capture()` configures OpenCV's FFmpeg capture with `rtsp_transport;tcp`, `stimeout`, and `rw_timeout`, plus `CAP_PROP_BUFFERSIZE = 1`.
- Between inference ticks, `CameraPipelineWorker._run_loop()` drains queued RTSP decoder frames with `cap.grab()`/`cap.retrieve()` so occupancy estimates reflect current dining-room state rather than buffered lag, while pacing local `video_file` sources deterministically.
- Annotated preview frames (`_encode_preview()`) and probe snapshots (`grab_snapshot_jpeg()`) remain purely in memory; continuous CCTV footage is never recorded to disk.

### C. Computer Vision Layer ([cv_engine/](../cv_engine/))
- **Person Detection (`YOLOPersonDetector` in [detector.py](../cv_engine/detector.py)):** Runs Ultralytics YOLOv8 (`yolov8s.pt` default in `CVConfig`, configurable to `yolov8n.pt` or `yolov8m.pt`) restricted strictly to `classes=[0]` (COCO `person`). No facial recognition or biometric tracking is performed.
- **Dining-Table Segmentation (`TableDetector` in [table_detector.py](../cv_engine/table_detector.py)):** Runs `yolov8s-seg.pt` over COCO `dining table` (`60`), optionally capturing `chair` (`56`) and `person` (`0`) context, suppresses duplicate/nested boxes (`deduplicate_table_detections()`), extracts polygon boundaries and orientation (`orientation_deg`), and supports an optional OpenCV contour supplement (`detect_tabletop_contours_fallback()`).
- **Person-to-Table Association ([geometry.py](../cv_engine/geometry.py)):** `assign_people_to_tables()` assigns each detected person to at most one table ROI (`score_person_for_table()`), using OpenCV polygon rasterization (`cv2.fillPoly`) for arbitrary convex/concave ROIs, seated-core containment, and standing posture filtering (`aspect_ratio >= 1.95` when standing outside the core) to reject passing waiters.
- **Temporal Occupancy Estimation ([state_machine.py](../cv_engine/state_machine.py)):** `TemporalOccupancyTracker` applies a 4-phase confirmation FSM (`VACANT`, `CONFIRMING_OCCUPIED`, `OCCUPIED`, `CONFIRMING_VACANT`) using `occupy_confirm_seconds`, `vacate_confirm_seconds`, `grace_period_seconds`, and `confirm_grace_seconds` to filter transient walk-bys and brief departures.

### D. Autonomous Layout Intelligence Layer ([cv_engine/](../cv_engine/))
- **`TableTracker` ([table_tracker.py](../cv_engine/table_tracker.py)):** Tracks physical tables (`T1`, `T2`, ...) using an $O(n^3)$ Hungarian solver (`_solve_assignment()`), EMA geometry smoothing, occlusion survival (`occlusion_grace_seconds`, `lost_ttl_seconds`), and composite merged-surface detection so physically pushed-together tables retain distinct underlying identities (`T1`, `T2`).
- **`LayoutStateEngine` ([layout_intelligence.py](../cv_engine/layout_intelligence.py)):** Analyses edge gaps, orientation alignment, collinear lateral overlap, and intervening aisles/passersby over consecutive frames, confirming joins (`T1+T2`, `T1+T2+T3`) and separations only after temporal hysteresis (`merge_confirm_seconds`, `separate_confirm_seconds`, `min_confirm_observations`).
- **`MultiCameraLayoutCoordinator` ([multi_cam_layout.py](../cv_engine/multi_cam_layout.py)):** Allocates globally unique physical IDs (`_SharedPhysicalIDAllocator`), coordinates optional `CameraFloorTransform` projections and `shared_coverage_group` cross-camera deduplication, retains last confirmed layouts across camera dropouts (`dropout_preserve_seconds`), and computes per-physical guest attribution (`attribute_physical_occupancy()`).

*(See [docs/table-layout-intelligence.md](table-layout-intelligence.md) for the dedicated layout workflow diagram and rules.)*

### E. Backend & Application Layer ([backend/app/](../backend/app/))
- **FastAPI Entry & Security ([main.py](../backend/app/main.py), [config.py](../backend/app/config.py)):** Configures `ProxyHeadersMiddleware` (trusting only `TRUSTED_PROXY_IPS`), `SecurityHeadersMiddleware` (`X-Content-Type-Options`, `X-Frame-Options`, `CSP`, HTTPS-only `HSTS`), `CORSMiddleware`, and fail-closed production secret enforcement (`APP_ENV=production`).
- **Authentication & RBAC ([auth.py](../backend/app/auth.py), [auth_router.py](../backend/app/routers/auth_router.py)):** PBKDF2-SHA256 (`200,000` iterations), HS256 JWTs with `jti` claims revoked on `POST /api/auth/logout`, `LoginRateLimiter` (`429` throttling), and `require_role(UserRole.ADMIN)` separating Admin vs Receptionist capabilities.
- **CV Orchestration & State Reconciliation ([cv_runner.py](../backend/app/services/cv_runner.py), [cv_ingest_router.py](../backend/app/routers/cv_ingest_router.py), [state_manager.py](../backend/app/services/state_manager.py)):** Accepts updates from in-process `CameraPipelineWorker` threads or standalone workers (`X-CV-Token`). `StateManager` reconciles occupancy transitions (`AVAILABLE`, `OCCUPIED`, `NEEDS_CLEANING`, `RESERVED`), manages `apply_layout_update()` while preserving occupancy duration across joins/splits, records `occupancy_sessions` and `events`, triggers waitlist-ready alerts, and throttles DB heartbeat writes.
- **Non-CV Operational & Intelligence Services:**
  - Waitlist predictions (`waitlist_svc.py`), Reservations (`reservations_router.py`), and Occupancy Analytics (`analytics_svc.py`).
  - Customer & Business Intelligence (`customer_svc.py`, `pos_ingestion_svc.py`, `intelligence_svc.py`, `intelligence_demo_svc.py`) with consent audit logs, anonymization, and paise-integer billing calculations.
  - Isolated Demo Simulator (`demo_svc.py`) tagged `[DEMO]` / `DEMO_SIM`, cleanly separated from CV pipelines.
  - Encrypted Online SQLite Backup/Restore (`backup_svc.py`, `scripts/backup_restore.py`).

### F. Frontend Layer ([frontend/src/](../frontend/src/))
- **Client Sync (`AppContext.tsx`, `client.ts`):** Authenticates via `/api/auth/*`, hydrates initial tenant state over REST, and keeps a live `/ws/live?token=...` WebSocket connection with automatic reconnect.
- **CV-Driven Views:** `OverviewPage` (live summary + optional Demo control bar), `LiveFloorPlanPage` / `FloorPlanCanvas` / `TableDetailDrawer` (real-time table cards/spatial map, merged `T1+T2` badges, uncertainty warnings), `CameraManagementPage` (ROI polygon editor & snapshots), and `VideoTestingPage` (sandbox playback & transition logs).
- **Operational & Business Views (Database/REST-Driven):** `WaitlistPage`, `ReservationsPage`, `AnalyticsPage`, `IntelligencePage` (`CustomerDatabaseTab`, `BillsAnalyticsTab`, `CustomerLoyaltyTab`, `BusinessOverviewTab`), and `SettingsPage`.

---

## 3. Data-Flow & Backend/Frontend Communication

1. **Initial Hydration:** Browser loads initial tables, overview metrics, cameras, notifications, waitlist, and reservations via `Authorization: Bearer <jwt>` REST endpoints (`GET /api/tables`, `GET /api/dashboard/overview`, etc.).
2. **Real-Time Push (`/ws/live`):** On handshake, [main.py](../backend/app/main.py) verifies JWT signature, `revoked_tokens`, `is_active`, and `restaurant_id`. It sends an immediate `snapshot` payload, then `WebSocketManager.broadcast_threadsafe()` streams tenant-scoped incremental events:
   - `table_updated`, `tables_snapshot`, `layout_updated`, `overview_updated`, `camera_health`, `cv_overlay`, `notification_created`, `waitlist_updated`, and sandbox-only `video_test_update`.
3. **Interactive Mutations:** Manual table status overrides, walk-in seating, reservations, bills, and settings updates flow via REST (`POST`/`PATCH`/`DELETE`), persist via `StorageBackend`, and broadcast state updates back over `/ws/live`.

---

## 4. Database & Persistence Boundaries

`StorageBackend` ([base.py](../backend/app/storage/base.py)) abstracts persistence behind two implementations:
- **`SQLiteStorage` ([sqlite_store.py](../backend/app/storage/sqlite_store.py)):** Default zero-dependency storage using `PRAGMA journal_mode=WAL`, foreign keys, column whitelists (`_filter_cols`), and `0o600` permission enforcement on main `.db`, `-wal`, and `-shm` files. Schema tables: `restaurants`, `users`, `cameras`, `tables`, `occupancy_sessions`, `waitlist`, `reservations`, `notifications`, `events`, `customers`, `customer_consents`, `bills`, `bill_items`, `intelligence_audit_logs`, and `revoked_tokens`.
- **`FirestoreStorage` ([firestore_store.py](../backend/app/storage/firestore_store.py)):** Parity adapter for optional Firebase Firestore deployment (`DB_BACKEND=firestore`); code-aligned with tenant scoping, though untested against a live production Firestore cluster in this environment.

All queries enforce `restaurant_id` isolation at the storage and router boundaries.

---

## 5. Security & Privacy Boundaries

- **Biometric / Recording Boundary:** `YOLOPersonDetector` emits only class `0` coordinates in memory; no face embeddings, biometric identifiers, or continuous CCTV recordings are saved.
- **Network / SSRF Boundary:** Camera URL validation restricts schemes and rejects cloud metadata IPs (`169.254.169.254`, `metadata.google.internal`), link-local/multicast/unspecified IPs, `file://`, and `..` traversal while allowing authenticated LAN `rtsp://` camera feeds (LAN VLAN isolation required in pilot deployment per [PILOT_SECURITY_RUNBOOK.md](PILOT_SECURITY_RUNBOOK.md)).
- **Transport & Proxy Boundary:** `deploy/nginx/tablepulse.conf` and `deploy/caddy/Caddyfile` document TLS termination; FastAPI trusts forwarded headers strictly from `TRUSTED_PROXY_IPS`.

---

## 6. Architectural Limitations

1. **In-Memory Process State:** `LoginRateLimiter` ([auth.py](../backend/app/auth.py)), `CVRunnerService`, and `VideoTestingService` keep active runtime state in process memory, requiring single-worker execution (`--workers 1`) until externalized (e.g., Redis) for horizontal scaling.
2. **Browser Token Storage:** The frontend stores JWTs in `localStorage` (`tablepulse_jwt`) and passes tokens on `/ws/live?token=...` query strings rather than `HttpOnly; Secure; SameSite=Strict` cookies.
3. **2D Normalized Coordinates by Default:** Unless `CameraFloorTransform` scaling/offsets are calibrated per camera, layout proximity operates in normalized `[0..1]` camera image coordinates rather than metric floor coordinates.
4. **Python Runtime Dependency Gap on Older Hosts:** Running under EOL Python `3.9` prevents upgrading several Python packages with `Requires-Python >= 3.10`/`3.11`; pilot hosts require Python `3.11+` (`pip-audit`).
