"""Temporal occupancy classification evaluation (F1, confusion matrix, transition latencies)."""

from __future__ import annotations

import statistics
from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Sequence, Tuple

from .schema import AnnotatedDataset


@dataclass(frozen=True)
class PredictedOccupancySample:
    frame_idx: int
    timestamp_s: float
    table_id: str
    occupied: bool


def evaluate_occupancy_sequence(
    dataset: AnnotatedDataset,
    predictions: Sequence[PredictedOccupancySample],
    transition_match_window_s: float = 15.0,
) -> Dict[str, Any]:
    """
    Evaluate predicted occupancy states against ground-truth frame occupancy labels.
    Computes frame-level confusion metrics AND transition-level latency / false-transition rates.
    """
    if not dataset.frames:
        return {
            "status": "INSUFFICIENT_DATA",
            "reason": "Dataset contains 0 annotated frames.",
            "dataset_name": dataset.dataset_name,
            "dataset_category": dataset.category.value,
        }

    pred_map: Dict[Tuple[int, str], PredictedOccupancySample] = {
        (p.frame_idx, p.table_id): p for p in predictions
    }

    tp = fp = tn = fn = 0
    gt_series: Dict[str, List[Tuple[int, float, bool]]] = {}
    pred_series: Dict[str, List[Tuple[int, float, bool]]] = {}

    for frame in dataset.frames:
        for gt_o in frame.occupancy:
            pred = pred_map.get((frame.frame_idx, gt_o.table_id))
            if pred is None:
                continue
            gt_series.setdefault(gt_o.table_id, []).append((frame.frame_idx, frame.timestamp_s, gt_o.occupied))
            pred_series.setdefault(gt_o.table_id, []).append((frame.frame_idx, pred.timestamp_s, pred.occupied))
            if gt_o.occupied and pred.occupied:
                tp += 1
            elif not gt_o.occupied and pred.occupied:
                fp += 1
            elif not gt_o.occupied and not pred.occupied:
                tn += 1
            else:
                fn += 1

    total_samples = tp + fp + tn + fn
    if total_samples == 0:
        return {
            "status": "INSUFFICIENT_DATA",
            "reason": "No matched (frame_idx, table_id) occupancy pairs.",
            "dataset_name": dataset.dataset_name,
            "dataset_category": dataset.category.value,
        }

    precision = tp / (tp + fp) if (tp + fp) > 0 else 0.0
    recall = tp / (tp + fn) if (tp + fn) > 0 else 0.0
    f1 = (2 * precision * recall / (precision + recall)) if (precision + recall) > 0 else 0.0

    # Transition analysis per table
    def _extract_transitions(seq: Sequence[Tuple[int, float, bool]]) -> List[Tuple[float, str]]:
        out: List[Tuple[float, str]] = []
        for idx in range(1, len(seq)):
            prev_b = seq[idx - 1][2]
            curr_b = seq[idx][2]
            if prev_b != curr_b:
                ev = "TO_OCCUPIED" if curr_b else "TO_VACANT"
                out.append((seq[idx][1], ev))
        return out

    matched_latencies_s: List[float] = []
    matched_occupy_latencies_s: List[float] = []
    matched_vacate_latencies_s: List[float] = []
    missed_transitions = 0
    false_transitions = 0
    gt_transition_count = 0
    pred_transition_count = 0

    for tid, gseq in gt_series.items():
        pseq = pred_series.get(tid, [])
        gtrans = _extract_transitions(gseq)
        ptrans = _extract_transitions(pseq)
        gt_transition_count += len(gtrans)
        pred_transition_count += len(ptrans)

        used_p: set[int] = set()
        for g_ts, g_ev in gtrans:
            best_p_idx = -1
            best_abs_dt = float("inf")
            best_signed_dt = 0.0
            for pi, (p_ts, p_ev) in enumerate(ptrans):
                if pi in used_p or p_ev != g_ev:
                    continue
                signed_dt = p_ts - g_ts
                # Confirmation delay normally >= -1.0s up to transition_match_window_s
                if -1.0 <= signed_dt <= transition_match_window_s and abs(signed_dt) < best_abs_dt:
                    best_abs_dt = abs(signed_dt)
                    best_signed_dt = signed_dt
                    best_p_idx = pi
            if best_p_idx >= 0:
                used_p.add(best_p_idx)
                matched_latencies_s.append(best_signed_dt)
                if g_ev == "TO_OCCUPIED":
                    matched_occupy_latencies_s.append(best_signed_dt)
                else:
                    matched_vacate_latencies_s.append(best_signed_dt)
            else:
                missed_transitions += 1

        false_transitions += len(ptrans) - len(used_p)

    t_min = min(f.timestamp_s for f in dataset.frames)
    t_max = max(f.timestamp_s for f in dataset.frames)
    duration_min = max(1e-6, (t_max - t_min) / 60.0) if t_max > t_min else None

    return {
        "status": "OK",
        "dataset_name": dataset.dataset_name,
        "dataset_category": dataset.category.value,
        "frames_evaluated": len(dataset.frames),
        "table_frame_observations": total_samples,
        "confusion_matrix": {
            "tp_occupied": tp,
            "fp_occupied": fp,
            "tn_vacant": tn,
            "fn_vacant": fn,
        },
        "precision": round(precision, 4),
        "recall": round(recall, 4),
        "f1": round(f1, 4),
        "transitions": {
            "ground_truth_count": gt_transition_count,
            "predicted_count": pred_transition_count,
            "matched_count": len(matched_latencies_s),
            "false_transitions": false_transitions,
            "missed_transitions": missed_transitions,
            "false_transitions_per_minute": round(false_transitions / duration_min, 3) if duration_min else None,
            "confirmation_latency_mean_s": round(statistics.mean(matched_latencies_s), 3) if matched_latencies_s else None,
            "confirmation_latency_median_s": round(statistics.median(matched_latencies_s), 3) if matched_latencies_s else None,
            "occupy_latency_mean_s": round(statistics.mean(matched_occupy_latencies_s), 3)
            if matched_occupy_latencies_s
            else None,
            "vacate_latency_mean_s": round(statistics.mean(matched_vacate_latencies_s), 3)
            if matched_vacate_latencies_s
            else None,
        },
        "statistical_note": (
            "Frame observations along continuous sequences are temporally correlated; "
            "transition-level false/missed counts and latencies should be weighed alongside frame-level F1."
        ),
    }
