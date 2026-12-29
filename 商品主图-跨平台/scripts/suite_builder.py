#!/usr/bin/env python3
"""Config-driven 4-5 style commercial main-image suite builder with diversity & fact gates."""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Any

import cv2
import numpy as np
from PIL import Image, ImageDraw

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

import pack_restore as pr  # noqa: E402

CANVAS_SIZE = (1000, 1000)

ALLOWED_CONTAINER_STYLES = (
    "heritage_plaque",
    "bright_editorial_bare",
    "grid_spec_header",
    "vertical_magazine",
    "minimal_dark_frame",
)

BANNED_CLAIMS = (
    "低糖",
    "无糖",
    "零糖",
    "0糖",
    "降糖",
    "治疗",
    "功效",
    "治愈",
    "暖胃",
    "养胃",
    "补血",
    "补气",
    "全网最低",
    "限时秒杀",
    "买一送一",
    "包邮",
)

DEFAULT_PALETTES: dict[str, dict[str, Any]] = {
    "heritage_plaque": {
        "plaque_fill": "#5A1022",
        "plaque_outline": "#E8C884",
        "plaque_text": "#FFFDF7",
        "headline": "#FFFDF8",
        "subline": "#FFFFFF",
        "eyebrow": "#FFFDF7",
        "footer": "#FFFDF7",
        "accent": "#E8C884",
        "shadow": "#120502",
    },
    "bright_editorial_bare": {
        "eyebrow": "#6E2030",
        "headline": "#241614",
        "subline": "#4A3834",
        "footer": "#6A5650",
        "accent": "#9E3B4B",
        "shadow": None,
    },
    "grid_spec_header": {
        "eyebrow": "#5A1022",
        "headline": "#241312",
        "subline": "#54423C",
        "accent": "#8A6A42",
        "chip_fill": "#FAF6F0",
        "chip_outline": "#6E4E2E",
        "chip_text": "#3A1518",
        "shadow": None,
    },
    "vertical_magazine": {
        "stamp_fill": "#7A1D2E",
        "stamp_outline": "#E6C98E",
        "stamp_text": "#FFFBF4",
        "headline": "#241614",
        "subline": "#4E3B35",
        "footer": "#624E47",
        "accent": "#B28C55",
        "shadow": None,
    },
    "minimal_dark_frame": {
        "frame": "#D8BA7C",
        "eyebrow": "#E6C98A",
        "headline": "#FBF7EE",
        "subline": "#E6DDD0",
        "footer": "#D8C49E",
        "accent": "#C9A86A",
        "shadow": "#0D0806",
    },
}


def _norm_text(value: str) -> str:
    return re.sub(r"\s+", " ", str(value or "").strip()).lower()


def _resolve_path(raw: str | Path, base_dir: Path) -> Path:
    p = Path(raw)
    return p if p.is_absolute() else (base_dir / p).resolve()


def _load_fonts(brief: dict[str, Any]) -> dict[str, str | None]:
    discovered = pr.resolve_font_paths()
    overrides = brief.get("font_config") or {}
    if isinstance(overrides, dict):
        for k in ("serif_vf", "serif_fallback", "sans_vf", "sans_fallback"):
            if overrides.get(k):
                discovered[k] = str(overrides[k])
    return discovered


def _pick_headline_font(font_paths: dict[str, str | None], font_style: str, size: int):
    fs = str(font_style or "").lower()
    if "sans" in fs:
        return pr.load_font(font_paths["sans_vf"], size, 800, font_paths["sans_fallback"])
    if "minimal" in fs:
        return pr.load_font(font_paths["serif_vf"], size, 600, font_paths["serif_fallback"])
    weight = 700 if "mixed" in fs or "editorial" in fs else 800
    return pr.load_font(font_paths["serif_vf"], size, weight, font_paths["serif_fallback"])


def _compact_text(value: str) -> str:
    return re.sub(r"\s+", "", str(value or "")).lower()


def validate_suite_diversity(styles: list[dict[str, Any]]) -> dict[str, Any]:
    """Validate 4-axis anti-homogeneity diversity rules across a 4-5 style suite."""
    violations: list[str] = []
    n = len(styles)
    if not (4 <= n <= 5):
        violations.append(f"suite must contain 4-5 styles, got {n}")

    seen_ids: set[str] = set()
    copy_angles: set[str] = set()
    copy_fingerprints: dict[tuple[str, str], str] = {}
    typo_pairs: set[tuple[str, str]] = set()
    container_counts: dict[str, int] = {}
    palette_moods: set[str] = set()
    bright_count = 0
    layout_archetypes: set[str] = set()

    for idx, st in enumerate(styles):
        raw_id = str(st.get("id") or "").strip()
        if not raw_id:
            sid = f"style_{idx + 1}"
            violations.append(f"{sid}: missing id")
        else:
            sid = raw_id
            if sid in seen_ids:
                violations.append(f"{sid}: duplicate style id")
            else:
                seen_ids.add(sid)

        angle = _norm_text(st.get("copy_angle") or "")
        if angle:
            copy_angles.add(angle)
        else:
            violations.append(f"{sid}: missing copy_angle")

        copy = st.get("copy") or {}
        hl_merged = _compact_text("".join(str(line or "") for line in (copy.get("headline_lines") or [])))
        sub_norm = _compact_text(copy.get("subline") or "")
        fp = (hl_merged, sub_norm)
        if fp in copy_fingerprints:
            violations.append(f"{sid}: duplicate (headline_lines, subline) with {copy_fingerprints[fp]}")
        else:
            copy_fingerprints[fp] = sid

        cstyle = _norm_text(st.get("container_style") or "")
        fstyle = _norm_text(st.get("font_style") or "")
        if cstyle not in ALLOWED_CONTAINER_STYLES:
            violations.append(f"{sid}: unsupported container_style {cstyle!r}")
        if not fstyle:
            violations.append(f"{sid}: missing font_style")
        if cstyle and fstyle:
            typo_pairs.add((cstyle, fstyle))
        if cstyle:
            container_counts[cstyle] = container_counts.get(cstyle, 0) + 1

        mood = _norm_text(st.get("palette_mood") or "")
        if mood:
            palette_moods.add(mood)
        else:
            violations.append(f"{sid}: missing palette_mood")
        if st.get("is_bright") is True:
            bright_count += 1

        arch = _norm_text(st.get("layout_archetype") or "")
        if arch:
            layout_archetypes.add(arch)
        else:
            violations.append(f"{sid}: missing layout_archetype")

    if len(copy_angles) < 4:
        violations.append(f"axis1 copy_angle requires >=4 unique values, got {len(copy_angles)}")
    if len(typo_pairs) < 3:
        violations.append(f"axis2 typography_system requires >=3 unique (container_style, font_style) pairs, got {len(typo_pairs)}")
    for cstyle, cnt in sorted(container_counts.items()):
        if cnt > 2:
            violations.append(f"axis2 container_style {cstyle!r} used {cnt} times (max 2)")
    if len(palette_moods) < 3:
        violations.append(f"axis3 palette_mood requires >=3 unique values, got {len(palette_moods)}")
    if bright_count < 1:
        violations.append("axis3 requires at least 1 style with is_bright=true")
    if len(layout_archetypes) < 4:
        violations.append(f"axis4 layout_archetype requires >=4 unique values, got {len(layout_archetypes)}")

    return {
        "passed": not violations,
        "counts": {
            "style_count": n,
            "unique_copy_angles": len(copy_angles),
            "unique_typography_systems": len(typo_pairs),
            "container_style_counts": container_counts,
            "unique_palette_moods": len(palette_moods),
            "bright_style_count": bright_count,
            "unique_layout_archetypes": len(layout_archetypes),
        },
        "violations": violations,
    }


