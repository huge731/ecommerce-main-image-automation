#!/usr/bin/env python3
"""Parse .xlsx e-commerce main-image work orders and run preflight QA checks.

Zero third-party dependencies (standard library only). Reads:
- Sheet cells (sharedStrings, inlineStr, numeric/string values, DISPIMG formulas)
- Merged cells (used to group nearby shapes/text into logical brief blocks)
- Drawing shapes / textboxes (xl/drawings/drawing*.xml)
- Comments (xl/comments*.xml)
- WPS cell images metadata (xl/cellimages.xml)
- Embedded files (xl/embeddings/*) and media inventory (xl/media/*)

Placeholder / internal-term rules aligned in spirit with MIT-licensed
check_copy_text.py (OpenClaw Community derived ruleset).
"""

from __future__ import annotations

import argparse
import json
import posixpath
import re
import statistics
import sys
import xml.etree.ElementTree as ET
import zipfile
from collections import defaultdict
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

MAIN_NS = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
REL_NS = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
PKG_REL_NS = "http://schemas.openxmlformats.org/package/2006/relationships"
XDR_NS = "http://schemas.openxmlformats.org/drawingml/2006/spreadsheetDrawing"
A_NS = "http://schemas.openxmlformats.org/drawingml/2006/main"

NS = {"m": MAIN_NS, "r": REL_NS, "pr": PKG_REL_NS, "xdr": XDR_NS, "a": A_NS}

# --- Lexical rule tables (generic, brand-agnostic) ---

ERROR_PATTERNS: list[tuple[str, str, str]] = [
    (
        "price_placeholder",
        r"[￥¥]\s*\d*\s*[?？]{1,}|[￥¥]\s*[xX]{1,}|(?<![A-Za-z])XX\s*元",
        "价格未定稿占位符",
    ),
    (
        "hard_placeholder",
        r"待(?:补证?|确认|定|核实?|核验|提供|填写|填入)|(?<![A-Za-z])(?i:TODO|TBD|FIXME)(?![A-Za-z])|【\s*】|\[\s*\]|_{2,}|\?{3,}|？{3,}",
        "待定/空占位符",
    ),
    (
        "symbol_typo",
        r"\+\s*\*|\*\s*\+",
        "数量符号异常（疑似漏填或误写）",
    ),
    (
        "known_typo",
        r"零方式脂肪(?:酸)?|无添加庶糖|0庶糖|零庶糖|浓香扑拜",
        "疑似错别字",
    ),
]

INTERNAL_TERM_RE = re.compile(
    r"LOCKED|EVIDENCE|CANDIDATE|DES-0\d|GER-0\d|C-0[1-5]|欲望算子|硬锚点|反向锚点"
)

REVIEW_NOTE_RE = re.compile(
    r"请复核|文案重复|备选\s*[:：]|有点丑|需要优化|需要确认|暂时先|待复核"
)

COMPLIANCE_HINT_RE = re.compile(
    r"国家队|体育总局|备战保障|联合研发|检测报告|实验认证|斑马鱼认证|权威认证|"
    r"最[好佳强优省]|第一|顶级|根治|治愈|防癌|抗癌|降血压|降血糖|瘦身|减肥"
)

QUESTION_SUGGESTION_RE = re.compile(r"例如[^？?。！\n]{1,12}[？?]")

UNIT_SUFFIX_RE = re.compile(r"^\s*(?:g|kg|mg|ml|mL|L|l|元|￥|¥|折|%)")

# Normalize SKU/product names by stripping specs, counts, and pack suffixes.
SPEC_STRIP_RE = re.compile(
    r"(?:\d+(?:\.\d+)?\s*(?:ml|mL|L|l|g|G|kg|KG|克|千克|升|毫升))"
    r"|(?:\s*[*×xX]\s*\d+\s*(?:瓶|袋|盒|桶|包|支|条|个|件|罐|套|枚|份)?)"
    r"|(?:[（(][^）)]*[）)])"
    r"|\s+"
)

GIFT_AMOUNT_RE = re.compile(
    r"(?:送|赠)(?:送|正装|同款|试用|试吃)?[^，。；;\n/]{0,6}?(\d+(?:\.\d+)?)\s*(g|G|kg|KG|ml|mL|L|l)"
)

