"""Historical design feedback for the cross-platform hero-image work order.

The module deliberately keeps the preflight path read-only.  ``record`` is the
only entry point that appends to ``design-feedback.jsonl``.
"""

from __future__ import annotations

import copy
import json
import re
from pathlib import Path
from typing import Any


_IDENTITY_FIELDS = ("brand", "name", "spec")
_RULE_ID_RE = re.compile(r"MG-ERR-\d{3}")
_RULE_ROW_RE = re.compile(
    r"^\|\s*(MG-ERR-\d{3})\s*\|\s*(.*?)\s*\|\s*(.*?)\s*\|\s*(.*?)\s*\|\s*(.*?)\s*\|\s*$"
)
_ROUND_FIELDS = ("round", "design_round", "iteration", "revision", "batch", "version")

_FIELD_RULES = {
    "brand": ("MG-ERR-001", "MG-ERR-003", "MG-ERR-004"),
    "product_name": ("MG-ERR-002", "MG-ERR-004"),
    "name": ("MG-ERR-002", "MG-ERR-004"),
    "category": ("MG-ERR-002", "MG-ERR-004"),
    "spec": ("MG-ERR-004", "MG-ERR-010"),
    "package": ("MG-ERR-001", "MG-ERR-003"),
    "packaging": ("MG-ERR-001", "MG-ERR-003"),
    "source": ("MG-ERR-001", "MG-ERR-011"),
    "product": ("MG-ERR-001", "MG-ERR-002", "MG-ERR-004", "MG-ERR-005"),
    "scene": ("MG-ERR-002", "MG-ERR-005", "MG-ERR-009"),
    "action": ("MG-ERR-005", "MG-ERR-009"),
    "space": ("MG-ERR-005", "MG-ERR-010"),
    "composition": ("MG-ERR-005", "MG-ERR-006", "MG-ERR-010"),
    "safe_zone": ("MG-ERR-010",),
    "thumbnail": ("MG-ERR-004",),
    "purchase_reason": ("MG-ERR-006",),
    "hook": ("MG-ERR-006",),
    "reviewer": ("MG-ERR-008",),
    "evidence": ("MG-ERR-009", "MG-ERR-011"),
    "hash": ("MG-ERR-001", "MG-ERR-011"),
    "status": ("MG-ERR-012",),
}


def _text(value: Any) -> str:
    return value.strip() if isinstance(value, str) else ""


def _canonical(value: Any) -> str:
    if isinstance(value, str):
        return " ".join(value.split()).casefold()
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def _identity(item: dict[str, Any]) -> dict[str, str]:
    requirements = item.get("design_requirements")
    if not isinstance(requirements, dict):
        raise ValueError("design_requirements is required")
    identity = requirements.get("product_identity")
    if not isinstance(identity, dict):
        raise ValueError("design_requirements.product_identity is required")
    result = {field: _text(identity.get(field)) for field in _IDENTITY_FIELDS}
    missing = [field for field, value in result.items() if not value]
    if missing:
        raise ValueError("missing product identity: " + ", ".join(missing))
    return result


def _same_identity(left: Any, right: dict[str, str]) -> bool:
    return isinstance(left, dict) and all(_canonical(left.get(field)) == _canonical(right[field]) for field in _IDENTITY_FIELDS)


def _feedback_path(base: Path) -> Path:
    for candidate in (base / "design-feedback.jsonl", base / "商品主图-跨平台" / "design-feedback.jsonl"):
        if candidate.exists():
            return candidate
    return base / "design-feedback.jsonl"


def _rules_path(base: Path) -> Path:
    module_root = Path(__file__).resolve().parents[1]
    for candidate in (
        base / "references" / "generalized-error-rules.md",
        base / "商品主图-跨平台" / "references" / "generalized-error-rules.md",
        module_root / "references" / "generalized-error-rules.md",
    ):
        if candidate.is_file():
            return candidate
    raise FileNotFoundError("references/generalized-error-rules.md")


def _read_records(path: Path) -> list[dict[str, Any]]:
    if not path.is_file():
        return []
    records: list[dict[str, Any]] = []
    for line_number, raw in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        if not raw.strip():
            continue
        try:
            value = json.loads(raw)
        except json.JSONDecodeError as exc:
            raise ValueError(f"invalid design-feedback.jsonl line {line_number}") from exc
        if not isinstance(value, dict):
            raise ValueError(f"design-feedback.jsonl line {line_number} must be an object")
        records.append(value)
    return records


