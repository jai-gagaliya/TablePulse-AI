# Phase 5 — Computer Vision Improvement, Controlled Ablation & Performance Report

> **Dataset Category & Scientific Integrity Statement:** All accuracy, segmentation, occupancy, tracking, and layout metrics below were measured strictly under **`category = "synthetic"`** on the exact preserved 20-scenario benchmark suite ([`S01`–`S20`, `780` frames, `seed = 100`](synthetic-validation-report.md)). Original Phase 4 baseline records (`SYNTH20_20261205T085208Z_efd65c`, commit `fdcc172`) remain untouched. Real-world dining-room ground-truth accuracy (`labelled_real`) remains **`NOT EVALUATED`**.

Related documentation:
- [Phase 5 Stage A Error Analysis](phase5-error-analysis.md)
- [Phase 4 Synthetic Validation Report](synthetic-validation-report.md)
- [CV Pipeline Architecture](cv-pipeline.md)
- [Model Benchmarks & Scaling](model-benchmarks.md)

---

## 1. Preserved Phase 4 Baseline (`E0_Baseline` / `SYNTH20_20261205T085208Z_efd65c`)

| Subsystem | Metric | Phase 4 Baseline |
| :--- | :--- | :---: |
| **Person Detection (`yolov8s.pt`, `conf=0.35`, `nms_iou=0.70`)** | Precision / Recall / F1 | `91.83%` / `93.14%` / `92.48%` (`TP=1045, FP=93, FN=77`) |
| **Table Segmentation (`yolov8s-seg.pt`, `conf=0.22`)** | Mean Box Recall / Poly Recall@0.50 | `46.63%` / `0.16%` (`Box Prec = 99.87%`) |
| **Occupancy Estimation (`TemporalOccupancyTracker(2.0, 4.0, 2.0)`)** | Precision / Recall / F1 | `98.59%` / `76.40%` / `86.09%` (`false_trans=22, missed_trans=0`) |
| **Physical Table Tracking (`TableTracker`)** | Mean IDF1 / ID Switches / Frags | `59.24%` / `2` / `1` |
| **Autonomous Layout Events** | Joins / Separations Observed vs GT | `1/4` joins, `1/2` separations |

---

## 2. Identified Failure Modes & Root Causes (Stage A Summary)

Full diagnostic evidence is documented in [docs/phase5-error-analysis.md](phase5-error-analysis.md):
1. **Seated-Patron Tabletop Occlusion & Conservative Thresholding (`TableDetector`):** `236/424` stride-4 GT tables were missed (`196` occluded); `106` were actively detected by `yolov8s-seg.pt` at `conf = 0.08..0.22`, and `124` were surrounded by `>= 2` COCO `chair` detections (`class 56`).
2. **Concave Jagged Mask Polygons (`poly_iou = 0.2141` mean):** Running `approxPolyDP` directly on porous YOLO mask contours generated bowtie/self-intersecting partial polygons (`0.16%` Poly Recall@0.50).
3. **Duplicate Nested Person Boxes (`YOLOPersonDetector`):** `50+` of the `93` baseline person FPs (`S06`: `18`, `S13`: `6`, `S14`: `26`) had `0` background FPs (`IoU < 0.50` = `0`); all were duplicate nested boxes surviving Ultralytics default NMS `iou=0.70`.
4. **Hysteresis Warmup & Intermittent Dropouts (`TemporalOccupancyTracker`):** `177/194` `FN_vacant` frames and `21/22` `false_transitions` stemmed from pre-occupied scenarios starting `VACANT` at `t=0` and waiting `2.0s` (`occupy_confirm_seconds`). Meanwhile, `S08` lost `10` person detections delaying confirmation.
5. **Stale Velocity Extrapolation & Unmaterialized Seeds (`TableTracker`):** Unmatched occluded tracks retained stale `velocity_xy`, causing `T2` to extrapolate across `T1` during `S15` (`2` ID switches `T1 <-> T2`); additionally, `SeedTableSpec` tables occluded from `frame 0` never materialized until 2 raw YOLO hits (`IDF1 = 0.000` in `S07`, `S08`).

---

## 3. Improvements Implemented vs. Rejected

