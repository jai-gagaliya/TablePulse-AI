# Model Benchmarks & Performance Comparison

This document presents reproducible runtime benchmarks and evaluation methodology across the YOLO models configured in **TablePulse AI** (`yolov8n.pt`, `yolov8s.pt`, `yolov8m.pt`, and `yolov8s-seg.pt`).

> **Research Integrity Notice:** Throughput, latency, and memory figures below were measured locally on **unlabelled exploratory footage (`unlabelled_real`)**. Precision, recall, F1, IoU, AP, and tracking IDF1 against real-world dining-room footage remain **`NOT EVALUATED`** until manually annotated ground truth is collected (`docs/dataset.md`, `docs/evaluation-methodology.md`).

---

## 1. Supported Models & Non-Interchangeability Note

| Model File | Weight Size | Primary Task in TablePulse AI | COCO Classes Active |
| :--- | :--- | :--- | :--- |
| `yolov8n.pt` | `6.25 MB` | Fast person occupancy detection | Class `0` (`person`) |
| `yolov8s.pt` | `21.54 MB` | **Default** person occupancy detector (`CV_YOLO_MODEL`) | Class `0` (`person`) |
| `yolov8m.pt` | `49.72 MB` | Higher-capacity person detector | Class `0` (`person`) |
| `yolov8s-seg.pt` | `22.81 MB` | **Default** tabletop segmentation & context (`CV_TABLE_MODEL`) | Classes `60` (`dining table`), `56` (`chair`), `0` (`person`) |

`yolov8s-seg.pt` serves a structurally different task (multi-class instance segmentation for furniture polygons and chair context) from `yolov8n/s/m` (class-0 person detection) and is compared alongside them strictly as a separate pipeline stage (`role: table_segmentation_and_context`).

---

## 2. Benchmark Hardware & Execution Conditions (`BMK_20261205T083047Z_f368ad`)

- **Experiment ID:** `BMK_20261205T083047Z_f368ad` (`2026-12-05T08:31:08Z`)
- **Dataset:** `Restoracio_en_Limo_CC_BY_SA_4.0.webm` (`category: unlabelled_real`, `1920x1080` decoded input, `imgsz=640`, `30` sampled frames at stride `4`, `2` repetitions = `60` measured passes/model after `2` excluded warm-up frames)
- **Hardware:** `macOS-27.0.1-arm64`, 8-core Apple Silicon CPU (`device="cpu"`), `8.0 GB` RAM (`CUDA`: unavailable; `MPS`: available on host but benchmarked deterministically on CPU), Python `3.9.6`, PyTorch `2.8.0`, Ultralytics `8.4.123`, OpenCV `5.1.0`, seed `42`
- **Thresholds:** `conf_person = 0.40` (`yolov8n/s/m`), `conf_table = 0.24` (`yolov8s-seg`)

---

## 3. Measured Speed & Resource Results (`unlabelled_real`)

| Model (`role`) | Load (s) | Inf Mean +/- Rep Std (ms) | Inf Median (ms) | Inf P95 (ms) | Inf P99 (ms) | Isolated Inf FPS | Full Pipeline FPS | Process CPU Mean (%) | Avg / Peak RSS RAM (MB) | Errors |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| `yolov8n.pt` (`person`) | `0.348` | `30.83 +/- 3.15` | `28.06` | `33.27` | `89.39` | `32.44` | `32.19` | `218.81` | `493.35 / 525.38` | `0` |
| `yolov8s.pt` (`person`) | `0.045` | `55.86 +/- 0.64` | `54.43` | `62.34` | `66.26` | `17.90` | `17.80` | `228.42` | `490.96 / 536.97` | `0` |
| `yolov8m.pt` (`person`) | `0.122` | `124.08 +/- 2.33` | `120.03` | `139.53` | `197.34` | `8.06` | `8.04` | `205.51` | `462.07 / 547.09` | `0` |
| `yolov8s-seg.pt` (`table_seg`) | `0.049` | `88.10 +/- 3.10` | `85.41` | `93.17` | `150.37` | `11.35` | `11.35` | `234.45` | `527.00 / 604.12` | `0` |

### Observations & Caveats
1. **Model Scale vs. CPU Throughput:** On this 8-core arm64 CPU, `yolov8n.pt` is ~`1.8x` faster than `yolov8s.pt` and ~`4.0x` faster than `yolov8m.pt`. Note that `yolov8n.pt` took `0.348 s` on load partly due to cold PyTorch/Ultralytics runtime initialization on the first model in the process; subsequent loads were `0.045`–`0.122 s`.
2. **Process CPU % Interpretation:** `psutil` sums CPU utilization across all logical cores (`205%`–`234%` indicates ~`2.1`–`2.3` cores saturated out of 8).
3. **Dual-Model Runtime Cost:** During live autonomous layout scans, `CameraPipelineWorker` executes **both** `YOLOPersonDetector` and `TableDetector`. At default CPU speeds (`55.86 ms + 88.10 ms = ~144 ms`), layout scan frames run at ~`6.9` FPS ceiling, which motivates throttling layout scans via `CV_LAYOUT_SCAN_INTERVAL` (`0.75 s`–`1.2 s`).
4. **Raw Unlabelled Detections Are Not Accuracy:** Total raw predictions emitted across 60 passes were `444` (`yolov8n`), `608` (`yolov8s`), `540` (`yolov8m`), and `12` tables (`yolov8s-seg`). Without ground truth, higher detection count does not prove higher F1.