def _parse_rules(path: Path) -> dict[str, dict[str, str]]:
    rules: dict[str, dict[str, str]] = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        match = _RULE_ROW_RE.match(line)
        if not match:
            continue
        rule_id, trigger, action, block, regression = match.groups()
        rules[rule_id] = {
            "id": rule_id,
            "trigger": trigger,
            "action": action,
            "block": block,
            "regression": regression,
        }
    if not rules:
        raise ValueError(f"no MG-ERR rules found in {path}")
    return rules


def _material_hashes(item: dict[str, Any]) -> list[str]:
    requirements = item.get("design_requirements")
    if not isinstance(requirements, dict):
        return []
    sources = requirements.get("product_sources")
    if isinstance(sources, list):
        hashes = [source.get("sha256") for source in sources if isinstance(source, dict) and _text(source.get("sha256"))]
        if hashes:
            return [str(value) for value in hashes]
    for key in ("material_hashes", "source_hashes"):
        value = item.get(key, requirements.get(key))
        if isinstance(value, list):
            return [str(entry) for entry in value]
    layers = item.get("product_layers")
    if isinstance(layers, list):
        hashes = [layer.get("source_sha256") for layer in layers if isinstance(layer, dict) and _text(layer.get("source_sha256"))]
        return [str(value) for value in hashes]
    return []


def _strategy(item: dict[str, Any]) -> str:
    requirements = item.get("design_requirements")
    value = requirements.get("strategy") if isinstance(requirements, dict) else None
    return _text(value) or _text(item.get("strategy"))


def _safe_zones(item: dict[str, Any]) -> Any:
    requirements = item.get("design_requirements")
    return copy.deepcopy(requirements.get("safe_zones", {})) if isinstance(requirements, dict) else {}


def _round(item: dict[str, Any], fallback: int) -> Any:
    requirements = item.get("design_requirements")
    for source in (item, requirements if isinstance(requirements, dict) else {}):
        for field in _ROUND_FIELDS:
            if field in source and source[field] not in (None, ""):
                return source[field]
    return fallback


def _rule_ids(item: dict[str, Any], errors: list[dict[str, Any]]) -> list[str]:
    candidates: list[Any] = []
    requirements = item.get("design_requirements")
    for source in (item, requirements if isinstance(requirements, dict) else {}):
        for key in ("rule_ids", "error_rule_ids", "feedback_rules", "matched_rules"):
            value = source.get(key)
            if isinstance(value, str):
                candidates.append(value)
            elif isinstance(value, list):
                candidates.extend(value)
    for error in errors:
        field = _canonical(error.get("field"))
        candidates.extend(_FIELD_RULES.get(field, ()))
    result: list[str] = []
    for value in candidates:
        for rule_id in _RULE_ID_RE.findall(str(value)):
            if rule_id not in result:
                result.append(rule_id)
    return result


def _semantic_failures(review: dict[str, Any]) -> list[str]:
    result: list[str] = []
    for error in review.get("errors", []):
        field = _canonical(error.get("semantic") or error.get("field"))
        if field and field not in result:
            result.append(field)
    return result


def _validate_review(review: Any) -> dict[str, Any]:
    if not isinstance(review, dict):
        raise TypeError("review must be a dict")
    status = review.get("status")
    if status not in {"passed", "failed", "pending"}:
        raise ValueError("review.status must be passed, failed, or pending")
    errors = review.get("errors")
    if not isinstance(errors, list):
        raise ValueError("review.errors must be a list")
    normalized_errors: list[dict[str, Any]] = []
    for error in errors:
        if not isinstance(error, dict) or not _text(error.get("reviewer")) or not _text(error.get("field")) or "read" not in error:
            raise ValueError("each review error needs reviewer, field, and read")
        normalized_errors.append(copy.deepcopy(error))
    count = review.get("count")
    if isinstance(count, bool) or not isinstance(count, int) or count < 0:
        raise ValueError("review.count must be a non-negative integer")
    return {"status": status, "errors": normalized_errors, "count": count}


def _record_matches(records: list[dict[str, Any]], identity: dict[str, str]) -> list[dict[str, Any]]:
    return [record for record in records if _same_identity(record.get("product_identity"), identity)]


def _same_setup(left: dict[str, Any], right: dict[str, Any]) -> bool:
    return (
        _canonical(left.get("strategy")) == _canonical(right.get("strategy"))
        and left.get("material_hashes", []) == right.get("material_hashes", [])
        and _canonical(left.get("safe_zones", {})) == _canonical(right.get("safe_zones", {}))
    )


