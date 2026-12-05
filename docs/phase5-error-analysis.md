# Phase 5 Stage A — Comprehensive Computer Vision Error Analysis

> **Baseline Preservation Notice:** All baseline metrics referenced below come verbatim from the preserved Phase 4 synthetic validation run [`SYNTH20_20261205T085208Z_efd65c`](synthetic-validation-report.md) (`commit fdcc172`, `20` synthetic scenarios, `780` total frames, `category = "synthetic"`). Ground-truth datasets, annotations, and original Phase 4 records were inspected read-only and never modified.

---

## 1. Executive Summary of Phase 4 Baseline Metrics

| Pipeline Subsystem | Baseline Metric (`SYNTH20_20261205T085208Z_efd65c`) | Quantitative Observation |
| :--- | :--- | :--- |
| **Person Detection (`yolov8s.pt`, `conf=0.35`)** | Precision `91.83%`, Recall `93.14%`, **F1 `92.48%`** | `TP=1045`, `FP=93`, `FN=77` across `780` frames |
| **Table Segmentation (`yolov8s-seg.pt`, `conf=0.22`)** | **Mean Recall `46.63%`** | `236 / 424` stride-4 GT tables missed (`196` occluded, `40` unoccluded) |
| **Temporal Occupancy (`TemporalOccupancyTracker`)** | Precision `98.59%`, Recall `76.40%`, **F1 `86.09%`** | `TP=628`, `FP=9`, `TN=754`, `FN=194`, `false_trans=22`, `missed_trans=0` |
| **Physical Table Tracking (`TableTracker`)** | **Mean IDF1 `59.24%`**, `2` ID switches | `0.9841` empty (`S01`), `0.0000` (`S07`/`S08`), `2` identity swap switches (`S15`) |

---

## 2. Subsystem A — Table Detection & Segmentation Error Analysis (`46.63%` Recall)

### Quantitative Stride-4 Audit (`424` sampled GT table instances across `20` scenarios)

Diagnostic re-evaluation separating model confidence (`0.22` vs `0.05`), occlusion overlap, OpenCV contour recovery (`detect_tabletop_contours_fallback`), COCO `chair` (`class 56`) corroboration, and raw polygon IoU yielded:

- **Total Missed GT Tables at `conf=0.22`:** **`236 / 424`** (`55.7%` miss rate on stride-4 audit).
  - **Occluded by Person (`IoU(table, gt_person) > 0.01`):** `196 / 209` occluded tables missed (**`93.8%` miss rate under seated patrons**).
  - **Unoccluded:** `40 / 215` unoccluded tables missed (`S10` obstacle occlusion `8/16`, `S15` moving tables `9/36`, `S16` simultaneous rearrangement `21/30` unoccluded + `20` occluded, `S20` blackout `2/10`).
