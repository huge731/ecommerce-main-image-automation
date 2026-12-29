#!/usr/bin/env python3
"""Deterministic JSON-driven e-commerce main-image compositor (Pillow).

Generic, brand-agnostic overlay engine:
- Composites clean AI hero visuals (or reused backgrounds) to exact target size.
- Applies optional subtle top/bottom scrim gradients for readability.
- Places dark/light transparent trimmed brand logos accurately.
- Auto-fits headline/subtitle font sizes to stay inside safe bounds and avoid overlapping logo.
- Draws centered rounded pill badges and calculates WCAG 2.1 contrast ratios.
- Optionally builds side-by-side blind-comparison sheets (reference vs final at 375px & 180px).

Requires Pillow (standard in image pipelines). Zero brand/product hardcoding.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
from pathlib import Path
from typing import Any

if __name__ != "__main__" and str(Path(__file__).resolve().parent) not in sys.path:
    sys.path.insert(0, str(Path(__file__).resolve().parent))

import preflight_main_image as gate
import design_feedback
from PIL import ImageChops, Image, ImageDraw, ImageFilter, ImageFont

_WINDOWS_FONT_DIR = Path(os.environ.get("WINDIR", "")) / "Fonts"
DEFAULT_FONT_CANDIDATES = {
    "serif": [
        _WINDOWS_FONT_DIR / "STZHONGS.TTF",
        _WINDOWS_FONT_DIR / "NotoSerifSC-VF.ttf",
        _WINDOWS_FONT_DIR / "simsun.ttc",
        "/usr/share/fonts/opentype/noto/NotoSerifCJK-Regular.ttc",
    ],
    "sans_bold": [
        _WINDOWS_FONT_DIR / "msyhbd.ttc",
        _WINDOWS_FONT_DIR / "simhei.ttf",
        "/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc",
    ],
    "sans": [
        _WINDOWS_FONT_DIR / "msyh.ttc",
        _WINDOWS_FONT_DIR / "NotoSansSC-VF.ttf",
        "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
    ],
}


def resolve_font(spec: str | None, fallback_key: str) -> str:
    if spec and Path(spec).is_file():
        return spec
    for cand in DEFAULT_FONT_CANDIDATES.get(fallback_key, []):
        if Path(cand).is_file():
            return cand
    raise FileNotFoundError(f"No usable font found for {fallback_key} (spec={spec!r})")


def parse_rgb(value: list[int] | tuple[int, ...] | str) -> tuple[int, int, int]:
    if isinstance(value, str):
        s = value.lstrip("#")
        if len(s) == 6:
            return (int(s[0:2], 16), int(s[2:4], 16), int(s[4:6], 16))
        raise ValueError(f"Invalid hex color: {value!r}")
    if len(value) >= 3:
        return (int(value[0]), int(value[1]), int(value[2]))
    raise ValueError(f"Invalid RGB color: {value!r}")


def parse_rgba(value: list[int] | tuple[int, ...] | str, default_alpha: int = 255) -> tuple[int, int, int, int]:
    if isinstance(value, str):
        s = value.lstrip("#")
        if len(s) == 8:
            return (int(s[0:2], 16), int(s[2:4], 16), int(s[4:6], 16), int(s[6:8], 16))
        return (*parse_rgb(value), default_alpha)
    if len(value) == 4:
        return (int(value[0]), int(value[1]), int(value[2]), int(value[3]))
    return (*parse_rgb(value), default_alpha)


def rel_luminance(rgb: tuple[int, int, int]) -> float:
    def lin(c: int) -> float:
        s = c / 255.0
        return s / 12.92 if s <= 0.04045 else ((s + 0.055) / 1.055) ** 2.4

    r, g, b = rgb
    return 0.2126 * lin(r) + 0.7152 * lin(g) + 0.0722 * lin(b)


def contrast_ratio(fg: tuple[int, int, int], bg: tuple[int, int, int]) -> float:
    l1, l2 = rel_luminance(fg), rel_luminance(bg)
    return (max(l1, l2) + 0.05) / (min(l1, l2) + 0.05)


def avg_rgb_in_box(img: Image.Image, box: tuple[int, int, int, int]) -> tuple[int, int, int]:
    x1, y1, x2, y2 = box
    x1, y1 = max(0, x1), max(0, y1)
    x2, y2 = min(img.width, max(x1 + 1, x2)), min(img.height, max(y1 + 1, y2))
    crop = img.convert("RGB").crop((x1, y1, x2, y2)).resize((16, 16), Image.Resampling.BILINEAR)
    raw_data = crop.get_flattened_data() if hasattr(crop, "get_flattened_data") else crop.getdata()
    pixels = list(raw_data)
    n = max(1, len(pixels))
    return (
        sum(p[0] for p in pixels) // n,
        sum(p[1] for p in pixels) // n,
        sum(p[2] for p in pixels) // n,
    )


def make_gradient(w: int, h: int, color: tuple[int, int, int], top_alpha: int, bottom_alpha: int) -> Image.Image:
    grad = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    px = grad.load()
    for y in range(h):
        t = y / max(1, h - 1)
        a = int(top_alpha + (bottom_alpha - top_alpha) * t)
        for x in range(w):
            px[x, y] = (*color, a)
    return grad


def fit_font(font_path: str, text: str, max_size: int, min_size: int, max_width: int) -> ImageFont.FreeTypeFont:
    dummy = ImageDraw.Draw(Image.new("RGBA", (10, 10)))
    for size in range(max_size, min_size - 1, -1):
        font = ImageFont.truetype(font_path, size)
        bbox = dummy.textbbox((0, 0), text, font=font)
        if bbox[2] - bbox[0] <= max_width:
            return font
    return ImageFont.truetype(font_path, min_size)


def draw_centered_pill(
    canvas: Image.Image,
    xy: tuple[int, int, int, int],
    text: str,
    font: ImageFont.FreeTypeFont,
    fg: tuple[int, int, int],
    fill: tuple[int, int, int, int],
    outline: tuple[int, int, int, int] | None = None,
    outline_w: int = 2,
) -> None:
    x1, y1, x2, y2 = xy
    radius = max(4, (y2 - y1) // 2)
    overlay = Image.new("RGBA", canvas.size, (0, 0, 0, 0))
    d = ImageDraw.Draw(overlay)
    d.rounded_rectangle(xy, radius=radius, fill=fill, outline=outline, width=outline_w if outline else 0)
    canvas.alpha_composite(overlay)
    draw = ImageDraw.Draw(canvas)
    draw.text(((x1 + x2) / 2, (y1 + y2) / 2 - 1), text, font=font, fill=fg, anchor="mm")


def auto_pill_width(text: str, font: ImageFont.FreeTypeFont, pad_x: int = 28, min_w: int = 160, max_w: int = 380) -> int:
    dummy = ImageDraw.Draw(Image.new("RGBA", (10, 10)))
    bbox = dummy.textbbox((0, 0), text, font=font)
    return max(min_w, min(max_w, (bbox[2] - bbox[0]) + pad_x * 2))


def place_product(base: Image.Image, path: Path, cfg: dict) -> dict:
    with Image.open(path) as src:
        product = src.convert("RGBA")
    alpha = product.getchannel("A")
    mode = "alpha"
    if alpha.getextrema() == (255, 255):
        # Flood from a white frame to preserve enclosed white print.
        mode = "edge_white"
        r, g, b = product.convert("RGB").split()
        white = ImageChops.darker(ImageChops.darker(r, g), b).point(lambda v: 255 if v >= 245 else 0)
        frame = Image.new("L", (product.width + 2, product.height + 2), 255)
        frame.paste(white, (1, 1))
        ImageDraw.floodfill(frame, (0, 0), 128)
        alpha = frame.crop((1, 1, product.width + 1, product.height + 1)).point(lambda v: 0 if v == 128 else 255)
        if cfg.get("clean_white_edge"):
            # Remove isolated JPEG specks and inset the matte one pixel.
            alpha = alpha.filter(ImageFilter.MinFilter(5)).filter(ImageFilter.MaxFilter(3))
            alpha = alpha.filter(ImageFilter.GaussianBlur(0.5))
            mode = "edge_white_clean"
        product.putalpha(alpha)
    crop = alpha.getbbox()
    if crop is None:
        raise ValueError("Empty product layer")
    cut = product.crop(crop)
    target = float(cfg.get("target_height_ratio", 0.68))
    h = round(base.height * target)
    w = round(cut.width * h / cut.height)
    scaled = cut.resize((w, h), Image.Resampling.LANCZOS)
    scale = [w / cut.width, h / cut.height]
    rotation = float(cfg.get("rotation", 0))
    if rotation:
        scaled = scaled.rotate(rotation, resample=Image.Resampling.BICUBIC, expand=True)
    w, h = scaled.size
    x = int(cfg["x"]) if "x" in cfg else base.width - int(cfg.get("right_margin", 48)) - w
    y = int(cfg["y"]) if "y" in cfg else base.height - int(cfg.get("bottom_margin", 80)) - h
    if min(w, h) < 1 or min(x, y) < 0 or x + w > base.width or y + h > base.height:
        raise ValueError("Product must fit inside canvas")
    shadow = {"enabled": True, "opacity": 120, "blur": 9, "offset_y": 1, **cfg.get("shadow", {})}
    # Attenuate only translucent white fringe in the specified top strip.
    trim = int(cfg.get("top_fringe_px", 0))
    if trim:
        if not 0 < trim <= h:
            raise ValueError("Invalid top_fringe_px")
        strip = scaled.crop((0, 0, w, trim))
        r, g, b, a = strip.split()
        white = ImageChops.darker(ImageChops.darker(r, g), b).point(lambda v: 255 if v >= 240 else 0)
        strip.putalpha(Image.composite(a.point(lambda v: round(255 * (v / 255) ** 5)), a, white))
        scaled.paste(strip, (0, 0))
    if shadow["enabled"]:
        # Follow the bottom contour, ignoring faint antialiasing pixels.
        solid = scaled.getchannel("A").point(lambda a: 255 if a >= 64 else 0)
        mask = Image.new("L", base.size)
        draw = ImageDraw.Draw(mask)
        radius = max(2, round(h * 0.023))
        for col in range(w):
            span = solid.crop((col, 0, col + 1, h)).getbbox()
            if span:
                foot = y + span[3] + shadow["offset_y"]
                draw.line((x + col, foot - radius, x + col, foot + radius), fill=shadow["opacity"])
        cast = shadow.get("cast")
        if cast:
            # Project the silhouette onto the table with the bottom edge fixed.
            dx, dy = cast["dx"], cast["dy"]
            if dy >= 0:
                raise ValueError("Projected shadow dy must be negative")
            transform = (1, -dx / dy, dx * (y + h) / dy - x,
                         0, -h / dy, h + h * (y + h) / dy)
            projection = scaled.getchannel("A").transform(
                base.size, Image.Transform.AFFINE, transform, Image.Resampling.BILINEAR)
            projection = projection.filter(ImageFilter.GaussianBlur(cast["blur"]))
            projection = projection.point(lambda v: round(v * cast["opacity"] / 255))
            base.paste((52, 25, 0, 255), (0, 0, *base.size), projection)
        blurred = mask.filter(ImageFilter.GaussianBlur(shadow["blur"]))
        base.paste((39, 26, 16, 255), (0, 0, *base.size), blurred)
    base.alpha_composite(scaled, (x, y))
    return {"source_file": path.name, "source_sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
            "scale": scale, "source_size": product.size, "crop_box": crop, "mode": mode, "box": [x, y, x+w, y+h],
            "width_ratio": w/base.width, "height_ratio": h/base.height, "target_height_ratio": target,
            "rotation": rotation, "shadow": shadow}


def boxes_overlap(a: tuple[int, int, int, int], b: tuple[int, int, int, int]) -> bool:
    return a[0] < b[2] and b[0] < a[2] and a[1] < b[3] and b[1] < a[3]


def _box_area(box: tuple[int, int, int, int]) -> int:
    return max(0, box[2] - box[0]) * max(0, box[3] - box[1])


def _box_center(box: tuple[int, int, int, int]) -> tuple[float, float]:
    return ((box[0] + box[2]) / 2, (box[1] + box[3]) / 2)


def _rgb_distance(a: tuple[int, int, int], b: tuple[int, int, int]) -> float:
    return ((sum((x - y) ** 2 for x, y in zip(a, b))) ** 0.5) / (3 ** 0.5 * 255)


def visual_gate_checks(item: dict[str, Any], base: Image.Image, product_infos: list[dict[str, Any]],
                       rel, cw: int, ch: int) -> list[dict[str, Any]]:
    gate = item.get("visual_gate")
    if not gate:
        return []
    if not product_infos:
        return [{"slot": "product_focus", "passed": False, "reason": "no product layer"}]
    boxes = [tuple(info["box"]) for info in product_infos]
    union = (min(b[0] for b in boxes), min(b[1] for b in boxes),
             max(b[2] for b in boxes), max(b[3] for b in boxes))
    product_area = sum(_box_area(b) for b in boxes) / max(1, cw * ch)
    checks: list[dict[str, Any]] = []
    min_area = float(gate.get("min_product_area_ratio", 0.12))
    checks.append({"slot": "product_area_ratio", "value": round(product_area, 4),
                   "threshold": min_area, "passed": product_area >= min_area})

    focus_box = tuple(gate.get("focus_box", union))
    cx, cy = _box_center(union)
    focus_pass = focus_box[0] <= cx <= focus_box[2] and focus_box[1] <= cy <= focus_box[3]
    checks.append({"slot": "visual_focus", "value": [round(cx, 1), round(cy, 1)],
                   "focus_box": focus_box, "passed": focus_pass})

    min_product_px = int(gate.get("min_product_height_at_180", 52))
    product_px_180 = (union[3] - union[1]) * 180 / ch
    checks.append({"slot": "recognition_180", "value": round(product_px_180, 1),
                   "threshold": min_product_px, "passed": product_px_180 >= min_product_px})

    hook = str(gate.get("purchase_hook", "")).strip()
    semantic_text = " ".join(str(block.get("text", "")) for block in item.get("text_blocks", []))
    semantic_text += " " + (item.get("brand_text") or {}).get("text", "")
    required_terms = [str(term) for term in gate.get("required_terms", []) if str(term).strip()]
    forbidden_terms = [str(term) for term in gate.get("forbidden_terms", []) if str(term).strip()]
    if required_terms:
        missing = [term for term in required_terms if term not in semantic_text]
        checks.append({"slot": "product_semantics", "value": semantic_text,
                       "required_terms": required_terms, "missing_terms": missing,
                       "passed": not missing})
    if forbidden_terms:
        found = [term for term in forbidden_terms if term in semantic_text]
        checks.append({"slot": "product_semantics_forbidden", "value": semantic_text,
                       "forbidden_terms": forbidden_terms, "found_terms": found,
                       "passed": not found})
    generic = {"商品", "好物", "营养麦片", "早餐麦片", "品质之选"}
    hook_score = len([c for c in hook if not c.isspace() and c not in "·•|/"])
    hook_pass = bool(hook) and hook_score >= int(gate.get("min_hook_chars", 4)) and hook not in generic
    checks.append({"slot": "purchase_hook", "value": hook, "score": hook_score, "passed": hook_pass})

    bg_path = rel(item.get("scene_image") or item.get("background_image") or item["raw_image"])
    bg = Image.open(bg_path).convert("RGB").resize((cw, ch), Image.Resampling.LANCZOS)
    sample_box = tuple(gate.get("background_sample_box", [0, 0, cw, ch // 3]))
    bg_rgb = avg_rgb_in_box(bg, sample_box)
    product_rgb = avg_rgb_in_box(base, union)
    distance = _rgb_distance(bg_rgb, product_rgb)
    min_distance = float(gate.get("min_background_distance", 0.08))
    checks.append({"slot": "background_competition", "value": round(distance, 4),
                   "threshold": min_distance, "passed": distance >= min_distance})
    return checks


def compose_item(item: dict[str, Any], base_dir: Path, min_contrast: float = 4.5, *, planning=False, legacy=False) -> dict[str, Any]:
    def rel(p: str) -> Path:
        pp = Path(p)
        return pp if pp.is_absolute() else (base_dir / pp)

    if legacy:
        gate.require(not planning and "design_requirements" not in item and "design_preflight_required" not in item,
                     "legacy preview cannot bypass a contract")
        preflight = {"passed": False, "status": "legacy_preview"}
    else:
        preflight = gate.check(item, base_dir)
        preflight["feedback"] = design_feedback.plan(item, base_dir)
    raw_path = rel(item.get("scene_image") or item.get("background_image") or item["raw_image"])
    out_path = rel(item["output_image"])


    controlled = bool(item.get("scene_image"))
    if controlled and (item.get("raw_image") or item.get("background_image")):
        raise ValueError("Supply only scene_image for controlled generation")
    cw, ch = item.get("canvas_size", [1000, 1000] if controlled else [800, 800])
    shift_y = int(item.get("shift_y", 0))
    if planning:
        src_im = Image.new("RGBA", (cw, ch), "white")
    else:
        if not legacy:
            evidence = item["design_requirements"]["evidence"]
            gate.require(evidence.get("clean_scene_sha256") == gate.digest(raw_path), "clean scene hash")
            gate.require(evidence["clean_scene_sha256"] not in preflight["source_hashes"], "scene is product")
        src_im = Image.open(raw_path).convert("RGBA").resize((cw, ch), Image.Resampling.LANCZOS)
    if shift_y > 0:
        base = Image.new("RGBA", (cw, ch))
        top_strip = src_im.crop((0, 0, cw, 4)).resize((cw, shift_y), Image.Resampling.LANCZOS)
        base.paste(top_strip, (0, 0))
        base.paste(src_im.crop((0, 0, cw, ch - shift_y)), (0, shift_y))
    else:
        base = src_im

    theme = item.get("theme", {})
    top_scrim = theme.get("top_scrim")
    if top_scrim:
        sc = parse_rgb(top_scrim["color"])
        sh = int(top_scrim.get("height", int(ch * 0.23)))
        base.alpha_composite(make_gradient(cw, sh, sc, int(top_scrim.get("top_alpha", 190)), 0), (0, 0))
    bot_scrim = theme.get("bottom_scrim")
    if bot_scrim:
        sc = parse_rgb(bot_scrim["color"])
        sh = int(bot_scrim.get("height", int(ch * 0.14)))
        base.alpha_composite(make_gradient(cw, sh, sc, 0, int(bot_scrim.get("bottom_alpha", 195))), (0, ch - sh))

    layers = item.get("product_layers")
    if layers is None:
        legacy_layer = item.get("product_layer")
        layers = [legacy_layer] if legacy_layer else []
    if not isinstance(layers, list) or any(not isinstance(layer, dict) for layer in layers):
        raise ValueError("product_layers must be a list of product layer objects")
    if controlled and not layers:
        raise ValueError("scene_image requires a real product layer")
    product_infos = [place_product(base, rel(layer["path"]), layer) for layer in layers]
    product_info = product_infos[0] if len(product_infos) == 1 and "product_layers" not in item else None

    foreground_path = item.get("foreground_image")
    if foreground_path:
        with Image.open(rel(foreground_path)) as foreground_src:
            foreground = foreground_src.convert("RGBA").resize((cw, ch), Image.Resampling.LANCZOS)
        base.alpha_composite(foreground)

    margin_x = int(item.get("margin_x", 34))
    logo_cfg = item.get("logo")
    logo_box: tuple[int, int, int, int] | None = None
    if logo_cfg and logo_cfg.get("path"):
        logo = Image.open(rel(logo_cfg["path"])).convert("RGBA")
        lh = int(logo_cfg.get("height", 104))
        lw = max(1, int(logo.width * lh / max(1, logo.height)))
        logo_r = logo.resize((lw, lh), Image.Resampling.LANCZOS)
        corner = logo_cfg.get("corner", "top-left")
        ly = int(logo_cfg.get("y", 26))
        lx = margin_x if corner == "top-left" else (cw - margin_x - lw)
        lx = int(logo_cfg.get("x", lx))
        base.alpha_composite(logo_r, (lx, ly))
        logo_box = (lx, ly, lx + lw, ly + lh)

    serif_font = resolve_font(item.get("title_font"), "serif")
    sans_reg_font = resolve_font(item.get("sub_font"), "sans")
    sans_bold_font = resolve_font(item.get("badge_font"), "sans_bold")

    brand_text_cfg = item.get("brand_text")
    brand_text_box: tuple[int, int, int, int] | None = None
    if brand_text_cfg and str(brand_text_cfg.get("text", "")).strip():
        brand_font = ImageFont.truetype(
            str(brand_text_cfg.get("font") or sans_bold_font),
            int(brand_text_cfg.get("size", 30)),
        )
        brand_text = str(brand_text_cfg["text"]).strip()
        columns = int(brand_text_cfg.get("columns", 0))
        if columns:
            gate.require(columns > 0, "brand columns")
            brand_text = "\n".join(brand_text[i:i+columns] for i in range(0, len(brand_text), columns))
        bx = int(brand_text_cfg.get("x", margin_x))
        by = int(brand_text_cfg.get("y", 205))
        brand_stroke_w = int(brand_text_cfg.get("stroke_width", 0))
        if brand_stroke_w < 0:
            raise ValueError("brand_text stroke_width must be >= 0")
        brand_draw = ImageDraw.Draw(base)
        bb = brand_draw.textbbox((bx, by), brand_text, font=brand_font, stroke_width=brand_stroke_w)
        pad_x = int(brand_text_cfg.get("pad_x", 8))
        pad_y = int(brand_text_cfg.get("pad_y", 5))
        if pad_x < 0 or pad_y < 0:
            raise ValueError("brand_text pad_x and pad_y must be >= 0")
        fill = brand_text_cfg.get("fill")
        if fill:
            brand_draw.rounded_rectangle(
                (bb[0] - pad_x, bb[1] - pad_y, bb[2] + pad_x, bb[3] + pad_y),
                radius=int(brand_text_cfg.get("radius", 6)),
                fill=parse_rgb(fill),
            )
        fg = parse_rgb(brand_text_cfg.get("color", "#09265C"))
        brand_bg = avg_rgb_in_box(base, (bb[0] - pad_x, bb[1] - pad_y, bb[2] + pad_x, bb[3] + pad_y))
        brand_draw.text((bx, by), brand_text, font=brand_font, fill=fg, stroke_width=brand_stroke_w, stroke_fill=fg)
        brand_text_box = (bb[0] - pad_x, bb[1] - pad_y, bb[2] + pad_x, bb[3] + pad_y)

    placed_boxes = [("logo", logo_box), ("brand_text", brand_text_box)]
    product_overlap_meta: dict[str, tuple[str, set[str]]] = {}
    for index, (layer, info) in enumerate(zip(layers, product_infos), start=1):
        layer_name = f"product layer {index}"
        placed_boxes.append((layer_name, tuple(info["box"])))
        role = str(layer.get("role") or "").strip()
        allow_raw = layer.get("allow_overlap_roles")
        if allow_raw is None:
            allow_roles: set[str] = set()
        else:
            if not isinstance(allow_raw, list) or not all(isinstance(r, str) for r in allow_raw):
                raise ValueError(f"{layer_name} allow_overlap_roles must be a list of strings")
            allow_roles = {r.strip() for r in allow_raw if r.strip()}
        product_overlap_meta[layer_name] = (role, allow_roles)
    for index, (first_name, first_box) in enumerate(placed_boxes):
        if first_box is None:
            continue
        for second_name, second_box in placed_boxes[index + 1:]:
            if second_box is not None and boxes_overlap(first_box, second_box):
                if first_name in product_overlap_meta and second_name in product_overlap_meta:
                    r1, a1 = product_overlap_meta[first_name]
                    r2, a2 = product_overlap_meta[second_name]
                    if (r2 and r2 in a1) or (r1 and r1 in a2):
                        continue
                raise ValueError(f"{first_name} overlaps {second_name}: {first_box} intersects {second_box}")

    visual_checks = [] if planning else visual_gate_checks(item, base, product_infos, rel, cw, ch)

    headline = str(item.get("headline", "")).strip()
    subtitle = str(item.get("subtitle", "")).strip()
    title_fg = parse_rgb(theme.get("title_color", "#23272A"))
    sub_fg = parse_rgb(theme.get("sub_color", "#4F4B45"))
    accent_fg = parse_rgb(theme.get("accent_color", "#8E689E"))
    use_shadow = bool(theme.get("text_shadow", False))
    shadow_rgb = parse_rgb(theme.get("shadow_color", "#1E0604"))

    # Reserve horizontal region free of logo
    tx_left = margin_x
    tx_right = cw - margin_x
    if logo_box and logo_cfg.get("reserve_title_space", True):
        if logo_cfg.get("corner", "top-left") == "top-left":
            tx_left = logo_box[2] + 24
        else:
            tx_right = logo_box[0] - 24
    max_text_w = max(200, tx_right - tx_left)

    checks: list[dict[str, Any]] = []
    if brand_text_box:

        brand_fg = parse_rgb(brand_text_cfg.get("color", "#09265C"))
        brand_ratio = contrast_ratio(brand_fg, brand_bg)
        checks.append({"slot": "brand_text", "ratio": round(brand_ratio, 2), "passed": brand_ratio >= min_contrast})
    if headline:
        f_title = fit_font(serif_font, headline, int(item.get("title_max_size", 46)), 26, max_text_w)
        ty = int(item.get("title_y", 34))
        if use_shadow:
            sh_layer = Image.new("RGBA", base.size, (0, 0, 0, 0))
            sd = ImageDraw.Draw(sh_layer)
            sd.text((tx_left, ty), headline, font=f_title, fill=(*shadow_rgb, 175))
            if subtitle:
                f_sub_tmp = fit_font(sans_reg_font if item.get("sub_style") != "serif" else serif_font, subtitle, int(item.get("sub_max_size", 24)), 18, max_text_w)
                sd.text((tx_left + (136 if item.get("sub_inline_line", True) else 0), ty + int(f_title.size * 1.18)), subtitle, font=f_sub_tmp, fill=(*shadow_rgb, 165))
            base.alpha_composite(sh_layer.filter(ImageFilter.GaussianBlur(radius=3)))

        draw = ImageDraw.Draw(base)
        t_bbox = draw.textbbox((tx_left, ty), headline, font=f_title)
        bg_sample = avg_rgb_in_box(base, t_bbox)
        draw.text((tx_left, ty), headline, font=f_title, fill=title_fg)
        ratio = contrast_ratio(title_fg, bg_sample)
        checks.append({"slot": "headline", "ratio": round(ratio, 2), "passed": ratio >= min_contrast})

        if subtitle:
            sub_font_path = serif_font if item.get("sub_style") == "serif" else sans_reg_font
            sub_inline = bool(item.get("sub_inline_line", True))
            line_w = 112 if sub_inline else 128
            sub_x = tx_left + (line_w + 16 if sub_inline else 0)
            sub_max_w = max(160, tx_right - sub_x)
            f_sub = fit_font(sub_font_path, subtitle, int(item.get("sub_max_size", 24)), 18, sub_max_w)
            if sub_inline:
                sy = t_bbox[3] + 10
                line_y = sy + f_sub.size // 2 + 2
                draw.line([(tx_left, line_y), (tx_left + line_w, line_y)], fill=(*accent_fg, 210), width=2)
            else:
                line_y = t_bbox[3] + 10
                sy = line_y + 9
                draw.line([(tx_left, line_y), (tx_left + line_w, line_y)], fill=(*accent_fg, 220), width=2)

            box = draw.textbbox((sub_x, sy), subtitle, font=f_sub)
            ratio = contrast_ratio(sub_fg, avg_rgb_in_box(base, box))
            checks.append({"slot": "subtitle", "ratio": round(ratio, 2), "passed": ratio >= min_contrast})
            draw.text((sub_x, sy), subtitle, font=f_sub, fill=sub_fg)

    blocks = item.get("text_blocks", [])
    if blocks and (headline or subtitle or item.get("badges")):
        raise ValueError("Choose text_blocks or legacy copy layout")
    occupied = [(name, box) for name, box in placed_boxes if box is not None]
    for idx, block in enumerate(blocks):
        label = str(block["text"]).strip()
        if not label:
            raise ValueError("Empty text block")
        font = ImageFont.truetype(block.get("font") or sans_bold_font, int(block["size"]))
        stroke_w = int(block.get("stroke_width", 0))
        if stroke_w < 0:
            raise ValueError(f"Invalid stroke_width: {label}")
        fg = parse_rgb(block["color"])
        fill_val = block.get("fill")
        explicit_box = block.get("box")
        draw = ImageDraw.Draw(base)
        if fill_val is not None:
            outline_rgba = parse_rgba(block["outline"], 255) if block.get("outline") else None
            raw_outline_w = int(block.get("outline_width", 2))
            if raw_outline_w < 0:
                raise ValueError(f"Invalid outline_width: {label}")
            outline_w = raw_outline_w if outline_rgba else 0
            radius = int(block.get("radius", 24))
            if radius < 0:
                raise ValueError(f"Invalid radius: {label}")
            if explicit_box is not None:
                if (
                    not isinstance(explicit_box, (list, tuple))
                    or len(explicit_box) != 4
                    or not all(type(v) is int for v in explicit_box)
                    or explicit_box[0] >= explicit_box[2]
                    or explicit_box[1] >= explicit_box[3]
                ):
                    raise ValueError(f"Invalid text block box: {label}")
                pill_box = (explicit_box[0], explicit_box[1], explicit_box[2], explicit_box[3])
                cx = (pill_box[0] + pill_box[2]) / 2
                cy = (pill_box[1] + pill_box[3]) / 2 - 1
                text_rect = draw.textbbox((cx, cy), label, font=font, anchor="mm", stroke_width=stroke_w)
                inner = (
                    pill_box[0] + outline_w,
                    pill_box[1] + outline_w,
                    pill_box[2] - outline_w,
                    pill_box[3] - outline_w,
                )
                if (
                    text_rect[0] < inner[0]
                    or text_rect[1] < inner[1]
                    or text_rect[2] > inner[2]
                    or text_rect[3] > inner[3]
                ):
                    raise ValueError(f"Copy overflows pill box: {label}")
            else:
                pad_x = int(block.get("pad_x", 20))
                pad_y = int(block.get("pad_y", 10))
                if pad_x < 0 or pad_y < 0:
                    raise ValueError(f"Invalid pill padding: {label}")
                pos = (int(block["x"]), int(block["y"]))
                text_rect = draw.textbbox(pos, label, font=font, anchor="lt", stroke_width=stroke_w)
                pill_box = (text_rect[0] - pad_x, text_rect[1] - pad_y, text_rect[2] + pad_x, text_rect[3] + pad_y)
            if min(pill_box[:2]) < 0 or pill_box[2] > cw or pill_box[3] > ch:
                raise ValueError(f"Copy outside canvas: {label}")
            for name, region in occupied:
                if region and boxes_overlap(pill_box, region):
                    raise ValueError(f"Copy overlaps {name}: {label}")
            fill_rgba = parse_rgba(fill_val, 255)
            overlay = Image.new("RGBA", base.size, (0, 0, 0, 0))
            ImageDraw.Draw(overlay).rounded_rectangle(
                pill_box, radius=radius, fill=fill_rgba, outline=outline_rgba, width=outline_w
            )
            base.alpha_composite(overlay)
            ratio = contrast_ratio(fg, avg_rgb_in_box(base, pill_box))
            checks.append({"slot": f"copy_{idx}", "box": pill_box, "ratio": round(ratio, 2),
                           "passed": ratio >= min_contrast})
            draw = ImageDraw.Draw(base)
            if explicit_box is not None:
                draw.text((cx, cy), label, font=font, fill=fg, anchor="mm", stroke_width=stroke_w, stroke_fill=fg)
            else:
                draw.text(pos, label, font=font, fill=fg, anchor="lt", stroke_width=stroke_w, stroke_fill=fg)
            occupied.append(("copy", pill_box))
        else:
            if explicit_box is not None:
                raise ValueError(f"Text block box requires fill: {label}")
            pos = (int(block["x"]), int(block["y"]))
            rect = draw.textbbox(pos, label, font=font, anchor="lt", stroke_width=stroke_w)
            if min(rect[:2]) < 0 or rect[2] > cw or rect[3] > ch:
                raise ValueError(f"Copy outside canvas: {label}")
            for name, region in occupied:
                if region and boxes_overlap(rect, region):
                    raise ValueError(f"Copy overlaps {name}: {label}")
            ratio = contrast_ratio(fg, avg_rgb_in_box(base, rect))
            checks.append({"slot": f"copy_{idx}", "box": rect, "ratio": round(ratio, 2),
                           "passed": ratio >= min_contrast})
            draw.text(pos, label, font=font, fill=fg, anchor="lt", stroke_width=stroke_w, stroke_fill=fg)
            occupied.append(("copy", rect))

    # Bottom pills
    badges = item.get("badges", {})
    pill_h = int(item.get("pill_height", 52))
    pill_y2 = ch - int(item.get("pill_bottom_margin", 26))
    pill_y1 = pill_y2 - pill_h
    f_badge = ImageFont.truetype(sans_bold_font, int(item.get("badge_size", 23)))

    for side in ("left", "right"):
        bcfg = badges.get(side)
        if not bcfg or not str(bcfg.get("text", "")).strip():
            continue
        btxt = str(bcfg["text"]).strip()
        bw = int(bcfg["width"]) if bcfg.get("width") else auto_pill_width(btxt, f_badge, pad_x=26, min_w=190, max_w=int(cw * 0.48))
        x1, x2 = (margin_x, margin_x + bw) if side == "left" else (cw - margin_x - bw, cw - margin_x)
        bfill = parse_rgba(bcfg.get("fill", "#23272A"), 240)
        bfg = parse_rgb(bcfg.get("fg", "#FFFFFF"))
        bout = parse_rgba(bcfg["outline"], 225) if bcfg.get("outline") else None
        draw_centered_pill(base, (x1, pill_y1, x2, pill_y2), btxt, f_badge, bfg, bfill, outline=bout, outline_w=int(bcfg.get("outline_w", 2)))
        ratio = contrast_ratio(bfg, bfill[:3])
        checks.append({"slot": f"badge_{side}", "ratio": round(ratio, 2), "passed": ratio >= min_contrast})

    if not legacy:
        preflight["layout"] = gate.layout(item, product_infos, placed_boxes, checks)
    if planning:
        return preflight
    out_path.parent.mkdir(parents=True, exist_ok=True)
    base.convert("RGB").save(out_path, quality=int(item.get("jpeg_quality", 94)))
    all_passed = all(c["passed"] for c in checks)
    result = {
        "design_preflight": preflight,
        "id": item.get("id", out_path.stem),
        "output_image": str(out_path),
        "size": [cw, ch],
        "bytes": out_path.stat().st_size,
        "product_layer": product_info,
        "contrast_checks": checks,
        "contrast_passed": all_passed,
        "visual_checks": visual_checks,
        "visual_passed": all(check["passed"] for check in visual_checks),
    }
    if "product_layers" in item:
        result["product_layers"] = product_infos
    if controlled:
        result["scene_sha256"] = hashlib.sha256(raw_path.read_bytes()).hexdigest()
        result["previews"] = []
        with Image.open(out_path) as saved:
            for limit in (180, 375):
                preview = saved.convert("RGB")
                preview.thumbnail((limit, limit), Image.Resampling.LANCZOS)
                dest = out_path.with_name(f"{out_path.stem}-{limit}.png")
                preview.save(dest)
                result["previews"].append({"file": dest.name, "size": preview.size, "sha256": gate.digest(dest)})
    result["semantic_180"] = "pending" if not legacy else "unverified"
    result["business_acceptance"] = "unverified"
    return result


def build_compare_sheet(entries: list[tuple[str, Path, Path]], out_path: Path, title: str) -> None:
    font_lbl = ImageFont.truetype(resolve_font(None, "sans_bold"), 18)
    font_sm = ImageFont.truetype(resolve_font(None, "sans"), 14)

    pad = 20
    gap = 16
    tile = 320
    small = 180
    w = pad * 2 + tile * 2 + gap + 28 + small * 2 + gap
    h = pad * 2 + 44 + (tile + 54) * len(entries)
    canvas = Image.new("RGB", (w, h), (245, 245, 247))
    draw = ImageDraw.Draw(canvas)
    draw.text((pad, 14), title, font=font_lbl, fill=(25, 25, 28))

    y = 60
    for label, ref_p, new_p in entries:
        draw.text((pad, y), label, font=font_lbl, fill=(45, 45, 50))
        y_img = y + 28
        im_r = Image.open(ref_p).convert("RGB")
        im_n = Image.open(new_p).convert("RGB")
        canvas.paste(im_r.resize((tile, tile), Image.Resampling.LANCZOS), (pad, y_img))
        canvas.paste(im_n.resize((tile, tile), Image.Resampling.LANCZOS), (pad + tile + gap, y_img))
        draw.text((pad, y_img + tile + 5), "原参考图 (320px)", font=font_sm, fill=(95, 95, 102))
        draw.text((pad + tile + gap, y_img + tile + 5), "新成品 (320px)", font=font_sm, fill=(95, 95, 102))

        xs = pad + tile * 2 + gap + 28
        ys = y_img + (tile - small) // 2
        canvas.paste(im_r.resize((small, small), Image.Resampling.LANCZOS), (xs, ys))
        canvas.paste(im_n.resize((small, small), Image.Resampling.LANCZOS), (xs + small + gap, ys))
        draw.text((xs, ys + small + 6), "原 180px", font=font_sm, fill=(95, 95, 102))
        draw.text((xs + small + gap, ys + small + 6), "新 180px", font=font_sm, fill=(95, 95, 102))
        y = y_img + tile + 52


    canvas.save(out_path, quality=92)


def configure_stdio() -> None:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    if hasattr(sys.stderr, "reconfigure"):
        sys.stderr.reconfigure(encoding="utf-8")


def main() -> int:
    configure_stdio()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("config", type=Path, help="Path to JSON job config (single item or {'items': [...]}).")
    parser.add_argument("--min-contrast", type=float, default=4.5, help="Minimum WCAG 2.1 contrast ratio.")
    parser.add_argument("--compare-out", type=Path, help="Optional output path for side-by-side blind-comparison sheet.")
    parser.add_argument("--compare-title", default="主图同屏盲审对照（左：参考图 vs 右：新成品）")
    parser.add_argument("--strict", action="store_true", help="Exit 1 if any contrast check fails.")
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument("--legacy-preview", action="store_true", help="Replay old geometry fixtures only")
    modes.add_argument("--preflight-only", action="store_true")
    modes.add_argument("--reviews", type=Path, help="Evaluate independent readings of the saved preview")
    args = parser.parse_args()
    try:
        return run(args)
    except (OSError, ValueError, KeyError, TypeError, AttributeError, IndexError) as exc:
        print(json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False))
        print(str(exc), file=sys.stderr)
        return 1


def run(args):

    cfg_path = args.config.resolve()
    data = json.loads(cfg_path.read_text(encoding="utf-8-sig"))
    items = data["items"] if isinstance(data, dict) and "items" in data else [data]
    base_dir = cfg_path.parent

    gate.require(isinstance(items, list) and items and all(isinstance(i, dict) for i in items), "empty batch")
    if args.reviews:
        gate.require(len(items) == 1, "one reviewed image per job")
        item = items[0]
        output = base_dir / item["output_image"]
        receipt = json.loads(output.with_suffix(".receipt.json").read_text("utf8"))
        preview = output.with_name(output.stem + "-180.png")
        gate.require(receipt["job"] == gate.digest(cfg_path) and receipt["output"] == gate.digest(output)
                     and receipt["preview"] == gate.digest(preview) and receipt["machine_ok"], "invalid render receipt")
        gate.check(item, base_dir)
        gate.require(receipt["scene"] == gate.digest(base_dir / item["scene_image"]), "changed scene")
        votes = json.loads(args.reviews.read_text("utf-8-sig"))
        status = gate.review(item, preview, votes)
        if status["status"] != "pending":
            saved = design_feedback.record(item, base_dir, receipt["preview"], status)
            gate.require(saved["record"]["review"] == status, "conflicting review for this preview")
        ok = status["status"] == "passed"
        print(json.dumps({"ok": ok, "semantic_180": status, "business_acceptance": "unverified"}, ensure_ascii=False))
        return 0 if ok else 1
    if not args.legacy_preview:
        plans = [compose_item(i, base_dir, planning=True) for i in items]
        if args.preflight_only:
            print(json.dumps({"ok": True, "plans": plans}, ensure_ascii=False, indent=2))
            return 0
        protected = {cfg_path}
        writes = set()
        for i in items:
            protected.update((base_dir / src["path"]).resolve() for src in i["design_requirements"]["product_sources"])
            protected.add((base_dir / i["scene_image"]).resolve())
            dest = (base_dir / i["output_image"]).resolve()
            for path in (dest, dest.with_suffix(".receipt.json"), *(dest.with_name(f"{dest.stem}-{n}.png") for n in (180, 375))):
                gate.require(path not in writes, "duplicate output")
                writes.add(path)
        gate.require(not protected.intersection(writes), "output overwrites input")
    results = [compose_item(item, base_dir, args.min_contrast, legacy=args.legacy_preview) for item in items]
    if not args.legacy_preview:
        for result in results:
            dest = Path(result["output_image"])
            receipt = {"scene": result["scene_sha256"], "job": gate.digest(cfg_path), "output": gate.digest(dest), "preview": result["previews"][0]["sha256"],
                       "machine_ok": result["contrast_passed"] and result["visual_passed"]}
            dest.with_suffix(".receipt.json").write_text(json.dumps(receipt), encoding="utf8")

    if args.compare_out:
        compare_entries: list[tuple[str, Path, Path]] = []
        for item, res in zip(items, results):
            if item.get("reference_image"):
                rp = Path(item["reference_image"])
                if not rp.is_absolute():
                    rp = base_dir / rp
                compare_entries.append((res["id"], rp, Path(res["output_image"])))
        if compare_entries:
            build_compare_sheet(compare_entries, args.compare_out.resolve(), args.compare_title)

    all_ok = all(r["contrast_passed"] and r["visual_passed"] for r in results)
    print(json.dumps({"ok": all_ok, "count": len(results), "results": results}, ensure_ascii=False, indent=2))
    return 0 if (all_ok or (args.legacy_preview and not args.strict)) else 1


if __name__ == "__main__":
    raise SystemExit(main())