def _recurrence_count(records: list[dict[str, Any]]) -> int:
    count = 0
    for previous, current in zip(records, records[1:]):
        if previous.get("review", {}).get("status") != "failed" or current.get("review", {}).get("status") != "failed":
            continue
        previous_semantics = set(previous.get("semantic_failures", []))
        current_semantics = set(current.get("semantic_failures", []))
        if previous_semantics & current_semantics:
            count += 1
    return count


def _blocked(records: list[dict[str, Any]], item: dict[str, Any]) -> bool:
    if len(records) < 2:
        return False
    previous, current = records[-2:]
    if previous.get("review", {}).get("status") != "failed" or current.get("review", {}).get("status") != "failed":
        return False
    current_setup = {
        "strategy": _strategy(item),
        "material_hashes": _material_hashes(item),
        "safe_zones": _safe_zones(item),
    }
    if not _same_setup(current, current_setup):
        return False
    return bool(set(previous.get("semantic_failures", [])) & set(current.get("semantic_failures", [])))


def plan(item: dict[str, Any], base: Path) -> dict[str, Any]:
    """Return historical feedback for ``item`` without modifying the work order."""
    if not isinstance(item, dict):
        raise TypeError("item must be a dict")
    base = Path(base)
    identity = _identity(item)
    records = _record_matches(_read_records(_feedback_path(base)), identity)
    rules = _parse_rules(_rules_path(base))
    rule_ids: list[str] = []
    for record in records:
        for rule_id in record.get("rule_ids", []):
            if rule_id not in rule_ids:
                rule_ids.append(rule_id)
    rule_ids.extend(rule_id for rule_id in _rule_ids(item, []) if rule_id not in rule_ids)
    if item.get("design_requirements", {}).get("semantic_targets_180"):
        rule_ids.extend(key for key in rules if key not in rule_ids)
    applied_rules = [rules[rule_id] for rule_id in rule_ids if rule_id in rules]
    misjudgments = sum(len(record.get("review", {}).get("errors", [])) for record in records)
    statistics = {
        "invocations": len(records),
        "interceptions": sum(record.get("review", {}).get("status") == "failed" for record in records),
        "recurrences": _recurrence_count(records),
        "misjudgments": misjudgments,
        "false_positives": None,
        "reviewers": sum(record.get("review", {}).get("count", 0) for record in records),
    }
    statistics.update(
        {
            "calls": statistics["invocations"],
            "intercepts": statistics["interceptions"],
            "recurrence": statistics["recurrences"],
            "misreads": statistics["misjudgments"],
        }
    )
    if _blocked(records, item):
        raise ValueError("连续两轮同一语义失败且策略、素材哈希列表和构图安全区未改变，拒绝微调")
    suggestions = [rule["action"] for rule in applied_rules]
    return {
        "product_identity": identity,
        "matched_records": len(records),
        "last_errors": records[-1]["review"]["errors"] if records else [],
        "rules": applied_rules,
        "suggestions": suggestions,
        "statistics": statistics,
        "stats": copy.deepcopy(statistics),
        "blocked": False,
    }


def record(item: dict[str, Any], base: Path, preview_sha256: str, review: dict[str, Any]) -> dict[str, Any]:
    """Persist one review and deduplicate an already recorded preview image."""
    if not isinstance(item, dict):
        raise TypeError("item must be a dict")
    preview_sha256 = _text(preview_sha256)
    if not preview_sha256:
        raise ValueError("preview_sha256 is required")
    normalized_review = _validate_review(review)
    base = Path(base)
    identity = _identity(item)
    feedback_path = _feedback_path(base)
    records = _read_records(feedback_path)
    for existing in records:
        if existing.get("preview_sha256") == preview_sha256:
            return {"record": copy.deepcopy(existing), "deduplicated": True, "path": str(feedback_path)}
    persisted = {
        "product_identity": identity,
        "strategy": _strategy(item),
        "material_hashes": _material_hashes(item),
        "safe_zones": _safe_zones(item),
        "round": _round(item, len(records) + 1),
        "preview_sha256": preview_sha256,
        "review": normalized_review,
        "semantic_failures": _semantic_failures(normalized_review),
        "rule_ids": _rule_ids(item, normalized_review["errors"]),
    }
    feedback_path.parent.mkdir(parents=True, exist_ok=True)
    with feedback_path.open("a", encoding="utf-8", newline="\n") as handle:
        handle.write(json.dumps(persisted, ensure_ascii=False, sort_keys=True, separators=(",", ":")) + "\n")
    return {"record": copy.deepcopy(persisted), "deduplicated": False, "path": str(feedback_path)}

