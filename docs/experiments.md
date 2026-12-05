# Experiments Catalogue & Evaluation Results

This document catalogues executed **synthetic/controlled** experiments alongside **planned** real-world multi-venue evaluations. Every experiment preserves strict dataset category boundaries (`synthetic`, `unlabelled_real`, `labelled_real`).

See [Evaluation Methodology](evaluation-methodology.md) and [Dataset Specification](dataset.md) for metric definitions and validity rules.

---

## 1. Executed Experiments Summary

| Experiment ID | Scope | Dataset & Category | Hardware | Outcome |
| :--- | :--- | :--- | :--- | :--- |
| `BMK_20261205T083047Z_f368ad` | 4-Model Speed, P95 Latency & RAM Benchmark | `Restoracio_en_Limo_CC_BY_SA_4.0.webm` (`unlabelled_real`, 1920x1080, 30 frames x 2 reps) | macOS arm64, 8-core CPU, 8 GB RAM (`device="cpu"`) | Completed (`0` errors; see [model-benchmarks.md](model-benchmarks.md)) |
| `LAY10_20261205T083015Z_36b69a` | 10-Scenario Autonomous Table Join/Separation Suite | Programmatic deterministic table/person sequences (`synthetic`) | Same arm64 CPU host | **`10/10` Passed** (`6` merges, `0` false merges, `2` separations, `0` false separations) |
| `CVID_20261205T083030Z_20b03b` | Full CV Pipeline Join/Separation on Controlled Clip | `phase4_2_join_separate.mp4` (`synthetic`, 1280x720, 170 frames / 85 sampled at 5 FPS) | Same arm64 CPU host (`yolov8s.pt` + `yolov8s-seg.pt`) | **Passed** (`T1, T2` $\rightarrow$ `T1+T2` at `6.6 s` $\rightarrow$ `T1, T2` at `12.6 s`) |
| `SYNTH20_20261205T085208Z_efd65c` | 20-Scenario End-to-End Synthetic CV Suite | `S01`–`S20` (`synthetic`, `780` frames total) | Same arm64 CPU host (`yolov8s.pt` + `yolov8s-seg.pt`) | Person F1 `0.9248`, Occ F1 `0.8609`, Table Seg Recall `0.4663`, IDF1 `0.5924` (see [synthetic-validation-report.md](synthetic-validation-report.md)) |
| `SCALE_20261205T085422Z_fd68ca` | Resolution/Complexity & `1`/`2`/`4`-Stream Concurrency | Synthetic `S01`/`S03`/`S18`/`S19` (`synthetic`) | Same arm64 CPU host (`yolov8n.pt`, `yolov8s.pt`) | `4` streams hit `8.56 FPS/cam` (`yolov8n`) and `4.20 FPS/cam` (`yolov8s`) |
| `DET_20261205T085536Z/40Z/47Z` | Crowded Multi-Model Accuracy Comparison | `S18_crowded_restaurant` (`synthetic`, `324` GT patrons) | Same arm64 CPU host | F1: `0.8473` (`n`), `0.9682` (`s`), `0.9499` (`m`) |
| `PHASE5_ABL_20261205T102441Z_251d55` | 8-Config Controlled Ablation (`E0`–`E6`) | `S01`–`S20` (`synthetic`, `780` frames total) | Same arm64 CPU host | `E6` raised Person F1 `0.9248->0.9613`, Table Rec `0.4663->0.9020`, PolyR `0.0016->0.7944`, Occ F1 `0.8609->0.8986`, IDF1 `0.5924->0.9922` (`0` IDSw; see [phase5-improvement-report.md](phase5-improvement-report.md)) |
| `PHASE5_PERF_20261205T103020Z_6dc99f` | Baseline vs Improved Dual-Model Thread Scaling | `S03` (`synthetic`, `1`/`2`/`4` streams) | Same arm64 CPU host | `E5` adds `~0 ms`; throttled `E6` hits `11.46` / `6.28` / `3.10` FPS/cam |

---

## 2. Autonomous Table Joining & Separation — 10-Scenario Suite (`LAY10_20261205T083015Z_36b69a`)

**Important Qualification:** These 10 scenarios run the actual `TableTracker`, `LayoutStateEngine`, `MultiCameraLayoutCoordinator`, `assign_people_to_tables()`, and `TemporalOccupancyTracker` code paths using **synthetic normalized detections (`category: "synthetic"`)**. They verify geometric thresholds, hysteresis, identity persistence, and occupancy inheritance—not real CCTV segmentation recall.

