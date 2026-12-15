# Map76 Feedback Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Give Map76 players a moderated public board, linked from the map.

**Architecture:** Build only `/feedback/` and its privacy page with Astro. Python validates the generated files before publishing them with the map. Flask serves a separate build of these pages.

**Tech Stack:** Python 3.11+, Flask, pytest, Chrome Playwright, Node 24, Astro, GitHub Actions.

**Spec:** [Map76 public feedback](../specs/2026-12-15-map76-feedback-design.md)

## Global Constraints

- English, app `Map76`, site `map76`, `astro-feedback-board@0.4.2`, shared wrapper, theme, styles and `confirmSubmissions()`.
- Use `http://127.0.0.1:8787` locally and `https://feedback.withlinda.dev` in production. Use only the public API in Map76.
- Keep private data out of the site. Include all assets within 20,000 files and 25 MiB per file.
- Keep the reference checkout read-only. Test submissions and moderation only locally. No release or production changes.

## Review Focus

1. A broken confirmation must preserve a saved draft.
2. Narrow phones must fit the logo, both actions and board controls.
3. A missing or linked asset must not replace a good export.
4. Missing feedback files must not stop Flask from serving the map.
5. An exported page must load its scripts and styles from the published paths without posting to production.

---

### Task 1: Feedback pages and navigation

**Files:** `map76/static/{index.html,style.css,brand.css,logo.svg}`, `map76/assets.py`, `.gitignore`, `feedback/{package.json,package-lock.json,astro.config.mjs,confirm-submissions.mjs,LICENSE}`, `feedback/src/{board/,Layout.astro,pages/index.astro,pages/privacy.astro}`, `tests/test_feedback.py`.

**Interfaces:** `npm ci --prefix feedback`; `npm run build --prefix feedback -- --outDir <directory>` produces `index.html`, `privacy/index.html` and `_astro/` assets rooted at `/feedback/`. `npm run build:local --prefix feedback` targets the local Worker for Flask. `npm run dev --prefix feedback` uses the local Worker.

- [ ] Write `test_feedback_navigation` and `test_failed_receipt_keeps_draft` using Chrome, the actual build and intercepted public requests. Serve shared `/static/` assets and assert:
  ```python
  assert page.get_by_role("link", name="Feedback").get_attribute("href") == "/feedback/"
  assert page.locator("[data-afb-board]").get_attribute("data-site") == "map76"
  assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
  assert editor.input_value() == draft  # after HTTP 201 with no ID, then reload
  ```
- [ ] Run `.venv/bin/python -m pytest -q tests/test_feedback.py`; expect missing feedback build or link.
- [ ] Copy the licensed shared sources and configure Astro with `base: "/feedback/"`, the receipt plugin and explicit local build mode. Lock dependencies.
- [ ] Share the existing header styles and SVG. Add **Feedback**, **Back to map**, the suggested introduction, a single board heading and the linked privacy page. Cover all data, retention and deletion points in the guide. Set Map76 theme variables for both appearances.
- [ ] Repeat the tests at phone and desktop widths; expect passing navigation, privacy, error and recovery checks.
- [ ] Commit the board, shared branding and tests as `feat: add the Map76 feedback board and privacy page`.

### Task 2: Python export and Flask

**Files:** `map76/feedback.py`, `map76/export.py`, `map76/app.py`, `tests/test_feedback.py`, `tests/test_export.py`.

**Interfaces:** `build_feedback(destination: Path) -> None` runs the Task 1 production build into a fresh directory. `public_files(directory: Path) -> set[str]` validates expected relative names, file types and references for both servers. Flask reads `feedback/dist/`.

- [ ] Add `test_failed_feedback_export` and `test_flask_feedback_files`. Assert for failed builds, empty, unexpected, missing and linked files, and Flask with and without its build:
  ```python
  assert (output / "status.json").read_bytes() == previous
  assert client.get("/").status_code == 200
  assert client.get("/feedback/package.json").status_code == 404
  assert client.get("/feedback/").status_code == (200 if ready else 503)
  ```
- [ ] Run `.venv/bin/python -m pytest -q tests/test_feedback.py tests/test_export.py`; expect missing integration.
- [ ] Implement the interfaces. Run Astro inside the existing export transaction before `check_limits`. Propagate failures as export errors. Serve only validated files through Flask; keep the map available without a board build.
- [ ] Repeat the tests; verify old output and private snapshot protections.
- [ ] Commit as `feat: include validated feedback files in exports and Flask`.

### Task 3: Release checks and local verification

**Files:** `.github/workflows/deploy.yml`, `tests/test_pages_real.py`, `docs/maintenance.md`, `output/playwright/` (local captures).

**Interfaces:** `MAP76_TEST_SITE=dist` checks the release artifact from Task 2. Test real submissions at `http://127.0.0.1:8000/feedback/` only.

- [ ] Add `test_exported_feedback` using `static_server` and intercept the live endpoint in Chrome. Check local asset responses, board rendering and **Back to map**:
  ```python
  assert board.get_attribute("data-endpoint") == "https://feedback.withlinda.dev"
  assert not failed_assets
  assert page.url == url + "/"
  ```
- [ ] Run the new test on the old export; expect the feedback link to be missing.
- [ ] Install Node 24 and locked dependencies in the build job. Keep release guards and the separate upload. Document development, Flask, privacy, registration and publishing.
- [ ] Verify a clean production export with `.venv/bin/python -m map76.export` and `MAP76_TEST_SITE=dist .venv/bin/python -m pytest -q`. Expect the artifact, map and board checks to pass.
- [ ] Register the local origin in the local dashboard with **Review all**, trust threshold `0`, unpaused. Test both visitors, another app, moderation, votes, replies, team status, device history, privacy, layout, keyboard use and draft recovery per the spec. Capture both screen sizes.
- [ ] Commit the release checks and documentation as `ci: build and check feedback in Map76 releases`. Report results and the owner's remaining setup.
