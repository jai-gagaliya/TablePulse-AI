#!/usr/bin/env python3
"""Reproducible CLI for YOLO model inference & full-pipeline latency benchmarking."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from cv_engine.evaluation.benchmark import BenchmarkConfig, run_model_benchmark  # noqa: E402
from cv_engine.evaluation.reporting import render_benchmark_charts, save_experiment_artifacts  # noqa: E402


def main() -> None:
    parser = argparse.ArgumentParser(description="TablePulse AI Reproducible CV Model Benchmark CLI")
    parser.add_argument("--config", default=None, help="Path to JSON benchmark configuration file")
    parser.add_argument("--models", nargs="+", default=None, help="YOLO weights to compare")
    parser.add_argument("--video", default=None, help="Input video path")
    parser.add_argument("--dataset-name", default=None, help="Dataset identifier")
    parser.add_argument(
        "--dataset-category",
        choices=["synthetic", "unlabelled_real", "labelled_real"],
        default=None,
        help="Explicit dataset category tag",
    )
    parser.add_argument("--max-frames", type=int, default=None, help="Number of frames to decode")
    parser.add_argument("--frame-step", type=int, default=None, help="Stride between decoded frames")
    parser.add_argument("--repetitions", type=int, default=None, help="Benchmark repetitions")
    parser.add_argument("--warmup-frames", type=int, default=None, help="Excluded warmup frames")
    parser.add_argument("--device", default=None, help="Execution device (e.g. cpu, mps, cuda:0)")
    parser.add_argument("--seed", type=int, default=None, help="Fixed RNG seed")
    parser.add_argument("--out-dir", default=str(ROOT / "benchmarks" / "outputs"), help="Output root directory")
    parser.add_argument("--charts", action="store_true", help="Render PNG charts into experiment output dir")
    args = parser.parse_args()

    cfg_dict = {}
    if args.config:
        cfg_dict = json.loads(Path(args.config).read_text(encoding="utf-8"))

    cfg = BenchmarkConfig(**cfg_dict) if cfg_dict else BenchmarkConfig()
    if args.models:
        cfg.models = args.models
    if args.video:
        cfg.video_path = args.video
    if args.dataset_name:
        cfg.dataset_name = args.dataset_name
    if args.dataset_category:
        cfg.dataset_category = args.dataset_category
    if args.max_frames is not None:
        cfg.max_frames = args.max_frames
    if args.frame_step is not None:
        cfg.frame_step = args.frame_step
    if args.repetitions is not None:
        cfg.repetitions = args.repetitions
    if args.warmup_frames is not None:
        cfg.warmup_frames = args.warmup_frames
    if args.device is not None:
        cfg.device = args.device
    if args.seed is not None:
        cfg.seed = args.seed

    result = run_model_benchmark(cfg)
    paths = save_experiment_artifacts(result, output_root=Path(args.out_dir))
    charts: list[str] = []
    if args.charts:
        charts = render_benchmark_charts(result, Path(paths["dir"]))
    print(json.dumps({"experiment_id": result["experiment_id"], "artifacts": paths, "charts": charts, "results": result["results"]}, indent=2))


if __name__ == "__main__":
    main()