def validate_fact_copy(brief: dict[str, Any], styles: list[dict[str, Any]]) -> dict[str, Any]:
    """Reject banned unverified health/marketing claims unless explicitly in brief['verified_claims']."""
    verified = {str(x).strip() for x in (brief.get("verified_claims") or []) if str(x).strip()}
    violations: list[str] = []
    for idx, st in enumerate(styles):
        sid = str(st.get("id") or f"style_{idx + 1}")
        copy = st.get("copy") or {}
        fields: list[tuple[str, str]] = [
            ("eyebrow", str(copy.get("eyebrow") or "")),
            ("subline", str(copy.get("subline") or "")),
            ("footer", str(copy.get("footer") or "")),
        ]
        for li, line in enumerate(copy.get("headline_lines") or []):
            fields.append((f"headline_lines[{li}]", str(line or "")))
        for fname, text in fields:
            compact = _compact_text(text)
            for claim in BANNED_CLAIMS:
                claim_compact = _compact_text(claim)
                if (claim in text or claim_compact in compact) and claim not in verified:
                    violations.append(f"{sid}.{fname}: unverified claim {claim!r} in {text!r}")
    return {"passed": not violations, "violations": violations}


def _build_shadow(palette: dict[str, Any], alpha: int = 195, blur: float = 6.5):
    sh = palette.get("shadow")
    if not sh:
        return None
    return (str(sh), int(alpha), float(blur))


def _aligned_x0(x: int, width: float, align: str) -> int:
    if align == "center":
        return int(x - width / 2)
    if align == "right":
        return int(x - width)
    return int(x)


def _tag_check(check: dict[str, Any], role: str, font_size: int) -> dict[str, Any]:
    check["role"] = role
    check["font_size"] = int(font_size)
    return check


def _box_overlap_area(a: tuple[int, int, int, int] | list[int], b: tuple[int, int, int, int] | list[int]) -> int:
    ox = min(int(a[2]), int(b[2])) - max(int(a[0]), int(b[0]))
    oy = min(int(a[3]), int(b[3])) - max(int(a[1]), int(b[1]))
    return max(0, ox) * max(0, oy)


