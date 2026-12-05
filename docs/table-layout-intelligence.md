# Autonomous Table-Layout Intelligence

This document explains how **TablePulse AI** autonomously discovers physical dining tables, preserves persistent table identities across frames and occlusions, confirms temporary table joining (`T1+T2`) and separation back into individual tables (`T1`, `T2`), and preserves live occupancy state without requiring manual floor-plan re-drawing.

---

## 1. Autonomous Layout Lifecycle Diagram

```mermaid
flowchart TD
    FRAME["Video Frame Ingestion<br/>(CameraPipelineWorker / VideoTestingService)"] --> TDET["TableDetector.detect()<br/>(yolov8s-seg.pt COCO 60 dining table + deduplicate_table_detections)"]
    TDET --> TRK["TableTracker.update()<br/>(Hungarian bipartite match: centroid dist + IoU + size ratio + orientation + motion)"]

    TRK --> SEED["Physical Tracks Preserved<br/>(T1, T2, ... | Occlusion survival up to lost_ttl_seconds=25s)"]
    TRK --> COMP["Composite Merged-Surface Continuity<br/>(If single combined polygon covers T1 & T2, preserve T1 & T2 instead of spawning T3)"]
    SEED --> GEOM
    COMP --> GEOM

    GEOM["LayoutStateEngine._pair_should_join_signal(T1, T2)<br/>Multi-Frame Geometric Analysis"] --> GATES{"Anti-False-Merge Gates<br/>1. gap_ratio ≤ 0.24 & edge_gap ≤ 0.032?<br/>2. angle_diff ≤ 20 deg & lateral_overlap ≥ 0.45?<br/>3. No intervening person in gap (edge_gap below 0.025 or no midpoint person ≤ 0.045)?"}

    GATES -->|"Gate Fails (e.g., open aisle, diagonal corners, standing passerby)"| NO_MERGE["Reject / Reset Join Timer<br/>Keep T1 and T2 Separate Logical Tables"]
    GATES -->|"All Gates Hold (or composite_group_hint matches)"| JOIN_HYST{"Join Hysteresis Confirmed?<br/>elapsed ≥ merge_confirm_seconds (2.5s)<br/>AND join_obs_count ≥ min_confirm_observations (3)"}

    JOIN_HYST -->|"Not yet confirmed"| WAIT_J["Remain Separate (T1, T2)<br/>Increment join_obs_count"]
    JOIN_HYST -->|"Confirmed"| LOG_JOIN["Union-Find Connected Component<br/>Logical ID: T1+T2 (sorted physical_ids)<br/>Emit LayoutEvent: TABLE_JOINED"]

    LOG_JOIN --> PRESERVE["StateManager.apply_layout_update()<br/>1. Close individual occupancy_sessions safely<br/>2. Create logical T1+T2 row (is_merged=true, constituent_physical_ids=['T1','T2'])<br/>3. Preserve earliest occupied_since & detected_people_count + combined expanded polygon<br/>4. Broadcast layout_updated, tables_snapshot, overview_updated (/ws/live)"]

    PRESERVE --> MON_SEP["Subsequent Frame Evaluation on Merged Pair (T1, T2)"]
    MON_SEP --> SEP_SIG{"Physical Separation Signal?<br/>gap_ratio ≥ 0.34 & edge_gap ≥ 0.042<br/>OR edge_gap ≥ 0.0609<br/>OR lateral_overlap below 0.20 OR angle_diff > 32 deg"}

    SEP_SIG -->|"Still joined"| PRESERVE
    SEP_SIG -->|"Separated signal"| SEP_HYST{"Separation Hysteresis Confirmed?<br/>elapsed ≥ separate_confirm_seconds (2.5s)<br/>AND separate_obs_count ≥ 3"}

    SEP_HYST -->|"Single-frame jitter"| MON_SEP
    SEP_HYST -->|"Confirmed"| LOG_SPLIT["Emit LayoutEvent: TABLE_SEPARATED<br/>Mark layout_state = SEPARATED (8s transient marker)"]

    LOG_SPLIT --> RESTORE["Restore Original Physical Identities T1 & T2<br/>attribute_physical_occupancy() recalculates guests per physical polygon<br/>(Sets occupancy_uncertain=true if guest straddles join seam)<br/>Preserve occupied_since where still seated -> Broadcast /ws/live"]
```

---

## 2. Physical vs. Logical Table Identities

TablePulse AI maintains a strict architectural separation between **physical tables** (real pieces of dining furniture) and **logical tables** (how tables are presented and managed on the active restaurant floor plan):

