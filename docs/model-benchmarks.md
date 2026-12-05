# Model Benchmarks & Evaluation Status

This document establishes a transparent, reproducible benchmark comparison structure across the YOLO models configured in TablePulse AI (`yolov8n.pt`, `yolov8s.pt`, `yolov8m.pt`, and `yolov8s-seg.pt`).

> **Research Integrity Policy:** No synthetic test assertion or unlabelled exploratory inspection is presented below as real-world restaurant accuracy. Quantitative precision, recall, mAP, and MOTA/IDF1 metrics remain **pending** until annotated multi-venue ground-truth evaluation runs are executed in `benchmarks/`.

---

## 1. Models Configured in the Codebase

| Model File | Role in TablePulse AI | Weight File Size (`data/models/`) | Default Status |
| :--- | :--- | :--- | :--- |
| `yolov8n.pt` | Lightweight person detection (`class 0`) | ~6.2 MB | Supported option (edge / CPU speed) |
| `yolov8s.pt` | Balanced person detection (`class 0`) | ~22 MB | **Default occupancy detector** (`CV_YOLO_MODEL`) |
| `yolov8m.pt` | Higher-capacity person detection (`class 0`) | ~50 MB | Supported option in Admin Settings & Video Sandbox |
| `yolov8s-seg.pt` | Tabletop segmentation (`class 60`) & chair context (`class 56`) | ~23 MB | **Default layout detector** (`CV_TABLE_MODEL`) |

---

## 2. Evaluation Tier Separation

To prevent conflating engineering regression tests with real-world accuracy benchmarks, TablePulse AI categorizes all evaluations into three explicit tiers:

### Tier A — Synthetic Geometry, FSM & Tracking Stress Tests *(Completed)*
Tests deterministic algorithmic correctness on controlled synthetic bounding boxes, occlusion trajectories, and generated videos (`cv_engine/tests/`):
- `test_cv_engine.py`: ROI geometry edge cases, waiter-vs-seated FSM transitions, real `yolov8n.pt` inference on a generated video frame.
- `test_phase3_stability.py`: 60-second simulated multi-table occupancy timeline stability.
- `test_regression_fixes.py`: 1-to-1 tight-aisle assignment, standing waiter posture filter (`aspect_ratio > 2.1`), non-convex L/U-shaped polygon rasterization, grace-period timing, and thread-safe model loading.
- `test_stage_c_table_tracker.py` / `test_stage_d_layout_intelligence.py` / `test_stage_e_multi_cam_layout.py` / `test_phase4_evaluation.py`: 14 synthetic Phase 4 layout scenarios (static tables, `T1+T2` join, 3-table join, split, non-consecutive `T2+T4` join, rotation/relocation, crowding/aisle waiter rejection, multi-camera seam occupancy attribution).
- `test_phase4_2_autonomous_e2e.py`: End-to-end backend + Video Testing + CV runner integration verifying autonomous `T1+T2` joining, WebSocket layout broadcasts, separation back to `T1` and `T2`, and preserved occupancy history on controlled test footage (`phase4_2_join_separate.mp4`).

*Note: Synthetic pass/fail checks validate software behavior and geometric edge cases; they do **not** measure real-world dining-room mAP or precision/recall.*

### Tier B — Unlabelled Exploratory Video Validation *(Completed Qualitatively)*
Exploratory qualitative tests on Creative Commons video (`Restoracio_en_Limo_CC_BY_SA_4.0.webm`) verify runtime execution without crashes:
- `test_yolo_seg_table_detector_on_cc_restaurant_frame` ([cv_engine/tests/test_stage_b_table_detector.py](../cv_engine/tests/test_stage_b_table_detector.py)) confirms `TableDetector("yolov8s-seg.pt", conf=0.22)` detects `>= 2` valid normalized dining-table polygons with positive inference latency on frame 180 of the CC-BY-SA restaurant video.
- Quantitative accuracy against human-annotated frame ground truth has **not** yet been computed on this clip.

### Tier C — Annotated Real-World Benchmark Suite *(Planned)*
Structured comparison table to be populated **only** after running controlled benchmark scripts against a labelled ground-truth evaluation split (see [docs/dataset.md](dataset.md) and [docs/experiments.md](experiments.md)):

| Model | Task | Eval Resolution (`imgsz`) | Precision | Recall | F1 / mAP@0.5 | Mean Latency (ms/frame) | Hardware / Runtime |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| `yolov8n.pt` | Person Occupancy (`class 0`) | 640 | *TBD* | *TBD* | *TBD* | *TBD* | *TBD* |
| `yolov8s.pt` | Person Occupancy (`class 0`) | 640 | *TBD* | *TBD* | *TBD* | *TBD* | *TBD* |
| `yolov8m.pt` | Person Occupancy (`class 0`) | 640 | *TBD* | *TBD* | *TBD* | *TBD* | *TBD* |
| `yolov8s-seg.pt` | Table Detection (`class 60`) | 640 | *TBD* | *TBD* | *TBD* | *TBD* | *TBD* |

---

## 3. Reproducible Benchmark Logging Requirements

When populating Tier C results in future commits, every recorded row should include:
1. Exact benchmark script SHA / commit and Python/PyTorch/Ultralytics package versions.
2. Exact hardware device (`CPU`, `MPS`, or `CUDA GPU` model) and `imgsz` / confidence threshold parameters.
3. Explicit split identifier (`val` vs `test`, venue-disjoint) and sample frame/sequence counts.