def render_typography(
    im: Image.Image,
    style: dict[str, Any],
    font_paths: dict[str, str | None],
) -> list[dict[str, Any]]:
    """Render one of the five distinct editorial/commercial container typography systems."""
    cstyle = _norm_text(style["container_style"])
    fstyle = str(style.get("font_style") or "serif_heavy")
    copy = style.get("copy") or {}
    eyebrow = str(copy.get("eyebrow") or "").strip()
    headline_lines = [str(ln).strip() for ln in (copy.get("headline_lines") or []) if str(ln).strip()]
    subline = str(copy.get("subline") or "").strip()
    footer = str(copy.get("footer") or "").strip()

    pal = dict(DEFAULT_PALETTES[cstyle])
    pal.update(style.get("palette") or {})
    anchor = style.get("text_anchor") or {}
    checks: list[dict[str, Any]] = []

    if cstyle == "heritage_plaque":
        x = int(anchor.get("x", 46))
        y = int(anchor.get("y", 36))
        title_size = int(anchor.get("title_size", 84))
        hook_size = int(anchor.get("hook_size", 31))
        eyebrow_size = int(anchor.get("eyebrow_size", 36))
        footer_size = int(anchor.get("footer_size", 28))
        align = str(anchor.get("align", "left"))
        tracking = float(anchor.get("tracking", 3))
        f_eye, l_eye = pr.load_font(font_paths["serif_vf"], eyebrow_size, 700, font_paths["serif_fallback"])
        f_hl, l_hl = _pick_headline_font(font_paths, fstyle, title_size)
        f_sub, l_sub = pr.load_font(font_paths["sans_vf"], hook_size, 700, font_paths["sans_fallback"])
        f_ft, l_ft = pr.load_font(font_paths["sans_vf"], footer_size, 700, font_paths["sans_fallback"])
        sh = _build_shadow(pal, 200, 7.0)

        cur_y = y
        if eyebrow:
            ew, _, _ = pr.measure_tracked(eyebrow, f_eye, 8.0)
            pw = max(168, int(round(ew + 54)))
            ph = max(48, int(round(eyebrow_size * 1.52)))
            px0 = _aligned_x0(x, pw, align)
            checks.append(_tag_check(pr.draw_plaque(
                im, (px0, cur_y, px0 + pw, cur_y + ph), eyebrow, f_eye, l_eye,
                pal["plaque_fill"], pal["plaque_outline"], pal["plaque_text"], tracking=8.0, outline_w=2, radius=0,
            ), "eyebrow", eyebrow_size))
            cur_y += ph + 16
        for ln in headline_lines:
            checks.append(_tag_check(pr.draw_tracked(im, x, cur_y, ln, f_hl, l_hl, pal["headline"], tracking=tracking, align=align, soft_shadow=sh), "headline", title_size))
            cur_y += int(round(title_size * 1.13))
        if subline:
            cur_y += 12
            sw, _, _ = pr.measure_tracked(subline, f_sub, 1.5)
            rw = int(round(sw))
            rx0 = _aligned_x0(x, rw, align)
            pr.draw_editorial_rule(im, (rx0, cur_y), (rx0 + rw, cur_y), pal["accent"], width=2)
            cur_y += 16
            checks.append(_tag_check(pr.draw_tracked(im, x, cur_y, subline, f_sub, l_sub, pal["subline"], tracking=1.5, align=align, soft_shadow=sh), "subline", hook_size))
            cur_y += int(round(hook_size * 1.55))
        if footer:
            cur_y += 14
            fw, _, _ = pr.measure_tracked(footer, f_ft, 2.0)
            pw = max(210, int(round(fw + 48)))
            ph = max(44, int(round(footer_size * 1.72)))
            px0 = _aligned_x0(x, pw, align)
            checks.append(_tag_check(pr.draw_plaque(
                im, (px0, cur_y, px0 + pw, cur_y + ph), footer, f_ft, l_ft,
                pal["plaque_fill"], pal["plaque_outline"], pal["plaque_text"], tracking=2.0, outline_w=2, radius=0,
            ), "footer", footer_size))
        return checks

    if cstyle == "bright_editorial_bare":
        x = int(anchor.get("x", 52))
        y = int(anchor.get("y", 48))
        title_size = int(anchor.get("title_size", 82))
        hook_size = int(anchor.get("hook_size", 29))
        eyebrow_size = int(anchor.get("eyebrow_size", 26))
        footer_size = int(anchor.get("footer_size", 24))
        align = str(anchor.get("align", "left"))
        tracking = float(anchor.get("tracking", 2))
        f_eye, l_eye = pr.load_font(font_paths["sans_vf"], eyebrow_size, 700, font_paths["sans_fallback"])
        f_hl, l_hl = _pick_headline_font(font_paths, fstyle, title_size)
        f_sub, l_sub = pr.load_font(font_paths["sans_vf"], hook_size, 500, font_paths["sans_fallback"])
        f_ft, l_ft = pr.load_font(font_paths["sans_vf"], footer_size, 600, font_paths["sans_fallback"])
        sh = _build_shadow(pal, 110, 4.0)

        cur_y = y
        if eyebrow:
            bar_h = max(24, int(round(eyebrow_size * 1.05)))
            if align == "center":
                ew, _, _ = pr.measure_tracked(eyebrow, f_eye, 4.0)
                bar_x = int(x - ew / 2 - 16)
                tx = x
            elif align == "right":
                bar_x = x - 4
                tx = x - 16
            else:
                bar_x = x
                tx = x + 16
            ImageDraw.Draw(im).rectangle((bar_x, cur_y + 2, bar_x + 4, cur_y + 2 + bar_h), fill=pr.parse_rgb(pal["accent"]))
            checks.append(_tag_check(pr.draw_tracked(im, tx, cur_y, eyebrow, f_eye, l_eye, pal["eyebrow"], tracking=4.0, align=align, soft_shadow=sh), "eyebrow", eyebrow_size))
            cur_y += int(round(eyebrow_size * 1.65))
        for ln in headline_lines:
            checks.append(_tag_check(pr.draw_tracked(im, x, cur_y, ln, f_hl, l_hl, pal["headline"], tracking=tracking, align=align, soft_shadow=sh), "headline", title_size))
            cur_y += int(round(title_size * 1.16))
        if subline:
            cur_y += 12
            checks.append(_tag_check(pr.draw_tracked(im, x, cur_y, subline, f_sub, l_sub, pal["subline"], tracking=1.0, align=align, soft_shadow=sh), "subline", hook_size))
            cur_y += int(round(hook_size * 1.65))
        if footer:
            cur_y += 12
            checks.append(_tag_check(pr.draw_tracked(im, x, cur_y, footer, f_ft, l_ft, pal["footer"], tracking=2.0, align=align, soft_shadow=sh), "footer", footer_size))
        return checks

    if cstyle == "grid_spec_header":
        x = int(anchor.get("x", 500))
        y = int(anchor.get("y", 28))
        title_size = int(anchor.get("title_size", 74))
        hook_size = int(anchor.get("hook_size", 27))
        eyebrow_size = int(anchor.get("eyebrow_size", 24))
        footer_size = int(anchor.get("footer_size", 26))
        align = str(anchor.get("align", "center"))
        tracking = float(anchor.get("tracking", 2))
        f_eye, l_eye = pr.load_font(font_paths["sans_vf"], eyebrow_size, 700, font_paths["sans_fallback"])
        f_hl, l_hl = _pick_headline_font(font_paths, fstyle, title_size)
        f_sub, l_sub = pr.load_font(font_paths["sans_vf"], hook_size, 500, font_paths["sans_fallback"])
        f_ft, l_ft = pr.load_font(font_paths["sans_vf"], footer_size, 700, font_paths["sans_fallback"])
        sh = _build_shadow(pal, 90, 4.0)

        cur_y = y
        if eyebrow:
            ew, _, _ = pr.measure_tracked(eyebrow, f_eye, 6.0)
            rule_w = max(240, int(round(ew + 90)))
            rx0 = _aligned_x0(x, rule_w, align)
            pr.draw_editorial_rule(im, (rx0, cur_y), (rx0 + rule_w, cur_y), pal["accent"], width=1)
            cur_y += 8
            checks.append(_tag_check(pr.draw_tracked(im, x, cur_y, eyebrow, f_eye, l_eye, pal["eyebrow"], tracking=6.0, align=align, soft_shadow=sh), "eyebrow", eyebrow_size))
            cur_y += int(round(eyebrow_size * 1.38))
            pr.draw_editorial_rule(im, (rx0, cur_y), (rx0 + rule_w, cur_y), pal["accent"], width=1)
            cur_y += 14
        for ln in headline_lines:
            checks.append(_tag_check(pr.draw_tracked(im, x, cur_y, ln, f_hl, l_hl, pal["headline"], tracking=tracking, align=align, soft_shadow=sh), "headline", title_size))
            cur_y += int(round(title_size * 1.15))
        if subline:
            cur_y += 8
            checks.append(_tag_check(pr.draw_tracked(im, x, cur_y, subline, f_sub, l_sub, pal["subline"], tracking=2.0, align=align, soft_shadow=sh), "subline", hook_size))
        if footer:
            fw, _, _ = pr.measure_tracked(footer, f_ft, 2.5)
            pw = max(240, int(round(fw + 56)))
            ph = max(48, int(round(footer_size * 1.85)))
            default_chip_x0 = _aligned_x0(x, pw, align) if align != "center" else 500 - pw // 2
            chip_x0 = int(anchor.get("footer_x", default_chip_x0))
            chip_y0 = int(anchor.get("footer_y", 914))
            checks.append(_tag_check(pr.draw_plaque(
                im, (chip_x0, chip_y0, chip_x0 + pw, chip_y0 + ph), footer, f_ft, l_ft,
                pal["chip_fill"], pal["chip_outline"], pal["chip_text"], tracking=2.5, outline_w=2, radius=6,
            ), "footer", footer_size))
        return checks

    if cstyle == "vertical_magazine":
        x = int(anchor.get("x", 48))
        y = int(anchor.get("y", 42))
        title_size = int(anchor.get("title_size", 78))
        hook_size = int(anchor.get("hook_size", 28))
        eyebrow_size = int(anchor.get("eyebrow_size", 22))
        footer_size = int(anchor.get("footer_size", 24))
        align = str(anchor.get("align", "left"))
        tracking = float(anchor.get("tracking", 2))
        f_eye, l_eye = pr.load_font(font_paths["serif_vf"], eyebrow_size, 700, font_paths["serif_fallback"])
        f_hl, l_hl = _pick_headline_font(font_paths, fstyle, title_size)
        f_sub, l_sub = pr.load_font(font_paths["sans_vf"], hook_size, 500, font_paths["sans_fallback"])
        f_ft, l_ft = pr.load_font(font_paths["sans_vf"], footer_size, 600, font_paths["sans_fallback"])
        sh = _build_shadow(pal, 140, 5.0)

        cur_y = y
        if eyebrow:
            sz = max(72, int(round(eyebrow_size * 3.4)))
            if len(eyebrow) <= 4:
                sw = sz
                sh_box = sz
            else:
                sw = int(round(pr.measure_tracked(eyebrow, f_eye, 2.0)[0] + eyebrow_size * 1.5))
                sh_box = max(52, int(round(eyebrow_size * 2.2)))
            sx0 = _aligned_x0(x, sw, align)
            checks.append(_tag_check(pr.draw_stamp_badge(
                im, (sx0, cur_y, sx0 + sw, cur_y + sh_box), eyebrow, f_eye, l_eye,
                pal["stamp_fill"], pal["stamp_outline"], pal["stamp_text"], radius=6, outline_w=2,
            ), "eyebrow", eyebrow_size))
            cur_y += sh_box + 20
        for ln in headline_lines:
            checks.append(_tag_check(pr.draw_tracked(im, x, cur_y, ln, f_hl, l_hl, pal["headline"], tracking=tracking, align=align, soft_shadow=sh), "headline", title_size))
            cur_y += int(round(title_size * 1.15))
        if subline:
            cur_y += 12
            checks.append(_tag_check(pr.draw_tracked(im, x, cur_y, subline, f_sub, l_sub, pal["subline"], tracking=1.0, align=align, soft_shadow=sh), "subline", hook_size))
            cur_y += int(round(hook_size * 1.6))
        if footer:
            cur_y += 10
            fw, _, _ = pr.measure_tracked(footer, f_ft, 2.0)
            rw = max(120, int(round(fw)))
            rx0 = _aligned_x0(x, rw, align)
            pr.draw_editorial_rule(im, (rx0, cur_y), (rx0 + rw, cur_y), pal["accent"], width=2)
            cur_y += 14
            checks.append(_tag_check(pr.draw_tracked(im, x, cur_y, footer, f_ft, l_ft, pal["footer"], tracking=2.0, align=align, soft_shadow=sh), "footer", footer_size))
        return checks

    if cstyle == "minimal_dark_frame":
        inset = int(anchor.get("frame_inset", 22))
        ImageDraw.Draw(im).rectangle(
            (inset, inset, im.width - inset, im.height - inset),
            outline=pr.parse_rgb(pal["frame"]),
            width=2,
        )
        x = int(anchor.get("x", 54))
        y = int(anchor.get("y", 58))
        title_size = int(anchor.get("title_size", 76))
        hook_size = int(anchor.get("hook_size", 27))
        eyebrow_size = int(anchor.get("eyebrow_size", 24))
        footer_size = int(anchor.get("footer_size", 24))
        align = str(anchor.get("align", "left"))
        tracking = float(anchor.get("tracking", 4))
        f_eye, l_eye = pr.load_font(font_paths["serif_vf"], eyebrow_size, 500, font_paths["serif_fallback"])
        f_hl, l_hl = _pick_headline_font(font_paths, fstyle, title_size)
        f_sub, l_sub = pr.load_font(font_paths["sans_vf"], hook_size, 500, font_paths["sans_fallback"])
        f_ft, l_ft = pr.load_font(font_paths["sans_vf"], footer_size, 500, font_paths["sans_fallback"])
        sh = _build_shadow(pal, 175, 6.0)

        cur_y = y
        if eyebrow:
            checks.append(_tag_check(pr.draw_tracked(im, x, cur_y, eyebrow, f_eye, l_eye, pal["eyebrow"], tracking=6.0, align=align, soft_shadow=sh), "eyebrow", eyebrow_size))
            cur_y += int(round(eyebrow_size * 1.8))
        for ln in headline_lines:
            checks.append(_tag_check(pr.draw_tracked(im, x, cur_y, ln, f_hl, l_hl, pal["headline"], tracking=tracking, align=align, soft_shadow=sh), "headline", title_size))
            cur_y += int(round(title_size * 1.18))
        if subline:
            cur_y += 14
            sw, _, _ = pr.measure_tracked(subline, f_sub, 1.5)
            rw = max(100, int(round(sw)))
            rx0 = _aligned_x0(x, rw, align)
            pr.draw_editorial_rule(im, (rx0, cur_y), (rx0 + rw, cur_y), pal["accent"], width=1)
            cur_y += 18
            checks.append(_tag_check(pr.draw_tracked(im, x, cur_y, subline, f_sub, l_sub, pal["subline"], tracking=1.5, align=align, soft_shadow=sh), "subline", hook_size))
            cur_y += int(round(hook_size * 1.65))
        if footer:
            cur_y += 10
            checks.append(_tag_check(pr.draw_tracked(im, x, cur_y, footer, f_ft, l_ft, pal["footer"], tracking=3.0, align=align, soft_shadow=sh), "footer", footer_size))
        return checks

    raise ValueError(f"Unsupported container_style: {cstyle!r}")


