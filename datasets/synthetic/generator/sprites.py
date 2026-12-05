"""Privacy-safe sprite synthesis & procedural dining environment backgrounds."""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import List, Optional, Tuple

import cv2
import numpy as np

ROOT = Path(__file__).resolve().parents[3]


@lru_cache(maxsize=1)
def load_clean_table_sprite() -> np.ndarray:
    """
    Load clean unoccupied table+chairs sprite from the internal phase4_2 synthetic clip
    (falls back to textured procedural furniture if clip is unavailable).
    Contains zero human figures.
    """
    clip_path = ROOT / "data" / "test_videos" / "phase4_2_join_separate.mp4"
    if clip_path.exists():
        cap = cv2.VideoCapture(str(clip_path))
        try:
            cap.set(cv2.CAP_PROP_POS_FRAMES, 140)
            ok, frame = cap.read()
            if ok and frame is not None and frame.shape[0] >= 480 and frame.shape[1] >= 1050:
                # Right-side unoccupied table + chairs region
                patch = frame[245:470, 735:1025].copy()
                return patch
        finally:
            cap.release()

    # Deterministic procedural fallback sprite
    patch = np.full((225, 290, 3), (226, 224, 218), dtype=np.uint8)
    cv2.rectangle(patch, (35, 35), (255, 110), (96, 68, 48), -1)
    cv2.ellipse(patch, (105, 72), (22, 12), 0, 0, 360, (245, 245, 245), -1)
    cv2.ellipse(patch, (185, 72), (22, 12), 0, 0, 360, (245, 245, 245), -1)
    cv2.rectangle(patch, (45, 110), (54, 215), (72, 72, 78), -1)
    cv2.rectangle(patch, (236, 110), (245, 215), (72, 72, 78), -1)
    return patch


@lru_cache(maxsize=1)
def load_anonymized_person_sprites() -> Tuple[List[np.ndarray], List[np.ndarray]]:
    """
    Build reusable non-identifiable standing & seated figure templates from Ultralytics' bundled
    public sample image with Gaussian face-band anonymization (no identifiable faces stored/used).
    Returns (standing_sprites, seated_torso_sprites).
    """
    standing: List[np.ndarray] = []
    seated: List[np.ndarray] = []

    try:
        import ultralytics

        bus_path = Path(ultralytics.__file__).parent / "assets" / "bus.jpg"
        if bus_path.exists():
            img = cv2.imread(str(bus_path))
            if img is not None:
                # Known foreground pedestrian boxes on bus.jpg (indices 1 and 2 from COCO)
                h, w = img.shape[:2]
                boxes = [
                    (int(0.06 * w), int(0.37 * h), int(0.28 * w), int(0.84 * h)),
                    (int(0.27 * w), int(0.38 * h), int(0.42 * w), int(0.80 * h)),
                ]
                for idx, (x1, y1, x2, y2) in enumerate(boxes):
                    crop = img[max(0, y1):min(h, y2), max(0, x1):min(w, x2)].copy()
                    if crop.size == 0:
                        continue
                    ch, cw = crop.shape[:2]
                    # Gaussian blur upper facial region cleanly so features are non-identifiable
                    fy1, fy2 = max(0, int(ch * 0.04)), min(ch, int(ch * 0.18))
                    fx1, fx2 = max(0, int(cw * 0.18)), min(cw, int(cw * 0.82))
                    if fy2 > fy1 and fx2 > fx1:
                        crop[fy1:fy2, fx1:fx2] = cv2.GaussianBlur(crop[fy1:fy2, fx1:fx2], (15, 15), 4.0)

                    # Standing full-body sprite
                    standing.append(crop)

                    # Seated upper-torso crop (widescreen-safe aspect ratio for tabletop seating)
                    torso = crop[: max(24, int(ch * 0.58)), :].copy()
                    # Pad slightly horizontally on clothing tones so aspect on 16:9 stays realistic for seated posture
                    seated.append(torso)
    except Exception:
        pass

    if not standing:
        fallback = np.full((180, 72, 3), (95, 115, 145), dtype=np.uint8)
        cv2.circle(fallback, (36, 22), 14, (165, 185, 205), -1)
        standing.append(fallback)
        seated.append(fallback[:105, :].copy())

    return standing, seated


