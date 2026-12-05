"""Labelled object detection and segmentation evaluation (Precision, Recall, F1, IoU, AP)."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Sequence, Tuple

import cv2
import numpy as np

from .schema import AnnotatedDataset


@dataclass(frozen=True)
class PredictedBox:
    frame_idx: int
    bbox_norm: Tuple[float, float, float, float]
    confidence: float
    label: str = "person"
    polygon_norm: Tuple[Tuple[float, float], ...] = ()


def compute_bbox_iou(a: Tuple[float, float, float, float], b: Tuple[float, float, float, float]) -> float:
    ix1 = max(a[0], b[0])
    iy1 = max(a[1], b[1])
    ix2 = min(a[2], b[2])
    iy2 = min(a[3], b[3])
    inter = max(0.0, ix2 - ix1) * max(0.0, iy2 - iy1)
    if inter <= 0.0:
        return 0.0
    area_a = max(1e-9, (a[2] - a[0]) * (a[3] - a[1]))
    area_b = max(1e-9, (b[2] - b[0]) * (b[3] - b[1]))
    return inter / max(1e-9, area_a + area_b - inter)


def compute_polygon_iou(
    poly_a: Sequence[Tuple[float, float]],
    poly_b: Sequence[Tuple[float, float]],
    grid_size: int = 128,
) -> float:
    """Compute rasterized normalized polygon IoU cleanly for segmentation evaluation."""
    if len(poly_a) < 3 or len(poly_b) < 3:
        return 0.0
    mask_a = np.zeros((grid_size, grid_size), dtype=np.uint8)
    mask_b = np.zeros((grid_size, grid_size), dtype=np.uint8)
    pts_a = np.array([[int(round(x * (grid_size - 1))), int(round(y * (grid_size - 1)))] for x, y in poly_a], dtype=np.int32)
    pts_b = np.array([[int(round(x * (grid_size - 1))), int(round(y * (grid_size - 1)))] for x, y in poly_b], dtype=np.int32)
    cv2.fillPoly(mask_a, [pts_a], 1)
    cv2.fillPoly(mask_b, [pts_b], 1)
    inter = int(np.count_nonzero(np.logical_and(mask_a, mask_b)))
    if inter == 0:
        return 0.0
    union = int(np.count_nonzero(np.logical_or(mask_a, mask_b)))
    return float(inter) / float(max(1, union))


def _match_predictions_at_iou(
    preds_by_frame: Dict[int, List[PredictedBox]],
    gt_by_frame: Dict[int, List[Tuple[Tuple[float, float, float, float], Tuple[Tuple[float, float], ...]]]],
    iou_threshold: float,
    use_polygon_iou: bool = False,
) -> Tuple[int, int, int, List[float], List[Tuple[float, bool]]]:
    """
    Confidence-sorted 1-to-1 greedy IoU matching per frame.
    Prevents duplicate predictions on the same GT object from scoring >1 TP.
    Returns (tp, fp, fn, matched_ious, [(confidence, is_tp), ...]).
    """
    all_preds: List[PredictedBox] = []
    for fpreds in preds_by_frame.values():
        all_preds.extend(fpreds)
    all_preds.sort(key=lambda p: p.confidence, reverse=True)

    used_gt: Dict[int, set[int]] = {fidx: set() for fidx in gt_by_frame}
    tp = 0
    fp = 0
    matched_ious: List[float] = []
    scored_flags: List[Tuple[float, bool]] = []

    for pred in all_preds:
        gt_items = gt_by_frame.get(pred.frame_idx, [])
        taken = used_gt.setdefault(pred.frame_idx, set())
        best_idx = -1
        best_iou = 0.0
        for idx, (gt_box, gt_poly) in enumerate(gt_items):
            if idx in taken:
                continue
            if use_polygon_iou and len(pred.polygon_norm) >= 3 and len(gt_poly) >= 3:
                iou = compute_polygon_iou(pred.polygon_norm, gt_poly)
            else:
                iou = compute_bbox_iou(pred.bbox_norm, gt_box)
            if iou >= iou_threshold and iou > best_iou:
                best_iou = iou
                best_idx = idx
        if best_idx >= 0:
            taken.add(best_idx)
            tp += 1
            matched_ious.append(best_iou)
            scored_flags.append((pred.confidence, True))
        else:
            fp += 1
            scored_flags.append((pred.confidence, False))

    total_gt = sum(len(v) for v in gt_by_frame.values())
    fn = total_gt - tp
    return tp, fp, fn, matched_ious, scored_flags


def _compute_average_precision(scored_flags: Sequence[Tuple[float, bool]], total_gt: int) -> Optional[float]:
    if total_gt <= 0:
        return None
    if not scored_flags:
        return 0.0
    ordered = sorted(scored_flags, key=lambda x: x[0], reverse=True)
    tp_cum = 0
    fp_cum = 0
    recalls: List[float] = [0.0]
    precisions: List[float] = [1.0]
    for _, is_tp in ordered:
        if is_tp:
            tp_cum += 1
        else:
            fp_cum += 1
        rec = tp_cum / total_gt
        prec = tp_cum / (tp_cum + fp_cum)
        recalls.append(rec)
        precisions.append(prec)
    recalls.append(1.0)
    precisions.append(0.0)

    # Standard monotonic precision envelope integration (VOC all-point / COCO style)
    for i in range(len(precisions) - 2, -1, -1):
        precisions[i] = max(precisions[i], precisions[i + 1])

    ap = 0.0
    for i in range(1, len(recalls)):
        if recalls[i] != recalls[i - 1]:
            ap += (recalls[i] - recalls[i - 1]) * precisions[i]
    return round(ap, 4)


def evaluate_detections(
    dataset: AnnotatedDataset,
    predictions: Sequence[PredictedBox],
    target_class: str = "person",
    iou_threshold: float = 0.50,
    use_polygon_iou: bool = False,
) -> Dict[str, Any]:
    """Evaluate bounding-box (or polygon) detections against validated dataset GT."""
    if not dataset.frames:
        return {
            "status": "INSUFFICIENT_DATA",
            "reason": "Dataset contains 0 annotated frames.",
            "dataset_name": dataset.dataset_name,
            "dataset_category": dataset.category.value,
            "target_class": target_class,
        }

    gt_by_frame: Dict[int, List[Tuple[Tuple[float, float, float, float], Tuple[Tuple[float, float], ...]]]] = {}
    for frame in dataset.frames:
        if target_class == "person":
            gt_by_frame[frame.frame_idx] = [(p.bbox_norm, ()) for p in frame.people]
        elif target_class == "table":
            gt_by_frame[frame.frame_idx] = [(t.bbox_norm, tuple(t.polygon_norm)) for t in frame.tables]
        else:
            raise ValueError(f"Unsupported target_class: {target_class}")

    total_gt = sum(len(v) for v in gt_by_frame.values())
    preds_by_frame: Dict[int, List[PredictedBox]] = {}
    for p in predictions:
        if p.label == target_class:
            preds_by_frame.setdefault(p.frame_idx, []).append(p)

    tp, fp, fn, matched_ious, scored_flags = _match_predictions_at_iou(
        preds_by_frame, gt_by_frame, iou_threshold=iou_threshold, use_polygon_iou=use_polygon_iou
    )
    precision = tp / (tp + fp) if (tp + fp) > 0 else 0.0
    recall = tp / (tp + fn) if (tp + fn) > 0 else 0.0
    f1 = (2 * precision * recall / (precision + recall)) if (precision + recall) > 0 else 0.0
    mean_iou = (sum(matched_ious) / len(matched_ious)) if matched_ious else 0.0

    # Compute AP@0.50 and COCO-style AP@0.50:0.95
    ap50_tp_flags = _match_predictions_at_iou(
        preds_by_frame, gt_by_frame, iou_threshold=0.50, use_polygon_iou=use_polygon_iou
    )[4]
    ap50 = _compute_average_precision(ap50_tp_flags, total_gt)

    aps: List[float] = []
    for thr in [round(0.50 + 0.05 * i, 2) for i in range(10)]:
        flags = _match_predictions_at_iou(
            preds_by_frame, gt_by_frame, iou_threshold=thr, use_polygon_iou=use_polygon_iou
        )[4]
        ap_val = _compute_average_precision(flags, total_gt)
        if ap_val is not None:
            aps.append(ap_val)
    ap_50_95 = round(sum(aps) / len(aps), 4) if aps else None

    return {
        "status": "OK" if total_gt > 0 else "INSUFFICIENT_DATA",
        "dataset_name": dataset.dataset_name,
        "dataset_category": dataset.category.value,
        "target_class": target_class,
        "matching_metric": "polygon_mask_iou" if use_polygon_iou else "bbox_iou",
        "iou_threshold": iou_threshold,
        "frames_evaluated": len(dataset.frames),
        "ground_truth_count": total_gt,
        "prediction_count": sum(len(v) for v in preds_by_frame.values()),
        "true_positives": tp,
        "false_positives": fp,
        "false_negatives": fn,
        "precision": round(precision, 4),
        "recall": round(recall, 4),
        "f1": round(f1, 4),
        "mean_tp_iou": round(mean_iou, 4),
        "ap_50": ap50,
        "ap_50_95": ap_50_95,
    }


def summarize_segmentation_polygons(
    dataset: AnnotatedDataset,
    predictions: Sequence[PredictedBox],
    iou_threshold: float = 0.50,
) -> Dict[str, Any]:
    """Compare bounding-box IoU evaluation vs polygon-mask IoU evaluation for dining-table predictions."""
    has_poly_gt = any(len(t.polygon_norm) >= 3 for f in dataset.frames for t in f.tables)
    has_poly_pred = any(len(p.polygon_norm) >= 3 for p in predictions)
    bbox_eval = evaluate_detections(dataset, predictions, target_class="table", iou_threshold=iou_threshold, use_polygon_iou=False)
    if not (has_poly_gt and has_poly_pred):
        return {
            "bbox_evaluation": bbox_eval,
            "polygon_evaluation": {"status": "NOT_EVALUATED", "reason": "Missing ground-truth or predicted segmentation polygons."},
        }
    poly_eval = evaluate_detections(dataset, predictions, target_class="table", iou_threshold=iou_threshold, use_polygon_iou=True)
    return {
        "bbox_evaluation": bbox_eval,
        "polygon_evaluation": poly_eval,
    }
