"""Autonomous temporal layout intelligence: table joining, separation, relocation & logical naming.

Converts persistent physical table tracks (`T1`, `T2`, ...) into temporally confirmed logical
restaurant tables (`T1`, `T2`, `T1+T2`, `T1+T2+T3`, ...) using multi-signal geometric and
temporal rules:
- Exact polygon/edge proximity + normalized boundary gap
- Orientation compatibility & collinear lateral alignment (prevents diagonal/corner false merges)
- Coordinated composite detection continuity
- Hysteresis & temporal confirmation windows (no single-frame merges or jitter splits)
- Mandatory sorted `+` naming from original physical identities (e.g. `T1+T2`, `T2+T4`)
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Sequence, Tuple

import cv2
import numpy as np

from .table_tracker import PhysicalTableTrack, _angle_diff_deg, natural_table_sort_key


@dataclass
class LayoutEvent:
    """Audit event emitted whenever the logical table layout changes."""

    event_type: str  # "TABLE_JOINED" | "TABLE_SEPARATED" | "TABLE_MOVED" | "TABLE_DISCOVERED" | "TABLE_REMOVED"
    logical_id: str
    physical_ids: Tuple[str, ...]
    timestamp: float
    reason: str
    camera_id: str = ""


@dataclass
class LogicalTableState:
    """Logical restaurant table derived autonomously from one or more physical tables."""

    logical_id: str  # "T1" or "T1+T2" or "T1+T2+T3"
    physical_ids: Tuple[str, ...]
    camera_id: str
    is_merged: bool
    layout_state: str  # "ACTIVE" | "MERGED" | "SEPARATED" | "MOVED"
    bbox_norm: Tuple[float, float, float, float]
    occupancy_polygon_norm: List[Tuple[float, float]]
    physical_polygons_norm: Dict[str, List[Tuple[float, float]]]
    centroid_norm: Tuple[float, float]
    floor_x: float
    floor_y: float
    floor_w: float
    floor_h: float
    orientation_deg: float
    capacity: int
    confidence: float
    merged_since_ts: Optional[float] = None
    last_changed_ts: float = 0.0
    source_table_ids: Tuple[str, ...] = field(default_factory=tuple)


@dataclass
class PairLinkState:
    pair_key: Tuple[str, str]
    merged: bool = False
    join_candidate_since: Optional[float] = None
    join_obs_count: int = 0
    separate_candidate_since: Optional[float] = None
    separate_obs_count: int = 0
    last_score: float = 0.0
    last_gap_norm: float = 1.0


def _bbox_edge_gap_and_overlap(
    a: PhysicalTableTrack,
    b: PhysicalTableTrack,
) -> Tuple[float, float, float]:
    """Return (nearest_edge_gap_norm, lateral_overlap_ratio, normalized_gap_ratio)."""
    ax1, ay1, ax2, ay2 = a.bbox_norm
    bx1, by1, bx2, by2 = b.bbox_norm

    dx_gap = max(0.0, max(ax1, bx1) - min(ax2, bx2))
    dy_gap = max(0.0, max(ay1, by1) - min(ay2, by2))
    euclid_gap = math.hypot(dx_gap, dy_gap)

    # Also compute exact polygon shortest distance when available
    poly_gap = euclid_gap
    if len(a.polygon_norm) >= 3 and len(b.polygon_norm) >= 3:
        pa = (np.asarray(a.polygon_norm, dtype=np.float32) * 1000.0)
        pb = (np.asarray(b.polygon_norm, dtype=np.float32) * 1000.0)
        min_d = float("inf")
        for pt in pa:
            d = -cv2.pointPolygonTest(pb, (float(pt[0]), float(pt[1])), True)
            if d < min_d:
                min_d = d
        for pt in pb:
            d = -cv2.pointPolygonTest(pa, (float(pt[0]), float(pt[1])), True)
            if d < min_d:
                min_d = d
        poly_gap = max(0.0, min_d / 1000.0)

    edge_gap = min(euclid_gap, poly_gap) if euclid_gap > 0 else poly_gap

    # Lateral overlap perpendicular to the join axis
    x_overlap = max(0.0, min(ax2, bx2) - max(ax1, bx1))
    y_overlap = max(0.0, min(ay2, by2) - max(ay1, by1))
    min_w = max(1e-5, min(ax2 - ax1, bx2 - bx1))
    min_h = max(1e-5, min(ay2 - ay1, by2 - by1))

    if dx_gap >= dy_gap:
        # Side-by-side horizontally -> expect strong Y overlap
        lateral_overlap = y_overlap / min_h
    else:
        # Stacked vertically -> expect strong X overlap
        lateral_overlap = x_overlap / min_w

    ref_dim = max(0.04, min(a.width_norm, a.height_norm, b.width_norm, b.height_norm))
    gap_ratio = edge_gap / ref_dim
    return edge_gap, min(1.0, lateral_overlap), gap_ratio


def _has_intervening_obstacle_or_aisle(
    a: PhysicalTableTrack,
    b: PhysicalTableTrack,
    person_boxes_norm: Sequence[Tuple[float, float, float, float, float]],
    edge_gap: float,
) -> bool:
    """Return True if tables still show an open aisle with a standing passerby separating them."""
    if edge_gap < 0.015:
        return False
    mid_x = 0.5 * (a.centroid_norm[0] + b.centroid_norm[0])
    mid_y = 0.5 * (a.centroid_norm[1] + b.centroid_norm[1])
    for px1, py1, px2, py2, _ in person_boxes_norm:
        pcx = 0.5 * (px1 + px2)
        pcy = 0.5 * (py1 + py2)
        if math.hypot(pcx - mid_x, pcy - mid_y) <= 0.045 and edge_gap >= 0.025:
            return True
    return False


class LayoutStateEngine:
    """Temporally evaluates physical tracks into dynamic logical tables and emits layout events."""

    def __init__(
        self,
        camera_id: str = "cam_default",
        merge_confirm_seconds: float = 2.5,
        separate_confirm_seconds: float = 2.5,
        min_confirm_observations: int = 3,
        join_max_gap_ratio: float = 0.24,
        join_max_gap_norm: float = 0.032,
        separate_min_gap_ratio: float = 0.34,
        separate_min_gap_norm: float = 0.042,
        max_angle_diff_deg: float = 20.0,
        min_lateral_overlap: float = 0.45,
        canvas_width: int = 1000,
        canvas_height: int = 580,
    ) -> None:
        self.camera_id = camera_id
        self.merge_confirm_seconds = merge_confirm_seconds
        self.separate_confirm_seconds = separate_confirm_seconds
        self.min_confirm_observations = max(1, min_confirm_observations)
        self.join_max_gap_ratio = join_max_gap_ratio
        self.join_max_gap_norm = join_max_gap_norm
        self.separate_min_gap_ratio = separate_min_gap_ratio
        self.separate_min_gap_norm = separate_min_gap_norm
        self.max_angle_diff_deg = max_angle_diff_deg
        self.min_lateral_overlap = min_lateral_overlap
        self.canvas_width = canvas_width
        self.canvas_height = canvas_height

        self._pair_states: Dict[Tuple[str, str], PairLinkState] = {}
        self._prev_logical: Dict[str, LogicalTableState] = {}
        self._recent_separated: Dict[str, float] = {}

    def _pair_should_join_signal(
        self,
        a: PhysicalTableTrack,
        b: PhysicalTableTrack,
        person_boxes_norm: Sequence[Tuple[float, float, float, float, float]],
    ) -> Tuple[bool, bool, float, float]:
        """Return (join_evidence, separate_evidence, score, edge_gap)."""
        # Strong composite blob evidence from detector/tracker
        if a.composite_group_hint and a.composite_group_hint == b.composite_group_hint:
            return True, False, 1.0, 0.0

        edge_gap, lateral_overlap, gap_ratio = _bbox_edge_gap_and_overlap(a, b)
        ang_diff = _angle_diff_deg(a.orientation_deg, b.orientation_deg)

        # Separation triggers when physical gap opens clearly beyond hysteresis threshold
        separated_now = (
            (gap_ratio >= self.separate_min_gap_ratio and edge_gap >= self.separate_min_gap_norm)
            or edge_gap >= self.separate_min_gap_norm * 1.45
            or lateral_overlap < 0.20
            or ang_diff > self.max_angle_diff_deg * 1.6
        )

        # Join evidence requires BOTH close boundary gap AND collinear alignment AND no clear aisle/passerby
        close_enough = gap_ratio <= self.join_max_gap_ratio and edge_gap <= self.join_max_gap_norm
        aligned = ang_diff <= self.max_angle_diff_deg and lateral_overlap >= self.min_lateral_overlap
        blocked_aisle = _has_intervening_obstacle_or_aisle(a, b, person_boxes_norm, edge_gap)

        join_now = bool(close_enough and aligned and not blocked_aisle)
        score = max(0.0, 1.0 - gap_ratio) * (0.5 + 0.5 * lateral_overlap) if (close_enough and aligned) else 0.0
        return join_now, separated_now, score, edge_gap

    def _to_floor_coords(self, bbox_norm: Tuple[float, float, float, float]) -> Tuple[float, float, float, float]:
        x1, y1, x2, y2 = bbox_norm
        fx = round(max(2.0, min(88.0, 4.0 + x1 * 90.0)), 1)
        fy = round(max(4.0, min(84.0, 6.0 + y1 * 86.0)), 1)
        fw = round(max(10.0, min(65.0, (x2 - x1) * 90.0)), 1)
        fh = round(max(12.0, min(55.0, (y2 - y1) * 86.0)), 1)
        return fx, fy, fw, fh

    @staticmethod
    def _expand_polygon(poly: Sequence[Tuple[float, float]], scale: float = 1.28, pad: float = 0.028) -> List[Tuple[float, float]]:
        """Convexify and expand tabletop polygon outward to cover occluded seats and fixed chair depth."""
        if len(poly) < 3:
            return list(poly)
        arr = np.asarray(poly, dtype=np.float32) * 1000.0
        hull = cv2.convexHull(arr).reshape(-1, 2) / 1000.0
        pts = [(float(x), float(y)) for x, y in hull]
        if abs(scale - 1.0) < 1e-4 and pad <= 0.0:
            return [(round(x, 5), round(y, 5)) for x, y in pts]
        cx = sum(p[0] for p in pts) / len(pts)
        cy = sum(p[1] for p in pts) / len(pts)
        out: List[Tuple[float, float]] = []
        for px, py in pts:
            dx = px - cx
            dy = py - cy
            norm = (dx * dx + dy * dy) ** 0.5
            ux = (dx / norm) * pad if norm > 1e-6 else 0.0
            uy = (dy / norm) * pad if norm > 1e-6 else 0.0
            nx = max(0.0, min(1.0, cx + dx * scale + ux))
            ny = max(0.0, min(1.0, cy + dy * scale + uy))
            out.append((round(nx, 5), round(ny, 5)))
        return out

    @staticmethod
    def _build_group_polygon(members: Sequence[PhysicalTableTrack]) -> List[Tuple[float, float]]:
        if len(members) == 1:
            return list(members[0].polygon_norm)
        all_pts: List[Tuple[float, float]] = []
        for m in members:
            all_pts.extend(m.polygon_norm)
        arr = (np.asarray(all_pts, dtype=np.float32) * 1000.0)
        hull = cv2.convexHull(arr).reshape(-1, 2) / 1000.0
        return [(round(float(x), 5), round(float(y), 5)) for x, y in hull]

    def update(
        self,
        tracks: Sequence[PhysicalTableTrack],
        now_ts: float,
        person_boxes_norm: Sequence[Tuple[float, float, float, float, float]] = (),
    ) -> Tuple[List[LogicalTableState], List[LayoutEvent]]:
        """Evaluate pairwise join/separation state machine and return current logical tables + new events."""
        by_id = {t.physical_id: t for t in tracks if t.state != "LOST"}
        active_ids = sorted(by_id.keys(), key=natural_table_sort_key)

        # Clean up pair links involving vanished tracks
        valid_pairs = set()
        for idx_i in range(len(active_ids)):
            for idx_j in range(idx_i + 1, len(active_ids)):
                key = (active_ids[idx_i], active_ids[idx_j])
                valid_pairs.add(key)
        for stale_key in list(self._pair_states.keys()):
            if stale_key not in valid_pairs:
                self._pair_states.pop(stale_key, None)

        # Update temporal link state per pair
        for a_id, b_id in valid_pairs:
            ta, tb = by_id[a_id], by_id[b_id]
            pair_st = self._pair_states.setdefault((a_id, b_id), PairLinkState((a_id, b_id)))
            join_sig, sep_sig, score, gap_norm = self._pair_should_join_signal(ta, tb, person_boxes_norm)
            pair_st.last_score = score
            pair_st.last_gap_norm = gap_norm

            if not pair_st.merged:
                if join_sig:
                    if pair_st.join_candidate_since is None:
                        pair_st.join_candidate_since = now_ts
                        pair_st.join_obs_count = 1
                    else:
                        pair_st.join_obs_count += 1
                    elapsed = now_ts - pair_st.join_candidate_since
                    if elapsed >= self.merge_confirm_seconds and pair_st.join_obs_count >= self.min_confirm_observations:
                        pair_st.merged = True
                        pair_st.separate_candidate_since = None
                        pair_st.separate_obs_count = 0
                else:
                    pair_st.join_candidate_since = None
                    pair_st.join_obs_count = 0
            else:
                if sep_sig:
                    if pair_st.separate_candidate_since is None:
                        pair_st.separate_candidate_since = now_ts
                        pair_st.separate_obs_count = 1
                    else:
                        pair_st.separate_obs_count += 1
                    elapsed = now_ts - pair_st.separate_candidate_since
                    if (
                        elapsed >= self.separate_confirm_seconds
                        and pair_st.separate_obs_count >= self.min_confirm_observations
                    ):
                        pair_st.merged = False
                        pair_st.join_candidate_since = None
                        pair_st.join_obs_count = 0
                else:
                    pair_st.separate_candidate_since = None
                    pair_st.separate_obs_count = 0

        # Union-find connected components on confirmed merged edges
        parent = {tid: tid for tid in active_ids}

        def find(x: str) -> str:
            while parent[x] != x:
                parent[x] = parent[parent[x]]
                x = parent[x]
            return x

        def union(x: str, y: str) -> None:
            rx, ry = find(x), find(y)
            if rx != ry:
                if natural_table_sort_key(rx) < natural_table_sort_key(ry):
                    parent[ry] = rx
                else:
                    parent[rx] = ry

        for (a_id, b_id), pst in self._pair_states.items():
            if pst.merged:
                union(a_id, b_id)

        components: Dict[str, List[PhysicalTableTrack]] = {}
        for tid in active_ids:
            components.setdefault(find(tid), []).append(by_id[tid])

        # Prune old separation markers (>8s)
        self._recent_separated = {k: ts for k, ts in self._recent_separated.items() if (now_ts - ts) <= 8.0}

        logical_tables: List[LogicalTableState] = []
        current_by_id: Dict[str, LogicalTableState] = {}

        for members in components.values():
            members_sorted = sorted(members, key=lambda m: natural_table_sort_key(m.physical_id))
            phys_ids = tuple(m.physical_id for m in members_sorted)
            logical_id = "+".join(phys_ids)
            is_merged = len(phys_ids) > 1

            x1 = min(m.bbox_norm[0] for m in members_sorted)
            y1 = min(m.bbox_norm[1] for m in members_sorted)
            x2 = max(m.bbox_norm[2] for m in members_sorted)
            y2 = max(m.bbox_norm[3] for m in members_sorted)
            bbox_norm = (round(x1, 5), round(y1, 5), round(x2, 5), round(y2, 5))

            cx = sum(m.centroid_norm[0] for m in members_sorted) / len(members_sorted)
            cy = sum(m.centroid_norm[1] for m in members_sorted) / len(members_sorted)
            fx, fy, fw, fh = self._to_floor_coords(bbox_norm)
            tight_poly = self._build_group_polygon(members_sorted)
            poly_norm = self._expand_polygon(tight_poly, scale=1.28)
            avg_ang = members_sorted[0].orientation_deg
            total_cap = sum(max(1, m.estimated_seats) for m in members_sorted)
            avg_conf = sum(m.confidence for m in members_sorted) / len(members_sorted)
            source_ids = tuple(m.source_table_id for m in members_sorted if m.source_table_id)

            if is_merged:
                layout_state = "MERGED"
            elif logical_id in self._recent_separated:
                layout_state = "SEPARATED"
            elif any(m.moved_from_origin for m in members_sorted):
                layout_state = "MOVED"
            else:
                layout_state = "ACTIVE"

            prev_entry = self._prev_logical.get(logical_id)
            merged_since = (
                prev_entry.merged_since_ts if (prev_entry and prev_entry.is_merged) else (now_ts if is_merged else None)
            )
            state_obj = LogicalTableState(
                logical_id=logical_id,
                physical_ids=phys_ids,
                camera_id=self.camera_id,
                is_merged=is_merged,
                layout_state=layout_state,
                bbox_norm=bbox_norm,
                occupancy_polygon_norm=poly_norm,
                physical_polygons_norm={m.physical_id: list(m.polygon_norm) for m in members_sorted},
                centroid_norm=(round(cx, 5), round(cy, 5)),
                floor_x=fx,
                floor_y=fy,
                floor_w=fw,
                floor_h=fh,
                orientation_deg=round(avg_ang, 2),
                capacity=total_cap,
                confidence=round(avg_conf, 3),
                merged_since_ts=merged_since,
                last_changed_ts=prev_entry.last_changed_ts if prev_entry else now_ts,
                source_table_ids=source_ids,
            )
            logical_tables.append(state_obj)
            current_by_id[logical_id] = state_obj

        logical_tables.sort(key=lambda l: natural_table_sort_key(l.physical_ids[0]))

        # Compute diff events against previous snapshot
        events: List[LayoutEvent] = []
        prev_ids = set(self._prev_logical.keys())
        curr_ids = set(current_by_id.keys())

        # Detect separations (previous merged logical_id disappeared while its physical_ids split)
        for old_lid in sorted(prev_ids - curr_ids):
            old_obj = self._prev_logical[old_lid]
            if old_obj.is_merged:
                still_present = [pid for pid in old_obj.physical_ids if pid in by_id]
                if len(still_present) >= 2:
                    events.append(
                        LayoutEvent(
                            event_type="TABLE_SEPARATED",
                            logical_id=old_lid,
                            physical_ids=old_obj.physical_ids,
                            timestamp=now_ts,
                            reason=f"Joined table {old_lid} separated back into {', '.join(still_present)}",
                            camera_id=self.camera_id,
                        )
                    )
                    for pid in still_present:
                        self._recent_separated[pid] = now_ts
                        if pid in current_by_id:
                            current_by_id[pid].layout_state = "SEPARATED"
                            current_by_id[pid].last_changed_ts = now_ts

        # Detect newly merged groups & newly discovered tables
        for new_lid in sorted(curr_ids - prev_ids):
            new_obj = current_by_id[new_lid]
            if new_obj.is_merged:
                events.append(
                    LayoutEvent(
                        event_type="TABLE_JOINED",
                        logical_id=new_lid,
                        physical_ids=new_obj.physical_ids,
                        timestamp=now_ts,
                        reason=f"Tables {', '.join(new_obj.physical_ids)} pushed together and confirmed as {new_lid}",
                        camera_id=self.camera_id,
                    )
                )
            elif not any(new_lid in self._prev_logical[o].physical_ids for o in prev_ids):
                events.append(
                    LayoutEvent(
                        event_type="TABLE_DISCOVERED",
                        logical_id=new_lid,
                        physical_ids=new_obj.physical_ids,
                        timestamp=now_ts,
                        reason=f"Autonomously discovered physical table {new_lid}",
                        camera_id=self.camera_id,
                    )
                )

        # Detect significant floor relocation on persistent logical tables
        for lid in sorted(curr_ids & prev_ids):
            old_obj = self._prev_logical[lid]
            new_obj = current_by_id[lid]
            shift = math.hypot(
                new_obj.centroid_norm[0] - old_obj.centroid_norm[0],
                new_obj.centroid_norm[1] - old_obj.centroid_norm[1],
            )
            if shift >= 0.045:
                events.append(
                    LayoutEvent(
                        event_type="TABLE_MOVED",
                        logical_id=lid,
                        physical_ids=new_obj.physical_ids,
                        timestamp=now_ts,
                        reason=f"Table {lid} relocated by {shift:.3f} normalized units",
                        camera_id=self.camera_id,
                    )
                )
                new_obj.last_changed_ts = now_ts

        self._prev_logical = current_by_id
        return logical_tables, events
