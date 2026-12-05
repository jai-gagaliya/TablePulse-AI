# Computer Vision Pipeline & Autonomous Table Layout Engine

This document describes the exact end-to-end computer vision pipeline implemented in `cv_engine/` and integrated into `backend/app/`.

---

## Pipeline Overview

```text
RTSP Stream / Uploaded Video (cv_engine/stream_manager.py)
   │  cap.grab() drain + FFmpeg TCP/timeout controls
   ▼
Dual Visual Inference
   ├── YOLOPersonDetector (cv_engine/detector.py)       ──► PersonBox (COCO class 0 only)
   └── TableDetector (cv_engine/table_detector.py)      ──► TableDetection (YOLO-Seg class 60 + chairs + contour fallback)
           │
           ▼
Persistent Physical Table Tracker (cv_engine/table_tracker.py)
   │  Hungarian optimal assignment (IoU + distance + size/angle + motion)
   │  Occlusion survival & composite merged-surface preservation
   ▼
Autonomous Layout State Engine (cv_engine/layout_intelligence.py)
   │  Normalized boundary gap + collinear alignment + temporal join/split hysteresis
   │  MultiCameraLayoutCoordinator (cv_engine/multi_cam_layout.py)
   ▼
Person-to-Table Association & Waiter Filtering (cv_engine/geometry.py)
   │  Non-convex OpenCV polygon masks, 1-to-1 greedy/score assignment, seated-core & posture checks
   ▼
Temporal Occupancy State Machine (cv_engine/state_machine.py)
   │  VACANT ⇄ CONFIRMING_OCCUPIED ⇄ OCCUPIED ⇄ CONFIRMING_VACANT
   ▼
StateManager & WebSocketHub (backend/app/services/cv_runner.py, state_manager.py)
   └── Real-time broadcasts (/ws/live) -> React FloorPlanCanvas & Operational Views
```

---

## Stage-by-Stage Implementation

### 1. Video Ingestion & Stream Capture ([cv_engine/stream_manager.py](../cv_engine/stream_manager.py))
- `open_camera_capture(stream_url, source_type, open_timeout_ms=5000, read_timeout_ms=5000)` configures OpenCV's FFmpeg backend with `rtsp_transport;tcp`, `stimeout`, and `rw_timeout`, setting `CAP_PROP_BUFFERSIZE = 1` so stale network frames do not queue indefinitely.
- During continuous worker loops (`CameraPipelineWorker` in [cv_engine/pipeline.py](../cv_engine/pipeline.py)), live RTSP streams drain stale buffered frames via `cap.grab()` while local `video_file` streams pace deterministically according to source FPS and `target_fps`.
- `probe_camera_stream` and `grab_snapshot_jpeg` validate connectivity and produce resized JPEG previews on demand without storing video streams to disk.

### 2. Person Detection ([cv_engine/detector.py](../cv_engine/detector.py))
- `YOLOPersonDetector` wraps Ultralytics YOLO inference (`yolov8s.pt` default in `CVConfig`, configurable to `yolov8n.pt`, `yolov8m.pt`, etc.).
- `resolve_model_path` resolves bare model filenames locally inside `data/models/`.
- Inference runs with `classes=[YOLOPersonDetector.PERSON_CLASS_ID]` (`0`, COCO `person`) under a thread-safe `_load_lock` and `_predict_lock`.
- Outputs normalized `[0..1]` `PersonBox` instances (`x1`, `y1`, `x2`, `y2`, `confidence`) with computed properties used downstream: `center`, `upper_torso_point` (`0.35 * height`), `seated_hip_point` (`0.65 * height`), and `aspect_ratio` (`height / width`).

### 3. Physical Table Detection & Segmentation ([cv_engine/table_detector.py](../cv_engine/table_detector.py))
- `TableDetector` executes Ultralytics segmentation (`yolov8s-seg.pt` default, `confidence_threshold=0.25` default or `0.24` via `CVConfig` / `CVRunnerService`) over COCO `dining table` (`60`), optionally collecting `chair` (`56`) and `person` (`0`) context boxes.
- Each mask/bounding box is converted into a `TableDetection` containing pixel/normalized bounding box, polygon vertices (`polygon_norm`), centroid, width/height, area, and minimum-area-rectangle orientation angle (`orientation_deg`).
- `deduplicate_table_detections` suppresses overlapping (`iou_threshold=0.45`) or nested (`containment_threshold=0.78`) detections pointing to the same physical tabletop.
- `detect_tabletop_contours_fallback` provides an OpenCV morphological contour supplement for clean overhead angled tabletops when explicitly enabled.

