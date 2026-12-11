# Mappalachia web: public location lookup

## What a player can do

Open one URL on a phone or desktop, search for an object such as `caps stash`, and see where it is recorded. No Windows app, login, or visitor download of the game database is needed. The first release covers direct placements in Appalachia **and interiors**. The map is a reference for a particular game version, not a live inventory.

Search matches an object's name, editor ID, or placement label, including records with no display name. Results identify the object and the space, count matching placements, and distinguish results with different labels or lock levels. Initially disabled placements are excluded. Players can limit results to a space. Keep distinct space IDs even when two interiors have the same name. The first release does not expand container contents, scrap recipes, or weighted spawns.

Selecting a result opens the correct map. On a desktop the results sit beside the map. On a phone the player can collapse results, pan, pinch to zoom, select a pin, and reopen the list without losing the search. Pins expose the placement ID and height, with an accessible text alternative. A space selector allows players to browse without first knowing an item name.

## Maps and doors

Use upstream's illustrated Appalachia map and the top-down interior images from the release where available for use. Display landmark names outdoors. For each space, use its own `centerX`, `centerY`, and `maxRange` to project game coordinates onto a square map. X increases right and Y increases up. Do not treat these as geographic coordinates. Supply small tiles, caching repeat requests. If an interior has no usable background, draw its pins on a labeled coordinate grid. Do not infer floor numbers from height.

An interior search result opens at the object's indoor coordinates. “Show entrance” instead shows the actual linked outdoor door and labels its destination. Keep the indoor result so the player can return. If the database has no direct outdoor door, explain that; never place the indoor XY on the outdoor map.

## Search server and releases

Use a small Python web service and read-only SQLite on a host with persistent storage. Serve the responsive browser client, a bounded and paginated search API, placement results for one group and space, and image tiles. Use bound query parameters, stable ordering and numeric IDs; do not expose raw SQL or an endpoint to download the database. The server serves only complete snapshots; version every request that combines data with maps.

Provide a command for an operator to check the latest stable [Mappalachia release](https://api.github.com/repos/AHeroicLlama/Mappalachia/releases/latest) or supply its downloaded ZIP with a known digest. It can be scheduled daily. Ignore drafts, test-server builds and Spotlight patches. Identify `Mappalachia.zip` by name; record the release and the archive's SHA-256 even when the game version is unchanged. Keep generated assets outside Git.

Stage and verify the archive before activating it: check the digest, expected database and schema, database integrity, game version, valid space calibration, search counts and an outdoor/indoor lookup. Match images to space IDs, and ensure the world background is usable. Switch the active snapshot only after successful validation. Serialize competing imports, keep the last working snapshot and allow rollback. A failed or interrupted update can be retried without disturbing users. Display the upstream release, game version and project credit in the client.

## Checks and delivery

- In the researched release `2.1.1.0`, `caps stash` finds base `00528649`. The outdoor fixture `00007EC7` appears near National Isolated Radio Array. The indoor fixture `000133B1` appears in Vault-Tec Ag Research Center. Outdoor door `00012E11` leads to that cell; it is an entrance, not the stash.
- On the native 4,096-pixel Appalachia map, Vault 76 is near `(1322.56, 1388.68)`. Also check an off-diagonal landmark to catch transposed tiles.
- Exercise the normal import and request paths, including first run without data, failed import, retry, unchanged release, missing interior image, a whole result spanning multiple pages, and a browser viewing the previous release during an update.
- Check search, pin selection, entrance navigation, map movement, zoom and the results panel at desktop and phone widths.
- Deliver runnable source, private local verification, an operator guide and public hosting instructions. Do not provision a paid host or publish extracted content on Linda's behalf. Mappalachia's GPL license covers its software; whether the public service can serve the game-derived records and each type of artwork is a separate launch decision. A public launch also needs a chosen host and domain or host URL.

Research and upstream evidence: [Mappalachia on the web](../../../reports/Mappalachia%20on%20the%20web.md).
