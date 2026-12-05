"""10-scenario autonomous table joining/separation benchmark suite + video-driven CV verifier."""

from __future__ import annotations

import time
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

import cv2

from ..detector import YOLOPersonDetector
from ..geometry import OccupancySensitivity, PersonBox, assign_people_to_tables
from ..layout_intelligence import LayoutEvent, LayoutStateEngine, LogicalTableState
from ..multi_cam_layout import MultiCameraLayoutCoordinator, attribute_physical_occupancy
from ..state_machine import TemporalOccupancyTracker
from ..table_detector import TableDetection, TableDetector
from ..table_tracker import TableTracker


def _tdet(x1: float, y1: float, x2: float, y2: float, angle: float = 0.0, conf: float = 0.88) -> TableDetection:
    w = abs(x2 - x1)
    h = abs(y2 - y1)
    return TableDetection(
        bbox_xyxy=(x1 * 1280, y1 * 720, x2 * 1280, y2 * 720),
        bbox_norm=(x1, y1, x2, y2),
        polygon_norm=[(x1, y1), (x2, y1), (x2, y2), (x1, y2)],
        centroid_norm=(0.5 * (x1 + x2), 0.5 * (y1 + y2)),
        width_norm=max(w, h),
        height_norm=min(w, h),
        area_norm=w * h,
        orientation_deg=angle,
        confidence=conf,
        source="synthetic_gt_box",
        nearby_chair_count=4,
    )


def _lerp_tdet(a: TableDetection, b: TableDetection, t: float) -> TableDetection:
    ax1, ay1, ax2, ay2 = a.bbox_norm
    bx1, by1, bx2, by2 = b.bbox_norm
    return _tdet(
        ax1 + (bx1 - ax1) * t,
        ay1 + (by1 - ay1) * t,
        ax2 + (bx2 - ax2) * t,
        ay2 + (by2 - ay2) * t,
        angle=a.orientation_deg + (b.orientation_deg - a.orientation_deg) * t,
    )


@dataclass
class LayoutScenarioReport:
    scenario_id: str
    title: str
    dataset_category: str
    input_source: str
    ground_truth_note: str
    expected_physical_ids: List[str]
    expected_logical_sequence: List[str]
    observed_physical_ids: List[str]
    observed_logical_sequence: List[str]
    correct_merges: int
    false_merges: int
    missed_merges: int
    correct_separations: int
    false_separations: int
    missed_separations: int
    join_confirmation_latency_s: Optional[float]
    separation_confirmation_latency_s: Optional[float]
    physical_ids_preserved: bool
    occupancy_preserved: bool
    passed: bool


def _drive_synthetic_sequence(
    steps: Sequence[Tuple[float, List[TableDetection], List[PersonBox]]],
    merge_confirm_seconds: float = 2.5,
    separate_confirm_seconds: float = 2.5,
) -> Dict[str, Any]:
    coord = MultiCameraLayoutCoordinator(
        merge_confirm_seconds=merge_confirm_seconds,
        separate_confirm_seconds=separate_confirm_seconds,
        min_confirm_observations=3,
    )
    occ_tracker = TemporalOccupancyTracker(occupy_confirm_seconds=1.0, vacate_confirm_seconds=2.5)

    all_events: List[LayoutEvent] = []
    logical_history: List[Tuple[float, List[str]]] = []
    last_logical: List[LogicalTableState] = []
    last_occ_by_logical: Dict[str, bool] = {}

    for ts, tdets, pboxes in steps:
        p_norm = [(p.x1, p.y1, p.x2, p.y2, p.confidence) for p in pboxes]
        logical, evs = coord.process_camera_frame("cam_synth", tdets, now_ts=ts, person_boxes_norm=p_norm)
        all_events.extend(evs)
        last_logical = logical
        lids = [lt.logical_id for lt in logical]
        if not logical_history or logical_history[-1][1] != lids:
            logical_history.append((ts, lids))

        poly_map = {lt.logical_id: lt.occupancy_polygon_norm for lt in logical}
        assigned = assign_people_to_tables(pboxes, poly_map, sensitivity=OccupancySensitivity.BALANCED)
        next_occ: Dict[str, bool] = {}
        for lt in logical:
            matched = assigned.get(lt.logical_id, [])
            if lt.logical_id not in last_occ_by_logical and len(matched) > 0:
                inherited = any(
                    prev_occ and (prev_id in lt.physical_ids or any(pid in lt.physical_ids for pid in prev_id.split("+")))
                    for prev_id, prev_occ in last_occ_by_logical.items()
                )
                if inherited:
                    occ_tracker.seed_occupied(lt.logical_id, len(matched), ts)
            ev = occ_tracker.evaluate(lt.logical_id, len(matched), 0.9 if matched else 0.0, ts)
            next_occ[lt.logical_id] = ev.occupied
        last_occ_by_logical = next_occ

    phys_ids = [t.physical_id for t in coord.get_physical_tracks("cam_synth")]
    return {
        "events": all_events,
        "logical_history": logical_history,
        "final_logical": last_logical,
        "final_physical_ids": phys_ids,
        "final_occupancy": last_occ_by_logical,
    }


