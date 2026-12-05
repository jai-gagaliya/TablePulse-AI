#!/usr/bin/env python3
"""Stage H Performance Comparison Benchmark: Phase 4 Baseline vs Phase 5 Improved Pipelines (1/2/4 cameras)."""

from __future__ import annotations

import csv
import json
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
from cv_engine.layout_intelligence import LayoutStateEngine  # noqa: E402
from cv_engine.state_machine import TemporalOccupancyTracker  # noqa: E402
from cv_engine.table_detector import TableDetector  # noqa: E402
from cv_engine.table_tracker import TableTracker  # noqa: E402
from datasets.synthetic.generator import SyntheticRestaurantGenerator, get_scenario_by_id  # noqa: E402


def _decode_frames(video_path: str, limit: int = 16) -> List[Any]:
    cap = cv2.VideoCapture(video_path)
    out = []
    try:
        while len(out) < limit:
            ok, fr = cap.read()
            if not ok or fr is None:
                break
            out.append(fr)
    finally:
        cap.release()
    return out


def _benchmark_pipeline_profile(
    profile_name: str,
    frames: List[Any],
    num_streams: int,
    frames_per_stream: int,
    pd_kwargs: Dict[str, Any],
    td_kwargs: Dict[str, Any],
    trk_kwargs: Dict[str, Any],
    run_layout_every: int = 1,
) -> Dict[str, Any]:
    pdet = YOLOPersonDetector("yolov8s.pt", **pd_kwargs)
    tdet = TableDetector("yolov8s-seg.pt", imgsz=640, **td_kwargs)

    t_load0 = time.perf_counter()
    pdet.load()
    tdet._ensure_loaded()
    load_time_s = round(time.perf_counter() - t_load0, 3)

    # Warmup both detectors
    pdet.detect_people(frames[0])
    tdet.detect(frames[0], include_context=True)

    polys = {
        "T1": [(0.12, 0.18), (0.32, 0.18), (0.32, 0.42), (0.12, 0.42)],
        "T2": [(0.62, 0.18), (0.82, 0.18), (0.82, 0.42), (0.62, 0.42)],
    }

    per_stream_ms: List[List[float]] = [[] for _ in range(num_streams)]
    res_tracker = ProcessResourceTracker()
    res_tracker.start()
    barrier = threading.Barrier(num_streams)

    def worker(slot: int) -> None:
        trk = TableTracker(camera_id=f"cam_{slot}", min_confirm_frames=2, **trk_kwargs)
        eng = LayoutStateEngine(camera_id=f"cam_{slot}", merge_confirm_seconds=2.0, separate_confirm_seconds=2.0)
        fsm = TemporalOccupancyTracker(2.0, 4.0, 2.0)
        barrier.wait()
        for i in range(frames_per_stream):
            fr = frames[i % len(frames)]
            t0 = time.perf_counter()
            people = pdet.detect_people(fr)
            if (i % run_layout_every) == 0:
                td_res = tdet.detect(fr, include_context=True)
                p_norm = [(p.x1, p.y1, p.x2, p.y2, p.confidence) for p in people]
                tracks = trk.update(td_res.tables, now_ts=i * 0.25, person_boxes_norm=p_norm)
                eng.update(tracks, now_ts=i * 0.25, person_boxes_norm=p_norm)
            assigned = assign_people_to_tables(people, polys, sensitivity=OccupancySensitivity.BALANCED)
            for tid, m in assigned.items():
                avg_c = (sum(p.confidence for p in m) / len(m)) if m else 0.0
                fsm.evaluate(tid, len(m), avg_c, i * 0.25)
            per_stream_ms[slot].append((time.perf_counter() - t0) * 1000.0)
            if slot == 0:
                res_tracker.sample()

    threads = [threading.Thread(target=worker, args=(s,)) for s in range(num_streams)]
    t_wall0 = time.perf_counter()
    for th in threads:
        th.start()
    for th in threads:
        th.join()
    wall_s = time.perf_counter() - t_wall0

    flat = [x for sub in per_stream_ms for x in sub]
    stats = _latency_stats(flat, wall_s)
    total_frames = num_streams * frames_per_stream
    agg_fps = total_frames / max(1e-6, wall_s)
    per_cam_fps = agg_fps / num_streams
    res_sum = res_tracker.summary()

    return {
        "profile": profile_name,
        "concurrent_streams": num_streams,
        "frames_per_stream": frames_per_stream,
        "total_frames": total_frames,
        "layout_scan_stride": run_layout_every,
        "load_time_s": load_time_s,
        "wall_time_s": round(wall_s, 3),
        "mean_latency_ms": stats["mean_ms"],
        "p95_latency_ms": stats["p95_ms"],
        "aggregate_fps": round(agg_fps, 2),
        "per_stream_fps": round(per_cam_fps, 2),
        "meets_4fps_target": per_cam_fps >= 4.0,
        "cpu_percent_mean": res_sum["cpu_percent_mean"],
        "ram_avg_mb": res_sum["ram_avg_mb"],
        "ram_peak_mb": res_sum["ram_peak_mb"],
    }


