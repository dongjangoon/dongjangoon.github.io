#!/usr/bin/env python3
"""Assertions on a built Jekyll site.

Usage: python3 scripts/check_site.py <site_dir> [--i18n]

Without --i18n only the parity checks run (Korean URLs unchanged, no
repo-internal files published). With --i18n the English tree is checked too.
Exit code 0 on pass, 1 on any failure. One line per failed assertion.
"""
from __future__ import annotations

import html
import re
import sys
from pathlib import Path
from urllib.parse import unquote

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
    """Every URL that was live before must still exist. New pages are fine."""
    missing = read_baseline() - html_pages(site)
    return [f"check_baseline: missing page {p}" for p in sorted(missing)]


def check_no_junk(site: Path) -> list[str]:
    return [f"check_no_junk: {name} is published" for name in JUNK if (site / name).exists()]


POSTS = REPO / "_posts"
EN_POSTS = POSTS / LANG_PREFIX
HANGUL = re.compile(r"[\uac00-\ud7a3]")
POST_NAME = re.compile(r"(\d{4})-(\d{2})-(\d{2})-(.+)\.md$")


def front_matter(path: Path) -> dict[str, str]:
    """Top-level scalar front matter values as raw strings (quotes stripped)."""
    lines = path.read_text(encoding="utf-8").split("\n")
    values: dict[str, str] = {}
    if not lines or lines[0].strip() != "---":
        return values
    for line in lines[1:]:
        if line.strip() == "---":
            break
        match = re.match(r"([A-Za-z_]+):\s*(.*)$", line)
        if match:
            values[match.group(1)] = match.group(2).strip().strip('"').strip("'")
    return values


def post_url(site: Path, name: str) -> str | None:
    """Site-relative page of a post, found by its slug.

    The date in the URL can differ from the filename by a day because the
    site timezone is Asia/Seoul, so only the slug is matched.
    """
    match = POST_NAME.match(name)
    if not match:
        return None
    slug = match.group(4)
    for path in site.glob(f"**/[0-9][0-9][0-9][0-9]/[0-9][0-9]/[0-9][0-9]/{slug}/index.html"):
        rel = path.relative_to(site).as_posix()
        if rel.split("/")[0] != LANG_PREFIX:
            return rel
    return None


def page_title(path: Path) -> str:
    match = re.search(r"<title>(.*?)</title>", path.read_text(encoding="utf-8"), re.S)
    return html.unescape(match.group(1)).strip() if match else ""


def published_posts() -> list[Path]:
    return [p for p in sorted(POSTS.glob("*.md")) if front_matter(p).get("published") != "false"]


def english_posts() -> list[Path]:
    return sorted(EN_POSTS.glob("*.md")) if EN_POSTS.is_dir() else []


def check_en_tree(site: Path) -> list[str]:
    missing = [p for p in sorted(read_baseline()) if not (site / LANG_PREFIX / p).is_file()]
    return [f"check_en_tree: missing {LANG_PREFIX}/{p}" for p in missing]


def check_pagination(site: Path) -> list[str]:
    ko = len([d for d in site.glob("page*") if d.is_dir()])
    en = len([d for d in (site / LANG_PREFIX).glob("page*") if d.is_dir()])
    return [] if ko == en and ko > 0 else [f"check_pagination: {ko} Korean pages, {en} English pages"]


def check_fallback(site: Path) -> list[str]:
    """A post without a translation shows the Korean original under /en/."""
    translated = {p.name for p in english_posts()}
    errors = []
    for post in published_posts():
        if post.name in translated:
            continue
        url = post_url(site, post.name)
        if url is None:
            errors.append(f"check_fallback: {post.name} not built")
            continue
        en_page = site / LANG_PREFIX / url
        if not en_page.is_file() or page_title(en_page) != page_title(site / url):
            errors.append(f"check_fallback: {LANG_PREFIX}/{url} does not fall back to the Korean post")
    return errors


def check_translated(site: Path) -> list[str]:
    errors = []
    for post in english_posts():
        url = post_url(site, post.name)
        if url is None:
            errors.append(f"check_translated: no Korean page for {post.name}")
            continue
        ko_title, en_title = page_title(site / url), page_title(site / LANG_PREFIX / url)
        if not HANGUL.search(ko_title):
            errors.append(f"check_translated: Korean page {url} has a non-Korean title")
        if HANGUL.search(en_title) or front_matter(post).get("title", "") not in en_title:
            errors.append(f"check_translated: {LANG_PREFIX}/{url} does not show the English post")
    return errors