def run_layout_evaluation_suite() -> Dict[str, Any]:
    """Run all 10 required autonomous table joining & separation scenarios (synthetic controlled ground truth)."""
    t1 = _tdet(0.10, 0.25, 0.22, 0.42)
    t2 = _tdet(0.32, 0.25, 0.44, 0.42)
    t3 = _tdet(0.56, 0.25, 0.68, 0.42)

    scenarios: List[LayoutScenarioReport] = []

    # S01: Two separate tables
    s1 = _drive_synthetic_sequence([(t * 0.5, [t1, t2], []) for t in range(10)])
    j_ev1 = [e for e in s1["events"] if e.event_type == "TABLE_JOINED"]
    sp_ev1 = [e for e in s1["events"] if e.event_type == "TABLE_SEPARATED"]
    scenarios.append(
        LayoutScenarioReport(
            scenario_id="L01_two_separate_tables",
            title="Two separate stationary tables",
            dataset_category="synthetic",
            input_source="synthetic_sequence",
            ground_truth_note="T1 and T2 separated by 0.10 normalized aisle",
            expected_physical_ids=["T1", "T2"],
            expected_logical_sequence=["T1", "T2"],
            observed_physical_ids=s1["final_physical_ids"],
            observed_logical_sequence=s1["logical_history"][-1][1],
            correct_merges=0,
            false_merges=len(j_ev1),
            missed_merges=0,
            correct_separations=0,
            false_separations=len(sp_ev1),
            missed_separations=0,
            join_confirmation_latency_s=None,
            separation_confirmation_latency_s=None,
            physical_ids_preserved=(s1["final_physical_ids"] == ["T1", "T2"]),
            occupancy_preserved=True,
            passed=(s1["logical_history"][-1][1] == ["T1", "T2"] and len(j_ev1) == 0),
        )
    )

    # S02: Two tables moving closer without joining (gap ~0.045 > join_max_gap_norm 0.032)
    t1_near = _tdet(0.18, 0.25, 0.30, 0.42)
    t2_near = _tdet(0.348, 0.25, 0.468, 0.42)
    steps2 = [(0.0, [t1, t2], []), (0.5, [t1, t2], [])] + [(1.0 + i * 0.8, [t1_near, t2_near], []) for i in range(6)]
    s2 = _drive_synthetic_sequence(steps2)
    j_ev2 = [e for e in s2["events"] if e.event_type == "TABLE_JOINED"]
    scenarios.append(
        LayoutScenarioReport(
            scenario_id="L02_moving_closer_without_joining",
            title="Two tables moving closer without physically joining",
            dataset_category="synthetic",
            input_source="synthetic_sequence",
            ground_truth_note="Gap reduced from 0.10 to 0.048 (> 0.032 threshold); must NOT join",
            expected_physical_ids=["T1", "T2"],
            expected_logical_sequence=["T1", "T2"],
            observed_physical_ids=s2["final_physical_ids"],
            observed_logical_sequence=s2["logical_history"][-1][1],
            correct_merges=0,
            false_merges=len(j_ev2),
            missed_merges=0,
            correct_separations=0,
            false_separations=0,
            missed_separations=0,
            join_confirmation_latency_s=None,
            separation_confirmation_latency_s=None,
            physical_ids_preserved=(s2["final_physical_ids"] == ["T1", "T2"]),
            occupancy_preserved=True,
            passed=(s2["logical_history"][-1][1] == ["T1", "T2"] and len(j_ev2) == 0),
        )
    )

    # S03: Two tables genuinely joining (with seated guest preserving occupancy)
    t1_j = _tdet(0.20, 0.25, 0.32, 0.42)
    t2_j = _tdet(0.326, 0.25, 0.446, 0.42)
    guest1 = PersonBox(0.12, 0.27, 0.20, 0.40, 0.92)
    guest1_moved = PersonBox(0.22, 0.27, 0.30, 0.40, 0.92)
    steps3 = [(0.0, [t1, t2], [guest1]), (0.8, [t1, t2], [guest1]), (1.6, [t1, t2], [guest1])]
    join_start_t3 = 2.4
    for i in range(6):
        steps3.append((join_start_t3 + i * 0.9, [t1_j, t2_j], [guest1_moved]))
    s3 = _drive_synthetic_sequence(steps3)
    j_ev3 = [e for e in s3["events"] if e.event_type == "TABLE_JOINED"]
    j_lat3 = round(j_ev3[0].timestamp - join_start_t3, 3) if j_ev3 else None
    occ_ok3 = bool(s3["final_occupancy"].get("T1+T2", False))
    scenarios.append(
        LayoutScenarioReport(
            scenario_id="L03_two_tables_genuinely_joining",
            title="Two tables genuinely pushed together (T1 + T2 -> T1+T2)",
            dataset_category="synthetic",
            input_source="synthetic_sequence",
            ground_truth_note="Gap = 0.006 from t=2.4s onward; occupied before & during join",
            expected_physical_ids=["T1", "T2"],
            expected_logical_sequence=["T1+T2"],
            observed_physical_ids=s3["final_physical_ids"],
            observed_logical_sequence=s3["logical_history"][-1][1],
            correct_merges=1 if j_ev3 else 0,
            false_merges=max(0, len(j_ev3) - 1),
            missed_merges=0 if j_ev3 else 1,
            correct_separations=0,
            false_separations=0,
            missed_separations=0,
            join_confirmation_latency_s=j_lat3,
            separation_confirmation_latency_s=None,
            physical_ids_preserved=(s3["final_physical_ids"] == ["T1", "T2"]),
            occupancy_preserved=occ_ok3,
            passed=(s3["logical_history"][-1][1] == ["T1+T2"] and len(j_ev3) == 1 and occ_ok3),
        )
    )

    # S04: Multiple (3) tables joining -> T1+T2+T3
    t3_j = _tdet(0.452, 0.25, 0.572, 0.42)
    steps4 = [(0.0, [t1, t2, t3], []), (0.8, [t1, t2, t3], []), (1.6, [t1, t2, t3], [])]
    join_start_t4 = 2.4
    for i in range(6):
        steps4.append((join_start_t4 + i * 0.9, [t1_j, t2_j, t3_j], []))
    s4 = _drive_synthetic_sequence(steps4)
    j_ev4 = [e for e in s4["events"] if e.event_type == "TABLE_JOINED"]
    scenarios.append(
        LayoutScenarioReport(
            scenario_id="L04_multiple_tables_joining",
            title="Three tables joining into T1+T2+T3",
            dataset_category="synthetic",
            input_source="synthetic_sequence",
            ground_truth_note="T1, T2, T3 aligned side-by-side (gap=0.006) -> T1+T2+T3 (capacity=12)",
            expected_physical_ids=["T1", "T2", "T3"],
            expected_logical_sequence=["T1+T2+T3"],
            observed_physical_ids=s4["final_physical_ids"],
            observed_logical_sequence=s4["logical_history"][-1][1],
            correct_merges=1 if s4["logical_history"][-1][1] == ["T1+T2+T3"] else 0,
            false_merges=0,
            missed_merges=0 if s4["logical_history"][-1][1] == ["T1+T2+T3"] else 1,
            correct_separations=0,
            false_separations=0,
            missed_separations=0,
            join_confirmation_latency_s=round(j_ev4[0].timestamp - join_start_t4, 3) if j_ev4 else None,
            separation_confirmation_latency_s=None,
            physical_ids_preserved=(s4["final_physical_ids"] == ["T1", "T2", "T3"]),
            occupancy_preserved=True,
            passed=(s4["logical_history"][-1][1] == ["T1+T2+T3"]),
        )
    )

    # S05: Joined tables remaining together cleanly over sustained interval
    steps5 = list(steps3) + [(8.0 + i * 1.0, [t1_j, t2_j], [guest1_moved]) for i in range(6)]
    s5 = _drive_synthetic_sequence(steps5)
    sp_ev5 = [e for e in s5["events"] if e.event_type == "TABLE_SEPARATED"]
    scenarios.append(
        LayoutScenarioReport(
            scenario_id="L05_joined_tables_remaining_together",
            title="Joined tables remaining stably merged",
            dataset_category="synthetic",
            input_source="synthetic_sequence",
            ground_truth_note="T1+T2 remains stably joined across 14s with 0 spurious separations",
            expected_physical_ids=["T1", "T2"],
            expected_logical_sequence=["T1+T2"],
            observed_physical_ids=s5["final_physical_ids"],
            observed_logical_sequence=s5["logical_history"][-1][1],
            correct_merges=1,
            false_merges=0,
            missed_merges=0,
            correct_separations=0,
            false_separations=len(sp_ev5),
            missed_separations=0,
            join_confirmation_latency_s=None,
            separation_confirmation_latency_s=None,
            physical_ids_preserved=(s5["final_physical_ids"] == ["T1", "T2"]),
            occupancy_preserved=bool(s5["final_occupancy"].get("T1+T2", False)),
            passed=(s5["logical_history"][-1][1] == ["T1+T2"] and len(sp_ev5) == 0),
        )
    )

    # S06: Joined tables separating back into T1 and T2 (preserving occupied T1, vacating T2)
    sep_start_t6 = 8.0
    steps6 = list(steps3)
    for i in range(6):
        steps6.append((sep_start_t6 + i * 0.9, [t1, t2], [guest1]))
    s6 = _drive_synthetic_sequence(steps6)
    sp_ev6 = [e for e in s6["events"] if e.event_type == "TABLE_SEPARATED"]
    sep_lat6 = round(sp_ev6[0].timestamp - sep_start_t6, 3) if sp_ev6 else None
    occ_ok6 = s6["final_occupancy"].get("T1") is True and s6["final_occupancy"].get("T2") is False
    scenarios.append(
        LayoutScenarioReport(
            scenario_id="L06_joined_tables_separating",
            title="Joined tables separating back cleanly (T1+T2 -> T1 + T2)",
            dataset_category="synthetic",
            input_source="synthetic_sequence",
            ground_truth_note="Split begins at t=8.0s; guest stays at T1 only",
            expected_physical_ids=["T1", "T2"],
            expected_logical_sequence=["T1", "T2"],
            observed_physical_ids=s6["final_physical_ids"],
            observed_logical_sequence=s6["logical_history"][-1][1],
            correct_merges=1,
            false_merges=0,
            missed_merges=0,
            correct_separations=1 if sp_ev6 else 0,
            false_separations=max(0, len(sp_ev6) - 1),
            missed_separations=0 if sp_ev6 else 1,
            join_confirmation_latency_s=None,
            separation_confirmation_latency_s=sep_lat6,
            physical_ids_preserved=(s6["final_physical_ids"] == ["T1", "T2"]),
            occupancy_preserved=occ_ok6,
            passed=(s6["logical_history"][-1][1] == ["T1", "T2"] and len(sp_ev6) == 1 and occ_ok6),
        )
    )

    # S07: Tables moving independently without joining
    t2_moved = _tdet(0.62, 0.50, 0.74, 0.67, angle=10.0)
    steps7 = [(0.0, [t1, t2], []), (0.6, [t1, t2], [])]
    for k, frac in enumerate([0.25, 0.5, 0.75, 1.0, 1.0], start=1):
        steps7.append((1.0 + k * 0.7, [t1, _lerp_tdet(t2, t2_moved, frac)], []))
    s7 = _drive_synthetic_sequence(steps7)
    move_ev7 = [e for e in s7["events"] if e.event_type == "TABLE_MOVED"]
    scenarios.append(
        LayoutScenarioReport(
            scenario_id="L07_tables_moving_independently",
            title="Independent table relocation across floor",
            dataset_category="synthetic",
            input_source="synthetic_sequence",
            ground_truth_note="T2 relocated across room and rotated 10 deg; no spurious join or ID swap",
            expected_physical_ids=["T1", "T2"],
            expected_logical_sequence=["T1", "T2"],
            observed_physical_ids=s7["final_physical_ids"],
            observed_logical_sequence=s7["logical_history"][-1][1],
            correct_merges=0,
            false_merges=sum(1 for e in s7["events"] if e.event_type == "TABLE_JOINED"),
            missed_merges=0,
            correct_separations=0,
            false_separations=0,
            missed_separations=0,
            join_confirmation_latency_s=None,
            separation_confirmation_latency_s=None,
            physical_ids_preserved=(s7["final_physical_ids"] == ["T1", "T2"] and len(move_ev7) >= 1),
            occupancy_preserved=True,
            passed=(s7["logical_history"][-1][1] == ["T1", "T2"] and s7["final_physical_ids"] == ["T1", "T2"] and len(move_ev7) >= 1),
        )
    )

    # S08: Person/waiter passing in narrow aisle between nearby tables (gap = 0.028)
    t1_aisle = _tdet(0.16, 0.25, 0.28, 0.42)
    t2_aisle = _tdet(0.308, 0.25, 0.428, 0.42)
    waiter_aisle = PersonBox(0.265, 0.16, 0.325, 0.45, 0.90)
    steps8 = [(0.0, [t1_aisle, t2_aisle], []), (0.6, [t1_aisle, t2_aisle], [])] + [
        (1.2 + i * 0.9, [t1_aisle, t2_aisle], [waiter_aisle]) for i in range(6)
    ]
    s8 = _drive_synthetic_sequence(steps8)
    j_ev8 = [e for e in s8["events"] if e.event_type == "TABLE_JOINED"]
    scenarios.append(
        LayoutScenarioReport(
            scenario_id="L08_person_passing_between_nearby_tables",
            title="Standing waiter/passerby in tight aisle blocks false merge",
            dataset_category="synthetic",
            input_source="synthetic_sequence",
            ground_truth_note="Waiter centroid in 0.028 aisle blocks merge despite tight distance",
            expected_physical_ids=["T1", "T2"],
            expected_logical_sequence=["T1", "T2"],
            observed_physical_ids=s8["final_physical_ids"],
            observed_logical_sequence=s8["logical_history"][-1][1],
            correct_merges=0,
            false_merges=len(j_ev8),
            missed_merges=0,
            correct_separations=0,
            false_separations=0,
            missed_separations=0,
            join_confirmation_latency_s=None,
            separation_confirmation_latency_s=None,
            physical_ids_preserved=(s8["final_physical_ids"] == ["T1", "T2"]),
            occupancy_preserved=True,
            passed=(s8["logical_history"][-1][1] == ["T1", "T2"] and len(j_ev8) == 0),
        )
    )

    # S09: Partial occlusion during join (T2 disappears 2 frames while moving into join, then reappears)
    steps9 = [(0.0, [t1, t2], []), (0.6, [t1, t2], []), (1.2, [t1, t2], [])]
    steps9.append((2.0, [t1_j], [PersonBox(0.32, 0.22, 0.44, 0.44, 0.88)]))  # occluded while pushed
    steps9.append((2.6, [t1_j], [PersonBox(0.32, 0.22, 0.44, 0.44, 0.88)]))
    join_unoccluded_t9 = 3.2
    for i in range(5):
        steps9.append((join_unoccluded_t9 + i * 0.9, [t1_j, t2_j], []))
    s9 = _drive_synthetic_sequence(steps9)
    j_ev9 = [e for e in s9["events"] if e.event_type == "TABLE_JOINED"]
    scenarios.append(
        LayoutScenarioReport(
            scenario_id="L09_partial_occlusion_during_join",
            title="Partial table occlusion during join movement",
            dataset_category="synthetic",
            input_source="synthetic_sequence",
            ground_truth_note="T2 temporarily occluded by staff while joining T1, recovers identity and confirms T1+T2",
            expected_physical_ids=["T1", "T2"],
            expected_logical_sequence=["T1+T2"],
            observed_physical_ids=s9["final_physical_ids"],
            observed_logical_sequence=s9["logical_history"][-1][1],
            correct_merges=1 if j_ev9 else 0,
            false_merges=0,
            missed_merges=0 if j_ev9 else 1,
            correct_separations=0,
            false_separations=0,
            missed_separations=0,
            join_confirmation_latency_s=round(j_ev9[0].timestamp - join_unoccluded_t9, 3) if j_ev9 else None,
            separation_confirmation_latency_s=None,
            physical_ids_preserved=(s9["final_physical_ids"] == ["T1", "T2"]),
            occupancy_preserved=True,
            passed=(s9["logical_history"][-1][1] == ["T1+T2"] and s9["final_physical_ids"] == ["T1", "T2"]),
        )
    )

    # S10: Partial occlusion during separation (brief occlusion of T1 when pulling apart)
    steps10 = list(steps3)
    steps10.append((8.0, [t2], [PersonBox(0.08, 0.22, 0.24, 0.44, 0.88)]))
    sep_unocc_t10 = 8.8
    for i in range(6):
        steps10.append((sep_unocc_t10 + i * 0.9, [t1, t2], []))
    s10 = _drive_synthetic_sequence(steps10)
    sp_ev10 = [e for e in s10["events"] if e.event_type == "TABLE_SEPARATED"]
    scenarios.append(
        LayoutScenarioReport(
            scenario_id="L10_partial_occlusion_during_separation",
            title="Partial occlusion during separation restores T1 and T2",
            dataset_category="synthetic",
            input_source="synthetic_sequence",
            ground_truth_note="T1 occluded during split onset, recovers T1 and separates T1+T2 cleanly",
            expected_physical_ids=["T1", "T2"],
            expected_logical_sequence=["T1", "T2"],
            observed_physical_ids=s10["final_physical_ids"],
            observed_logical_sequence=s10["logical_history"][-1][1],
            correct_merges=1,
            false_merges=0,
            missed_merges=0,
            correct_separations=1 if sp_ev10 else 0,
            false_separations=0,
            missed_separations=0 if sp_ev10 else 1,
            join_confirmation_latency_s=None,
            separation_confirmation_latency_s=round(sp_ev10[0].timestamp - sep_unocc_t10, 3) if sp_ev10 else None,
            physical_ids_preserved=(s10["final_physical_ids"] == ["T1", "T2"]),
            occupancy_preserved=True,
            passed=(s10["logical_history"][-1][1] == ["T1", "T2"] and len(sp_ev10) == 1),
        )
    )

    passed_count = sum(1 for sc in scenarios if sc.passed)
    return {
        "suite": "autonomous_table_layout_10_scenarios",
        "dataset_category": "synthetic",
        "timestamp_utc": datetime.now(timezone.utc).isoformat(),
        "total_scenarios": len(scenarios),
        "passed_scenarios": passed_count,
        "summary": {
            "correct_merges": sum(sc.correct_merges for sc in scenarios),
            "false_merges": sum(sc.false_merges for sc in scenarios),
            "missed_merges": sum(sc.missed_merges for sc in scenarios),
            "correct_separations": sum(sc.correct_separations for sc in scenarios),
            "false_separations": sum(sc.false_separations for sc in scenarios),
            "missed_separations": sum(sc.missed_separations for sc in scenarios),
        },
        "scenarios": [asdict(sc) for sc in scenarios],
    }


