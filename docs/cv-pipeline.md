# Computer Vision Pipeline Technical Specification

This document explains how **TablePulse AI** acquires video frames, detects people and dining tables, associates seated guests to table regions, stabilizes occupancy state over time, tracks persistent physical tables, infers autonomous table rearrangements (`T1 + T2 → T1+T2 → T1 + T2`), and synchronizes updates with the FastAPI backend and React dashboard.

Related documentation:
- [System Architecture](architecture.md)
- [Autonomous Table-Layout Intelligence](table-layout-intelligence.md)
- [Model Benchmarks & Evaluation Status](model-benchmarks.md)
- [Phase 4 Synthetic Validation Report](synthetic-validation-report.md)
- [Phase 5 Error Analysis](phase5-error-analysis.md)
- [Phase 5 Improvement & Ablation Report](phase5-improvement-report.md)
- [Experiments](experiments.md)
- [Dataset Specification](dataset.md)
- [Evaluation Methodology](evaluation-methodology.md)
- [Technical Report Outline](technical-report.md)

---

## A. Introduction

TablePulse AI converts continuous dining-room camera streams (`rtsp`, `rtsps`, `http`, or uploaded/local video files) into structured operational state:
- Normalized bounding boxes for detected people (`PersonBox`).
- Normalized polygons, bounding boxes, centroids, and orientations for physical dining tables (`TableDetection`).
- 1-to-1 geometric person-to-table associations.
- Debounced table occupancy states (`occupied`, `people_count`, `ConfirmationPhase`).
- Persistent physical table identities (`PhysicalTableTrack`: `T1`, `T2`, ...).
- Dynamic logical table arrangements (`LogicalTableState`: `T1`, `T2`, `T1+T2`, `T1+T2+T3`) and rearrangement events (`LayoutEvent`).

### Why Detection, Occupancy, Tracking, and Layout Intelligence Are Separate Problems

1. **Object Detection** locates visual classes (`person`, `dining table`, `chair`) inside an isolated frame. It produces stateless frame-by-frame boxes with no notion of table identity, chair context across frames, or whether a person is sitting or walking past.
2. **Occupancy Estimation** determines whether a specific table region is *being used by diners*. A single frame showing a person overlapping a table box cannot distinguish a seated guest from a waiter stepping beside the table or a brief detector miss during occlusion; it requires both geometric scoring and temporal debouncing.
3. **Physical Table Tracking** maintains continuity of individual furniture pieces (`T1`, `T2`) across frames, brief obstructions, subtle camera jitter, furniture shifts, and even combined segmentation masks when two tables touch.
4. **Logical Table-Layout Intelligence** interprets spatial and temporal relationships *among* tracked physical tables to decide when `T1` and `T2` function operationally as one merged logical party (`T1+T2`) versus separate tables across an aisle.

---

## B. End-to-End Pipeline Overview

In `CameraPipelineWorker._run_loop()` ([cv_engine/pipeline.py](../cv_engine/pipeline.py)), frame acquisition and buffer draining feed person detection (`YOLOPersonDetector`) and ROI occupancy updates on every inference tick (`target_fps`), while physical table detection (`TableDetector`), tracking (`TableTracker`), and autonomous layout reconciliation (`MultiCameraLayoutCoordinator`) execute sequentially inside the worker loop whenever `autonomous_layout_enabled` is `True` and `layout_scan_interval_seconds` has elapsed.