def check_listing_isolation(site: Path) -> list[str]:
    """English titles must not leak into Korean listings."""
    listings = [site / "index.html", site / "archive" / "index.html"]
    listings += sorted(site.glob("page*/index.html"))
    errors = []
    for post in english_posts():
        title = html.escape(front_matter(post).get("title", ""), quote=False)
        for listing in listings:
            if title and title in listing.read_text(encoding="utf-8"):
                errors.append(f"check_listing_isolation: '{title}' appears in {listing.relative_to(site)}")
    return errors


SITE_URL = "https://dongjangoon.github.io"


def sample_pages(site: Path) -> list[str]:
    """Home, a listing page, a paginated page, and the newest post."""
    pages = ["index.html", "categories/index.html", "page2/index.html"]
    posts = [post_url(site, p.name) for p in published_posts()]
    return pages + [u for u in posts if u][-1:]


def url_path(page: str) -> str:
    """'a/b/index.html' -> '/a/b/', 'index.html' -> '/'."""
    return "/" + page[: -len("index.html")]


def check_html_lang(site: Path) -> list[str]:
    errors = []
    for page in sample_pages(site):
        for prefix, lang in (("", "ko"), (LANG_PREFIX + "/", "en")):
            text = (site / (prefix + page)).read_text(encoding="utf-8")
            if f'<html lang="{lang}"' not in text:
                errors.append(f"check_html_lang: {prefix}{page} is not lang={lang}")
    return errors


def check_switch(site: Path) -> list[str]:
    """The switch link points at the same page in the other language."""
    errors = []
    for page in sample_pages(site):
        path = url_path(page)
        for prefix, expected in (("", f"/{LANG_PREFIX}{path}"), (LANG_PREFIX + "/", path)):
            text = (site / (prefix + page)).read_text(encoding="utf-8")
            match = re.search(r'<a[^>]*class="lang-switch"[^>]*>', text)
            href = re.search(r'href="([^"]*)"', match.group(0)) if match else None
            if not href or href.group(1) != expected:
                found = href.group(1) if href else "no link"
                errors.append(f"check_switch: {prefix}{page} links to {found}, expected {expected}")
            if f"/{LANG_PREFIX}/{LANG_PREFIX}/" in text:
                errors.append(f"check_switch: {prefix}{page} contains a doubled language prefix")
    return errors


def check_hreflang(site: Path) -> list[str]:
    errors = []
    for page in sample_pages(site):
        path = url_path(page)
        expected = {"ko": f"{SITE_URL}{path}", "en": f"{SITE_URL}/{LANG_PREFIX}{path}"}
        for prefix in ("", LANG_PREFIX + "/"):
            text = (site / (prefix + page)).read_text(encoding="utf-8")
            for lang, url in expected.items():
                tags = re.findall(r"<link[^>]*hreflang=\"%s\"[^>]*>" % lang, text)
                if not any(f'href="{url}"' in tag for tag in tags):
                    errors.append(f"check_hreflang: {prefix}{page} has no hreflang={lang} link to {url}")
    return errors


def check_sitemap(site: Path) -> list[str]:
    """One sitemap at the root that lists every page in both languages."""
    errors = []
    if (site / LANG_PREFIX / "sitemap.xml").exists():
        errors.append(f"check_sitemap: {LANG_PREFIX}/sitemap.xml should not exist")
    xml = (site / "sitemap.xml").read_text(encoding="utf-8")
    locs = {unquote(loc) for loc in re.findall(r"<loc>(.*?)</loc>", xml)}
    for page in sample_pages(site) + ["about/index.html"]:
        if page.startswith("page"):
            continue
        path = url_path(page)
        for url in (f"{SITE_URL}{path}", f"{SITE_URL}/{LANG_PREFIX}{path}"):
            if url not in locs:
                errors.append(f"check_sitemap: {url} is not listed")
    for post in published_posts():
        url = post_url(site, post.name)
        if url and f"{SITE_URL}{url_path(url)}" not in locs:
            errors.append(f"check_sitemap: post {url} is not listed")
    return errors


PARITY_CHECKS = [check_baseline, check_no_junk]
I18N_CHECKS = [check_sitemap, check_en_tree, check_pagination, check_fallback, check_translated,
               check_listing_isolation, check_html_lang, check_switch, check_hreflang]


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
