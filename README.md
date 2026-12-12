# Map 76 · Appalachian field atlas

Search for a Fallout 76 object and see where Mappalachia recorded it, outdoors or inside a building. Players need only a browser. The map shows enabled, direct placements in one game version. A pin does not mean that an item is available in a live game.

**Try it:** Search **caps stash** with **All spaces** selected. Choose `LPI_Loot_CapsStash_Tin` in **Vault-Tec Ag Research Center**. Tap a pin or use **Select a pin** to read its placement ID and height. **Show entrance** opens the linked door on the outdoor map. **Return indoors** restores the indoor view. On a phone, **Hide panel** gives the map more room without losing the search.

## Build for Cloudflare Pages Free

The public version runs entirely from static files. Python prepares the data on your computer. The player's browser searches a compressed index and loads only the map tiles and pin blocks it needs. Your computer can be off after upload. [Cloudflare does not charge for static requests](https://developers.cloudflare.com/pages/functions/pricing/). The site uses no Pages Functions, online database or storage subscription.

### Preview locally

On macOS or Linux, use Python **3.11 or newer** with SQLite **3.37 or newer**. Run these commands from the project root:

```sh
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
export MAP76_DATA="$PWD/data"
```

If you already have a verified local snapshot, skip the next command. Otherwise, download and check the current stable Mappalachia release:

```sh
.venv/bin/python -m map76.update
```

Build the site and serve **only** the generated folder:

```sh
.venv/bin/python -m map76.export
.venv/bin/python -m http.server 8080 --bind 127.0.0.1 --directory dist
```

Wait for **Static map ready in dist/**. Open **http://127.0.0.1:8080/** and try the lookup above. Stop the preview with `Ctrl-C`. Opening `index.html` directly from Finder cannot load the search worker. Use a current browser with `DecompressionStream` support.

`dist/` is generated and ignored by Git. Keep personal files out of it: each successful export replaces the whole folder. The export reports file count, total bytes, largest file and compressed search size. It checks the [Pages Free limits](https://developers.cloudflare.com/pages/platform/limits/) of **20,000 files** and **25 MiB per file** before replacing the previous build. On a failed check, fix the error before publishing. Leave space for the private snapshots, SQLite temporary files, the last build and its replacement.

If the exporter reports **New site installed** with exit code `3`, the new `dist/` is in place but cleanup failed. Check the reported path and available disk space before the next build.

To test the actual export with Chrome and Playwright installed, run `MAP76_TEST_SITE=dist .venv/bin/python -m pytest -q`. The test starts a private file server and compares the exported site to your active SQLite snapshot.

### Publish at map76.withlinda.dev

First check [data and artwork permissions](#checks-and-credits). An upload makes the generated records and tiles publicly downloadable, even before connecting your own domain. Keep the original database, archives and `data/` private.

1. Use the **Free** plan and [Pages Direct Upload](https://developers.cloudflare.com/pages/get-started/direct-upload/) with Wrangler and a current Node.js LTS. The dashboard's drag-and-drop upload only accepts 1,000 files. Run the following once, replacing `map76` with an available project name if necessary:

   ```sh
   npx wrangler login
   npx wrangler pages project create map76 --production-branch=main
   ```

2. To publish a checked build, run `npx wrangler pages deploy dist --project-name=map76 --branch=main`. Use the project name from step 1. Check the assigned `*.pages.dev` address and test a search, an indoor map and **Show entrance**.
3. In **Workers & Pages**, open the Pages project, then **Custom domains**. Add `map76.withlinda.dev` [before adding the DNS record](https://developers.cloudflare.com/pages/configuration/custom-domains/).
4. In Namecheap, open **Domain List → withlinda.dev → Manage → Advanced DNS → Host Records → Add New Record**. Choose **CNAME Record**, host `map76`, value the assigned production hostname (for example `map76.pages.dev`, without `https://`), TTL **Automatic**. Save. Leave nameservers, the root site and mail records as they are.
5. Once Pages shows the domain as active, verify `https://map76.withlinda.dev/` and `/status.json` over HTTPS.

### Refresh or roll back

Run `.venv/bin/python -m map76.update`, then `.venv/bin/python -m map76.export` with the same data and output directories. Test locally and repeat the upload in step 2. An import alone does not update the public site.

The export keeps the previous local build's map version available for open tabs. Keep both source snapshots in `data/`. Tabs older than that can reload to switch versions. To restore a live site quickly, select **Rollback to this deployment** on a previous [Pages production deployment](https://developers.cloudflare.com/pages/configuration/rollbacks/). To restore the local snapshot too, see [rollback commands](#updates-scheduling-and-rollback).

## Optional: start the Flask version on macOS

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

## Optional: Linux host for Flask

For the Python API, use an always-on Linux machine with a persistent local POSIX filesystem that supports locks, atomic rename and directory sync. Allow space for the retained snapshots **plus** the staged release ZIP, its extracted snapshot and SQLite temporary files. For scale, release `2.1.1.0` had a 719,094,046-byte ZIP and uses roughly 1 GiB after import. Snapshots are not pruned automatically.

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