### Implemented & Verified
| Component | Change Implemented | Rationale & Evidence | Default Status |
| :--- | :--- | :--- | :---: |
| **`TableDetector`** ([cv_engine/table_detector.py](../cv_engine/table_detector.py)) | `convex_mask_hull` (`cv2.convexHull` before `approxPolyDP`) + `sliver_box_completion` (bbox completion when convex mask < 45% box area) | Fixes self-intersecting bowtie polygons cleanly; Poly Recall@0.50 rises `0.16% -> 52.34%` (YOLO-only) with `0 ms` overhead | **Enabled by default** |
| **`TableDetector`** | `chair_corroborated_low_conf` (`low_conf_floor=0.08`, kept only when `nearby_chairs >= 2` or `(person_occ and nearby_chairs >= 1)`, suppressing overlaps >= `0.05` IoU or `0.15` containment against high-conf tables) | Recovers occluded tables without phantom splits on `phase4_2_join_separate.mp4`; raises Table Recall `46.63% -> 63.10%` at `99.91%` Precision and `2.55x` more `yolo_seg` detections on `Restoracio_en_Limo` | **Enabled by default** |
| **`TableDetector`** | `additive_contour_supplement` with table-swallow (`>=0.45`) and standing-waiter aisle-bridge suppression (`area>=0.06`, `aspect>=1.95`, containment `>=0.55`) | Fills remaining unoccluded/edge-visible planar tabletops (`90.20%` Table Recall, `3/4` joins, `0` false joins on `S18`), `+16 ms/frame` cost; kept **opt-in** outside planar overhead scenes to prevent false triggers on cluttered real floors | Opt-in (`False` default) |
| **`YOLOPersonDetector`** ([cv_engine/detector.py](../cv_engine/detector.py)) | `deduplicate_person_boxes()` (`nms_iou=0.50`, `dedup_containment=0.78`, `dedup_iou=0.50`) + `conf=0.30` calibration (`E2`) | Cuts duplicate FPs `93 -> 32`, lifts Precision `91.83% -> 97.09%` and Person F1 `92.48% -> 96.13%` (`-0.2 ms`) | `nms_iou=0.50` & dedup **enabled by default** |
| **`TemporalOccupancyTracker`** ([cv_engine/state_machine.py](../cv_engine/state_machine.py)) | `seated_fast_confirm_seconds` (fast confirmation when real matched confidence `>= 0.58`) + `inherit_occupancy()` across join/split transitions | Lifts Occupancy Recall `76.40% -> 81.14%` (`F1: 86.09% -> 89.05%`) while maintaining `98.67%` Precision and `0` false waiter triggers on `S04`/`S05` | Opt-in (`None` default to preserve exact timing unit contracts) |
| **`TableTracker`** ([cv_engine/table_tracker.py](../cv_engine/table_tracker.py)) | `damp_occluded_velocity` (`0.40x` exponential decay when unmatched + `dt` step clamp `0.25–0.40s`) + `materialize_occluded_seeds` (activates occluded `SeedTableSpec` only when overlapped by a detected person) | Eliminates `S15` `T1 <-> T2` velocity swap (`IDSw: 2 -> 0`, `S15 IDF1: 0.566 -> 0.993`); prevents `IDF1 = 0.0` on frame-0 occluded tables (`mean IDF1: 59.24% -> 93.31%` isolated, `99.22%` combined) | **Enabled by default** |

