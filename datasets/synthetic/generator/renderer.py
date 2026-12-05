"""Deterministic frame renderer and independent ground-truth annotation exporter."""

from __future__ import annotations

import json
import random
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

import cv2
import numpy as np

from cv_engine.evaluation.schema import AnnotatedDataset, DatasetCategory, load_and_validate_dataset
from .models import (
    CameraPerspective,
    LightingCondition,
    PersonSchedule,
    SceneConfig,
    TableKeyframe,
    TableSchedule,
)
from .sprites import (
    composite_sprite_with_shadow,
    load_anonymized_person_sprites,
    load_clean_table_sprite,
    render_floor_background,
)


def _lerp(a: float, b: float, t: float) -> float:
    return a + (b - a) * max(0.0, min(1.0, t))


def _interpolate_table(sched: TableSchedule, ts: float) -> TableKeyframe:
    kfs = sched.keyframes
    if len(kfs) == 1 or ts <= kfs[0].timestamp_s:
        return kfs[0]
    for i in range(1, len(kfs)):
        if ts <= kfs[i].timestamp_s:
            k0, k1 = kfs[i - 1], kfs[i]
            dt = max(1e-6, k1.timestamp_s - k0.timestamp_s)
            alpha = (ts - k0.timestamp_s) / dt
            grp = k1.logical_group_id if alpha >= 0.999 else k0.logical_group_id
            return TableKeyframe(
                timestamp_s=ts,
                cx_norm=_lerp(k0.cx_norm, k1.cx_norm, alpha),
                cy_norm=_lerp(k0.cy_norm, k1.cy_norm, alpha),
                w_norm=_lerp(k0.w_norm, k1.w_norm, alpha),
                h_norm=_lerp(k0.h_norm, k1.h_norm, alpha),
                angle_deg=_lerp(k0.angle_deg, k1.angle_deg, alpha),
                logical_group_id=grp,
            )
    return kfs[-1]


def _interpolate_person(sched: PersonSchedule, ts: float):
    kfs = sched.keyframes
    if not kfs:
        return None
    if ts < kfs[0].timestamp_s:
        return None
    if len(kfs) == 1 or ts >= kfs[-1].timestamp_s:
        kf = kfs[-1]
        return kf if kf.visible else None
    for i in range(1, len(kfs)):
        if ts <= kfs[i].timestamp_s:
            k0, k1 = kfs[i - 1], kfs[i]
            if not k0.visible and not k1.visible:
                return None
            if not k0.visible:
                return None
            dt = max(1e-6, k1.timestamp_s - k0.timestamp_s)
            alpha = (ts - k0.timestamp_s) / dt
            if not k1.visible and alpha >= 0.99:
                return None
            return type(k0)(
                timestamp_s=ts,
                cx_norm=_lerp(k0.cx_norm, k1.cx_norm, alpha),
                cy_norm=_lerp(k0.cy_norm, k1.cy_norm, alpha),
                visible=k0.visible,
                posture=k0.posture if alpha < 0.9 else k1.posture,
                attached_physical_table_id=k0.attached_physical_table_id if alpha < 0.9 else k1.attached_physical_table_id,
                attached_logical_table_id=k0.attached_logical_table_id if alpha < 0.9 else k1.attached_logical_table_id,
            )
    return None


def _rotate_patch_with_mask(patch: np.ndarray, angle_deg: float, bg_fill: Tuple[int, int, int]) -> Tuple[np.ndarray, np.ndarray]:
    if abs(angle_deg) < 0.5:
        mask = np.full(patch.shape[:2], 255, dtype=np.uint8)
        return patch, mask
    h, w = patch.shape[:2]
    mat = cv2.getRotationMatrix2D((w / 2.0, h / 2.0), angle_deg, 1.0)
    rot_img = cv2.warpAffine(patch, mat, (w, h), borderValue=bg_fill)
    rot_mask = cv2.warpAffine(np.full((h, w), 255, dtype=np.uint8), mat, (w, h), borderValue=0)
    return rot_img, rot_mask


