# Datasets Directory

Structured dataset inventory, annotation schemas, licence records, and split conventions for **TablePulse AI**.

## Subdirectories
- `annotations/` — JSON schema ([annotations/schema.json](annotations/schema.json)) and minimal schema illustration ([annotations/sample_synthetic_example.json](annotations/sample_synthetic_example.json)).
- `synthetic/` — Documentation for synthetic regression/join-split test sequences (`category: "synthetic"`).
- `external/` — Licence and attribution registry ([external/registry.json](external/registry.json)) for third-party exploratory footage (`category: "unlabelled_real"`).
- `splits/` — Venue-disjoint split rules for future labelled evaluations (`category: "labelled_real"`).

## Rules for Contributors
- **Never commit videos, private CCTV, or raw images** (`data/`, `datasets/raw/`, `datasets/processed/`, `*.mp4`, `*.webm`, `*.mov`, `*.avi`, `*.mkv` are excluded by `.gitignore`).
- Validate every annotation JSON before running evaluators:
  ```bash
  .venv/bin/python scripts/annotations/validate_annotations.py datasets/annotations/sample_synthetic_example.json
  ```
- See [docs/dataset.md](../docs/dataset.md) and [docs/evaluation-methodology.md](../docs/evaluation-methodology.md).
