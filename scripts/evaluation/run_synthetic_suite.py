#!/usr/bin/env python3
"""Run all 20 synthetic restaurant scenarios through the real TablePulse AI CV pipeline and export metrics + visuals."""

from __future__ import annotations

import argparse
import csv
import json
import sys
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Tuple

import cv2

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from cv_engine.detector import YOLOPersonDetector  # noqa: E402
from cv_engine.evaluation.detection_eval import PredictedBox, evaluate_detections, summarize_segmentation_polygons  # noqa: E402
from cv_engine.evaluation.hardware import collect_hardware_info  # noqa: E402
from cv_engine.evaluation.occupancy_eval import PredictedOccupancySample, evaluate_occupancy_sequence  # noqa: E402
from cv_engine.evaluation.tracking_eval import PredictedTrackObservation, evaluate_physical_tracking  # noqa: E402
from cv_engine.geometry import OccupancySensitivity, assign_people_to_tables  # noqa: E402
from cv_engine.layout_intelligence import LayoutStateEngine  # noqa: E402
from cv_engine.state_machine import TemporalOccupancyTracker  # noqa: E402
from cv_engine.table_detector import TableDetector  # noqa: E402
from cv_engine.table_tracker import SeedTableSpec, TableTracker  # noqa: E402
from datasets.synthetic.generator import SyntheticRestaurantGenerator, build_all_20_scenarios  # noqa: E402


def _render_suite_visuals(
    scenario_rows: List[Dict[str, Any]],
    agg_cm: Dict[str, int],
    timelines: Dict[str, Any],
    out_dir: Path,
) -> List[str]:
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    import numpy as np

    charts: List[str] = []

    # 1. Per-scenario Person F1, Table Recall, and Occupancy F1 chart
    ids = [r["scenario_id"].split("_", 1)[0] for r in scenario_rows]
    p_f1 = [r["person_f1"] for r in scenario_rows]
    t_rec = [r["table_recall"] for r in scenario_rows]
    o_f1 = [r["occupancy_f1"] for r in scenario_rows]

    fig, ax = plt.subplots(figsize=(12, 5.2))
    x = np.arange(len(ids))
    w = 0.27
    ax.bar(x - w, p_f1, width=w, label="Person Detection F1 (yolov8s)", color="#2563eb")
    ax.bar(x, t_rec, width=w, label="Table Seg Recall (yolov8s-seg)", color="#d97706")
    ax.bar(x + w, o_f1, width=w, label="Temporal Occupancy F1", color="#059669")
    ax.set_xticks(x)
    ax.set_xticklabels(ids, rotation=35, ha="right")
    ax.set_ylim(0, 1.08)
    ax.set_ylabel("Score [0..1]")
    ax.set_title("Synthetic 20-Scenario CV Evaluation (dataset_category=synthetic, NOT real-world accuracy)", fontsize=10)
    ax.legend()
    ax.grid(axis="y", alpha=0.25)
    fig.tight_layout()
    c1 = out_dir / "synthetic_20_scenario_metrics.png"
    fig.savefig(c1, dpi=150)
    plt.close(fig)
    charts.append(str(c1))

    # 2. Aggregate Occupancy Confusion Matrix
    cm_arr = np.array(
        [
            [agg_cm["tn_vacant"], agg_cm["fp_occupied"]],
            [agg_cm["fn_vacant"], agg_cm["tp_occupied"]],
        ]
    )
    fig, ax = plt.subplots(figsize=(5.2, 4.4))
    im = ax.imshow(cm_arr, cmap="Blues")
    ax.set_xticks([0, 1])
    ax.set_yticks([0, 1])
    ax.set_xticklabels(["Pred Vacant", "Pred Occupied"])
    ax.set_yticklabels(["GT Vacant", "GT Occupied"])
    for r_i in range(2):
        for c_i in range(2):
            ax.text(c_i, r_i, str(cm_arr[r_i, c_i]), ha="center", va="center", color="black", fontsize=12, fontweight="bold")
    ax.set_title("Aggregate Synthetic Occupancy Confusion Matrix\n(yolov8s + Geometry + Temporal FSM)", fontsize=10)
    fig.colorbar(im, ax=ax, fraction=0.046)
    fig.tight_layout()
    c2 = out_dir / "synthetic_occupancy_confusion_matrix.png"
    fig.savefig(c2, dpi=150)
    plt.close(fig)
    charts.append(str(c2))

    # 3. Occupancy & Layout Timeline for S13 & S14
    if timelines:
        fig, axes = plt.subplots(len(timelines), 1, figsize=(10, 3.2 * len(timelines)), squeeze=False)
        for ax_idx, (sc_id, tl) in enumerate(timelines.items()):
            ax = axes[ax_idx][0]
            ts = tl["timestamps"]
            gt_occ = [1 if any(tl["gt_occ"][i].values()) else 0 for i in range(len(ts))]
            pr_occ = [1.05 if any(tl["pred_occ"][i].values()) else 0.05 for i in range(len(ts))]
            ax.step(ts, gt_occ, where="post", label="GT Any Table Occupied", color="#0f766e", linewidth=2)
            ax.step(ts, pr_occ, where="post", label="Pred Any Table Occupied", color="#2563eb", linestyle="--", linewidth=1.8)
            for ev in tl["layout_events"]:
                ax.axvline(ev["ts"], color="#dc2626", linestyle=":", alpha=0.8)
                ax.text(ev["ts"] + 0.1, 0.55, f"{ev['event_type']} ({ev['logical_id']})", fontsize=8, color="#b91c1c", rotation=90)
            ax.set_ylim(-0.15, 1.3)
            ax.set_yticks([0, 1])
            ax.set_yticklabels(["Vacant", "Occupied"])
            ax.set_xlabel("Time (s)")
            ax.set_title(f"{sc_id}: Occupancy & Detected Layout Timeline (synthetic)", fontsize=10)
            ax.legend(loc="upper right", fontsize=8)
            ax.grid(alpha=0.25)
        fig.tight_layout()
        c3 = out_dir / "synthetic_occupancy_layout_timelines.png"
        fig.savefig(c3, dpi=150)
        plt.close(fig)
        charts.append(str(c3))

    return charts


