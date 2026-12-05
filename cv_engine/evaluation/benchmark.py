"""Standardised YOLO inference & pipeline throughput benchmarking harness."""

from __future__ import annotations

import random
import statistics
import time
import uuid
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

import cv2
import numpy as np

from ..detector import YOLOPersonDetector, resolve_model_path
from ..geometry import OccupancySensitivity, assign_people_to_tables
from ..state_machine import TemporalOccupancyTracker
from ..table_detector import TableDetector
from .hardware import ProcessResourceTracker, collect_hardware_info


@dataclass
class BenchmarkConfig:
    models: List[str] = field(default_factory=lambda: ["yolov8n.pt", "yolov8s.pt", "yolov8m.pt", "yolov8s-seg.pt"])
    video_path: str = "data/test_videos/Restoracio_en_Limo_CC_BY_SA_4.0.webm"
    dataset_name: str = "Restoracio_en_Limo_CC_BY_SA_4.0"
    dataset_category: str = "unlabelled_real"
    max_frames: int = 30
    frame_step: int = 1
    repetitions: int = 2
    warmup_frames: int = 2
    conf_person: float = 0.40
    conf_table: float = 0.24
    imgsz: int = 640
    device: Optional[str] = None
    seed: int = 42


def _percentile(sorted_vals: Sequence[float], pct: float) -> Optional[float]:
    if not sorted_vals:
        return None
    if len(sorted_vals) == 1:
        return round(sorted_vals[0], 3)
    k = (len(sorted_vals) - 1) * (pct / 100.0)
    f = int(k)
    c = min(len(sorted_vals) - 1, f + 1)
    if f == c:
        return round(sorted_vals[f], 3)
    return round(sorted_vals[f] + (sorted_vals[c] - sorted_vals[f]) * (k - f), 3)


def _latency_stats(samples_ms: Sequence[float], total_time_s: float) -> Dict[str, Any]:
    if not samples_ms:
        return {
            "count": 0,
            "mean_ms": None,
            "std_ms": None,
            "median_ms": None,
            "p95_ms": None,
            "p99_ms": None,
            "fps": None,
        }
    s = sorted(samples_ms)
    mean_v = statistics.mean(s)
    std_v = statistics.stdev(s) if len(s) >= 2 else 0.0
    p99 = _percentile(s, 99.0) if len(s) >= 20 else None
    fps = (len(s) / total_time_s) if total_time_s > 1e-9 else None
    return {
        "count": len(s),
        "mean_ms": round(mean_v, 3),
        "std_ms": round(std_v, 3),
        "median_ms": round(statistics.median(s), 3),
        "p95_ms": _percentile(s, 95.0),
        "p99_ms": p99,
        "fps": round(fps, 2) if fps is not None else None,
    }


def _load_video_frames(
    video_path: Path, max_frames: int, frame_step: int
) -> Tuple[List[np.ndarray], Dict[str, Any]]:
    if not video_path.exists():
        raise FileNotFoundError(f"Benchmark video not found: {video_path}")
    cap = cv2.VideoCapture(str(video_path))
    if not cap.isOpened():
        raise RuntimeError(f"OpenCV failed to open benchmark video: {video_path}")

    frames: List[np.ndarray] = []
    dropped = 0
    idx = 0
    w = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH) or 0)
    h = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT) or 0)
    fps = float(cap.get(cv2.CAP_PROP_FPS) or 0.0)
    try:
        while len(frames) < max_frames:
            ok, frame = cap.read()
            if not ok or frame is None:
                if idx == 0:
                    dropped += 1
                break
            if idx % max(1, frame_step) == 0:
                frames.append(frame)
            idx += 1
    finally:
        cap.release()

    return frames, {
        "resolution": f"{w}x{h}",
        "width": w,
        "height": h,
        "source_fps": round(fps, 2),
        "frames_decoded": len(frames),
        "dropped_frames": dropped,
    }


