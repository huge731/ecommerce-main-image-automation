#!/usr/bin/env python3
"""Reusable CV pack restoration, studio cutout, cyclorama backdrop, and optical typography helpers."""
from __future__ import annotations

import os
from pathlib import Path
from typing import Iterable, Sequence

import cv2
import numpy as np
from PIL import Image, ImageChops, ImageDraw, ImageEnhance, ImageFilter, ImageFont


def imread_u(path: Path | str) -> np.ndarray:
    """Unicode-safe image reader returning a BGR uint8 array."""
    p = Path(path)
    if not p.is_file():
        raise FileNotFoundError(f"Image not found: {p}")
    data = np.fromfile(str(p), dtype=np.uint8)
    img = cv2.imdecode(data, cv2.IMREAD_COLOR)
    if img is None:
        raise ValueError(f"Failed to decode image: {p}")
    return img


def white_bg_mask(bgr: np.ndarray, threshold: int = 242) -> np.ndarray:
    """Compute a clean foreground mask by flood-filling a near-white studio border."""
    rgb = cv2.cvtColor(bgr, cv2.COLOR_BGR2RGB)
    pil = Image.fromarray(rgb)
    r, g, b = pil.split()
    white = ImageChops.darker(ImageChops.darker(r, g), b).point(lambda v: 255 if v >= threshold else 0)
    frame = Image.new("L", (pil.width + 2, pil.height + 2), 255)
    frame.paste(white, (1, 1))
    ImageDraw.floodfill(frame, (0, 0), 128)
    alpha = frame.crop((1, 1, pil.width + 1, pil.height + 1)).point(lambda v: 0 if v == 128 else 255)
    alpha = alpha.filter(ImageFilter.MinFilter(5)).filter(ImageFilter.MaxFilter(3))
    return np.array(alpha, dtype=np.uint8)


def cutout_rgba_clean(
    path: Path | str,
    target_h: int,
    angle: float = 0.0,
    threshold: int = 242,
) -> Image.Image:
    """Cut out a product photo onto transparent RGBA, crop tight, resize, and rotate."""
    with Image.open(path) as opened:
        src = opened.convert("RGBA")
    orig_alpha = src.getchannel("A")
    extrema = orig_alpha.getextrema()
    if extrema is not None and extrema[0] < 250:
        alpha = orig_alpha
    else:
        rr, gg, bb = src.convert("RGB").split()
        white = ImageChops.darker(ImageChops.darker(rr, gg), bb).point(lambda v: 255 if v >= threshold else 0)
        frame = Image.new("L", (src.width + 2, src.height + 2), 255)
        frame.paste(white, (1, 1))
        ImageDraw.floodfill(frame, (0, 0), 128)
        alpha = frame.crop((1, 1, src.width + 1, src.height + 1)).point(lambda v: 0 if v == 128 else 255)
        alpha = alpha.filter(ImageFilter.MinFilter(5)).filter(ImageFilter.MaxFilter(3)).filter(ImageFilter.GaussianBlur(0.4))
    src.putalpha(alpha)
    bbox = alpha.point(lambda v: 255 if v > 8 else 0).getbbox()
    if bbox is None:
        raise ValueError(f"Cutout produced empty foreground mask: {path}")
    cut = src.crop(bbox)
    w = max(1, round(target_h * cut.width / max(1, cut.height)))
    scaled = cut.resize((w, max(1, int(target_h))), Image.Resampling.LANCZOS)
    if angle:
        scaled = scaled.rotate(angle, resample=Image.Resampling.BICUBIC, expand=True)
    return scaled


def harmonize_pack(
    prod: Image.Image,
    brightness: float = 1.0,
    sat: float = 1.0,
    warm_r: float = 1.0,
    cool_b: float = 1.0,
) -> Image.Image:
    """Apply subtle global exposure, saturation, and temperature tuning while keeping print sharp."""
    rgba = prod.convert("RGBA")
    a = rgba.getchannel("A")
    rgb = rgba.convert("RGB")
    if brightness != 1.0:
        rgb = ImageEnhance.Brightness(rgb).enhance(brightness)
    if sat != 1.0:
        rgb = ImageEnhance.Color(rgb).enhance(sat)
    if warm_r != 1.0 or cool_b != 1.0:
        arr = np.array(rgb, dtype=np.float32)
        arr[..., 0] = np.clip(arr[..., 0] * warm_r, 0, 255)
        arr[..., 2] = np.clip(arr[..., 2] * cool_b, 0, 255)
        rgb = Image.fromarray(arr.astype(np.uint8), "RGB")
    out = rgb.convert("RGBA")
    out.putalpha(a)
    return out