```mermaid
flowchart TB
    SRC["1. Video Source<br/>(RTSP/HTTP Camera Stream or Video File / Upload)"] --> ACQ["2. Frame Acquisition & Buffering<br/>(open_camera_capture: CAP_PROP_BUFFERSIZE=1, FFmpeg timeouts)"]
    ACQ --> DRAIN["3. Stale-Frame Draining & Pacing<br/>(RTSP: cap.grab() + cap.retrieve() | video_file: elapsed-time frame skip)"]

    DRAIN --> PRE["In-Memory Frame (BGR ndarray) + Preview Encoding<br/>(_encode_preview -> JPEG bytes in memory)"]
    DRAIN --> HEALTH["Stream Health Monitor<br/>(_push_health: CONNECTED / DISCONNECTED / ERROR)"]

    DRAIN --> PDET["4. Person Detection<br/>(YOLOPersonDetector: COCO class 0 only -> PersonBox list)"]
    DRAIN --> TDET["5. Table Detection & Segmentation<br/>(TableDetector: yolov8s-seg.pt COCO 60/56/0 + deduplicate + contour fallback)"]

    TDET --> TTRK["8. Persistent Physical Table Tracking<br/>(TableTracker: Hungarian assignment, occlusion TTL, composite continuity -> T1, T2...)"]
    PDET -.->|Person boxes for occlusion & aisle guard| TTRK

    TTRK --> LAY["9. Autonomous Layout Intelligence<br/>(LayoutStateEngine + MultiCameraLayoutCoordinator -> T1+T2, LayoutEvent)"]
    PDET -.->|Person boxes for gap check & attribution| LAY

    LAY -->|"on_layout() hot-reloads logical TableROI polygons"| ASSOC
    PDET --> ASSOC["6. Geometric Person-to-Table Association<br/>(assign_people_to_tables: 1-to-1 match, fillPoly overlap, posture filter)"]
    ASSOC --> FSM["7. Temporal Occupancy Classification<br/>(TemporalOccupancyTracker: VACANT / CONFIRMING_OCCUPIED / OCCUPIED / CONFIRMING_VACANT)"]

    FSM -->|Table evaluations & person boxes| RUNNER["10. Backend State & Persistence<br/>(CVRunnerService / VideoTestingService -> StateManager -> SQLiteStorage)"]
    LAY -->|Logical tables & physical occupancy attribution| RUNNER
    HEALTH --> RUNNER

    RUNNER -->|"WebSocketManager.broadcast_threadsafe() (/ws/live)"| FE["11. React Dashboard<br/>(AppContext -> FloorPlanCanvas, TableDetailDrawer, Camera & Sandbox Views)"]
```

---

## C. Video Acquisition and Frame Processing

Implemented in [cv_engine/stream_manager.py](../cv_engine/stream_manager.py), [cv_engine/pipeline.py](../cv_engine/pipeline.py), [cv_engine/config.py](../cv_engine/config.py), and [backend/app/services/video_testing_svc.py](../backend/app/services/video_testing_svc.py).

- **RTSP / Network Capture (`open_camera_capture`):** For network URLs (`rtsp://`, `rtsps://`, `http://`, `https://`), `stream_manager.py` configures `OPENCV_FFMPEG_CAPTURE_OPTIONS` with `rtsp_transport;tcp`, `stimeout` (`open_timeout_ms=5000`), and `rw_timeout` (`read_timeout_ms=5000`), opens `cv2.VideoCapture(stream_url, cv2.CAP_FFMPEG)`, and requests `CAP_PROP_BUFFERSIZE = 1`.
- **Stale-Frame Draining vs. Video Pacing:**
  - *Live RTSP/HTTP streams:* On every loop iteration between inference timestamps (`frame_interval = 1.0 / max(0.5, target_fps)`, default `4.0` FPS in `CVConfig`), the worker continuously calls `cap.grab()` to discard old frames buffered in FFmpeg/OS sockets, sleeping `5 ms` before calling `cap.retrieve()` once the next inference window arrives.
  - *Camera `video_file` sources:* Computes elapsed wall time since the previous inference and advances `frames_to_skip = min(60, max(0, int(round(elapsed * video_fps)) - 1))` via `cap.grab()` so playback advances at realistic speed rather than queuing stale decoded frames. Optionally loops (`loop_video_file=True`).
  - *Admin Uploaded Video Sandbox (`VideoTestingService`):* Accepts `.mp4`, `.avi`, `.mov`, `.mkv`, and `.webm` uploads up to 150 MB (streamed chunk check in [video_test_router.py](../backend/app/routers/video_test_router.py)), samples roughly 5 frames per video-second (`sample_step = max(1, int(round(video_fps / 5.0)))`), and drives timestamps from video time (`frame_idx / video_fps`) with `playback_speed` control.
- **Unavailable / Disconnected Streams:** Failed opens or `grab()`/`retrieve()` failures emit `DISCONNECTED` or `ERROR` health events (`_push_health`), mark the camera disconnected in `MultiCameraLayoutCoordinator`, close `cap`, wait `2.0`–`3.0 s`, and retry until stopped.
- **Preprocessing & Frame Dimensions:** OpenCV frames remain native BGR `np.ndarray` inputs; Ultralytics handles internal letterbox resizing (`imgsz=640` in `TableDetector`; model default `640` inside Ultralytics `YOLOPersonDetector`). Connectivity checks use `probe_camera_stream()`, and in-memory admin JPEG previews (`_encode_preview`, `grab_snapshot_jpeg()`) downscale frames wider than `960 px` or `1280 px` (`INTER_AREA`) without touching the inference frame.

---

## D. Person Detection

