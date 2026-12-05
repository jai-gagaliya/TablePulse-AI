# Datasets Directory

This directory holds **documentation, schema manifests, split definitions, and checksums** for datasets used with TablePulse AI.

## Rules for Contributors
- **Do not commit raw videos, images, or private restaurant footage** to this directory (`datasets/raw/`, `datasets/processed/`, `*.mp4`, `*.webm`, `*.mov`, `*.avi`, `*.mkv` are excluded by `.gitignore`).
- Track dataset provenance, license terms, and frame-split manifests in text/JSON/YAML files here so experiments remain reproducible without bloating Git history.
- See [docs/dataset.md](../docs/dataset.md) for the complete dataset specification and privacy rules.