def paste_with_grounding_shadow(
    canvas: Image.Image,
    prod: Image.Image,
    x: int,
    y: int,
    shadow_rgb: tuple[int, int, int] = (28, 12, 8),
    cast_dx: int = 24,
    cast_dy: int = -12,
    cast_op: int = 75,
    contact_op: int = 185,
    standing: bool = True,
) -> tuple[int, int, int, int]:
    """Composite a cutout onto RGBA canvas with cast and contact grounding shadows."""
    pw, ph = prod.size
    a = prod.convert("RGBA").getchannel("A")
    if standing and cast_op > 0 and cast_dy < 0:
        tr = (
            1,
            -cast_dx / cast_dy,
            cast_dx * (y + ph) / cast_dy - x,
            0,
            -ph / cast_dy,
            ph + ph * (y + ph) / cast_dy,
        )
        proj = a.transform(canvas.size, Image.Transform.AFFINE, tr, Image.Resampling.BILINEAR)
        proj = proj.filter(ImageFilter.GaussianBlur(15)).point(lambda v: round(v * cast_op / 255))
        canvas.paste((*shadow_rgb, 255), (0, 0, *canvas.size), proj)
    elif cast_op > 0:
        ox = int(cast_dx) if not standing else int(cast_dx * 0.5)
        oy = int(cast_dy) if not standing else max(4, int(abs(cast_dy) * 0.5))
        drop = Image.new("L", canvas.size, 0)
        drop.paste(a, (x + ox, y + oy))
        drop = drop.filter(ImageFilter.GaussianBlur(9)).point(lambda v: round(v * cast_op / 255))
        canvas.paste((*shadow_rgb, 255), (0, 0, *canvas.size), drop)
    if contact_op > 0:
        solid = a.point(lambda v: 255 if v >= 64 else 0)
        mask = Image.new("L", canvas.size, 0)
        dr = ImageDraw.Draw(mask)
        rad = max(2, round(ph * 0.018))
        for col in range(pw):
            span = solid.crop((col, 0, col + 1, ph)).getbbox()
            if span:
                foot = y + span[3] + 1
                dr.line((x + col, foot - rad, x + col, foot + rad), fill=contact_op)
        canvas.paste((*shadow_rgb, 255), (0, 0, *canvas.size), mask.filter(ImageFilter.GaussianBlur(7)))
    canvas.alpha_composite(prod.convert("RGBA"), (x, y))
    return (x, y, x + pw, y + ph)


def _validate_trim_ratios(left_trim_ratio: float, right_trim_ratio: float, top_trim_ratio: float, bot_trim_ratio: float) -> None:
    if left_trim_ratio < 0.0 or right_trim_ratio < 0.0 or top_trim_ratio < 0.0 or bot_trim_ratio < 0.0:
        raise ValueError("trim ratios must be non-negative")
    if left_trim_ratio + right_trim_ratio >= 1.0:
        raise ValueError("left_trim_ratio + right_trim_ratio must be < 1.0")
    if top_trim_ratio + bot_trim_ratio >= 1.0:
        raise ValueError("top_trim_ratio + bot_trim_ratio must be < 1.0")


def extract_front_face_mask(
    alpha: np.ndarray,
    left_trim_ratio: float = 0.0,
    right_trim_ratio: float = 0.0,
    top_trim_ratio: float = 0.0,
    bot_trim_ratio: float = 0.0,
) -> np.ndarray:
    """Trim a foreground silhouette mask by fractional side ratios to isolate the flat front panel."""
    _validate_trim_ratios(left_trim_ratio, right_trim_ratio, top_trim_ratio, bot_trim_ratio)
    ys, xs = np.where(alpha > 128)
    if len(xs) == 0:
        return alpha.copy()
    x0, x1 = int(xs.min()), int(xs.max())
    y0, y1 = int(ys.min()), int(ys.max())
    w = max(1, x1 - x0)
    h = max(1, y1 - y0)
    tx0 = min(x1, x0 + int(round(w * max(0.0, left_trim_ratio))))
    tx1 = max(tx0 + 1, x1 - int(round(w * max(0.0, right_trim_ratio))))
    ty0 = min(y1, y0 + int(round(h * max(0.0, top_trim_ratio))))
    ty1 = max(ty0 + 1, y1 - int(round(h * max(0.0, bot_trim_ratio))))
    out = np.zeros_like(alpha)
    out[ty0 : ty1 + 1, tx0 : tx1 + 1] = alpha[ty0 : ty1 + 1, tx0 : tx1 + 1]
    return out


def make_keepout_mask(
    shape_hw: tuple[int, int],
    ellipses: Iterable | None = None,
    polygons: Iterable | None = None,
    rects: Iterable | None = None,
) -> np.ndarray:
    """Build a uint8 keepout mask (255 = protected foreground) from ellipses, polygons, and rects."""
    h, w = int(shape_hw[0]), int(shape_hw[1])
    mask = np.zeros((h, w), dtype=np.uint8)

    def _dilate_into(layer: np.ndarray, dilate_px: int) -> None:
        if dilate_px > 0:
            k = dilate_px * 2 + 1
            layer = cv2.dilate(layer, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (k, k)))
        np.bitwise_or(mask, layer, out=mask)

    for item in ellipses or []:
        layer = np.zeros((h, w), dtype=np.uint8)
        dilate_px = 0
        if isinstance(item, dict):
            cx, cy = item["center"]
            rx, ry = item["axes"]
            angle = float(item.get("angle", 0.0))
            dilate_px = int(item.get("dilate_px", 0))
        elif len(item) == 3:
            (cx, cy), (rx, ry), angle = item
        elif len(item) == 5:
            cx, cy, rx, ry, angle = item
        else:
            cx, cy, rx, ry = item
            angle = 0.0
        cv2.ellipse(layer, (int(round(cx)), int(round(cy))), (int(round(rx)), int(round(ry))), float(angle), 0, 360, 255, -1)
        _dilate_into(layer, dilate_px)

    for item in polygons or []:
        layer = np.zeros((h, w), dtype=np.uint8)
        dilate_px = 0
        if isinstance(item, dict):
            pts = np.array(item["points"], dtype=np.int32)
            dilate_px = int(item.get("dilate_px", 0))
        else:
            pts = np.array(item, dtype=np.int32)
        if len(pts) >= 3:
            cv2.fillPoly(layer, [pts], 255)
            _dilate_into(layer, dilate_px)

    for item in rects or []:
        layer = np.zeros((h, w), dtype=np.uint8)
        dilate_px = 0
        if isinstance(item, dict):
            x0, y0, x1, y1 = item["box"]
            dilate_px = int(item.get("dilate_px", 0))
        else:
            x0, y0, x1, y1 = item
        cv2.rectangle(layer, (int(round(x0)), int(round(y0))), (int(round(x1)), int(round(y1))), 255, -1)
        _dilate_into(layer, dilate_px)

    return mask


