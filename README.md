# Map 76 · Appalachian field atlas

Search for a Fallout 76 object and see where Mappalachia recorded it, outdoors or inside a building. Players need only a browser. The map shows enabled, direct placements in one game version. A pin does not mean that an item is available in a live game.

**Try it:** Search **caps stash** with **All spaces** selected. Choose `LPI_Loot_CapsStash_Tin` in **Vault-Tec Ag Research Center**. Tap a pin or use **Select a pin** to read its placement ID and height. **Show entrance** opens the linked door on the outdoor map. **Return indoors** restores the indoor view. On a phone, **Hide panel** gives the map more room without losing the search.

## Start on macOS

Use Python **3.11 or newer** with SQLite **3.37 or newer**. The commands below use Python 3.12. If needed, install it with `brew install python@3.12`.

```sh
cd /Users/linda/Documents/DEV/Map76-web
python3.12 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python -c 'import sqlite3; print(sqlite3.sqlite_version)'
export MAP76_DATA="$PWD/data"
.venv/bin/python -m flask --app 'map76.app:create_app()' run --host 127.0.0.1 --port 8000
```

Open **http://127.0.0.1:8000/**. Press `Ctrl-C` in the terminal to stop the server. On another Mac, change the `cd` path to your checkout. There is no frontend build or CDN dependency.

This checkout can use the snapshot already in `data/`. On a fresh checkout, the page will say **Map unavailable**. In a second terminal, import the latest stable release:

```sh
cd /Users/linda/Documents/DEV/Map76-web
MAP76_DATA="$PWD/data" .venv/bin/python -m map76.update
```

Wait for `Active snapshot: …`, then reload the page. `curl -fsS http://127.0.0.1:8000/api/status` shows the selected archive ID, Mappalachia release and game version.

## Linux host

Use an always-on Linux machine with a persistent local POSIX filesystem that supports locks, atomic rename and directory sync. Static hosting alone cannot run the Python API. Allow space for the retained snapshots **plus** the staged release ZIP, its extracted snapshot and SQLite temporary files. For scale, release `2.1.1.0` had a 719,094,046-byte ZIP and uses roughly 1 GiB after import. Snapshots are not pruned automatically.

The following example uses Debian 12, with the checkout at `/srv/map76`. Run the service and updater as the **same unprivileged account**. The commands assume that account can write `.venv` in the checkout; `sudo` is only for host setup.

```sh
sudo apt-get install python3 python3-venv
sudo install -d -m 0700 -o "$(id -un)" -g "$(id -gn)" /var/lib/map76
cd /srv/map76
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt gunicorn
.venv/bin/python -c 'import sys, sqlite3; print(sys.version, sqlite3.sqlite_version)'
export MAP76_DATA=/var/lib/map76
.venv/bin/python -m map76.update
.venv/bin/gunicorn --bind 127.0.0.1:8000 --workers 1 --threads 4 'map76.app:create_app()'
```

Use the Gunicorn command for production. For an always-on service, configure your process supervisor with working directory `/srv/map76`, environment `MAP76_DATA=/var/lib/map76`, the same account, and executable `/srv/map76/.venv/bin/gunicorn` with the arguments above. Each worker has its own decoded-image and tile caches; account for that memory before increasing the worker count.

For public access, choose a host URL or domain and finish the rights check below. Configure an HTTPS reverse proxy to forward **all paths** to `127.0.0.1:8000`. Only the proxy should listen publicly. Do not configure a public file server for the checkout or `/var/lib/map76`. Keep `/api/status` uncached; successful snapshot-specific API and tile URLs are immutable. Visit `/` and check `/api/status` through the proxy.

## Updates, scheduling and rollback

**Manual update on Linux:**

```sh
cd /srv/map76
export MAP76_DATA=/var/lib/map76
/srv/map76/.venv/bin/python -m map76.update
```

