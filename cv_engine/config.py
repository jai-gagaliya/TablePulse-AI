"""Configuration for the Computer Vision Engine."""

from __future__ import annotations

import os
from dataclasses import dataclass


@dataclass
class CVConfig:
    model_name: str = os.getenv("CV_YOLO_MODEL", "yolov8s.pt")
    confidence_threshold: float = float(os.getenv("CV_CONFIDENCE_THRESHOLD", "0.40"))
    occupy_confirm_seconds: float = float(os.getenv("CV_OCCUPY_CONFIRM_SECONDS", "5.0"))
    vacate_confirm_seconds: float = float(os.getenv("CV_VACATE_CONFIRM_SECONDS", "12.0"))
    grace_period_seconds: float = float(os.getenv("CV_GRACE_PERIOD_SECONDS", "6.0"))
    confirm_grace_seconds: float = float(
        os.getenv("CV_CONFIRM_GRACE_SECONDS", os.getenv("CV_GRACE_PERIOD_SECONDS", "6.0"))
    )
    target_fps: float = float(os.getenv("CV_TARGET_FPS", "4.0"))
    min_overlap_ratio: float = float(os.getenv("CV_MIN_OVERLAP_RATIO", "0.24"))
    occupancy_sensitivity: str = os.getenv("CV_OCCUPANCY_SENSITIVITY", "balanced")
    posture_filter_enabled: bool = os.getenv("CV_POSTURE_FILTER", "true").lower() in {"1", "true", "yes"}
    autonomous_layout_enabled: bool = os.getenv("CV_AUTONOMOUS_LAYOUT", "true").lower() in {"1", "true", "yes"}
    table_model_name: str = os.getenv("CV_TABLE_MODEL", "yolov8s-seg.pt")
    table_confidence_threshold: float = float(os.getenv("CV_TABLE_CONFIDENCE", "0.24"))
    layout_scan_interval_seconds: float = float(os.getenv("CV_LAYOUT_SCAN_INTERVAL", "0.75"))
    backend_url: str = os.getenv("BACKEND_URL", "http://127.0.0.1:8000")
    cv_ingest_token: str = os.getenv("CV_INGEST_TOKEN", "")