def relit_blend(
    scene_bgr: np.ndarray,
    warped_prod: np.ndarray,
    warped_mask: np.ndarray,
    shading_sigma: float = 42.0,
    shading_strength: float = 0.76,
    feather_px: float = 3.0,
    compose_onto: np.ndarray | None = None,
    keepout_mask: np.ndarray | None = None,
) -> np.ndarray:
    """Match low-frequency LAB illumination & mild chromaticity, then feather-blend onto scene."""
    target_bgr = scene_bgr if compose_onto is None else compose_onto
    if not np.any(warped_mask):
        return target_bgr.copy()
    sig = max(0.5, float(shading_sigma))
    soft_m = (warped_mask.astype(np.float32) / 255.0)[..., None]
    w_safe = np.maximum(cv2.GaussianBlur(soft_m[..., 0], (0, 0), sig), 1e-3)
    real_lab = cv2.cvtColor(warped_prod, cv2.COLOR_BGR2LAB).astype(np.float32)
    ai_lab = cv2.cvtColor(scene_bgr, cv2.COLOR_BGR2LAB).astype(np.float32)
    rL = cv2.GaussianBlur(real_lab[..., 0] * soft_m[..., 0], (0, 0), sig) / w_safe
    aL = cv2.GaussianBlur(ai_lab[..., 0] * soft_m[..., 0], (0, 0), sig) / w_safe
    ratio = 1.0 + (np.clip(aL / np.maximum(rL, 12.0), 0.72, 1.18) - 1.0) * float(shading_strength)
    out_lab = real_lab.copy()
    out_lab[..., 0] = np.clip(real_lab[..., 0] * ratio, 0, 255)
    sig_c = sig * 1.4
    w_safe_c = np.maximum(cv2.GaussianBlur(soft_m[..., 0], (0, 0), sig_c), 1e-3)
    for ch in (1, 2):
        rl = cv2.GaussianBlur(real_lab[..., ch] * soft_m[..., 0], (0, 0), sig_c) / w_safe_c
        al = cv2.GaussianBlur(ai_lab[..., ch] * soft_m[..., 0], (0, 0), sig_c) / w_safe_c
        out_lab[..., ch] = np.clip(real_lab[..., ch] + np.clip(al - rl, -6.0, 6.0) * 0.45, 0, 255)
    relit = cv2.cvtColor(out_lab.astype(np.uint8), cv2.COLOR_LAB2BGR)
    if feather_px > 0:
        alpha_f = np.clip(cv2.GaussianBlur(soft_m[..., 0], (0, 0), float(feather_px)), 0.0, 1.0)[..., None]
    else:
        alpha_f = soft_m.copy()
    if keepout_mask is not None:
        alpha_f[keepout_mask > 0] = 0.0
    blended = target_bgr.astype(np.float32) * (1.0 - alpha_f) + relit.astype(np.float32) * alpha_f
    return np.clip(blended, 0, 255).astype(np.uint8)