- **Physical Table Identity (`PhysicalTableTrack` in [cv_engine/table_tracker.py](../cv_engine/table_tracker.py)):**
  - Each physical tabletop receives a persistent monotonic identity (`T1`, `T2`, `T3`, ...), sorted naturally via `natural_table_sort_key()`.
  - If a table is pre-seeded from saved camera ROIs (`SeedTableSpec`), `TableTracker._allocate_physical_id()` binds the detected region back to its existing `T`-number before allocating new IDs.
  - Physical tracks store smoothed normalized bounding boxes (`bbox_norm`), smoothed polygons (`polygon_norm`), `centroid_norm`, `orientation_deg`, estimated capacity (`estimated_seats` from `nearby_chair_count` or normalized area), velocity vector (`velocity_xy`), and origin drift (`moved_from_origin`).
- **Logical Table Identity (`LogicalTableState` in [cv_engine/layout_intelligence.py](../cv_engine/layout_intelligence.py)):**
  - Derived deterministically on every layout scan via Union-Find connected components over confirmed physical pairs.
  - Standalone physical table `T1` produces logical ID `"T1"` (`is_merged=False`, `physical_ids=("T1",)`).
  - Joined tables `T1` and `T2` produce deterministic sorted `"+"` logical ID `"T1+T2"` (`is_merged=True`, `physical_ids=("T1", "T2")`). Non-consecutive joins follow the same canonical rule (e.g., `"T2+T4"`, `"T1+T2+T3"`).
  - SQLite rows (`tables` in [sqlite_store.py](../backend/app/storage/sqlite_store.py)) persist both `table_number` (`"T1+T2"`) and `constituent_physical_ids` (`["T1", "T2"]`) so provenance is never lost.

---

## 3. Tracking and Identity Persistence

`TableTracker` preserves physical identities across three common dining-room challenges:

1. **Optimal Bipartite Data Association:**
   `_association_cost()` computes matching cost from velocity-predicted centroid distance (`dist * 3.0`), bounding-box IoU (`(1 - iou) * 0.85`), area ratio penalty (heavier penalty above `1.60x` to discourage matching a merged blob solely to one table), circularly folded orientation difference, and consecutive lost-frame penalty. Matching uses an exact $O(n^3)$ Hungarian solver (`_solve_assignment()`).
2. **Occlusion Survival:**
   When waiters or seated guests temporarily obscure a tabletop, tracks enter an occluded/missed grace window (`occlusion_grace_seconds=5.0s` default) before transitioning to `LOST` (`lost_ttl_seconds=25.0s`), preventing duplicate ID churn.
3. **Composite Merged-Surface Continuity:**
   When two tables (`T1`, `T2`) are pushed edge-to-edge, segmentation models (`yolov8s-seg.pt`) frequently stop emitting two separate masks and emit one large combined tabletop polygon. `TableTracker` identifies candidate composite detections covering two active tracks, splits/projects sub-polygons back onto `T1` and `T2`, sets `composite_group_hint`, and preserves both physical tracks instead of creating a phantom `T3`.

---

## 4. Joining, Separation, and Anti-False-Merge Logic

`LayoutStateEngine` ([layout_intelligence.py](../cv_engine/layout_intelligence.py)) prevents single-frame noise and unrelated neighboring tables from falsely merging:

### Anti-False-Merge Conditions (`_pair_should_join_signal`)
A pair `(Ta, Tb)` produces positive join evidence **only** when either `composite_group_hint` binds them together or **all three** geometric/scene checks pass simultaneously:
1. **Normalized Boundary Proximity:** Using exact shortest polygon distance (`cv2.pointPolygonTest`) combined with bounding-box gap, `gap_ratio <= join_max_gap_ratio` (`0.24`) AND `edge_gap <= join_max_gap_norm` (`0.032`).
2. **Collinear & Orientation Alignment:** `_angle_diff_deg(Ta, Tb) <= max_angle_diff_deg` (`20.0` deg) AND lateral perpendicular overlap `>= min_lateral_overlap` (`0.45`). Diagonal or corner-adjacent tables fail lateral overlap cleanly.
3. **Intervening Aisle / Passerby Check (`_has_intervening_obstacle_or_aisle`):** If `edge_gap >= 0.025` and a detected person's bounding-box center lies within `0.045` normalized units of the midpoint between `Ta` and `Tb`, the gap is treated as an open walkway rather than a table join.