- **Confidence Calibration Recovery (`conf=0.05..0.22`):** **`106 / 236`** missed tables (`44.9%`) were actively predicted by `yolov8s-seg.pt` at confidence between `0.05` and `0.22` (`S02`: `6/8`, `S03`: `9/27`, `S08`: `18/18`, `S10`: `8/8`, `S14`: `8/11`, `S15`: `9/9`, `S16`: `30/41`).
- **Chair-Context Evidence:** **`124 / 236`** missed tables (`52.5%`) were surrounded by `>= 2` high-confidence COCO `chair` detections (`class 56`) already returned by `TableDetector.detect()` inside the same inference call.
- **Geometric Contour Recovery:** **`205 / 236`** missed tables (`86.9%`) matched candidates emitted by `detect_tabletop_contours_fallback()`. Note carefully: `TableDetector.detect()` line 373 previously gated contour fallback behind `if self.enable_contour_supplement and not enriched:`, which **disabled contour recovery whenever at least 1 other empty table was detected in the frame**, and `enable_contour_supplement` defaulted to `False`.
- **Mask / Polygon Geometry Audit (`188` BBox-matched detections with `BBox IoU >= 0.50`):**
  - Raw polygon IoU averaged **`0.2141`** (min `0.1132`, max `0.5040`) even on frames with `BBox IoU = 0.88–0.96` (`S01` frame 0: `T1 box_iou=0.888, poly_iou=0.203`; `T2 box_iou=0.904, poly_iou=0.219`).
  - Inspecting exact predicted vertices in `S01` frame 0 (`pred_poly` `n=8..11`) revealed **two distinct confirmed causes**:
    1. **Self-intersecting / Fragmented `approxPolyDP` Mask Extraction (Model + Post-processing Failure):** `yolov8s-seg.pt` predicts porous interior wood-edge masks around objects/chairs; running `cv2.approxPolyDP` directly without `cv2.convexHull` or morphological fill produces bowtie/zigzag polygons (`(0.291, 0.35) -> (0.169, 0.417) -> (0.291, 0.35) -> (0.144, 0.381)`) spanning primarily the upper half of the sprite (`y in [0.347..0.447]`) instead of the coherent tabletop polygon.
    2. **Evaluation Geometry Distinction:** In synthetic ground truth, `table.polygon_norm` spans the full rectangular sprite bounding footprint (`[0.345..0.615]` height including protruding top/bottom chairs), whereas YOLO instance masks exclude transparent/chair corners. Both real mask fragmentation *and* tight tabletop-vs-sprite GT conventions contribute to low `poly_iou`.

### Separated Table Failure Taxonomy

| Failure Mode | Evidence / Representative Scenarios | Status | Severity |
| :--- | :--- | :--- | :---: |
| **1. Occlusion-related missed detection (`conf < 0.22`)** | `S02` (`8/8` occ missed), `S03` (`27/27`), `S07` (`8/8`), `S08` (`18/18`), `S13` (`11/11`), `S18` (`36/36`) | **Confirmed** | Critical |
| **2. Over-strict confidence cutoff (`0.22` drops valid `0.10–0.21` preds)** | `106/236` missed tables present in `[0.05..0.22]`; e.g., `S08` (`18/18`), `S15` (`9/9`) | **Confirmed** | High |
| **3. Non-convex jagged `approxPolyDP` polygon extraction** | `S01` f0 `T1` (`box_iou=0.888`, `poly_iou=0.203`, concave bowtie vertices) | **Confirmed** | High |
| **4. Disabled / all-or-nothing contour supplement & missing temporal recovery** | `S10` (`8/8` partially occluded), `S15`, `S16` (`41/50` missed); fallback never ran when `>=1` YOLO table existed | **Confirmed** | High |
| **5. Composite blob merging adjacent closely-spaced tables** | `S15` f14–f30 (`1` detection instead of `2` during edge contact) | **Confirmed** | High |
| **6. Duplicate detections within same frame** | `1` duplicate total across `780` frames (`S19`) — `deduplicate_table_detections` is already effective | **Confirmed (Low impact)** | Low |
| **7. Severe angle / low-light perspective sensitivity** | `S17` (`dim`: empty table `1.0` recall, `0` contour recovery due to low edge contrast) | **Confirmed** | Medium |

---

## 3. Subsystem B — Person Detection Error Analysis (`92.48%` F1)

Diagnostic checks across representative subsets (`S02`, `S06`, `S08`, `S09`, `S13`, `S14`, `S18`, `S19`, `S20`) separated the **`93` False Positives** and **`77` False Negatives**:

1. **Duplicate / Nested Boxes on Single People (`>= 50` of `93` FPs — Confirmed):**
   - `SYNTH20` recorded `person_fp = 18` (`S06`), `6` (`S13`), and `26` (`S14`).
   - Micro-check verifying every FP against GT boxes at `IoU >= 0.50` found **`0` non-person background FPs** in `S06`, `S13`, and `S14` — proving all `50` FPs were **duplicate lower-confidence boxes** overlapping the exact same person (`YOLOPersonDetector` passed Ultralytics default NMS `iou=0.70` with zero post-NMS nested containment filtering in `cv_engine/detector.py`).