def align_and_restore(
    scene_bgr: np.ndarray,
    prod_bgr: np.ndarray,
    prod_alpha: np.ndarray,
    roi: Sequence[int],
    label: str = "pack",
    left_trim_ratio: float = 0.0,
    right_trim_ratio: float = 0.0,
    top_trim_ratio: float = 0.0,
    bot_trim_ratio: float = 0.0,
    shading_sigma: float = 42.0,
    shading_strength: float = 0.76,
    feather_px: float = 2.5,
    inset_px: int = 2,
    keepout_mask: np.ndarray | None = None,
    clip_quad: Sequence[Sequence[float]] | None = None,
    ratio_thresh: float = 0.75,
    ransac_thresh: float = 2.8,
    compose_onto: np.ndarray | None = None,
) -> tuple[np.ndarray, dict]:
    """Align a real pack onto an AI scene ROI via SIFT + USAC_MAGSAC and blend with LAB relighting."""
    h_s, w_s = scene_bgr.shape[:2]
    if len(roi) != 4:
        raise ValueError(f"{label}: roi must have 4 ints [x0, y0, x1, y1]")
    rx0, ry0, rx1, ry1 = [int(v) for v in roi]
    if not (0 <= rx0 < rx1 <= w_s and 0 <= ry0 < ry1 <= h_s):
        raise ValueError(f"{label}: invalid roi {roi!r} for scene size ({w_s}, {h_s})")
    s_roi = scene_bgr[ry0:ry1, rx0:rx1]
    sift = cv2.SIFT_create(nfeatures=8000)
    kp1, des1 = sift.detectAndCompute(cv2.cvtColor(prod_bgr, cv2.COLOR_BGR2GRAY), prod_alpha)
    kp2, des2 = sift.detectAndCompute(cv2.cvtColor(s_roi, cv2.COLOR_BGR2GRAY), None)
    if des1 is None or des2 is None or len(kp1) < 4 or len(kp2) < 4:
        raise ValueError(f"{label}: insufficient SIFT keypoints")
    matches = cv2.BFMatcher().knnMatch(des1, des2, k=2)
    good = [pair[0] for pair in matches if len(pair) == 2 and pair[0].distance < ratio_thresh * pair[1].distance]
    if len(good) < 20:
        raise ValueError(f"{label}: too few matches ({len(good)})")
    src_pts = np.float32([kp1[m.queryIdx].pt for m in good]).reshape(-1, 1, 2)
    dst_pts = np.float32([[kp2[m.trainIdx].pt[0] + rx0, kp2[m.trainIdx].pt[1] + ry0] for m in good]).reshape(-1, 1, 2)
    H, inl = cv2.findHomography(src_pts, dst_pts, cv2.USAC_MAGSAC, float(ransac_thresh))
    if H is None or inl is None:
        raise ValueError(f"{label}: homography estimation failed")
    inliers = inl.ravel().astype(bool)
    if int(inliers.sum()) < 4:
        raise ValueError(f"{label}: too few RANSAC inliers ({int(inliers.sum())})")
    proj = cv2.perspectiveTransform(src_pts[inliers], H)
    rmse = float(np.sqrt(np.mean(np.sum((proj - dst_pts[inliers]) ** 2, axis=2))))

    warped_prod = cv2.warpPerspective(prod_bgr, H, (w_s, h_s), flags=cv2.INTER_LANCZOS4, borderMode=cv2.BORDER_REPLICATE)
    face_mask = extract_front_face_mask(prod_alpha, left_trim_ratio, right_trim_ratio, top_trim_ratio, bot_trim_ratio)
    if inset_px > 0:
        k = int(inset_px) * 2 + 1
        face_mask = cv2.erode(face_mask, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (k, k)))
    warped_mask = cv2.warpPerspective(face_mask, H, (w_s, h_s), flags=cv2.INTER_LINEAR, borderValue=0)

    if clip_quad is not None:
        clip = np.zeros((h_s, w_s), dtype=np.uint8)
        cv2.fillConvexPoly(clip, np.array(clip_quad, dtype=np.int32), 255)
        clip = cv2.erode(clip, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (9, 9)))
        warped_mask = cv2.bitwise_and(warped_mask, clip)
    if keepout_mask is not None:
        warped_mask = cv2.bitwise_and(warped_mask, cv2.bitwise_not(keepout_mask))

    out = relit_blend(
        scene_bgr,
        warped_prod,
        warped_mask,
        shading_sigma,
        shading_strength,
        feather_px,
        compose_onto=compose_onto,
        keepout_mask=keepout_mask,
    )
    stats = {
        "label": label,
        "mode": "sift",
        "good_matches": len(good),
        "inliers": int(inliers.sum()),
        "rmse_px": round(rmse, 2),
        "clipped": clip_quad is not None,
        "kept_out": keepout_mask is not None,
    }
    return out, stats


def restore_quad(
    scene_bgr: np.ndarray,
    prod_bgr: np.ndarray,
    prod_alpha: np.ndarray,
    dst_quad: Sequence[Sequence[float]],
    label: str = "sachet",
    left_trim_ratio: float = 0.0,
    right_trim_ratio: float = 0.0,
    top_trim_ratio: float = 0.0,
    bot_trim_ratio: float = 0.0,
    shading_sigma: float = 30.0,
    shading_strength: float = 0.78,
    feather_px: float = 1.5,
    inset_px: int = 2,
    keepout_mask: np.ndarray | None = None,
    compose_onto: np.ndarray | None = None,
) -> tuple[np.ndarray, dict]:
    """Warp a real pack onto an exact 4-corner scene quad [TL, TR, BR, BL] with LAB relighting."""
    _validate_trim_ratios(left_trim_ratio, right_trim_ratio, top_trim_ratio, bot_trim_ratio)
    ys, xs = np.where(prod_alpha > 128)
    if len(xs) == 0:
        raise ValueError(f"{label}: empty product alpha mask")
    x0, x1, y0, y1 = int(xs.min()), int(xs.max()), int(ys.min()), int(ys.max())
    w, h = max(1, x1 - x0), max(1, y1 - y0)
    sx0 = x0 + w * max(0.0, left_trim_ratio)
    sx1 = x1 - w * max(0.0, right_trim_ratio)
    sy0 = y0 + h * max(0.0, top_trim_ratio)
    sy1 = y1 - h * max(0.0, bot_trim_ratio)
    src_4 = np.float32([[sx0, sy0], [sx1, sy0], [sx1, sy1], [sx0, sy1]])
    dst_4 = np.float32(dst_quad)
    if dst_4.shape != (4, 2):
        raise ValueError(f"{label}: dst_quad must have shape (4, 2)")
    H = cv2.getPerspectiveTransform(src_4, dst_4)
    h_s, w_s = scene_bgr.shape[:2]
    warped_prod = cv2.warpPerspective(prod_bgr, H, (w_s, h_s), flags=cv2.INTER_LANCZOS4, borderMode=cv2.BORDER_REPLICATE)
    face_mask = extract_front_face_mask(prod_alpha, left_trim_ratio, right_trim_ratio, top_trim_ratio, bot_trim_ratio)
    if inset_px > 0:
        k = int(inset_px) * 2 + 1
        face_mask = cv2.erode(face_mask, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (k, k)))
    warped_mask = cv2.warpPerspective(face_mask, H, (w_s, h_s), flags=cv2.INTER_LINEAR, borderValue=0)
    if keepout_mask is not None:
        warped_mask = cv2.bitwise_and(warped_mask, cv2.bitwise_not(keepout_mask))
    out = relit_blend(
        scene_bgr,
        warped_prod,
        warped_mask,
        shading_sigma,
        shading_strength,
        feather_px,
        compose_onto=compose_onto,
        keepout_mask=keepout_mask,
    )
    return out, {
        "label": label,
        "mode": "exact-4corner-quad",
        "dst_quad": dst_4.tolist(),
        "mask_area_px": int(np.count_nonzero(warped_mask)),
        "kept_out": keepout_mask is not None,
    }


