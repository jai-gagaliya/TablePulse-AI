"""Deterministic procedural synthetic restaurant dataset and ground-truth generator."""

from .models import (
    CameraPerspective,
    LightingCondition,
    ObstacleSpec,
    PersonSchedule,
    RestaurantSize,
    SceneConfig,
    TableSchedule,
)
from .renderer import SyntheticRestaurantGenerator
from .scenarios import build_all_20_scenarios, get_scenario_by_id

__all__ = [
    "CameraPerspective",
    "LightingCondition",
    "ObstacleSpec",
    "PersonSchedule",
    "RestaurantSize",
    "SceneConfig",
    "SyntheticRestaurantGenerator",
    "TableSchedule",
    "build_all_20_scenarios",
    "get_scenario_by_id",
]
