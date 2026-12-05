"""Reproducible CV benchmarking, labelled evaluation, and experiment reporting package."""

from .benchmark import BenchmarkConfig, run_model_benchmark
from .detection_eval import evaluate_detections, summarize_segmentation_polygons
from .hardware import collect_hardware_info
from .layout_eval import run_layout_evaluation_suite, verify_controlled_join_split_video
from .occupancy_eval import evaluate_occupancy_sequence
from .reporting import save_experiment_artifacts, render_benchmark_charts
from .schema import (
    AnnotatedDataset,
    AnnotationValidationError,
    DatasetCategory,
    FrameAnnotation,
    load_and_validate_dataset,
)
from .tracking_eval import evaluate_physical_tracking

__all__ = [
    "AnnotatedDataset",
    "AnnotationValidationError",
    "BenchmarkConfig",
    "DatasetCategory",
    "FrameAnnotation",
    "collect_hardware_info",
    "evaluate_detections",
    "evaluate_occupancy_sequence",
    "evaluate_physical_tracking",
    "load_and_validate_dataset",
    "render_benchmark_charts",
    "run_layout_evaluation_suite",
    "run_model_benchmark",
    "save_experiment_artifacts",
    "summarize_segmentation_polygons",
    "verify_controlled_join_split_video",
]