2. **Threshold Borderline Misses Under Crowding & Noise (`S08`, `S18`, `S19`, `S20` — Confirmed):**
   - Lowering person threshold probe to `0.10` recovered `29/29` missed stride-4 detections in crowded `S18` (`tp@0.35=52`, `tp@0.10..0.35=29`) and `5/5` in degraded `640x360` blurry `S19` (`tp@0.35=3`, `tp@0.10..0.35=5`).
   - Raising raw recall via global low confidence risks background/aisle FPs; **hypothesis to test**: tightening NMS/containment suppression (`deduplicate_person_boxes` -> removes FPs) plus either slight confidence calibration (`0.28–0.32` instead of `0.35`) or ROI-scoped low-confidence recovery inside active table ROIs.
3. **Hard Foreground Pillar Occlusion Boundary (`S09_partial_human_occlusion` — Confirmed Visibility Limit):**
   - In `S09` (frames `0, 8, 16`), `yolov8s.pt` *did* detect the visible right half of the patron at `conf=0.43–0.44` (`[0.450, 0.343, 0.485, 0.528]`), yet full-body GT spans `[0.416, 0.345, 0.484, 0.515]`, capping `IoU(GT, pred)` at `0.459–0.469 < 0.50` (`0` TP and `+39` FP under `IoU>=0.50` matching). Because the left half of the guest is physically behind an opaque foreground pillar, **box-level detectors cannot infer full hidden extent without hallucination**. Occupancy in `S09` nonetheless achieved `0.8571` F1 cleanly.
4. **Waiter False Triggers (`S04`, `S05`):** **`0` FP**, **`0` false occupancy transitions** — standing posture + confirmation hysteresis already reject passing staff reliably.

---

## 4. Subsystem C — Occupancy Estimation Error Analysis (`86.09%` F1, `76.40%` Recall)

Re-running frame-by-frame `TemporalOccupancyTracker(2.0, 4.0, 2.0)` + `assign_people_to_tables` isolated **every single `FN_vacant` and `false_transition`** across all `20` scenarios:

| Error Attribution Category | Count | Share of Errors | Root Cause Mechanism |
| :--- | :---: | :---: | :--- |
| **`FN_vacant`: Startup Confirmation Warmup (`t <= 2.25 s`)** | **`177` frames** | **~`91%` of `FN_vacant`** | Scenarios starting with seated patrons at `frame 0` initialize `TemporalOccupancyTracker` in `VACANT`, incurring `8` mandatory FN frames/table during `occupy_confirm_seconds = 2.0 s` (`S18`: `40` frames across 5 tables, `S03`: `24`, `S16`: `16`). |
| **`FN_vacant`: Person-Detection Delay / Post-Warmup Confirm** | **`31` frames** | ~`16%` (incl. `S08`, `S11`, `S13`, `S14`) | `S08`: missed person boxes on `T1` (`f0..f10`) delayed onset by `2.75 s` (`fn_fsm=8`, `fn_assoc=2`); `S11`: genuine entry onset (`2.0 s` confirm lag = `7` frames). |
| **`false_transitions`: Pre-Occupied Scenario Initialization** | **`21` events** | **`95.5%` (`21/22`)** | `evaluate_occupancy_sequence()` extracts GT transitions strictly between consecutive frames (`f[i-1] -> f[i]`). Scenarios starting already `OCCUPIED` at `t=0` have `gt_transitions = 0`, so the pipeline's single legitimate initial confirmation (`VACANT -> OCCUPIED` at `t=2.0 s`) registers as `false_transitions = 1` per initial occupied table! |
| **`false_transitions`: Runtime Spurious Toggle** | **`1` event** | `4.5%` (`1/22`) | Single post-onset transition offset in `S12` or join boundary. |
| **`FP_occupied`: Vacate Hysteresis Tail (`S12`)** | **`9` frames** | **`100%` of `FP_occupied`** | Expected `vacate_confirm_seconds = 4.0 s` confirmation tail after diner walks away at `t=6 s` (`S12`: `0` FPs in all other `19` scenarios!). |