PRODUCT_COUNT_RE = re.compile(
    r"([\u4e00-\u9fffA-Za-z]{1,8})\s*[*×xX]\s*(\d+)(?!\s*(?:g|G|kg|KG|ml|mL|L|l|%|元))"
)

HEADLINE_SKIP_RE = re.compile(
    r"logo|官方正品|官方加补|关注有礼|下单即送|下单即赠|下单赠送|买即赠|实付满|内含清单|第\d件|"
    r"价值|参考|产品名称|卖点|套餐|补贴前|补贴后|^VS$|^早$|^午$|^晚$|^[￥¥]|\d+(?:g|ml|L|kg)|"
    r"^买\d+袋送|物理压榨|0添加|高膳食纤维|高蛋白质|零反式|非转基因|植物甾醇|维生素E",
    re.IGNORECASE,
)

# --- Data structures ---


@dataclass
class TextEntry:
    sheet: str
    source: str  # "cell" | "shape" | "comment"
    row: int
    col: int
    ref: str
    text: str


@dataclass
class Finding:
    severity: str  # "error" | "warning" | "info"
    code: str
    file: str
    sheet: str
    location: str
    message: str
    snippet: str


# --- XML helpers ---


def col_letters_to_index(letters: str) -> int:
    idx = 0
    for ch in letters.upper():
        if "A" <= ch <= "Z":
            idx = idx * 26 + (ord(ch) - ord("A") + 1)
    return idx


def parse_cell_ref(ref: str) -> tuple[int, int]:
    match = re.match(r"([A-Za-z]+)(\d+)", ref)
    if not match:
        return (0, 0)
    return (int(match.group(2)), col_letters_to_index(match.group(1)))


def parse_range_bounds(rng: str) -> tuple[int, int, int, int] | None:
    parts = rng.split(":")
    if len(parts) != 2:
        return None
    r1, c1 = parse_cell_ref(parts[0])
    r2, c2 = parse_cell_ref(parts[1])
    if r1 <= 0 or c1 <= 0 or r2 <= 0 or c2 <= 0:
        return None
    return (min(r1, r2), min(c1, c2), max(r1, r2), max(c1, c2))


def resolve_rel_path(base_xml_path: str, target: str) -> str:
    if target.startswith("/"):
        return target.lstrip("/")
    base_dir = posixpath.dirname(base_xml_path)
    return posixpath.normpath(posixpath.join(base_dir, target))


def read_rels(zf: zipfile.ZipFile, xml_path: str) -> dict[str, str]:
    base_dir, name = posixpath.split(xml_path)
    rels_path = posixpath.join(base_dir, "_rels", f"{name}.rels")
    if rels_path not in zf.namelist():
        return {}
    root = ET.fromstring(zf.read(rels_path))
    rels: dict[str, str] = {}
    for rel in root.findall(f"{{{PKG_REL_NS}}}Relationship"):
        rid = rel.attrib.get("Id", "")
        target = rel.attrib.get("Target", "")
        if rid and target:
            rels[rid] = resolve_rel_path(xml_path, target)
    return rels


def read_shared_strings(zf: zipfile.ZipFile) -> list[str]:
    if "xl/sharedStrings.xml" not in zf.namelist():
        return []
    root = ET.fromstring(zf.read("xl/sharedStrings.xml"))
    items: list[str] = []
    for si in root.findall(f"{{{MAIN_NS}}}si"):
        # Concatenate all <t> text runs inside <si> (ignores phonetic <rPh>).
        parts: list[str] = []
        for child in si:
            tag = child.tag.split("}")[-1]
            if tag == "t":
                parts.append(child.text or "")
            elif tag == "r":
                t_el = child.find(f"{{{MAIN_NS}}}t")
                if t_el is not None:
                    parts.append(t_el.text or "")
        items.append("".join(parts))
    return items


def clean_text(raw: str) -> str:
    return re.sub(r"\s*\r?\n\s*", " / ", raw).strip()


