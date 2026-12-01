# English Locale Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Serve the whole blog in Korean at `/` and English at `/en/`, with a language switch on every page and untranslated posts falling back to Korean.

**Architecture:** Move the build from legacy GitHub Pages (Jekyll 3.10, `github-pages` gem) to a GitHub Actions workflow on Jekyll 4, then add `jekyll-polyglot`, which builds the site once per language. English content lives beside the Korean content with `lang: en` and the same permalink. Two stacked branches map to two PRs so no `lang: en` file ever reaches the legacy build.

**Tech Stack:** Jekyll 4.x, jekyll-polyglot, jekyll-remote-theme (minimal-mistakes 4.27.3), jekyll-paginate, GitHub Actions (`actions/deploy-pages`), Python 3 for check scripts.

**Spec:** `docs/superpowers/specs/2026-12-01-english-locale-design.md`

## Global Constraints

- Existing Korean URLs must not change. Korean is `default_lang` and stays at `/`.
- English posts go in `_posts/en/<same filename as the original>.md` with `lang: en`. `date`, `categories`, `tags` are copied unchanged. `title` and `excerpt` are translated.
- Existing Korean posts are not edited for i18n. A post without `lang` is Korean.
- Every English post has, directly under the front matter:
  ```markdown
  **This post was written with the help of AI.**
  {: .notice--info}
  ```
- Code blocks, logs, commands, and numbers are copied unchanged. Korean comments inside code are translated. Text inside images is left as is.
- English prose follows the same style rules as CLAUDE.md where they apply. No sentence ends with a colon.
- Category and tag slugs are not translated. The Korean site's UI strings stay as they are today (already English).
- Commits use conventional commits in English. No push, no PR, and no change to the repo's Pages settings without the user's confirmation.
- Branches. PR 1 is `feature/actions-build`. PR 2 is `feature/i18n-english-locale`, stacked on PR 1.

## Review Focus

1. A post that exists only in Korean, opened under `/en/`. Expected: Korean body renders, switch link still works. (Task 4 check)
2. Pagination pages `/page2/` … and `/en/page2/` …. Expected: same page count in both, no post listed twice. (Task 4 check)
3. The switch link on a page with no counterpart path difference, such as `/en/` home and `/en/categories/`. Expected: goes to `/` and `/categories/`, and is not rewritten to `/en/en/…`. (Task 5 check)
4. A `lang: en` file reaching a build without polyglot. Expected: never happens on `feature/actions-build`. (Task 3 check asserts no `lang: en` file exists on that branch)
5. View and like counts for `/en/<post>/`. Expected: same Firestore document as the Korean URL. (Task 6 check)

---

## File Structure

| File | Responsibility |
|---|---|
| `Gemfile`, `Gemfile.lock` | Jekyll 4 and plugins |
| `_config.yml` | plugin list, `exclude`, polyglot settings |
| `.github/workflows/pages.yml` | build on PR and main, deploy on main |
| `scripts/check_site.py` | asserts on a built `_site` (URL parity, i18n structure) |
| `scripts/baseline-urls.txt` | Korean page URL list captured from the legacy build |
| `scripts/check_translation.py` | compares an English post with its Korean original |
| `_layouts/default.html` | theme override, `<html lang>`, hreflang, non-cached masthead |
| `_includes/masthead.html` | theme override with the language switch |
| `sitemap.xml` | one sitemap covering both languages |
| `assets/js/firebase-analytics.js` | strip `/en` from the stats key |
| `about.markdown`, `_pages/en/about.md` | Korean and English About |
| `_posts/en/*.md` | English posts |
| `CLAUDE.md` | actual build setup and English post rules |

---

## PR 1 — `feature/actions-build`

### Task 1: Baseline and check script

**Files:**
- Create: `scripts/check_site.py`, `scripts/baseline-urls.txt`

**Interfaces:**
- Produces: `python3 scripts/check_site.py <site_dir> [--i18n]`. Exit 0 on pass, 1 on failure, one line per failed assertion. Without `--i18n` it runs only the parity checks.

