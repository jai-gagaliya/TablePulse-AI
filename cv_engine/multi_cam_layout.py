"""Multi-camera autonomous table layout reconciliation and physical occupancy attribution.

Supports:
- Independent per-camera TableTracker + LayoutStateEngine pipelines
- Global physical ID uniqueness across disjoint cameras (T1..T4 on cam_1, T5..T8 on cam_2)
- Explicit cross-camera spatial deduplication ONLY when cameras declare shared floor calibration
  (optional 3x3 homography or floor-region overlap metadata)
- Single-camera disconnect resilience (preserves last confirmed layout during transient outage)
- Per-physical-table occupancy breakdown & boundary uncertainty flagging during joins/splits
"""

from __future__ import annotations

import math
import threading
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Sequence, Tuple

from .geometry import OccupancySensitivity, PersonBox, assign_people_to_tables, box_polygon_overlap_ratio, score_person_for_table
from .layout_intelligence import LayoutEvent, LayoutStateEngine, LogicalTableState
from .table_detector import TableDetection, _box_iou_norm
from .table_tracker import (
    PhysicalTableTrack,
    SeedTableSpec,
    TableTracker,
    _angle_diff_deg,
    natural_table_sort_key,
)


@dataclass
class CameraFloorTransform:
    """Optional calibrated projection from a camera's normalized image coords to floor-plan [0..1]."""

    camera_id: str
    offset_x: float = 0.0
    offset_y: float = 0.0
    scale_x: float = 1.0
    scale_y: float = 1.0
    shared_coverage_group: Optional[str] = None  # Only cameras in the same group may deduplicate overlapping views


@dataclass
class PhysicalOccupancyAttribution:
    """Attributes seated people inside a logical table down to constituent physical tables."""

    logical_id: str
    total_people: int
    per_physical_counts: Dict[str, int]
    uncertain: bool
    uncertainty_reason: Optional[str] = None


class _SharedPhysicalIDAllocator:
    """Thread-safe sequential T-number allocator ensuring disjoint cameras never collide on T1."""

    def __init__(self, start_after: int = 0) -> None:
        self._lock = threading.Lock()
        self._next_num = start_after + 1
        self._reserved: set[str] = set()

    def reserve(self, table_id: str) -> None:
        with self._lock:
            self._reserved.add(table_id)
            key = natural_table_sort_key(table_id)
            if key[0] < 10**8 and key[0] >= self._next_num:
                self._next_num = key[0] + 1

    def next_id(self) -> str:
        with self._lock:
            while True:
                cand = f"T{self._next_num}"
                self._next_num += 1
                if cand not in self._reserved:
                    self._reserved.add(cand)
                    return cand


class _AllocatedTableTracker(TableTracker):
    """TableTracker wired to a shared restaurant-wide T-number allocator."""

    def __init__(self, allocator: _SharedPhysicalIDAllocator, **kwargs) -> None:  # type: ignore[no-untyped-def]
        self._shared_allocator = allocator
        super().__init__(**kwargs)
        for seed in self._seed_specs:
            self._shared_allocator.reserve(seed.physical_id)

    def _allocate_physical_id(self, det: TableDetection) -> Tuple[str, Optional[str], int]:
        best_seed: Optional[SeedTableSpec] = None
        best_score = 0.0
        for seed in self._seed_specs:
            if seed.physical_id in self._used_seeds or seed.physical_id in self._tracks:
                continue
            iou = _box_iou_norm(det.bbox_norm, seed.bbox_norm)
            scx = 0.5 * (seed.bbox_norm[0] + seed.bbox_norm[2])
            scy = 0.5 * (seed.bbox_norm[1] + seed.bbox_norm[3])
            dist = math.hypot(det.centroid_norm[0] - scx, det.centroid_norm[1] - scy)
            if iou >= 0.20 or dist <= 0.14:
                score = iou + max(0.0, 0.25 - dist)
                if score > best_score:
                    best_score = score
                    best_seed = seed
        if best_seed is not None:
            self._used_seeds.add(best_seed.physical_id)
            return best_seed.physical_id, best_seed.source_table_id, best_seed.capacity

        return self._shared_allocator.next_id(), None, self._estimate_seats(det)


