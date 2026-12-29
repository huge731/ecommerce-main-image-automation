#!/usr/bin/env python3
"""Validate an installed main-image skill directory (zero dependencies)."""

from __future__ import annotations

import argparse
import json
import re
from pathlib import Path, PurePosixPath, PureWindowsPath


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--skill-root", type=Path, default=Path(__file__).resolve().parents[1])
    args = parser.parse_args()
    root = args.skill_root.resolve()
    errors: list[str] = []

    manifest_path = root / "skill-manifest.json"
    if not manifest_path.is_file():
        print(json.dumps({"valid": False, "errors": ["missing skill-manifest.json"]}, ensure_ascii=False, indent=2))
        return 1

    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        if not isinstance(manifest, dict):
            raise ValueError("manifest must be a JSON object")
    except (OSError, UnicodeError, ValueError) as exc:
        print(json.dumps({"valid": False, "errors": [f"invalid skill-manifest.json: {exc}"]}, ensure_ascii=False, indent=2))
        return 1

    version = str(manifest.get("version", ""))
    if not re.fullmatch(r"\d+\.\d+\.\d+", version):
        errors.append("invalid manifest version")
    if not isinstance(manifest.get("skill_id"), str) or not manifest["skill_id"].strip():
        errors.append("missing or invalid skill_id")

    required = manifest.get("required_files", [])
    if not isinstance(required, list) or not required:
        errors.append("required_files must be a non-empty list")
        required = []

    for item in required:
        if (
            not isinstance(item, str)
            or not item.strip()
            or "\\" in item
            or PurePosixPath(item).is_absolute()
            or PureWindowsPath(item).drive
            or ".." in PurePosixPath(item).parts
        ):
            errors.append(f"invalid required file path: {item!r}")
        elif not (root / item).is_file():
            errors.append(f"missing {item}")

    skill_path = root / "SKILL.md"
    try:
        skill_text = skill_path.read_text(encoding="utf-8")
    except (OSError, UnicodeError) as exc:
        skill_text = ""
        errors.append(f"cannot read SKILL.md: {exc}")

    if f'version: "{version}"' not in skill_text:
        errors.append("SKILL.md version mismatch")

    # Reject stray quoted Markdown headings and broken/escaping local links.
    link_re = re.compile(r"\[[^\]]*\]\(([^)]+)\)")
    md_files = [skill_path] if skill_path.is_file() else []
    refs_dir = root / "references"
    if refs_dir.is_dir():
        md_files.extend(sorted(refs_dir.rglob("*.md")))
    for md_file in md_files:
        try:
            md_text = md_file.read_text(encoding="utf-8")
        except (OSError, UnicodeError) as exc:
            errors.append(f"cannot read {md_file.relative_to(root).as_posix()}: {exc}")
            continue
        in_fence = False
        rel_md = md_file.relative_to(root).as_posix()
        for lineno, line in enumerate(md_text.splitlines(), 1):
            stripped = line.lstrip()
            if stripped.startswith(("```", "~~~")):
                in_fence = not in_fence
                continue
            if in_fence:
                continue
            if re.match(r"^'#+\s", line):
                errors.append(f"stray leading quote heading: {rel_md}:{lineno}")
            for match in link_re.finditer(line):
                target = match.group(1).split("#", 1)[0].strip()
                if not target or target.startswith(("http://", "https://", "mailto:", "#")):
                    continue
                resolved = (md_file.parent / target).resolve()
                try:
                    resolved.relative_to(root)
                except ValueError:
                    errors.append(f"escaping markdown link: {rel_md}:{lineno} -> {target}")
                    continue
                if not resolved.exists():
                    errors.append(f"broken markdown link: {rel_md}:{lineno} -> {target}")

    # Detect non-cache files inside skill_root missing from required_files.
    required_set = {item for item in required if isinstance(item, str)}
    unlisted: list[str] = []
    for path in sorted(root.rglob("*")):
        if not path.is_file():
            continue
        rel_parts = path.relative_to(root).parts
        if "__pycache__" in rel_parts or path.suffix.lower() == ".pyc" or path.name == ".DS_Store":
            continue
        rel_posix = path.relative_to(root).as_posix()
        if rel_posix not in required_set:
            unlisted.append(rel_posix)
    for rel_posix in unlisted:
        errors.append(f"unlisted file not in required_files: {rel_posix}")

    result = {
        "valid": not errors,
        "skill_id": manifest.get("skill_id"),
        "version": version,
        "required_file_count": len(required),
        "unlisted_files": unlisted,
        "errors": errors,
    }
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if not errors else 1


if __name__ == "__main__":
    raise SystemExit(main())