def _benchmark_single_model(
    model_name: str,
    frames: Sequence[np.ndarray],
    cfg: BenchmarkConfig,
) -> Dict[str, Any]:
    is_seg = "-seg" in model_name
    role = "table_segmentation_and_context" if is_seg else "person_detection"
    resolved = Path(resolve_model_path(model_name))
    weight_mb = round(resolved.stat().st_size / (1024.0 * 1024.0), 2) if resolved.exists() else None

    if not resolved.exists():
        return {
            "model": model_name,
            "role": role,
            "weight_size_mb": None,
            "status": "MISSING_WEIGHTS",
            "error": f"Weight file not cached at {resolved}",
            "load_time_s": None,
            "inference_latency": _latency_stats([], 0.0),
            "pipeline_latency": _latency_stats([], 0.0),
            "resources": {},
            "inference_errors": 0,
            "repetitions_summary": [],
        }

    # Dummy evaluation polygons for full-pipeline geometry + FSM timing overhead
    sample_polys = {
        "T1": [(0.15, 0.25), (0.38, 0.25), (0.38, 0.55), (0.15, 0.55)],
        "T2": [(0.45, 0.25), (0.72, 0.25), (0.72, 0.55), (0.45, 0.55)],
    }

    t_load0 = time.perf_counter()
    try:
        if is_seg:
            detector_seg = TableDetector(
                model_path=model_name,
                confidence_threshold=cfg.conf_table,
                imgsz=cfg.imgsz,
                device=cfg.device,
            )
            detector_seg._ensure_loaded()
            detector_person = None
        else:
            detector_person = YOLOPersonDetector(
                model_path=model_name,
                confidence_threshold=cfg.conf_person,
                device=cfg.device,
            )
            detector_person.load()
            detector_seg = None
    except Exception as exc:
        return {
            "model": model_name,
            "role": role,
            "weight_size_mb": weight_mb,
            "status": "LOAD_FAILED",
            "error": str(exc),
            "load_time_s": round(time.perf_counter() - t_load0, 3),
            "inference_latency": _latency_stats([], 0.0),
            "pipeline_latency": _latency_stats([], 0.0),
            "resources": {},
            "inference_errors": 0,
            "repetitions_summary": [],
        }
    load_time_s = round(time.perf_counter() - t_load0, 3)

    # Warm-up passes excluded from latency metrics
    for wf in frames[: min(cfg.warmup_frames, len(frames))]:
        if is_seg and detector_seg is not None:
            detector_seg.detect(wf, include_context=True)
        elif detector_person is not None:
            detector_person.detect_people(wf)

    all_inf_ms: List[float] = []
    all_pipe_ms: List[float] = []
    rep_summaries: List[Dict[str, Any]] = []
    res_tracker = ProcessResourceTracker()
    res_tracker.start()
    inf_errors = 0
    total_detections = 0
    total_pipe_time_s = 0.0
    total_inf_time_s = 0.0

    for rep in range(1, max(1, cfg.repetitions) + 1):
        rep_inf: List[float] = []
        rep_pipe: List[float] = []
        occ_tracker = TemporalOccupancyTracker(occupy_confirm_seconds=2.0, vacate_confirm_seconds=5.0)
        t_rep_start = time.perf_counter()

        for f_idx, frame in enumerate(frames):
            tp0 = time.perf_counter()
            try:
                ti0 = time.perf_counter()
                if is_seg and detector_seg is not None:
                    tres = detector_seg.detect(frame, include_context=True)
                    inf_ms = (time.perf_counter() - ti0) * 1000.0
                    total_detections += len(tres.tables)
                else:
                    assert detector_person is not None
                    people = detector_person.detect_people(frame)
                    inf_ms = (time.perf_counter() - ti0) * 1000.0
                    total_detections += len(people)
                    assigned = assign_people_to_tables(
                        people=people,
                        table_polygons=sample_polys,
                        sensitivity=OccupancySensitivity.BALANCED,
                    )
                    for tid, pts in assigned.items():
                        occ_tracker.evaluate(tid, len(pts), 0.8 if pts else 0.0, float(f_idx) * 0.25)

                pipe_ms = (time.perf_counter() - tp0) * 1000.0
                rep_inf.append(inf_ms)
                rep_pipe.append(pipe_ms)
                all_inf_ms.append(inf_ms)
                all_pipe_ms.append(pipe_ms)
                total_inf_time_s += inf_ms / 1000.0
                total_pipe_time_s += pipe_ms / 1000.0
            except Exception:
                inf_errors += 1
            res_tracker.sample()

        rep_wall_s = time.perf_counter() - t_rep_start
        rep_summaries.append(
            {
                "repetition": rep,
                "wall_time_s": round(rep_wall_s, 3),
                "inference": _latency_stats(rep_inf, sum(rep_inf) / 1000.0),
                "pipeline": _latency_stats(rep_pipe, rep_wall_s),
            }
        )

    rep_inf_means = [r["inference"]["mean_ms"] for r in rep_summaries if r["inference"]["mean_ms"] is not None]
    rep_inf_fps = [r["inference"]["fps"] for r in rep_summaries if r["inference"]["fps"] is not None]
    rep_pipe_fps = [r["pipeline"]["fps"] for r in rep_summaries if r["pipeline"]["fps"] is not None]

    return {
        "model": model_name,
        "role": role,
        "weight_size_mb": weight_mb,
        "confidence_threshold": cfg.conf_table if is_seg else cfg.conf_person,
        "imgsz": cfg.imgsz,
        "status": "OK",
        "error": None,
        "load_time_s": load_time_s,
        "total_detections_observed": total_detections,
        "inference_latency": _latency_stats(all_inf_ms, total_inf_time_s),
        "pipeline_latency": _latency_stats(all_pipe_ms, total_pipe_time_s),
        "across_repetitions": {
            "inference_mean_ms_avg": round(statistics.mean(rep_inf_means), 3) if rep_inf_means else None,
            "inference_mean_ms_std": round(statistics.stdev(rep_inf_means), 3) if len(rep_inf_means) >= 2 else 0.0,
            "inference_fps_avg": round(statistics.mean(rep_inf_fps), 2) if rep_inf_fps else None,
            "inference_fps_std": round(statistics.stdev(rep_inf_fps), 2) if len(rep_inf_fps) >= 2 else 0.0,
            "pipeline_fps_avg": round(statistics.mean(rep_pipe_fps), 2) if rep_pipe_fps else None,
            "pipeline_fps_std": round(statistics.stdev(rep_pipe_fps), 2) if len(rep_pipe_fps) >= 2 else 0.0,
        },
        "resources": res_tracker.summary(),
        "inference_errors": inf_errors,
        "repetitions_summary": rep_summaries,
    }


