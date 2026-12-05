"""Persistent physical table identity tracking evaluation (ID switches, fragmentation, IDF1, occlusion recovery)."""

from __future__ import annotations

import statistics
from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Sequence, Tuple

import numpy as np

from ..table_tracker import _solve_assignment
from .detection_eval import compute_bbox_iou
from .schema import AnnotatedDataset


@dataclass(frozen=True)
class PredictedTrackObservation:
    frame_idx: int
    timestamp_s: float
    track_id: str
    bbox_norm: Tuple[float, float, float, float]
    state: str = "ACTIVE"


def evaluate_physical_tracking(
    dataset: AnnotatedDataset,
    predictions: Sequence[PredictedTrackObservation],
    iou_threshold: float = 0.50,
) -> Dict[str, Any]:
    """
    Evaluate physical table ID tracking against ground-truth physical_id annotations.
    Computes ID switches, fragmentation, dominant identity consistency, occlusion recovery, and IDF1.
    """
    if not dataset.frames:
        return {
            "status": "INSUFFICIENT_DATA",
            "reason": "Dataset contains 0 annotated frames.",
            "dataset_name": dataset.dataset_name,
            "dataset_category": dataset.category.value,
        }

    gt_by_frame: Dict[int, List[Tuple[str, Tuple[float, float, float, float]]]] = {}
    gt_totals: Dict[str, int] = {}
    gt_timeline: Dict[str, List[Tuple[int, float]]] = {}
    for frame in dataset.frames:
        items = [(t.physical_id, t.bbox_norm) for t in frame.tables]
        gt_by_frame[frame.frame_idx] = items
        for gid, _ in items:
            gt_totals[gid] = gt_totals.get(gid, 0) + 1
            gt_timeline.setdefault(gid, []).append((frame.frame_idx, frame.timestamp_s))

    if not gt_totals:
        return {
            "status": "INSUFFICIENT_DATA",
            "reason": "Dataset contains 0 physical table ground-truth annotations.",
            "dataset_name": dataset.dataset_name,
            "dataset_category": dataset.category.value,
        }

    pred_by_frame: Dict[int, List[PredictedTrackObservation]] = {}
    pred_totals: Dict[str, int] = {}
    for p in predictions:
        if p.state == "LOST":
            continue
        pred_by_frame.setdefault(p.frame_idx, []).append(p)
        pred_totals[p.track_id] = pred_totals.get(p.track_id, 0) + 1

    # Frame-by-frame Hungarian matching & ID-pair frequency tallying for IDF1
    last_pred_for_gt: Dict[str, str] = {}
    gt_was_lost: Dict[str, bool] = {}
    id_switches = 0
    fragmentations = 0
    pair_counts: Dict[Tuple[str, str], int] = {}
    gt_matched_preds: Dict[str, List[Tuple[int, float, Optional[str]]]] = {gid: [] for gid in gt_totals}
    false_track_observations = 0

    for frame in dataset.frames:
        fidx = frame.frame_idx
        gts = gt_by_frame.get(fidx, [])
        preds = pred_by_frame.get(fidx, [])
        matched_map: Dict[str, str] = {}

        if gts and preds:
            cost = np.full((len(gts), len(preds)), 1e9, dtype=np.float64)
            for r, (_, gbox) in enumerate(gts):
                for c, pobj in enumerate(preds):
                    iou = compute_bbox_iou(gbox, pobj.bbox_norm)
                    if iou >= iou_threshold:
                        cost[r, c] = 1.0 - iou
            pairs = _solve_assignment(cost, max_cost=1e5)
            matched_pred_cols = {c for _, c in pairs}
            false_track_observations += len(preds) - len(matched_pred_cols)

            for r, c in pairs:
                gid = gts[r][0]
                pid = preds[c].track_id
                matched_map[gid] = pid
                pair_counts[(gid, pid)] = pair_counts.get((gid, pid), 0) + 1

                if gid in last_pred_for_gt:
                    if last_pred_for_gt[gid] != pid:
                        id_switches += 1
                    elif gt_was_lost.get(gid, False):
                        fragmentations += 1
                last_pred_for_gt[gid] = pid
                gt_was_lost[gid] = False
        else:
            false_track_observations += len(preds)

        for gid, _ in gts:
            if gid not in matched_map:
                if gid in last_pred_for_gt:
                    gt_was_lost[gid] = True
                gt_matched_preds[gid].append((fidx, frame.timestamp_s, None))
            else:
                gt_matched_preds[gid].append((fidx, frame.timestamp_s, matched_map[gid]))

    # Global optimal GT <-> Pred track matching for IDF1
    gt_ids = sorted(gt_totals.keys())
    pred_ids = sorted(pred_totals.keys())
    idtp = 0
    if gt_ids and pred_ids:
        id_cost = np.zeros((len(gt_ids), len(pred_ids)), dtype=np.float64)
        max_c = max(sum(gt_totals.values()), sum(pred_totals.values())) + 1.0
        for r, gid in enumerate(gt_ids):
            for c, pid in enumerate(pred_ids):
                id_cost[r, c] = max_c - float(pair_counts.get((gid, pid), 0))
        for r, c in _solve_assignment(id_cost, max_cost=max_c * 4.0):
            idtp += pair_counts.get((gt_ids[r], pred_ids[c]), 0)

    total_gt_obs = sum(gt_totals.values())
    total_pred_obs = sum(pred_totals.values())
    idf1 = (2.0 * idtp / (total_gt_obs + total_pred_obs)) if (total_gt_obs + total_pred_obs) > 0 else 0.0

    # Per-GT dominant identity consistency & recovery after gap
    consistencies: List[float] = []
    recovery_latencies_s: List[float] = []
    occlusion_gaps_total = 0
    occlusion_gaps_recovered = 0
    creation_errors = max(0, len(pred_ids) - len(gt_ids))
    termination_errors = 0

    for gid, seq in gt_matched_preds.items():
        matched_ids = [pid for _, _, pid in seq if pid is not None]
        if matched_ids:
            dom_count = max(matched_ids.count(pid) for pid in set(matched_ids))
            consistencies.append(dom_count / len(seq))
        else:
            consistencies.append(0.0)
            termination_errors += 1

        # Measure temporary drop gaps inside GT track that later recover same track
        gap_start_ts: Optional[float] = None
        last_seen_id: Optional[str] = None
        for _, ts, pid in seq:
            if pid is not None:
                if gap_start_ts is not None and last_seen_id == pid:
                    occlusion_gaps_recovered += 1
                    recovery_latencies_s.append(ts - gap_start_ts)
                gap_start_ts = None
                last_seen_id = pid
            elif last_seen_id is not None and gap_start_ts is None:
                gap_start_ts = ts
                occlusion_gaps_total += 1
        if gap_start_ts is not None and last_seen_id is not None:
            termination_errors += 1

    return {
        "status": "OK",
        "dataset_name": dataset.dataset_name,
        "dataset_category": dataset.category.value,
        "frames_evaluated": len(dataset.frames),
        "gt_physical_tracks": len(gt_ids),
        "predicted_tracks": len(pred_ids),
        "gt_observations": total_gt_obs,
        "predicted_observations": total_pred_obs,
        "idf1": round(idf1, 4),
        "track_identity_consistency_mean": round(statistics.mean(consistencies), 4) if consistencies else 0.0,
        "id_switches": id_switches,
        "track_fragmentations": fragmentations,
        "spurious_track_creations": creation_errors,
        "premature_track_terminations": termination_errors,
        "false_track_observations": false_track_observations,
        "gap_recovery": {
            "temporary_drops_observed": occlusion_gaps_total,
            "drops_recovered_same_id": occlusion_gaps_recovered,
            "recovery_latency_mean_s": round(statistics.mean(recovery_latencies_s), 3)
            if recovery_latencies_s
            else None,
        },
    }