class MultiCameraLayoutCoordinator:
    """Reconciles autonomous table layouts across 1..N cameras within one restaurant."""

    def __init__(
        self,
        merge_confirm_seconds: float = 2.5,
        separate_confirm_seconds: float = 2.5,
        min_confirm_observations: int = 3,
        dropout_preserve_seconds: float = 30.0,
    ) -> None:
        self._lock = threading.RLock()
        self._allocator = _SharedPhysicalIDAllocator()
        self._trackers: Dict[str, _AllocatedTableTracker] = {}
        self._engines: Dict[str, LayoutStateEngine] = {}
        self._transforms: Dict[str, CameraFloorTransform] = {}
        self._last_camera_logical: Dict[str, List[LogicalTableState]] = {}
        self._last_camera_ts: Dict[str, float] = {}
        self._disconnected_cameras: Dict[str, float] = {}

        self.merge_confirm_seconds = merge_confirm_seconds
        self.separate_confirm_seconds = separate_confirm_seconds
        self.min_confirm_observations = min_confirm_observations
        self.dropout_preserve_seconds = dropout_preserve_seconds

    def register_camera(
        self,
        camera_id: str,
        seed_tables: Optional[Sequence[SeedTableSpec]] = None,
        transform: Optional[CameraFloorTransform] = None,
        min_confirm_frames: int = 2,
    ) -> None:
        with self._lock:
            self._transforms[camera_id] = transform or CameraFloorTransform(camera_id=camera_id)
            self._trackers[camera_id] = _AllocatedTableTracker(
                allocator=self._allocator,
                camera_id=camera_id,
                seed_tables=seed_tables,
                min_confirm_frames=min_confirm_frames,
            )
            self._engines[camera_id] = LayoutStateEngine(
                camera_id=camera_id,
                merge_confirm_seconds=self.merge_confirm_seconds,
                separate_confirm_seconds=self.separate_confirm_seconds,
                min_confirm_observations=self.min_confirm_observations,
            )

    def mark_camera_disconnected(self, camera_id: str, now_ts: float) -> None:
        with self._lock:
            self._disconnected_cameras[camera_id] = now_ts

    def mark_camera_connected(self, camera_id: str) -> None:
        with self._lock:
            self._disconnected_cameras.pop(camera_id, None)

    def process_camera_frame(
        self,
        camera_id: str,
        detections: Sequence[TableDetection],
        now_ts: float,
        person_boxes_norm: Sequence[Tuple[float, float, float, float, float]] = (),
    ) -> Tuple[List[LogicalTableState], List[LayoutEvent]]:
        """Process one camera's table detections and return that camera's updated logical layout + events."""
        with self._lock:
            if camera_id not in self._trackers:
                self.register_camera(camera_id)
            self._disconnected_cameras.pop(camera_id, None)
            tracks = self._trackers[camera_id].update(
                detections,
                now_ts=now_ts,
                person_boxes_norm=person_boxes_norm,
            )
            logical, events = self._engines[camera_id].update(
                tracks,
                now_ts=now_ts,
                person_boxes_norm=person_boxes_norm,
            )
            self._last_camera_logical[camera_id] = logical
            self._last_camera_ts[camera_id] = now_ts
            return logical, events

    def _project_logical_to_floor(self, lt: LogicalTableState) -> LogicalTableState:
        tf = self._transforms.get(lt.camera_id)
        if not tf or (
            tf.offset_x == 0.0 and tf.offset_y == 0.0 and tf.scale_x == 1.0 and tf.scale_y == 1.0
        ):
            return lt
        x1 = max(0.0, min(1.0, tf.offset_x + lt.bbox_norm[0] * tf.scale_x))
        y1 = max(0.0, min(1.0, tf.offset_y + lt.bbox_norm[1] * tf.scale_y))
        x2 = max(x1 + 0.01, min(1.0, tf.offset_x + lt.bbox_norm[2] * tf.scale_x))
        y2 = max(y1 + 0.01, min(1.0, tf.offset_y + lt.bbox_norm[3] * tf.scale_y))
        fx = round(max(2.0, min(88.0, 4.0 + x1 * 90.0)), 1)
        fy = round(max(4.0, min(84.0, 6.0 + y1 * 86.0)), 1)
        fw = round(max(10.0, min(65.0, (x2 - x1) * 90.0)), 1)
        fh = round(max(12.0, min(55.0, (y2 - y1) * 86.0)), 1)
        return LogicalTableState(
            logical_id=lt.logical_id,
            physical_ids=lt.physical_ids,
            camera_id=lt.camera_id,
            is_merged=lt.is_merged,
            layout_state=lt.layout_state,
            bbox_norm=(x1, y1, x2, y2),
            occupancy_polygon_norm=lt.occupancy_polygon_norm,
            physical_polygons_norm=lt.physical_polygons_norm,
            centroid_norm=(0.5 * (x1 + x2), 0.5 * (y1 + y2)),
            floor_x=fx,
            floor_y=fy,
            floor_w=fw,
            floor_h=fh,
            orientation_deg=lt.orientation_deg,
            capacity=lt.capacity,
            confidence=lt.confidence,
            merged_since_ts=lt.merged_since_ts,
            last_changed_ts=lt.last_changed_ts,
            source_table_ids=lt.source_table_ids,
        )

    def get_unified_layout(self, now_ts: Optional[float] = None) -> List[LogicalTableState]:
        """Combine layouts across all active/grace-preserved cameras with explicit-group deduplication only."""
        with self._lock:
            combined: List[LogicalTableState] = []
            for cam_id, tables in self._last_camera_logical.items():
                disc_ts = self._disconnected_cameras.get(cam_id)
                if disc_ts is not None and now_ts is not None:
                    if (now_ts - disc_ts) > self.dropout_preserve_seconds:
                        continue
                for lt in tables:
                    combined.append(self._project_logical_to_floor(lt))

            # Explicit cross-camera deduplication ONLY within declared shared_coverage_group
            deduped: List[LogicalTableState] = []
            for cand in sorted(combined, key=lambda l: l.confidence, reverse=True):
                cand_group = self._transforms.get(cand.camera_id, CameraFloorTransform(cand.camera_id)).shared_coverage_group
                duplicate = False
                if cand_group:
                    for existing in deduped:
                        ex_group = self._transforms.get(
                            existing.camera_id, CameraFloorTransform(existing.camera_id)
                        ).shared_coverage_group
                        if (
                            existing.camera_id != cand.camera_id
                            and ex_group == cand_group
                            and _box_iou_norm(existing.bbox_norm, cand.bbox_norm) >= 0.42
                            and _angle_diff_deg(existing.orientation_deg, cand.orientation_deg) <= 20.0
                        ):
                            duplicate = True
                            break
                if not duplicate:
                    deduped.append(cand)

            deduped.sort(key=lambda l: natural_table_sort_key(l.physical_ids[0]))
            return deduped

    def get_physical_tracks(self, camera_id: str) -> List[PhysicalTableTrack]:
        with self._lock:
            tracker = self._trackers.get(camera_id)
            return tracker.get_visible_tracks() if tracker else []