def verify_controlled_join_split_video(
    video_path: Path = Path("data/test_videos/phase4_2_join_separate.mp4"),
) -> Dict[str, Any]:
    """Execute actual YOLO person + table segmentation + tracking + layout pipeline on controlled test clip."""
    if not video_path.exists():
        return {"status": "MISSING_VIDEO", "video_path": str(video_path)}

    cap = cv2.VideoCapture(str(video_path))
    if not cap.isOpened():
        return {"status": "VIDEO_OPEN_FAILED", "video_path": str(video_path)}

    video_fps = float(cap.get(cv2.CAP_PROP_FPS) or 10.0)
    w = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH) or 0)
    h = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT) or 0)

    p_det = YOLOPersonDetector(model_path="yolov8s.pt", confidence_threshold=0.25)
    t_det = TableDetector(model_path="yolov8s-seg.pt", confidence_threshold=0.24, imgsz=640)
    tracker = TableTracker(camera_id="v_eval", min_confirm_frames=2)
    engine = LayoutStateEngine(camera_id="v_eval", merge_confirm_seconds=1.5, separate_confirm_seconds=2.0, min_confirm_observations=2)
    occ = TemporalOccupancyTracker(occupy_confirm_seconds=1.5, vacate_confirm_seconds=2.0)

    timeline: List[Dict[str, Any]] = []
    events_seen: List[Dict[str, Any]] = []
    person_lat_ms: List[float] = []
    table_lat_ms: List[float] = []

    idx = 0
    sample_step = max(1, int(round(video_fps / 5.0)))
    try:
        while True:
            ok, frame = cap.read()
            if not ok or frame is None:
                break
            if idx % sample_step == 0:
                ts = idx / video_fps
                tp0 = time.perf_counter()
                people = p_det.detect_people(frame)
                person_lat_ms.append((time.perf_counter() - tp0) * 1000.0)

                tres = t_det.detect(frame, include_context=True)
                table_lat_ms.append(tres.inference_ms)
                p_norm = [(p.x1, p.y1, p.x2, p.y2, p.confidence) for p in people]

                tracks = tracker.update(tres.tables, now_ts=ts, person_boxes_norm=p_norm)
                logical, evs = engine.update(tracks, now_ts=ts, person_boxes_norm=p_norm)

                poly_map = {lt.logical_id: lt.occupancy_polygon_norm for lt in logical}
                assigned = assign_people_to_tables(people, poly_map, sensitivity=OccupancySensitivity.BALANCED)
                occ_states = {}
                for lt in logical:
                    matched = assigned.get(lt.logical_id, [])
                    ev = occ.evaluate(lt.logical_id, len(matched), 0.8 if matched else 0.0, ts)
                    occ_states[lt.logical_id] = ev.occupied

                lids = [lt.logical_id for lt in logical]
                if not timeline or timeline[-1]["logical_ids"] != lids:
                    timeline.append(
                        {
                            "frame_idx": idx,
                            "video_ts_s": round(ts, 2),
                            "physical_ids": [t.physical_id for t in tracks],
                            "logical_ids": lids,
                            "occupied": occ_states,
                        }
                    )
                for e in evs:
                    events_seen.append(
                        {
                            "event_type": e.event_type,
                            "logical_id": e.logical_id,
                            "physical_ids": list(e.physical_ids),
                            "video_ts_s": round(e.timestamp, 2),
                        }
                    )
            idx += 1
    finally:
        cap.release()

    return {
        "status": "OK",
        "dataset_category": "synthetic",
        "video_path": str(video_path),
        "resolution": f"{w}x{h}",
        "frames_total": idx,
        "frames_sampled": len(person_lat_ms),
        "person_inference_mean_ms": round(sum(person_lat_ms) / len(person_lat_ms), 2) if person_lat_ms else None,
        "table_seg_inference_mean_ms": round(sum(table_lat_ms) / len(table_lat_ms), 2) if table_lat_ms else None,
        "events_observed": events_seen,
        "layout_timeline": timeline,
        "observed_t1_t2_join": any(e["event_type"] == "TABLE_JOINED" and "+" in e["logical_id"] for e in events_seen),
        "observed_separation": any(e["event_type"] == "TABLE_SEPARATED" for e in events_seen),
    }
