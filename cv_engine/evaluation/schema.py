"""Standardised annotation, configuration, and experiment result schemas."""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from enum import Enum
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple


class DatasetCategory(str, Enum):
    SYNTHETIC = "synthetic"
    UNLABELLED_REAL = "unlabelled_real"
    LABELLED_REAL = "labelled_real"


class AnnotationValidationError(ValueError):
    """Raised when an annotation file fails schema or geometric integrity checks."""


@dataclass(frozen=True)
class PersonAnnotation:
    bbox_norm: Tuple[float, float, float, float]
    track_id: Optional[str] = None
    posture: Optional[str] = None  # "seated" | "standing" | None


@dataclass(frozen=True)
class TableAnnotation:
    bbox_norm: Tuple[float, float, float, float]
    physical_id: str
    polygon_norm: List[Tuple[float, float]] = field(default_factory=list)
    logical_group_id: Optional[str] = None


@dataclass(frozen=True)
class OccupancyGT:
    table_id: str
    occupied: bool
    people_count: int = 0


@dataclass(frozen=True)
class PersonTableAssociationGT:
    person_track_id: str
    physical_id: str
    logical_group_id: Optional[str] = None


@dataclass(frozen=True)
class LayoutTransitionGT:
    event_type: str  # "TABLE_JOINED" | "TABLE_SEPARATED" | "TABLE_MOVED"
    timestamp_s: float
    physical_ids: Tuple[str, ...]
    logical_id: str
    frame_idx: Optional[int] = None


@dataclass(frozen=True)
class OccupancyTransitionGT:
    table_id: str
    event_type: str  # "TO_OCCUPIED" | "TO_VACANT"
    timestamp_s: float
    frame_idx: Optional[int] = None


@dataclass
class FrameAnnotation:
    frame_idx: int
    timestamp_s: float
    width: int
    height: int
    people: List[PersonAnnotation] = field(default_factory=list)
    tables: List[TableAnnotation] = field(default_factory=list)
    occupancy: List[OccupancyGT] = field(default_factory=list)
    associations: List[PersonTableAssociationGT] = field(default_factory=list)


@dataclass
class AnnotatedDataset:
    dataset_name: str
    version: str
    category: DatasetCategory
    license_name: str
    attribution: str
    source: str
    split: str = "eval"
    frames: List[FrameAnnotation] = field(default_factory=list)
    transitions: List[LayoutTransitionGT] = field(default_factory=list)
    expected_occupancy_transitions: List[OccupancyTransitionGT] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


def _validate_bbox_norm(bbox: Sequence[Any], label: str, frame_idx: int) -> Tuple[float, float, float, float]:
    if not isinstance(bbox, (list, tuple)) or len(bbox) != 4:
        raise AnnotationValidationError(f"Frame {frame_idx} {label}: bbox_norm must have 4 numbers.")
    try:
        x1, y1, x2, y2 = (float(bbox[0]), float(bbox[1]), float(bbox[2]), float(bbox[3]))
    except (TypeError, ValueError) as exc:
        raise AnnotationValidationError(f"Frame {frame_idx} {label}: bbox_norm values must be numeric.") from exc
    if not (0.0 <= x1 < x2 <= 1.0 and 0.0 <= y1 < y2 <= 1.0):
        raise AnnotationValidationError(
            f"Frame {frame_idx} {label}: invalid normalized bbox {(x1, y1, x2, y2)} (expected 0 <= min < max <= 1)."
        )
    return (x1, y1, x2, y2)


def _normalize_box_from_raw(item: Dict[str, Any], width: int, height: int, label: str, frame_idx: int) -> Tuple[float, float, float, float]:
    if "bbox_norm" in item:
        return _validate_bbox_norm(item["bbox_norm"], label, frame_idx)
    if "bbox_xyxy" in item:
        raw = item["bbox_xyxy"]
        if not isinstance(raw, (list, tuple)) or len(raw) != 4:
            raise AnnotationValidationError(f"Frame {frame_idx} {label}: bbox_xyxy must have 4 numbers.")
        if width <= 0 or height <= 0:
            raise AnnotationValidationError(f"Frame {frame_idx} {label}: frame width/height must be positive for pixel boxes.")
        x1, y1, x2, y2 = (float(raw[0]) / width, float(raw[1]) / height, float(raw[2]) / width, float(raw[3]) / height)
        return _validate_bbox_norm((x1, y1, x2, y2), label, frame_idx)
    raise AnnotationValidationError(f"Frame {frame_idx} {label}: missing bbox_norm or bbox_xyxy.")