def run_model_benchmark(cfg: BenchmarkConfig) -> Dict[str, Any]:
    """Execute reproducible multi-model YOLO inference and pipeline latency benchmark."""
    random.seed(cfg.seed)
    np.random.seed(cfg.seed)

    exp_id = f"BMK_{datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')}_{uuid.uuid4().hex[:6]}"
    hw = collect_hardware_info()
    video_path = Path(cfg.video_path)
    frames, video_meta = _load_video_frames(video_path, cfg.max_frames, cfg.frame_step)

    model_results = [_benchmark_single_model(m, frames, cfg) for m in cfg.models]
    return {
        "experiment_id": exp_id,
        "experiment_type": "model_performance_benchmark",
        "timestamp_utc": datetime.now(timezone.utc).isoformat(),
        "dataset": {
            "name": cfg.dataset_name,
            "category": cfg.dataset_category,
            "video_path": str(video_path),
            **video_meta,
        },
        "configuration": asdict(cfg),
        "hardware": hw,
        "results": model_results,
        "validity_notes": [
            "yolov8n/s/m measure COCO class 0 person detection; yolov8s-seg measures COCO 60/56/0 table segmentation + context.",
            "Accuracy/mAP is NOT evaluated unless a separate ground-truth annotation file is supplied.",
            "Inference latency isolates YOLO predict(); pipeline latency includes geometry association and temporal FSM updates.",
        ],
    }
