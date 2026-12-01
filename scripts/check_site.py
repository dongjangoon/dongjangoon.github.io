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


def plain_quotes(text: str) -> str:
    """Undo kramdown's smart quotes so titles compare equal to front matter."""
    return text.translate(str.maketrans({"\u2018": "'", "\u2019": "'", "\u201c": '"', "\u201d": '"'}))


def page_title(path: Path) -> str:
    match = re.search(r"<title>(.*?)</title>", path.read_text(encoding="utf-8"), re.S)
    return plain_quotes(html.unescape(match.group(1))).strip() if match else ""


def html_lang(path: Path) -> str:
    match = re.search(r'<html lang="([^"]*)"', path.read_text(encoding="utf-8"))
    return match.group(1) if match else ""


def meta_content(path: Path, prop: str) -> str:
    match = re.search(r'<meta property="%s" content="([^"]*)"' % re.escape(prop),
                      path.read_text(encoding="utf-8"))
    return unquote(match.group(1)) if match else ""


def canonical(path: Path) -> str:
    match = re.search(r'<link rel="canonical" href="([^"]*)"', path.read_text(encoding="utf-8"))
    return unquote(match.group(1)) if match else ""


def is_published(post: Path) -> bool:
    return front_matter(post).get("published") != "false"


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
    """A post without a translation shows the Korean original under /en/.

    The page is marked as Korean and its canonical URL is the Korean one.
    """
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
            continue
        if html_lang(en_page) != "ko":
            errors.append(f"check_fallback: {LANG_PREFIX}/{url} is Korean but lang={html_lang(en_page)}")
        if unquote(canonical(en_page)) != f"{SITE_URL}{url_path(url)}":
            errors.append(f"check_fallback: {LANG_PREFIX}/{url} canonical is {canonical(en_page)}")
    return errors


def check_translated(site: Path) -> list[str]:
    """A post with a translation is English under /en/ and Korean at /."""
    errors = []
    for post in english_posts():
        original = POSTS / post.name
        if not original.is_file():
            errors.append(f"check_translated: no Korean original for {post.name}")
            continue
        if not is_published(original):
            continue  # neither language is built
        url = post_url(site, post.name)
        if url is None:
            errors.append(f"check_translated: {post.name} not built")
            continue
        en_page = site / LANG_PREFIX / url
        if html_lang(site / url) != "ko":
            errors.append(f"check_translated: {url} should be lang=ko")
        title = plain_quotes(front_matter(post).get("title", ""))
        if html_lang(en_page) != "en" or title not in page_title(en_page):
            errors.append(f"check_translated: {LANG_PREFIX}/{url} does not show the English post")
    return errors


def check_share_urls(site: Path) -> list[str]:
    """og:url, canonical and share links of an English post use the /en/ URL."""
    errors = []
    for post in english_posts():
        url = post_url(site, post.name)
        if url is None:
            continue
        for prefix in ("", f"/{LANG_PREFIX}"):
            page = site / (prefix.strip("/") + "/" + url if prefix else url)
            expected = f"{SITE_URL}{prefix}{url_path(url)}"
            text = page.read_text(encoding="utf-8")
            if meta_content(page, "og:url") != expected:
                errors.append(f"check_share_urls: {prefix}/{url} og:url is {meta_content(page, 'og:url')}")
            if canonical(page) != expected:
                errors.append(f"check_share_urls: {prefix}/{url} canonical is {canonical(page)}")
            share = re.findall(r'linkedin\.com/shareArticle\?mini=true&(?:amp;)?url=([^"]*)"', text)
            if share and unquote(share[0]) != expected:
                errors.append(f"check_share_urls: {prefix}/{url} LinkedIn share link is {share[0]}")
    return errors


def check_listing_isolation(site: Path) -> list[str]:
    """English titles must not leak into Korean listings."""
    listings = [site / "index.html", site / "archive" / "index.html"]
    listings += sorted(site.glob("page*/index.html"))
    errors = []
    for post in english_posts():
        original = POSTS / post.name
        if original.is_file() and front_matter(original).get("title") == front_matter(post).get("title"):
            continue  # same title in both languages, nothing to tell apart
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
            if not href or unquote(href.group(1)) != expected:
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
                if not any(f'href="{url}"' in unquote(tag) for tag in tags):
                    errors.append(f"check_hreflang: {prefix}{page} has no hreflang={lang} link to {url}")
    return errors


def sitemap_locs(path: Path) -> set[str]:
    if not path.is_file():
        return set()
    return {unquote(loc) for loc in re.findall(r"<loc>(.*?)</loc>", path.read_text(encoding="utf-8"))}


def check_sitemap(site: Path) -> list[str]:
    """Each language has a sitemap listing only pages that exist in that language."""
    errors = []
    ko = sitemap_locs(site / "sitemap.xml")
    en = sitemap_locs(site / LANG_PREFIX / "sitemap.xml")
    for path in ("/", "/about/", "/categories/"):
        if f"{SITE_URL}{path}" not in ko:
            errors.append(f"check_sitemap: {path} missing from sitemap.xml")
        if f"{SITE_URL}/{LANG_PREFIX}{path}" not in en:
            errors.append(f"check_sitemap: /{LANG_PREFIX}{path} missing from {LANG_PREFIX}/sitemap.xml")
    if any(f"/{LANG_PREFIX}/" in loc for loc in ko):
        errors.append("check_sitemap: sitemap.xml lists English URLs")
    if any(not loc.startswith(f"{SITE_URL}/{LANG_PREFIX}/") for loc in en):
        errors.append(f"check_sitemap: {LANG_PREFIX}/sitemap.xml lists non-English URLs")
    translated = {p.name for p in english_posts()}
    for post in published_posts():
        url = post_url(site, post.name)
        if url is None:
            continue
        if f"{SITE_URL}{url_path(url)}" not in ko:
            errors.append(f"check_sitemap: post {url} missing from sitemap.xml")
        listed = f"{SITE_URL}/{LANG_PREFIX}{url_path(url)}" in en
        if listed != (post.name in translated):
            state = "listed" if listed else "missing"
            errors.append(f"check_sitemap: {LANG_PREFIX}/{url} is {state} in {LANG_PREFIX}/sitemap.xml")
    return errors


def check_robots(site: Path) -> list[str]:
    path = site / "robots.txt"
    text = path.read_text(encoding="utf-8") if path.is_file() else ""
    wanted = [f"Sitemap: {SITE_URL}/sitemap.xml", f"Sitemap: {SITE_URL}/{LANG_PREFIX}/sitemap.xml"]
    return [f"check_robots: robots.txt lacks '{line}'" for line in wanted if line not in text]


def check_home_lists_all(site: Path) -> list[str]:
    """The home page lists every published post, as it did before the i18n change.

    index.html and index.markdown used to collide and the unpaginated one won, so the
    live home page has always shown the full list while /pageN/ stayed paginated.
    """
    expected = len(published_posts())
    errors = []
    for home in (site / "index.html", site / LANG_PREFIX / "index.html"):
        if not home.is_file():
            continue
        items = len(re.findall(r'class="archive__item-title', home.read_text(encoding="utf-8")))
        if items != expected:
            errors.append(f"check_home_lists_all: {home.relative_to(site)} lists {items} posts, expected {expected}")
    return errors


PARITY_CHECKS = [check_baseline, check_no_junk, check_home_lists_all]
I18N_CHECKS = [check_sitemap, check_robots, check_share_urls, check_en_tree, check_pagination, check_fallback, check_translated,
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