def extract_drawing_texts(zf: zipfile.ZipFile, drawing_path: str, sheet_name: str) -> list[TextEntry]:
    if drawing_path not in zf.namelist():
        return []
    root = ET.fromstring(zf.read(drawing_path))
    entries: list[TextEntry] = []
    for anchor_tag in ("twoCellAnchor", "oneCellAnchor", "absoluteAnchor"):
        for anc in root.findall(f"{{{XDR_NS}}}{anchor_tag}"):
            frm = anc.find(f"{{{XDR_NS}}}from")
            if frm is not None:
                row = int(frm.findtext(f"{{{XDR_NS}}}row", default="-1")) + 1
                col = int(frm.findtext(f"{{{XDR_NS}}}col", default="-1")) + 1
            else:
                row, col = 0, 0
            paras: list[str] = []
            for p in anc.findall(f".//{{{A_NS}}}p"):
                txt = "".join(t.text or "" for t in p.findall(f".//{{{A_NS}}}t")).strip()
                if txt:
                    paras.append(txt)
            if paras:
                joined = clean_text(" / ".join(paras))
                entries.append(
                    TextEntry(
                        sheet=sheet_name,
                        source="shape",
                        row=row,
                        col=col,
                        ref=f"R{row}C{col}" if row > 0 else "SHAPE",
                        text=joined,
                    )
                )
    entries.sort(key=lambda e: (e.row, e.col))
    return entries


def extract_comments(zf: zipfile.ZipFile, comment_path: str, sheet_name: str) -> list[TextEntry]:
    if comment_path not in zf.namelist():
        return []
    root = ET.fromstring(zf.read(comment_path))
    entries: list[TextEntry] = []
    for cm in root.findall(f".//{{{MAIN_NS}}}comment"):
        ref = cm.attrib.get("ref", "")
        row, col = parse_cell_ref(ref)
        txt = clean_text("".join(t.text or "" for t in cm.findall(f".//{{{MAIN_NS}}}t")))
        if txt:
            entries.append(TextEntry(sheet=sheet_name, source="comment", row=row, col=col, ref=ref, text=txt))
    return entries


def parse_xlsx(path: Path, extract_media_dir: Path | None = None) -> dict[str, Any]:
    entries: list[TextEntry] = []
    merges_by_sheet: dict[str, list[tuple[int, int, int, int]]] = {}
    sheet_stats: list[dict[str, Any]] = []
    dispimg_ids: list[str] = []

    with zipfile.ZipFile(path) as zf:
        names = zf.namelist()
        shared = read_shared_strings(zf)
        wb_rels = read_rels(zf, "xl/workbook.xml")
        wb_root = ET.fromstring(zf.read("xl/workbook.xml"))

        for sh in wb_root.findall(f".//{{{MAIN_NS}}}sheet"):
            sheet_name = sh.attrib.get("name", "Sheet")
            rid = sh.attrib.get(f"{{{REL_NS}}}id", "")
            sheet_path = wb_rels.get(rid, "")
            if not sheet_path or sheet_path not in names:
                continue
            ws_root = ET.fromstring(zf.read(sheet_path))
            ws_rels = read_rels(zf, sheet_path)

            merges: list[tuple[int, int, int, int]] = []
            for mc in ws_root.findall(f".//{{{MAIN_NS}}}mergeCell"):
                bounds = parse_range_bounds(mc.attrib.get("ref", ""))
                if bounds:
                    merges.append(bounds)
            merges_by_sheet[sheet_name] = merges

            cell_count = 0
            for c_el in ws_root.findall(f".//{{{MAIN_NS}}}c"):
                ref = c_el.attrib.get("r", "")
                ctype = c_el.attrib.get("t", "")
                val_text = ""
                f_el = c_el.find(f"{{{MAIN_NS}}}f")
                v_el = c_el.find(f"{{{MAIN_NS}}}v")
                is_el = c_el.find(f"{{{MAIN_NS}}}is")
                if f_el is not None and f_el.text and "DISPIMG" in f_el.text.upper():
                    ids = re.findall(r'DISPIMG\("([^"]+)"', f_el.text, flags=re.IGNORECASE)
                    dispimg_ids.extend(ids)
                    val_text = f"={f_el.text.strip()}"
                elif ctype == "s" and v_el is not None and v_el.text is not None:
                    idx = int(v_el.text)
                    val_text = shared[idx] if 0 <= idx < len(shared) else ""
                elif ctype == "inlineStr" and is_el is not None:
                    val_text = "".join(t.text or "" for t in is_el.findall(f".//{{{MAIN_NS}}}t"))
                elif v_el is not None and v_el.text is not None:
                    val_text = v_el.text
                val_text = clean_text(val_text)
                if val_text:
                    row, col = parse_cell_ref(ref)
                    entries.append(TextEntry(sheet=sheet_name, source="cell", row=row, col=col, ref=ref, text=val_text))
                    cell_count += 1

            shape_count = 0
            for target in ws_rels.values():
                if target.startswith("xl/drawings/") and target.endswith(".xml"):
                    shape_entries = extract_drawing_texts(zf, target, sheet_name)
                    entries.extend(shape_entries)
                    shape_count += len(shape_entries)
                elif target.startswith("xl/comments") and target.endswith(".xml"):
                    entries.extend(extract_comments(zf, target, sheet_name))

            sheet_stats.append(
                {
                    "name": sheet_name,
                    "non_empty_cells": cell_count,
                    "shape_texts": shape_count,
                    "merged_ranges": len(merges),
                }
            )

        media = sorted(n for n in names if n.startswith("xl/media/") and not n.endswith("/"))
        media_bytes = sum(zf.getinfo(n).file_size for n in media)
        embeddings = sorted(n for n in names if n.startswith("xl/embeddings/") and not n.endswith("/"))
        cellimage_count = 0
        if "xl/cellimages.xml" in names:
            raw_ci = zf.read("xl/cellimages.xml").decode("utf-8", errors="ignore")
            cellimage_count = len(re.findall(r'name="(ID_[^"]+)"', raw_ci))

        if extract_media_dir is not None and media:
            target_dir = extract_media_dir / path.stem
            target_dir.mkdir(parents=True, exist_ok=True)
            for m in media:
                (target_dir / posixpath.basename(m)).write_bytes(zf.read(m))

    return {
        "file": path.name,
        "path": str(path),
        "size_mb": round(path.stat().st_size / 1024 / 1024, 2),
        "media_count": len(media),
        "media_mb": round(media_bytes / 1024 / 1024, 2),
        "cellimage_count": cellimage_count,
        "dispimg_refs": len(set(dispimg_ids)),
        "embeddings": [posixpath.basename(e) for e in embeddings],
        "sheets": sheet_stats,
        "entries": entries,
        "merges_by_sheet": merges_by_sheet,
    }