### Key Architectural Conclusion for Stage C & D
1. `assign_people_to_tables()` has **tiny spatial mismatch error** (`2` frames across `780` frames), showing existing polygon overlap + posture filtering works well when people are detected.
2. However, `TemporalOccupancyTracker` currently treats every occupancy onset blindly (no distinction between low-confidence flickering aisle noise vs strong high-confidence seated detections corroborated by static seat/table priors, and resets/re-confirms if a logical table ID changes without `seed_occupied()` or if brief dropouts straddle confirmation boundaries).
3. Furthermore, occupancy precision (`98.59%`) should **not** be sacrificed via naive `occupy_confirm_seconds -> 0` (which would break `S04`/`S05` waiter rejection!). Any FSM improvement (`hypothesis`: fast multi-frame high-confidence / seated posture acceleration, e.g. faster confirmation when `in_core` + seated posture + high conf persists cleanly, vs slower `2.0s+` for borderline fringe detections, plus blackout-aware grace handling) must maintain `0` false triggers on `S04`/`S05`.

---

## 5. Subsystem D — Persistent Physical Table Tracking & Layout Error Analysis (`59.24%` IDF1)

Per-frame trace diagnostics across `TableTracker` and `LayoutStateEngine` exposed **two severe bugs and one architectural gap**:

1. **Confirmed Bug — Stale Velocity Extrapolation & Permanent ID Swap During Composite Join (`S15` — Critical):**
   - *Trace evidence (`S15_repeated_join_and_separation`):* At `f10` (`t=2.50s`), `T1` (`x=0.313`, moving right `+vx`) and `T2` (`x=0.683`, moving left `-vx`) converged. At `f14` (`t=3.50s`), `yolov8s-seg` emitted only 1 table detection; `T1` stayed `ACTIVE` (`0.385`) while `T2` entered `OCCLUDED` (`0.647`) **still carrying negative leftward velocity `velocity_xy[0] < 0`**.
   - During frames `f15..f21`, `_association_cost()` extrapolated `pred_cx = T2.centroid + T2.velocity_xy * min(dt, 1.5)` leftward toward `0.52`, and at `f22`, Hungarian matching assigned the **left/merged table detection (`x=0.458`) to `T2`** while pushing `T1` into `OCCLUDED` (`0.386`). When `T1` and `T2` separated at `f34`, `T1` locked onto the **right** table (`0.721`, GT `T2=0.740`) and `T2` locked onto the **left** table (`0.277`, GT `T1=0.260`), resulting in **2 permanent ID switches** (`T1 <-> T2`).
   - *Root Causes in `cv_engine/table_tracker.py`:*
     (a) `velocity_xy` is never damped/decayed when a track goes `OCCLUDED` or when frames miss, causing `pred_cx` to drift wildly into adjacent tracks (`min(dt, 1.5)` still jumps `~0.15` normalized units across frames).
     (b) Spatial/topology invariant: horizontal/vertical non-crossing relative order is ignored, and Pass 1 composite detection (`det.area_norm >= 1.50 * tr.area_norm`) does not trigger when YOLO emits a partial single-table-sized box bridging adjacent close tracks.
2. **Confirmed Gap — Seeded Tables Never Materialize Under Frame-0 Seated Occlusion (`S02`, `S03`, `S07`, `S08`, `S13`, `S14`, `S16`, `S17`, `S18`, `S19`, `S20` — Critical):**
   - `run_synthetic_suite.py` (and `CVRunnerService`) pass known table priors (`seed_tables: Sequence[SeedTableSpec]`) into `TableTracker.__init__()`. However, `TableTracker` leaves `_tracks` **empty** until `min_confirm_frames = 2` YOLO table detections occur on that region (`Pass 4`).
   - Whenever a guest is seated at a table from `t=0`, zero-shot `yolov8s-seg` fails to detect that tabletop (`S07` IDF1=`0.0`, `S08` IDF1=`0.0`, `S03` IDF1=`0.3911`, `S13`/`S14` `final_phys=['T2']`), **blocking both physical table tracking AND autonomous `TABLE_JOINED`/`TABLE_SEPARATED` events** (`S13` `0/1` join, `S14` `0/1` separation, `S16` `0/1` join).
   - *Important Integrity Check:* Pre-seeding known physical priors (`SeedTableSpec`, matching real restaurant floor calibration where configured camera-linked tables exist even when covered by diners!) MUST be tested fairly — **both** with seeded priors properly tracking occluded `OCCLUDED` seeded tables AND unseeded discovery checked separately so we never hide unseeded table detection limitations!