---

## 4. Controlled Synthetic Accuracy & Concurrency Scaling (`category: synthetic`)

While human-annotated **real-world** footage remains `NOT EVALUATED`, identical frames from the crowded synthetic scene `S18_crowded_restaurant` (`36` frames, `1280x720`, `324` GT patrons) and `1`/`2`/`4` concurrent worker threads (`SCALE_20261205T085422Z_fd68ca`) quantify accuracy vs. CPU throughput trade-offs under `category = "synthetic"` (see [Synthetic Validation Report](synthetic-validation-report.md)):

| Model | `S18` Person F1 (`P / R`) | `S18` AP@0.50 | `S18` AP@0.50:0.95 | 1-Stream FPS (`1280x720`) | 2-Stream Per-Cam FPS | 4-Stream Per-Cam FPS |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: |
| `yolov8n.pt` | `0.8473` (`0.9053 / 0.7963`) | `0.7717` | `0.4251` | `34.04` | `17.01` | `8.56` |
| `yolov8s.pt` | **`0.9682`** (`1.0000 / 0.9383`) | `0.9383` | `0.4542` | `16.82` | `7.91` | `4.20` |
| `yolov8m.pt` | `0.9499` (`0.9096 / 0.9938`) | **`0.9928`** | **`0.7428`** | — | — | — |

### Phase 5 Dual-Model Throughput Trade-Off (`PHASE5_PERF_20261205T103020Z_6dc99f`, `yolov8s + yolov8s-seg`)

End-to-end dual-model pipeline (Person + Table + Tracker + Layout + Geometry + FSM) across `1`, `2`, and `4` concurrent streams (`1280x720`, arm64 CPU; see [Phase 5 Improvement Report](phase5-improvement-report.md)):

| Profile | 1-Cam FPS (`Mean / P95 ms`) | 2-Cam Per-Stream FPS | 4-Cam Per-Stream FPS | Peak RSS (MB, 1/2/4) | Meets >=4 FPS? |
| :--- | :---: | :---: | :---: | :---: | :---: |
| `E0_Baseline_Dual` (stride 1) | `7.25` (`137.8 / 147.4 ms`) | `4.17` | `2.19` | `587.7 / 715.8 / 666.8` | 1–2 cams |
| `E5_YOLOOnly_Dual` (default, str 1) | `7.44` (`134.3 / 137.8 ms`) | `4.02` | `1.95` | `665.5 / 750.6 / 634.0` | 1–2 cams |
| `E6_FullContour_Dual` (stride 1) | `6.49` (`154.0 / 166.4 ms`) | `3.83` | `1.85` | `501.0 / 601.3 / 596.9` | 1 cam |
| `E6_ThrottledScan_Str4` | **`11.46`** (`87.2 / 160.1 ms`) | **`6.28`** | `3.10` | `558.1 / 664.2 / 750.0` | 1–2 cams |

---

## 5. Labelled Real-World Accuracy Comparison (`NOT EVALUATED`)

No human-annotated real dining-room ground-truth split exists yet in the repository; all real-world accuracy and tracking columns below remain explicitly unevaluated:

| Model | Task | Eval Dataset (`labelled_real`) | Precision | Recall | F1 | AP@0.50 | AP@0.50:0.95 | Mean TP IoU | Status |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| `yolov8n.pt` | Person Detection | *Pending* | *NOT EVALUATED* | *NOT EVALUATED* | *NOT EVALUATED* | *NOT EVALUATED* | *NOT EVALUATED* | *NOT EVALUATED* | Pending GT |
| `yolov8s.pt` | Person Detection | *Pending* | *NOT EVALUATED* | *NOT EVALUATED* | *NOT EVALUATED* | *NOT EVALUATED* | *NOT EVALUATED* | *NOT EVALUATED* | Pending GT |
| `yolov8m.pt` | Person Detection | *Pending* | *NOT EVALUATED* | *NOT EVALUATED* | *NOT EVALUATED* | *NOT EVALUATED* | *NOT EVALUATED* | *NOT EVALUATED* | Pending GT |
| `yolov8s-seg.pt` | Table Segmentation | *Pending* | *NOT EVALUATED* | *NOT EVALUATED* | *NOT EVALUATED* | *NOT EVALUATED* | *NOT EVALUATED* | *NOT EVALUATED* | Pending GT |

---

## 6. Reproduction Commands

Artifacts (JSON, CSV, Markdown, and Matplotlib PNG charts for measured runs) save cleanly under a non-overwriting timestamped folder in gitignored `benchmarks/outputs/`:

```bash
PYTHONPATH=. .venv/bin/python scripts/benchmarks/run_benchmark.py \
  --config benchmarks/configs/sample_benchmark.json \
  --charts
```
