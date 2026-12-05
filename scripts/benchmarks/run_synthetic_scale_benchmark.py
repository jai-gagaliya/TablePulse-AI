#!/usr/bin/env python3
"""Controlled performance scaling benchmark: resolutions, scene complexity & multi-camera concurrency."""

from __future__ import annotations

import argparse
import csv
import json
import statistics
import sys
import threading
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List

import cv2

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from cv_engine.detector import YOLOPersonDetector  # noqa: E402
from cv_engine.evaluation.benchmark import _latency_stats  # noqa: E402
from cv_engine.evaluation.hardware import ProcessResourceTracker, collect_hardware_info  # noqa: E402
from cv_engine.geometry import OccupancySensitivity, assign_people_to_tables  # noqa: E402
from cv_engine.state_machine import TemporalOccupancyTracker  # noqa: E402
from datasets.synthetic.generator import SyntheticRestaurantGenerator, get_scenario_by_id  # noqa: E402


def _decode_frames(video_path: str, limit: int = 24) -> List[Any]:
    cap = cv2.VideoCapture(video_path)
    frames = []
    try:
        while len(frames) < limit:
            ok, fr = cap.read()
            if not ok or fr is None:
                break
            frames.append(fr)
    finally:
        cap.release()
    return frames


def _run_concurrent_cameras(
    frames: List[Any],
    model_name: str,
    num_streams: int,
    frames_per_stream: int = 16,
) -> Dict[str, Any]:
    """Run num_streams real Python worker threads concurrently sharing/evaluating independent streams."""
    detector = YOLOPersonDetector(model_path=model_name, confidence_threshold=0.35)
    t_load0 = time.perf_counter()
    detector.load()
    load_s = round(time.perf_counter() - t_load0, 3)

    # Warm-up
    detector.detect_people(frames[0])

    polys = {
        "T1": [(0.10, 0.25), (0.35, 0.25), (0.35, 0.55), (0.10, 0.55)],
        "T2": [(0.55, 0.25), (0.80, 0.25), (0.80, 0.55), (0.55, 0.55)],
    }

    per_stream_latencies: List[List[float]] = [[] for _ in range(num_streams)]
    res_tracker = ProcessResourceTracker()
    res_tracker.start()
    barrier = threading.Barrier(num_streams)

    def worker(slot: int) -> None:
        fsm = TemporalOccupancyTracker(occupy_confirm_seconds=2.0, vacate_confirm_seconds=4.0)
        barrier.wait()
        for i in range(frames_per_stream):
            fr = frames[i % len(frames)]
            t0 = time.perf_counter()
            people = detector.detect_people(fr)
            assigned = assign_people_to_tables(people, polys, sensitivity=OccupancySensitivity.BALANCED)
            for tid, m in assigned.items():
                fsm.evaluate(tid, len(m), 0.8 if m else 0.0, i * 0.25)
            per_stream_latencies[slot].append((time.perf_counter() - t0) * 1000.0)
            if slot == 0:
                res_tracker.sample()

    threads = [threading.Thread(target=worker, args=(s,)) for s in range(num_streams)]
    t_wall0 = time.perf_counter()
    for th in threads:
        th.start()
    for th in threads:
        th.join()
    wall_s = time.perf_counter() - t_wall0

    flat = [x for sub in per_stream_latencies for x in sub]
    stats = _latency_stats(flat, wall_s)
    total_frames = num_streams * frames_per_stream
    agg_fps = total_frames / max(1e-6, wall_s)
    per_stream_fps = agg_fps / num_streams

    return {
        "concurrent_streams": num_streams,
        "model": model_name,
        "frames_per_stream": frames_per_stream,
        "total_frames_processed": total_frames,
        "wall_time_s": round(wall_s, 3),
        "load_time_s": load_s,
        "aggregate_fps": round(agg_fps, 2),
        "per_stream_fps": round(per_stream_fps, 2),
        "meets_4fps_target_per_stream": per_stream_fps >= 4.0,
        "mean_frame_latency_ms": stats["mean_ms"],
        "p95_frame_latency_ms": stats["p95_ms"],
        "resources": res_tracker.summary(),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Run synthetic complexity, resolution & concurrency benchmarks")
    parser.add_argument("--out-dir", default=str(ROOT / "benchmarks" / "outputs"))
    parser.add_argument("--gen-dir", default=str(ROOT / "datasets" / "synthetic" / "generated"))
    args = parser.parse_args()

    exp_id = f"SCALE_{datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')}_{uuid.uuid4().hex[:6]}"
    exp_dir = Path(args.out_dir) / exp_id
    exp_dir.mkdir(parents=True, exist_ok=False)

    gen = SyntheticRestaurantGenerator()
    s01 = get_scenario_by_id("S01_empty_restaurant")
    s03 = get_scenario_by_id("S03_multiple_occupied_tables")
    s18 = get_scenario_by_id("S18_crowded_restaurant")
    s19 = get_scenario_by_id("S19_camera_noise_degradation")
    assert s01 and s03 and s18 and s19

    a01 = gen.generate(s01, Path(args.gen_dir))
    a03 = gen.generate(s03, Path(args.gen_dir))
    a18 = gen.generate(s18, Path(args.gen_dir))
    a19 = gen.generate(s19, Path(args.gen_dir))

    f01 = _decode_frames(a01["video_path"], 20)
    f03 = _decode_frames(a03["video_path"], 20)
    f18 = _decode_frames(a18["video_path"], 20)
    f19 = _decode_frames(a19["video_path"], 20)

    # 1. Complexity & Resolution matrix with yolov8s.pt
    complexity_results = []
    for label, frames_list, res_str in [
        ("empty_small_1280x720", f01, "1280x720"),
        ("medium_3occ_1280x720", f03, "1280x720"),
        ("crowded_large_1280x720", f18, "1280x720"),
        ("degraded_640x360", f19, "640x360"),
    ]:
        r = _run_concurrent_cameras(frames_list, "yolov8s.pt", num_streams=1, frames_per_stream=16)
        r["condition"] = label
        r["resolution"] = res_str
        complexity_results.append(r)

    # 2. Multi-camera real thread concurrency: 1, 2, 4 streams with yolov8n.pt and yolov8s.pt
    concurrency_results = []
    for model_name in ("yolov8n.pt", "yolov8s.pt"):
        for n_streams in (1, 2, 4):
            c = _run_concurrent_cameras(f03, model_name, num_streams=n_streams, frames_per_stream=14)
            c["resolution"] = "1280x720"
            concurrency_results.append(c)

    # Render charts
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    fig, ax = plt.subplots(figsize=(7.5, 4.4))
    for m_name, col in (("yolov8n.pt", "#2563eb"), ("yolov8s.pt", "#d97706")):
        sub = [c for c in concurrency_results if c["model"] == m_name]
        ax.plot([c["concurrent_streams"] for c in sub], [c["per_stream_fps"] for c in sub], marker="o", label=f"{m_name} per-stream FPS", color=col, linewidth=2)
    ax.axhline(4.0, color="#059669", linestyle="--", label="Configured CV_TARGET_FPS (4.0)")
    ax.set_xticks([1, 2, 4])
    ax.set_xlabel("Concurrent Camera Threads")
    ax.set_ylabel("Per-Stream FPS (Mean)")
    ax.set_title("Actual Multi-Stream Concurrent CPU Throughput (1280x720, synthetic)", fontsize=10)
    ax.legend()
    ax.grid(alpha=0.25)
    fig.tight_layout()
    chart1 = exp_dir / "concurrent_stream_fps.png"
    fig.savefig(chart1, dpi=150)
    plt.close(fig)

    fig, ax = plt.subplots(figsize=(7.5, 4.4))
    ax.bar([c["condition"] for c in complexity_results], [c["mean_frame_latency_ms"] for c in complexity_results], color="#4f46e5", width=0.5)
    ax.set_ylabel("Mean Frame Latency (ms)")
    ax.set_title("Scene Complexity & Resolution Impact on Frame Latency (yolov8s.pt, CPU)", fontsize=10)
    ax.grid(axis="y", alpha=0.25)
    fig.tight_layout()
    chart2 = exp_dir / "complexity_latency_comparison.png"
    fig.savefig(chart2, dpi=150)
    plt.close(fig)

    payload = {
        "experiment_id": exp_id,
        "experiment_type": "synthetic_complexity_and_concurrency_benchmark",
        "dataset_category": "synthetic",
        "timestamp_utc": datetime.now(timezone.utc).isoformat(),
        "hardware": collect_hardware_info(),
        "complexity_results": complexity_results,
        "concurrency_results": concurrency_results,
        "charts": [str(chart1), str(chart2)],
    }
    (exp_dir / "result.json").write_text(json.dumps(payload, indent=2), encoding="utf-8")

    with (exp_dir / "summary.csv").open("w", encoding="utf-8", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=list(concurrency_results[0].keys()))
        writer.writeheader()
        writer.writerows(concurrency_results)

    md = [
        f"# Synthetic Complexity & Concurrency Benchmark (`{exp_id}`)",
        "",
        "## Concurrent Camera Thread Scaling (1280x720, `S03` synthetic frames)",
        "| Model | Concurrent Streams | Wall Time (s) | Aggregate FPS | Per-Stream FPS | Mean Lat (ms) | P95 Lat (ms) | Meets 4 FPS? | Peak RSS (MB) |",
        "| --- | --- | --- | --- | --- | --- | --- | --- | --- |",
    ]
    for c in concurrency_results:
        md.append(
            f"| {c['model']} | {c['concurrent_streams']} | {c['wall_time_s']} | {c['aggregate_fps']} | {c['per_stream_fps']} | "
            f"{c['mean_frame_latency_ms']} | {c['p95_frame_latency_ms']} | {c['meets_4fps_target_per_stream']} | {c['resources'].get('ram_peak_mb')} |"
        )
    (exp_dir / "report.md").write_text("\n".join(md) + "\n", encoding="utf-8")
    print(json.dumps(payload, indent=2))


if __name__ == "__main__":
    main()