class SyntheticRestaurantGenerator:
    """Deterministically renders synthetic dining videos alongside validated ground-truth JSON."""

    def generate(self, cfg: SceneConfig, out_dir: Path) -> Dict[str, Any]:
        rng_np = np.random.default_rng(cfg.seed)
        random.seed(cfg.seed)

        out_path = Path(out_dir)
        out_path.mkdir(parents=True, exist_ok=True)
        video_file = out_path / f"{cfg.scenario_id}.mp4"
        ann_file = out_path / f"{cfg.scenario_id}_annotations.json"

        table_sprite = load_clean_table_sprite()
        stand_sprites, seat_sprites = load_anonymized_person_sprites()
        base_floor = render_floor_background(cfg.width, cfg.height, cfg.floor_style, rng_np)

        total_frames = max(1, int(round(cfg.duration_s * cfg.fps)))
        writer = cv2.VideoWriter(
            str(video_file),
            cv2.VideoWriter_fourcc(*"mp4v"),
            float(cfg.fps),
            (cfg.width, cfg.height),
        )
        if not writer.isOpened():
            raise RuntimeError(f"Failed to open OpenCV VideoWriter for {video_file}")

        # Perspective homography when simulating oblique CCTV camera angle
        persp_mat = None
        if cfg.perspective == CameraPerspective.ANGLED_MILD:
            src_pts = np.array([[0, 0], [cfg.width - 1, 0], [cfg.width - 1, cfg.height - 1], [0, cfg.height - 1]], dtype=np.float32)
            dst_pts = np.array(
                [
                    [cfg.width * 0.08, cfg.height * 0.06],
                    [cfg.width * 0.92, cfg.height * 0.06],
                    [cfg.width - 1, cfg.height - 1],
                    [0, cfg.height - 1],
                ],
                dtype=np.float32,
            )
            persp_mat = cv2.getPerspectiveTransform(src_pts, dst_pts)

        def _project_pt(nx: float, ny: float) -> Tuple[float, float]:
            if persp_mat is None:
                return (max(0.0, min(1.0, nx)), max(0.0, min(1.0, ny)))
            pt = np.array([[[nx * cfg.width, ny * cfg.height]]], dtype=np.float32)
            out = cv2.perspectiveTransform(pt, persp_mat)[0][0]
            return (max(0.0, min(1.0, float(out[0]) / cfg.width)), max(0.0, min(1.0, float(out[1]) / cfg.height)))

        frames_ann: List[Dict[str, Any]] = []
        occ_state_prev: Dict[str, bool] = {}
        expected_occ_transitions: List[Dict[str, Any]] = []

        try:
            for f_idx in range(total_frames):
                ts = round(f_idx / cfg.fps, 4)
                frame = base_floor.copy()

                in_blackout = any(b0 <= ts <= b1 for b0, b1 in cfg.blackout_windows)
                gt_tables: List[Dict[str, Any]] = []
                gt_people: List[Dict[str, Any]] = []
                gt_assocs: List[Dict[str, Any]] = []
                logical_counts: Dict[str, int] = {}

                # Collect logical groups active in this frame independently from scheduler keyframes
                active_logical_ids: set[str] = set()
                for tsched in cfg.tables:
                    tk = _interpolate_table(tsched, ts)
                    lid = tk.logical_group_id or tsched.physical_id
                    active_logical_ids.add(lid)
                    logical_counts.setdefault(lid, 0)

                    x1 = max(0.0, tk.cx_norm - tk.w_norm * 0.5)
                    y1 = max(0.0, tk.cy_norm - tk.h_norm * 0.5)
                    x2 = min(1.0, tk.cx_norm + tk.w_norm * 0.5)
                    y2 = min(1.0, tk.cy_norm + tk.h_norm * 0.5)
                    px1, py1 = int(x1 * cfg.width), int(y1 * cfg.height)
                    px2, py2 = int(x2 * cfg.width), int(y2 * cfg.height)

                    if not in_blackout:
                        rot_patch, _ = _rotate_patch_with_mask(table_sprite, tk.angle_deg, (218, 222, 228))
                        composite_sprite_with_shadow(
                            frame,
                            rot_patch,
                            px1,
                            py1,
                            px2,
                            py2,
                            tint_bgr=tsched.tint_bgr,
                            cloth_color_bgr=tsched.cloth_color_bgr,
                        )

                    poly = [_project_pt(x1, y1), _project_pt(x2, y1), _project_pt(x2, y2), _project_pt(x1, y2)]
                    xs = [p[0] for p in poly]
                    ys = [p[1] for p in poly]
                    gt_tables.append(
                        {
                            "physical_id": tsched.physical_id,
                            "logical_group_id": lid,
                            "bbox_norm": [round(min(xs), 5), round(min(ys), 5), round(max(xs), 5), round(max(ys), 5)],
                            "polygon_norm": [[round(p[0], 5), round(p[1], 5)] for p in poly],
                        }
                    )

                for psched in cfg.people:
                    pk = _interpolate_person(psched, ts)
                    if pk is None:
                        continue
                    is_standing = pk.posture == "standing"
                    sprite_pool = stand_sprites if is_standing else seat_sprites
                    spr = sprite_pool[psched.variant_idx % len(sprite_pool)]

                    ph = psched.height_norm
                    # Seated torso width wider relative to height on 16:9 so geometry distinguishes seated vs standing
                    ratio = (spr.shape[1] / max(1.0, float(spr.shape[0]))) * (1.55 if not is_standing else 1.0)
                    pw = (ph * cfg.height * ratio) / max(1.0, float(cfg.width))

                    x1 = max(0.0, pk.cx_norm - pw * 0.5)
                    y1 = max(0.0, pk.cy_norm - ph * 0.5)
                    x2 = min(1.0, pk.cx_norm + pw * 0.5)
                    y2 = min(1.0, pk.cy_norm + ph * 0.5)
                    if x2 <= x1 or y2 <= y1:
                        continue

                    if not in_blackout:
                        composite_sprite_with_shadow(
                            frame,
                            spr,
                            int(x1 * cfg.width),
                            int(y1 * cfg.height),
                            int(x2 * cfg.width),
                            int(y2 * cfg.height),
                        )

                    p00 = _project_pt(x1, y1)
                    p11 = _project_pt(x2, y2)
                    bx1, by1 = min(p00[0], p11[0]), min(p00[1], p11[1])
                    bx2, by2 = max(p00[0], p11[0]), max(p00[1], p11[1])
                    if bx2 <= bx1 or by2 <= by1:
                        continue

                    gt_people.append(
                        {
                            "bbox_norm": [round(bx1, 5), round(by1, 5), round(bx2, 5), round(by2, 5)],
                            "track_id": psched.track_id,
                            "posture": pk.posture,
                        }
                    )

                    if pk.posture == "seated" and pk.attached_physical_table_id:
                        lid_assoc = pk.attached_logical_table_id or pk.attached_physical_table_id
                        if lid_assoc in logical_counts:
                            logical_counts[lid_assoc] += 1
                        gt_assocs.append(
                            {
                                "person_track_id": psched.track_id,
                                "physical_id": pk.attached_physical_table_id,
                                "logical_group_id": lid_assoc,
                            }
                        )

                # Apply static occlusion obstacles
                if not in_blackout:
                    for obs in cfg.obstacles:
                        if obs.start_s <= ts <= obs.end_s:
                            ox1, oy1, ox2, oy2 = obs.bbox_norm
                            cv2.rectangle(
                                frame,
                                (int(ox1 * cfg.width), int(oy1 * cfg.height)),
                                (int(ox2 * cfg.width), int(oy2 * cfg.height)),
                                obs.color_bgr,
                                -1,
                            )

                    if persp_mat is not None:
                        frame = cv2.warpPerspective(frame, persp_mat, (cfg.width, cfg.height), borderValue=(45, 48, 52))

                    # Lighting variation
                    if cfg.lighting == LightingCondition.DIM:
                        frame = np.clip(frame.astype(np.float32) * 0.36 + 6.0, 0, 255).astype(np.uint8)
                    elif cfg.lighting == LightingCondition.BRIGHT:
                        frame = np.clip(frame.astype(np.float32) * 1.12 + 8.0, 0, 255).astype(np.uint8)

                    # Optional blur & Gaussian sensor noise
                    if cfg.blur_ksize >= 3 and cfg.blur_ksize % 2 == 1:
                        frame = cv2.GaussianBlur(frame, (cfg.blur_ksize, cfg.blur_ksize), 0)
                    if cfg.noise_sigma > 0.5:
                        g_noise = rng_np.normal(0.0, cfg.noise_sigma, frame.shape)
                        frame = np.clip(frame.astype(np.float32) + g_noise, 0, 255).astype(np.uint8)
                else:
                    # Simulated signal drop / corrupted dark frame
                    frame = np.full((cfg.height, cfg.width, 3), 12, dtype=np.uint8)

                writer.write(frame)

                occ_entries = []
                for lid in sorted(active_logical_ids):
                    cnt = logical_counts.get(lid, 0)
                    occ_b = cnt > 0
                    occ_entries.append({"table_id": lid, "occupied": occ_b, "people_count": cnt})
                    prev_b = occ_state_prev.get(lid)
                    if prev_b is not None and prev_b != occ_b:
                        expected_occ_transitions.append(
                            {
                                "table_id": lid,
                                "event_type": "TO_OCCUPIED" if occ_b else "TO_VACANT",
                                "timestamp_s": ts,
                                "frame_idx": f_idx,
                            }
                        )
                    occ_state_prev[lid] = occ_b

                frames_ann.append(
                    {
                        "frame_idx": f_idx,
                        "timestamp_s": ts,
                        "width": cfg.width,
                        "height": cfg.height,
                        "people": gt_people,
                        "tables": gt_tables,
                        "occupancy": occ_entries,
                        "associations": gt_assocs,
                    }
                )
        finally:
            writer.release()

        payload = {
            "dataset_name": f"synthetic_{cfg.scenario_id}",
            "version": "1.0.0",
            "category": DatasetCategory.SYNTHETIC.value,
            "license_name": "MIT",
            "attribution": "Procedurally rendered by TablePulse AI SyntheticRestaurantGenerator (no identifiable individuals)",
            "source": "internal_synthetic_generator",
            "split": "eval",
            "frames": frames_ann,
            "transitions": [
                {
                    "event_type": tr.event_type,
                    "timestamp_s": tr.timestamp_s,
                    "frame_idx": int(round(tr.timestamp_s * cfg.fps)),
                    "physical_ids": list(tr.physical_ids),
                    "logical_id": tr.logical_id,
                }
                for tr in cfg.expected_transitions
            ],
            "expected_occupancy_transitions": expected_occ_transitions,
        }
        ann_file.write_text(json.dumps(payload, indent=2), encoding="utf-8")

        # Always validate generated annotation JSON against strict schema rules
        validated: AnnotatedDataset = load_and_validate_dataset(ann_file, expected_dims=(cfg.width, cfg.height))
        return {
            "scenario_id": cfg.scenario_id,
            "video_path": str(video_file),
            "annotation_path": str(ann_file),
            "frames": len(validated.frames),
            "width": cfg.width,
            "height": cfg.height,
            "fps": cfg.fps,
            "seed": cfg.seed,
            "dataset": validated,
        }