def _maybe_apply_scrim(im: Image.Image, style: dict[str, Any]) -> None:
    scrim = style.get("scrim")
    if not scrim or (isinstance(scrim, dict) and scrim.get("enabled") is False):
        return
    items = scrim if isinstance(scrim, list) else [scrim]
    for cfg in items:
        if not isinstance(cfg, dict) or cfg.get("enabled") is False:
            continue
        box = cfg.get("box", [0, 0, im.width, im.height // 2])
        direction = str(cfg.get("direction", "top_left"))
        max_alpha = int(cfg.get("max_alpha", 140))
        color = pr.parse_rgb(cfg.get("color", (22, 11, 7)))
        pr.apply_gradient_scrim(im, box, direction=direction, max_alpha=max_alpha, color=color)


def _build_scene_restore(
    style: dict[str, Any],
    base_dir: Path,
    bag_bgr: np.ndarray,
    bag_alpha: np.ndarray,
    sachet_bgr: np.ndarray | None,
    sachet_alpha: np.ndarray | None,
) -> tuple[Image.Image, list[dict[str, Any]]]:
    scene_path = _resolve_path(style["scene_path"], base_dir)
    scene_bgr = pr.imread_u(scene_path)
    working_bgr = scene_bgr.copy()
    shape_hw = scene_bgr.shape[:2]
    alignment_stats: list[dict[str, Any]] = []

    for idx, op in enumerate(style.get("restore_ops") or []):
        kind = str(op.get("kind", "bag"))
        method = str(op.get("method", "sift"))
        label = str(op.get("label") or f"{kind}_{idx + 1}")
        if kind == "sachet":
            if sachet_bgr is None or sachet_alpha is None:
                raise ValueError(f"{style.get('id')}: restore_op {label} requires brief['sachet_path']")
            prod_bgr, prod_a = sachet_bgr, sachet_alpha
        else:
            prod_bgr, prod_a = bag_bgr, bag_alpha

        keepout = None
        ko_cfg = op.get("keepout")
        if isinstance(ko_cfg, dict):
            keepout = pr.make_keepout_mask(
                shape_hw,
                ellipses=ko_cfg.get("ellipses"),
                polygons=ko_cfg.get("polygons"),
                rects=ko_cfg.get("rects"),
            )

        common = dict(
            label=label,
            left_trim_ratio=float(op.get("left_trim_ratio", 0.0)),
            right_trim_ratio=float(op.get("right_trim_ratio", 0.0)),
            top_trim_ratio=float(op.get("top_trim_ratio", 0.0)),
            bot_trim_ratio=float(op.get("bot_trim_ratio", 0.0)),
            shading_sigma=float(op.get("shading_sigma", 30.0 if kind == "sachet" else 42.0)),
            shading_strength=float(op.get("shading_strength", 0.78 if kind == "sachet" else 0.76)),
            feather_px=float(op.get("feather_px", 1.5 if kind == "sachet" else 2.5)),
            inset_px=int(op.get("inset_px", 2)),
            keepout_mask=keepout,
        )
        if method == "quad":
            working_bgr, st = pr.restore_quad(scene_bgr, prod_bgr, prod_a, op["dst_quad"], compose_onto=working_bgr, **common)
        elif method == "sift":
            working_bgr, st = pr.align_and_restore(
                scene_bgr,
                prod_bgr,
                prod_a,
                op["roi"],
                clip_quad=op.get("clip_quad"),
                ratio_thresh=float(op.get("ratio_thresh", 0.75)),
                ransac_thresh=float(op.get("ransac_thresh", 2.8)),
                compose_onto=working_bgr,
                **common,
            )
        else:
            raise ValueError(f"{style.get('id')}: unsupported restore method {method!r}")
        alignment_stats.append(st)

    rgb = cv2.cvtColor(working_bgr, cv2.COLOR_BGR2RGB)
    im = Image.fromarray(rgb, "RGB").convert("RGBA").resize(CANVAS_SIZE, Image.Resampling.LANCZOS)
    return im, alignment_stats


def _build_studio_array(
    style: dict[str, Any],
    bag_path: Path,
    sachet_path: Path | None,
) -> tuple[Image.Image, dict[str, Any]]:
    sid = str(style.get("id") or "studio_array")
    if sachet_path is None or not sachet_path.is_file():
        raise ValueError(f"{sid}: studio_array mode requires a valid brief['sachet_path']")

    bd = style.get("backdrop") or {}
    im = pr.make_cyclorama_backdrop(
        CANVAS_SIZE,
        top_rgb=pr.parse_rgb(bd.get("top_rgb", (245, 240, 232))),
        horizon_rgb=pr.parse_rgb(bd.get("horizon_rgb", (236, 228, 217))),
        floor_rgb=pr.parse_rgb(bd.get("floor_rgb", (223, 212, 198))),
        horizon_y_ratio=float(bd.get("horizon_y_ratio", 0.50)),
        light_center=tuple(bd.get("light_center", (0.35, 0.25))),
        light_boost=float(bd.get("light_boost", 22.0)),
    )

    bag_cfg = style.get("bag") or {}
    bag_im = pr.harmonize_pack(
        pr.cutout_rgba_clean(bag_path, int(bag_cfg.get("height", 520)), angle=float(bag_cfg.get("angle", 0.0))),
        brightness=float(bag_cfg.get("brightness", 0.96)),
        sat=float(bag_cfg.get("sat", 0.96)),
        warm_r=float(bag_cfg.get("warm_r", 1.0)),
        cool_b=float(bag_cfg.get("cool_b", 1.0)),
    )
    bag_shadow = pr.parse_rgb(bag_cfg.get("shadow_rgb", (42, 28, 22)))
    bag_box = pr.paste_with_grounding_shadow(
        im,
        bag_im,
        int(bag_cfg.get("x", 600)),
        int(bag_cfg.get("y", 270)),
        shadow_rgb=bag_shadow,
        cast_dx=int(bag_cfg.get("cast_dx", 32)),
        cast_dy=int(bag_cfg.get("cast_dy", -12)),
        cast_op=int(bag_cfg.get("cast_op", 58)),
        contact_op=int(bag_cfg.get("contact_op", 160)),
        standing=bool(bag_cfg.get("standing", True)),
    )

    arr = style.get("array") or {}
    rows = [int(c) for c in (arr.get("rows") or [])]
    if any(c <= 0 for c in rows):
        raise ValueError(f"{sid}: array rows must contain only positive integers, got {rows!r}")
    exact_count = int(arr.get("exact_count", sum(rows)))
    if not rows or exact_count != sum(rows):
        raise ValueError(f"{sid}: array exact_count ({exact_count}) != sum(rows) ({sum(rows)})")

    heights = [int(v) for v in (arr.get("sachet_heights") or [220] * len(rows))]
    row_ys = [int(v) for v in (arr.get("row_ys") or [465 + r * 175 for r in range(len(rows))])]
    row_xs = [int(v) for v in (arr.get("row_xs") or [48 + r * 28 for r in range(len(rows))])]
    col_step_x = int(arr.get("col_step_x", 96))
    max_tilt = float(arr.get("max_tilt_deg", 2.0))
    arch_px = float(arr.get("arch_px", 6.0))
    s_bright = float(arr.get("brightness", 0.96))
    s_sat = float(arr.get("sat", 0.96))
    cast_dx = int(arr.get("shadow_cast_dx", 8))
    cast_dy = int(arr.get("shadow_cast_dy", 10))
    shadow_op = int(arr.get("shadow_op", 55))
    contact_op = int(arr.get("contact_op", 130))
    shadow_rgb = pr.parse_rgb(arr.get("shadow_rgb", (38, 24, 18)))

    placed_boxes: list[list[int]] = []
    row_y_spans: list[tuple[int, int]] = []
    center_steps: list[float] = []
    bbox_gaps: list[float] = []

    for r_idx, count in enumerate(rows):
        rh = heights[min(r_idx, len(heights) - 1)]
        ry = row_ys[min(r_idx, len(row_ys) - 1)]
        rx0 = row_xs[min(r_idx, len(row_xs) - 1)]
        base_s = pr.harmonize_pack(
            pr.cutout_rgba_clean(sachet_path, rh, angle=0.0),
            brightness=s_bright,
            sat=s_sat,
        )
        mid = (count - 1) / 2.0
        row_boxes: list[tuple[int, int, int, int]] = []
        for c_idx in range(count):
            norm_pos = (mid - c_idx) / mid if mid > 0 else 0.0
            ang = norm_pos * max_tilt
            s_im = base_s.rotate(ang, resample=Image.Resampling.BICUBIC, expand=True) if ang else base_s
            sx = int(round(rx0 + c_idx * col_step_x))
            sy = int(round(ry + abs(c_idx - mid) * (arch_px / max(mid, 1.0))))
            box = pr.paste_with_grounding_shadow(
                im,
                s_im,
                sx,
                sy,
                shadow_rgb=shadow_rgb,
                cast_dx=cast_dx,
                cast_dy=cast_dy,
                cast_op=shadow_op,
                contact_op=contact_op,
                standing=False,
            )
            row_boxes.append(box)
            placed_boxes.append(list(box))
        row_y_spans.append((min(b[1] for b in row_boxes), max(b[3] for b in row_boxes)))
        for b1, b2 in zip(row_boxes, row_boxes[1:]):
            c1 = (b1[0] + b1[2]) / 2.0
            c2 = (b2[0] + b2[2]) / 2.0
            center_steps.append(round(c2 - c1, 2))
            bbox_gaps.append(round(float(b2[0] - b1[2]), 2))

    if len(placed_boxes) != exact_count:
        raise ValueError(f"{sid}: placed sachet count ({len(placed_boxes)}) != exact_count ({exact_count})")

    row_vertical_gaps = [
        round(float(next_min_y - prev_max_y), 2)
        for (_, prev_max_y), (next_min_y, _) in zip(row_y_spans, row_y_spans[1:])
    ]
    bag_overlap_count = sum(1 for b in placed_boxes if _box_overlap_area(b, bag_box) > 0)
    forbid_bag_overlap = bool(arr.get("forbid_bag_overlap", True))

    min_center_step = min(center_steps) if center_steps else float(col_step_x)
    min_bbox_gap: float | None = min(bbox_gaps) if bbox_gaps else None
    min_req_gap = arr.get("min_gap_px")
    gap_ok = True if (min_req_gap is None or min_bbox_gap is None) else (min_bbox_gap >= float(min_req_gap))
    bag_ok = not (forbid_bag_overlap and bag_overlap_count > 0)
    spacing_passed = bool(gap_ok and bag_ok)

    meta = {
        "sachet_count": len(placed_boxes),
        "expected_count": exact_count,
        "bag_box": list(bag_box),
        "spacing": {
            "center_steps_px": center_steps,
            "bbox_gaps_px": bbox_gaps,
            "row_vertical_gaps_px": row_vertical_gaps,
            "bag_overlap_count": bag_overlap_count,
            "forbid_bag_overlap": forbid_bag_overlap,
            "min_center_step_px": round(min_center_step, 2),
            "min_bbox_gap_px": None if min_bbox_gap is None else round(min_bbox_gap, 2),
            "min_center_step_180": round(min_center_step * 0.18, 2),
            "min_gap_px_required": None if min_req_gap is None else float(min_req_gap),
            "passed": spacing_passed,
        },
    }
    return im, meta


def build_suite_board(
    brief: dict[str, Any],
    style_records: list[dict[str, Any]],
    out_dir: Path,
    font_paths: dict[str, str | None],
) -> Path:
    """Build 3x2 suite_board.png: slots 1-5 are 375px previews, slot 6 shows ALL 180px thumbnails S1..S5."""
    W, H = 1190, 990
    board = Image.new("RGB", (W, H), "#F4EFE7")
    dr = ImageDraw.Draw(board)
    f_h, _ = pr.load_font(font_paths["serif_vf"], 26, 800, font_paths["serif_fallback"])
    f_t, _ = pr.load_font(font_paths["sans_vf"], 17, 700, font_paths["sans_fallback"])
    f_s, _ = pr.load_font(font_paths["sans_vf"], 12, 500, font_paths["sans_fallback"])
    f_b, _ = pr.load_font(font_paths["sans_vf"], 12, 700, font_paths["sans_fallback"])

    title_text = f"{brief.get('brand', '')} {brief.get('product_name', '')} · {len(style_records)} 风格主图矩阵".strip()
    dr.text((W // 2, 34), title_text, font=f_h, fill="#2A1210", anchor="mm")

    for idx, rec in enumerate(style_records[:5]):
        col, row = idx % 3, idx // 3
        x = 20 + col * 390
        y = 72 + row * 452
        p375 = out_dir / rec["outputs"]["preview_375"]
        with Image.open(p375) as opened_375:
            im375 = opened_375.convert("RGB").resize((375, 375), Image.Resampling.LANCZOS)
        board.paste(im375, (x, y))
        dr.text((x + 187, y + 392), f"S{idx + 1} · {rec['title']}", font=f_t, fill="#4A0E1F", anchor="mm")
        tags = f"{rec['copy_angle']} | {rec['container_style']} | {rec['palette_mood']} | {rec['layout_archetype']}"
        if len(tags) > 54:
            tags = tags[:53] + "…"
        dr.text((x + 187, y + 416), tags, font=f_s, fill="#5B4B44", anchor="mm")

    # Slot 6: ALL 5 (or 4) 180px thumbnails cleanly labeled S1..S{count} with zero overlap
    count = len(style_records[:5])
    sx, sy = 20 + 2 * 390, 72 + 1 * 452
    dr.rectangle((sx, sy, sx + 375, sy + 375), fill="#EAE2D6", outline="#CBBBA4", width=2)
    slot6_title = f"180px 缩略图对照 (S1–S{count})"
    dr.text((sx + 187, sy + 20), slot6_title, font=f_t, fill="#3D1A18", anchor="mm")

    if count <= 4:
        thumbs = [(130, 130, 45 if (i % 2 == 0) else 200, 44 if (i < 2) else 204) for i in range(count)]
    else:
        thumbs = [
            (108, 108, 15, 48),
            (108, 108, 133, 48),
            (108, 108, 251, 48),
            (136, 136, 40, 198),
            (136, 136, 198, 198),
        ]
    for j, rec in enumerate(style_records[:5]):
        tw, th, ox, oy = thumbs[j]
        p180 = out_dir / rec["outputs"]["preview_180"]
        with Image.open(p180) as opened_180:
            tile = opened_180.convert("RGB").resize((tw, th), Image.Resampling.LANCZOS)
        board.paste(tile, (sx + ox, sy + oy))
        dr.rectangle((sx + ox, sy + oy, sx + ox + 30, sy + oy + 19), fill="#5A1022")
        dr.text((sx + ox + 15, sy + oy + 10), f"S{j + 1}", font=f_b, fill="#FFFDF7", anchor="mm")
        dr.text((sx + ox + tw // 2, sy + oy + th + 12), f"S{j + 1}", font=f_s, fill="#4A3832", anchor="mm")

    dr.text((sx + 187, sy + 392), "全矩阵 180px 同屏辨识", font=f_t, fill="#4A0E1F", anchor="mm")
    dr.text((sx + 187, sy + 416), "（离线渲染预览，非真实业务验收）", font=f_s, fill="#5B4B44", anchor="mm")

    board_path = out_dir / "suite_board.png"
    board.save(board_path)
    return board_path


def run_suite(brief_path: Path, out_dir: Path, strict_diversity: bool = True) -> dict[str, Any]:
    """Load brief JSON, run gates, render all styles, save board and suite_report.json."""
    brief_path = brief_path.resolve()
    base_dir = brief_path.parent
    out_dir = out_dir.resolve()
    out_dir.mkdir(parents=True, exist_ok=True)

    brief = json.loads(brief_path.read_text(encoding="utf-8-sig"))
    styles = list(brief.get("styles") or [])
    diversity = validate_suite_diversity(styles)
    fact_check = validate_fact_copy(brief, styles)

    report: dict[str, Any] = {
        "product_name": brief.get("product_name", ""),
        "brand": brief.get("brand", ""),
        "spec_text": brief.get("spec_text", ""),
        "diversity": diversity,
        "fact_check": fact_check,
        "styles": [],
        "board": None,
        "strict_diversity": bool(strict_diversity),
        "spacing_passed": True,
        "business_acceptance": "unverified",
        "ok": False,
    }

    report_path = out_dir / "suite_report.json"
    gates_ok = fact_check["passed"] and (diversity["passed"] or not strict_diversity)
    if not gates_ok:
        report_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
        return report

    font_paths = _load_fonts(brief)
    bag_path = _resolve_path(brief["bag_path"], base_dir)
    sachet_raw = brief.get("sachet_path")
    sachet_path = _resolve_path(sachet_raw, base_dir) if sachet_raw else None

    needs_cv = any(str(st.get("mode", "scene_restore")) == "scene_restore" for st in styles)
    bag_bgr = bag_alpha = sachet_bgr = sachet_alpha = None
    if needs_cv:
        bag_bgr = pr.imread_u(bag_path)
        bag_alpha = pr.white_bg_mask(bag_bgr)
        if sachet_path is not None:
            sachet_bgr = pr.imread_u(sachet_path)
            sachet_alpha = pr.white_bg_mask(sachet_bgr)

    style_records: list[dict[str, Any]] = []
    spacing_all_ok = True
    for st in styles:
        sid = str(st["id"])
        mode = str(st.get("mode", "scene_restore"))
        alignment: list[dict[str, Any]] = []
        extra_meta: dict[str, Any] = {}

        if mode == "scene_restore":
            im, alignment = _build_scene_restore(st, base_dir, bag_bgr, bag_alpha, sachet_bgr, sachet_alpha)
        elif mode == "studio_array":
            im, extra_meta = _build_studio_array(st, bag_path, sachet_path)
            if not extra_meta["spacing"]["passed"]:
                spacing_all_ok = False
        else:
            raise ValueError(f"{sid}: unsupported mode {mode!r}")

        _maybe_apply_scrim(im, st)
        checks = render_typography(im, st, font_paths)
        min_contrast = min((c["contrast"] for c in checks), default=0.0)
        font_sizes = [int(c["font_size"]) for c in checks if "font_size" in c]
        leg_warnings: list[str] = []
        if any(int(c["font_size"]) < 28 for c in checks if c.get("role") != "headline" and "font_size" in c):
            leg_warnings.append("font_too_small_for_180")
        if any(float(c["contrast"]) < 4.5 for c in checks):
            leg_warnings.append("contrast_below_aa")
        legibility_180 = {
            "min_font_size": min(font_sizes) if font_sizes else None,
            "min_contrast": min_contrast,
            "warnings": leg_warnings,
        }

        rgb = im.convert("RGB")
        p_final = out_dir / f"{sid}_final.png"
        p_375 = out_dir / f"{sid}_375.png"
        p_180 = out_dir / f"{sid}_180.png"
        rgb.save(p_final)
        rgb.resize((375, 375), Image.Resampling.LANCZOS).save(p_375)
        rgb.resize((180, 180), Image.Resampling.LANCZOS).save(p_180)

        rec: dict[str, Any] = {
            "id": sid,
            "title": str(st.get("title", sid)),
            "subtitle": str(st.get("subtitle", "")),
            "copy_angle": str(st.get("copy_angle", "")),
            "container_style": str(st.get("container_style", "")),
            "font_style": str(st.get("font_style", "")),
            "palette_mood": str(st.get("palette_mood", "")),
            "is_bright": bool(st.get("is_bright", False)),
            "layout_archetype": str(st.get("layout_archetype", "")),
            "mode": mode,
            "outputs": {
                "final": p_final.name,
                "preview_375": p_375.name,
                "preview_180": p_180.name,
            },
            "alignment": alignment,
            "checks": checks,
            "min_contrast": min_contrast,
            "legibility_180": legibility_180,
            "business_acceptance": "unverified",
        }
        rec.update(extra_meta)
        style_records.append(rec)

    board_path = build_suite_board(brief, style_records, out_dir, font_paths)
    report["styles"] = style_records
    report["board"] = board_path.name
    report["spacing_passed"] = spacing_all_ok
    report["ok"] = bool(gates_ok and spacing_all_ok)
    report_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    return report


def main(argv: list[str] | None = None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    if hasattr(sys.stderr, "reconfigure"):
        sys.stderr.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--brief", type=Path, required=True, help="Path to suite brief JSON.")
    parser.add_argument("--out-dir", type=Path, required=True, help="Output directory for renders and report.")
    parser.add_argument("--strict-diversity", dest="strict_diversity", action="store_true", default=True)
    parser.add_argument("--no-strict-diversity", dest="strict_diversity", action="store_false")
    args = parser.parse_args(argv)
    try:
        report = run_suite(args.brief, args.out_dir, strict_diversity=args.strict_diversity)
    except (OSError, ValueError, KeyError, TypeError, cv2.error, IndexError) as exc:
        err_report = {"ok": False, "error": str(exc), "business_acceptance": "unverified"}
        args.out_dir.mkdir(parents=True, exist_ok=True)
        (args.out_dir / "suite_report.json").write_text(json.dumps(err_report, ensure_ascii=False, indent=2), encoding="utf-8")
        print(json.dumps(err_report, ensure_ascii=False), file=sys.stderr)
        return 1
    print(json.dumps({"ok": report["ok"], "board": report["board"], "diversity_passed": report["diversity"]["passed"], "fact_passed": report["fact_check"]["passed"], "spacing_passed": report["spacing_passed"]}, ensure_ascii=False))
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