# --- Preflight QA checks ---


def levenshtein_is_one(a: str, b: str) -> bool:
    if a == b or abs(len(a) - len(b)) > 1:
        return False
    if len(a) == len(b):
        diffs = sum(1 for x, y in zip(a, b) if x != y)
        return diffs == 1
    short, long_ = (a, b) if len(a) < len(b) else (b, a)
    i = j = diffs = 0
    while i < len(short) and j < len(long_):
        if short[i] == long_[j]:
            i += 1
            j += 1
        else:
            diffs += 1
            if diffs > 1:
                return False
            j += 1
    return True


def normalize_product_name(text: str) -> str:
    return SPEC_STRIP_RE.sub("", text).strip("·-—_/,，。()（）+＋")


def is_likely_product_name(text: str) -> bool:
    if len(text) < 4 or len(text) > 45:
        return False
    if re.search(r"[，。；！？、/]|送|赠|官方|补贴|关注|满\d|价值|买\d|第\d件|参考|备注|说明|请复核", text):
        return False
    return bool(re.search(r"\d+(?:\.\d+)?\s*(?:g|G|kg|KG|ml|mL|L|l)", text))


def assign_block_id(entry: TextEntry, merges: list[tuple[int, int, int, int]]) -> str:
    # Prefer the largest matching merged canvas box; fallback to vertical band.
    candidates: list[tuple[int, tuple[int, int, int, int]]] = []
    for bounds in merges:
        r1, c1, r2, c2 = bounds
        if (r2 - r1 >= 5) and (r1 - 2 <= entry.row <= r2 + 2) and (c1 - 1 <= entry.col <= c2 + 1):
            candidates.append(((r2 - r1) * (c2 - c1), bounds))
    if candidates:
        candidates.sort(key=lambda x: x[0])
        b = candidates[0][1]
        return f"box_R{b[0]}C{b[1]}-R{b[2]}C{b[3]}"
    # Fallback grouping for non-merged grids (cluster within ~18 rows).
    band = (entry.row - 1) // 20
    return f"band_{band}"


