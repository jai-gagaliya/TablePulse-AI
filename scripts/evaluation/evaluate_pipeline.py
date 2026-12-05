#!/usr/bin/env python3
"""CLI for labelled detection, occupancy, tracking, and 10-scenario autonomous layout evaluation."""

from __future__ import annotations

import argparse
import json
import sys
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import List

import cv2

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from cv_engine.detector import YOLOPersonDetector  # noqa: E402
from cv_engine.evaluation.detection_eval import PredictedBox, evaluate_detections, summarize_segmentation_polygons  # noqa: E402
from cv_engine.evaluation.hardware import collect_hardware_info  # noqa: E402
from cv_engine.evaluation.layout_eval import run_layout_evaluation_suite, verify_controlled_join_split_video  # noqa: E402
from cv_engine.evaluation.occupancy_eval import PredictedOccupancySample, evaluate_occupancy_sequence  # noqa: E402
from cv_engine.evaluation.reporting import save_experiment_artifacts  # noqa: E402
from cv_engine.evaluation.schema import load_and_validate_dataset  # noqa: E402
from cv_engine.evaluation.tracking_eval import PredictedTrackObservation, evaluate_physical_tracking  # noqa: E402
from cv_engine.geometry import OccupancySensitivity, assign_people_to_tables  # noqa: E402
from cv_engine.state_machine import TemporalOccupancyTracker  # noqa: E402
from cv_engine.table_detector import TableDetector  # noqa: E402
from cv_engine.table_tracker import TableTracker  # noqa: E402


def _exp_id(prefix: str) -> str:
    return f"{prefix}_{datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')}_{uuid.uuid4().hex[:6]}"


