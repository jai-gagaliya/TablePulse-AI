"""Experiment artifact persistence (JSON, CSV, Markdown) and measured-data visualisations."""

from __future__ import annotations

import csv
import json
from pathlib import Path
from typing import Any, Dict, List


def save_experiment_artifacts(result: Dict[str, Any], output_root: Path = Path("benchmarks/outputs")) -> Dict[str, str]:
    """
    Persist machine-readable JSON, tabular CSV (where tabular rows exist), and Markdown summary
    under output_root/<experiment_id>/ without ever silently overwriting an existing directory.
    """
    exp_id = str(result.get("experiment_id") or "EXP_UNKNOWN")
    exp_dir = Path(output_root) / exp_id
    if exp_dir.exists():
        raise FileExistsError(f"Refusing to overwrite existing experiment output directory: {exp_dir}")
    exp_dir.mkdir(parents=True, exist_ok=False)

    json_path = exp_dir / "result.json"
    json_path.write_text(json.dumps(result, indent=2), encoding="utf-8")

    csv_path = exp_dir / "summary.csv"
    rows: List[Dict[str, Any]] = []
    if result.get("experiment_type") == "model_performance_benchmark":
        for item in result.get("results", []):
            inf = item.get("inference_latency", {})
            pipe = item.get("pipeline_latency", {})
            res = item.get("resources", {})
            rows.append(
                {
                    "experiment_id": exp_id,
                    "model": item.get("model"),
                    "role": item.get("role"),
                    "status": item.get("status"),
                    "load_time_s": item.get("load_time_s"),
                    "inference_mean_ms": inf.get("mean_ms"),
                    "inference_median_ms": inf.get("median_ms"),
                    "inference_p95_ms": inf.get("p95_ms"),
                    "inference_p99_ms": inf.get("p99_ms"),
                    "inference_fps": inf.get("fps"),
                    "pipeline_mean_ms": pipe.get("mean_ms"),
                    "pipeline_fps": pipe.get("fps"),
                    "cpu_percent_mean": res.get("cpu_percent_mean"),
                    "ram_avg_mb": res.get("ram_avg_mb"),
                    "ram_peak_mb": res.get("ram_peak_mb"),
                    "inference_errors": item.get("inference_errors"),
                }
            )
    elif "scenarios" in result:
        for sc in result.get("scenarios", []):
            rows.append(
                {
                    "experiment_id": exp_id,
                    "scenario_id": sc.get("scenario_id"),
                    "dataset_category": sc.get("dataset_category"),
                    "passed": sc.get("passed"),
                    "correct_merges": sc.get("correct_merges"),
                    "false_merges": sc.get("false_merges"),
                    "missed_merges": sc.get("missed_merges"),
                    "correct_separations": sc.get("correct_separations"),
                    "false_separations": sc.get("false_separations"),
                    "missed_separations": sc.get("missed_separations"),
                    "join_confirmation_latency_s": sc.get("join_confirmation_latency_s"),
                    "separation_confirmation_latency_s": sc.get("separation_confirmation_latency_s"),
                    "physical_ids_preserved": sc.get("physical_ids_preserved"),
                    "occupancy_preserved": sc.get("occupancy_preserved"),
                }
            )
    else:
        rows.append({"experiment_id": exp_id, "summary": json.dumps(result)})

    if rows:
        fieldnames = list(rows[0].keys())
        with csv_path.open("w", encoding="utf-8", newline="") as fh:
            writer = csv.DictWriter(fh, fieldnames=fieldnames)
            writer.writeheader()
            writer.writerows(rows)

    md_path = exp_dir / "report.md"
    md_lines = [
        f"# Experiment Report: `{exp_id}`",
        "",
        f"- **Type:** `{result.get('experiment_type', result.get('suite', 'evaluation'))}`",
        f"- **Timestamp (UTC):** `{result.get('timestamp_utc', 'N/A')}`",
    ]
    if "dataset" in result:
        ds = result["dataset"]
        md_lines.append(
            f"- **Dataset:** `{ds.get('name')}` (`{ds.get('category')}`, {ds.get('resolution')}, {ds.get('frames_decoded')} frames)"
        )
    if "hardware" in result:
        hw = result["hardware"]
        md_lines.append(
            f"- **Hardware:** `{hw.get('os')}`, logical CPUs `{hw.get('cpu_cores_logical')}`, RAM `{hw.get('ram_total_gb')} GB`, git `{hw.get('git_commit')}`"
        )
    md_lines.extend(["", "## Summary Table", ""])
    if rows:
        headers = list(rows[0].keys())
        md_lines.append("| " + " | ".join(headers) + " |")
        md_lines.append("| " + " | ".join(["---"] * len(headers)) + " |")
        for r in rows:
            md_lines.append("| " + " | ".join(str(r.get(h, "")) for h in headers) + " |")
    md_path.write_text("\n".join(md_lines) + "\n", encoding="utf-8")

    return {
        "dir": str(exp_dir),
        "json": str(json_path),
        "csv": str(csv_path),
        "markdown": str(md_path),
    }


