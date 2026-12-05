"""Unit tests for the deterministic Phase 4 synthetic dataset generator and schema extensions."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from cv_engine.evaluation.schema import (  # noqa: E402
    AnnotationValidationError,
    DatasetCategory,
    load_and_validate_dataset,
)
from datasets.synthetic.generator import (  # noqa: E402
    SyntheticRestaurantGenerator,
    build_all_20_scenarios,
    get_scenario_by_id,
)


def _base_valid_payload() -> dict:
    return {
        "dataset_name": "synthetic_schema_unit_test",
        "version": "1.1",
        "category": "synthetic",
        "license_name": "MIT",
        "attribution": "TablePulse AI",
        "source": "SyntheticRestaurantGenerator",
        "frames": [
            {
                "frame_idx": 0,
                "timestamp_s": 0.0,
                "width": 1280,
                "height": 720,
                "people": [
                    {"bbox_norm": [0.2, 0.2, 0.3, 0.4], "track_id": "P1"},
                ],
                "tables": [
                    {
                        "physical_id": "T1",
                        "bbox_norm": [0.25, 0.25, 0.45, 0.45],
                        "polygon_norm": [[0.25, 0.25], [0.45, 0.25], [0.45, 0.45], [0.25, 0.45]],
                    }
                ],
                "occupancy": [{"table_id": "T1", "occupied": True, "people_count": 1}],
                "associations": [{"person_track_id": "P1", "physical_id": "T1"}],
            }
        ],
        "transitions": [],
        "expected_occupancy_transitions": [],
    }


def test_twenty_unique_scenarios_registered() -> None:
    scenarios = build_all_20_scenarios()
    assert len(scenarios) == 20
    ids = [s.scenario_id for s in scenarios]
    assert len(set(ids)) == 20
    assert get_scenario_by_id("S13_table_joining").scenario_id == "S13_table_joining"
    assert get_scenario_by_id("S99_nonexistent") is None


def test_deterministic_generation_and_cli_validator(tmp_path: Path) -> None:
    gen = SyntheticRestaurantGenerator()
    cfg = get_scenario_by_id("S15_repeated_join_and_separation")
    assert cfg is not None

    out_a = gen.generate(cfg, tmp_path / "run_a")
    out_b = gen.generate(cfg, tmp_path / "run_b")

    ann_a = Path(out_a["annotation_path"])
    ann_b = Path(out_b["annotation_path"])
    vid_a = Path(out_a["video_path"])

    assert vid_a.exists() and vid_a.stat().st_size > 1000
    assert ann_a.read_text(encoding="utf-8") == ann_b.read_text(encoding="utf-8")

    ds = load_and_validate_dataset(ann_a, expected_dims=(cfg.width, cfg.height))
    assert ds.category == DatasetCategory.SYNTHETIC
    assert len(ds.frames) == out_a["frames"]
    assert any(tr.event_type == "TABLE_JOINED" for tr in ds.transitions)
    assert any(tr.event_type == "TABLE_SEPARATED" for tr in ds.transitions)

    # Verify CLI validator passes on generated JSON
    proc = subprocess.run(
        [
            sys.executable,
            str(ROOT / "scripts" / "annotations" / "validate_annotations.py"),
            str(ann_a),
            "--width",
            str(cfg.width),
            "--height",
            str(cfg.height),
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr
    parsed = json.loads(proc.stdout)
    assert parsed["valid"] is True
    assert parsed["category"] == "synthetic"
    assert parsed["layout_transitions"] >= 2


def test_schema_rejects_inconsistent_occupancy_associations_and_timestamps(tmp_path: Path) -> None:
    # 1. occupied=False with people_count > 0
    bad_occ = _base_valid_payload()
    bad_occ["frames"][0]["occupancy"] = [{"table_id": "T1", "occupied": False, "people_count": 2}]
    p1 = tmp_path / "bad_occ.json"
    p1.write_text(json.dumps(bad_occ), encoding="utf-8")
    with pytest.raises(AnnotationValidationError, match="occupied=False is inconsistent with people_count=2"):
        load_and_validate_dataset(p1)

    # 2. association referencing unknown person_track_id
    bad_assoc = _base_valid_payload()
    bad_assoc["frames"][0]["associations"] = [{"person_track_id": "UNKNOWN_P", "physical_id": "T1"}]
    p2 = tmp_path / "bad_assoc.json"
    p2.write_text(json.dumps(bad_assoc), encoding="utf-8")
    with pytest.raises(AnnotationValidationError, match="unknown person_track_id"):
        load_and_validate_dataset(p2)

    # 3. transition referencing unknown physical_id
    bad_tr = _base_valid_payload()
    bad_tr["transitions"] = [
        {"event_type": "join", "timestamp_s": 1.0, "physical_ids": ["T1", "T99"], "logical_id": "T1+T99"}
    ]
    p3 = tmp_path / "bad_tr.json"
    p3.write_text(json.dumps(bad_tr), encoding="utf-8")
    with pytest.raises(AnnotationValidationError, match="unknown physical_ids"):
        load_and_validate_dataset(p3)

    # 4. non-monotonic timestamps across frames
    bad_ts = _base_valid_payload()
    bad_ts["frames"][0]["timestamp_s"] = 1.0
    f1 = json.loads(json.dumps(bad_ts["frames"][0]))
    f1["frame_idx"] = 1
    f1["timestamp_s"] = 0.5
    bad_ts["frames"].append(f1)
    p4 = tmp_path / "bad_ts.json"
    p4.write_text(json.dumps(bad_ts), encoding="utf-8")
    with pytest.raises(AnnotationValidationError, match="Timestamps must be ordered"):
        load_and_validate_dataset(p4)