### Approaches Tested & Rejected
1. **Unfiltered `low_conf_floor = 0.08` with `nearby_ch >= 1` or weak `person_occ` alone (REJECTED):** Triggered phantom edge-sliver tracks (`T3`, `T4`, `T5`) and `5` false joins on `phase4_2_join_separate.mp4` (`f12`/`f14`: `0.17`-conf edge sliver with `0` nearby chairs). Fixed cleanly via fragment overlap suppression and strict `nearby_ch >= 2` / `(person_occ and nearby_ch >= 1)`.
2. **Unfiltered `additive_contour_supplement` without swallow/bridge guards (REJECTED):** Caused a `T2+T5` false join in `S18_crowded_restaurant` (`f21`) when a walking waiter bridged Canny edges vertically across the aisle (`y=0.17..0.83`). Fixed via YOLO swallow suppression and standing-person aisle-bridge filtering, and still kept opt-in (`False` default) for non-planar real kitchens/dining rooms.
3. **Lowering `join_max_gap_norm` or zeroing `occupy_confirm_seconds` globally (REJECTED):** Widening `join_max_gap_norm` to capture `S15`'s `0.033–0.035` visual gap would erode the anti-false-merge aisle margin (`L02 = 0.048`); dropping `occupy_confirm_seconds` globally would trigger false occupied alerts on passing staff (`S04`/`S05`).
4. **Heavyweight Pose Estimation Integration (DEFERRED):** Existing posture + core heuristics achieved `0` waiter false transitions (`S04`/`S05`) and `2/780` spatial assignment errors; running an extra pose network on CPU would violate the `4 FPS/cam` multi-stream latency budget without addressing the primary bottleneck (tabletop occlusion).

---

## 4. Controlled Ablation Study (`PHASE5_ABL_20261205T102441Z_251d55`)

All `8` ablation runs executed on identical `780`-frame ground truth across `S01`–`S20` (`yolov8s.pt`, `yolov8s-seg.pt`, `seed = 100`):

| Experiment | Person P / R / F1 | Table Prec / MeanRec / PolyR@50 | Occ P / R / F1 (`FT`) | Track IDF1 (`IDSw`/`Frag`) | Joins / Seps |
| :--- | :--- | :--- | :--- | :---: | :---: |
| **`E0_Baseline`** | `0.9183 / 0.9314 / 0.9248` | `0.9987 / 0.4663 / 0.0016` | `0.9859 / 0.7640 / 0.8609` (`22`) | `0.5924` (`2` / `1`) | `1/4` / `1/2` |
| **`E1a_TableDet_YOLOOnly`** | `0.9183 / 0.9314 / 0.9248` | `0.9991 / 0.6310 / 0.5234` | `0.9859 / 0.7640 / 0.8609` (`22`) | `0.7673` (`0` / `1`) | `1/4` / `0/2` |
| **`E1b_TableDet_PlusContour`** | `0.9183 / 0.9314 / 0.9248` | **`0.9994`** / **`0.9020`** / **`0.7944`** | `0.9859 / 0.7640 / 0.8609` (`22`) | `0.9197` (`0` / `1`) | **`3/4`** / `1/2` |
| **`E2_Person_Assoc_Only`** | **`0.9709 / 0.9519 / 0.9613`** | `0.9987 / 0.4663 / 0.0016` | `0.9861 / 0.7774 / 0.8694` (`22`) | `0.5924` (`2` / `1`) | `1/4` / `1/2` |
| **`E3_Occupancy_FSM_Only`** | `0.9183 / 0.9314 / 0.9248` | `0.9987 / 0.4663 / 0.0016` | `0.9867 / 0.8114 / 0.8905` (`22`) | `0.5924` (`2` / `1`) | `1/4` / `1/2` |
| **`E4_Tracking_Layout_Only`** | `0.9183 / 0.9314 / 0.9248` | `0.9987 / 0.4663 / 0.0016` | `0.9859 / 0.7640 / 0.8609` (`22`) | `0.9331` (`0` / `7`) | `0/4` / `0/2` |
| **`E5_Combined_YOLOOnly`** | **`0.9709 / 0.9519 / 0.9613`** | `0.9991 / 0.6310 / 0.5234` | **`0.9869 / 0.8248 / 0.8986`** (`22`) | `0.9847` (`1` / `3`) | `1/4` / `0/2` |
| **`E6_Combined_Full`** | **`0.9709 / 0.9519 / 0.9613`** | **`0.9994 / 0.9020 / 0.7944`** | **`0.9869 / 0.8248 / 0.8986`** (`22`) | **`0.9922` (`0` / `1`)** | **`3/4` / `1/2`** |

Generated charts (gitignored under `benchmarks/outputs/PHASE5_ABL_20261205T102441Z_251d55/`):
- `phase5_ablation_comparison.png`
- `phase5_scenario_baseline_vs_improved.png`

---

## 5. Complete 20-Scenario Comparison (`E0_Baseline` vs `E5_YOLOOnly` / `E6_Full`)