def main() -> None:
    parser = argparse.ArgumentParser(description="TablePulse AI CV Evaluation Suite CLI")
    parser.add_argument("--out-dir", default=str(ROOT / "benchmarks" / "outputs"), help="Artifact output directory")
    sub = parser.add_subparsers(dest="task", required=True)

    p_det = sub.add_parser("detections", help="Evaluate YOLO person or table detection against labelled GT JSON")
    p_det.add_argument("--annotations", required=True)
    p_det.add_argument("--video", required=True)
    p_det.add_argument("--target", choices=["person", "table"], default="person")
    p_det.add_argument("--model", default="yolov8s.pt")
    p_det.add_argument("--conf", type=float, default=0.40)
    p_det.add_argument("--iou", type=float, default=0.50)

    p_occ = sub.add_parser("occupancy", help="Evaluate temporal occupancy against labelled GT JSON")
    p_occ.add_argument("--annotations", required=True)
    p_occ.add_argument("--video", required=True)
    p_occ.add_argument("--model", default="yolov8s.pt")
    p_occ.add_argument("--conf", type=float, default=0.40)

    p_trk = sub.add_parser("tracking", help="Evaluate persistent physical table tracking against labelled GT JSON")
    p_trk.add_argument("--annotations", required=True)
    p_trk.add_argument("--video", required=True)
    p_trk.add_argument("--table-model", default="yolov8s-seg.pt")
    p_trk.add_argument("--conf", type=float, default=0.24)
    p_trk.add_argument("--iou", type=float, default=0.50)

    sub.add_parser("layout-suite", help="Execute 10-scenario synthetic table joining/separation benchmark")
    p_vid = sub.add_parser("controlled-video", help="Execute actual CV join/split evaluation on test video")
    p_vid.add_argument("--video", default=str(ROOT / "data" / "test_videos" / "phase4_2_join_separate.mp4"))

    args = parser.parse_args()
    out_root = Path(args.out_dir)

    if args.task == "layout-suite":
        res = run_layout_evaluation_suite()
        res["experiment_id"] = _exp_id("LAY10")
        res["experiment_type"] = "autonomous_layout_evaluation"
        res["hardware"] = collect_hardware_info()
        paths = save_experiment_artifacts(res, out_root)
        print(json.dumps({"experiment_id": res["experiment_id"], "artifacts": paths, "summary": res["summary"], "passed": f"{res['passed_scenarios']}/{res['total_scenarios']}"}, indent=2))
        return

    if args.task == "controlled-video":
        res = verify_controlled_join_split_video(Path(args.video))
        res["experiment_id"] = _exp_id("CVID")
        res["experiment_type"] = "controlled_video_join_split_evaluation"
        res["timestamp_utc"] = datetime.now(timezone.utc).isoformat()
        res["hardware"] = collect_hardware_info()
        paths = save_experiment_artifacts(res, out_root)
        print(json.dumps({"experiment_id": res["experiment_id"], "artifacts": paths, "result": res}, indent=2))
        return

    ds = load_and_validate_dataset(Path(args.annotations))
    cap = cv2.VideoCapture(args.video)
    if not cap.isOpened():
        raise SystemExit(f"ERROR: Could not open video {args.video}")
    frames_by_idx = {}
    idx = 0
    wanted = {f.frame_idx for f in ds.frames}
    max_wanted = max(wanted) if wanted else -1
    try:
        while idx <= max_wanted:
            ok, fr = cap.read()
            if not ok or fr is None:
                break
            if idx in wanted:
                frames_by_idx[idx] = fr
            idx += 1
    finally:
        cap.release()

    if args.task == "detections":
        preds: List[PredictedBox] = []
        if args.target == "person":
            det = YOLOPersonDetector(model_path=args.model, confidence_threshold=args.conf)
            for f in ds.frames:
                fr = frames_by_idx.get(f.frame_idx)
                if fr is None:
                    continue
                for pb in det.detect_people(fr):
                    preds.append(PredictedBox(f.frame_idx, (pb.x1, pb.y1, pb.x2, pb.y2), pb.confidence, "person"))
            metrics = evaluate_detections(ds, preds, target_class="person", iou_threshold=args.iou)
        else:
            td = TableDetector(model_path=args.model, confidence_threshold=args.conf)
            for f in ds.frames:
                fr = frames_by_idx.get(f.frame_idx)
                if fr is None:
                    continue
                for tb in td.detect(fr, include_context=False).tables:
                    preds.append(PredictedBox(f.frame_idx, tb.bbox_norm, tb.confidence, "table", tuple(tb.polygon_norm)))
            metrics = summarize_segmentation_polygons(ds, preds, iou_threshold=args.iou)
        payload = {"experiment_id": _exp_id("DET"), "experiment_type": "detection_evaluation", "timestamp_utc": datetime.now(timezone.utc).isoformat(), "hardware": collect_hardware_info(), "metrics": metrics}
        paths = save_experiment_artifacts(payload, out_root)
        print(json.dumps({"artifacts": paths, "metrics": metrics}, indent=2))
        return

    if args.task == "occupancy":
        det = YOLOPersonDetector(model_path=args.model, confidence_threshold=args.conf)
        occ_tracker = TemporalOccupancyTracker()
        samples: List[PredictedOccupancySample] = []
        for f in ds.frames:
            fr = frames_by_idx.get(f.frame_idx)
            if fr is None:
                continue
            polys = {t.physical_id: (t.polygon_norm if len(t.polygon_norm) >= 3 else [(t.bbox_norm[0], t.bbox_norm[1]), (t.bbox_norm[2], t.bbox_norm[1]), (t.bbox_norm[2], t.bbox_norm[3]), (t.bbox_norm[0], t.bbox_norm[3])]) for t in f.tables}
            people = det.detect_people(fr)
            assigned = assign_people_to_tables(people, polys, sensitivity=OccupancySensitivity.BALANCED)
            for tid in polys:
                matched = assigned.get(tid, [])
                ev = occ_tracker.evaluate(tid, len(matched), 0.8 if matched else 0.0, f.timestamp_s)
                samples.append(PredictedOccupancySample(f.frame_idx, f.timestamp_s, tid, ev.occupied))
        metrics = evaluate_occupancy_sequence(ds, samples)
        payload = {"experiment_id": _exp_id("OCC"), "experiment_type": "occupancy_evaluation", "timestamp_utc": datetime.now(timezone.utc).isoformat(), "hardware": collect_hardware_info(), "metrics": metrics}
        paths = save_experiment_artifacts(payload, out_root)
        print(json.dumps({"artifacts": paths, "metrics": metrics}, indent=2))
        return

    if args.task == "tracking":
        td = TableDetector(model_path=args.table_model, confidence_threshold=args.conf)
        tracker = TableTracker(camera_id="eval_cam", min_confirm_frames=2)
        obs: List[PredictedTrackObservation] = []
        for f in ds.frames:
            fr = frames_by_idx.get(f.frame_idx)
            if fr is None:
                continue
            tres = td.detect(fr, include_context=True)
            tracks = tracker.update(tres.tables, now_ts=f.timestamp_s, person_boxes_norm=tres.person_boxes_norm)
            for tr in tracks:
                obs.append(PredictedTrackObservation(f.frame_idx, f.timestamp_s, tr.physical_id, tr.bbox_norm, tr.state))
        metrics = evaluate_physical_tracking(ds, obs, iou_threshold=args.iou)
        payload = {"experiment_id": _exp_id("TRK"), "experiment_type": "tracking_evaluation", "timestamp_utc": datetime.now(timezone.utc).isoformat(), "hardware": collect_hardware_info(), "metrics": metrics}
        paths = save_experiment_artifacts(payload, out_root)
        print(json.dumps({"artifacts": paths, "metrics": metrics}, indent=2))


if __name__ == "__main__":
    main()
