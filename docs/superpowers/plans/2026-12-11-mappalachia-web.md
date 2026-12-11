# Mappalachia Web Implementation Plan

> **For agentic workers:** Use subagent-driven-development or executing-plans to implement the approved plan task by task.

**Goal:** Search direct Fallout 76 placements and open the correct outdoor or indoor map on a desktop or phone.

**Architecture:** A host imports stable Mappalachia releases into immutable local directories. A Python web service exposes small, versioned queries and cached tiles. A Leaflet client uses one flat map at a time.

**Tech stack:** Python, Flask, SQLite, Pillow, Leaflet 1.9.4, HTML/CSS/JavaScript, pytest.

**Spec:** [Public location lookup](../specs/2026-12-11-mappalachia-web-design.md).

## Global constraints

- No visitor import, Windows program, raw database download, or live game connection.
- Serve locations from their own space, and switch the database and maps together.
- Keep release data private on disk, outside Git. No public deployment in this task.

## Review focus

- Updates with unchanged game version but different archive contents.
- Concurrent or interrupted updates and old browser sessions.
- Two cells share a name; one lacks a floor image or a direct outdoor door.
- An unnamed object has a multiword editor ID; several groups share its base ID.
- Large result sets, off-diagonal tiles, and a player switching spaces while a request is pending.

### Task 1: Import and select a validated release

**Files:** `map76/snapshots.py`, `map76/update.py`, `tests/conftest.py`, `tests/test_update.py`, `requirements.txt`, `.gitignore`.

**Interface:** `python -m map76.update` fetches a stable ZIP; `--archive PATH --sha256 HEX --tag TAG` imports a local copy; `--rollback ID` selects a prior verified snapshot. `MAP76_DATA` selects storage. Store `active.json` with `{id}`; store `snapshots/<id>/manifest.json`, `map.db` and `images/<decimal-space-id>.jpg` below it. Manifest includes `id`, `release`, `gameVersion`, `importedAt`, `archiveSha256`, and provenance/count information. Snapshot IDs are hex archive digests. Only completed directories are selectable.

- [ ] Create a small ZIP fixture in the upstream schema. Include two spaces, multiple direct groups, outdoor/indoor stash and linked door, one deliberately missing interior image. Test success, digest failure, bad schema/calibration, repeat import, same game version with changed data, failed update preserving active ID, and rollback.
- [ ] Run `python -m pytest tests/test_update.py`; see the unimplemented import fail.
- [ ] Implement stable-release selection, streamed download and digest validation, staged extraction by known member names, SQLite and image validation, serialized updates, atomic selection, retry and rollback. Add an index to a working copy if needed for query performance. Never run files in the archive.
- [ ] Run the import tests; expect all green. Commit only source, config and tests.

### Task 2: Serve versioned search results and map tiles

**Files:** `map76/app.py`, `map76/queries.py`, `map76/tiles.py`, `tests/test_api.py`.

**Interface:** `create_app(data_dir=None)` serves `/api/status` with `{ready, id, release, gameVersion}` when ready. `/api/<id>/spaces` lists `{id,name,editor,world,cx,cy,range,image}`. `/search?q=&space=&offset=` beneath that version returns `{items,more}`; each item has `{space,base,label,lock,name,editor,category,count}`. `/points?space=&base=&lock=&label=&offset=` returns `{items,more}`, points `{id,x,y,z}`. `/context/<space>` returns `{landmarks,entrances}`; landmarks have `{name,x,y}`, entrances have `{id,space,x,y,z}` in the outdoor world leading to the selected interior. `/tiles/<space>/<z>/<x>/<y>.jpg` provides bounded 256-pixel square tiles at levels 0–4; use per-space image files from Task 1.

- [ ] Add HTTP tests using Task 1's fixture for pagination, null/empty locks, literal LIKE wildcards, unnamed items, duplicate space names, old snapshot access, invalid inputs, missing data, coordinate-grid fallback and tile orientation.
- [ ] Run `python -m pytest tests/test_api.py`; confirm endpoints are absent.
- [ ] Implement the API with parameterized queries, a read-only connection per request, strict input bounds, and cached Pillow tiles. Return structured errors; keep active metadata uncached and key caches by snapshot.
- [ ] Run `python -m pytest`; expect no failures. Commit API and tests.

### Task 3: Build and exercise the player-facing map

**Files:** `map76/static/index.html`, `map76/static/app.js`, `map76/static/style.css`, local Leaflet distribution and license, `README.md`, browser smoke check.

**Interface:** Serve the site at `/`. Fetch `/api/status` once on entry; keep that snapshot ID through a lookup. Use `CRS.Simple` with native zoom 4. On a native 4096-square image, project with `u=2048+(x-cx)*4096/range`, `v=2048-(y-cy)*4096/range`. For numeric input from an operator, show an actionable status rather than presenting an empty game map as working.

- [ ] Add a browser smoke scenario for a search on desktop and at phone width: select the interior stash, show its entrance, return indoors, inspect a pin and switch to the outdoor result.
- [ ] Run it against the fixture-backed server; confirm the missing browser surface causes failure.
- [ ] Implement the map, space picker, search and pagination, keyboard/touch pin selection, mobile panel, image fallback, honest loading/empty/error states, credits and versions. Ignore stale responses. Document install, local start, public host requirements, scheduled/manual import and rollback.
- [ ] Run unit and browser checks; inspect the map on desktop and at phone width. Try a real release import and record exactly what was verified; do not label a sample or partial file a completed import.
- [ ] Commit source and documentation. Review the full branch against the spec before handoff.