Implemented in [cv_engine/detector.py](../cv_engine/detector.py) (`YOLOPersonDetector`).

- **Model & Class Filtering:** Wraps Ultralytics `YOLO` (`yolov8s.pt` default in [cv_engine/config.py](../cv_engine/config.py) and [backend/app/config.py](../backend/app/config.py); `yolov8n.pt` class constructor default; `yolov8m.pt` selectable in Admin Settings and Video Testing). Bare filenames resolve to `data/models/`. Inference executes `self._model.predict(..., classes=[0], conf=self.confidence_threshold)` (COCO class `0` = `person`), synchronized with `_load_lock` and `_predict_lock`.
- **Configuration & Output Representation:** Default `CV_CONFIDENCE_THRESHOLD` is `0.40`. Detections are clamped to frame boundaries, normalized to `[0.0, 1.0]`, and stored as immutable `PersonBox(x1, y1, x2, y2, confidence)` dataclasses in [cv_engine/geometry.py](../cv_engine/geometry.py), exposing `center`, `upper_torso_point` (`y1 + 0.35 * h`), `seated_hip_point` (`y1 + 0.65 * h`), `foot_point`, and `aspect_ratio` (`h / w`).
- **Duplicate Handling & Limitations:** Non-maximum suppression is handled internally by Ultralytics `YOLO.predict()`. Known failure modes include missed small/distant patrons near background walls, partial side profiles occluded behind high-backed chairs or partitions, and heavy overlapping crowds causing merged person boxes.
- **Why Person Detection Alone Is Insufficient:** Detecting a `person` box does not identify *which* table the person belongs to, whether the person is seated versus standing in an aisle, or whether a temporary frame dropout means a patron left versus was occluded by a server.

---

## E. Dining Table Detection and Segmentation

Implemented in [cv_engine/table_detector.py](../cv_engine/table_detector.py) (`TableDetector`).

- **Model & COCO Classes:** Uses Ultralytics segmentation (`yolov8s-seg.pt` default in `CVConfig`, `imgsz=640`, `CV_TABLE_CONFIDENCE=0.24` / `TableDetector` default `0.25`). When `include_context=True`, predicts classes `[0, 56, 60]` (`person`, `chair`, `dining table`); otherwise `[60]`.
- **Segmentation Polygons vs. Bounding Boxes:**
  - *Bounding boxes* (`res.boxes.xyxy`) provide axis-aligned extents `[x1n, y1n, x2n, y2n]`, filtered to exclude degenerate noise or full-frame artifacts (`area_box < 0.002` or `area_box > 0.72`).
  - *Segmentation masks* (`res.masks.xyn`), when present (`len >= 3`), are simplified via `cv2.approxPolyDP` (`max(4.0, 0.025 * peri)` on a `1000x1000` grid) to extract rotated/non-rectangular tabletop `polygon_norm` vertices (`source="yolo_seg"`). If mask polygons are unavailable, `_rect_to_poly_norm()` falls back to the normalized rectangle (`source="yolo_box"`).
  - `_canonical_rect_geometry()` applies `cv2.minAreaRect` to extract smoothed centroid, canonical major width, minor height, and orientation angle folded into `(-90, 90]` degrees.
- **Deduplication (`deduplicate_table_detections`):** Detections are sorted by descending confidence and suppressed when IoU `>= 0.45` or containment ratio `>= 0.78` (`0.88` reverse containment for lower-confidence outer boxes).
- **Chair Context:** Surrounding class-`56` `chair` centers within a padded margin around each table box (`max(0.04, 0.25 * span)`) populate `nearby_chair_count` for seat estimation (`TableTracker._estimate_seats`).
- **Contour-Based Fallback (`detect_tabletop_contours_fallback`):** Disabled by default (`enable_contour_supplement=False` in `TableDetector`; toggleable in Video Testing). When enabled and YOLO yields zero tables, applies Gaussian blur (`5x5`), Canny edges (`45, 130`), morphological closing (`5x5`, 2 iterations), and contour filtering (`area_norm` in `[0.008, 0.25]`, rectangularity `>= 0.65`, aspect `<= 4.5`, 4–10 vertices). This heuristic relies on clear edge contrast between tabletop and floor and will not reliably recover occluded or patterned scenes.

---

## F. Geometric Person-to-Table Association

Implemented in [cv_engine/geometry.py](../cv_engine/geometry.py).