def run_checks(doc: dict[str, Any]) -> list[Finding]:
    fname = doc["file"]
    entries: list[TextEntry] = doc["entries"]
    merges_by_sheet: dict[str, list[tuple[int, int, int, int]]] = doc["merges_by_sheet"]
    findings: list[Finding] = []
    seen_keys: set[tuple[str, str, str, str]] = set()

    def add(severity: str, code: str, sheet: str, location: str, message: str, snippet: str) -> None:
        short = snippet[:120] + ("…" if len(snippet) > 120 else "")
        key = (code, sheet, location, short)
        if key not in seen_keys:
            seen_keys.add(key)
            findings.append(Finding(severity, code, fname, sheet, location, message, short))

    # Hidden structure notices
    if doc["embeddings"]:
        add(
            "warning",
            "embedded_workbook",
            "-",
            "xl/embeddings",
            f"检测到内嵌子文件 {len(doc['embeddings'])} 个，需确认是否含隐藏需求或旧稿",
            ", ".join(doc["embeddings"]),
        )
    if doc["cellimage_count"] or doc["dispimg_refs"]:
        add(
            "warning",
            "dispimg_detected",
            "-",
            "xl/cellimages.xml",
            f"检测到 WPS DISPIMG 单元格图片（cellimages={doc['cellimage_count']}, 公式引用={doc['dispimg_refs']}），常规工具易漏图",
            "建议导出为标准浮动图或随工单附原图",
        )

    shape_total = sum(s["shape_texts"] for s in doc["sheets"])
    if shape_total:
        add(
            "info",
            "shape_texts_extracted",
            "-",
            "xl/drawings",
            f"已从图形文本框提取 {shape_total} 条需求文字（常规单元格解析会遗漏）",
            f"sheets={len(doc['sheets'])}, media={doc['media_count']}",
        )

    # 1. Per-entry lexical checks
    product_names_by_sheet: dict[str, dict[str, list[TextEntry]]] = defaultdict(lambda: defaultdict(list))
    blocks: dict[tuple[str, str], list[TextEntry]] = defaultdict(list)
    count_samples_by_sheet: dict[str, list[tuple[TextEntry, str, int]]] = defaultdict(list)

    for e in entries:
        text = e.text
        if text.startswith("=DISPIMG("):
            continue

        for code, pattern, desc in ERROR_PATTERNS:
            m = re.search(pattern, text)
            if m:
                add("error", code, e.sheet, e.ref, f"{desc}: `{m.group(0)}`", text)

        im = INTERNAL_TERM_RE.search(text)
        if im:
            add("warning", "internal_term_leak", e.sheet, e.ref, f"疑似内部术语泄漏: `{im.group(0)}`", text)

        if REVIEW_NOTE_RE.search(text) or QUESTION_SUGGESTION_RE.search(text):
            add("warning", "review_note", e.sheet, e.ref, "存在待复核/修改意见口吻，开工前需拍板", text)

        cm = COMPLIANCE_HINT_RE.search(text)
        if cm:
            add("warning", "compliance_hint", e.sheet, e.ref, f"高敏宣称/背书词 `{cm.group(0)}`，须核验凭证与合规性", text)

        # Collect product names for near-duplicate typo check
        if is_likely_product_name(text):
            norm = normalize_product_name(text)
            if len(norm) >= 4:
                product_names_by_sheet[e.sheet][norm].append(e)

        # Group into logical canvas blocks
        merges = merges_by_sheet.get(e.sheet, [])
        if merges:
            blocks[(e.sheet, assign_block_id(e, merges))].append(e)

        # Collect item*count entries (exclude unit numbers like 310g*2)
        for m in PRODUCT_COUNT_RE.finditer(text):
            item_name, num_str = m.group(1), m.group(2)
            # Skip cases where the prefix actually ends with a unit digit ("310g", "35g", etc.)
            before = text[max(0, m.start() - 1) : m.start() + len(item_name)]
            if re.search(r"(?:g|ml|mL|L|kg|克|升|元)$", item_name, flags=re.IGNORECASE):
                continue
            if item_name in ("产品", "同款", "款式") and "+" in text:
                # Handled by symbol_typo when "+*" appears
                pass
            if len(item_name) >= 2 and not re.search(r"\d$", before):
                count_samples_by_sheet[e.sheet].append((e, item_name, int(num_str)))

    # 2. Cross-row product name single-char mismatch
    for sheet, norm_map in product_names_by_sheet.items():
        keys = sorted(norm_map.keys())
        for i, a in enumerate(keys):
            for b in keys[i + 1 :]:
                if levenshtein_is_one(a, b):
                    ea, eb = norm_map[a][0], norm_map[b][0]
                    add(
                        "warning",
                        "product_name_near_dup",
                        sheet,
                        f"{ea.ref}/{eb.ref}",
                        f"同表商品名仅差 1 字，疑似混写或错字: `{a}` vs `{b}`",
                        f"{ea.text} || {eb.text}",
                    )

    # 3. Block-level checks: gift weight conflict & copied headline across different products
    headline_blocks: dict[tuple[str, str], list[tuple[str, list[str]]]] = defaultdict(list)
    for (sheet, bid), bentries in blocks.items():
        # 3a. Gift weight/volume conflicts within the same block (same unit)
        unit_vals: dict[str, list[tuple[str, TextEntry]]] = defaultdict(list)
        for e in bentries:
            for m in GIFT_AMOUNT_RE.finditer(e.text):
                val = m.group(1)
                unit = m.group(2).lower()
                unit_vals[unit].append((val, e))
        for unit, pairs in unit_vals.items():
            uniq = sorted({v for v, _ in pairs})
            if len(uniq) > 1:
                locs = sorted({e.ref for _, e in pairs})
                snippets = " | ".join(e.text for _, e in pairs[:3])
                add(
                    "error",
                    "gift_weight_conflict",
                    sheet,
                    ",".join(locs[:4]),
                    f"同一需求块内赠品规格前后冲突（单位 {unit}）: {uniq}",
                    snippets,
                )

        # 3b. Track headlines & product names per block for copy-paste mismatch detection
        bproducts = sorted({normalize_product_name(e.text) for e in bentries if is_likely_product_name(e.text)})
        if bproducts:
            # Find short headline candidates (non-promo, non-spec)
            for e in bentries:
                t = e.text
                if 7 <= len(t) <= 22 and not is_likely_product_name(t) and not HEADLINE_SKIP_RE.search(t):
                    headline_blocks[(sheet, t)].append((bid, bproducts))

    for (sheet, headline), occs in headline_blocks.items():
        if len(occs) < 2:
            continue
        # Compare normalized product cores across blocks sharing the exact same headline.
        core_sets = [set(p for p in prods if len(p) >= 4) for _, prods in occs]
        for i in range(len(core_sets)):
            for j in range(i + 1, len(core_sets)):
                if not core_sets[i] or not core_sets[j]:
                    continue
                if core_sets[i].isdisjoint(core_sets[j]):
                    pa = "/".join(sorted(core_sets[i]))
                    pb = "/".join(sorted(core_sets[j]))
                    add(
                        "warning",
                        "shared_headline_cross_product",
                        sheet,
                        f"{occs[i][0]}/{occs[j][0]}",
                        f"不同商品块共用了同一句标题，请核查是否错套模板: `{headline}`",
                        f"{pa} VS {pb}",
                    )
                    break

    # 4. Outlier accessory counts inside a sheet (e.g. 香插*13 vs usual *1~*6)
    for sheet, samples in count_samples_by_sheet.items():
        nums = [n for _, _, n in samples]
        if len(nums) >= 4:
            med = statistics.median(nums)
            for e, item_name, n in samples:
                if n >= 10 and med <= 6 and n >= med * 2.5:
                    add(
                        "warning",
                        "suspicious_large_count",
                        sheet,
                        e.ref,
                        f"配件/数量偏大疑似笔误: `{item_name}*{n}`（同表类似项中位数={med:g}）",
                        e.text,
                    )

    return findings


