"""Persistent physical table identity tracker across frames, motion, and occlusions.

Maintains stable physical table IDs (T1, T2, T3, ...) using optimal bipartite matching on
IoU + normalized distance + size/aspect/orientation similarity + linear motion prediction.
Also handles two critical physical phenomena:
1. Occlusion survival: people/waiters passing or seated briefly covering a tabletop do not
   erase physical identities or spawn duplicate IDs.
2. Composite merged-surface continuity: when T1 and T2 are pushed tightly together and the
   detector starts emitting a single combined table polygon covering both, T1 and T2 are both
   preserved (never creating a bogus T3) and cleanly re-separated when the split reappears.
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass, field
from typing import Dict, Iterable, List, Optional, Sequence, Tuple

import numpy as np

from .table_detector import TableDetection, _box_iou_norm, _containment_ratio


def natural_table_sort_key(table_id: str) -> Tuple[int, str]:
    match = re.match(r"^[A-Za-z]*(\d+)$", table_id.strip())
    if match:
        return (int(match.group(1)), table_id)
    return (10**9, table_id)


def _solve_assignment(cost_matrix: np.ndarray, max_cost: float = 1e6) -> List[Tuple[int, int]]:
    """Optimal minimum-cost bipartite matching (Hungarian O(n^3) in pure Python/NumPy)."""
    n_rows, n_cols = cost_matrix.shape
    if n_rows == 0 or n_cols == 0:
        return []
    dim = max(n_rows, n_cols)
    safe_cost = np.nan_to_num(cost_matrix, nan=max_cost, posinf=max_cost, neginf=0.0)
    pad = np.full((dim, dim), max_cost, dtype=np.float64)
    pad[:n_rows, :n_cols] = safe_cost

    # Classic O(n^3) Jonker-Volgenant / Kuhn-Munkres potential reduction (1-indexed)
    u = np.zeros(dim + 1, dtype=np.float64)
    v = np.zeros(dim + 1, dtype=np.float64)
    p = np.zeros(dim + 1, dtype=np.int64)
    way = np.zeros(dim + 1, dtype=np.int64)

    for i in range(1, dim + 1):
        p[0] = i
        j0 = 0
        minv = np.full(dim + 1, np.inf, dtype=np.float64)
        used = np.zeros(dim + 1, dtype=bool)
        row_idx = i - 1
        while True:
            used[j0] = True
            i0 = int(p[j0])
            delta = np.inf
            j1 = 0
            row_i0 = pad[i0 - 1]
            for j in range(1, dim + 1):
                if not used[j]:
                    cur = row_i0[j - 1] - u[i0] - v[j]
                    if cur < minv[j]:
                        minv[j] = cur
                        way[j] = j0
                    if minv[j] < delta:
                        delta = minv[j]
                        j1 = j
            for j in range(dim + 1):
                if used[j]:
                    u[int(p[j])] += delta
                    v[j] -= delta
                else:
                    minv[j] -= delta
            j0 = j1
            if p[j0] == 0:
                break
        while True:
            j1 = int(way[j0])
            p[j0] = p[j1]
            j0 = j1
            if j0 == 0:
                break

    pairs: List[Tuple[int, int]] = []
    for j in range(1, dim + 1):
        i = int(p[j])
        if 1 <= i <= n_rows and 1 <= j <= n_cols:
            if cost_matrix[i - 1, j - 1] < max_cost * 0.5:
                pairs.append((i - 1, j - 1))
    return pairs


def _angle_diff_deg(a: float, b: float) -> float:
    """Minimum orientation difference modulo 90 degrees for rectangular tables."""
    diff = abs(a - b) % 180.0
    if diff > 90.0:
        diff = 180.0 - diff
    if diff > 45.0:
        # Compare modulo 90 as well for nearly-square tables, keeping true 45-deg max difference
        return min(diff, 90.0 - diff)
    return diff


@dataclass
class PhysicalTableTrack:
    """Persistent state of a physical dining table tracked across frames."""

    physical_id: str
    camera_id: str
    bbox_norm: Tuple[float, float, float, float]
    polygon_norm: List[Tuple[float, float]]
    centroid_norm: Tuple[float, float]
    width_norm: float
    height_norm: float
    area_norm: float
    orientation_deg: float
    confidence: float
    first_seen_ts: float
    last_seen_ts: float
    seen_frames: int = 1
    lost_frames: int = 0
    state: str = "ACTIVE"  # ACTIVE | OCCLUDED | LOST | COMPOSITE_MEMBER
    velocity_xy: Tuple[float, float] = (0.0, 0.0)
    is_moving: bool = False
    moved_from_origin: bool = False
    origin_centroid_norm: Tuple[float, float] = (0.0, 0.0)
    estimated_seats: int = 2
    nearby_chair_count: int = 0
    source_table_id: Optional[str] = None
    composite_group_hint: Tuple[str, ...] = field(default_factory=tuple)

    def __post_init__(self) -> None:
        if self.origin_centroid_norm == (0.0, 0.0):
            self.origin_centroid_norm = self.centroid_norm


@dataclass
class SeedTableSpec:
    """Existing table prior used so tracked IDs align seamlessly with existing T1..Tn layouts."""

    physical_id: str
    bbox_norm: Tuple[float, float, float, float]
    capacity: int = 4
    source_table_id: Optional[str] = None


class TableTracker:
    """Tracks physical restaurant tables over time with stable T1, T2, ... identities."""

    def __init__(
        self,
        camera_id: str = "cam_default",
        seed_tables: Optional[Sequence[SeedTableSpec]] = None,
        min_confirm_frames: int = 2,
        occlusion_grace_seconds: float = 5.0,
        lost_ttl_seconds: float = 25.0,
        ema_alpha: float = 0.42,
        max_match_distance: float = 0.24,
        movement_threshold_norm: float = 0.045,
        enable_unseeded_discovery: bool = True,
        damp_occluded_velocity: bool = True,
        materialize_occluded_seeds: bool = True,
    ) -> None:
        self.camera_id = camera_id
        self.min_confirm_frames = max(1, min_confirm_frames)
        self.occlusion_grace_seconds = occlusion_grace_seconds
        self.lost_ttl_seconds = lost_ttl_seconds
        self.ema_alpha = ema_alpha
        self.max_match_distance = max_match_distance
        self.movement_threshold_norm = movement_threshold_norm
        self.enable_unseeded_discovery = enable_unseeded_discovery
        self.damp_occluded_velocity = damp_occluded_velocity
        self.materialize_occluded_seeds = materialize_occluded_seeds

        self._tracks: Dict[str, PhysicalTableTrack] = {}
        self._candidates: List[Dict[str, object]] = []
        self._seed_specs: List[SeedTableSpec] = list(seed_tables or [])
        self._used_seeds: set[str] = set()
        self._next_id_num: int = self._compute_next_id_num(self._seed_specs)
        self._last_ts: Optional[float] = None
        self._composite_clusters: Dict[Tuple[str, ...], float] = {}

    @staticmethod
    def _compute_next_id_num(seeds: Sequence[SeedTableSpec]) -> int:
        highest = 0
        for s in seeds:
            m = re.match(r"^[Tt](\d+)$", s.physical_id.strip())
            if m:
                highest = max(highest, int(m.group(1)))
        return highest + 1

    def _allocate_physical_id(self, det: TableDetection) -> Tuple[str, Optional[str], int]:
        """Use nearest unused seed T-number if detection matches a pre-configured region, else next Tn."""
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

        while True:
            cand_id = f"T{self._next_id_num}"
            self._next_id_num += 1
            if cand_id not in self._tracks and all(s.physical_id != cand_id for s in self._seed_specs):
                est_seats = self._estimate_seats(det)
                return cand_id, None, est_seats

    @staticmethod
    def _estimate_seats(det: TableDetection) -> int:
        if det.nearby_chair_count >= 2:
            return max(2, min(12, det.nearby_chair_count))
        if det.area_norm >= 0.045:
            return 6
        if det.area_norm >= 0.020:
            return 4
        return 2

    def _association_cost(
        self,
        track: PhysicalTableTrack,
        det: TableDetection,
        dt: float,
    ) -> float:
        # Predicted centroid from smoothed velocity (damped & tightly clamped when damp_occluded_velocity enabled)
        max_step_dt = (0.25 if track.lost_frames > 0 else 0.40) if self.damp_occluded_velocity else 1.5
        proj_dt = min(dt, max_step_dt)
        pred_cx = max(0.0, min(1.0, track.centroid_norm[0] + track.velocity_xy[0] * proj_dt))
        pred_cy = max(0.0, min(1.0, track.centroid_norm[1] + track.velocity_xy[1] * proj_dt))
        dist = math.hypot(det.centroid_norm[0] - pred_cx, det.centroid_norm[1] - pred_cy)
        iou = _box_iou_norm(track.bbox_norm, det.bbox_norm)

        # Gate very far detections unless overlap exists
        if dist > self.max_match_distance and iou < 0.05:
            return 1e9

        area_ratio = max(track.area_norm, det.area_norm) / max(1e-6, min(track.area_norm, det.area_norm))
        # Large area jump (>1.65x) could be a composite merged detection, heavily penalize 1-to-1 match
        size_penalty = max(0.0, (area_ratio - 1.0)) * (0.95 if area_ratio > 1.60 else 0.25)
        angle_diff = _angle_diff_deg(track.orientation_deg, det.orientation_deg) / 45.0
        lost_penalty = min(0.25, track.lost_frames * 0.015)

        return (dist * 3.0) + ((1.0 - iou) * 0.85) + size_penalty + (angle_diff * 0.15) + lost_penalty

    @staticmethod
    def _smooth_polygon(
        old_poly: List[Tuple[float, float]],
        new_poly: List[Tuple[float, float]],
        dx: float,
        dy: float,
        alpha: float,
    ) -> List[Tuple[float, float]]:
        if len(old_poly) == len(new_poly) and len(old_poly) >= 3:
            return [
                (
                    round((1.0 - alpha) * ox + alpha * nx, 5),
                    round((1.0 - alpha) * oy + alpha * ny, 5),
                )
                for (ox, oy), (nx, ny) in zip(old_poly, new_poly)
            ]
        return [(round(x, 5), round(y, 5)) for x, y in new_poly]

    def _update_track_with_detection(
        self,
        track: PhysicalTableTrack,
        det: TableDetection,
        now_ts: float,
        dt: float,
        state: str = "ACTIVE",
        composite_group: Tuple[str, ...] = (),
    ) -> None:
        a = self.ema_alpha
        old_cx, old_cy = track.centroid_norm
        dx = det.centroid_norm[0] - old_cx
        dy = det.centroid_norm[1] - old_cy
        step_dist = math.hypot(dx, dy)
        # Adaptively respond faster when a physical table genuinely moves/relocates
        if step_dist >= 0.02:
            a = min(0.82, max(a, 0.72))
        new_cx = (1.0 - a) * old_cx + a * det.centroid_norm[0]
        new_cy = (1.0 - a) * old_cy + a * det.centroid_norm[1]

        if dt > 0.02:
            inst_vx = dx / dt
            inst_vy = dy / dt
            vx = 0.7 * track.velocity_xy[0] + 0.3 * inst_vx
            vy = 0.7 * track.velocity_xy[1] + 0.3 * inst_vy
            track.velocity_xy = (vx, vy)
            speed = math.hypot(vx, vy)
        else:
            speed = 0.0

        track.bbox_norm = tuple(
            round((1.0 - a) * o + a * n, 5) for o, n in zip(track.bbox_norm, det.bbox_norm)
        )  # type: ignore[assignment]
        track.polygon_norm = self._smooth_polygon(track.polygon_norm, det.polygon_norm, dx, dy, a)
        track.centroid_norm = (round(new_cx, 5), round(new_cy, 5))
        track.width_norm = (1.0 - a) * track.width_norm + a * det.width_norm
        track.height_norm = (1.0 - a) * track.height_norm + a * det.height_norm
        track.area_norm = (1.0 - a) * track.area_norm + a * det.area_norm
        # Smooth circularly-folded orientation
        diff_ang = ((det.orientation_deg - track.orientation_deg + 90.0) % 180.0) - 90.0
        track.orientation_deg = ((track.orientation_deg + a * diff_ang + 90.0) % 180.0) - 90.0
        track.confidence = 0.6 * track.confidence + 0.4 * det.confidence
        track.last_seen_ts = now_ts
        track.seen_frames += 1
        track.lost_frames = 0
        track.state = state
        track.nearby_chair_count = det.nearby_chair_count
        track.composite_group_hint = composite_group

        origin_shift = math.hypot(
            track.centroid_norm[0] - track.origin_centroid_norm[0],
            track.centroid_norm[1] - track.origin_centroid_norm[1],
        )
        track.is_moving = speed > 0.015 or math.hypot(dx, dy) > 0.008
        track.moved_from_origin = origin_shift >= self.movement_threshold_norm

    @staticmethod
    def _split_composite_box_for_tracks(
        det: TableDetection,
        members: Sequence[PhysicalTableTrack],
    ) -> Dict[str, TableDetection]:
        """Partition a merged blob box across its covered physical tracks preserving relative ordering."""
        x1, y1, x2, y2 = det.bbox_norm
        span_x = x2 - x1
        span_y = y2 - y1
        horizontal = span_x >= span_y
        ordered = sorted(
            members,
            key=lambda m: (m.centroid_norm[0] if horizontal else m.centroid_norm[1], natural_table_sort_key(m.physical_id)),
        )
        n = len(ordered)
        out: Dict[str, TableDetection] = {}
        for idx, track in enumerate(ordered):
            if horizontal:
                sx1 = x1 + (span_x * idx) / n
                sx2 = x1 + (span_x * (idx + 1)) / n
                sy1, sy2 = y1, y2
            else:
                sx1, sx2 = x1, x2
                sy1 = y1 + (span_y * idx) / n
                sy2 = y1 + (span_y * (idx + 1)) / n
            sub_poly = [(sx1, sy1), (sx2, sy1), (sx2, sy2), (sx1, sy2)]
            out[track.physical_id] = TableDetection(
                bbox_xyxy=det.bbox_xyxy,
                bbox_norm=(sx1, sy1, sx2, sy2),
                polygon_norm=sub_poly,
                centroid_norm=(0.5 * (sx1 + sx2), 0.5 * (sy1 + sy2)),
                width_norm=max(sx2 - sx1, sy2 - sy1),
                height_norm=min(sx2 - sx1, sy2 - sy1),
                area_norm=(sx2 - sx1) * (sy2 - sy1),
                orientation_deg=det.orientation_deg,
                confidence=det.confidence,
                source="composite_split",
                nearby_chair_count=max(0, det.nearby_chair_count // n),
            )
        return out

    @staticmethod
    def _bbox_overlaps_person(
        bbox_norm: Tuple[float, float, float, float],
        person_boxes_norm: Sequence[Tuple[float, float, float, float, float]],
    ) -> bool:
        tx1, ty1, tx2, ty2 = bbox_norm
        for px1, py1, px2, py2, _ in person_boxes_norm:
            if _box_iou_norm((tx1, ty1, tx2, ty2), (px1, py1, px2, py2)) >= 0.08 or _containment_ratio(
                (tx1, ty1, tx2, ty2), (px1, py1, px2, py2)
            ) >= 0.25:
                return True
        return False

    def _person_occludes_track(
        self,
        track: PhysicalTableTrack,
        person_boxes_norm: Sequence[Tuple[float, float, float, float, float]],
    ) -> bool:
        return self._bbox_overlaps_person(track.bbox_norm, person_boxes_norm)

    def update(
        self,
        detections: Sequence[TableDetection],
        now_ts: float,
        person_boxes_norm: Sequence[Tuple[float, float, float, float, float]] = (),
    ) -> List[PhysicalTableTrack]:
        """Update tracks with current frame table detections and return sorted active/occluded tracks."""
        dt = max(0.01, now_ts - self._last_ts) if self._last_ts is not None else 0.1
        self._last_ts = now_ts
        self._composite_clusters.clear()

        track_ids = sorted(self._tracks.keys(), key=natural_table_sort_key)
        matched_tracks: set[str] = set()
        matched_dets: set[int] = set()

        # Pass 1: Detect composite merged blobs covering >= 2 existing tracks closely
        # (prevents eating T2 or assigning T3 when T1+T2 get merged into one polygon)
        active_candidates = [
            tid for tid in track_ids if (now_ts - self._tracks[tid].last_seen_ts) <= self.occlusion_grace_seconds
        ]
        for d_idx, det in enumerate(detections):
            covered: List[PhysicalTableTrack] = []
            for tid in active_candidates:
                tr = self._tracks[tid]
                if tr.physical_id in matched_tracks:
                    continue
                in_det = _containment_ratio(tr.bbox_norm, det.bbox_norm)
                near_det = _box_iou_norm(tr.bbox_norm, det.bbox_norm)
                if (in_det >= 0.45 or near_det >= 0.22) and det.area_norm >= 1.50 * tr.area_norm:
                    covered.append(tr)
            if len(covered) >= 2:
                # Verify covered tracks don't already each have a clean 1-to-1 detection
                sum_areas = sum(t.area_norm for t in covered)
                if det.area_norm >= 0.72 * sum_areas:
                    group_ids = tuple(sorted((t.physical_id for t in covered), key=natural_table_sort_key))
                    sub_dets = self._split_composite_box_for_tracks(det, covered)
                    for tr in covered:
                        self._update_track_with_detection(
                            tr,
                            sub_dets[tr.physical_id],
                            now_ts,
                            dt,
                            state="COMPOSITE_MEMBER",
                            composite_group=group_ids,
                        )
                        matched_tracks.add(tr.physical_id)
                    matched_dets.add(d_idx)
                    self._composite_clusters[group_ids] = now_ts

        # Pass 2: Optimal Hungarian 1-to-1 matching on remaining tracks and detections
        rem_track_ids = [tid for tid in track_ids if tid not in matched_tracks]
        rem_det_indices = [i for i in range(len(detections)) if i not in matched_dets]

        if rem_track_ids and rem_det_indices:
            cost = np.full((len(rem_track_ids), len(rem_det_indices)), 1e9, dtype=np.float64)
            for r, tid in enumerate(rem_track_ids):
                tr = self._tracks[tid]
                for c, d_idx in enumerate(rem_det_indices):
                    cost[r, c] = self._association_cost(tr, detections[d_idx], dt)
            for r, c in _solve_assignment(cost, max_cost=1e5):
                tid = rem_track_ids[r]
                d_idx = rem_det_indices[c]
                self._update_track_with_detection(
                    self._tracks[tid],
                    detections[d_idx],
                    now_ts,
                    dt,
                    state="ACTIVE",
                    composite_group=(),
                )
                matched_tracks.add(tid)
                matched_dets.add(d_idx)

        # Pass 3: Unmatched tracks -> mark OCCLUDED or LOST (damp stale velocity cleanly)
        expired_ids: List[str] = []
        for tid in track_ids:
            if tid in matched_tracks:
                continue
            tr = self._tracks[tid]
            tr.lost_frames += 1
            tr.composite_group_hint = ()
            if self.damp_occluded_velocity:
                vx, vy = tr.velocity_xy[0] * 0.40, tr.velocity_xy[1] * 0.40
                tr.velocity_xy = (0.0, 0.0) if math.hypot(vx, vy) < 1e-3 else (vx, vy)
            missing_sec = now_ts - tr.last_seen_ts
            occluded = self._person_occludes_track(tr, person_boxes_norm)
            if occluded or missing_sec <= self.occlusion_grace_seconds:
                tr.state = "OCCLUDED"
            elif missing_sec <= self.lost_ttl_seconds:
                tr.state = "LOST"
            else:
                expired_ids.append(tid)

        for tid in expired_ids:
            self._tracks.pop(tid, None)
            self._used_seeds.discard(tid)

        # Pass 4: Candidate confirmation for unmatched detections (sorted left-to-right, top-to-bottom)
        unmatched_dets = sorted(
            [i for i in range(len(detections)) if i not in matched_dets],
            key=lambda i: (round(detections[i].centroid_norm[1], 1), detections[i].centroid_norm[0]),
        )
        next_candidates: List[Dict[str, object]] = []
        used_cand_indices: set[int] = set()

        for d_idx in unmatched_dets:
            det = detections[d_idx]
            if not self.enable_unseeded_discovery and not any(
                _box_iou_norm(det.bbox_norm, s.bbox_norm) >= 0.15 for s in self._seed_specs
            ):
                continue

            # Ignore transient detections heavily overlapped by standing people unless very confident
            person_overlap = any(
                _box_iou_norm(det.bbox_norm, (px1, py1, px2, py2)) > 0.65 and det.confidence < 0.45
                for px1, py1, px2, py2, _ in person_boxes_norm
            )
            if person_overlap:
                continue

            best_cand_idx: Optional[int] = None
            best_dist = 0.14
            for ci, cand in enumerate(self._candidates):
                if ci in used_cand_indices:
                    continue
                cdet = cand["det"]
                assert isinstance(cdet, TableDetection)
                dist = math.hypot(
                    det.centroid_norm[0] - cdet.centroid_norm[0],
                    det.centroid_norm[1] - cdet.centroid_norm[1],
                )
                if dist < best_dist:
                    best_dist = dist
                    best_cand_idx = ci

            if best_cand_idx is not None:
                used_cand_indices.add(best_cand_idx)
                cand = self._candidates[best_cand_idx]
                hits = int(cand["hits"]) + 1  # type: ignore[arg-type]
                first_ts = float(cand["first_ts"])  # type: ignore[arg-type]
            else:
                hits = 1
                first_ts = now_ts

            if hits >= self.min_confirm_frames:
                phys_id, source_id, est_cap = self._allocate_physical_id(det)
                self._tracks[phys_id] = PhysicalTableTrack(
                    physical_id=phys_id,
                    camera_id=self.camera_id,
                    bbox_norm=det.bbox_norm,
                    polygon_norm=list(det.polygon_norm),
                    centroid_norm=det.centroid_norm,
                    width_norm=det.width_norm,
                    height_norm=det.height_norm,
                    area_norm=det.area_norm,
                    orientation_deg=det.orientation_deg,
                    confidence=det.confidence,
                    first_seen_ts=first_ts,
                    last_seen_ts=now_ts,
                    seen_frames=hits,
                    lost_frames=0,
                    state="ACTIVE",
                    estimated_seats=est_cap,
                    nearby_chair_count=det.nearby_chair_count,
                    source_table_id=source_id,
                )
            else:
                next_candidates.append({"det": det, "hits": hits, "first_ts": first_ts, "last_ts": now_ts})

        # Keep recent candidate tracks within 1.5s TTL
        for ci, cand in enumerate(self._candidates):
            if ci not in used_cand_indices and (now_ts - float(cand["last_ts"])) <= 1.5:  # type: ignore[arg-type]
                next_candidates.append(cand)
        self._candidates = next_candidates

        # Optional Pass 5: Materialize configured SeedTableSpec priors when seated guests already
        # occlude the tabletop on startup / early frames (prevents IDF1=0.0 on occupied-at-t0 seeds).
        if self.materialize_occluded_seeds and self._seed_specs:
            for seed in self._seed_specs:
                if seed.physical_id in self._tracks or seed.physical_id in self._used_seeds:
                    continue
                if any(_box_iou_norm(seed.bbox_norm, t.bbox_norm) >= 0.20 for t in self._tracks.values()):
                    continue
                if self._bbox_overlaps_person(seed.bbox_norm, person_boxes_norm):
                    sx1, sy1, sx2, sy2 = seed.bbox_norm
                    sw, sh = max(1e-4, sx2 - sx1), max(1e-4, sy2 - sy1)
                    self._used_seeds.add(seed.physical_id)
                    self._tracks[seed.physical_id] = PhysicalTableTrack(
                        physical_id=seed.physical_id,
                        camera_id=self.camera_id,
                        bbox_norm=seed.bbox_norm,
                        polygon_norm=[(sx1, sy1), (sx2, sy1), (sx2, sy2), (sx1, sy2)],
                        centroid_norm=(0.5 * (sx1 + sx2), 0.5 * (sy1 + sy2)),
                        width_norm=max(sw, sh),
                        height_norm=min(sw, sh),
                        area_norm=sw * sh,
                        orientation_deg=0.0,
                        confidence=0.35,
                        first_seen_ts=now_ts,
                        last_seen_ts=now_ts,
                        seen_frames=1,
                        lost_frames=0,
                        state="OCCLUDED",
                        estimated_seats=seed.capacity,
                        source_table_id=seed.source_table_id,
                    )

        return self.get_visible_tracks()

    def get_visible_tracks(self) -> List[PhysicalTableTrack]:
        """Return ACTIVE, COMPOSITE_MEMBER, and OCCLUDED tracks (excluding expired/LOST)."""
        tracks = [t for t in self._tracks.values() if t.state != "LOST"]
        tracks.sort(key=lambda t: natural_table_sort_key(t.physical_id))
        return tracks

    def get_all_tracks(self) -> List[PhysicalTableTrack]:
        tracks = list(self._tracks.values())
        tracks.sort(key=lambda t: natural_table_sort_key(t.physical_id))
        return tracks

    @property
    def composite_clusters(self) -> Dict[Tuple[str, ...], float]:
        return dict(self._composite_clusters)