- [ ] **Step 1:** Build the current site with the existing Gemfile into a scratch dir (`bundle exec jekyll build -d <scratch>/site-legacy`).
- [ ] **Step 2:** Write `scripts/baseline-urls.txt`, one URL path per line, sorted, for every `index.html` and `.html` under the legacy output, excluding paths under `docs/`, `scripts/`, `vendor/`, `_workspace/`, and the files `CLAUDE.html`, `README.html`, `layout-test.html`.
- [ ] **Step 3:** Write `scripts/check_site.py` with the parity checks.
  - `check_baseline(site)`. Every path in `baseline-urls.txt` exists under `site`. No Korean-side HTML page exists that is missing from the baseline (ignore anything under `en/`).
  - `check_no_junk(site)`. None of `CLAUDE.md`, `README.md`, `firestore.rules`, `docs/`, `scripts/`, `Gemfile` exist in `site`.
- [ ] **Step 4:** Run against the legacy build. Expected: `check_baseline` passes, `check_no_junk` fails (junk is published today).
- [ ] **Step 5:** Commit `test: add site build checks and URL baseline`.

### Task 2: Jekyll 4 build

**Files:**
- Modify: `Gemfile`, `Gemfile.lock`, `_config.yml`

- [ ] **Step 1:** Replace `github-pages` in `Gemfile` with `jekyll ~> 4.3`, `webrick`, and in `:jekyll_plugins` `jekyll-remote-theme`, `jekyll-feed`, `jekyll-sitemap`, `jekyll-seo-tag`, `jekyll-paginate`, `jekyll-gist`, `jekyll-github-metadata`, `jekyll-include-cache`. Keep the platform-specific blocks.
- [ ] **Step 2:** In `_config.yml` replace `jekyll-algolia` in `plugins` with `jekyll-remote-theme`, remove the `whitelist` block, and add
  ```yaml
  exclude:
    - docs
    - scripts
    - vendor
    - _workspace
    - CLAUDE.md
    - README.md
    - firestore.rules
    - layout-test.html
    - Gemfile
    - Gemfile.lock
  ```
- [ ] **Step 3:** `bundle install`, then `bundle exec jekyll build -d <scratch>/site-j4`.
- [ ] **Step 4:** Run `python3 scripts/check_site.py <scratch>/site-j4`. Expected: PASS.
- [ ] **Step 5:** Compare rendered content with the legacy build. For every post page, extract the text of `<section class="page__content">` from both builds and diff. Expected: no differences other than whitespace and syntax-highlight markup. Investigate and fix any real difference (plugins the `github-pages` gem enabled implicitly are the likely cause). Record the result in the commit body.
- [ ] **Step 6:** Commit `chore: build with Jekyll 4 instead of github-pages gem`.

### Task 3: Actions workflow and docs

**Files:**
- Create: `.github/workflows/pages.yml`
- Modify: `CLAUDE.md`

- [ ] **Step 1:** Write the workflow. Triggers `push` to `main`, `pull_request`, `workflow_dispatch`. Job `build` checks out, sets up Ruby 3.3 with `bundler-cache: true`, runs `actions/configure-pages`, builds with `JEKYLL_ENV=production` and `JEKYLL_GITHUB_TOKEN`, runs `python3 scripts/check_site.py _site`, and uploads the Pages artifact. Job `deploy` runs only on `main` (push or dispatch) with `pages: write` and `id-token: write`, environment `github-pages`, using `actions/deploy-pages`. Concurrency group `pages`, no cancel in progress.
- [ ] **Step 2:** Add the `x86_64-linux` platform to the lockfile if missing (`bundle lock --add-platform x86_64-linux`) and confirm the lockfile resolves on Ruby 3.3 constraints (no gem with a `required_ruby_version` upper bound below 3.3).
- [ ] **Step 3:** Update `CLAUDE.md`. Theme is minimal-mistakes via `remote_theme`. Build is Jekyll 4 through `.github/workflows/pages.yml`. Remove the Minima and "automatic deployment" statements that are no longer true. Do not add i18n rules yet.
- [ ] **Step 4:** Verify `git ls-files | xargs grep -l "^lang: en"` returns nothing on this branch.
- [ ] **Step 5:** Commit `ci: deploy with GitHub Actions` and `docs: describe actual theme and build in CLAUDE.md`.

**After merge (needs the user):** switch Pages source to GitHub Actions (`gh api -X PUT repos/dongjangoon/dongjangoon.github.io/pages -f build_type=workflow`), run the workflow, and confirm the live site matches.

---

## PR 2 — `feature/i18n-english-locale`

### Task 4: Polyglot

**Files:**
- Modify: `Gemfile`, `Gemfile.lock`, `_config.yml`, `scripts/check_site.py`

