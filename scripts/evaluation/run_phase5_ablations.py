#!/usr/bin/env python3
"""Phase 5 Controlled Ablation Runner across all 20 synthetic scenarios (780 frames, seed 100)."""

from __future__ import annotations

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


def _precompute_scenarios(
    scenarios,
    gen_dir: Path,
    pd_base: YOLOPersonDetector,
    pd_imp: YOLOPersonDetector,
    td_base: TableDetector,
    td_b4: TableDetector,
    td_b5: TableDetector,
) -> Tuple[List[Dict[str, Any]], Dict[str, float]]:
    """Run each distinct detector configuration once per frame so all 8 ablations share exact detections."""
    gen = SyntheticRestaurantGenerator()
    cache: List[Dict[str, Any]] = []
    lat_acc: Dict[str, List[float]] = {k: [] for k in ("pd_base", "pd_imp", "td_base", "td_b4", "td_b5")}

    for sc in scenarios:
        art = gen.generate(sc, gen_dir)
        ds = art["dataset"]
        cap = cv2.VideoCapture(art["video_path"])
        frames = []
        while True:
            ok, fr = cap.read()
            if not ok or fr is None:
                break
            frames.append(fr)
        cap.release()

        per_frame = []
        for f_ann, fr in zip(ds.frames, frames):
            t0 = time.perf_counter()
            p0 = pd_base.detect_people(fr)
            lat_acc["pd_base"].append((time.perf_counter() - t0) * 1000.0)

            t0 = time.perf_counter()
            p1 = pd_imp.detect_people(fr)
            lat_acc["pd_imp"].append((time.perf_counter() - t0) * 1000.0)

            tb0 = td_base.detect(fr, include_context=True)
            lat_acc["td_base"].append(tb0.inference_ms)

            tb4 = td_b4.detect(fr, include_context=True)
            lat_acc["td_b4"].append(tb4.inference_ms)

            tb5 = td_b5.detect(fr, include_context=True)
            lat_acc["td_b5"].append(tb5.inference_ms)

            per_frame.append(
                {
                    "f_ann": f_ann,
                    "pd_base": p0,
                    "pd_imp": p1,
                    "td_base": tb0.tables,
                    "td_b4": tb4.tables,
                    "td_b5": tb5.tables,
                }
            )
        cache.append({"cfg": sc, "ds": ds, "frames": per_frame})

    lat_means = {k: round(sum(v) / max(1, len(v)), 2) for k, v in lat_acc.items()}
    return cache, lat_means