def _evaluate_one_scenario(
    sc_cfg,
    gen: SyntheticRestaurantGenerator,
    gen_dir: Path,
    pdet: YOLOPersonDetector,
    tdet: TableDetector,
    annotated_out_dir: Path,
    save_visual_sample: bool = False,
) -> Tuple[Dict[str, Any], Dict[str, Any]]:
    artifacts = gen.generate(sc_cfg, gen_dir)
    ds = artifacts["dataset"]

    cap = cv2.VideoCapture(artifacts["video_path"])
    frames: List[Any] = []
    try:
        while True:
            ok, fr = cap.read()
            if not ok or fr is None:
                break
            frames.append(fr)
    finally:
        cap.release()

    # Build seeded table specs from Frame 0 ground truth to test physical tracking & layout
    seeds: List[SeedTableSpec] = []
    if ds.frames and ds.frames[0].tables:
        for gt_t in ds.frames[0].tables:
            seeds.append(SeedTableSpec(physical_id=gt_t.physical_id, bbox_norm=gt_t.bbox_norm, capacity=4))

    tracker = TableTracker(camera_id=sc_cfg.scenario_id, seed_tables=seeds or None, min_confirm_frames=2)
    layout_engine = LayoutStateEngine(
        camera_id=sc_cfg.scenario_id,
        merge_confirm_seconds=2.0,
        separate_confirm_seconds=2.0,
        min_confirm_observations=3,
    )
    occ_tracker = TemporalOccupancyTracker(
        occupy_confirm_seconds=2.0,
        vacate_confirm_seconds=4.0,
        grace_period_seconds=2.0,
    )

    person_preds: List[PredictedBox] = []
    table_preds: List[PredictedBox] = []
    track_obs: List[PredictedTrackObservation] = []
    occ_preds: List[PredictedOccupancySample] = []
    layout_events_obs: List[Dict[str, Any]] = []
    final_logical_ids: List[str] = []
    final_physical_ids: List[str] = []

    timeline_data: Dict[str, Any] = {"timestamps": [], "gt_occ": [], "pred_occ": [], "layout_events": []}
    writer_vis = None
    if save_visual_sample:
        annotated_out_dir.mkdir(parents=True, exist_ok=True)
        writer_vis = cv2.VideoWriter(
            str(annotated_out_dir / f"{sc_cfg.scenario_id}_annotated.mp4"),
            cv2.VideoWriter_fourcc(*"mp4v"),
            float(sc_cfg.fps),
            (sc_cfg.width, sc_cfg.height),
        )

    inf_ms_list: List[float] = []
    try:
        for f_ann, frame in zip(ds.frames, frames):
            fidx = f_ann.frame_idx
            ts = f_ann.timestamp_s

            t0 = time.perf_counter()
            people = pdet.detect_people(frame)
            tres = tdet.detect(frame, include_context=True)
            inf_ms_list.append((time.perf_counter() - t0) * 1000.0)

            for pb in people:
                person_preds.append(PredictedBox(fidx, (pb.x1, pb.y1, pb.x2, pb.y2), pb.confidence, "person"))
            for tb in tres.tables:
                table_preds.append(PredictedBox(fidx, tb.bbox_norm, tb.confidence, "table", tuple(tb.polygon_norm)))

            p_norm = [(p.x1, p.y1, p.x2, p.y2, p.confidence) for p in people]
            tracks = tracker.update(tres.tables, now_ts=ts, person_boxes_norm=p_norm)
            logical, levs = layout_engine.update(tracks, now_ts=ts, person_boxes_norm=p_norm)

            final_physical_ids = [t.physical_id for t in tracks]
            final_logical_ids = [lt.logical_id for lt in logical]

            for tr in tracks:
                track_obs.append(PredictedTrackObservation(fidx, ts, tr.physical_id, tr.bbox_norm, tr.state))
            for ev in levs:
                ev_rec = {"event_type": ev.event_type, "logical_id": ev.logical_id, "physical_ids": list(ev.physical_ids), "ts": ts}
                layout_events_obs.append(ev_rec)
                timeline_data["layout_events"].append(ev_rec)

            # Evaluate occupancy against logical table polygons active in GT frame so occupancy eval is isolated from table-seg FN
            gt_group_polys: Dict[str, List[Tuple[float, float]]] = {}
            by_grp: Dict[str, List[Tuple[float, float, float, float]]] = {}
            for gt_t in f_ann.tables:
                lid = gt_t.logical_group_id or gt_t.physical_id
                by_grp.setdefault(lid, []).append(gt_t.bbox_norm)
            for lid, boxes in by_grp.items():
                gx1 = min(b[0] for b in boxes)
                gy1 = min(b[1] for b in boxes)
                gx2 = max(b[2] for b in boxes)
                gy2 = max(b[3] for b in boxes)
                gt_group_polys[lid] = [(gx1, gy1), (gx2, gy1), (gx2, gy2), (gx1, gy2)]

            assigned = assign_people_to_tables(people, gt_group_polys, sensitivity=OccupancySensitivity.BALANCED)
            pred_occ_frame: Dict[str, bool] = {}
            for lid in gt_group_polys:
                matched = assigned.get(lid, [])
                if fidx > 0 and timeline_data["pred_occ"]:
                    prev_occ_map = timeline_data["pred_occ"][-1]
                    if lid not in prev_occ_map and matched:
                        if any(prev_occ_map.get(k, False) for k in prev_occ_map if k in lid or lid in k):
                            occ_tracker.seed_occupied(lid, len(matched), ts)
                ev_o = occ_tracker.evaluate(lid, len(matched), 0.8 if matched else 0.0, ts)
                occ_preds.append(PredictedOccupancySample(fidx, ts, lid, ev_o.occupied))
                pred_occ_frame[lid] = ev_o.occupied

            timeline_data["timestamps"].append(ts)
            timeline_data["gt_occ"].append({o.table_id: o.occupied for o in f_ann.occupancy})
            timeline_data["pred_occ"].append(pred_occ_frame)

            if writer_vis is not None:
                vis = frame.copy()
                h, w = vis.shape[:2]
                for gp in f_ann.people:
                    cv2.rectangle(vis, (int(gp.bbox_norm[0]*w), int(gp.bbox_norm[1]*h)), (int(gp.bbox_norm[2]*w), int(gp.bbox_norm[3]*h)), (0, 200, 0), 2)
                for pb in people:
                    cv2.rectangle(vis, (int(pb.x1*w), int(pb.y1*h)), (int(pb.x2*w), int(pb.y2*h)), (255, 110, 0), 2)
                for tb in tres.tables:
                    cv2.rectangle(vis, (int(tb.bbox_norm[0]*w), int(tb.bbox_norm[1]*h)), (int(tb.bbox_norm[2]*w), int(tb.bbox_norm[3]*h)), (0, 140, 255), 2)
                cv2.putText(vis, f"{sc_cfg.scenario_id} t={ts:.1f}s logical={final_logical_ids}", (14, 28), cv2.FONT_HERSHEY_SIMPLEX, 0.6, (20, 20, 20), 2)
                writer_vis.write(vis)
    finally:
        if writer_vis is not None:
            writer_vis.release()

    det_person = evaluate_detections(ds, person_preds, target_class="person", iou_threshold=0.50)
    det_table = summarize_segmentation_polygons(ds, table_preds, iou_threshold=0.50)
    occ_eval = evaluate_occupancy_sequence(ds, occ_preds)
    trk_eval = evaluate_physical_tracking(ds, track_obs, iou_threshold=0.50)

    # Compare layout transitions against GT expected_transitions
    gt_joins = [tr for tr in ds.transitions if tr.event_type == "TABLE_JOINED"]
    gt_seps = [tr for tr in ds.transitions if tr.event_type == "TABLE_SEPARATED"]
    obs_joins = [e for e in layout_events_obs if e["event_type"] == "TABLE_JOINED"]
    obs_seps = [e for e in layout_events_obs if e["event_type"] == "TABLE_SEPARATED"]

    t_box = det_table["bbox_evaluation"]
    t_poly = det_table["polygon_evaluation"]
    row = {
        "scenario_id": sc_cfg.scenario_id,
        "title": sc_cfg.title,
        "dataset_category": "synthetic",
        "frames": len(ds.frames),
        "resolution": f"{sc_cfg.width}x{sc_cfg.height}",
        "mean_dual_cv_ms": round(sum(inf_ms_list) / len(inf_ms_list), 2) if inf_ms_list else None,
        "person_gt": det_person.get("ground_truth_count", 0),
        "person_tp": det_person.get("true_positives", 0),
        "person_fp": det_person.get("false_positives", 0),
        "person_fn": det_person.get("false_negatives", 0),
        "person_precision": det_person.get("precision", 0.0) if det_person.get("status") == "OK" else None,
        "person_recall": det_person.get("recall", 0.0) if det_person.get("status") == "OK" else None,
        "person_f1": det_person.get("f1", 0.0) if det_person.get("status") == "OK" else 1.0 if det_person.get("prediction_count", 0) == 0 else 0.0,
        "person_ap50": det_person.get("ap_50"),
        "person_iou": det_person.get("mean_tp_iou", 0.0),
        "table_precision": t_box.get("precision", 0.0),
        "table_recall": t_box.get("recall", 0.0),
        "table_box_iou": t_box.get("mean_tp_iou", 0.0),
        "table_poly_iou": t_poly.get("mean_tp_iou") if t_poly.get("status") == "OK" else None,
        "table_missed": t_box.get("false_negatives", 0),
        "table_duplicates": t_box.get("false_positives", 0),
        "occupancy_f1": occ_eval.get("f1", 0.0),
        "occupancy_precision": occ_eval.get("precision", 0.0),
        "occupancy_recall": occ_eval.get("recall", 0.0),
        "occupancy_false_trans": occ_eval.get("transitions", {}).get("false_transitions", 0),
        "occupancy_missed_trans": occ_eval.get("transitions", {}).get("missed_transitions", 0),
        "occupancy_latency_s": occ_eval.get("transitions", {}).get("confirmation_latency_mean_s"),
        "tracking_idf1": trk_eval.get("idf1", 0.0),
        "tracking_id_switches": trk_eval.get("id_switches", 0),
        "tracking_fragmentations": trk_eval.get("track_fragmentations", 0),
        "gt_joins": len(gt_joins),
        "obs_joins": len(obs_joins),
        "gt_seps": len(gt_seps),
        "obs_seps": len(obs_seps),
        "final_physical_ids": final_physical_ids,
        "final_logical_ids": final_logical_ids,
    }
    detail = {
        "scenario": row,
        "person_detection": det_person,
        "table_detection": det_table,
        "occupancy": occ_eval,
        "tracking": trk_eval,
        "layout_events": layout_events_obs,
        "timeline": timeline_data,
    }
    return row, detail


