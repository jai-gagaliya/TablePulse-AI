# Evaluation Methodology & Experimental Validity Rules

This document defines the mathematical metrics, matching procedures, ground-truth schemas, statistical practices, and validity rules used across **TablePulse AI** benchmarks and experimental evaluations.

---

## 1. Benchmark Speed, Resource & Reliability Metrics (`benchmark.py`)

Every performance benchmark (`scripts/benchmarks/run_benchmark.py`) captures identical decoded frames (`max_frames`, `frame_step`) after excluding `warmup_frames` across repeated passes (`repetitions`, fixed `seed`):

| Metric | Definition | Distinction / Rule |
| :--- | :--- | :--- |
| **Isolated Inference Latency (`ms`)** | Wall time spent solely inside `YOLOPersonDetector.detect_people()` or `TableDetector.detect()` (`mean`, `std`, `median`, `p95`, `p99` when $N \ge 20$, and `inference_fps`). | Measures model compute alone; **never** reported as full system FPS. |
| **Full Pipeline Latency (`ms`)** | Wall time covering inference + 1-to-1 polygon ROI matching + `TemporalOccupancyTracker.evaluate()` (`pipeline_fps`). | Reported alongside isolated inference latency. |
| **Model Load Time (`s`)** | Time to instantiate YOLO weights from `data/models/`. | Separated from steady-state frame latency. |
| **Process Resources** | Average/Peak process RSS RAM (`MB`) and CPU% via `psutil`; CUDA VRAM if available (`None` on CPU/MPS when unsupported). | Always paired with OS, CPU cores, total RAM, Python/PyTorch/Ultralytics versions, and git commit SHA. |
| **Reliability Counters** | `status` (`OK`, `MISSING_WEIGHTS`, `LOAD_FAILED`), `dropped_frames`, `inference_errors`. | Missing weights fail gracefully per model without halting suite comparison. |

---

## 2. Detection & Segmentation Metrics (`detection_eval.py`)

Ground-truth annotations ([datasets/annotations/schema.json](../datasets/annotations/schema.json)) are validated strictly by `load_and_validate_dataset()` before evaluation.

### Matching Procedure
1. **Confidence-Sorted 1-to-1 Greedy Matching:** All predicted boxes for `target_class` (`person` or `table`) are sorted by descending confidence across the evaluation split. Each prediction matches at most **one** unmatched ground-truth box in the same `frame_idx` exceeding `iou_threshold` (default `0.50`).
2. **Duplicate Suppression:** Any second prediction overlapping an already-matched ground-truth instance counts strictly as a **False Positive (`FP`)**, preventing duplicated boxes from inflating True Positives (`TP`).
3. **Separate Bounding-Box vs. Polygon IoU:**
   - Bounding-box IoU evaluates `[x1, y1, x2, y2]` axis-aligned intersection-over-union (`compute_bbox_iou`).
   - Segmentation evaluation evaluates rasterized mask polygon IoU (`compute_polygon_iou` on a normalized grid via `cv2.fillPoly`) independently when both predicted and ground-truth table polygons are present (`summarize_segmentation_polygons`).

### Metrics Computed
- $\text{Precision} = \frac{TP}{TP + FP}$, $\quad \text{Recall} = \frac{TP}{TP + FN}$, $\quad F_1 = \frac{2 \cdot \text{Precision} \cdot \text{Recall}}{\text{Precision} + \text{Recall}}$
- **Mean TP IoU:** Arithmetic mean IoU across matched `TP` pairs.
- **$\text{AP}@0.50$ and $\text{AP}@0.50:0.95$:** Area under the monotonically interpolated Precision-Recall envelope at $\text{IoU}=0.50$ and averaged across $\text{IoU} \in \{0.50, 0.55, \dots, 0.95\}$.
- Empty splits return `status = "INSUFFICIENT_DATA"` without divide-by-zero behavior.

---

## 3. Temporal Occupancy Classification (`occupancy_eval.py`)

