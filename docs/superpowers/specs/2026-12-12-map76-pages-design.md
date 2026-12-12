# Map76 on Cloudflare Pages Free

## Goal

Give Fallout 76 players the current map at `https://map76.withlinda.dev` with **$0 in new hosting costs**. Keep the source open, the interface familiar, and the existing Namecheap DNS and mail setup. After upload, the site must work while the maintainer's computer is off.

## One local build, no hosted application

Keep the existing Python importer, checksums, verified snapshots and rollback. Add a local exporter that reads a verified snapshot and builds a static site in an ignored output directory. Keep Flask available for local use and as a reference for tests. The deployed browser uses plain files, with no Flask server, Pages Functions, R2, D1 or external runtime services. [Static requests are free and unlimited](https://developers.cloudflare.com/pages/functions/pricing/). Server-side search would introduce a daily request quota.

Build into a fresh staging directory. Include only the app, bundled Leaflet and its license, a version pointer, and generated map assets. Never copy the database, release archive, original images, or source tree into the site. Include a real 404 page so a missing data file does not return the app shell. Reject incomplete builds or builds above the [Pages Free limits](https://developers.cloudflare.com/pages/platform/limits/) of 20,000 files and 25 MiB per file. Report file count, total size, largest file, and search download size before replacing the last good export.

## Player experience

- Keep the current interface and controls. Open the map without waiting for the full search index. Load a compact index once per version in a browser background thread. Match the current search by name, editor ID or label, including ordered words, special characters, area filters and blank searches. Preserve order, totals, lock levels, labels and 50-group pages. Ignore stale replies and allow retry after failures.
- Store enabled placements in small blocks, ordered by group and placement ID. Each group identifies its range. Only fetch blocks needed for the requested page of up to 500 pins, including pages that cross a block boundary. Keep exact IDs, coordinates and height. Keep landmarks, actual outdoor entrances, return indoors, the grid fallback, phone gestures and accessible pin selection.
- Export the full 4,096-pixel artwork as JPEG tiles. Use 256-pixel tiles for Appalachia (341 across five levels) and 1,024-pixel tiles for each interior (21 across three levels). Adjust Leaflet's native zoom for interiors without changing coordinates or cropping. This gives 4,751 tiles for the current 211 images, instead of 71,951. No browser downloads the whole map collection.

## Updates and publishing

Keep related files under one versioned path per snapshot and format. An open tab uses that version for all lookups. Include the previous version on update so open tabs still work. If an older version is gone, offer a reload rather than mixing releases. Keep the last good build on failure. Document rebuilding after an import, testing locally and rolling back.

Use [Wrangler Direct Upload](https://developers.cloudflare.com/pages/get-started/direct-upload/) for the generated directory. The dashboard's drag-and-drop limit is 1,000 files. Add `map76.withlinda.dev` in Pages first, then set the Namecheap `map76` CNAME to the assigned `*.pages.dev` hostname ([instructions](https://developers.cloudflare.com/pages/configuration/custom-domains/)). Upload and DNS changes are separate launch decisions. Generated files are publicly readable once deployed; confirm rights for the game records and artwork as noted in the project README before uploading.

## Acceptance checks

Compare exported results to the SQLite queries using fixtures and the current real release. Check full counts, paging, missing artwork, bad inputs, failed requests, and version changes. Serve the export with a plain file server and test desktop and phone lookups, zoom, pin alignment and entrance navigation. Verify that the browser loads no API routes or placement blocks before selection. Measure the real build against the free limits and report results locally.