3. **Confirmed Fragmentation Under Noise (`S19`, `frag=1`) & Layout Hysteresis Sensitivity (`S13`, `S14`, `S16`):**
   - `S19` (`640x360` noise/blur) incurred `1` track fragmentation when table confidence oscillated near threshold.
   - `S13`, `S14`, and `S16` failed layout transitions primarily because the occupied table (`T1`) was absent from `tracks`! Once `T1` is recovered via better tabletop detection (confidence + contour + chair/person-occlusion cues) and proper occluded-track tracking, `LayoutStateEngine` must also handle occluded/inferred member separation & edge proximity cleanly (`T1 + T2 -> T1+T2 -> T1, T2`).

---

## 6. Prioritized Hypothesis & Improvement Plan (Stages B–F)

| Priority | Target Subsystem | Confirmed Root Cause | Hypothesis / Proposed Fix | Ablation Stage |
| :---: | :--- | :--- | :--- | :---: |
| **P0** | `table_tracker.py` | Stale `velocity_xy` during `OCCLUDED` swaps `T1 <-> T2` in `S15`; long/occluded tracks drift or drop prematurely | Decay `velocity_xy` exponentially when unmatched (`OCCLUDED`), constrain `pred_cx/pred_cy` jump step, harden IoU+origin anchor weighting in Hungarian matching, and handle `SeedTableSpec` person-occluded survival cleanly | Stage E |
| **P0** | `table_detector.py` | Zero-shot `yolov8s-seg` drops `106` tables in `conf=[0.08..0.22]` (`196` occluded); chair detections unused; jagged concave `approxPolyDP` polygons (`0.214` `poly_iou`); contour supplement skipped when `>=1` YOLO table exists | (1) Convex-hull + oriented-rect-blended mask polygon extraction; (2) Chair-corroborated dual-threshold (`0.10..0.22` kept ONLY near `>=2` COCO chairs); (3) Additive spatial-IoU-deduplicated geometric contour supplement for un-detected tables (gated by solidity/aspect & person-exclusion filters); (4) Lightweight temporal table persistence / occlusion-aware memory | Stage B |
| **P1** | `detector.py` | Default YOLO NMS `iou=0.70` leaves duplicate overlapping person boxes (`>=50` FPs in `S06`, `S13`, `S14`) | Add tighter NMS / containment deduplication (`iou=0.50` / containment >= `0.78`) in `YOLOPersonDetector`; evaluate gentle confidence calibration (`0.30`–`0.35`) without hurting precision | Stage C |
| **P1** | `geometry.py` & `state_machine.py` | Transient slow warmup & noise dropouts during seated occupancy; `S08` slow confirm due to intermittent misses | Test ROI-aware confidence/posture-weighted confirmation (`in_core` seated fast-track vs borderline `occupy_confirm_seconds` preserved to protect `S04`/`S05`) + blackout-tolerant confirmation state continuity | Stage C & D |
| **P2** | `layout_intelligence.py` | Join/sep fails when 1 member is `OCCLUDED` (`S13`, `S14`, `S16`) | Ensure `OCCLUDED` tracks with stable/inferred polygons still participate in separation/join geometry cleanly without phantom false merges (`L01`–`L10` regression must stay `10/10`) | Stage E / G |

*(Note: All Stage B–F experiments will keep ground-truth annotations, 20 scenarios, and evaluation metrics (`evaluation/*.py`) strictly invariant for valid Phase 4 vs Phase 5 comparison.)*