def parse_rgb(value: str | Sequence[int]) -> tuple[int, int, int]:
    """Parse '#RRGGBB', '#RRGGBBAA', or an RGB tuple/list into (r, g, b)."""
    if isinstance(value, (tuple, list)):
        return (int(value[0]), int(value[1]), int(value[2]))
    h = str(value).strip().lstrip("#")
    if len(h) == 3:
        h = "".join(c * 2 for c in h)
    if len(h) not in (6, 8):
        raise ValueError(f"Invalid hex color: {value!r}")
    return (int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16))


def rel_lum(rgb: tuple[int, int, int]) -> float:
    """Compute WCAG 2.1 relative luminance for an sRGB triplet."""
    def _lin(c: int) -> float:
        s = c / 255.0
        return s / 12.92 if s <= 0.03928 else ((s + 0.055) / 1.055) ** 2.4

    return 0.2126 * _lin(rgb[0]) + 0.7152 * _lin(rgb[1]) + 0.0722 * _lin(rgb[2])


def contrast(c1: tuple[int, int, int], c2: tuple[int, int, int]) -> float:
    """Compute WCAG 2.1 contrast ratio between two sRGB triplets."""
    l1, l2 = rel_lum(c1), rel_lum(c2)
    return (max(l1, l2) + 0.05) / (min(l1, l2) + 0.05)


def avg_rgb(im: Image.Image, box: Sequence[float]) -> tuple[int, int, int]:
    """Compute mean RGB color sampled inside box clamped to image bounds."""
    x0 = min(max(0, int(box[0])), max(0, im.width - 1))
    y0 = min(max(0, int(box[1])), max(0, im.height - 1))
    x1 = min(im.width, max(x0 + 1, int(box[2])))
    y1 = min(im.height, max(y0 + 1, int(box[3])))
    crop = im.convert("RGB").crop((x0, y0, x1, y1))
    px = crop.resize((1, 1), Image.Resampling.BOX).getpixel((0, 0))
    return (int(px[0]), int(px[1]), int(px[2]))


def _system_font_dirs() -> list[Path]:
    dirs: list[Path] = []
    windir = os.environ.get("WINDIR") or os.environ.get("SYSTEMROOT")
    if windir:
        dirs.append(Path(windir) / "Fonts")
    dirs.extend([
        Path("/usr/share/fonts"),
        Path("/usr/local/share/fonts"),
        Path("/System/Library/Fonts"),
        Path("/Library/Fonts"),
    ])
    return [d for d in dirs if d.is_dir()]


def _find_font(candidates: Sequence[str], dirs: Sequence[Path]) -> str | None:
    for name in candidates:
        for d in dirs:
            direct = d / name
            if direct.is_file():
                return str(direct)
    lower_set = {name.lower(): name for name in candidates}
    found: dict[str, str] = {}
    for d in dirs:
        if os.name == "nt":
            continue
        for root, _, files in os.walk(d):
            for fn in files:
                low = fn.lower()
                if low in lower_set and low not in found:
                    found[low] = str(Path(root) / fn)
    for name in candidates:
        hit = found.get(name.lower())
        if hit:
            return hit
    return None


def resolve_font_paths() -> dict[str, str | None]:
    """Discover serif/sans variable and fallback fonts across Windows, macOS, and Linux."""
    dirs = _system_font_dirs()
    return {
        "serif_vf": _find_font(("NotoSerifSC-VF.ttf",), dirs),
        "serif_fallback": _find_font(
            (
                "STZHONGS.TTF",
                "STSONG.TTF",
                "NotoSerifSC-Bold.otf",
                "NotoSerifSC-Regular.otf",
                "SourceHanSerifSC-Bold.otf",
                "simsun.ttc",
                "DejaVuSerif-Bold.ttf",
                "DejaVuSerif.ttf",
            ),
            dirs,
        ),
        "sans_vf": _find_font(("NotoSansSC-VF.ttf",), dirs),
        "sans_fallback": _find_font(
            (
                "Dengb.ttf",
                "Deng.ttf",
                "msyhbd.ttc",
                "msyh.ttc",
                "STXIHEI.TTF",
                "NotoSansSC-Bold.otf",
                "NotoSansSC-Regular.otf",
                "SourceHanSansSC-Bold.otf",
                "simhei.ttf",
                "DejaVuSans-Bold.ttf",
                "DejaVuSans.ttf",
            ),
            dirs,
        ),
    }


