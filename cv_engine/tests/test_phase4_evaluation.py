"""Stage H: Comprehensive 14-scenario Phase 4 verification suite."""

from __future__ import annotations

import pytest

from cv_engine.geometry import PersonBox
from cv_engine.multi_cam_layout import (
    CameraFloorTransform,
    MultiCameraLayoutCoordinator,
    attribute_physical_occupancy,
)
from cv_engine.tests.test_stage_d_layout_intelligence import _det


def _lerp_det(a, b, t: float):
    x1 = a.bbox_norm[0] + (b.bbox_norm[0] - a.bbox_norm[0]) * t
    y1 = a.bbox_norm[1] + (b.bbox_norm[1] - a.bbox_norm[1]) * t
    x2 = a.bbox_norm[2] + (b.bbox_norm[2] - a.bbox_norm[2]) * t
    y2 = a.bbox_norm[3] + (b.bbox_norm[3] - a.bbox_norm[3]) * t
    return _det(x1, y1, x2, y2)


def _drive(
    coord: MultiCameraLayoutCoordinator,
    cam: str,
    dets,
    timestamps,
    persons=(),
):
    last_logical = []
    all_events = []
    for ts in timestamps:
        logical, evs = coord.process_camera_frame(cam, dets, now_ts=ts, person_boxes_norm=persons)
        last_logical = logical
        all_events.extend(evs)
    return last_logical, all_events


def test_phase4_scenarios_1_through_14_complete() -> None:
    # S1: Stationary normal tables remain separate T1..T4
    coord = MultiCameraLayoutCoordinator(merge_confirm_seconds=2.0, separate_confirm_seconds=2.0, min_confirm_observations=2)
    t1 = _det(0.05, 0.15, 0.17, 0.30)
    t2 = _det(0.28, 0.15, 0.40, 0.30)
    t3 = _det(0.49, 0.15, 0.61, 0.30)
    t4 = _det(0.05, 0.55, 0.17, 0.70)
    logical, _ = _drive(coord, "c1", [t1, t2, t3, t4], [0.0, 0.5, 1.5])
    assert [l.logical_id for l in logical] == ["T1", "T2", "T3", "T4"]

    # S2: T1 and T2 pushed together -> T1+T2 (capacity 8), requires temporal sustain
    t1_m = _det(0.16, 0.15, 0.28, 0.30)
    t2_m = _det(0.286, 0.15, 0.406, 0.30)
    logical, _ = _drive(coord, "c1", [t1_m, t2_m, t3, t4], [2.0])
    assert [l.logical_id for l in logical] == ["T1", "T2", "T3", "T4"]  # no single-frame false merge
    logical, evs = _drive(coord, "c1", [t1_m, t2_m, t3, t4], [3.0, 4.5, 6.0])
    assert [l.logical_id for l in logical] == ["T1+T2", "T3", "T4"]
    assert logical[0].capacity == 8

    # S3: Three tables joined -> T1+T2+T3 (slide T3 in next to T2)
    t3_m = _det(0.412, 0.15, 0.532, 0.30)
    logical, _ = _drive(coord, "c1", [t1_m, t2_m, t3_m, t4], [7.0, 8.0, 9.5, 11.0])
    assert any(l.logical_id == "T1+T2+T3" and l.capacity == 12 for l in logical)

    # S4: Separate T1+T2+T3 back to T1, T2, T3
    logical, _ = _drive(coord, "c1", [t1, t2, t3, t4], [12.0, 13.0, 14.5, 16.0])
    assert [l.logical_id for l in logical] == ["T1", "T2", "T3", "T4"]

    # S5: Non-consecutive T2 + T4 joined -> T2+T4 (move T3 right slightly, then slide T4 beside T2 smoothly)
    t3_far = _det(0.65, 0.15, 0.77, 0.30)
    t4_next_to_t2 = _det(0.406, 0.15, 0.526, 0.30)
    ts_cursor = 16.5
    for step_t in [0.25, 0.50, 0.75, 1.0]:
        _drive(coord, "c1", [t1, t2, _lerp_det(t3, t3_far, step_t), _lerp_det(t4, t4_next_to_t2, step_t)], [ts_cursor])
        ts_cursor += 0.5
    logical, _ = _drive(coord, "c1", [t1, t2, t3_far, t4_next_to_t2], [ts_cursor, ts_cursor + 1.0, ts_cursor + 2.5])
    assert [l.logical_id for l in logical] == ["T1", "T2+T4", "T3"]
    ts_cursor += 3.0

    # Separate back cleanly (slide T4 down smoothly back to t4)
    for step_t in [0.25, 0.50, 0.75, 1.0]:
        _drive(coord, "c1", [t1, t2, _lerp_det(t3_far, t3, step_t), _lerp_det(t4_next_to_t2, t4, step_t)], [ts_cursor])
        ts_cursor += 0.6
    logical, _ = _drive(coord, "c1", [t1, t2, t3, t4], [ts_cursor, ts_cursor + 1.0, ts_cursor + 2.5])
    assert [l.logical_id for l in logical] == ["T1", "T2", "T3", "T4"]
    ts_cursor += 3.0

    # S6 & S7: Table rotated + relocated across the floor preserves physical identity
    t4_relocated = _det(0.20, 0.65, 0.32, 0.80, angle=8.0)
    logical, _ = _drive(coord, "c1", [t1, t2, t3, t4_relocated], [ts_cursor, ts_cursor + 1.0])
    by_id = {l.logical_id: l for l in logical}
    assert sorted(by_id.keys()) == ["T1", "T2", "T3", "T4"]
    assert by_id["T4"].centroid_norm[0] > 0.22
    ts_cursor += 2.0

    # S8: Entire layout reconfigured (banquet row T1+T2 and rotated T3/T4)
    logical, _ = _drive(
        coord,
        "c1",
        [_det(0.16, 0.15, 0.28, 0.30), _det(0.285, 0.15, 0.405, 0.30), _det(0.55, 0.15, 0.67, 0.30, angle=5.0), _det(0.25, 0.65, 0.37, 0.80)],
        [ts_cursor, ts_cursor + 1.0, ts_cursor + 2.0, ts_cursor + 3.5],
    )
    assert [l.logical_id for l in logical] == ["T1+T2", "T3", "T4"]


