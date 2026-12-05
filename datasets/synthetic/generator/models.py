"""Typed configuration models for deterministic synthetic restaurant scene generation."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from enum import Enum
from typing import Any, Dict, List, Optional, Tuple


class RestaurantSize(str, Enum):
    SMALL = "small"
    MEDIUM = "medium"
    LARGE = "large"


class LightingCondition(str, Enum):
    BRIGHT = "bright"
    NORMAL = "normal"
    DIM = "dim"


class CameraPerspective(str, Enum):
    OVERHEAD_FLAT = "overhead_flat"
    ANGLED_MILD = "angled_mild"


@dataclass(frozen=True)
class TableKeyframe:
    """Piecewise-linear physical table state at timestamp_s."""

    timestamp_s: float
    cx_norm: float
    cy_norm: float
    w_norm: float = 0.20
    h_norm: float = 0.26
    angle_deg: float = 0.0
    logical_group_id: Optional[str] = None  # Defaults to physical_id when separate


@dataclass(frozen=True)
class TableSchedule:
    physical_id: str
    keyframes: List[TableKeyframe]
    tint_bgr: Tuple[int, int, int] = (0, 0, 0)
    cloth_color_bgr: Optional[Tuple[int, int, int]] = None


@dataclass(frozen=True)
class PersonKeyframe:
    timestamp_s: float
    cx_norm: float
    cy_norm: float
    visible: bool = True
    posture: str = "seated"  # "seated" | "standing"
    attached_physical_table_id: Optional[str] = None
    attached_logical_table_id: Optional[str] = None


@dataclass(frozen=True)
class PersonSchedule:
    track_id: str
    variant_idx: int = 0
    height_norm: float = 0.22
    keyframes: List[PersonKeyframe] = field(default_factory=list)


@dataclass(frozen=True)
class ObstacleSpec:
    """Static pillar/partition producing partial human or table occlusion."""

    bbox_norm: Tuple[float, float, float, float]
    color_bgr: Tuple[int, int, int] = (88, 92, 98)
    start_s: float = 0.0
    end_s: float = 999.0


@dataclass(frozen=True)
class LayoutGTEventSpec:
    event_type: str  # "TABLE_JOINED" | "TABLE_SEPARATED" | "TABLE_MOVED"
    timestamp_s: float
    physical_ids: Tuple[str, ...]
    logical_id: str


@dataclass
class SceneConfig:
    scenario_id: str
    title: str
    description: str
    restaurant_size: RestaurantSize = RestaurantSize.SMALL
    width: int = 1280
    height: int = 720
    fps: float = 4.0
    duration_s: float = 12.0
    seed: int = 42
    lighting: LightingCondition = LightingCondition.NORMAL
    perspective: CameraPerspective = CameraPerspective.OVERHEAD_FLAT
    floor_style: str = "warm_tile"  # "warm_tile" | "oak_wood" | "cool_slate"
    noise_sigma: float = 2.0
    blur_ksize: int = 0
    blackout_windows: List[Tuple[float, float]] = field(default_factory=list)
    tables: List[TableSchedule] = field(default_factory=list)
    people: List[PersonSchedule] = field(default_factory=list)
    obstacles: List[ObstacleSpec] = field(default_factory=list)
    expected_transitions: List[LayoutGTEventSpec] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)