def load_font(
    path: str | None,
    size: int,
    weight: int | None = None,
    fallback: str | None = None,
) -> tuple[ImageFont.FreeTypeFont | ImageFont.ImageFont, str]:
    """Load a TrueType/OpenType font with optional VF weight axis and graceful fallback."""
    candidates: list[str] = []
    if path and Path(path).is_file():
        candidates.append(str(path))
    if fallback and Path(fallback).is_file() and str(fallback) not in candidates:
        candidates.append(str(fallback))
    for cand in candidates:
        try:
            f = ImageFont.truetype(cand, int(size))
            if weight is not None:
                try:
                    f.set_variation_by_axes([weight])
                    return f, f"{Path(cand).name}@{weight}"
                except Exception:
                    if cand == str(path) and fallback and Path(fallback).is_file() and fallback != path:
                        continue
            return f, Path(cand).name
        except OSError:
            continue
    try:
        return ImageFont.load_default(size=int(size)), "default"
    except TypeError:
        return ImageFont.load_default(), "default"


def measure_tracked(text: str, font, tracking: float = 0.0) -> tuple[float, int, int]:
    """Measure tracked text width and vertical font metrics (ascent, descent)."""
    if not text:
        ascent, descent = font.getmetrics() if hasattr(font, "getmetrics") else (0, 0)
        return 0.0, int(ascent), int(descent)
    widths = [font.getlength(ch) for ch in text]
    total_w = float(sum(widths) + tracking * max(0, len(text) - 1))
    ascent, descent = font.getmetrics() if hasattr(font, "getmetrics") else (widths[0], 0)
    return total_w, int(ascent), int(descent)


def apply_gradient_scrim(
    im: Image.Image,
    box: Sequence[int],
    direction: str = "top_left",
    max_alpha: int = 140,
    color: tuple[int, int, int] = (22, 11, 7),
) -> None:
    """Composite a smooth directional gradient scrim inside box on an RGBA canvas."""
    x0 = max(0, int(box[0]))
    y0 = max(0, int(box[1]))
    x1 = min(im.width, int(box[2]))
    y1 = min(im.height, int(box[3]))
    if x1 <= x0 or y1 <= y0 or max_alpha <= 0:
        return
    h, w = y1 - y0, x1 - x0
    ny = np.linspace(0.0, 1.0, h, dtype=np.float32)[:, None]
    nx = np.linspace(0.0, 1.0, w, dtype=np.float32)[None, :]
    if direction == "top_left":
        field = ((1.0 - ny) ** 1.25) * ((1.0 - nx) ** 1.05)
    elif direction == "top":
        field = np.broadcast_to((1.0 - ny) ** 1.35, (h, w))
    elif direction == "bottom":
        field = np.broadcast_to(ny ** 1.35, (h, w))
    elif direction == "left":
        field = np.broadcast_to((1.0 - nx) ** 1.35, (h, w))
    elif direction == "radial_top_left":
        dist = np.sqrt(nx * nx + ny * ny)
        field = np.clip(1.0 - dist, 0.0, 1.0) ** 1.5
    else:
        raise ValueError(f"Unsupported scrim direction: {direction!r}")
    alpha = np.clip(field * float(max_alpha), 0, 255).astype(np.uint8)
    patch = np.zeros((h, w, 4), dtype=np.uint8)
    patch[..., 0] = int(color[0])
    patch[..., 1] = int(color[1])
    patch[..., 2] = int(color[2])
    patch[..., 3] = alpha
    layer = Image.new("RGBA", im.size, (0, 0, 0, 0))
    layer.paste(Image.fromarray(patch, "RGBA"), (x0, y0))
    im.alpha_composite(layer)


def _measure_ink_span(dr: ImageDraw.ImageDraw, start_x: float, text: str, font, tracking: float) -> tuple[float, float]:
    if not text:
        return 0.0, 0.0
    ink_top, ink_bot = 1e9, -1e9
    cx = start_x
    for ch in text:
        bb = dr.textbbox((cx, 0), ch, font=font, anchor="ls")
        ink_top = min(ink_top, bb[1])
        ink_bot = max(ink_bot, bb[3])
        cx += font.getlength(ch) + tracking
    return ink_top, ink_bot