def test_phase4_scenarios_9_to_14_crowding_aisle_and_occupancy_preservation() -> None:
    coord = MultiCameraLayoutCoordinator(merge_confirm_seconds=1.5, separate_confirm_seconds=1.5, min_confirm_observations=2)
    coord.register_camera("cam_west", transform=CameraFloorTransform("cam_west", offset_x=0.0, scale_x=0.45))
    coord.register_camera("cam_east", transform=CameraFloorTransform("cam_east", offset_x=0.52, scale_x=0.45))

    # S9 & S11: Close tables with narrow aisle + waiter walking between them -> NO false merge
    w1 = _det(0.10, 0.25, 0.22, 0.42)
    w2 = _det(0.255, 0.25, 0.375, 0.42)  # clear 0.035 aisle
    e1 = _det(0.20, 0.30, 0.35, 0.48)
    waiter = (0.215, 0.24, 0.26, 0.44, 0.90)
    for ts in [0.0, 0.5, 1.5, 2.5, 4.0]:
        l_w, _ = coord.process_camera_frame("cam_west", [w1, w2], now_ts=ts, person_boxes_norm=[waiter])
        l_e, _ = coord.process_camera_frame("cam_east", [e1], now_ts=ts)
    assert [l.logical_id for l in l_w] == ["T1", "T2"]

    # S10: Partially obstructed table T1 (seated group hides T1 for 2.5s) keeps T1 identity
    group = [(0.08, 0.22, 0.16, 0.40, 0.91), (0.15, 0.22, 0.23, 0.40, 0.89)]
    l_w_occ, _ = _drive(coord, "cam_west", [w2], [5.0, 6.0], persons=group)
    assert [l.logical_id for l in l_w_occ] == ["T1", "T2"]
    tracks_w = {t.physical_id: t for t in coord.get_physical_tracks("cam_west")}
    assert tracks_w["T1"].state == "OCCLUDED"

    # S12: Occupied T1 joined with empty T2 -> T1+T2 preserves seated occupancy
    w1_j = _det(0.15, 0.25, 0.27, 0.42)
    w2_j = _det(0.275, 0.25, 0.395, 0.42)
    seated_t1 = PersonBox(x1=0.16, y1=0.22, x2=0.24, y2=0.41, confidence=0.92)
    l_joined, _ = _drive(
        coord,
        "cam_west",
        [w1_j, w2_j],
        [7.0, 8.0, 9.0, 10.5],
        persons=[(seated_t1.x1, seated_t1.y1, seated_t1.x2, seated_t1.y2, seated_t1.confidence)],
    )
    assert [l.logical_id for l in l_joined] == ["T1+T2"]
    attr_joined = attribute_physical_occupancy(l_joined[0], [seated_t1])
    assert attr_joined.total_people == 1
    assert attr_joined.per_physical_counts["T1"] == 1
    assert attr_joined.per_physical_counts["T2"] == 0

    # S13: Occupied T1+T2 separates with clear walkway (>0.05 gap) while guest remains at T1 -> T1 occupied, T2 empty
    w1_sep = _det(0.08, 0.25, 0.20, 0.42)
    w2_sep = _det(0.27, 0.25, 0.39, 0.42)
    l_sep, _ = _drive(
        coord,
        "cam_west",
        [w1_sep, w2_sep],
        [11.5, 12.5, 13.5, 15.0],
        persons=[(0.10, 0.22, 0.18, 0.41, 0.92)],
    )
    assert [l.logical_id for l in l_sep] == ["T1", "T2"]
    p_guest = PersonBox(x1=0.11, y1=0.22, x2=0.20, y2=0.41, confidence=0.92)
    attr_t1 = attribute_physical_occupancy(l_sep[0], [p_guest])
    attr_t2 = attribute_physical_occupancy(l_sep[1], [p_guest])
    assert attr_t1.total_people == 1
    assert attr_t2.total_people == 0

    # S14: cam_east disconnects; unified layout still keeps T3 from cam_east cleanly
    coord.mark_camera_disconnected("cam_east", now_ts=15.0)
    unified = coord.get_unified_layout(now_ts=16.0)
    assert [u.logical_id for u in unified] == ["T1", "T2", "T3"]
