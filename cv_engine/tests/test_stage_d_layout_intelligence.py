"""Stage D tests: Temporal table joining, separation, naming rules, and false-merge guards."""

from __future__ import annotations

from cv_engine.layout_intelligence import LayoutStateEngine
from cv_engine.table_detector import TableDetection
from cv_engine.table_tracker import TableTracker


def _det(x1: float, y1: float, x2: float, y2: float, angle: float = 0.0) -> TableDetection:
    w = abs(x2 - x1)
    h = abs(y2 - y1)
    return TableDetection(
        bbox_xyxy=(x1 * 1000, y1 * 1000, x2 * 1000, y2 * 1000),
        bbox_norm=(x1, y1, x2, y2),
        polygon_norm=[(x1, y1), (x2, y1), (x2, y2), (x1, y2)],
        centroid_norm=(0.5 * (x1 + x2), 0.5 * (y1 + y2)),
        width_norm=max(w, h),
        height_norm=min(w, h),
        area_norm=w * h,
        orientation_deg=angle,
        confidence=0.85,
        source="yolo_seg",
        nearby_chair_count=4,
    )


def test_join_two_and_three_tables_with_temporal_confirmation_and_split() -> None:
    tracker = TableTracker(min_confirm_frames=2)
    engine = LayoutStateEngine(merge_confirm_seconds=2.5, separate_confirm_seconds=2.5, min_confirm_observations=3)

    d1 = _det(0.10, 0.30, 0.22, 0.45)
    d2 = _det(0.32, 0.30, 0.44, 0.45)
    d3 = _det(0.54, 0.30, 0.66, 0.45)

    for ts in [0.0, 0.5, 1.0]:
        tracks = tracker.update([d1, d2, d3], now_ts=ts)
        logical, _ = engine.update(tracks, now_ts=ts)
    assert [l.logical_id for l in logical] == ["T1", "T2", "T3"]

    # Push T1 and T2 together (gap = 0.008) -> single frame should NOT trigger immediate merge
    d1_join = _det(0.20, 0.30, 0.32, 0.45)
    d2_join = _det(0.326, 0.30, 0.446, 0.45)
    tracks = tracker.update([d1_join, d2_join, d3], now_ts=2.0)
    logical, events = engine.update(tracks, now_ts=2.0)
    assert [l.logical_id for l in logical] == ["T1", "T2", "T3"]

    # Sustain join past 2.5s confirmation window
    joined_events = []
    for ts in [3.0, 4.0, 5.0, 5.6]:
        tracks = tracker.update([d1_join, d2_join, d3], now_ts=ts)
        logical, evs = engine.update(tracks, now_ts=ts)
        joined_events.extend(evs)

    assert [l.logical_id for l in logical] == ["T1+T2", "T3"]
    assert logical[0].is_merged is True
    assert logical[0].capacity == 8
    assert any(e.event_type == "TABLE_JOINED" and e.logical_id == "T1+T2" for e in joined_events)

    # Now pull T3 in to form T1+T2+T3
    d3_join = _det(0.452, 0.30, 0.572, 0.45)
    for ts in [6.5, 7.5, 8.5, 9.5, 10.2]:
        tracks = tracker.update([d1_join, d2_join, d3_join], now_ts=ts)
        logical, _ = engine.update(tracks, now_ts=ts)
    assert [l.logical_id for l in logical] == ["T1+T2+T3"]
    assert logical[0].capacity == 12

    # Separate T1, T2, T3 back apart
    sep_events = []
    for ts in [11.0, 12.0, 13.0, 14.2]:
        tracks = tracker.update([d1, d2, d3], now_ts=ts)
        logical, evs = engine.update(tracks, now_ts=ts)
        sep_events.extend(evs)

    assert [l.logical_id for l in logical] == ["T1", "T2", "T3"]
    assert any(e.event_type == "TABLE_SEPARATED" and e.logical_id == "T1+T2+T3" for e in sep_events)


def test_non_consecutive_tables_t2_and_t4_join_name() -> None:
    tracker = TableTracker(min_confirm_frames=2)
    engine = LayoutStateEngine(merge_confirm_seconds=2.0, min_confirm_observations=2)

    # Place T1, T2, T3 across top row and T4 in bottom row (row-major scan assigns T1..T4)
    d1 = _det(0.05, 0.15, 0.17, 0.30)
    d2 = _det(0.30, 0.15, 0.42, 0.30)
    d3 = _det(0.68, 0.15, 0.80, 0.30)
    d4 = _det(0.45, 0.45, 0.57, 0.60)

    for ts in [0.0, 0.5, 1.0]:
        tracks = tracker.update([d1, d2, d3, d4], now_ts=ts)
        engine.update(tracks, now_ts=ts)

    # Slide T4 up to touch T2 cleanly -> forms T2+T4 while T1 and T3 stay independent
    d4_step = _det(0.44, 0.30, 0.56, 0.45)
    tracker.update([d1, d2, d3, d4_step], now_ts=1.5)
    engine.update(tracker.get_visible_tracks(), now_ts=1.5)

    d4_near_t2 = _det(0.425, 0.15, 0.545, 0.30)
    for ts in [2.0, 3.0, 4.2, 5.5]:
        tracks = tracker.update([d1, d2, d3, d4_near_t2], now_ts=ts)
        logical, _ = engine.update(tracks, now_ts=ts)

    ids = [l.logical_id for l in logical]
    assert ids == ["T1", "T2+T4", "T3"]


def test_waiter_in_aisle_and_diagonal_corner_do_not_false_merge() -> None:
    tracker = TableTracker(min_confirm_frames=2)
    engine = LayoutStateEngine(merge_confirm_seconds=1.5, min_confirm_observations=2)

    # Narrow aisle (0.036 gap) + Waiter standing between T1 & T2
    d1 = _det(0.10, 0.25, 0.22, 0.40)
    d2 = _det(0.256, 0.25, 0.376, 0.40)
    # T3 diagonally offset near T2 bottom-right corner
    d3 = _det(0.382, 0.405, 0.502, 0.555, angle=35.0)
    waiter = (0.215, 0.26, 0.265, 0.42, 0.92)

    for ts in [0.0, 0.5, 1.5, 2.5, 4.0]:
        tracks = tracker.update([d1, d2, d3], now_ts=ts, person_boxes_norm=[waiter])
        logical, _ = engine.update(tracks, now_ts=ts, person_boxes_norm=[waiter])

    assert [l.logical_id for l in logical] == ["T1", "T2", "T3"]