| Scenario | Person F1 (`E0 -> E6`) | Table Recall (`E0 -> E5 / E6`) | Poly Recall (`E0 -> E5 / E6`) | Occ F1 (`E0 -> E6`) | Track IDF1 (`E0 -> E5 / E6`) | Joins / Seps (`E0 -> E6`) |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: |
| `S01_empty_restaurant` | `1.000 -> 1.000` | `1.000 -> 1.000 / 1.000` | `0.000 -> 0.990 / 0.990` | `0.000* -> 0.000*` | `0.984 -> 0.984 / 0.984` | `0/0` -> `0/0` |
| `S02_single_occupied_table` | `0.933 -> 1.000` | `0.500 -> 0.906 / 1.000` | `0.000 -> 0.906 / 1.000` | `0.857 -> 0.857` | `0.653 -> 0.992 / 0.992` | `0/0` -> `0/0` |
| `S03_multiple_occupied_tables` | `1.000 -> 1.000` | `0.250 -> 0.500 / 0.924` | `0.000 -> 0.500 / 0.924` | `0.875 -> 0.898` | `0.391 -> 0.997 / 0.997` | `0/0` -> `0/0` |
| `S04_person_walking_past_vacant` | `1.000 -> 1.000` | `1.000 -> 1.000 / 1.000` | `0.000 -> 0.250 / 0.250` | `0.000* -> 0.000*` | `0.986 -> 0.986 / 0.986` | `0/0` -> `0/0` |
| `S05_waiter_approaching_table` | `1.000 -> 1.000` | `0.975 -> 1.000 / 1.000` | `0.000 -> 0.750 / 0.750` | `0.000* -> 0.000*` | `0.987 -> 0.987 / 0.987` | `0/0` -> `0/0` |
| `S06_waiter_moving_between_tables` | `0.894 -> 1.000` | `0.500 -> 0.500 / 1.000` | `0.000 -> 0.500 / 1.000` | `0.889 -> 0.889` | `0.655 -> 0.994 / 0.994` | `0/0` -> `0/0` |
| `S07_multiple_people_single_table` | `1.000 -> 1.000` | `0.000 -> 0.000 / 0.000` | `0.000 -> 0.000 / 0.000` | `0.857 -> 0.933` | `0.000 -> 1.000 / 1.000` | `0/0` -> `0/0` |
| `S08_people_at_adjacent_tables` | `0.925 -> 1.000` | `0.000 -> 0.778 / 0.986` | `0.000 -> 0.319 / 0.528` | `0.769 -> 0.909` | `0.000 -> 1.000 / 1.000` | `0/0` -> `0/0` |
| `S09_partial_human_occlusion` | `0.000 -> 0.000` | `0.000 -> 0.000 / 1.000` | `0.000 -> 0.000 / 1.000` | `0.857 -> 0.857` | `0.000 -> 1.000 / 1.000` | `0/0` -> `0/0` |
| `S10_partial_table_occlusion` | `1.000 -> 1.000` | `0.500 -> 1.000 / 1.000` | `0.000 -> 0.562 / 0.562` | `0.000* -> 0.000*` | `0.653 -> 0.984 / 0.984` | `0/0` -> `0/0` |
| `S11_person_entering_frame` | `1.000 -> 1.000` | `0.275 -> 0.300 / 1.000` | `0.000 -> 0.300 / 1.000` | `0.863 -> 0.863` | `0.987 -> 0.987 / 0.987` | `0/0` -> `0/0` |
| `S12_person_leaving_frame` | `1.000 -> 1.000` | `0.654 -> 0.981 / 1.000` | `0.000 -> 0.981 / 1.000` | `0.667 -> 0.764` | `0.776 -> 1.000 / 1.000` | `0/0` -> `0/0` |
| `S13_table_joining` | `0.925 -> 1.000` | `0.500 -> 0.534 / 1.000` | `0.000 -> 0.523 / 0.989` | `0.900 -> 0.900` | `0.656 -> 0.994 / 0.994` | `0/1` -> `1/1` |
| `S14_table_separation` | `0.772 -> 1.000` | `0.500 -> 0.705 / 1.000` | `0.000 -> 0.705 / 1.000` | `0.900 -> 0.952` | `0.656 -> 0.882 / 0.994` | `0/1` sep -> `1/1` |
| `S15_repeated_join_and_separation` | `1.000 -> 1.000` | `0.757 -> 1.000 / 1.000` | `0.000 -> 0.986 / 0.986` | `0.000* -> 0.000*` | `0.566 -> 0.993 / 0.993` | `1/2, 1/1` -> `0/2, 0/1` |
| `S16_multiple_simultaneous_arrangements` | `0.994 -> 1.000` | `0.190 -> 0.545 / 1.000` | `0.000 -> 0.530 / 0.985` | `0.889 -> 0.919` | `0.467 -> 0.982 / 0.992` | `0/1` -> `1/1` |
| `S17_low_light_environment` | `1.000 -> 1.000` | `0.500 -> 0.516 / 0.516` | `0.000 -> 0.516 / 0.516` | `0.857 -> 0.857` | `0.653 -> 0.992 / 0.992` | `0/0` -> `0/0` |
| `S18_crowded_restaurant` | `0.968 -> 0.978` | `0.329 -> 0.333 / 0.806` | `0.000 -> 0.222 / 0.694` | `0.875 -> 0.902` | `0.489 -> 0.995 / 0.998` | `0/0` -> `0/0` |
| `S19_camera_noise_degradation` | `0.935 -> 0.984` | `0.484 -> 0.609 / 0.984` | `0.031 -> 0.516 / 0.891` | `0.857 -> 0.915` | `0.632 -> 0.976 / 0.976` | `0/0` -> `0/0` |
| `S20_temporary_detection_failure_recovery` | `0.880 -> 0.904` | `0.412 -> 0.412 / 0.825` | `0.000 -> 0.412 / 0.825` | `0.889 -> 0.947` | `0.655 -> 0.968 / 0.994` | `0/0` -> `0/0` |