- **Polygon Overlap (`box_polygon_overlap_ratio`):** Rasterizes the normalized `table_polygon` via `cv2.fillPoly` inside a `64x64` local grid mapped onto the `PersonBox` rectangle. This handles convex and non-convex (L-shaped, U-shaped) ROIs accurately in normalized `[0..1]` space.
- **Inner Seated Core & Multi-Point Anchors (`score_person_for_table`):**
  - Builds a shrunken inner core polygon (`shrink_polygon_toward_centroid`) scaled by `OccupancySensitivity`: `0.65` (`strict`), `0.72` (`balanced`), `0.85` (`high`).
  - Evaluates ray-casting `point_in_polygon` on `center`, `upper_torso_point`, and `seated_hip_point` against both the core polygon (`in_core`) and full table polygon (`in_outer_anchor`). Upper-torso checks preserve association when a table or chairs occlude the lower body.
- **Standing-Person / Waiter Heuristic:**
  - *This is a geometric bounding-box aspect-ratio heuristic, not skeletal pose estimation.*
  - When `posture_filter=True` and the person's anchor points are not inside `core_poly`, a tall upright box (`person.aspect_ratio >= 1.95` with `foot_point` outside `core_poly`) and outer overlap below `strong_overlap` (`0.65` strict / `0.55` balanced / `0.25` high) scores `0.0`.
- **1-to-1 Assignment (`assign_people_to_tables`):** Each `PersonBox` is scored against all active table ROIs and assigned strictly to the single highest-scoring ROI (`score > 0`), preventing diners seated near narrow aisles from triggering two adjacent tables simultaneously.
- **Limitations:** Perspective camera tilt can compress apparent height/width ratios (`aspect_ratio`), causing hunched servers to resemble seated diners or overhead seated guests to violate thresholds. Manual ROI placement near tight aisles remains sensitive to box overlap tuning.

---

## G. Temporal Occupancy Classification

Implemented in [cv_engine/state_machine.py](../cv_engine/state_machine.py) (`TemporalOccupancyTracker`). Occupancy transitions are debounced per table using four `ConfirmationPhase` states and configurable timers (defaults from `CVConfig`: `occupy_confirm_seconds=5.0`, `vacate_confirm_seconds=12.0`, `grace_period_seconds=6.0`, `confirm_grace_seconds=6.0`).

```mermaid
stateDiagram-v2
    [*] --> VACANT
    VACANT --> CONFIRMING_OCCUPIED : "raw_people_count > 0"
    CONFIRMING_OCCUPIED --> OCCUPIED : "elapsed >= occupy_confirm_seconds"
    CONFIRMING_OCCUPIED --> CONFIRMING_OCCUPIED : "gap <= confirm_grace_seconds (detection drop ignored)"
    CONFIRMING_OCCUPIED --> VACANT : "gap > confirm_grace_seconds (transient / waiter cleared)"
    OCCUPIED --> CONFIRMING_VACANT : "raw_people_count == 0"
    CONFIRMING_VACANT --> OCCUPIED : "raw_people_count > 0 (guest returned within vacate window)"
    CONFIRMING_VACANT --> VACANT : "elapsed_empty >= vacate_confirm_seconds"
```

- **State & Transition Rules (`evaluate()`):**
  - `VACANT` $\rightarrow$ `CONFIRMING_OCCUPIED`: Starts `candidate_since` on first detected person; `occupied` remains `False` until `elapsed >= occupy_confirm_seconds`.
  - Brief misses during confirmation (`gap <= confirm_grace_seconds`) keep `CONFIRMING_OCCUPIED` active rather than restarting the timer from zero; longer absences reset to `VACANT` (`"transient presence cleared (likely passing staff)"`).
  - `OCCUPIED` $\rightarrow$ `CONFIRMING_VACANT`: Triggered when assigned count drops to `0`; any returning detection inside `vacate_confirm_seconds` restores `OCCUPIED` immediately without closing the billing/occupancy session.
  - `seed_occupied()` preserves `OCCUPIED` state immediately when logical table IDs change during autonomous joins/splits.

---

## H. Persistent Physical Table Tracking

Implemented in [cv_engine/table_tracker.py](../cv_engine/table_tracker.py) (`TableTracker`).

Maintaining stable physical IDs (`T1`, `T2`, ...) ensures that moving a table across the room or temporarily pushing it next to another table does not destroy historical provenance or continuously mint new table records (`T99`, `T100`, ...).