def main() -> None:
    parser = argparse.ArgumentParser(description="Run all 20 synthetic CV validation scenarios")
    parser.add_argument("--person-model", default="yolov8s.pt")
    parser.add_argument("--person-conf", type=float, default=0.35)
    parser.add_argument("--table-model", default="yolov8s-seg.pt")
    parser.add_argument("--table-conf", type=float, default=0.22)
    parser.add_argument("--seed", type=int, default=100)
    parser.add_argument("--gen-dir", default=str(ROOT / "datasets" / "synthetic" / "generated"))
    parser.add_argument("--out-dir", default=str(ROOT / "benchmarks" / "outputs"))
    args = parser.parse_args()

    exp_id = f"SYNTH20_{datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')}_{uuid.uuid4().hex[:6]}"
    exp_dir = Path(args.out_dir) / exp_id
    exp_dir.mkdir(parents=True, exist_ok=False)

    gen = SyntheticRestaurantGenerator()
    pdet = YOLOPersonDetector(model_path=args.person_model, confidence_threshold=args.person_conf)
    tdet = TableDetector(model_path=args.table_model, confidence_threshold=args.table_conf, imgsz=640)
    pdet.load()
    tdet._ensure_loaded()

    scenarios = build_all_20_scenarios(base_seed=args.seed)
    rows: List[Dict[str, Any]] = []
    details: Dict[str, Any] = {}
    agg_cm = {"tp_occupied": 0, "fp_occupied": 0, "tn_vacant": 0, "fn_vacant": 0}
    timelines: Dict[str, Any] = {}

    sample_visual_ids = {"S03_multiple_occupied_tables", "S13_table_joining", "S18_crowded_restaurant"}

    for sc in scenarios:
        row, det = _evaluate_one_scenario(
            sc,
            gen,
            Path(args.gen_dir),
            pdet,
            tdet,
            exp_dir / "annotated_samples",
            save_visual_sample=(sc.scenario_id in sample_visual_ids),
        )
        rows.append(row)
        details[sc.scenario_id] = {k: v for k, v in det.items() if k != "timeline"}
        cm = det["occupancy"].get("confusion_matrix", {})
        for k in agg_cm:
            agg_cm[k] += int(cm.get(k, 0))
        if sc.scenario_id in {"S13_table_joining", "S14_table_separation"}:
            timelines[sc.scenario_id] = det["timeline"]

    # Aggregate genuine metrics strictly over synthetic evaluation set
    tot_p_tp = sum(r["person_tp"] for r in rows)
    tot_p_fp = sum(r["person_fp"] for r in rows)
    tot_p_fn = sum(r["person_fn"] for r in rows)
    agg_p_prec = tot_p_tp / (tot_p_tp + tot_p_fp) if (tot_p_tp + tot_p_fp) else 0.0
    agg_p_rec = tot_p_tp / (tot_p_tp + tot_p_fn) if (tot_p_tp + tot_p_fn) else 0.0
    agg_p_f1 = (2 * agg_p_prec * agg_p_rec / (agg_p_prec + agg_p_rec)) if (agg_p_prec + agg_p_rec) else 0.0

    occ_tp, occ_fp, occ_tn, occ_fn = agg_cm["tp_occupied"], agg_cm["fp_occupied"], agg_cm["tn_vacant"], agg_cm["fn_vacant"]
    agg_o_prec = occ_tp / (occ_tp + occ_fp) if (occ_tp + occ_fp) else 0.0
    agg_o_rec = occ_tp / (occ_tp + occ_fn) if (occ_tp + occ_fn) else 0.0
    agg_o_f1 = (2 * agg_o_prec * agg_o_rec / (agg_o_prec + agg_o_rec)) if (agg_o_prec + agg_o_rec) else 0.0

    charts = _render_suite_visuals(rows, agg_cm, timelines, exp_dir)
    payload = {
        "experiment_id": exp_id,
        "experiment_type": "synthetic_20_scenario_cv_suite",
        "dataset_category": "synthetic",
        "timestamp_utc": datetime.now(timezone.utc).isoformat(),
        "seed": args.seed,
        "configuration": {
            "person_model": args.person_model,
            "person_conf": args.person_conf,
            "table_model": args.table_model,
            "table_conf": args.table_conf,
        },
        "hardware": collect_hardware_info(),
        "aggregate_metrics": {
            "total_scenarios": len(rows),
            "total_frames_evaluated": sum(r["frames"] for r in rows),
            "person_detection": {
                "tp": tot_p_tp,
                "fp": tot_p_fp,
                "fn": tot_p_fn,
                "precision": round(agg_p_prec, 4),
                "recall": round(agg_p_rec, 4),
                "f1": round(agg_p_f1, 4),
            },
            "occupancy_classification": {
                "confusion_matrix": agg_cm,
                "precision": round(agg_o_prec, 4),
                "recall": round(agg_o_rec, 4),
                "f1": round(agg_o_f1, 4),
                "false_transitions": sum(r["occupancy_false_trans"] for r in rows),
                "missed_transitions": sum(r["occupancy_missed_trans"] for r in rows),
            },
            "table_segmentation_mean_recall": round(sum(r["table_recall"] for r in rows) / len(rows), 4),
            "tracking_mean_idf1": round(sum(r["tracking_idf1"] for r in rows) / len(rows), 4),
            "tracking_total_id_switches": sum(r["tracking_id_switches"] for r in rows),
        },
        "scenarios": rows,
        "details": details,
        "charts": charts,
    }

    (exp_dir / "result.json").write_text(json.dumps(payload, indent=2), encoding="utf-8")
    with (exp_dir / "summary.csv").open("w", encoding="utf-8", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=list(rows[0].keys()))
        writer.writeheader()
        writer.writerows(rows)

    md = [
        f"# Synthetic 20-Scenario CV Report (`{exp_id}`)",
        "",
        f"- **Dataset Category:** `synthetic` (NOT real-world CCTV)",
        f"- **Models:** `{args.person_model}` (`conf={args.person_conf}`), `{args.table_model}` (`conf={args.table_conf}`)",
        f"- **Aggregate Person Detection:** Precision `{agg_p_prec:.4f}`, Recall `{agg_p_rec:.4f}`, F1 `{agg_p_f1:.4f}` (`TP={tot_p_tp}, FP={tot_p_fp}, FN={tot_p_fn}`)",
        f"- **Aggregate Occupancy Classification:** Precision `{agg_o_prec:.4f}`, Recall `{agg_o_rec:.4f}`, F1 `{agg_o_f1:.4f}`",
        "",
        "| Scenario | Frames | Person P/R/F1 | Table Rec / PolyIoU | Occ F1 | Track IDF1 (IDSw) | Joins (Obs/GT) | Seps (Obs/GT) |",
        "| --- | --- | --- | --- | --- | --- | --- | --- |",
    ]
    for r in rows:
        md.append(
            f"| {r['scenario_id']} | {r['frames']} | {r['person_precision']}/{r['person_recall']}/{r['person_f1']} | "
            f"{r['table_recall']} / {r['table_poly_iou']} | {r['occupancy_f1']} | {r['tracking_idf1']} ({r['tracking_id_switches']}) | "
            f"{r['obs_joins']}/{r['gt_joins']} | {r['obs_seps']}/{r['gt_seps']} |"
        )
    (exp_dir / "report.md").write_text("\n".join(md) + "\n", encoding="utf-8")

    print(json.dumps({"experiment_id": exp_id, "output_dir": str(exp_dir), "aggregate_metrics": payload["aggregate_metrics"], "charts": charts}, indent=2))


if __name__ == "__main__":
    main()