def main() -> None:
    exp_id = f"PHASE5_PERF_{datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')}_{uuid.uuid4().hex[:6]}"
    exp_dir = ROOT / "benchmarks" / "outputs" / exp_id
    exp_dir.mkdir(parents=True, exist_ok=False)

    gen_dir = ROOT / "datasets" / "synthetic" / "generated"
    s03 = get_scenario_by_id("S03_multiple_occupied_tables")
    assert s03 is not None
    art = SyntheticRestaurantGenerator().generate(s03, gen_dir)
    frames = _decode_frames(art["video_path"], limit=16)

    profiles = [
        (
            "E0_Baseline_Dual",
            dict(confidence_threshold=0.35, nms_iou=0.70, dedup_containment=None, dedup_iou=None),
            dict(confidence_threshold=0.22, convex_mask_hull=False, sliver_box_completion=False, chair_corroborated_low_conf=False, additive_contour_supplement=False),
            dict(damp_occluded_velocity=False, materialize_occluded_seeds=False),
            1,
        ),
        (
            "E5_YOLOOnly_Dual",
            dict(confidence_threshold=0.30, nms_iou=0.50, dedup_containment=0.78, dedup_iou=0.50),
            dict(confidence_threshold=0.22, convex_mask_hull=True, sliver_box_completion=True, chair_corroborated_low_conf=True, low_conf_floor=0.08, additive_contour_supplement=False),
            dict(damp_occluded_velocity=True, materialize_occluded_seeds=True),
            1,
        ),
        (
            "E6_FullContour_Dual",
            dict(confidence_threshold=0.30, nms_iou=0.50, dedup_containment=0.78, dedup_iou=0.50),
            dict(confidence_threshold=0.22, convex_mask_hull=True, sliver_box_completion=True, chair_corroborated_low_conf=True, low_conf_floor=0.08, additive_contour_supplement=True),
            dict(damp_occluded_velocity=True, materialize_occluded_seeds=True),
            1,
        ),
        (
            "E6_ThrottledScan_Str4",
            dict(confidence_threshold=0.30, nms_iou=0.50, dedup_containment=0.78, dedup_iou=0.50),
            dict(confidence_threshold=0.22, convex_mask_hull=True, sliver_box_completion=True, chair_corroborated_low_conf=True, low_conf_floor=0.08, additive_contour_supplement=True),
            dict(damp_occluded_velocity=True, materialize_occluded_seeds=True),
            4,
        ),
    ]

    rows: List[Dict[str, Any]] = []
    for prof_name, pdk, tdk, trkk, stride in profiles:
        for n_streams in (1, 2, 4):
            rows.append(_benchmark_pipeline_profile(prof_name, frames, n_streams, 12, pdk, tdk, trkk, run_layout_every=stride))

    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    import numpy as np

    fig, axes = plt.subplots(1, 2, figsize=(12.5, 4.8))
    stream_counts = [1, 2, 4]
    colors = {
        "E0_Baseline_Dual": "#dc2626",
        "E5_YOLOOnly_Dual": "#2563eb",
        "E6_FullContour_Dual": "#d97706",
        "E6_ThrottledScan_Str4": "#059669",
    }
    for prof_name in colors:
        sub = [r for r in rows if r["profile"] == prof_name]
        axes[0].plot(stream_counts, [r["per_stream_fps"] for r in sub], "o-", label=prof_name, color=colors[prof_name])
        axes[1].plot(stream_counts, [r["p95_latency_ms"] for r in sub], "s-", label=prof_name, color=colors[prof_name])
    axes[0].axhline(4.0, color="#334155", linestyle="--", linewidth=1.2, label="4 FPS Pilot Target")
    axes[0].set_xticks(stream_counts)
    axes[0].set_xlabel("Concurrent Camera Streams")
    axes[0].set_ylabel("Per-Stream FPS")
    axes[0].set_title("Per-Stream Throughput (yolov8s + yolov8s-seg)")
    axes[0].legend(fontsize=8)
    axes[0].grid(alpha=0.25)

    axes[1].set_xticks(stream_counts)
    axes[1].set_xlabel("Concurrent Camera Streams")
    axes[1].set_ylabel("P95 Frame Latency (ms)")
    axes[1].set_title("End-to-End Frame P95 Latency vs Concurrency")
    axes[1].legend(fontsize=8)
    axes[1].grid(alpha=0.25)

    fig.tight_layout()
    chart_path = exp_dir / "phase5_performance_tradeoffs.png"
    fig.savefig(chart_path, dpi=150)
    plt.close(fig)

    with (exp_dir / "summary.csv").open("w", encoding="utf-8", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=list(rows[0].keys()))
        w.writeheader()
        w.writerows(rows)

    payload = {
        "experiment_id": exp_id,
        "experiment_type": "phase5_performance_comparison",
        "dataset_category": "synthetic",
        "timestamp_utc": datetime.now(timezone.utc).isoformat(),
        "hardware": collect_hardware_info(),
        "results": rows,
        "chart": str(chart_path),
    }
    (exp_dir / "result.json").write_text(json.dumps(payload, indent=2), encoding="utf-8")
    print(json.dumps({"experiment_id": exp_id, "rows": rows, "chart": str(chart_path)}, indent=2))


if __name__ == "__main__":
    main()
