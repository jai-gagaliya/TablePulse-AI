# Dataset Specification, Licensing & Annotation Framework

This document records all local video datasets, external media licences, ground-truth annotation schemas, labelling guidelines, dataset splits, and reproducibility rules for **TablePulse AI**.

---

## 1. Repository Dataset Structure (`datasets/`)

```text
datasets/
├── README.md                                  # Rules & validation command
├── annotations/
│   ├── schema.json                            # JSON Schema (frame boxes, polygons, occupancy, transitions)
│   └── sample_synthetic_example.json          # Minimal 2-frame synthetic schema example
├── external/
│   └── registry.json                          # Source, creator, licence & attribution registry
├── synthetic/
│   ├── README.md                              # Synthetic sequence conventions
│   └── generator/                             # Deterministic 20-scenario MP4 + GT generator
└── splits/
    └── README.md                              # Venue-disjoint split policy
```

Raw videos (`.mp4`, `.avi`, `.mov`, `.mkv`, `.webm`), `data/test_videos/`, `datasets/raw/`, and `datasets/processed/` are excluded from Git via `.gitignore` to keep the repository lightweight and protect privacy/licences.

---

## 2. Dataset Inventory & Licence Attribution

| Dataset / Clip ID | Category | Local Path (Gitignored) | Resolution / FPS / Frames | Licence & Attribution | Annotations Available? | Intended Use |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| `Restoracio_en_Limo_CC_BY_SA_4.0` | `unlabelled_real` | `data/test_videos/Restoracio_en_Limo_CC_BY_SA_4.0.webm` | `1920x1080`, `29.97` FPS, `207` frames | **CC-BY-SA 4.0** (Wikimedia Commons contributor; record in [datasets/external/registry.json](../datasets/external/registry.json)) | **No** (unlabelled) | Exploratory inference throughput, RAM/CPU benchmarking & qualitative segmentation smoke tests |
| `phase4_2_join_separate` | `synthetic` | `data/test_videos/phase4_2_join_separate.mp4` | `1280x720`, `10.0` FPS, `170` frames | Internal MIT rendered test clip | Expected transition points (`T1+T2` join & separation) | Controlled end-to-end join/split CV regression & pipeline latency tests |
| `SYNTH20` 20-Scenario Suite (`S01`–`S20`) | `synthetic` | `datasets/synthetic/generated/*.mp4` & `*_annotations.json` | `1280x720` (`640x360` `S19`), `4.0` FPS, `780` frames total | Internal MIT (`SyntheticRestaurantGenerator`, blurred non-identifiable sprites) | Full frame boxes, polygons, associations, occupancy, layout & occupancy transitions | Multi-scenario synthetic CV validation, complexity/thread scaling & E2E integration ([docs/synthetic-validation-report.md](synthetic-validation-report.md)) |
| `synthetic_schema_example_v1` | `synthetic` | [datasets/annotations/sample_synthetic_example.json](../datasets/annotations/sample_synthetic_example.json) | `1280x720`, `2` frames | MIT (programmatic schema illustration) | Yes (synthetic schema verification) | Schema validation & unit test fixture |
| Future Multi-Venue Labelled Dataset | `labelled_real` | *Not yet collected* | *TBD* | Consented / explicitly licensed multi-venue footage | **Pending** | Real-world precision/recall/AP/IDF1/transition evaluation |

---

## 3. Ground-Truth Annotation Format ([datasets/annotations/schema.json](../datasets/annotations/schema.json))

Annotation files use UTF-8 JSON validated strictly by `load_and_validate_dataset()` (`scripts/annotations/validate_annotations.py`). Top-level required metadata fields include `dataset_name`, `version`, `category` (`synthetic`, `unlabelled_real`, or `labelled_real`), `license_name`, `attribution`, `source`, `split`, `frames`, and optional `transitions`.

### Per-Frame Fields
- `frame_idx`, `timestamp_s`, `width`, `height`: Non-negative sequential index, timestamp in seconds, and positive image pixel dimensions.
- `people`: List of `{bbox_norm | bbox_xyxy, track_id, posture}` (`posture`: `"seated"`, `"standing"`, or `null`).
- `tables`: List of `{physical_id, logical_group_id, bbox_norm | bbox_xyxy, polygon_norm}` where `physical_id` identifies the physical tabletop (`T1`, `T2`, ...) and `logical_group_id` tracks combined groups (`T1+T2`).
- `occupancy`: List of `{table_id, occupied, people_count}` defining ground-truth logical table occupancy at that frame (`occupied=false` with `people_count > 0` is rejected by `load_and_validate_dataset()`).
- `associations`: Optional list of `{person_track_id, physical_id, logical_group_id}` linking tracked patrons to assigned tables (validated against frame entity IDs).

### Layout & Occupancy Transition Events (`transitions`, `expected_occupancy_transitions`)
- `transitions`: `{event_type, timestamp_s, frame_idx, physical_ids, logical_id}` marking exact timestamps of `TABLE_JOINED`, `TABLE_SEPARATED`, and `TABLE_MOVED`.
- `expected_occupancy_transitions`: Optional `{table_id, event_type, timestamp_s}` marking expected `TO_OCCUPIED` / `TO_VACANT` onset timestamps.

---

## 4. Annotation Guidelines

To keep multi-annotator real-world labelling consistent:
1. **Person Boxes:** Tightly bound visible head, torso, and limbs; assign `"seated"` when the patron's weight rests on a dining chair/bench at a table and `"standing"` for walking patrons or service staff.
2. **Dining-Table Polygons:** Trace the tabletop surface polygon (`polygon_norm`) excluding pushed-out empty chairs; keep `physical_id` constant even when pushed against another table (`logical_group_id = "T1+T2"`).
3. **Occupancy Ground Truth:** Mark `occupied = true` from the moment the first guest sits down (`TO_OCCUPIED` onset) until the last guest departs (`TO_VACANT` onset). Annotate raw reality rather than smoothing over detector hysteresis so confirmation latency can be measured honestly.
4. **Join/Separation Onsets:** Record `TABLE_JOINED` when tables physically settle edge-to-edge to seat a combined party, and `TABLE_SEPARATED` when tables settle apart with a usable walkway/gap.

---

## 5. Data Splits & Reproducibility

- **Strict Venue-Disjoint Splitting:** Frames or clips recorded by the same physical camera must never span across `train`, `val`, and `test`.
- **Category Isolation:** Never combine `synthetic`, `unlabelled_real`, and `labelled_real` scores.
- **Validation Command:**
  ```bash
  .venv/bin/python scripts/annotations/validate_annotations.py datasets/annotations/sample_synthetic_example.json --width 1280 --height 720
  ```
