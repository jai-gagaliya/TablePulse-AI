# Dataset Specification, Licensing & Reproducibility

This document details local test clips present during development, Git exclusion rules for media binaries, planned dataset annotation design, and reproducibility guidelines.

---

## 1. Local Development Test Media Inventory (Excluded from Git)

Large binary video clips stored locally in `data/test_videos/` are **excluded from version control via `.gitignore`** (`data/`, `*.mp4`, `*.webm`) to keep the repository lightweight and prevent accidental redistribution or privacy exposure:

| Filename (Local Only) | Purpose & Provenance | Git Status |
| :--- | :--- | :--- |
| `Restoracio_en_Limo_CC_BY_SA_4.0.webm` | Exploratory third-party restaurant dining scene (Creative Commons Attribution-ShareAlike 4.0) used in qualitative smoke tests ([test_stage_b_table_detector.py](../cv_engine/tests/test_stage_b_table_detector.py)). | **Excluded** |
| `phase4_2_join_separate.mp4` | Controlled synthetic/rendered test sequence demonstrating two tables joining (`T1+T2`) and separating (`T1`, `T2`) for deterministic CI regression testing ([test_phase4_2_autonomous_e2e.py](../backend/tests/test_phase4_2_autonomous_e2e.py)). | **Excluded** |
| Local uploaded test sandbox clips (`vid_*.mp4`) | Admin sandbox verification clips created during local UI testing. | **Excluded** |

> **Important:** Any contributor cloning the repository should place test videos locally in `data/test_videos/` rather than committing video files into Git.

---

## 2. Planned Annotated Benchmark Dataset Design *(Not Yet Collected)*

To measure quantitative real-world performance rigorously (Tier C in [docs/model-benchmarks.md](model-benchmarks.md)), a dedicated dataset should follow these design requirements:

### Licensing & Privacy Compliance
- Use only **explicitly consented staged recordings** or **openly licensed footage** (e.g., CC-BY / CC-BY-SA) with documented attribution and source URLs.
- Never include unconsented customer CCTV footage from live commercial restaurants in public repositories.
- Blur faces or exclude biometric facial metadata if publishing visual samples alongside annotations.

### Planned Annotation Schema
1. **Per-Frame Object Annotations (COCO-compatible JSON / YOLO format):**
   - `person` (`class 0`) with optional posture attribute (`seated` vs `standing_staff`).
   - `dining_table` (`class 60`) segmentation polygon + oriented bounding box (`cx, cy, w, h, theta`).
   - `chair` (`class 56`) bounding boxes for seating context.
2. **Frame-Sequence State & Event Labels:**
   - Persistent `physical_table_id` (`T1`, `T2`, ...) across frames.
   - Logical table ground truth (`T1`, `T2`, `T1+T2`, ...) with exact event timestamps `[t_start, t_end]` for `JOIN_START`, `JOIN_CONFIRMED`, `SPLIT_START`, `SPLIT_CONFIRMED`, and `OCCUPIED` / `VACANT` ground-truth intervals.

### Split & Anti-Leakage Rules
- **Strict Venue-Disjoint Splits:** Frames or sequences from the same restaurant camera viewpoint must **never** appear in both training and validation/test splits (`train`, `val`, `test` split strictly by distinct venue/camera environment).
- **Reproducibility Manifests:** Commit only lightweight text manifests (hashes, split lists, camera metadata, license attributions) under `datasets/` rather than raw video binaries.