*\*Vacant scenarios have zero occupied GT frames; `FP_occupied = 0` and `false_transitions = 0` confirm zero false triggers.*

---

## 6. Candid Regression Analysis

1. **Zero Person or Occupancy Regressions:** Every single scenario (`S01`–`S20`) matched or improved in both Person F1 and Occupancy F1 under `E5` and `E6`.
2. **`S15_repeated_join_and_separation` Layout Timing (`1/2, 1/1 -> 0/2, 0/1`):** In `E0`, the `1` detected join and `1` separation were actually **caused by the `T1 <-> T2` velocity swap bug (`IDSw=2`)** shifting track centroids transiently together. Once `E5`/`E6` fixed `IDF1` (`0.566 -> 0.993`, `0` switches), true YOLO-seg tabletop masks showed an actual visual gap of `0.033–0.035` norm (slightly wider than `join_max_gap_norm = 0.032`) before separating back at `t = 7.75 s`. Keeping `join_max_gap_norm = 0.032` avoids risking false merges in narrow aisles (`L02`).
3. **`E4_Tracking_Layout_Only` Fragmentations (`1 -> 7`):** Materializing `t=0` occluded seeds boosted `IDF1` (`0.5924 -> 0.9331`), exposing intermediate `ACTIVE <-> OCCLUDED` fragmentation counts on `T1` that previously stayed hidden behind `0.000` `IDF1` when unmaterialized; combining Stage B table recovery (`E6`) brought fragmentations back down to **`1`**.
4. **`E5_Combined_YOLOOnly` Single ID Switch (`S14`, `sw = 1`):** Under pure YOLO segmentation (`T_Rec = 0.705`), `T1` remained occluded at `x=0.395` as `T2` moved apart, causing a single-frame association flicker (`IDF1 = 0.882` vs `0.994` in `E6`).

---

## 7. Performance & Concurrency Trade-offs (`PHASE5_PERF_20261205T103020Z_6dc99f`)

Measured end-to-end (Person + Table + Tracker + Layout + Geometry + FSM) across `1`, `2`, and `4` real concurrent camera threads (`1280x720`, `S03` frames, arm64 8-core CPU):