Evaluating occupancy solely per frame violates sample independence because consecutive video frames are **temporally correlated**. Therefore `evaluate_occupancy_sequence()` reports both:
1. **Frame-Level Confusion & Scores:** `tp_occupied`, `fp_occupied`, `tn_vacant`, `fn_vacant`, Precision, Recall, and F1 over `(frame_idx, table_id)` pairs.
2. **Transition-Level Event Metrics:**
   - Extracts `TO_OCCUPIED` (`False` $\rightarrow$ `True`) and `TO_VACANT` (`True` $\rightarrow$ `False`) transitions per table.
   - Matches predicted transitions to annotated ground-truth transitions within `[-1.0s, +transition_match_window_s]` (`15.0s` default) to measure:
     - **Confirmation Latency (`s`)** (separately for occupy vs vacate, directly reflecting `occupy_confirm_seconds` / `vacate_confirm_seconds` hysteresis delays).
     - **False Transitions**, **Missed Transitions**, and **False Transitions per Minute**.

---

## 4. Persistent Physical Table Tracking (`tracking_eval.py`)

`evaluate_physical_tracking()` evaluates physical table identity consistency independently of logical table merges:
- **Per-Frame Association:** Optimal 1-to-1 Hungarian matching (`_solve_assignment`) per frame at `iou_threshold = 0.50`.
- **Metrics Computed:**
  - **ID Switches:** Count of frames where a ground-truth `physical_id` matches a different `track_id` than its prior matched prediction.
  - **Track Fragmentation:** Interruptions (`LOST` / missed) inside an active ground-truth lifespan followed by re-association.
  - **Dominant Identity Consistency:** Mean per-track fraction of frames matched to that ground-truth table's single dominant predicted track ID.
  - **Occlusion Gap Recovery & Recovery Latency (`s`):** Fraction of temporary detection gaps recovering the exact same track ID and elapsed gap duration.
  - **$\text{IDF1}$:** Optimal global bipartite track-pair alignment across the entire sequence:
    $$\text{IDF1} = \frac{2 \cdot \text{IDTP}}{N_{\text{GT}} + N_{\text{Pred}}}$$

---

## 5. Autonomous Table Joining & Separation (`layout_eval.py`)

The controlled 10-scenario suite (`layout-suite`) and controlled video test (`controlled-video`) verify:
- **10 Mandatory Scenarios (`L01`–`L10`):** Separate stationary tables, close approach without join, 2-table join (`T1 + T2 → T1+T2`), 3-table join (`T1+T2+T3`), sustained stability, separation (`T1+T2 → T1 + T2`), independent movement, passing waiter in narrow aisle, partial occlusion during join, and partial occlusion during separation.
- **20-Scenario Synthetic End-to-End Video Suite (`S01`–`S20`):** Extends geometric unit validation with rendered multi-condition MP4 video feeds (`scripts/evaluation/run_synthetic_suite.py`, [Phase 4 Synthetic Validation Report](synthetic-validation-report.md)) and controlled 8-configuration ablations (`scripts/evaluation/run_phase5_ablations.py`, [Phase 5 Error Analysis](phase5-error-analysis.md), [Phase 5 Improvement Report](phase5-improvement-report.md)) under invariant annotations and seeds.
- **Measured Signals:** Correct/false/missed merges, correct/false/missed separations, join & separation confirmation latencies (`s`), physical identity preservation (`["T1", "T2"]`), and active occupancy state preservation across ID transitions.

---

## 6. Mandatory Experimental Validity Rules

1. **Dataset Separation:** Every dataset and result carries `"category"` $\in \{\text{"synthetic"}, \text{"unlabelled\_real"}, \text{"labelled\_real"}\}$; scores across categories are **never** blended.
2. **No Metrics Without Ground Truth:** Unlabelled exploratory footage (`unlabelled_real`) reports latency, resources, and qualitative diagnostics only; precision/recall/F1/AP/IDF1 report `NOT EVALUATED`.
3. **Comparable Conditions Only:** Models (`yolov8n.pt`, `yolov8s.pt`, `yolov8m.pt`) vs table segmentation (`yolov8s-seg.pt`) carry explicit `role` tags because COCO class `0` person detection and COCO class `60` table segmentation are distinct tasks.
4. **Full Attribution & Non-Overwriting Logs:** Artifacts write to unique directory names under `benchmarks/outputs/<experiment_id>/` (`result.json`, `summary.csv`, `report.md`) and fail fast if a directory already exists.
