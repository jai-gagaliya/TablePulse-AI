"""Geometric association between YOLO person detections and normalized table ROI polygons.

Supports:
- Arbitrary convex and non-convex (L-shaped, U-shaped, concave) table ROIs via OpenCV polygon masks.
- 1-to-1 person-to-table assignment across all ROIs in a camera view (prevents tight-aisle double counting).
- Inner seated-core vs outer perimeter + posture-aware filtering to reject waiters standing beside tables.
- Partially obstructed tables and edge-of-FOV seated guests.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from enum import Enum
from typing import Dict, List, Sequence, Tuple

import cv2
import numpy as np

Point = Tuple[float, float]


class OccupancySensitivity(str, Enum):
    STRICT = "strict"
    BALANCED = "balanced"
    HIGH = "high"


@dataclass(frozen=True)
class PersonBox:
    """Normalized [0..1] person bounding box from YOLO."""

    x1: float
    y1: float
    x2: float
    y2: float
    confidence: float

    @property
    def width(self) -> float:
        return max(0.0, self.x2 - self.x1)

    @property
    def height(self) -> float:
        return max(0.0, self.y2 - self.y1)

    @property
    def area(self) -> float:
        return self.width * self.height

    @property
    def aspect_ratio(self) -> float:
        """Height / width ratio (>2.1 typically indicates full-body standing posture)."""
        if self.width <= 1e-6:
            return 0.0
        return self.height / self.width

    @property
    def center(self) -> Point:
        return ((self.x1 + self.x2) * 0.5, (self.y1 + self.y2) * 0.5)

    @property
    def upper_torso_point(self) -> Point:
        """Useful when lower body is occluded by table or chairs."""
        return ((self.x1 + self.x2) * 0.5, self.y1 + 0.35 * self.height)

    @property
    def seated_hip_point(self) -> Point:
        return ((self.x1 + self.x2) * 0.5, self.y1 + 0.65 * self.height)

    @property
    def foot_point(self) -> Point:
        return ((self.x1 + self.x2) * 0.5, self.y2)

    def to_list(self) -> List[float]:
        return [
            round(self.x1, 4),
            round(self.y1, 4),
            round(self.x2, 4),
            round(self.y2, 4),
            round(self.confidence, 3),
        ]


def point_in_polygon(pt: Point, polygon: Sequence[Point]) -> bool:
    """Ray-casting point-in-polygon test in normalized 2D coordinates (works on non-convex polygons)."""
    if len(polygon) < 3:
        return False
    x, y = pt
    inside = False
    n = len(polygon)
    j = n - 1
    for i in range(n):
        xi, yi = polygon[i]
        xj, yj = polygon[j]
        intersects = ((yi > y) != (yj > y)) and (x < (xj - xi) * (y - yi) / ((yj - yi) or 1e-12) + xi)
        if intersects:
            inside = not inside
        j = i
    return inside


def polygon_centroid(polygon: Sequence[Point]) -> Point:
    """Compute polygon centroid (or vertex average fallback for degenerate shapes)."""
    if not polygon:
        return (0.0, 0.0)
    n = len(polygon)
    signed_area = 0.0
    cx = 0.0
    cy = 0.0
    for i in range(n):
        x0, y0 = polygon[i]
        x1, y1 = polygon[(i + 1) % n]
        cross = x0 * y1 - x1 * y0
        signed_area += cross
        cx += (x0 + x1) * cross
        cy += (y0 + y1) * cross
    signed_area *= 0.5
    if abs(signed_area) < 1e-9:
        return (sum(p[0] for p in polygon) / n, sum(p[1] for p in polygon) / n)
    return (cx / (6.0 * signed_area), cy / (6.0 * signed_area))


def shrink_polygon_toward_centroid(polygon: Sequence[Point], scale: float = 0.72) -> List[Point]:
    """Build an inner seated-core polygon scaled toward the table polygon's centroid."""
    if len(polygon) < 3:
        return list(polygon)
    cx, cy = polygon_centroid(polygon)
    s = max(0.2, min(1.0, scale))
    return [(cx + (px - cx) * s, cy + (py - cy) * s) for px, py in polygon]


def polygon_area(poly: Sequence[Point]) -> float:
    if len(poly) < 3:
        return 0.0
    area = 0.0
    for i in range(len(poly)):
        x1, y1 = poly[i]
        x2, y2 = poly[(i + 1) % len(poly)]
        area += x1 * y2 - x2 * y1
    return abs(area) * 0.5


def box_polygon_overlap_ratio(box: PersonBox, polygon: Sequence[Point], grid_size: int = 64) -> float:
    """
    Return exact fraction [0..1] of the person's bounding box covered by `polygon`.
    Uses OpenCV polygon rasterization inside the person bounding box so both convex
    and non-convex (L-shaped, U-shaped, concave) polygons are handled accurately.
    """
    if box.area <= 1e-9 or box.width <= 1e-6 or box.height <= 1e-6 or len(polygon) < 3:
        return 0.0
    if not all(math.isfinite(v) for v in (box.x1, box.y1, box.x2, box.y2)):
        return 0.0

    bw = box.width
    bh = box.height
    pxs = [p[0] for p in polygon]
    pys = [p[1] for p in polygon]
    if box.x2 <= min(pxs) or box.x1 >= max(pxs) or box.y2 <= min(pys) or box.y1 >= max(pys):
        return 0.0

    pts = np.array(
        [
            [
                int(round(((px - box.x1) / bw) * (grid_size - 1))),
                int(round(((py - box.y1) / bh) * (grid_size - 1))),
            ]
            for px, py in polygon
        ],
        dtype=np.int32,
    )
    mask = np.zeros((grid_size, grid_size), dtype=np.uint8)
    cv2.fillPoly(mask, [pts], 1)
    return float(np.count_nonzero(mask)) / float(grid_size * grid_size)