| Profile | Streams | Load Time (s) | Mean Lat (ms) | P95 Lat (ms) | Per-Stream FPS | Aggregate FPS | CPU (%) | Peak RSS (MB) | Meets >=4 FPS? |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| `E0_Baseline_Dual` (stride 1) | `1` / `2` / `4` | `0.396` | `137.8` / `236.8` / `445.9` | `147.4` / `269.3` / `503.2` | `7.25` / `4.17` / `2.19` | `7.25` / `8.33` / `8.78` | `223.6` / `331.5` / `346.2` | `587.7` / `715.8` / `666.8` | Y / Y / **N** |
| **`E5_YOLOOnly_Dual` (default, str 1)** | `1` / `2` / `4` | `0.124` | `134.3` / `245.3` / `497.2` | `137.8` / `309.7` / `542.3` | **`7.44`** / `4.02` / `1.95` | `7.44` / `8.03` / `7.79` | `232.3` / `343.6` / `352.6` | `665.5` / `750.6` / `634.0` | Y / Y / **N** |
| `E6_FullContour_Dual` (stride 1) | `1` / `2` / `4` | `0.061` | `154.0` / `257.1` / `527.7` | `166.4` / `266.5` / `573.6` | `6.49` / `3.83` / `1.85` | `6.49` / `7.66` / `7.41` | `229.5` / `347.6` / `350.9` | `501.0` / `601.3` / `596.9` | Y / **N** / **N** |
| **`E6_ThrottledScan_Str4`** | `1` / `2` / `4` | `0.059` | **`87.2` / `153.9` / `310.5`** | `160.1` / `273.1` / `480.3` | **`11.46` / `6.28` / `3.10`** | **`11.46` / `12.55` / `12.39`** | `235.4` / **`280.7` / `287.2`** | `558.1` / `664.2` / `750.0` | Y / Y / **N** |

Chart artifact: `benchmarks/outputs/PHASE5_PERF_20261205T103020Z_6dc99f/phase5_performance_tradeoffs.png`.

**Engineering Takeaway:** Default Phase 5 improvements (`E5_YOLOOnly`) add virtually zero latency overhead vs `E0`. Running `additive_contour_supplement` every frame (`E6`) adds `+16 ms` CPU load, pushing 2-stream throughput slightly under `4 FPS`; throttling layout scans (`layout_scan_interval_seconds`, modeled by `Str4`) yields `6.28 FPS/cam` across 2 cameras. Scaling `4+` concurrent streams above `4 FPS/cam` on `yolov8s` dual-inference requires hardware acceleration (CUDA/TensorRT/ONNX) or switching `CV_YOLO_MODEL` to `yolov8n.pt` (`8.56 FPS/cam` on person detection).

---

## 8. Remaining Technical Limitations

1. **Full Tabletop Occlusion (`S07`) & Foreground Person Occlusion (`S09`):** When multiple patrons completely hide a small tabletop's edges or an opaque obstacle covers half a patron (`IoU < 0.50`), single-frame visual detection hits physical visibility bounds (`S07` `T_Rec=0.0`, `S09` `P_F1=0.0`); seeded tracking and temporal occupancy still maintain operational state accurately.
2. **Pre-Occupied Startup Lag & Low-Light Contour Contrast (`S17`):** `S17` remained at `51.6%` table recall even with contour recovery due to low tabletop-to-floor edge contrast under dim lighting, and startup frames (`t < confirm_seconds`) still contribute `FN_vacant` frames in pre-populated sequences.
3. **Real-World CCTV Dataset Gap:** None of the `labelled_real` evaluations (`E1`–`E4` in [docs/experiments.md](experiments.md)) have been conducted yet because multi-venue human-annotated dining-room footage has not been collected.

---

## 9. Reproduction Commands

```bash
# 1. Run full 8-configuration controlled Phase 5 ablation suite (780 synthetic frames)
PYTHONPATH=. .venv/bin/python scripts/evaluation/run_phase5_ablations.py

# 2. Run Baseline vs Improved 1/2/4-camera performance comparison benchmark
PYTHONPATH=. .venv/bin/python scripts/benchmarks/run_phase5_perf_comparison.py

# 3. Verify all backend + CV unit & Playwright full-stack tests
PYTHONPATH=. env -u HTTP_PROXY -u HTTPS_PROXY -u http_proxy -u https_proxy \
  .venv/bin/pytest backend/tests/ cv_engine/tests/ -v
```