def _evaluate_ablation(
    name: str,
    cache: List[Dict[str, Any]],
    pd_key: str,
    td_key: str,
    use_fsm_imp: bool,
    use_trk_imp: bool,
) -> Dict[str, Any]:
    scenario_rows: List[Dict[str, Any]] = []
    tot_p_tp = tot_p_fp = tot_p_fn = 0
    agg_cm = {"tp_occupied": 0, "fp_occupied": 0, "tn_vacant": 0, "fn_vacant": 0}
    false_trans_tot = missed_trans_tot = 0
    tot_id_sw = tot_frag = 0
    tot_gt_joins = tot_obs_joins = tot_gt_seps = tot_obs_seps = 0
    tot_t_tp = tot_t_fp = tot_t_fn = 0

    for item in cache:
        sc_cfg = item["cfg"]
        ds = item["ds"]
        seeds = [
            SeedTableSpec(physical_id=gt_t.physical_id, bbox_norm=gt_t.bbox_norm, capacity=4)
            for gt_t in (ds.frames[0].tables if ds.frames else [])
        ]
        tracker = TableTracker(
            camera_id=sc_cfg.scenario_id,
            seed_tables=seeds or None,
            min_confirm_frames=2,
            damp_occluded_velocity=use_trk_imp,
            materialize_occluded_seeds=use_trk_imp,
        )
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
            seated_fast_confirm_seconds=1.0 if use_fsm_imp else None,
            seated_fast_confirm_min_conf=0.58,
        )

        person_preds: List[PredictedBox] = []
        table_preds: List[PredictedBox] = []
        track_obs: List[PredictedTrackObservation] = []
        occ_preds: List[PredictedOccupancySample] = []
        layout_events_obs: List[Dict[str, Any]] = []
        prev_occ_map: Dict[str, bool] = {}

        for fd in item["frames"]:
            f_ann = fd["f_ann"]
            fidx = f_ann.frame_idx
            ts = f_ann.timestamp_s
            people = fd[pd_key]
            tdets = fd[td_key]

            for pb in people:
                person_preds.append(PredictedBox(fidx, (pb.x1, pb.y1, pb.x2, pb.y2), pb.confidence, "person"))
            for tb in tdets:
                table_preds.append(PredictedBox(fidx, tb.bbox_norm, tb.confidence, "table", tuple(tb.polygon_norm)))

            p_norm = [(p.x1, p.y1, p.x2, p.y2, p.confidence) for p in people]
            tracks = tracker.update(tdets, now_ts=ts, person_boxes_norm=p_norm)
            _, levs = layout_engine.update(tracks, now_ts=ts, person_boxes_norm=p_norm)
            for tr in tracks:
                track_obs.append(PredictedTrackObservation(fidx, ts, tr.physical_id, tr.bbox_norm, tr.state))
            for ev in levs:
                layout_events_obs.append({"event_type": ev.event_type, "logical_id": ev.logical_id, "ts": ts})

            # Logical GT polygons for isolated occupancy evaluation (matching Phase 4 methodology exactly)
            gt_group_polys: Dict[str, List[Tuple[float, float]]] = {}
            by_grp: Dict[str, List[Tuple[float, float, float, float]]] = {}
            for gt_t in f_ann.tables:
                lid = gt_t.logical_group_id or gt_t.physical_id
                by_grp.setdefault(lid, []).append(gt_t.bbox_norm)
            for lid, boxes in by_grp.items():
                gx1, gy1 = min(b[0] for b in boxes), min(b[1] for b in boxes)
                gx2, gy2 = max(b[2] for b in boxes), max(b[3] for b in boxes)
                gt_group_polys[lid] = [(gx1, gy1), (gx2, gy1), (gx2, gy2), (gx1, gy2)]

            assigned = assign_people_to_tables(people, gt_group_polys, sensitivity=OccupancySensitivity.BALANCED)
            curr_occ: Dict[str, bool] = {}
            for lid in gt_group_polys:
                matched = assigned.get(lid, [])
                if fidx > 0 and prev_occ_map and lid not in prev_occ_map and matched:
                    if use_fsm_imp:
                        rel = [k for k in prev_occ_map if k in lid or lid in k]
                        occ_tracker.inherit_occupancy(rel, lid, len(matched), ts)
                    else:
                        if any(prev_occ_map.get(k, False) for k in prev_occ_map if k in lid or lid in k):
                            occ_tracker.seed_occupied(lid, len(matched), ts)
                avg_c = (sum(p.confidence for p in matched) / len(matched)) if matched else 0.0
                if not use_fsm_imp:
                    avg_c = 0.8 if matched else 0.0
                ev_o = occ_tracker.evaluate(lid, len(matched), avg_c, ts)
                occ_preds.append(PredictedOccupancySample(fidx, ts, lid, ev_o.occupied))
                curr_occ[lid] = ev_o.occupied
            prev_occ_map = curr_occ

        det_person = evaluate_detections(ds, person_preds, target_class="person", iou_threshold=0.50)
        det_table = summarize_segmentation_polygons(ds, table_preds, iou_threshold=0.50)
        occ_eval = evaluate_occupancy_sequence(ds, occ_preds)
        trk_eval = evaluate_physical_tracking(ds, track_obs, iou_threshold=0.50)

        tot_p_tp += det_person.get("true_positives", 0)
        tot_p_fp += det_person.get("false_positives", 0)
        tot_p_fn += det_person.get("false_negatives", 0)

        t_box = det_table["bbox_evaluation"]
        t_poly = det_table["polygon_evaluation"]
        tot_t_tp += t_box.get("true_positives", 0)
        tot_t_fp += t_box.get("false_positives", 0)
        tot_t_fn += t_box.get("false_negatives", 0)

        cm = occ_eval.get("confusion_matrix", {})
        for k in agg_cm:
            agg_cm[k] += int(cm.get(k, 0))
        false_trans_tot += occ_eval.get("transitions", {}).get("false_transitions", 0)
        missed_trans_tot += occ_eval.get("transitions", {}).get("missed_transitions", 0)
        tot_id_sw += trk_eval.get("id_switches", 0)
        tot_frag += trk_eval.get("track_fragmentations", 0)

        gt_j = sum(1 for tr in ds.transitions if tr.event_type == "TABLE_JOINED")
        gt_s = sum(1 for tr in ds.transitions if tr.event_type == "TABLE_SEPARATED")
        obs_j = sum(1 for e in layout_events_obs if e["event_type"] == "TABLE_JOINED")
        obs_s = sum(1 for e in layout_events_obs if e["event_type"] == "TABLE_SEPARATED")
        tot_gt_joins += gt_j
        tot_obs_joins += obs_j
        tot_gt_seps += gt_s
        tot_obs_seps += obs_s

        scenario_rows.append(
            {
                "scenario_id": sc_cfg.scenario_id,
                "person_f1": det_person.get("f1", 0.0) if det_person.get("status") == "OK" else 1.0 if det_person.get("prediction_count", 0) == 0 else 0.0,
                "table_recall": t_box.get("recall", 0.0),
                "table_precision": t_box.get("precision", 0.0),
                "table_poly_recall": t_poly.get("recall", 0.0) if t_poly.get("status") == "OK" else 0.0,
                "table_poly_iou": t_poly.get("mean_tp_iou", 0.0) if t_poly.get("status") == "OK" else 0.0,
                "occupancy_f1": occ_eval.get("f1", 0.0),
                "occupancy_precision": occ_eval.get("precision", 0.0),
                "occupancy_recall": occ_eval.get("recall", 0.0),
                "tracking_idf1": trk_eval.get("idf1", 0.0),
                "tracking_id_switches": trk_eval.get("id_switches", 0),
                "gt_joins": gt_j,
                "obs_joins": obs_j,
                "gt_seps": gt_s,
                "obs_seps": obs_s,
            }
        )

    p_p = tot_p_tp / max(1, tot_p_tp + tot_p_fp)
    p_r = tot_p_tp / max(1, tot_p_tp + tot_p_fn)
    p_f1 = (2 * p_p * p_r / (p_p + p_r)) if (p_p + p_r) else 0.0

    o_p = agg_cm["tp_occupied"] / max(1, agg_cm["tp_occupied"] + agg_cm["fp_occupied"])
    o_r = agg_cm["tp_occupied"] / max(1, agg_cm["tp_occupied"] + agg_cm["fn_vacant"])
    o_f1 = (2 * o_p * o_r / (o_p + o_r)) if (o_p + o_r) else 0.0

    t_p = tot_t_tp / max(1, tot_t_tp + tot_t_fp)
    t_r_agg = tot_t_tp / max(1, tot_t_tp + tot_t_fn)
    mean_t_rec = sum(r["table_recall"] for r in scenario_rows) / len(scenario_rows)
    mean_poly_rec = sum(r["table_poly_recall"] for r in scenario_rows) / len(scenario_rows)
    mean_idf1 = sum(r["tracking_idf1"] for r in scenario_rows) / len(scenario_rows)

    return {
        "experiment": name,
        "person_precision": round(p_p, 4),
        "person_recall": round(p_r, 4),
        "person_f1": round(p_f1, 4),
        "person_tp": tot_p_tp,
        "person_fp": tot_p_fp,
        "person_fn": tot_p_fn,
        "table_box_precision": round(t_p, 4),
        "table_seg_recall_mean": round(mean_t_rec, 4),
        "table_seg_recall_micro": round(t_r_agg, 4),
        "table_poly_recall_mean": round(mean_poly_rec, 4),
        "occupancy_precision": round(o_p, 4),
        "occupancy_recall": round(o_r, 4),
        "occupancy_f1": round(o_f1, 4),
        "occupancy_false_trans": false_trans_tot,
        "occupancy_missed_trans": missed_trans_tot,
        "tracking_idf1": round(mean_idf1, 4),
        "tracking_id_switches": tot_id_sw,
        "tracking_fragmentations": tot_frag,
        "layout_joins_obs_gt": f"{tot_obs_joins}/{tot_gt_joins}",
        "layout_seps_obs_gt": f"{tot_obs_seps}/{tot_gt_seps}",
        "scenarios": scenario_rows,
    }