def render_benchmark_charts(benchmark_result: Dict[str, Any], out_dir: Path) -> List[str]:
    """Generate matplotlib comparison charts strictly from measured benchmark data."""
    valid = [r for r in benchmark_result.get("results", []) if r.get("status") == "OK"]
    if not valid:
        return []

    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    out_path = Path(out_dir)
    out_path.mkdir(parents=True, exist_ok=True)
    ds = benchmark_result.get("dataset", {})
    subtitle = (
        f"Dataset: {ds.get('name', 'unknown')} ({ds.get('category', 'unknown')}) | "
        f"{ds.get('resolution', '?')} | {ds.get('frames_decoded', '?')} frames"
    )

    models = [r["model"] for r in valid]
    inf_fps = [r["inference_latency"]["fps"] or 0.0 for r in valid]
    pipe_fps = [r["pipeline_latency"]["fps"] or 0.0 for r in valid]
    inf_mean = [r["inference_latency"]["mean_ms"] or 0.0 for r in valid]
    inf_p95 = [r["inference_latency"]["p95_ms"] or 0.0 for r in valid]
    ram_peak = [r.get("resources", {}).get("ram_peak_mb") or 0.0 for r in valid]

    created: List[str] = []

    # 1. FPS Comparison (Inference vs Full Pipeline)
    fig, ax = plt.subplots(figsize=(8, 4.5))
    x = range(len(models))
    w = 0.35
    ax.bar([i - w / 2 for i in x], inf_fps, width=w, label="Isolated Inference FPS", color="#2563eb")
    ax.bar([i + w / 2 for i in x], pipe_fps, width=w, label="Full Pipeline FPS", color="#64748b")
    ax.set_xticks(list(x))
    ax.set_xticklabels(models)
    ax.set_ylabel("Frames Per Second (FPS)")
    ax.set_title(f"YOLO Model Throughput Comparison\n{subtitle}", fontsize=10)
    ax.legend()
    ax.grid(axis="y", alpha=0.25)
    fig.tight_layout()
    p1 = out_path / "model_fps_comparison.png"
    fig.savefig(p1, dpi=150)
    plt.close(fig)
    created.append(str(p1))

    # 2. Mean & P95 Latency Comparison
    fig, ax = plt.subplots(figsize=(8, 4.5))
    ax.bar([i - w / 2 for i in x], inf_mean, width=w, label="Mean Inference Latency (ms)", color="#0f766e")
    ax.bar([i + w / 2 for i in x], inf_p95, width=w, label="P95 Inference Latency (ms)", color="#d97706")
    ax.set_xticks(list(x))
    ax.set_xticklabels(models)
    ax.set_ylabel("Latency (ms)")
    ax.set_title(f"YOLO Model Latency Comparison (Lower is Faster)\n{subtitle}", fontsize=10)
    ax.legend()
    ax.grid(axis="y", alpha=0.25)
    fig.tight_layout()
    p2 = out_path / "model_latency_comparison.png"
    fig.savefig(p2, dpi=150)
    plt.close(fig)
    created.append(str(p2))

    # 3. Peak RSS Memory Comparison
    fig, ax = plt.subplots(figsize=(8, 4.2))
    ax.bar(models, ram_peak, width=0.45, color="#4f46e5")
    ax.set_ylabel("Peak Process RSS Memory (MB)")
    ax.set_title(f"Peak Memory Footprint by Model\n{subtitle}", fontsize=10)
    ax.grid(axis="y", alpha=0.25)
    fig.tight_layout()
    p3 = out_path / "model_memory_comparison.png"
    fig.savefig(p3, dpi=150)
    plt.close(fig)
    created.append(str(p3))

    return created