def load_and_validate_dataset(path: Path, expected_dims: Optional[Tuple[int, int]] = None) -> AnnotatedDataset:
    """Load and strictly validate a ground-truth annotation JSON file."""
    target = Path(path)
    if not target.exists():
        raise AnnotationValidationError(f"Annotation file not found: {target}")
    try:
        raw = json.loads(target.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise AnnotationValidationError(f"Invalid JSON in {target}: {exc}") from exc

    if not isinstance(raw, dict):
        raise AnnotationValidationError("Annotation root must be a JSON object.")

    for req in ("dataset_name", "version", "category", "license_name", "attribution", "source", "frames"):
        if req not in raw:
            raise AnnotationValidationError(f"Missing required annotation field '{req}'.")

    try:
        category = DatasetCategory(str(raw["category"]))
    except ValueError as exc:
        raise AnnotationValidationError(
            f"Invalid dataset category '{raw['category']}'. Must be one of {[c.value for c in DatasetCategory]}."
        ) from exc

    frames_raw = raw["frames"]
    if not isinstance(frames_raw, list):
        raise AnnotationValidationError("'frames' must be a list.")

    seen_indices: set[int] = set()
    frames: List[FrameAnnotation] = []
    for item in frames_raw:
        if not isinstance(item, dict):
            raise AnnotationValidationError("Each entry in 'frames' must be an object.")
        for rf in ("frame_idx", "timestamp_s", "width", "height"):
            if rf not in item:
                raise AnnotationValidationError(f"Frame missing required field '{rf}'.")
        fidx = int(item["frame_idx"])
        ts = float(item["timestamp_s"])
        w = int(item["width"])
        h = int(item["height"])
        if fidx < 0 or ts < 0.0 or w <= 0 or h <= 0:
            raise AnnotationValidationError(f"Frame {fidx}: negative index/timestamp or non-positive dimensions.")
        if fidx in seen_indices:
            raise AnnotationValidationError(f"Duplicate frame_idx {fidx} in annotation file.")
        seen_indices.add(fidx)
        if expected_dims is not None and (w, h) != expected_dims:
            raise AnnotationValidationError(
                f"Frame {fidx} dimension mismatch: annotation declares {w}x{h}, video/expected is {expected_dims[0]}x{expected_dims[1]}."
            )

        people: List[PersonAnnotation] = []
        for p in item.get("people", []):
            if not isinstance(p, dict):
                raise AnnotationValidationError(f"Frame {fidx}: person entry must be an object.")
            box = _normalize_box_from_raw(p, w, h, "person", fidx)
            people.append(
                PersonAnnotation(
                    bbox_norm=box,
                    track_id=p.get("track_id"),
                    posture=p.get("posture"),
                )
            )

        tables: List[TableAnnotation] = []
        for t in item.get("tables", []):
            if not isinstance(t, dict) or not t.get("physical_id"):
                raise AnnotationValidationError(f"Frame {fidx}: table entry requires 'physical_id'.")
            box = _normalize_box_from_raw(t, w, h, f"table {t['physical_id']}", fidx)
            poly_pts: List[Tuple[float, float]] = []
            for pt in t.get("polygon_norm", []):
                if not isinstance(pt, (list, tuple)) or len(pt) != 2:
                    raise AnnotationValidationError(f"Frame {fidx} table {t['physical_id']}: invalid polygon vertex.")
                px, py = float(pt[0]), float(pt[1])
                if not (0.0 <= px <= 1.0 and 0.0 <= py <= 1.0):
                    raise AnnotationValidationError(f"Frame {fidx} table {t['physical_id']}: polygon point out of [0,1].")
                poly_pts.append((px, py))
            tables.append(
                TableAnnotation(
                    bbox_norm=box,
                    physical_id=str(t["physical_id"]),
                    polygon_norm=poly_pts,
                    logical_group_id=t.get("logical_group_id"),
                )
            )

        occ_list: List[OccupancyGT] = []
        for o in item.get("occupancy", []):
            if not isinstance(o, dict) or not o.get("table_id") or "occupied" not in o:
                raise AnnotationValidationError(f"Frame {fidx}: occupancy entry requires 'table_id' and 'occupied'.")
            occ_bool = bool(o["occupied"])
            occ_cnt = int(o.get("people_count", 0))
            if not occ_bool and occ_cnt > 0:
                raise AnnotationValidationError(
                    f"Frame {fidx} occupancy '{o['table_id']}': occupied=False is inconsistent with people_count={occ_cnt}."
                )
            occ_list.append(OccupancyGT(table_id=str(o["table_id"]), occupied=occ_bool, people_count=occ_cnt))

        assoc_list: List[PersonTableAssociationGT] = []
        valid_p_ids = {p.track_id for p in people if p.track_id}
        valid_t_ids = {t.physical_id for t in tables}
        for a in item.get("associations", []):
            if not isinstance(a, dict) or not a.get("person_track_id") or not a.get("physical_id"):
                raise AnnotationValidationError(f"Frame {fidx}: association requires 'person_track_id' and 'physical_id'.")
            pid_p = str(a["person_track_id"])
            pid_t = str(a["physical_id"])
            if valid_p_ids and pid_p not in valid_p_ids:
                raise AnnotationValidationError(f"Frame {fidx}: association references unknown person_track_id '{pid_p}'.")
            if valid_t_ids and pid_t not in valid_t_ids:
                raise AnnotationValidationError(f"Frame {fidx}: association references unknown physical_id '{pid_t}'.")
            assoc_list.append(
                PersonTableAssociationGT(
                    person_track_id=pid_p,
                    physical_id=pid_t,
                    logical_group_id=a.get("logical_group_id"),
                )
            )

        frames.append(
            FrameAnnotation(
                frame_idx=fidx,
                timestamp_s=ts,
                width=w,
                height=h,
                people=people,
                tables=tables,
                occupancy=occ_list,
                associations=assoc_list,
            )
        )

    # Ensure frames were not out-of-order with timestamps decreasing
    frames.sort(key=lambda f: f.frame_idx)
    for idx_f in range(1, len(frames)):
        if frames[idx_f].timestamp_s < frames[idx_f - 1].timestamp_s:
            raise AnnotationValidationError(
                f"Timestamps must be ordered: frame {frames[idx_f].frame_idx} ({frames[idx_f].timestamp_s}s) < frame {frames[idx_f - 1].frame_idx} ({frames[idx_f - 1].timestamp_s}s)."
            )

    all_physical_ids = {t.physical_id for f in frames for t in f.tables}
    transitions: List[LayoutTransitionGT] = []
    for tr in raw.get("transitions", []):
        if not isinstance(tr, dict):
            raise AnnotationValidationError("Transition entry must be an object.")
        for rf in ("event_type", "timestamp_s", "physical_ids", "logical_id"):
            if rf not in tr:
                raise AnnotationValidationError(f"Transition missing '{rf}'.")
        pids = tuple(str(pid) for pid in tr["physical_ids"])
        if all_physical_ids:
            unknown = [p for p in pids if p not in all_physical_ids]
            if unknown:
                raise AnnotationValidationError(f"Transition references unknown physical_ids {unknown}.")
        transitions.append(
            LayoutTransitionGT(
                event_type=str(tr["event_type"]),
                timestamp_s=float(tr["timestamp_s"]),
                physical_ids=pids,
                logical_id=str(tr["logical_id"]),
                frame_idx=int(tr["frame_idx"]) if tr.get("frame_idx") is not None else None,
            )
        )

    occ_transitions: List[OccupancyTransitionGT] = []
    for ot in raw.get("expected_occupancy_transitions", []):
        if not isinstance(ot, dict):
            raise AnnotationValidationError("expected_occupancy_transitions entry must be an object.")
        for rf in ("table_id", "event_type", "timestamp_s"):
            if rf not in ot:
                raise AnnotationValidationError(f"Occupancy transition missing '{rf}'.")
        occ_transitions.append(
            OccupancyTransitionGT(
                table_id=str(ot["table_id"]),
                event_type=str(ot["event_type"]),
                timestamp_s=float(ot["timestamp_s"]),
                frame_idx=int(ot["frame_idx"]) if ot.get("frame_idx") is not None else None,
            )
        )

    return AnnotatedDataset(
        dataset_name=str(raw["dataset_name"]),
        version=str(raw["version"]),
        category=category,
        license_name=str(raw["license_name"]),
        attribution=str(raw["attribution"]),
        source=str(raw["source"]),
        split=str(raw.get("split", "eval")),
        frames=frames,
        transitions=transitions,
        expected_occupancy_transitions=occ_transitions,
    )
