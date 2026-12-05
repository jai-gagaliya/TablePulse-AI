#!/usr/bin/env python3
"""Validate TablePulse AI ground-truth annotation JSON files before evaluation."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from cv_engine.evaluation.schema import AnnotationValidationError, load_and_validate_dataset  # noqa: E402


def main() -> None:
    parser = argparse.ArgumentParser(description="Validate TablePulse AI ground-truth JSON annotations")
    parser.add_argument("annotation_file", help="Path to annotation JSON file")
    parser.add_argument("--width", type=int, default=None, help="Optional expected frame width")
    parser.add_argument("--height", type=int, default=None, help="Optional expected frame height")
    args = parser.parse_args()

    dims = (args.width, args.height) if (args.width and args.height) else None
    try:
        ds = load_and_validate_dataset(Path(args.annotation_file), expected_dims=dims)
    except AnnotationValidationError as exc:
        print(json.dumps({"valid": False, "error": str(exc)}, indent=2), file=sys.stderr)
        sys.exit(1)

    print(
        json.dumps(
            {
                "valid": True,
                "dataset_name": ds.dataset_name,
                "version": ds.version,
                "category": ds.category.value,
                "split": ds.split,
                "frame_count": len(ds.frames),
                "person_annotations": sum(len(f.people) for f in ds.frames),
                "table_annotations": sum(len(f.tables) for f in ds.frames),
                "occupancy_labels": sum(len(f.occupancy) for f in ds.frames),
                "layout_transitions": len(ds.transitions),
            },
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
