"""Stage C tests: Persistent physical table tracking, occlusion, relocation, and composite Continuity."""

from __future__ import annotations

from cv_engine.table_detector import TableDetection
from cv_engine.table_tracker import SeedTableSpec, TableTracker


def _make_det(x1: float, y1: float, x2: float, y2: float, angle: float = 0.0, conf: float = 0.85) -> TableDetection:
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
        confidence=conf,
        source="yolo_seg",
    )


def test_seeded_ids_relocation_and_no_phantom_spawn() -> None:
    seeds = [
        SeedTableSpec("T1", (0.10, 0.20, 0.24, 0.36), capacity=4),
        SeedTableSpec("T2", (0.45, 0.20, 0.59, 0.36), capacity=4),
    ]
    tracker = TableTracker(camera_id="cam_1", seed_tables=seeds, min_confirm_frames=2)

    # Initial confirmation frames
    for ts in [1.0, 1.5, 2.0]:
        tracks = tracker.update([_make_det(0.10, 0.20, 0.24, 0.36), _make_det(0.45, 0.20, 0.59, 0.36)], now_ts=ts)
    assert [t.physical_id for t in tracks] == ["T1", "T2"]

    # Gradually relocate T1 to the right toward (0.28, 0.20..0.42, 0.36)
    ts = 2.5
    for step in range(1, 7):
        dx = step * 0.03
        tracks = tracker.update(
            [_make_det(0.10 + dx, 0.20, 0.24 + dx, 0.36), _make_det(0.45, 0.20, 0.59, 0.36)],
            now_ts=ts,
        )
        ts += 0.5

    assert [t.physical_id for t in tracks] == ["T1", "T2"]
    t1 = tracks[0]
    assert t1.moved_from_origin is True
    assert t1.centroid_norm[0] > 0.28


def test_occlusion_survival_and_reappearance() -> None:
    tracker = TableTracker(camera_id="cam_1", min_confirm_frames=2, occlusion_grace_seconds=5.0)
    d1 = _make_det(0.12, 0.30, 0.26, 0.46)
    d2 = _make_det(0.60, 0.30, 0.74, 0.46)

    tracker.update([d1, d2], now_ts=0.0)
    tracks = tracker.update([d1, d2], now_ts=0.5)
    assert [t.physical_id for t in tracks] == ["T1", "T2"]

    # T2 disappears due to two seated guests occluding tabletop
    tracks = tracker.update(
        [d1],
        now_ts=2.0,
        person_boxes_norm=[(0.58, 0.25, 0.76, 0.48, 0.90)],
    )
    by_id = {t.physical_id: t for t in tracks}
    assert set(by_id.keys()) == {"T1", "T2"}
    assert by_id["T2"].state == "OCCLUDED"

    # T2 reappears cleanly at frame 4.0s -> keeps exact physical identity T2
    tracks = tracker.update([d1, d2], now_ts=4.0)
    by_id = {t.physical_id: t for t in tracks}
    assert set(by_id.keys()) == {"T1", "T2"}
    assert by_id["T2"].state == "ACTIVE"


def test_composite_merged_detection_preserves_t1_and_t2_until_separation() -> None:
    tracker = TableTracker(camera_id="cam_1", min_confirm_frames=2)
    t1_det = _make_det(0.15, 0.30, 0.29, 0.46)
    t2_det = _make_det(0.35, 0.30, 0.49, 0.46)

    tracker.update([t1_det, t2_det], now_ts=0.0)
    tracks = tracker.update([t1_det, t2_det], now_ts=0.5)
    assert [t.physical_id for t in tracks] == ["T1", "T2"]

    # Tables slide together into 1 seamless tabletop detection covering [0.18..0.46]
    merged_blob = _make_det(0.18, 0.30, 0.46, 0.46)
    tracks = tracker.update([merged_blob], now_ts=1.5)
    by_id = {t.physical_id: t for t in tracks}
    assert sorted(by_id.keys()) == ["T1", "T2"]
    assert by_id["T1"].state == "COMPOSITE_MEMBER"
    assert by_id["T2"].state == "COMPOSITE_MEMBER"
    assert by_id["T1"].composite_group_hint == ("T1", "T2")
    assert ("T1", "T2") in tracker.composite_clusters

    # Separate back into two individual detections
    tracks = tracker.update([t1_det, t2_det], now_ts=5.0)
    by_id = {t.physical_id: t for t in tracks}
    assert sorted(by_id.keys()) == ["T1", "T2"]
    assert by_id["T1"].state == "ACTIVE"
    assert by_id["T2"].state == "ACTIVE"