| Scenario ID | Scenario Tested | Expected Physical IDs | Expected Final Logical | Merge / Sep Observed | Confirm Latency (s) | Phys IDs & Occ Preserved | Result |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| `L01_two_separate_tables` | Two stationary separate tables (`0.10` aisle) | `T1, T2` | `T1, T2` | `0` false merges | — | Yes / Yes | **PASS** |
| `L02_moving_closer_without_joining` | Gap reduced to `0.048` (`> 0.032` threshold) | `T1, T2` | `T1, T2` | `0` false merges | — | Yes / Yes | **PASS** |
| `L03_two_tables_genuinely_joining` | `T1` & `T2` pushed together (`0.006` gap) while occupied | `T1, T2` | `T1+T2` | `1` join, `0` false | `3.6` (join) | Yes / Yes | **PASS** |
| `L04_multiple_tables_joining` | 3 tables aligned (`T1`, `T2`, `T3`) | `T1, T2, T3` | `T1+T2+T3` | `1` join, `0` false | `3.6` (join) | Yes / Yes | **PASS** |
| `L05_joined_tables_remaining_together` | `T1+T2` sustained across `14 s` | `T1, T2` | `T1+T2` | `0` false splits | — | Yes / Yes | **PASS** |
| `L06_joined_tables_separating` | `T1+T2` pulled apart; guest stays at `T1` | `T1, T2` | `T1, T2` | `1` split, `0` false | `2.7` (split) | Yes / Yes (`T1=True, T2=False`) | **PASS** |
| `L07_tables_moving_independently` | `T2` relocated & rotated `10` deg | `T1, T2` | `T1, T2` | `0` false merges; `TABLE_MOVED` | — | Yes / Yes | **PASS** |
| `L08_person_passing_between_nearby_tables` | Waiter standing in tight `0.028` gap | `T1, T2` | `T1, T2` | `0` false merges | — | Yes / Yes | **PASS** |
| `L09_partial_occlusion_during_join` | `T2` occluded `2` frames during join slide | `T1, T2` | `T1+T2` | `1` join after recovery | `1.8` post-occlusion | Yes / Yes | **PASS** |
| `L10_partial_occlusion_during_separation` | `T1` occluded at split onset, recovers `T1` | `T1, T2` | `T1, T2` | `1` split after recovery | `2.7` post-occlusion | Yes / Yes | **PASS** |

---

## 3. Controlled Video Pipeline Verification (`CVID_20261205T083030Z_20b03b`)

Executed full `YOLOPersonDetector("yolov8s.pt", conf=0.25)` + `TableDetector("yolov8s-seg.pt", conf=0.24)` + `TableTracker` + `LayoutStateEngine` + `TemporalOccupancyTracker` on `data/test_videos/phase4_2_join_separate.mp4` (`synthetic`, `1280x720`, `170` total frames, `85` sampled at `5` FPS):

- **Mean Model Latencies (CPU):** Person detection `81.94 ms`; Table segmentation `83.27 ms`.
- **Observed Layout Timeline:**
  - `t = 0.2 s` (`frame 2`): `TABLE_DISCOVERED` $\rightarrow$ `["T1", "T2"]` (`occupied: {T1: false, T2: false}`)
  - `t = 4.8 s` (`frame 48`): `TABLE_MOVED` (`T1`)
  - `t = 6.6 s` (`frame 66`): `TABLE_JOINED` $\rightarrow$ `["T1+T2"]` (`physical_ids: ["T1", "T2"]`)
  - `t = 12.6 s` (`frame 126`): `TABLE_SEPARATED` (`T1+T2`) $\rightarrow$ `["T1", "T2"]` (`occupied: {T1: false, T2: true}`)

---

## 4. Planned Empirical Evaluations (`NOT EVALUATED` on Labelled Real Footage)

The evaluation CLI (`scripts/evaluation/evaluate_pipeline.py`) supports `detections`, `occupancy`, and `tracking` runs against labelled annotation files, but the following real-world experiments remain **pending collection of annotated multi-venue video**:

1. **Experiment E1 — Real-World Join/Separation Latency & False-Merge Rate (`labelled_real`):** Overhead vs `30`–`45` deg CCTV recordings across empty and occupied furniture rearrangements.
2. **Experiment E2 — Temporal Occupancy Precision/Recall & Transition Latency (`labelled_real`):** Sensitivity ablation (`strict`, `balanced`, `high`) and posture heuristic (`aspect_ratio >= 1.95`) under real aisle traffic and waiter service.
3. **Experiment E3 — Zero-Shot COCO vs Fine-Tuned Tabletop Segmentation (`labelled_real`):** Comparing default `yolov8s-seg.pt` COCO class `60` masks against venue-fine-tuned weights using separate bounding-box and polygon IoU metrics (`AP@0.50`, `AP@0.50:0.95`).
4. **Experiment E4 — Physical Table Tracking `IDF1`, Fragmentation & Occlusion Recovery (`labelled_real`):** Real dining crowds causing extended tabletop occlusions.

---

## 5. Reproduction Commands

```bash
# 1. Run 10-scenario autonomous layout benchmark
PYTHONPATH=. .venv/bin/python scripts/evaluation/evaluate_pipeline.py layout-suite

# 2. Run controlled video CV pipeline evaluation
PYTHONPATH=. .venv/bin/python scripts/evaluation/evaluate_pipeline.py controlled-video \
  --video data/test_videos/phase4_2_join_separate.mp4

# 3. Validate annotation JSON and run labelled detection / occupancy / tracking evaluation
.venv/bin/python scripts/annotations/validate_annotations.py <annotations.json>
PYTHONPATH=. .venv/bin/python scripts/evaluation/evaluate_pipeline.py detections \
  --annotations <annotations.json> --video <video.mp4> --target person
PYTHONPATH=. .venv/bin/python scripts/evaluation/evaluate_pipeline.py occupancy \
  --annotations <annotations.json> --video <video.mp4>
PYTHONPATH=. .venv/bin/python scripts/evaluation/evaluate_pipeline.py tracking \
  --annotations <annotations.json> --video <video.mp4>

# 4. Run 20-scenario synthetic validation suite and concurrency/scale benchmark
PYTHONPATH=. .venv/bin/python scripts/evaluation/run_synthetic_suite.py
PYTHONPATH=. .venv/bin/python scripts/benchmarks/run_synthetic_scale_benchmark.py
```
