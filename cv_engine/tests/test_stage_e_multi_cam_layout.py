"""Stage E tests: Multi-camera coordination, dropout resilience, and physical occupancy attribution."""

from __future__ import annotations

from cv_engine.geometry import PersonBox
from cv_engine.multi_cam_layout import (
    CameraFloorTransform,
    MultiCameraLayoutCoordinator,
    attribute_physical_occupancy,
)
from cv_engine.tests.test_stage_d_layout_intelligence import _det


def test_disjoint_cameras_assign_unique_ids_and_merge_independently() -> None:
    coord = MultiCameraLayoutCoordinator(merge_confirm_seconds=2.0, min_confirm_observations=2)
    coord.register_camera(
        "cam_1",
        transform=CameraFloorTransform("cam_1", offset_x=0.0, offset_y=0.0, scale_x=0.45, scale_y=1.0),
    )
    coord.register_camera(
        "cam_2",
        transform=CameraFloorTransform("cam_2", offset_x=0.52, offset_y=0.0, scale_x=0.45, scale_y=1.0),
    )

    c1_t1, c1_t2 = _det(0.10, 0.25, 0.30, 0.45), _det(0.60, 0.25, 0.80, 0.45)
    c2_t1, c2_t2 = _det(0.15, 0.30, 0.35, 0.50), _det(0.65, 0.30, 0.85, 0.50)

    for ts in [0.0, 0.5, 1.0]:
        coord.process_camera_frame("cam_1", [c1_t1, c1_t2], now_ts=ts)
        coord.process_camera_frame("cam_2", [c2_t1, c2_t2], now_ts=ts)

    unified = coord.get_unified_layout(now_ts=1.0)
    assert [u.logical_id for u in unified] == ["T1", "T2", "T3", "T4"]

    # Disconnect cam_2 while cam_1 pushes T1+T2 together
    coord.mark_camera_disconnected("cam_2", now_ts=2.0)
    c1_t1_join, c1_t2_join = _det(0.28, 0.25, 0.48, 0.45), _det(0.49, 0.25, 0.69, 0.45)
    for ts in [2.0, 3.0, 4.0, 5.5, 7.0]:
        coord.process_camera_frame("cam_1", [c1_t1_join, c1_t2_join], now_ts=ts)

    unified_after = coord.get_unified_layout(now_ts=7.0)
    # T3 and T4 from disconnected cam_2 preserved while cam_1 forms T1+T2
    assert [u.logical_id for u in unified_after] == ["T1+T2", "T3", "T4"]


def test_overlapping_shared_group_cameras_deduplicate_physical_tables() -> None:
    coord = MultiCameraLayoutCoordinator()
    coord.register_camera(
        "cam_a",
        transform=CameraFloorTransform("cam_a", shared_coverage_group="main_hall"),
    )
    coord.register_camera(
        "cam_b",
        transform=CameraFloorTransform("cam_b", shared_coverage_group="main_hall"),
    )
    d = _det(0.20, 0.30, 0.40, 0.50)
    d_b = _det(0.21, 0.31, 0.39, 0.49)
    for ts in [0.0, 0.5]:
        coord.process_camera_frame("cam_a", [d], now_ts=ts)
        coord.process_camera_frame("cam_b", [d_b], now_ts=ts)

    unified = coord.get_unified_layout(now_ts=0.5)
    assert len(unified) == 1


def test_physical_occupancy_attribution_and_seam_uncertainty() -> None:
    coord = MultiCameraLayoutCoordinator(merge_confirm_seconds=1.5, min_confirm_observations=2)
    t1 = _det(0.20, 0.30, 0.32, 0.48)
    t2 = _det(0.325, 0.30, 0.445, 0.48)
    for ts in [0.0, 0.5, 1.5, 3.0]:
        logical, _ = coord.process_camera_frame("cam_1", [t1, t2], now_ts=ts)
    assert [l.logical_id for l in logical] == ["T1+T2"]
    merged = logical[0]

    # Case 1: Person seated clearly at T1 left end
    guest_left = PersonBox(x1=0.22, y1=0.25, x2=0.29, y2=0.45, confidence=0.92)
    attr1 = attribute_physical_occupancy(merged, [guest_left])
    assert attr1.per_physical_counts["T1"] == 1
    assert attr1.per_physical_counts["T2"] == 0
    assert attr1.uncertain is False

    # Case 2: Person seated dead across T1/T2 seam
    guest_seam = PersonBox(x1=0.29, y1=0.25, x2=0.355, y2=0.45, confidence=0.90)
    attr2 = attribute_physical_occupancy(merged, [guest_seam])
    assert attr2.uncertain is True