The updater selects a stable `Mappalachia.zip` from [upstream releases](https://github.com/AHeroicLlama/Mappalachia/releases). It excludes drafts, prereleases, PTS and Spotlight. It checks the published SHA-256, validates the database and images in staging, then changes the active selection. Open tabs keep their original snapshot for search, pins, doors and tiles. New visits use the new selection. A server restart is not needed.

**Daily check:** If your publication rights cover new releases, add the appropriate line to the service account’s `crontab -e`. This runs at 03:20 in the cron host’s local time. Each line sets its own working directory, executable, data directory and log path. On macOS the Mac must be awake at the scheduled time.

```cron
# Linux
20 3 * * * cd /srv/map76 && MAP76_DATA=/var/lib/map76 /srv/map76/.venv/bin/python -m map76.update >> /var/lib/map76/update.log 2>&1
```

```cron
# Linda's Mac
20 3 * * * cd /Users/linda/Documents/DEV/Map76-web && MAP76_DATA="$PWD/data" .venv/bin/python -m map76.update >> "$HOME/Library/Logs/map76-update.log" 2>&1
```

**Import a downloaded stable ZIP, or repair its snapshot:** Obtain the expected digest from the stable release’s trusted asset metadata. The following values apply **only** to the complete `2.1.1.0` ZIP. Use the real path to your archive.

```sh
cd /srv/map76
export MAP76_DATA=/var/lib/map76
.venv/bin/python -m map76.update --archive "$HOME/Downloads/Mappalachia.zip" \
  --tag 2.1.1.0 --sha256 c89d383eeabb5a8674d8fe85876b35caba24e6a067bca0d11d84b10b0fc63854
```

**Roll back:** Pause the scheduled job first so it does not select the newer release again. List the installed snapshots, then enter the full ID of the one to restore. The listing reports each missing or invalid manifest and continues. Rollback verifies the selected snapshot’s data before activating it.

```sh
cd /srv/map76
export MAP76_DATA=/var/lib/map76
.venv/bin/python - <<'PY'
import sys
from map76.snapshots import data_root, read_manifest
from map76.update import validate_manifest

root = data_root()
for directory in sorted((root / "snapshots").glob("*")):
    try:
        info = read_manifest(root, directory.name)
        validate_manifest(info, directory.name)
    except (OSError, ValueError, TypeError, KeyError) as error:
        print(f"Skipping {directory.name}: {error}", file=sys.stderr)
        continue
    print(info["id"], info["release"], info["gameVersion"], info["importedAt"])
PY
printf 'Snapshot ID to restore: '
read -r snapshot_id
.venv/bin/python -m map76.update --rollback "$snapshot_id"
curl -fsS http://127.0.0.1:8000/api/status
```

On macOS, use the same offline-import and rollback commands with `cd /Users/linda/Documents/DEV/Map76-web` and `export MAP76_DATA="$PWD/data"`. Retain older snapshots for open tabs and rollback. Use the updater rather than editing `active.json` or deleting a damaged directory. Same-ID repair requires a filesystem with atomic directory exchange. If unavailable, roll back to a healthy snapshot or import into a new private data directory and point the service there.

Exit `0` means the selection completed. Exit `1` means update failed before selection; fix the reported error and retry. Exit `2` means invalid arguments. Exit `3` means the selection changed but final sync or cleanup failed: check the reported ID, disk space and filesystem, then retry. After a sync error the change may not survive a power loss.

## Search and map behavior

- Search by display name, editor ID or placement label. A blank search browses groups. **Search area** also opens that space even if it has no matching objects. Cells with the same name show their separate IDs.
- Results come in pages of 50 groups. Selecting a group draws up to 500 pins on a canvas. **Next pins** replaces that page; it does not download the whole group. The pin list offers the same placements as the map, including points at identical XY positions.
- Each space uses its own calibration. If a background is missing or fails to load, the map draws a labeled coordinate grid. Z is height in game units; the atlas does not assign floor numbers.
- Entrances use the recorded outdoor door positions. If no direct door is recorded, the atlas says so. It does not guess a route through another interior.

## Checks and credits

From the project root, run `.venv/bin/python -m pytest -q tests/test_update.py tests/test_api.py` for the importer and HTTP tests. For the full suite, install **Google Chrome** and the optional Python browser driver:

```sh
.venv/bin/python -m pip install playwright
.venv/bin/python -m pytest -q
```

`tests/test_browser.py` starts a local server on a free port and imports temporary test ZIPs. It uses the installed stable Chrome channel. It does not touch the real snapshot. If Playwright is absent, pytest skips the browser module.

**Data and artwork:** This is an unofficial atlas. [AHeroicLlama / Mappalachia](https://github.com/AHeroicLlama/Mappalachia) provides the data. Mappalachia’s [GPLv3 software license and disclaimer](https://github.com/AHeroicLlama/Mappalachia#licensing) do not establish a right to publish Fallout 76 records, illustrated map art or interior renders. Establish permission or another legal basis for each use before public launch. A grid can replace uncleared art only if publishing the records is also cleared. See the [research and sources](reports/Mappalachia%20on%20the%20web.md).

**Map library:** [Leaflet 1.9.4](https://leafletjs.com/) is bundled locally with its [BSD-2-Clause license](map76/static/vendor/leaflet/LICENSE). Generated game data and artwork are private and excluded from Git.