def attribute_physical_occupancy(
    logical_table: LogicalTableState,
    people: Sequence[PersonBox],
    sensitivity: OccupancySensitivity = OccupancySensitivity.BALANCED,
) -> PhysicalOccupancyAttribution:
    """Break down occupancy per underlying physical table and flag boundary uncertainty."""
    phys_items = list(logical_table.physical_polygons_norm.items())
    if not phys_items:
        return PhysicalOccupancyAttribution(
            logical_id=logical_table.logical_id,
            total_people=0,
            per_physical_counts={},
            uncertain=False,
        )

    counts: Dict[str, int] = {pid: 0 for pid, _ in phys_items}
    if not people:
        return PhysicalOccupancyAttribution(
            logical_id=logical_table.logical_id,
            total_people=0,
            per_physical_counts=counts,
            uncertain=False,
        )

    poly_map = {pid: pts for pid, pts in phys_items}
    assignments = assign_people_to_tables(
        people=people,
        table_polygons=poly_map,
        min_overlap_ratio=0.18,
        sensitivity=sensitivity,
        posture_filter=True,
    )

    total = 0
    uncertain = False
    reason: Optional[str] = None
    for pid, matched_people in assignments.items():
        counts[pid] = len(matched_people)
        total += len(matched_people)

    # Check if any person sits inside the merged table across the physical seam
    if len(phys_items) > 1:
        merged_seated = [
            p
            for p in people
            if score_person_for_table(
                p,
                logical_table.occupancy_polygon_norm,
                min_overlap_ratio=0.18,
                sensitivity=sensitivity,
                posture_filter=True,
            )
            > 0.0
        ]
        if len(merged_seated) > total:
            total = len(merged_seated)
            uncertain = True
            reason = "Guest seated directly across seam between merged physical tables"
        elif total > 0:
            for p in merged_seated:
                overlapping_pids = sum(
                    1 for _, poly in phys_items if box_polygon_overlap_ratio(p, poly) >= 0.12
                )
                if overlapping_pids >= 2:
                    uncertain = True
                    reason = "Guest seated near seam between merged physical tables"
                    break

    return PhysicalOccupancyAttribution(
        logical_id=logical_table.logical_id,
        total_people=total,
        per_physical_counts=counts,
        uncertain=uncertain,
        uncertainty_reason=reason,
    )