**Interfaces:**
- Produces: `site.active_lang` (`"ko"` or `"en"`), `site.default_lang`, `site.languages` in Liquid. `check_site.py --i18n` checks.

- [ ] **Step 1:** Add the `--i18n` checks to `check_site.py`.
  - `check_en_tree(site)`. For every baseline path `p`, `en/p` exists.
  - `check_pagination(site)`. The number of `pageN` dirs under `site` equals the number under `site/en`.
  - `check_fallback(site)`. For a Korean post with no file in `_posts/en/`, the `<title>` of `en/<url>` equals the `<title>` of `<url>`.
  - `check_translated(site)`. For every file in `_posts/en/`, the `<title>` of `en/<url>` differs from `<url>` and the Korean page's title contains Hangul.
  - `check_listing_isolation(site)`. No English post title appears in the Korean `index.html`, `pageN/index.html`, or `archive/index.html`.
- [ ] **Step 2:** Run with `--i18n` against the Jekyll 4 build. Expected: FAIL (`en/` missing).
- [ ] **Step 3:** Add `jekyll-polyglot` to the Gemfile plugin group and to `plugins`, and add to `_config.yml`
  ```yaml
  languages: ["ko", "en"]
  default_lang: "ko"
  exclude_from_localization: ["assets", "sitemap.xml", "robots.txt"]
  parallel_localization: false
  ```
- [ ] **Step 4:** Build and run `check_site.py --i18n`. Expected: `check_en_tree`, `check_pagination`, `check_fallback`, and the parity checks pass. `check_translated` passes vacuously until Task 8.
- [ ] **Step 5:** Commit `feat: build Korean and English sites with polyglot`.

### Task 5: Language switch, `<html lang>`, hreflang

**Files:**
- Create: `_layouts/default.html`, `_includes/masthead.html` (both copied from minimal-mistakes 4.27.3, then edited)
- Modify: `assets/custom.css` if the switch needs spacing, `scripts/check_site.py`

- [ ] **Step 1:** Add checks.
  - `check_html_lang(site)`. `index.html` has `<html lang="ko"`, `en/index.html` has `<html lang="en"`.
  - `check_switch(site)`. In `en/index.html`, `en/categories/index.html`, and one `en/<post>/` page, the element with class `lang-switch` has an `href` equal to the same path without `/en`. In the Korean counterparts the `href` is the same path with `/en` prefixed. No `href` contains `/en/en/`.
  - `check_hreflang(site)`. Every checked page has `<link rel="alternate" hreflang="ko"` and `hreflang="en"` pointing at absolute URLs under `https://dongjangoon.github.io`.
- [ ] **Step 2:** Run. Expected: FAIL.
- [ ] **Step 3:** `_layouts/default.html`. Set `<html lang="{{ site.active_lang }}">`, add `{% I18n_Headers %}` after `head/custom.html`, and include the masthead with `{% include masthead.html %}` instead of `include_cached` (the switch link depends on the page).
- [ ] **Step 4:** `_includes/masthead.html`. After the nav loop, add one `<li class="masthead__menu-item">` holding `<a class="lang-switch">`. On the Korean site it links to `/en{{ page.url }}` with the text `EN`. On the English site it links to `{{ page.url }}` with the text `KO`. Wrap the `href` in polyglot's `{% static_href %}…{% endstatic_href %}` so it is not rewritten.
- [ ] **Step 5:** Build, run the checks. Expected: PASS. Open `/`, `/en/`, a post, and a paginated page in a browser at desktop and phone width and confirm the switch is visible and not pushed into the hidden menu on desktop.
- [ ] **Step 6:** Commit `feat: add language switch and hreflang`.

### Task 6: Sitemap and shared view counts

**Files:**
- Create: `sitemap.xml`
- Modify: `Gemfile`, `_config.yml` (remove `jekyll-sitemap`), `assets/js/firebase-analytics.js`, `scripts/check_site.py`

- [ ] **Step 1:** Add checks.
  - `check_sitemap(site)`. `sitemap.xml` exists once at the root and not under `en/`. It contains both `<loc>https://dongjangoon.github.io/about/</loc>` and `<loc>https://dongjangoon.github.io/en/about/</loc>`, and the number of `<loc>` entries is even.
  - `check_stats_key(repo)`. `assets/js/firebase-analytics.js` contains a function `normalizePath` and no remaining direct use of `window.location.pathname` outside it.