- **Multi-Pass Frame Update (`TableTracker.update`):**
  1. **Pass 1 — Composite Merged-Surface Continuity:** Scans detections covering $\ge 2$ active/occluded tracks (`containment >= 0.45` or `IoU >= 0.22`, `det.area_norm >= 1.50 * track.area_norm`, and `det.area_norm >= 0.72 * sum_areas`). Instead of absorbing `T2` into `T1` or spawning a bogus `T3`, `_split_composite_box_for_tracks()` partitions the combined box across the covered physical tracks and tags them with `composite_group_hint` and state `COMPOSITE_MEMBER`.
  2. **Pass 2 — Hungarian Assignment:** Remaining tracks and detections are matched via an $O(n^3)$ Jonker-Volgenant / Kuhn-Munkres bipartite solver (`_solve_assignment()`). `_association_cost()` weights velocity-predicted centroid distance (`dist * 3.0`, gated at `max_match_distance=0.24` unless `IoU >= 0.05`), `(1 - iou) * 0.85`, area-ratio penalty (sharply penalized above `1.60x`), circular orientation difference, and lost-frame penalty.
  3. **Pass 3 — Occlusion & Track Expiry:** Unmatched tracks enter `OCCLUDED` when overlapped by a `PersonBox` (`_person_occludes_track`) or within `occlusion_grace_seconds` (`5.0 s`), transition to `LOST` up to `lost_ttl_seconds` (`25.0 s`), and expire thereafter.
  4. **Pass 4 — Candidate Confirmation & Track Creation:** Unmatched detections not overlapped by standing crowds (`IoU > 0.65` with low table confidence `< 0.45`) must persist for `min_confirm_frames` (`2` frames, `1.5 s` candidate TTL) before `_allocate_physical_id()` binds them to nearest `SeedTableSpec` regions or allocates the next `Tn` (`natural_table_sort_key`).
- **Geometry Smoothing:** Coordinates update via adaptive EMA (`ema_alpha=0.42`, increasing up to `0.72`–`0.82` on step displacements `>= 0.02`), and tracks exceeding `movement_threshold_norm` (`0.045`) mark `moved_from_origin=True`.

---

## I. Autonomous Table-Layout Intelligence

Implemented in [cv_engine/layout_intelligence.py](../cv_engine/layout_intelligence.py) (`LayoutStateEngine`). Detailed architectural mechanics are also documented in [docs/table-layout-intelligence.md](table-layout-intelligence.md).

### Join, Separation & Anti-False-Merge Rules
On every scan, `LayoutStateEngine.update()` evaluates all active track pairs `(Ta, Tb)` via `_pair_should_join_signal()`:
- **Boundary Gap & Overlap (`_bbox_edge_gap_and_overlap`):** Computes bounding-box Euclidean gap combined with exact shortest vertex-to-polygon edge distance via `cv2.pointPolygonTest`, normalized by the smaller table dimension (`gap_ratio = edge_gap / ref_dim`), alongside perpendicular `lateral_overlap` along the join axis.
- **Anti-False-Merge Gates (`join_now`):** Requires *either* matching `composite_group_hint` *or* all of:
  1. `gap_ratio <= 0.24` and `edge_gap <= 0.032` (`join_max_gap_ratio`, `join_max_gap_norm`).
  2. Orientation alignment `angle_diff <= 20.0` deg (`max_angle_diff_deg`) and collinear `lateral_overlap >= 0.45` (`min_lateral_overlap`), rejecting diagonal or corner-adjacent neighbors.
  3. Empty aisle check (`_has_intervening_obstacle_or_aisle`): rejects pairs with `edge_gap >= 0.025` if a detected `PersonBox` center lies within `0.045` of the pair midpoint.
- **Confirmation & Hysteresis:** Join transitions require sustained `join_now` across `elapsed >= merge_confirm_seconds` (`2.5 s` class default; `1.5–3.5 s` in Video Testing) and `join_obs_count >= min_confirm_observations` (`3`). Separation uses wider hysteresis bounds (`gap_ratio >= 0.34` with `edge_gap >= 0.042`, or `edge_gap >= 0.0609`, or `lateral_overlap < 0.20`, or `angle_diff > 32.0` deg) sustained for `separate_confirm_seconds` (`2.5 s`).
- **Logical Grouping & Naming:** Confirmed merged pairs are grouped via Union-Find connected components and named canonically by joining sorted `physical_ids` with `"+"` (e.g., `T1+T2`, `T2+T4`, `T1+T2+T3`). Group ROIs expand via convex hull scaling (`_expand_polygon(..., scale=1.28, pad=0.028)`) to include surrounding chairs.