def _render_ablation_charts(results: List[Dict[str, Any]], out_dir: Path) -> List[str]:
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    import numpy as np

    charts: List[str] = []
    labels = [r["experiment"] for r in results]
    x = np.arange(len(labels))
    w = 0.2

    fig, ax = plt.subplots(figsize=(13, 5.5))
    ax.bar(x - 1.5 * w, [r["person_f1"] for r in results], width=w, label="Person F1", color="#2563eb")
    ax.bar(x - 0.5 * w, [r["table_seg_recall_mean"] for r in results], width=w, label="Table BBox Recall", color="#d97706")
    ax.bar(x + 0.5 * w, [r["occupancy_f1"] for r in results], width=w, label="Occupancy F1", color="#059669")
    ax.bar(x + 1.5 * w, [r["tracking_idf1"] for r in results], width=w, label="Tracking IDF1", color="#7c3aed")
    ax.set_xticks(x)
    ax.set_xticklabels(labels, rotation=20, ha="right", fontsize=8.5)
    ax.set_ylim(0, 1.08)
    ax.set_ylabel("Score")
    ax.set_title("Phase 5 Controlled Ablation Study Across All 20 Synthetic Scenarios (780 Frames)")
    ax.legend(loc="lower right", ncol=2)
    ax.grid(axis="y", alpha=0.25)
    fig.tight_layout()
    c1 = out_dir / "phase5_ablation_comparison.png"
    fig.savefig(c1, dpi=150)
    plt.close(fig)
    charts.append(str(c1))

    # Scenario-wise Baseline vs Best Combined comparison
    base = results[0]["scenarios"]
    best = results[-1]["scenarios"]
    sids = [r["scenario_id"].split("_", 1)[0] for r in base]
    sx = np.arange(len(sids))
    fig, axes = plt.subplots(2, 1, figsize=(13, 7.2), sharex=True)
    axes[0].plot(sx, [r["table_recall"] for r in base], "o--", label="Baseline Table Recall", color="#dc2626")
    axes[0].plot(sx, [r["table_recall"] for r in best], "s-", label="Combined Improved Table Recall", color="#059669")
    axes[0].set_ylabel("Table Recall")
    axes[0].set_ylim(-0.05, 1.08)
    axes[0].set_title("Per-Scenario Baseline (Phase 4) vs Phase 5 Combined (category: synthetic)")
    axes[0].legend(loc="lower right")
    axes[0].grid(alpha=0.25)

    axes[1].plot(sx, [r["tracking_idf1"] for r in base], "o--", label="Baseline Tracking IDF1", color="#d97706")
    axes[1].plot(sx, [r["tracking_idf1"] for r in best], "s-", label="Combined Improved Tracking IDF1", color="#2563eb")
    axes[1].set_xticks(sx)
    axes[1].set_xticklabels(sids)
    axes[1].set_ylabel("Tracking IDF1")
    axes[1].set_ylim(-0.05, 1.08)
    axes[1].legend(loc="lower right")
    axes[1].grid(alpha=0.25)
    fig.tight_layout()
    c2 = out_dir / "phase5_scenario_baseline_vs_improved.png"
    fig.savefig(c2, dpi=150)
    plt.close(fig)
    charts.append(str(c2))
    return charts