def draw_tracked(
    canvas: Image.Image,
    x: float,
    y: float,
    text: str,
    font,
    font_label: str,
    color: str,
    tracking: float = 0.0,
    align: str = "left",
    soft_shadow: tuple[str, int, float] | None = None,
    stroke_width: int = 0,
    stroke_fill: str | None = None,
) -> dict:
    """Draw tracked text with shared typographic baseline (anchor='ls') and report WCAG contrast."""
    dr = ImageDraw.Draw(canvas)
    total_w, ascent, _ = measure_tracked(text, font, tracking)
    start_x = x - total_w / 2.0 if align == "center" else (x - total_w if align == "right" else x)
    baseline_y = y + ascent
    min_y, max_y = baseline_y, y
    cur_x = start_x
    for ch in text:
        bb = dr.textbbox((cur_x, baseline_y), ch, font=font, anchor="ls", stroke_width=stroke_width)
        min_y = min(min_y, bb[1])
        max_y = max(max_y, bb[3])
        cur_x += font.getlength(ch) + tracking
    bbox = (int(start_x), int(min_y), int(start_x + total_w), int(max_y))
    bg = avg_rgb(canvas, bbox)
    fg = parse_rgb(color)
    cr = round(contrast(fg, bg), 2)
    if soft_shadow:
        sh_hex, sh_alpha, sh_blur = soft_shadow
        sh_layer = Image.new("RGBA", canvas.size, (0, 0, 0, 0))
        sd = ImageDraw.Draw(sh_layer)
        sx = start_x
        sh_rgb = parse_rgb(sh_hex)
        for ch in text:
            sd.text((sx, baseline_y + 2), ch, font=font, fill=(*sh_rgb, int(sh_alpha)), anchor="ls", stroke_width=stroke_width)
            sx += font.getlength(ch) + tracking
        if sh_blur > 0:
            sh_layer = sh_layer.filter(ImageFilter.GaussianBlur(float(sh_blur)))
        canvas.alpha_composite(sh_layer)
    dr = ImageDraw.Draw(canvas)
    sf_rgb = parse_rgb(stroke_fill) if stroke_fill else None
    cur_x = start_x
    for ch in text:
        dr.text(
            (cur_x, baseline_y),
            ch,
            font=font,
            fill=fg,
            anchor="ls",
            stroke_width=stroke_width,
            stroke_fill=sf_rgb,
        )
        cur_x += font.getlength(ch) + tracking
    return {"text": text, "font": font_label, "box": list(bbox), "contrast": cr, "fg": color}


def draw_plaque(
    canvas: Image.Image,
    box: Sequence[int],
    text: str,
    font,
    font_label: str,
    fill_hex: str,
    outline_hex: str | None,
    text_hex: str,
    tracking: float = 0.0,
    outline_w: int = 2,
    radius: int = 0,
    soft_shadow: tuple[str, int, float] | None = None,
) -> dict:
    """Draw a rectangular or rounded plaque with true optical ink-bbox centering."""
    x0, y0, x1, y1 = [int(v) for v in box]
    fill_rgb = parse_rgb(fill_hex)
    outline_rgb = parse_rgb(outline_hex) if outline_hex and outline_w > 0 else None
    if soft_shadow:
        sh_hex, sh_alpha, sh_blur = soft_shadow
        sh_rgb = parse_rgb(sh_hex)
        sh_layer = Image.new("RGBA", canvas.size, (0, 0, 0, 0))
        sd = ImageDraw.Draw(sh_layer)
        sh_box = (x0, y0 + 3, x1, y1 + 3)
        if radius > 0:
            sd.rounded_rectangle(sh_box, radius=int(radius), fill=(*sh_rgb, int(sh_alpha)))
        else:
            sd.rectangle(sh_box, fill=(*sh_rgb, int(sh_alpha)))
        if sh_blur > 0:
            sh_layer = sh_layer.filter(ImageFilter.GaussianBlur(float(sh_blur)))
        canvas.alpha_composite(sh_layer)
    dr = ImageDraw.Draw(canvas)
    if radius > 0:
        dr.rounded_rectangle((x0, y0, x1, y1), radius=int(radius), fill=fill_rgb, outline=outline_rgb, width=int(outline_w) if outline_rgb else 0)
    else:
        dr.rectangle((x0, y0, x1, y1), fill=fill_rgb, outline=outline_rgb, width=int(outline_w) if outline_rgb else 0)

    total_w, _, _ = measure_tracked(text, font, tracking)
    start_x = (x0 + x1) / 2.0 - total_w / 2.0
    ink_top, ink_bot = _measure_ink_span(dr, start_x, text, font, tracking)
    baseline_y = (y0 + y1) / 2.0 - (ink_top + ink_bot) / 2.0
    fg = parse_rgb(text_hex)
    cx = start_x
    for ch in text:
        dr.text((cx, baseline_y), ch, font=font, fill=fg, anchor="ls")
        cx += font.getlength(ch) + tracking
    real_box = [int(start_x), int(baseline_y + ink_top), int(start_x + total_w), int(baseline_y + ink_bot)]
    return {
        "text": text,
        "font": font_label,
        "box": real_box,
        "plaque": [x0, y0, x1, y1],
        "contrast": round(contrast(fg, fill_rgb), 2),
        "fg": text_hex,
    }


def draw_editorial_rule(
    canvas: Image.Image,
    start: Sequence[float],
    end: Sequence[float],
    color_hex: str,
    width: int = 2,
) -> None:
    """Draw a crisp editorial hairline rule."""
    dr = ImageDraw.Draw(canvas)
    dr.line((float(start[0]), float(start[1]), float(end[0]), float(end[1])), fill=parse_rgb(color_hex), width=int(width))