### 4. Persistent Physical Table Identity Tracking ([cv_engine/table_tracker.py](../cv_engine/table_tracker.py))
- `TableTracker` assigns and maintains persistent `PhysicalTableTrack` IDs (`T1`, `T2`, `T3`, ... via `natural_table_sort_key`).
- Across frames, `TableTracker` uses an in-house $O(n^3)$ Jonker-Volgenant / Kuhn-Munkres Hungarian bipartite solver (`_solve_assignment`) weighted over normalized IoU, centroid proximity, area/aspect ratio similarity, orientation difference (`_angle_diff_deg`), and linear motion prediction.
- **Occlusion Survival:** Tracks temporarily obscured by diners or passing staff retain their IDs through configurable miss tolerances rather than expiring and respawning with new IDs.
- **Composite Merged-Surface Continuity:** When two physical tables (`T1`, `T2`) are pushed tightly together and YOLO-Seg begins outputting one combined polygon covering both, `TableTracker` detects composite containment/coverage and keeps both underlying `T1` and `T2` physical tracks alive instead of creating a bogus `T3`.

### 5. Person-to-Table Association & Waiter Filtering ([cv_engine/geometry.py](../cv_engine/geometry.py))
- `assign_people_to_tables` matches detected `PersonBox` objects to logical or manually calibrated table ROIs cleanly via **1-to-1 assignment** (each detected person is attributed to at most one table, preventing tight-aisle double counting).
- Non-convex L-shaped and U-shaped ROIs are rasterized via OpenCV polygon masks (`cv2.fillPoly`) rather than bounding-box approximations.
- `score_person_for_table` evaluates `OccupancySensitivity` (`strict`, `balanced`, `high`), inner seated-core vs outer perimeter weighting, overlap ratio (`min_overlap_ratio=0.24` in `CVConfig`), upper-torso/hip cues under partial lower-body occlusion, and a standing posture filter (`aspect_ratio >= 1.95` when foot point is outside the seated core and overlap is below `strong_overlap`) to avoid treating standing/passing waiters beside a table edge as seated guests.

### 6. Temporal Occupancy Estimation ([cv_engine/state_machine.py](../cv_engine/state_machine.py))
- `TemporalOccupancyTracker` eliminates single-frame flicker using a 4-state FSM per table (`ConfirmationPhase`):
  - `VACANT` $\rightarrow$ `CONFIRMING_OCCUPIED` $\rightarrow$ `OCCUPIED` once continuous person presence meets `occupy_confirm_seconds` (default `5.0s` in runtime config).
  - Brief frame dropouts inside `confirm_grace_seconds` / `grace_period_seconds` (default `6.0s`) preserve confirmation/occupancy state instead of resetting immediately.
  - `OCCUPIED` $\rightarrow$ `CONFIRMING_VACANT` $\rightarrow$ `VACANT` only after sustained emptiness exceeds `vacate_confirm_seconds` (default `12.0s`).

### 7. Autonomous Table-Layout Intelligence ([cv_engine/layout_intelligence.py](../cv_engine/layout_intelligence.py) & [cv_engine/multi_cam_layout.py](../cv_engine/multi_cam_layout.py))
- **`LayoutStateEngine`** inspects persistent physical tracks (`T1`, `T2`, ...) and decides when pairs/groups form connected components:
  - Evaluates exact edge/polygon boundary gap, orientation alignment, and collinear lateral overlap (explicitly preventing diagonal/corner false merges across narrow aisles).
  - Requires temporal confirmation (`merge_confirm_seconds`, `separate_confirm_seconds`, `min_confirm_observations`) via hysteresis `PairLinkState` objects before emitting `LayoutEvent` transitions (`TABLE_JOINED`, `TABLE_SEPARATED`, `TABLE_MOVED`, `TABLE_DISCOVERED`, `TABLE_REMOVED`).
  - Forms deterministic sorted logical names from constituent physical IDs (`T1+T2`, `T2+T4`, `T1+T2+T3`), preserving physical polygons (`physical_polygons_norm`), combined capacity, and individual physical ID provenance (`constituent_physical_ids`).
- **`MultiCameraLayoutCoordinator`** coordinates multiple camera views per restaurant:
  - `_SharedPhysicalIDAllocator` allocates globally non-overlapping `T1..Tn` physical IDs across disjoint cameras.
  - Cameras declaring a `shared_coverage_group` in `CameraFloorTransform` can deduplicate overlapping floor regions, while disconnected cameras hold their last confirmed layout gracefully.
  - `attribute_physical_occupancy` projects seated guest counts inside a joined table back onto constituent physical tables and raises an `uncertain` seam flag when diners straddle join boundaries.

### 8. Backend Synchronization & Live Dashboard Updates
- In integrated mode (`CVRunnerService` in [backend/app/services/cv_runner.py](../backend/app/services/cv_runner.py)) or standalone CLI mode (`python -m cv_engine.pipeline` posting to `cv_ingest_router.py`), updates flow into `StateManager` ([state_manager.py](../backend/app/services/state_manager.py)):
  - `apply_layout_update` synchronizes logical SQLite rows (`is_merged`, `constituent_physical_ids`, `layout_state`, `occupancy_uncertain`) while preserving active occupancy timestamps (`occupied_since`) when `T1` and `T2` join or split back apart.
  - `WebSocketManager.broadcast_threadsafe` sends initial `snapshot` payloads on connect and incremental `table_updated`, `tables_snapshot`, `layout_updated`, `overview_updated`, `camera_health`, `cv_overlay`, and `notification_created` messages over `/ws/live`, immediately re-rendering the React `FloorPlanCanvas` and operational queues.