```mermaid
flowchart LR
    S1["Initial State<br/>Physical: T1, T2<br/>Logical: T1, T2"] -->|"Tables pushed together;<br/>anti-false-merge gates pass for >= 2.5s & >= 3 obs"| E1["Emit TABLE_JOINED"]
    E1 --> S2["Joined State<br/>Physical preserved: T1, T2<br/>Logical created: T1+T2<br/>(Earliest occupied_since preserved)"]
    S2 -->|"Tables separated;<br/>gap/angle exceeds separation hysteresis for >= 2.5s & >= 3 obs"| E2["Emit TABLE_SEPARATED"]
    E2 --> S3["Restored State<br/>Logical: T1, T2<br/>attribute_physical_occupancy() recalculates occupancy per table"]
```

- **Limitations:** Image-space normalized thresholds assume roughly uniform lens perspective across neighboring tables; strong oblique camera tilt can compress background table gaps and cause false merges or missed separations without calibrated floor transforms.

---

## J. Multi-Camera Coordination

Implemented in [cv_engine/multi_cam_layout.py](../cv_engine/multi_cam_layout.py) (`MultiCameraLayoutCoordinator`).

- **Per-Camera Tracking with Global ID Allocation:** Each registered camera runs an independent `_AllocatedTableTracker` and `LayoutStateEngine`, while `_SharedPhysicalIDAllocator` assigns globally non-overlapping `T1..Tn` IDs across disjoint cameras within a restaurant.
- **Explicit `shared_coverage_group` Deduplication:** `get_unified_layout()` deduplicates logical tables across different cameras (`_box_iou_norm >= 0.42` and orientation difference `<= 20.0` deg) **only** when both cameras are explicitly configured with the same `shared_coverage_group` in `CameraFloorTransform`. Disjoint zones never accidentally collapse unrelated tables.
- **Camera Dropout Preservation:** `mark_camera_disconnected()` preserves the camera's last known logical layout across `dropout_preserve_seconds` (`30.0 s` default).
- **Physical Occupancy Attribution & Seam Uncertainty (`attribute_physical_occupancy`):** Assigns detected `PersonBox` objects onto individual `physical_polygons_norm` inside a logical table, checking if seated patrons straddle join seams (`len(merged_seated) > total` or overlapping `>= 2` physical polygons with overlap `>= 0.12`) to raise `uncertain=True` flags in the UI.
- **Configuration Dependency:** `CVRunnerService.start_camera()` currently instantiates `MultiCameraLayoutCoordinator` per restaurant with default identity `CameraFloorTransform` objects; cross-camera coordinate alignment (`offset_x/y`, `scale_x/y`, `shared_coverage_group`) requires explicit configuration rather than automatic camera calibration.

---

## K. Backend and Frontend Integration

### Integration Path
- **CV Orchestration:** [CVRunnerService](../backend/app/services/cv_runner.py) runs in-process `CameraPipelineWorker` threads per camera, invoking `StateManager.apply_cv_batch()` and `StateManager.apply_layout_update()`. Standalone edge workers can also authenticate with `X-CV-Token` against [cv_ingest_router.py](../backend/app/routers/cv_ingest_router.py) (`GET /api/cv/camera-config/{camera_id}`, `POST /api/cv/update`, `POST /api/cv/camera-health`, and `POST /api/cv/layout-update`).
- **State Reconciliation & Persistence ([state_manager.py](../backend/app/services/state_manager.py)):** Persists logical `tables` (`is_merged`, `constituent_physical_ids`, `layout_state`, `occupancy_uncertain`), opens/closes `occupancy_sessions`, records `events` and notifications, and throttles DB camera heartbeats.
- **WebSocket Distribution & Frontend Updates:** [WebSocketManager](../backend/app/services/ws_manager.py) pushes tenant-scoped `/ws/live` events (`snapshot`, `table_updated`, `tables_snapshot`, `layout_updated`, `overview_updated`, `camera_health`, `cv_overlay`, `notification_created`, `waitlist_updated`, `video_test_update`), consumed by [AppContext.tsx](../frontend/src/context/AppContext.tsx) to update `FloorPlanCanvas.tsx` and `TableDetailDrawer.tsx`.

### CV-Driven vs. Non-CV Dashboard Features