def render_floor_background(
    width: int,
    height: int,
    style: str,
    rng: np.random.Generator,
) -> np.ndarray:
    """Create procedural restaurant floor background (tile, oak wood, or cool slate)."""
    if style == "oak_wood":
        base = np.full((height, width, 3), (146, 174, 200), dtype=np.uint8)
        plank_h = max(24, height // 16)
        for row_idx, y in enumerate(range(0, height, plank_h)):
            tone = int(rng.integers(-10, 11))
            y2 = min(height, y + plank_h)
            base[y:y2] = np.clip(base[y:y2].astype(np.int16) + tone, 0, 255).astype(np.uint8)
            cv2.line(base, (0, y), (width, y), (118, 142, 168), 1)
            offset = (row_idx % 2) * (width // 6)
            for x in range(offset, width, max(80, width // 4)):
                cv2.line(base, (x, y), (x, y2), (122, 146, 170), 1)
    elif style == "cool_slate":
        base = np.full((height, width, 3), (186, 184, 180), dtype=np.uint8)
        step = max(48, width // 16)
        for y in range(0, height, step):
            cv2.line(base, (0, y), (width, y), (160, 158, 154), 1)
        for x in range(0, width, step):
            cv2.line(base, (x, 0), (x, height), (160, 158, 154), 1)
    else:
        # warm_tile default
        base = np.full((height, width, 3), (218, 222, 228), dtype=np.uint8)
        step = max(48, width // 20)
        for y in range(0, height, step):
            cv2.line(base, (0, y), (width, y), (202, 206, 212), 1)
        for x in range(0, width, step):
            cv2.line(base, (x, 0), (x, height), (202, 206, 212), 1)

    # Subtle ambient lighting vignette
    yy, xx = np.mgrid[0:height, 0:width]
    cy, cx = height * 0.48, width * 0.50
    dist = np.sqrt(((xx - cx) / max(1.0, width * 0.65)) ** 2 + ((yy - cy) / max(1.0, height * 0.65)) ** 2)
    vignette = np.clip(1.04 - 0.14 * dist, 0.78, 1.05)[..., None]
    grain = rng.integers(-4, 5, base.shape, dtype=np.int16)
    out = np.clip(base.astype(np.float32) * vignette + grain, 0, 255).astype(np.uint8)
    return out


def composite_sprite_with_shadow(
    canvas: np.ndarray,
    sprite: np.ndarray,
    x1: int,
    y1: int,
    x2: int,
    y2: int,
    tint_bgr: Tuple[int, int, int] = (0, 0, 0),
    cloth_color_bgr: Optional[Tuple[int, int, int]] = None,
) -> Tuple[int, int, int, int]:
    """Resize and blend sprite with floor drop shadow, returning clipped pixel box."""
    h_img, w_img = canvas.shape[:2]
    tw = max(4, x2 - x1)
    th = max(4, y2 - y1)
    resized = cv2.resize(sprite, (tw, th), interpolation=cv2.INTER_AREA if tw < sprite.shape[1] else cv2.INTER_LINEAR)

    if any(t != 0 for t in tint_bgr):
        resized = np.clip(resized.astype(np.int16) + np.array(tint_bgr, dtype=np.int16), 0, 255).astype(np.uint8)

    if cloth_color_bgr is not None:
        # Subtle tabletop overlay band inside middle top slice
        cy1, cy2 = int(th * 0.14), int(th * 0.42)
        cx1, cx2 = int(tw * 0.12), int(tw * 0.88)
        overlay = resized[cy1:cy2, cx1:cx2]
        if overlay.size > 0:
            tint_layer = np.full_like(overlay, cloth_color_bgr)
            resized[cy1:cy2, cx1:cx2] = cv2.addWeighted(overlay, 0.65, tint_layer, 0.35, 0)

    # Draw soft drop shadow slightly below bottom edge
    sh_cx = (x1 + x2) // 2
    sh_cy = min(h_img - 1, y2 - max(2, int(th * 0.04)))
    cv2.ellipse(
        canvas,
        (sh_cx, sh_cy),
        (max(4, int(tw * 0.42)), max(3, int(th * 0.08))),
        0,
        0,
        360,
        (135, 138, 142),
        -1,
    )

    vx1 = max(0, x1)
    vy1 = max(0, y1)
    vx2 = min(w_img, x2)
    vy2 = min(h_img, y2)
    if vx2 <= vx1 or vy2 <= vy1:
        return (0, 0, 0, 0)

    sx1 = vx1 - x1
    sy1 = vy1 - y1
    sx2 = sx1 + (vx2 - vx1)
    sy2 = sy1 + (vy2 - vy1)
    canvas[vy1:vy2, vx1:vx2] = resized[sy1:sy2, sx1:sx2]
    return (vx1, vy1, vx2, vy2)
