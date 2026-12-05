# Benchmarks Directory

This directory is reserved for reproducible evaluation scripts, JSON summary logs, and model comparison configurations matching [docs/model-benchmarks.md](../docs/model-benchmarks.md).

## Rules for Contributors
- Keep heavyweight outputs (`benchmarks/outputs/`, raw rendered videos) excluded via `.gitignore`.
- Store only deterministic scripts and verified summary metrics (with exact commit/version/hardware metadata) so benchmarks remain auditable.
