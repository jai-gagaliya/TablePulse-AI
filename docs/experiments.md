# Experiments: Autonomous Table Joining, Separation & Occupancy Evaluation

This document separates **completed engineering verification** from **planned empirical experiments** on real-world multi-angle restaurant video sequences.

---

## 1. Completed Baseline Verification (Synthetic & Controlled E2E)

The following experimental assertions are implemented and reproducibly runnable via `pytest`:

| Experiment / Test Suite | Scope & Conditions | Status |
| :--- | :--- | :--- |
| **Phase 4 Synthetic Layout Suite (S1–S14)** ([cv_engine/tests/test_phase4_evaluation.py](../cv_engine/tests/test_phase4_evaluation.py)) | Deterministic bounding-box sequences testing stationary layouts, temporal merge confirmation (`T1+T2`), 3-table merge (`T1+T2+T3`), split restoration, non-consecutive joins (`T2+T4`), rotated relocation, aisle crowding, waiter rejection, and multi-camera physical occupancy attribution. | **Implemented & Passing** |
| **Phase 4.2 End-to-End Video Sandbox & Camera Worker Tests** ([backend/tests/test_phase4_2_autonomous_e2e.py](../backend/tests/test_phase4_2_autonomous_e2e.py)) | Runs full FastAPI + `VideoTestingService` / `CVRunnerService` + `StateManager` + `/ws/live` against `phase4_2_join_separate.mp4`, asserting autonomous creation of `T1+T2`, WebSocket broadcast, restoration of `T1` and `T2`, and preservation of active occupancy timestamps across joins/splits. | **Implemented & Passing** |
| **Extended 60s Stability & Temporal FSM Suite** ([cv_engine/tests/test_phase3_stability.py](../cv_engine/tests/test_phase3_stability.py)) | Simulated 60-second multi-table timelines checking confirmation windows (`occupy_confirm_seconds`, `vacate_confirm_seconds`, `grace_period_seconds`) against waiter walk-bys and transient occlusion. | **Implemented & Passing** |

---

## 2. Planned Real-World Empirical Experiments

All experiments below are **planned** and have not yet produced real-world quantitative measurements.

### Experiment E1 — Real-World Table Join & Separation Latency and Accuracy
- **Research Question:** What temporal confirmation window (`merge_confirm_seconds`, `separate_confirm_seconds`) minimizes false merges from closely spaced aisles while keeping true layout transition latency acceptable?
- **Setup:** Controlled overhead and 30–45° angled video recordings of physical 2-table and 3-table rearrangements under:
  1. Empty-table rearrangements (setup before service).
  2. Occupied/partially occluded rearrangements (guests standing around tables being pushed together).
  3. Waiters carrying trays/furniture between adjacent fixed tables.
- **Metrics to Record:** Event-level Join Precision/Recall, Split Precision/Recall, False Merge Rate (per hour), Transition Detection Delay (seconds from physical contact to logical `TABLE_JOINED` event), and Physical ID Continuity (IDF1 / ID switches).

### Experiment E2 — Waiter Filtering & Partial-Occlusion Occupancy Sensitivity
- **Research Question:** How do `OccupancySensitivity` modes (`strict`, `balanced`, `high`) and posture filtering (`aspect_ratio >= 1.95`) affect dining-table occupancy F1 across corner vs ceiling camera viewpoints?
- **Independent Variables:** Camera pitch angle, confidence threshold (`0.25`–`0.50`), `min_overlap_ratio` (`0.15`–`0.35`), and YOLO model variant (`yolov8n.pt`, `yolov8s.pt`, `yolov8m.pt`).
- **Metrics to Record:** Table-state Macro-F1, Waiter False-Positive Occupancy Rate, and Vacate Delay under brief guest departure.

### Experiment E3 — Zero-Shot COCO vs Fine-Tuned Tabletop Segmentation
- **Research Question:** How severely do tableware, tablecloths, and seated diners degrade zero-shot COCO class `60` (`dining table`) polygon recall in `yolov8s-seg.pt`, and what improvement does domain fine-tuning achieve?
- **Baseline:** Pretrained `yolov8s-seg.pt` (`TableDetector`).
- **Comparison Method:** Fine-tuned `yolov8s-seg` / OBB detector trained on venue-disjoint annotated restaurant frames (see [docs/dataset.md](dataset.md)).
- **Metrics to Record:** Mask IoU, Bounding-Box mAP@0.5:0.95, and composite merged-polygon split rate.

### Experiment E4 — Normalized Image Space vs Calibrated Ground-Plane Homography
- **Research Question:** Under oblique CCTV angles, how much error does normalized 2D edge gap estimation introduce between foreground vs background table pairs, and does optional homography projection eliminate distance distortion?
- **Metrics to Record:** False-merge rate vs table row depth in camera field of view.
