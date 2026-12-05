"""Validation tests for the Phase 3 CV benchmarking and evaluation framework."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from cv_engine.evaluation.benchmark import BenchmarkConfig, _latency_stats, run_model_benchmark
from cv_engine.evaluation.detection_eval import (
    PredictedBox,
    compute_bbox_iou,
    compute_polygon_iou,
    evaluate_detections,
    summarize_segmentation_polygons,
)
from cv_engine.evaluation.layout_eval import run_layout_evaluation_suite
from cv_engine.evaluation.occupancy_eval import PredictedOccupancySample, evaluate_occupancy_sequence
from cv_engine.evaluation.reporting import render_benchmark_charts, save_experiment_artifacts
from cv_engine.evaluation.schema import (
    AnnotatedDataset,
    AnnotationValidationError,
    DatasetCategory,
    FrameAnnotation,
    OccupancyGT,
    PersonAnnotation,
    TableAnnotation,
    load_and_validate_dataset,
)
from cv_engine.evaluation.tracking_eval import PredictedTrackObservation, evaluate_physical_tracking


def test_annotation_validation_rejects_invalid_and_mismatched_dims(tmp_path: Path) -> None:
    sample = ROOT / "datasets" / "annotations" / "sample_synthetic_example.json"
    ds = load_and_validate_dataset(sample, expected_dims=(1280, 720))
    assert ds.category == DatasetCategory.SYNTHETIC
    assert len(ds.frames) == 2

    # Mismatched frame dimensions rejected
    with pytest.raises(AnnotationValidationError, match="dimension mismatch"):
        load_and_validate_dataset(sample, expected_dims=(1920, 1080))

    # Incomplete annotation rejected
    bad_file = tmp_path / "bad.json"
    bad_file.write_text(json.dumps({"dataset_name": "bad", "frames": []}), encoding="utf-8")
    with pytest.raises(AnnotationValidationError, match="Missing required annotation field"):
        load_and_validate_dataset(bad_file)

    # Out-of-bounds bbox rejected
    bad_box = tmp_path / "bad_box.json"
    bad_box.write_text(
        json.dumps(
            {
                "dataset_name": "b",
                "version": "1",
                "category": "synthetic",
                "license_name": "MIT",
                "attribution": "x",
                "source": "x",
                "frames": [
                    {
                        "frame_idx": 0,
                        "timestamp_s": 0.0,
                        "width": 100,
                        "height": 100,
                        "people": [{"bbox_norm": [0.8, 0.2, 0.5, 0.6]}],
                    }
                ],
            }
        ),
        encoding="utf-8",
    )
    with pytest.raises(AnnotationValidationError, match="invalid normalized bbox"):
        load_and_validate_dataset(bad_box)


def test_detection_math_duplicate_suppression_polygon_iou_and_empty_dataset() -> None:
    # Exact hand-checked IoU: [0,0,0.5,0.5] (area 0.25) vs [0.25,0,0.75,0.5] (area 0.25), inter=0.125, union=0.375 -> 1/3
    iou = compute_bbox_iou((0.0, 0.0, 0.5, 0.5), (0.25, 0.0, 0.75, 0.5))
    assert abs(iou - (1.0 / 3.0)) < 1e-6

    poly_iou = compute_polygon_iou([(0.1, 0.1), (0.5, 0.1), (0.5, 0.5), (0.1, 0.5)], [(0.1, 0.1), (0.5, 0.1), (0.5, 0.5), (0.1, 0.5)])
    assert poly_iou > 0.99

    # Empty dataset handled gracefully
    empty_ds = AnnotatedDataset("empty", "1", DatasetCategory.SYNTHETIC, "MIT", "test", "test", frames=[])
    assert evaluate_detections(empty_ds, [])["status"] == "INSUFFICIENT_DATA"

    # Duplicate detections on same GT: 1 GT box + 2 identical predictions -> 1 TP, 1 FP (precision = 0.5, recall = 1.0)
    ds = AnnotatedDataset(
        "manual",
        "1",
        DatasetCategory.SYNTHETIC,
        "MIT",
        "test",
        "test",
        frames=[
            FrameAnnotation(
                frame_idx=0,
                timestamp_s=0.0,
                width=100,
                height=100,
                people=[PersonAnnotation((0.1, 0.1, 0.4, 0.5))],
                tables=[
                    TableAnnotation(
                        bbox_norm=(0.5, 0.5, 0.8, 0.8),
                        physical_id="T1",
                        polygon_norm=[(0.5, 0.5), (0.8, 0.5), (0.8, 0.8), (0.5, 0.8)],
                    )
                ],
            )
        ],
    )
    preds = [
        PredictedBox(0, (0.1, 0.1, 0.4, 0.5), 0.95, "person"),
        PredictedBox(0, (0.11, 0.1, 0.4, 0.5), 0.75, "person"),
        PredictedBox(0, (0.5, 0.5, 0.8, 0.8), 0.90, "table", ((0.5, 0.5), (0.8, 0.5), (0.8, 0.8), (0.5, 0.8))),
    ]
    res_p = evaluate_detections(ds, preds, target_class="person", iou_threshold=0.50)
    assert res_p["true_positives"] == 1
    assert res_p["false_positives"] == 1
    assert res_p["false_negatives"] == 0
    assert abs(res_p["precision"] - 0.5) < 1e-6
    assert abs(res_p["recall"] - 1.0) < 1e-6
    assert abs(res_p["f1"] - (2.0 / 3.0)) < 1e-3

    seg = summarize_segmentation_polygons(ds, preds)
    assert seg["bbox_evaluation"]["precision"] == 1.0
    assert seg["polygon_evaluation"]["precision"] == 1.0


def test_occupancy_and_tracking_metrics_hand_verified() -> None:
    ds = AnnotatedDataset(
        "seq",
        "1",
        DatasetCategory.SYNTHETIC,
        "MIT",
        "test",
        "test",
        frames=[
            FrameAnnotation(
                0, 0.0, 100, 100,
                tables=[TableAnnotation((0.1, 0.1, 0.3, 0.3), "T1")],
                occupancy=[OccupancyGT("T1", False, 0)],
            ),
            FrameAnnotation(
                1, 1.0, 100, 100,
                tables=[TableAnnotation((0.1, 0.1, 0.3, 0.3), "T1")],
                occupancy=[OccupancyGT("T1", True, 1)],  # GT transition TO_OCCUPIED at t=1.0s
            ),
            FrameAnnotation(
                2, 3.0, 100, 100,
                tables=[],  # Brief occlusion gap in GT observations test; below uses T1 present at f=2 with switch
                occupancy=[OccupancyGT("T1", True, 1)],
            ),
            FrameAnnotation(
                3, 4.0, 100, 100,
                tables=[TableAnnotation((0.1, 0.1, 0.3, 0.3), "T1")],
                occupancy=[OccupancyGT("T1", True, 1)],
            ),
        ],
    )
    occ_preds = [
        PredictedOccupancySample(0, 0.0, "T1", False),
        PredictedOccupancySample(1, 1.0, "T1", False),  # 2s confirmation lag
        PredictedOccupancySample(2, 3.0, "T1", True),
        PredictedOccupancySample(3, 4.0, "T1", True),
    ]
    occ_eval = evaluate_occupancy_sequence(ds, occ_preds)
    assert occ_eval["confusion_matrix"] == {"tp_occupied": 2, "fp_occupied": 0, "tn_vacant": 1, "fn_vacant": 1}
    assert occ_eval["transitions"]["matched_count"] == 1
    assert occ_eval["transitions"]["confirmation_latency_mean_s"] == 2.0  # (3.0 - 1.0)

    # Physical tracking with 1 ID switch (T1 -> T99 at frame 3) over 3 GT observations (f0, f1, f3)
    trk_preds = [
        PredictedTrackObservation(0, 0.0, "T1", (0.1, 0.1, 0.3, 0.3)),
        PredictedTrackObservation(1, 1.0, "T1", (0.1, 0.1, 0.3, 0.3)),
        PredictedTrackObservation(3, 4.0, "T99", (0.1, 0.1, 0.3, 0.3)),
    ]
    trk_eval = evaluate_physical_tracking(ds, trk_preds)
    assert trk_eval["id_switches"] == 1
    # Dominant track T1 matched 2 of 3 observations -> IDF1 = 2*2 / (3+3) = 0.6667
    assert abs(trk_eval["idf1"] - (4.0 / 6.0)) < 1e-3


def test_layout_10_scenarios_benchmark_missing_weights_reproducibility_and_no_overwrite(tmp_path: Path) -> None:
    # 1. Latency helper exactness
    ls = _latency_stats([10.0, 20.0, 30.0, 40.0], 0.1)
    assert ls["mean_ms"] == 25.0 and ls["median_ms"] == 25.0 and ls["fps"] == 40.0

    # 2. All 10 controlled layout join/separation scenarios pass cleanly
    res1 = run_layout_evaluation_suite()
    res2 = run_layout_evaluation_suite()
    assert res1["total_scenarios"] == 10
    assert res1["passed_scenarios"] == 10
    assert res1["scenarios"] == res2["scenarios"]

    # 3. Missing model weight fails gracefully without crashing benchmark runner
    cfg = BenchmarkConfig(
        models=["nonexistent_model_xyz.pt"],
        video_path=str(ROOT / "data" / "test_videos" / "phase4_2_join_separate.mp4"),
        dataset_name="phase4_2_join_separate",
        dataset_category="synthetic",
        max_frames=4,
        repetitions=1,
        warmup_frames=1,
        seed=42,
    )
    bmk = run_model_benchmark(cfg)
    assert bmk["results"][0]["status"] == "MISSING_WEIGHTS"
    assert bmk["hardware"]["python_version"] is not None

    # 4. Unique experiment artifacts written safely and refuse silent overwrite
    bmk["experiment_id"] = "TEST_FIXED_ID"
    out_paths = save_experiment_artifacts(bmk, output_root=tmp_path)
    assert Path(out_paths["json"]).exists()
    assert Path(out_paths["csv"]).exists()
    assert Path(out_paths["markdown"]).exists()
    with pytest.raises(FileExistsError):
        save_experiment_artifacts(bmk, output_root=tmp_path)

    # No charts rendered when 0 valid models ran
    assert render_benchmark_charts(bmk, tmp_path / "charts") == []
