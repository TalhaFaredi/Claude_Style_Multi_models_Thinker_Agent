#!/usr/bin/env python3
"""Validate every SKILL.md under skills/library (and optional extra folders) against the Agent Skills
specification plus Thinker's own rules (specs/09). Exit code 1 on any error.

Usage:
    python skills/_tools/validate_skills.py [extra_skill_dir ...]
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
LIB = ROOT / "library"
NAME_RE = re.compile(r"^[a-z0-9]+(-[a-z0-9]+)*$")
REQUIRED_SECTIONS = ("## Procedure", "## Output contract", "## Quality checks")
REQUIRED_META = ("category", "version", "effort", "tier-hint", "roles", "ask")
ALLOWED_TOP = {"name", "description", "license", "compatibility", "metadata", "allowed-tools"}


def split_front_matter(text: str) -> tuple[dict, str]:
    if not text.startswith("---\n"):
        raise ValueError("missing front matter")
    end = text.find("\n---\n", 4)
    if end < 0:
        raise ValueError("unterminated front matter")
    meta = yaml.safe_load(text[4:end])
    if not isinstance(meta, dict):
        raise ValueError("front matter is not a mapping")
    return meta, text[end + 5:]


def check_skill(path: Path, names: dict[str, Path]) -> list[str]:
    errs: list[str] = []
    rel = path.relative_to(ROOT) if path.is_relative_to(ROOT) else path
    try:
        meta, body = split_front_matter(path.read_text(encoding="utf-8"))
    except Exception as exc:  # noqa: BLE001 - report every parsing problem
        return [f"{rel}: {exc}"]
    unknown = set(meta) - ALLOWED_TOP
    if unknown:
        errs.append(f"{rel}: unknown top-level fields {sorted(unknown)}")
    name = meta.get("name")
    if not isinstance(name, str) or not NAME_RE.match(name) or len(name) > 64:
        errs.append(f"{rel}: invalid name {name!r}")
    elif name != path.parent.name:
        errs.append(f"{rel}: name {name!r} does not match folder {path.parent.name!r}")
    elif name in names:
        errs.append(f"{rel}: duplicate name, also in {names[name]}")
    else:
        names[name] = rel
    desc = meta.get("description")
    if not isinstance(desc, str) or not (1 <= len(desc) <= 1024):
        errs.append(f"{rel}: description must be 1..1024 characters")
    comp = meta.get("compatibility")
    if comp is not None and (not isinstance(comp, str) or not (1 <= len(comp) <= 500)):
        errs.append(f"{rel}: compatibility must be 1..500 characters")
    md = meta.get("metadata", {})
    if not isinstance(md, dict) or not all(isinstance(k, str) and isinstance(v, str) for k, v in md.items()):
        errs.append(f"{rel}: metadata must map strings to strings")
    else:
        for key in REQUIRED_META:
            if not md.get(key):
                errs.append(f"{rel}: metadata.{key} is required")
    for section in REQUIRED_SECTIONS:
        if section not in body:
            errs.append(f"{rel}: missing section {section!r}")
    if body.count("\n") > 500:
        errs.append(f"{rel}: body over 500 lines; move details to references/")
    return errs


def main(argv: list[str]) -> int:
    folders = [LIB] + [Path(a) for a in argv]
    names: dict[str, Path] = {}
    errors: list[str] = []
    count = 0
    for folder in folders:
        for path in sorted(folder.rglob("SKILL.md")):
            count += 1
            errors += check_skill(path, names)
    if errors:
        print("\n".join(errors), file=sys.stderr)
        print(f"{len(errors)} problems in {count} skills", file=sys.stderr)
        return 1
    print(f"{count} skills valid")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
