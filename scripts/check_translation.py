#!/usr/bin/env python3
"""Compare English posts in _posts/en/ with their Korean originals.

Usage: python3 scripts/check_translation.py [file ...]

With no arguments every file in _posts/en/ is checked. Errors make the exit
code 1. Warnings (numbers that appear in only one of the two files) are
printed for manual review and do not fail.
"""
from __future__ import annotations

import re
import sys
from collections import Counter
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
POSTS = REPO / "_posts"
EN_POSTS = POSTS / "en"

HANGUL = re.compile(r"[ㄱ-ㆎ가-힣]")
NUMBER = re.compile(r"\d[\d.,]*\d|\d")
NOTICE = ["**This post was written with the help of AI.**", "{: .notice--info}"]
SAME_FIELDS = ["layout", "date", "categories", "tags", "published", "last_modified_at"]
FENCE = re.compile(r"^(```|~~~)")


def split_front_matter(text: str) -> tuple[dict[str, str], list[str]]:
    lines = text.split("\n")
    if not lines or lines[0].strip() != "---":
        return {}, lines
    end = next((i for i in range(1, len(lines)) if lines[i].strip() == "---"), None)
    if end is None:
        return {}, lines
    fields: dict[str, str] = {}
    for line in lines[1:end]:
        match = re.match(r"([A-Za-z_]+):\s*(.*)$", line)
        if match:
            fields[match.group(1)] = match.group(2).strip()
    return fields, lines[end + 1:]


def split_body(lines: list[str]) -> tuple[list[str], list[str]]:
    """Return (prose lines, fenced code blocks as joined strings)."""
    prose: list[str] = []
    blocks: list[str] = []
    current: list[str] | None = None
    for line in lines:
        if FENCE.match(line.strip()):
            if current is None:
                current = [line]
            else:
                current.append(line)
                blocks.append("\n".join(current))
                current = None
        elif current is not None:
            current.append(line)
        else:
            prose.append(line)
    if current is not None:
        blocks.append("\n".join(current))
    return prose, blocks


def structure(prose: list[str]) -> dict[str, int]:
    counts: Counter[str] = Counter()
    for line in prose:
        heading = re.match(r"(#{1,6})\s", line)
        if heading:
            counts[f"h{len(heading.group(1))} headings"] += 1
        if line.lstrip().startswith("|"):
            counts["table rows"] += 1
        counts["images"] += len(re.findall(r"!\[[^\]]*\]\(", line))
        counts["post_url links"] += line.count("{% post_url")
    return dict(counts)


def check_post(en_path: Path) -> tuple[list[str], list[str]]:
    errors: list[str] = []
    warnings: list[str] = []
    ko_path = POSTS / en_path.name
    if not ko_path.is_file():
        return [f"no Korean original at _posts/{en_path.name}"], warnings

    en_fields, en_lines = split_front_matter(en_path.read_text(encoding="utf-8"))
    ko_fields, ko_lines = split_front_matter(ko_path.read_text(encoding="utf-8"))

    if en_fields.get("lang") != "en":
        errors.append("front matter must have 'lang: en'")
    for field in SAME_FIELDS:
        if en_fields.get(field) != ko_fields.get(field):
            errors.append(f"front matter '{field}' differs from the original")
    for field in ("title", "excerpt"):
        if field in ko_fields and not en_fields.get(field):
            errors.append(f"front matter '{field}' is missing")

    content = [line for line in en_lines if line.strip()]
    if content[:2] != NOTICE:
        errors.append("AI notice block must come right after the front matter")

    en_prose, en_blocks = split_body(en_lines)
    ko_prose, ko_blocks = split_body(ko_lines)

    if len(en_blocks) != len(ko_blocks):
        errors.append(f"code blocks: {len(ko_blocks)} in original, {len(en_blocks)} in translation")
    else:
        for index, (ko_block, en_block) in enumerate(zip(ko_blocks, en_blocks), start=1):
            if not HANGUL.search(ko_block) and ko_block != en_block:
                errors.append(f"code block {index} was changed but has no Korean text to translate")

    ko_struct, en_struct = structure(ko_prose), structure(en_prose)
    for key in sorted(set(ko_struct) | set(en_struct)):
        if ko_struct.get(key, 0) != en_struct.get(key, 0):
            errors.append(f"{key}: {ko_struct.get(key, 0)} in original, {en_struct.get(key, 0)} in translation")

    full_text = en_path.read_text(encoding="utf-8").split("\n")
    korean = [number for number, line in enumerate(full_text, start=1) if HANGUL.search(line)]
    if korean:
        shown = ", ".join(str(n) for n in korean[:10])
        errors.append(f"Korean text left on {len(korean)} lines (first: {shown})")
    for line in en_prose:
        stripped = line.rstrip()
        if stripped.endswith(":") and not stripped.startswith(("{", "|", "<")):
            errors.append(f"prose line ends with a colon: {stripped[-60:]}")

    ko_numbers = Counter(NUMBER.findall("\n".join(ko_prose)))
    en_numbers = Counter(NUMBER.findall("\n".join(en_prose)))
    only_ko = sorted((ko_numbers - en_numbers).elements())
    only_en = sorted((en_numbers - ko_numbers).elements())
    if only_ko:
        warnings.append(f"numbers only in the original: {' '.join(only_ko)}")
    if only_en:
        warnings.append(f"numbers only in the translation: {' '.join(only_en)}")
    return errors, warnings


def main(argv: list[str]) -> int:
    paths = [Path(a) for a in argv] or (sorted(EN_POSTS.glob("*.md")) if EN_POSTS.is_dir() else [])
    failed = 0
    for path in paths:
        errors, warnings = check_post(path)
        for line in errors:
            print(f"ERROR {path.name}: {line}")
        for line in warnings:
            print(f"WARN  {path.name}: {line}")
        failed += bool(errors)
    print(f"{len(paths)} posts checked, {failed} with errors")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