| Feature Area | Data Source | Powered Directly by Computer Vision? |
| :--- | :--- | :--- |
| Live table occupancy badges, `people_count`, `cv_overlay` boxes | `CameraPipelineWorker` $\rightarrow$ `StateManager` $\rightarrow$ `/ws/live` | **Yes** (or manual override / Demo Mode when active) |
| Dynamic floor-plan table positions, `T1+T2` merges/splits | `TableTracker` + `LayoutStateEngine` $\rightarrow$ `apply_layout_update()` | **Yes** (when `autonomous_layout_enabled=True`) |
| Camera online/disconnected health & preview snapshots | `open_camera_capture` / `grab_snapshot_jpeg` | **Yes** |
| Admin Video Testing Sandbox | `VideoTestingService` (`video_test_update` WS + frame endpoints) | **Yes** (isolated from production tables) |
| Waiting list queue & heuristic turnover prediction | `waitlist` + `occupancy_sessions` historical averages (`waitlist_svc.py`) | **Indirectly only** (reads historical session durations; queue/seating is host-driven) |
| Reservations | REST CRUD on `reservations` table | **No** |
| Customer Database, POS Billing Ledger, Loyalty, Revenue Intelligence | `customer_svc.py`, `pos_ingestion_svc.py`, `intelligence_svc.py` | **No** |
| Demo Mode Simulations | Isolated `DemoService` (`demo_svc.py`, tagged `DEMO_SIM`) | **No** |

---

## L. Performance and Model Trade-offs

TablePulse AI configures four pretrained Ultralytics weights inside `data/models/`:

| Weight File | Pipeline Role | File Size (`data/models/`) | Default Usage |
| :--- | :--- | :--- | :--- |
| `yolov8n.pt` | Lightweight person detector (`class 0`) | ~6.2 MB | Selectable in Settings / Video Sandbox |
| `yolov8s.pt` | Balanced person detector (`class 0`) | ~22 MB | **Default occupancy model** (`CV_YOLO_MODEL`) |
| `yolov8m.pt` | Larger person detector (`class 0`) | ~50 MB | Selectable in Settings / Video Sandbox |
| `yolov8s-seg.pt` | Dining table segmentation (`class 60` + `56`/`0`) | ~23 MB | **Default layout model** (`CV_TABLE_MODEL`) |

### Architectural Speed vs. Quality Trade-offs
- Larger models (`yolov8n` $\rightarrow$ `yolov8s` $\rightarrow$ `yolov8m`) increase network width/depth and memory footprint, trading higher per-frame inference latency for improved recall on smaller/occluded background diners.
- When `autonomous_layout_enabled=True`, each layout scan interval runs **both** `YOLOPersonDetector` and `TableDetector` (`yolov8s-seg.pt`), roughly doubling inference cost on scan frames; `CV_LAYOUT_SCAN_INTERVAL` (`0.75 s` in `CVConfig`, `1.2 s` in `.env.example`) throttles layout scans relative to `CV_TARGET_FPS` (`4.0` FPS).
- Runtime latency instrumentation exists in code (`TableFrameDetections.inference_ms`, `VideoTestingService.latencies_ms`, `VideoTestingService.table_latencies_ms`, and `processing_fps`).

### Evidence Classification (Observed Verification Status)

| Tier | Source / Script | Footage Type & Frames | Labelled Ground Truth? | Verified Result / What It Demonstrates |
| :--- | :--- | :--- | :--- | :--- |
| **Tier A: Synthetic & Controlled E2E** | [cv_engine/tests/](../cv_engine/tests/), [test_phase4_2_autonomous_e2e.py](../backend/tests/test_phase4_2_autonomous_e2e.py), & [docs/experiments.md](experiments.md) (`LAY10`, `CVID`) | 10-scenario & S1–S14 synthetic timelines + rendered clip (`phase4_2_join_separate.mp4`) | Synthetic / scripted truth | Confirms FSM hysteresis, 1-to-1 ROI matching, composite tracking, 10/10 synthetic layout scenarios, and end-to-end `T1+T2` join/split on `phase4_2_join_separate.mp4` (`81.94 ms` person / `83.27 ms` table-seg mean). **Does not establish real-world accuracy.** |
| **Tier B: Unlabelled Exploratory Clip** | [test_stage_b_table_detector.py](../cv_engine/tests/test_stage_b_table_detector.py) & [docs/model-benchmarks.md](model-benchmarks.md) (`BMK_20261205T083047Z_f368ad`) | Real CC-BY-SA dining clip (`Restoracio_en_Limo_CC_BY_SA_4.0.webm`, 30 sampled frames x 2 reps) | **Unlabelled** | Measures CPU inference FPS (`32.44` / `17.90` / `8.06` / `11.35`), P95 latencies, and RSS RAM (`525`–`604 MB`) across all 4 weights on arm64 CPU. **Does not establish precision, recall, or mAP.** |
| **Tier C: Annotated Real-World Benchmark** | [docs/model-benchmarks.md](model-benchmarks.md) & [docs/evaluation-methodology.md](evaluation-methodology.md) | Real multi-venue dining footage | **Not Yet Collected** | **`NOT EVALUATED`** — evaluation scripts exist (`scripts/evaluation/evaluate_pipeline.py`), awaiting manually annotated real restaurant footage for precision, recall, F1, AP, IDF1, and transition latency. |