### Temporal Confirmation & Separation Hysteresis
- **Joining:** `join_sig` must hold continuously across `elapsed >= merge_confirm_seconds` (`2.5s` default in `LayoutStateEngine`; `2.0s` configured by `CVRunnerService` tests or overridden per caller) and `join_obs_count >= min_confirm_observations` (`3` observations). Confirmed merges emit `TABLE_JOINED`.
- **Separation:** Uses wider hysteresis thresholds (`gap_ratio >= 0.34` with `edge_gap >= 0.042`, or `edge_gap >= 0.0609`, or `lateral_overlap < 0.20`, or orientation difference `> 32.0` deg) sustained for `separate_confirm_seconds` (`2.5s`) and `>= 3` observations before emitting `TABLE_SEPARATED` and restoring individual `T1` and `T2` logical entries (`layout_state="SEPARATED"` for `8.0s`).
- **Relocation:** Significant centroid displacement (`shift >= 0.045` normalized units) emits `TABLE_MOVED` and updates floor coordinates in place.

---

## 5. Occupancy Preservation During Layout Changes

When physical layouts change dynamically, [StateManager.apply_layout_update()](../backend/app/services/state_manager.py#L523-L705) preserves active dining context across database transitions:

1. **Lookup Superseded Ancestors:** Before removing superseded table rows (e.g., `T1` and `T2` replaced by `T1+T2`, or `T1+T2` replaced by `T1` and `T2`), `StateManager` maps every `constituent_physical_id` to its prior table row and safely closes active rows in `occupancy_sessions`.
2. **Occupancy Attribution & Continuity:** `attribute_physical_occupancy()` ([cv_engine/multi_cam_layout.py](../cv_engine/multi_cam_layout.py)) scores each seated `PersonBox` against each `physical_polygons_norm` inside the logical group:
   - During a **Join (`T1, T2` $\rightarrow$ `T1+T2`)**: Active `OCCUPIED` state carries onto `T1+T2`, preserving the earliest prior `occupied_since` timestamp (`min(prev_occupied)`) and opening a corresponding occupancy session.
   - During a **Split (`T1+T2` $\rightarrow$ `T1`, `T2`)**: Only the physical constituent(s) with attributed seated guests remain `OCCUPIED` (retaining `occupied_since` if already seated); empty constituent tables restore cleanly to `AVAILABLE` rather than falsely inheriting occupancy.
   - **Seam Uncertainty Flagging:** If a guest sits right across the join boundary (`min` distance / marginal score difference `<= 0.12` between two physical polygons), `occupancy_uncertain=True` is set and surfaced on the dashboard UI.
3. **ROI Hot-Reload:** `apply_layout_update()` returns expanded occupancy polygons (`_expand_polygon(..., scale=1.28)` covering seated chairs) back to `CameraPipelineWorker.rois` immediately so person-to-table tracking switches seamlessly onto the new logical ROI.

---

## 6. Multi-Camera Considerations ([cv_engine/multi_cam_layout.py](../cv_engine/multi_cam_layout.py))

- **Disjoint Multi-Camera Allocation:** `_SharedPhysicalIDAllocator` maintains a restaurant-wide counter so Camera 1 (`T1..T4`) and Camera 2 (`T5..T8`) never collide on identical physical table IDs.
- **Explicit Shared-View Deduplication Only:** `MultiCameraLayoutCoordinator.get_unified_layout()` deduplicates detections across different cameras (`IoU >= 0.42`, orientation diff `<= 20` deg) **only** when cameras declare an identical `shared_coverage_group` in `CameraFloorTransform`. Disjoint cameras never accidentally collapse unrelated tables.
- **Camera Dropout Resilience:** `mark_camera_disconnected()` preserves the camera's last confirmed logical layout for `dropout_preserve_seconds` (`30.0s` default) to prevent transient network hiccups from erasing tables.

---

## 7. Current Limitations

1. **Monocular Normalized Distance Assumption:** Edge gap (`0.032`) and shift (`0.045`) thresholds operate in normalized `[0..1]` image coordinates rather than calibrated metric ground-plane centimeters; steep perspective angles distort apparent gaps between near-camera and far-camera tables unless `CameraFloorTransform` scaling is supplied.
2. **Domain Shift in Pretrained Tabletop Weights:** Default `yolov8s-seg.pt` relies on zero-shot COCO class `60` (`dining table`), which can fragment or miss heavily cluttered tables, dark tablecloths, or unusual furniture shapes without venue fine-tuning.
3. **Overlap Calibration Dependency:** Multi-camera deduplication requires explicit `CameraFloorTransform` (`offset_x`, `offset_y`, `scale_x`, `scale_y`, `shared_coverage_group`) configuration; automatic homography estimation across uncalibrated cameras is not yet implemented.
4. **Empirical Real-World Validation:** Current automated validation covers 14 deterministic layout scenarios (`cv_engine/tests/test_phase4_evaluation.py`), controlled join/split video E2E tests (`backend/tests/test_phase4_2_autonomous_e2e.py`), and qualitative smoke testing on a CC-BY-SA clip; large-scale annotated multi-restaurant CCTV quantitative accuracy remains planned (`docs/experiments.md`).