- [ ] **Step 2:** Run. Expected: FAIL.
- [ ] **Step 3:** Remove `jekyll-sitemap` and write `sitemap.xml` as a Liquid template with `layout: null`. For each page in `site.html_pages` and each post in `site.posts` that has no `sitemap: false`, emit one `<url>` per language in `site.languages` (`/…` for `ko`, `/en/…` for `en`). Skip `404.html` and pagination pages.
- [ ] **Step 4:** In `firebase-analytics.js` add `normalizePath(pathname: string): string`, which removes a leading `/en` segment (`/en/a/b/` → `/a/b/`, `/en/` → `/`, `/english/` unchanged), and use it wherever the slug or key is derived from `window.location.pathname`.
- [ ] **Step 5:** Build, run the checks. Expected: PASS. Run `normalizePath` on the three example inputs with `node -e` and confirm the outputs.
- [ ] **Step 6:** Commit `feat: single sitemap for both languages` and `fix: share post stats between languages`.

### Task 7: About pages

**Files:**
- Modify: `about.markdown`
- Create: `_pages/en/about.md`

- [ ] **Step 1:** Write `_pages/en/about.md` with `lang: en`, `permalink: /about/`, the same layout front matter as `about.markdown`, and the English draft from the spec's "영어 About 페이지" section. Link the two Open Source items to their GitHub issue and PR, and link the speculative decoding lines to `{% post_url 2026-11-21-speculative-decoding-benchmark-5070ti %}` and `{% post_url 2026-11-23-speculative-decoding-2-drafter-and-dtype %}` where relevant.
- [ ] **Step 2:** Rewrite `about.markdown` in Korean with the same sections, order, and facts as the English page. Keep "AI아키텍처 팀", "XX은행", "XXX 기관". Follow the CLAUDE.md writing rules.
- [ ] **Step 3:** Build. Confirm `/about/` is Korean and `/en/about/` is English, every number matches between the two pages and the CV-derived draft, and no client name appears other than LG CNS.
- [ ] **Step 4:** Commit `docs: refresh About and add English version`.

### Task 8: Translation checker and the KV cache routing series

**Files:**
- Create: `scripts/check_translation.py`, `_posts/en/2026-11-21-kv-cache-routing-1-prefix-cache-and-routing.md`, `_posts/en/2026-11-23-kv-cache-routing-2-go-proxy-vs-llm-d.md`, `_posts/en/2026-11-24-kv-cache-routing-3-cache-pressure-and-kv-offloading.md`
- Modify: `CLAUDE.md`

**Interfaces:**
- Produces: `python3 scripts/check_translation.py [file ...]`. With no arguments it checks every file in `_posts/en/`. Exit 1 on any error. Warnings do not fail.

- [ ] **Step 1:** Write `check_translation.py`. For each English post and its original `_posts/<same name>`:
  - error if the original is missing
  - error if `lang` is not `en`, or `date`, `categories`, `tags`, `layout` differ from the original
  - error if the AI notice block is not the first content after the front matter
  - error if the counts of fenced code blocks, headings per level, images, and table rows differ
  - error if any fenced code block that contains no Hangul in the original differs from the English file's block at the same index
  - error if Hangul remains anywhere in the English file
  - error if a line of prose ends with `:`
  - warning listing numeric tokens (`\d[\d.,]*%?`) whose multiset differs between the two files, outside code blocks
- [ ] **Step 2:** Run it on a copy of a Korean post placed in a temp `_posts/en/`-like path. Expected: errors for `lang`, the notice, and Hangul.
- [ ] **Step 3:** Translate the three posts, one at a time, per the Global Constraints. Translate from the Korean source as a technical blog post written in English, not sentence by sentence. Keep every claim, number, and section order. Keep `{% post_url %}` links and image paths unchanged.
- [ ] **Step 4:** Run `check_translation.py`. Expected: no errors. Resolve every numeric warning by reading both passages.
- [ ] **Step 5:** Build and run `check_site.py --i18n`. Expected: PASS including `check_translated` and `check_listing_isolation`.
- [ ] **Step 6:** Add an "English posts" section to `CLAUDE.md` with the rules from Global Constraints and the two check commands.
- [ ] **Step 7:** Commit one commit per post (`docs: add English version of KV cache routing part N`), then `test: add translation checker` and `docs: add English post rules to CLAUDE.md`.

---

## PR 3 and later

Each later PR translates one series by repeating Task 8 Steps 3 to 5, in this order. Speculative decoding (2), NVFP4 (4), SGLang (5), then the remaining posts newest first.
