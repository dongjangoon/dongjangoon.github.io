#!/usr/bin/env python3
"""Assertions on a built Jekyll site.

Usage: python3 scripts/check_site.py <site_dir> [--i18n]

Without --i18n only the parity checks run (Korean URLs unchanged, no
repo-internal files published). With --i18n the English tree is checked too.
Exit code 0 on pass, 1 on any failure. One line per failed assertion.
"""
from __future__ import annotations

import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
BASELINE = REPO / "scripts" / "baseline-urls.txt"
LANG_PREFIX = "en"

# Paths that must never be published.
JUNK = ["CLAUDE.md", "CLAUDE", "README.md", "firestore.rules", "docs", "scripts",
        "Gemfile", "Gemfile.lock", "layout-test", "layout-test.html"]


def html_pages(site: Path) -> set[str]:
    """Site-relative paths of every HTML page, excluding the English tree."""
    pages = set()
    for path in site.rglob("*.html"):
        rel = path.relative_to(site).as_posix()
        if rel.split("/")[0] == LANG_PREFIX:
            continue
        pages.add(rel)
    return pages


def read_baseline() -> set[str]:
    return {line.strip() for line in BASELINE.read_text(encoding="utf-8").splitlines() if line.strip()}


def check_baseline(site: Path) -> list[str]:
    baseline = read_baseline()
    built = html_pages(site)
    errors = [f"check_baseline: missing page {p}" for p in sorted(baseline - built)]
    errors += [f"check_baseline: unexpected page {p}" for p in sorted(built - baseline)]
    return errors


def check_no_junk(site: Path) -> list[str]:
    return [f"check_no_junk: {name} is published" for name in JUNK if (site / name).exists()]


PARITY_CHECKS = [check_baseline, check_no_junk]
I18N_CHECKS: list = []


def main(argv: list[str]) -> int:
    args = [a for a in argv if not a.startswith("--")]
    if len(args) != 1:
        print(__doc__)
        return 1
    site = Path(args[0])
    if not (site / "index.html").is_file():
        print(f"{site} is not a built site (no index.html)")
        return 1
    checks = PARITY_CHECKS + (I18N_CHECKS if "--i18n" in argv else [])
    errors: list[str] = []
    for check in checks:
        errors += check(site)
    for line in errors:
        print(line)
    print(f"{len(checks)} checks, {len(errors)} failures")
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