def build_markdown_report(docs: list[dict[str, Any]], all_findings: list[Finding]) -> str:
    err_cnt = sum(1 for f in all_findings if f.severity == "error")
    warn_cnt = sum(1 for f in all_findings if f.severity == "warning")
    info_cnt = sum(1 for f in all_findings if f.severity == "info")

    lines = [
        "# 商品主图 Excel 工单前置体检报告",
        "",
        f"- **扫描文件数**：{len(docs)}",
        f"- **阻断错误（error）**：{err_cnt} 项",
        f"- **待复核提醒（warning）**：{warn_cnt} 项",
        f"- **结构信息（info）**：{info_cnt} 项",
        "",
        "## 文件解析总览",
        "",
        "| 文件名 | 大小 | Sheets | 单元格文本 | 文本框文本 | 图片数 | WPS DISPIMG | 内嵌文件 | Error | Warning |",
        "|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for d in docs:
        fs = [f for f in all_findings if f.file == d["file"]]
        ec = sum(1 for f in fs if f.severity == "error")
        wc = sum(1 for f in fs if f.severity == "warning")
        ct = sum(s["non_empty_cells"] for s in d["sheets"])
        st = sum(s["shape_texts"] for s in d["sheets"])
        lines.append(
            f"| {d['file']} | {d['size_mb']} MB | {len(d['sheets'])} | {ct} | {st} | "
            f"{d['media_count']} | {d['cellimage_count']} | {len(d['embeddings'])} | {ec} | {wc} |"
        )

    def section(title: str, severity: str) -> None:
        items = [f for f in all_findings if f.severity == severity]
        lines.extend(["", f"## {title}（{len(items)}）", ""])
        if not items:
            lines.append("- 无")
            return
        for f in items:
            lines.append(f"- **[{f.code}]** `{f.file}` / `{f.sheet}` @ `{f.location}` — {f.message}")
            if f.snippet:
                lines.append(f"  - 原文：`{f.snippet}`")

    section("阻断项（须确认后才能生图）", "error")
    section("待复核提醒", "warning")
    section("解析结构提示", "info")
    return "\n".join(lines) + "\n"


def serialize_doc(doc: dict[str, Any]) -> dict[str, Any]:
    out = dict(doc)
    out["entries"] = [asdict(e) for e in doc["entries"]]
    out["merges_by_sheet"] = {k: [list(b) for b in v] for k, v in doc["merges_by_sheet"].items()}
    return out


def configure_stdio() -> None:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    if hasattr(sys.stderr, "reconfigure"):
        sys.stderr.reconfigure(encoding="utf-8")


def main() -> int:
    configure_stdio()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("target", type=Path, help="Path to an .xlsx file or a directory containing .xlsx files.")
    parser.add_argument("--out-dir", type=Path, help="Directory to write workorder_preflight.json and preflight_report.md.")
    parser.add_argument("--extract-media", type=Path, help="Optional directory to extract embedded images by workbook stem.")
    parser.add_argument("--strict", action="store_true", help="Exit with code 1 when any error finding is detected.")
    args = parser.parse_args()

    target = args.target.resolve()
    if target.is_file() and target.suffix.lower() == ".xlsx":
        files = [target]
    elif target.is_dir():
        files = sorted(p for p in target.glob("*.xlsx") if not p.name.startswith("~$"))
    else:
        print(json.dumps({"ok": False, "error": f"No .xlsx found at {target}"}, ensure_ascii=False))
        return 2

    if not files:
        print(json.dumps({"ok": False, "error": f"No .xlsx files in {target}"}, ensure_ascii=False))
        return 2

    docs: list[dict[str, Any]] = []
    all_findings: list[Finding] = []
    for f in files:
        doc = parse_xlsx(f, extract_media_dir=args.extract_media)
        docs.append(doc)
        all_findings.extend(run_checks(doc))

    report_md = build_markdown_report(docs, all_findings)
    error_count = sum(1 for f in all_findings if f.severity == "error")
    warning_count = sum(1 for f in all_findings if f.severity == "warning")

    if args.out_dir:
        args.out_dir.mkdir(parents=True, exist_ok=True)
        payload = {
            "summary": {
                "file_count": len(docs),
                "error_count": error_count,
                "warning_count": warning_count,
            },
            "workorders": [serialize_doc(d) for d in docs],
            "findings": [asdict(f) for f in all_findings],
        }
        (args.out_dir / "workorder_preflight.json").write_text(
            json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        (args.out_dir / "preflight_report.md").write_text(report_md, encoding="utf-8")

    summary = {
        "ok": error_count == 0,
        "file_count": len(docs),
        "error_count": error_count,
        "warning_count": warning_count,
        "out_dir": str(args.out_dir) if args.out_dir else None,
    }
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    if args.strict and error_count > 0:
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