---

## M. Known Limitations and Failure Cases

### 1. Known Implementation Limitations
- **Small, Distant, or Side-Profile Diners:** Background patrons under low resolution or heavy chair occlusion may fail COCO `person` confidence thresholding (`0.40`).
- **Heuristic Posture Ambiguity:** Using `aspect_ratio >= 1.95` instead of pose estimation means leaning servers or compact camera foreshortening can misclassify standing staff as seated diners (and vice versa under extreme overhead tilt).
- **Zero-Shot COCO Tabletop Weights:** `yolov8s-seg.pt` relies on generic COCO `dining table` (`60`) training data; cluttered dinnerware, dark tablecloths, round bistro tables, or merged tables under guests' arms frequently degrade segmentation recall or split single tabletops.
- **No Automatic Homography / Perspective Normalization:** Gap thresholds (`0.032` norm) and relocation thresholds (`0.045` norm) operate in image coordinates rather than ground-plane meters.
- **Sequential Dual Inference Latency:** Running both person detection and table segmentation on CPU hosts constrains maximum sustainable camera FPS per worker.
- **Multi-Camera Calibration Dependency:** Overlapping cameras require manual `CameraFloorTransform` (`shared_coverage_group`, offsets, scales) configuration before cross-camera deduplication activates.

### 2. Validation Gaps
- **Synthetic Validation & Phase 5 Empirical Improvements:** Phase 4 error analysis ([Phase 5 Error Analysis](phase5-error-analysis.md)) identified zero-shot COCO tabletop occlusion losses (`46.63%` baseline recall), concave `approxPolyDP` bowtie polygons, duplicate nested YOLO person detections, and stale velocity extrapolation causing ID swaps (`S15`). Phase 5 ([Phase 5 Improvement Report](phase5-improvement-report.md)) added containment/NMS person deduplication (`YOLOPersonDetector`: `96.13%` F1), convex-hull + sliver-completion polygons + chair-corroborated low-conf detection (`TableDetector`: `63.10%` YOLO-only / `90.20%` with contour supplement, `79.44%` Poly Recall@0.50), occluded velocity damping + person-occluded seed materialization (`TableTracker`: `99.22%` IDF1, `0` ID switches), and optional seated high-confidence fast confirmation (`TemporalOccupancyTracker`: `89.86%` F1).
- **Pending Real-World Multi-Venue Validation:** Continuous multi-hour multi-camera NVR footage and human-annotated `labelled_real` dining-room benchmarks remain pending collection.

### 3. Future Research Opportunities
- Curate a venue-disjoint annotated dining-room dataset (`docs/dataset.md`, `docs/experiments.md`).
- Compare fine-tuned tabletop segmentation / oriented bounding-box (OBB) models against zero-shot COCO `yolov8s-seg.pt`.
- Add camera-to-floor homography estimation for metric inter-table spacing and automated multi-camera fusion.

---

## N. Privacy and Responsible Computer Vision

- **No Facial Recognition or Identity Inference:** `YOLOPersonDetector` strictly filters predictions to `classes=[0]` bounding boxes and `TableDetector` extracts geometric furniture polygons; no face detector, face embedding, or biometric model is present in the codebase.
- **No Continuous CCTV Recording:** Live RTSP/video workers process decoded frames purely in volatile memory (`CameraPipelineWorker`, `grab_snapshot_jpeg`) without persisting raw video streams to disk. Uploaded test clips exist strictly inside the admin-only isolated Video Testing sandbox (`video_testing_svc.py`).
- **Camera Credential & SSRF Protection:** RTSP stream URLs containing camera passwords are encrypted at rest via `CredentialVault` (Fernet), masked in API responses (`mask_stream_url`), and checked against SSRF/metadata/local-file attacks by `validate_camera_stream_url()`.
- **Strict Separation from Customer Billing Identity:** Visual CV pipelines output anonymous per-table counts and layout events; named customer records in `customer_svc.py` originate exclusively from staff-entered consent/POS workflows rather than camera identification. *(This technical separation does not constitute formal legal or regulatory certification.)*
