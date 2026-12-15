# Build and maintain Map76

To use the map, [open Map76](https://map76.withlinda.dev/) or follow the [player guide](../README.md). To build or update the site, start in the repository root. Map76 uses Git tags for its own releases. The **Release** link in the app identifies the Mappalachia data, and **Game** identifies the Fallout 76 version.

## Build for Cloudflare Pages Free

GitHub Actions builds a static site for each release. The player's browser searches a compressed index and loads only the map tiles and pin blocks it needs. Your computer can be off after upload. [Cloudflare does not charge for static requests](https://developers.cloudflare.com/pages/functions/pricing/). Only the feedback board contacts the shared feedback service. The map works independently.

### Preview locally

On macOS or Linux, use Python **3.11 or newer** with SQLite **3.37 or newer**, plus **Node 24** and npm for the feedback build. Run these commands from the project root:

```sh
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
npm ci --prefix feedback
export MAP76_DATA="$PWD/data"
```

If you already have a verified local snapshot, skip the next command. Otherwise, download and check the current stable Mappalachia release:

```sh
.venv/bin/python -m map76.update
```

Build the site and serve **only** the generated folder. This is a production build. Its feedback page connects to the live service, even on your computer. Use the [local feedback preview](#test-feedback-locally) for test submissions.

```sh
.venv/bin/python -m map76.export
.venv/bin/python -m http.server 8080 --bind 127.0.0.1 --directory dist
```

Wait for **Static map ready in dist/**. Open **http://127.0.0.1:8080/** and try the [caps stash example](../README.md#find-a-caps-stash-near-flatwoods). Stop the preview with `Ctrl-C`. Opening `index.html` directly from Finder cannot load the search worker. Use a current browser with `DecompressionStream` support.

`dist/` is generated and ignored by Git. Keep personal files out of it: each successful export replaces the whole folder. The export reports file count, total bytes, largest file and compressed search size. It checks the [Pages Free limits](https://developers.cloudflare.com/pages/platform/limits/) of **20,000 files** and **25 MiB per file** before replacing the previous build. On a failed check, fix the error before publishing. Leave space for the private snapshots, SQLite temporary files, the last build and its replacement.

If the exporter reports **New site installed** with exit code `3`, the new `dist/` is in place but cleanup failed. Check the reported path and available disk space before the next build.

The exporter builds the isolated Astro project in `feedback/` into a new staging directory. It checks the two HTML pages, the board and form scripts, the stylesheet and imported files before replacing `dist/`. The release contains `feedback/index.html`, `feedback/privacy/index.html` and `feedback/_astro/`.

The checked-in wrapper, styles and theme use `astro-feedback-board@0.4.2`. `confirm-submissions.mjs` checks the receipt before clearing a draft. `protect-board.mjs` enables the forms after the client starts and keeps replies with the right thread. When upgrading, check both plugins and the generated file names in `map76/feedback.py`. Run the feedback tests before removing either plugin.

To test the actual export with Chrome and Playwright installed, run `MAP76_TEST_SITE=dist .venv/bin/python -m pytest -q`. The tests start a private file server, compare the exported site to your active SQLite snapshot and intercept feedback requests in Chrome.

### Test feedback locally

1. Use the existing local feedback Worker at `http://127.0.0.1:8787`. If it is stopped, follow **Run the local demo** in the shared feedback board's `skill.md` with Node 24.
2. In the [local dashboard](http://127.0.0.1:8787/admin#sites), create site `map76`, name `Map76`, or edit its existing card. Set **Origins** to `http://127.0.0.1:8000` for Flask. Add `http://127.0.0.1:4323` separated by a space for the Astro dev server. Select **Review all** for all three moderation settings, set **Approvals before trusting a device** to `0` and leave the site unpaused.
3. From the Map76 root, after installing the dependencies above, run:

   ```sh
   npm run build:local --prefix feedback
   .venv/bin/python -m flask --app 'map76.app:create_app()' run --host 127.0.0.1 --port 8000
   ```

4. Open [the map](http://127.0.0.1:8000/) and choose **Feedback**. Check that requests go to `127.0.0.1:8787` before submitting. In a private window, check that a new post and reply stay hidden until you approve each one in the local **Queue**. Check votes, status and team replies. In the original browser, check **Your posts** after opting in to **Remember this device**.

Repeat the local build after editing feedback files. For live editing, run `npm run dev --prefix feedback` and open [the board alone](http://127.0.0.1:4323/feedback/). Keep Flask running on port 8000 for **Back to map**. The ports have separate browser storage.

### Publish at map76.withlinda.dev

First check [data and artwork permissions](#checks-and-credits). An upload makes the generated records and tiles publicly downloadable, even before connecting your own domain. Keep the original database, archives and `data/` private.

**Before the first feedback release:** In [production Sites](https://feedback.withlinda.dev/admin#sites), register `map76` as `Map76` with the origin `https://map76.withlinda.dev` (no path or trailing slash). Use **Review all** for all three modes, automatic trust threshold `0`, and leave the site unpaused. Keep development origins out of production. The board is intended for the custom domain. Check the [feedback privacy notice](../feedback/src/pages/privacy.astro) before launch.

**Normal release:** Push your changes to `main`. Create a `vX.Y.Z` tag on that commit and publish it as the **latest** stable [GitHub release](https://github.com/withLinda/Map76/releases). A push, tag, draft or prerelease alone does not deploy the site.

Follow [Deploy Map76 to Cloudflare Pages](https://github.com/withLinda/Map76/actions/workflows/deploy.yml) in **Actions**. The workflow installs the tagged dependencies, checks the downloaded map data against its SHA-256, builds both parts and tests the export in Chrome. A separate job uploads only `dist/` to the `map76` project and compares `status.json` and `static/app.js` on both public domains with the build. After launch, open [Feedback](https://map76.withlinda.dev/feedback/) and check that the public list loads. The `GET /v1/sites/map76/feedback` response should be `200` with `Access-Control-Allow-Origin: https://map76.withlinda.dev`.

**Retry:** In that workflow, select **Run workflow** on `main`. Leave the deployment box unchecked to test the latest stable release. Check it to publish that release again. A failed build leaves the live site in place. If the final comparison fails, check both domains before retrying: the upload has already run.

**Credentials:** The GitHub `production` environment allows the `main` branch and `v*` tags. Keep `CLOUDFLARE_ACCOUNT_ID` and `CLOUDFLARE_API_TOKEN` in its environment secrets. For a replacement token, use [Account → Cloudflare Pages → Edit](https://developers.cloudflare.com/pages/how-to/use-direct-upload-with-continuous-integration/) for the account that owns `map76`.

**Manual fallback:** To publish a checked local build, run [Pages Direct Upload](https://developers.cloudflare.com/pages/get-started/direct-upload/) from the repository root. The dashboard's drag-and-drop upload only accepts 1,000 files.

```sh
npx wrangler@4.173.1 pages deploy dist --project-name=map76 --branch=main
```

Check [the Pages site](https://map76.pages.dev/) and [the custom domain](https://map76.withlinda.dev/). Compare `/status.json` with `dist/status.json`, then test a search, an indoor map and **Show entrance**.

**First-time setup for a separate site:** Use a current Node.js LTS and the Cloudflare Free plan. Sign in with `npx wrangler@4.173.1 login`. Create a Pages project with `npx wrangler@4.173.1 pages project create YOUR_PROJECT --production-branch=main`. Replace `YOUR_PROJECT` and the `--project-name` value in the deploy command with your own project name.

In **Workers & Pages**, open the Pages project, then **Custom domains**. Add your subdomain [before adding the DNS record](https://developers.cloudflare.com/pages/configuration/custom-domains/). At Namecheap, use **Advanced DNS → Host Records → Add New Record**. Choose **CNAME Record**, the host label, the assigned production hostname (without `https://`) and TTL **Automatic**. The existing Map76 record is `map76` → `map76.pages.dev`. Leave nameservers, the root site and mail records as they are.

### Refresh or roll back

The [release workflow](../.github/workflows/deploy.yml) pins the Mappalachia archive separately from the Map76 version. To change the public data, review the new archive, update `DATA_TAG` and `DATA_SHA256` together on `main`, then publish a new Map76 release. A fresh GitHub runner builds only that snapshot.

For a local refresh, run `.venv/bin/python -m map76.update`, then `.venv/bin/python -m map76.export` with the same data and output directories. Test locally before using the [manual fallback](#publish-at-map76withlindadev). An import alone does not update the public site.

The export keeps the previous local build's map version available for open tabs. Keep both source snapshots in `data/`. Tabs older than that can reload to switch versions. To restore a live site quickly, select **Rollback to this deployment** on a previous [Pages production deployment](https://developers.cloudflare.com/pages/configuration/rollbacks/). To restore the local snapshot too, see [rollback commands](#updates-scheduling-and-rollback).

## Optional: start the Flask version on macOS

Use Python **3.11 or newer** with SQLite **3.37 or newer**. The commands below use Python 3.12. If needed, install it with `brew install python@3.12`.

```sh
python3.12 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python -c 'import sqlite3; print(sqlite3.sqlite_version)'
export MAP76_DATA="$PWD/data"
.venv/bin/python -m flask --app 'map76.app:create_app()' run --host 127.0.0.1 --port 8000
```

Open **http://127.0.0.1:8000/**. Press `Ctrl-C` in the terminal to stop the server. The map works without Node. For the board, follow [Test feedback locally](#test-feedback-locally). Flask serves the separate `feedback/dist/` build. Without it, the feedback route returns `503`.

This checkout can use the snapshot already in `data/`. On a fresh checkout, the page will say **Map unavailable**. In a second terminal at the repository root, import the latest stable release:

```sh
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

Use the Gunicorn command for production. To serve the board, run `npm ci --prefix feedback` and `npm run build --prefix feedback` with Node 24 before starting Gunicorn. Register the actual HTTPS origin in the shared service. For an always-on service, configure your process supervisor with working directory `/srv/map76`, environment `MAP76_DATA=/var/lib/map76`, the same account, and executable `/srv/map76/.venv/bin/gunicorn` with the arguments above. Each worker has its own decoded-image and tile caches; account for that memory before increasing the worker count.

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
# macOS: replace /path/to/Map76 with the absolute path to your checkout.
20 3 * * * cd /path/to/Map76 && MAP76_DATA="$PWD/data" .venv/bin/python -m map76.update >> "$HOME/Library/Logs/map76-update.log" 2>&1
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

On macOS, run the same offline-import and rollback commands from the repository root. Skip `cd /srv/map76` and use `export MAP76_DATA="$PWD/data"` instead of the Linux data path. Retain older snapshots for open tabs and rollback. Use the updater rather than editing `active.json` or deleting a damaged directory. Same-ID repair requires a filesystem with atomic directory exchange. If unavailable, roll back to a healthy snapshot or import into a new private data directory and point the service there.

Exit `0` means the selection completed. Exit `1` means update failed before selection; fix the reported error and retry. Exit `2` means invalid arguments. Exit `3` means the selection changed but final sync or cleanup failed: check the reported ID, disk space and filesystem, then retry. After a sync error the change may not survive a power loss.

## Search and map behavior

- Search by display name, editor ID or placement label. A blank search browses groups. **Search area** also opens that space even if it has no matching objects. Cells with the same name show their separate IDs.
- Results come in pages of 50 groups. Selecting a group draws up to 500 pins on a canvas. **Next pins** replaces that page; it does not download the whole group. The pin list offers the same placements as the map, including points at identical XY positions.
- Each space uses its own calibration. If a background is missing or fails to load, the map draws a labeled coordinate grid. Z is height in game units; the atlas does not assign floor numbers.
- Entrances use the recorded outdoor door positions. If no direct door is recorded, the atlas says so. It does not guess a route through another interior.

## Checks and credits

From the project root, run `.venv/bin/python -m pytest -q tests/test_update.py tests/test_api.py` for the importer and HTTP tests. For the full suite, install **Google Chrome**, the Node dependencies above and the Python browser driver:

```sh
.venv/bin/python -m pip install playwright
.venv/bin/python -m pytest -q
```

`tests/test_browser.py` starts a local server on a free port and imports temporary test ZIPs. It uses the installed stable Chrome channel. It does not touch the real snapshot. If Playwright is absent, pytest skips the browser module.

**Data and artwork:** This is an unofficial atlas. [AHeroicLlama / Mappalachia](https://github.com/AHeroicLlama/Mappalachia) provides the data. Mappalachia’s [GPLv3 software license and disclaimer](https://github.com/AHeroicLlama/Mappalachia#licensing) do not establish a right to publish Fallout 76 records, illustrated map art or interior renders. Establish permission or another legal basis for each use before public launch. A grid can replace uncleared art only if publishing the records is also cleared. See the [research and sources](../reports/Mappalachia%20on%20the%20web.md).

**Map library:** [Leaflet 1.9.4](https://leafletjs.com/) is bundled locally with its [BSD-2-Clause license](../map76/static/vendor/leaflet/LICENSE). Git excludes the private snapshots and generated site. The README screenshots show the published map.