def _sensitivity_thresholds(sensitivity: OccupancySensitivity) -> Tuple[float, float, float]:
    """Return (core_scale, min_edge_overlap, strong_overlap) for the chosen sensitivity."""
    if sensitivity == OccupancySensitivity.STRICT:
        return 0.65, 0.35, 0.65
    if sensitivity == OccupancySensitivity.HIGH:
        return 0.85, 0.16, 0.25
    return 0.72, 0.24, 0.55


def score_person_for_table(
    person: PersonBox,
    table_polygon: Sequence[Point],
    min_overlap_ratio: float = 0.24,
    sensitivity: OccupancySensitivity = OccupancySensitivity.BALANCED,
    posture_filter: bool = True,
) -> float:
    """
    Score how strongly `person` belongs to `table_polygon` (0.0 means not associated).

    Combines inner seated-core containment, outer polygon overlap ratio, and posture cues
    so a waiter standing beside the outer boundary is rejected while seated, occluded,
    and multi-guest parties inside the table ROI score cleanly.
    """
    if len(table_polygon) < 3:
        return 0.0

    core_scale, sens_min_overlap, strong_overlap = _sensitivity_thresholds(sensitivity)
    effective_min_overlap = (
        max(min_overlap_ratio, sens_min_overlap)
        if sensitivity != OccupancySensitivity.HIGH
        else min(min_overlap_ratio, sens_min_overlap)
    )
    outer_overlap = box_polygon_overlap_ratio(person, table_polygon)
    core_poly = shrink_polygon_toward_centroid(table_polygon, scale=core_scale)

    in_core = (
        point_in_polygon(person.center, core_poly)
        or point_in_polygon(person.upper_torso_point, core_poly)
        or point_in_polygon(person.seated_hip_point, core_poly)
    )
    in_outer_anchor = (
        point_in_polygon(person.center, table_polygon)
        or point_in_polygon(person.upper_torso_point, table_polygon)
        or point_in_polygon(person.seated_hip_point, table_polygon)
    )

    # Reject likely standing waiters lingering on the outer fringe
    if posture_filter and not in_core:
        is_tall_standing = person.aspect_ratio >= 1.95 and not point_in_polygon(person.foot_point, core_poly)
        if is_tall_standing and outer_overlap < strong_overlap:
            return 0.0
        if not in_outer_anchor and outer_overlap < strong_overlap:
            return 0.0

    if not in_core and not in_outer_anchor and outer_overlap < effective_min_overlap:
        return 0.0

    core_overlap = box_polygon_overlap_ratio(person, core_poly)
    cx, cy = polygon_centroid(table_polygon)
    pcx, pcy = person.center
    dist = ((cx - pcx) ** 2 + (cy - pcy) ** 2) ** 0.5

    score = outer_overlap + 0.6 * core_overlap + (0.35 if in_core else 0.0) - 0.1 * dist
    return max(0.001, score)


def assign_people_to_tables(
    people: Sequence[PersonBox],
    table_polygons: Dict[str, Sequence[Point]],
    min_overlap_ratio: float = 0.24,
    sensitivity: OccupancySensitivity = OccupancySensitivity.BALANCED,
    posture_filter: bool = True,
) -> Dict[str, List[PersonBox]]:
    """
    Assign each detected person to AT MOST ONE table (strongest spatial association score).
    Prevents neighbouring tables separated by a narrow aisle from claiming the same person.
    """
    assignments: Dict[str, List[PersonBox]] = {tid: [] for tid in table_polygons}
    for person in people:
        best_tid: str | None = None
        best_score = 0.0
        for tid, poly in table_polygons.items():
            s = score_person_for_table(
                person,
                poly,
                min_overlap_ratio=min_overlap_ratio,
                sensitivity=sensitivity,
                posture_filter=posture_filter,
            )
            if s > best_score:
                best_score = s
                best_tid = tid
        if best_tid is not None:
            assignments[best_tid].append(person)
    return assignments


def associate_people_to_table(
    people: Sequence[PersonBox],
    table_polygon: Sequence[Point],
    min_overlap_ratio: float = 0.18,
    sensitivity: OccupancySensitivity = OccupancySensitivity.HIGH,
    posture_filter: bool = False,
) -> List[PersonBox]:
    """
    Single-table association helper preserved for backwards-compatible single-ROI callers.
    For multi-table camera feeds, prefer `assign_people_to_tables` for 1-to-1 assignment.
    """
    if len(table_polygon) < 3:
        return []
    matched: List[PersonBox] = []
    for person in people:
        if (
            score_person_for_table(
                person,
                table_polygon,
                min_overlap_ratio=min_overlap_ratio,
                sensitivity=sensitivity,
                posture_filter=posture_filter,
            )
            > 0.0
        ):
            matched.append(person)
    return matched