def main() -> None:
    exp_id = f"PHASE5_ABL_{datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')}_{uuid.uuid4().hex[:6]}"
    exp_dir = ROOT / "benchmarks" / "outputs" / exp_id
    exp_dir.mkdir(parents=True, exist_ok=False)

    scenarios = build_all_20_scenarios(base_seed=100)
    pd_base = YOLOPersonDetector(
        "yolov8s.pt", confidence_threshold=0.35, nms_iou=0.70, dedup_containment=None, dedup_iou=None
    )
    pd_imp = YOLOPersonDetector(
        "yolov8s.pt", confidence_threshold=0.30, nms_iou=0.50, dedup_containment=0.78, dedup_iou=0.50
    )
    td_base = TableDetector(
        "yolov8s-seg.pt",
        confidence_threshold=0.22,
        imgsz=640,
        convex_mask_hull=False,
        sliver_box_completion=False,
        chair_corroborated_low_conf=False,
        additive_contour_supplement=False,
    )
    td_b4 = TableDetector(
        "yolov8s-seg.pt",
        confidence_threshold=0.22,
        imgsz=640,
        convex_mask_hull=True,
        sliver_box_completion=True,
        chair_corroborated_low_conf=True,
        low_conf_floor=0.08,
    )
    td_b5 = TableDetector(
        "yolov8s-seg.pt",
        confidence_threshold=0.22,
        imgsz=640,
        convex_mask_hull=True,
        sliver_box_completion=True,
        chair_corroborated_low_conf=True,
        low_conf_floor=0.08,
        additive_contour_supplement=True,
    )
    pd_base.load()
    pd_imp.load()
    td_base._ensure_loaded()
    td_b4._ensure_loaded()
    td_b5._ensure_loaded()

    cache, lat_means = _precompute_scenarios(
        scenarios, ROOT / "datasets" / "synthetic" / "generated", pd_base, pd_imp, td_base, td_b4, td_b5
    )

    configs = [
        ("E0_Baseline", "pd_base", "td_base", False, False),
        ("E1a_TableDet_YOLOOnly", "pd_base", "td_b4", False, False),
        ("E1b_TableDet_PlusContour", "pd_base", "td_b5", False, False),
        ("E2_Person_Assoc_Only", "pd_imp", "td_base", False, False),
        ("E3_Occupancy_FSM_Only", "pd_base", "td_base", True, False),
        ("E4_Tracking_Layout_Only", "pd_base", "td_base", False, True),
        ("E5_Combined_YOLOOnly", "pd_imp", "td_b4", True, True),
        ("E6_Combined_Full", "pd_imp", "td_b5", True, True),
    ]

    results = [_evaluate_ablation(name, cache, pdk, tdk, fsm_i, trk_i) for name, pdk, tdk, fsm_i, trk_i in configs]
    charts = _render_ablation_charts(results, exp_dir)

    summary_rows = [{k: v for k, v in r.items() if k != "scenarios"} for r in results]
    with (exp_dir / "summary.csv").open("w", encoding="utf-8", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=list(summary_rows[0].keys()))
        w.writeheader()
        w.writerows(summary_rows)

    payload = {
        "experiment_id": exp_id,
        "experiment_type": "phase5_controlled_ablation",
        "dataset_category": "synthetic",
        "timestamp_utc": datetime.now(timezone.utc).isoformat(),
        "seed": 100,
        "hardware": collect_hardware_info(),
        "detector_latencies_ms": lat_means,
        "ablation_summary": summary_rows,
        "results": results,
        "charts": charts,
    }
    (exp_dir / "result.json").write_text(json.dumps(payload, indent=2), encoding="utf-8")
    print(json.dumps({"experiment_id": exp_id, "latencies_ms": lat_means, "ablation_summary": summary_rows, "charts": charts}, indent=2))


if __name__ == "__main__":
    main()