def draw_stamp_badge(
    canvas: Image.Image,
    box: Sequence[int],
    text: str,
    font,
    font_label: str,
    fill_hex: str,
    outline_hex: str | None,
    text_hex: str,
    radius: int = 4,
    outline_w: int = 2,
) -> dict:
    """Draw a compact square/seal editorial stamp with optical ink-bbox centering."""
    x0, y0, x1, y1 = [int(v) for v in box]
    bw, bh = x1 - x0, y1 - y0
    fill_rgb = parse_rgb(fill_hex)
    outline_rgb = parse_rgb(outline_hex) if outline_hex and outline_w > 0 else None
    dr = ImageDraw.Draw(canvas)
    dr.rounded_rectangle((x0, y0, x1, y1), radius=int(radius), fill=fill_rgb, outline=outline_rgb, width=int(outline_w) if outline_rgb else 0)
    if outline_rgb and min(bw, bh) >= 36:
        inset = max(4, int(outline_w) + 3)
        dr.rounded_rectangle(
            (x0 + inset, y0 + inset, x1 - inset, y1 - inset),
            radius=max(1, int(radius) - 2),
            outline=outline_rgb,
            width=1,
        )
    fg = parse_rgb(text_hex)
    single_w, _, _ = measure_tracked(text, font, 2.0)
    if len(text) == 4 and bw < bh * 1.45 and single_w > bw - 2 * outline_w - 10:
        lines = [text[:2], text[2:]]
    else:
        lines = [text]

    if len(lines) == 1:
        tw, _, _ = measure_tracked(lines[0], font, 1.0)
        sx = (x0 + x1) / 2.0 - tw / 2.0
        top, bot = _measure_ink_span(dr, sx, lines[0], font, 1.0)
        by = (y0 + y1) / 2.0 - (top + bot) / 2.0
        cx = sx
        for ch in lines[0]:
            dr.text((cx, by), ch, font=font, fill=fg, anchor="ls")
            cx += font.getlength(ch) + 1.0
        real_box = [int(sx), int(by + top), int(sx + tw), int(by + bot)]
    else:
        line_spans = []
        max_w = 0.0
        for ln in lines:
            tw, _, _ = measure_tracked(ln, font, 2.0)
            max_w = max(max_w, tw)
            t, b = _measure_ink_span(dr, 0.0, ln, font, 2.0)
            line_spans.append((ln, tw, t, b, b - t))
        gap = max(4.0, (bh - sum(s[4] for s in line_spans)) * 0.16)
        total_h = sum(s[4] for s in line_spans) + gap * (len(line_spans) - 1)
        cur_y = (y0 + y1) / 2.0 - total_h / 2.0
        for ln, tw, t, b, lh in line_spans:
            sx = (x0 + x1) / 2.0 - tw / 2.0
            by = cur_y - t
            cx = sx
            for ch in ln:
                dr.text((cx, by), ch, font=font, fill=fg, anchor="ls")
                cx += font.getlength(ch) + 2.0
            cur_y += lh + gap
        real_box = [int((x0 + x1) / 2.0 - max_w / 2.0), int((y0 + y1) / 2.0 - total_h / 2.0), int((x0 + x1) / 2.0 + max_w / 2.0), int((y0 + y1) / 2.0 + total_h / 2.0)]

    return {
        "text": text,
        "font": font_label,
        "box": real_box,
        "stamp": [x0, y0, x1, y1],
        "contrast": round(contrast(fg, fill_rgb), 2),
        "fg": text_hex,
    }


def make_cyclorama_backdrop(
    size: tuple[int, int],
    top_rgb: Sequence[int],
    horizon_rgb: Sequence[int],
    floor_rgb: Sequence[int],
    horizon_y_ratio: float = 0.50,
    light_center: tuple[float, float] = (0.35, 0.25),
    light_boost: float = 22.0,
) -> Image.Image:
    """Generate a seamless curved daylight studio cyclorama with soft radial light and subtle paper grain."""
    w, h = int(size[0]), int(size[1])
    hr = float(np.clip(horizon_y_ratio, 0.05, 0.95))
    ys = np.linspace(0.0, 1.0, h, dtype=np.float32)

    top = np.array(top_rgb[:3], dtype=np.float32)
    hor = np.array(horizon_rgb[:3], dtype=np.float32)
    flr = np.array(floor_rgb[:3], dtype=np.float32)

    # Smoothstep ramps above and below horizon — zero hard horizontal seam
    ramp = np.empty((h, 3), dtype=np.float32)
    upper = ys <= hr
    tu = np.clip(ys[upper] / max(hr, 1e-4), 0.0, 1.0)
    su = tu * tu * (3.0 - 2.0 * tu)
    ramp[upper] = top[None, :] * (1.0 - su[:, None]) + hor[None, :] * su[:, None]

    lower = ~upper
    tl = np.clip((ys[lower] - hr) / max(1.0 - hr, 1e-4), 0.0, 1.0)
    sl = tl * tl * (3.0 - 2.0 * tl)
    ramp[lower] = hor[None, :] * (1.0 - sl[:, None]) + flr[None, :] * sl[:, None]

    img = np.broadcast_to(ramp[:, None, :], (h, w, 3)).copy()

    # Soft radial key-light glow
    nx = np.linspace(0.0, 1.0, w, dtype=np.float32)[None, :]
    ny = ys[:, None]
    lx, ly = float(light_center[0]), float(light_center[1])
    d2 = ((nx - lx) / 0.55) ** 2 + ((ny - ly) / 0.48) ** 2
    glow = np.exp(-d2 * 1.45) * float(light_boost)
    img += glow[..., None]

    # Subtle deterministic paper grain prevents gradient banding
    rng = np.random.default_rng(42)
    grain = rng.normal(0.0, 1.35, size=(h, w, 1)).astype(np.float32)
    img = np.clip(img + grain, 0, 255).astype(np.uint8)
    return Image.fromarray(img, "RGB").convert("RGBA")
