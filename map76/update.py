"""Import a verified Mappalachia release, or select a previous snapshot."""

import argparse
import hashlib
import json
import math
import os
import re
import sqlite3
import sys
import zipfile
from contextlib import closing
from datetime import datetime, timezone
from http.client import HTTPException
from pathlib import Path
from urllib.request import Request, urlopen

from PIL import Image

from .snapshots import (
    DIGEST, data_root, read_manifest, select_snapshot, snapshot_dir, sync_dir,
    update_workspace, write_json,
)


RELEASES = "https://api.github.com/repos/AHeroicLlama/Mappalachia/releases"
ASSET_NAME = "Mappalachia.zip"
DB_MEMBER = "data/Mappalachia.db"
WORLD_IMAGE = "img/wrld/Appalachia_menu.jpg"
CHUNK = 1024 * 1024

# Validate the columns the web service consumes. Upstream also ships tables
# for containers, recipes and weighted spawns, which this map does not query.
REQUIRED_COLUMNS = {
    "Meta": "key value",
    "Space": "spaceFormID spaceEditorID spaceDisplayName isWorldspace centerX centerY maxRange",
    "Entity": "entityFormID editorID displayName signature",
    "Position": "spaceFormID referenceFormID instanceFormID initiallyDisabled label lockLevel "
                "x y z teleportsToFormID",
    "Position_PreGrouped": "spaceFormID referenceFormID initiallyDisabled label lockLevel count",
    "MapMarker": "spaceFormID x y label icon",
}


def github_json(url):
    request = Request(url, headers={"User-Agent": "Map76-web", "Accept": "application/vnd.github+json"})
    with urlopen(request, timeout=60) as response:
        return json.load(response)


def is_stable(release):
    if not isinstance(release, dict) or not isinstance(release.get("tag_name"), str):
        raise ValueError("Invalid GitHub release metadata.")
    name = f"{release['tag_name']} {release.get('name') or ''}"
    return (release.get("draft") is False and release.get("prerelease") is False
            and re.fullmatch(r"v?\d+(?:\.\d+){1,3}", release["tag_name"]) is not None
            and not re.search(r"spotlight|public[\s_-]+test[\s_-]+server|(?<![a-z])pts(?![a-z])", name, re.I))


def latest_stable():
    latest = github_json(f"{RELEASES}/latest")
    if is_stable(latest):
        return latest
    # GitHub can label a separate artwork release as "latest".
    page = 1
    while True:
        releases = github_json(f"{RELEASES}?per_page=100&page={page}")
        if not isinstance(releases, list):
            raise ValueError("Expected a GitHub release list.")
        for release in releases:
            if is_stable(release):
                return release
        if len(releases) < 100:
            raise ValueError("No stable Mappalachia release found.")
        page += 1


def release_asset(release):
    inventory = release.get("assets")
    if not isinstance(inventory, list):
        raise ValueError("GitHub did not supply an asset list.")
    assets = [a for a in inventory if isinstance(a, dict) and a.get("name") == ASSET_NAME]
    if len(assets) != 1 or assets[0].get("state") != "uploaded":
        raise ValueError(f"Expected one uploaded {ASSET_NAME}.")
    asset = assets[0]
    digest = asset.get("digest")
    if not isinstance(digest, str) or not re.fullmatch(r"sha256:[0-9a-fA-F]{64}", digest):
        raise ValueError(f"GitHub did not supply a SHA-256 digest for {ASSET_NAME}.")
    url, size = asset.get("browser_download_url"), asset.get("size")
    if not isinstance(url, str) or not url.startswith("https://") or not isinstance(size, int) or size < 1:
        raise ValueError("Invalid GitHub asset URL or size.")
    source = {"source": "github", "url": url, "releaseId": release["id"], "assetId": asset["id"]}
    return digest[7:].lower(), size, source


def copy_checked(source, dest, *, expected_size=None, durable=False):
    sha = hashlib.sha256()
    size = 0
    with dest.open("xb") as out:
        while chunk := source.read(CHUNK):
            size += len(chunk)
            if expected_size is not None and size > expected_size:
                raise ValueError("Downloaded more bytes than expected.")
            sha.update(chunk)
            out.write(chunk)
        if expected_size is not None and size != expected_size:
            raise ValueError(f"Expected {expected_size} bytes, received {size}.")
        if durable:
            out.flush()
            os.fsync(out.fileno())
    return sha.hexdigest(), size


def check_columns(db):
    tables = {row[1]: row[2] for row in db.execute("PRAGMA main.table_list")}
    for table, required in REQUIRED_COLUMNS.items():
        if tables.get(table) != "table":
            raise ValueError(f"Missing required table: {table}.")
        columns = {row[1] for row in db.execute(f"PRAGMA main.table_info({table})")}
        missing = set(required.split()) - columns
        if missing:
            raise ValueError(f"{table} lacks required columns: {', '.join(sorted(missing))}.")


def read_spaces(db):
    spaces = db.execute("""
        SELECT spaceFormID, spaceEditorID, isWorldspace, centerX, centerY, maxRange FROM Space
    """).fetchall()
    worlds = []
    for space_id, editor, world, cx, cy, span in spaces:
        if (not isinstance(space_id, int) or not 0 <= space_id <= 0xFFFFFFFF
                or not isinstance(editor, str) or not editor or world not in (0, 1)
                or not all(isinstance(n, (int, float)) and math.isfinite(n) for n in (cx, cy, span))
                or span <= 0):
            raise ValueError(f"Invalid space ID or calibration: {space_id}.")
        if world and editor.casefold() == "appalachia":
            worlds.append(space_id)
    if len(worlds) != 1:
        raise ValueError("Expected one Appalachia worldspace.")
    return spaces, worlds[0]


def check_lookup(db, outdoor, world_id):
    # Check a searchable group against its actual enabled placements. Other
    # cells can have no placements, no image, or no direct outdoor entrance.
    scope = "s.spaceFormID = ?" if outdoor else "s.isWorldspace = 0"
    group = db.execute(f"""
        SELECT g.spaceFormID, g.referenceFormID, g.lockLevel, g.label, g.count
        FROM Position_PreGrouped AS g JOIN Space AS s USING (spaceFormID)
        JOIN Entity AS e ON e.entityFormID = g.referenceFormID
        WHERE g.initiallyDisabled = 0 AND {scope} LIMIT 1
    """, (world_id,) if outdoor else ()).fetchone()
    if group is None:
        raise ValueError(f"No searchable {'outdoor' if outdoor else 'indoor'} placement group.")
    count, x, y, z = db.execute("""
        SELECT count(*), min(x), min(y), min(z) FROM Position
        WHERE spaceFormID = ? AND referenceFormID = ? AND lockLevel IS ?
          AND label IS ? AND initiallyDisabled = 0
    """, group[:4]).fetchone()
    if count != group[4] or not all(isinstance(n, (int, float)) and math.isfinite(n) for n in (x, y, z)):
        raise ValueError(f"Invalid placement lookup for base {group[1]} in space {group[0]}.")


def validate_database(path):
    uri = path.resolve().as_uri() + "?mode=ro&immutable=1"
    with closing(sqlite3.connect(uri, uri=True)) as db:
        db.execute("PRAGMA trusted_schema=OFF")
        check_columns(db)
        if db.execute("PRAGMA quick_check").fetchall() != [("ok",)]:
            raise ValueError("Database failed SQLite quick_check.")
        version = db.execute("SELECT value FROM Meta WHERE key='GameVersion'").fetchone()
        if not version or not isinstance(version[0], str) or not version[0].strip():
            raise ValueError("Database has no GameVersion.")
        spaces, world_id = read_spaces(db)
        placements = db.execute("SELECT count(*) FROM Position").fetchone()[0]
        groups, total, smallest = db.execute(
            "SELECT count(*), sum(count), min(count) FROM Position_PreGrouped"
        ).fetchone()
        if not groups or smallest <= 0 or total != placements:
            raise ValueError("Grouped search counts do not match placements.")
        check_lookup(db, True, world_id)
        check_lookup(db, False, world_id)
        counts = {"spaces": len(spaces), "placements": placements, "groups": groups}
        return version[0], spaces, world_id, counts


def member_index(archive):
    members = {}
    for member in archive.infolist():
        # Release packaging runs on Windows; do not use ZIP paths on disk.
        name = member.filename.replace("\\", "/").casefold()
        members.setdefault(name, []).append(member)
    return members


def extract_member(archive, members, name, dest, required):
    matches = members.get(name.casefold(), [])
    if not matches and not required:
        return None
    if len(matches) != 1:
        raise ValueError(f"Expected one ZIP member named {name}; found {len(matches)}.")
    with archive.open(matches[0]) as source:
        digest, _ = copy_checked(source, dest, durable=True)
    return digest


def extract_images(archive, members, dest, spaces, world_id):
    dest.mkdir()
    hashes = {}
    for space_id, editor, world, *_ in spaces:
        required = space_id == world_id
        if "/" in editor or "\\" in editor:
            raise ValueError(f"Invalid image name for space {space_id}.")
        folder = "wrld" if world else "cell"
        member = WORLD_IMAGE if required else f"img/{folder}/{editor}.jpg"
        path = dest / f"{space_id}.jpg"
        checksum = extract_member(archive, members, member, path, required)
        if checksum is None:
            continue
        try:
            with Image.open(path, formats=["JPEG"]) as image:
                if image.width != image.height:
                    raise ValueError("image is not square")
                image.load()  # Header checks alone accept truncated JPEGs.
        except (OSError, ValueError, Image.DecompressionBombError) as error:
            if required:
                raise ValueError(f"Unusable world map {member}: {error}") from error
            path.unlink()
            continue
        hashes[str(space_id)] = checksum
    sync_dir(dest)
    return hashes


def publish(archive_path, root, stage, snapshot_id, tag, size, provenance):
    dest = stage / "snapshot"
    dest.mkdir()
    with zipfile.ZipFile(archive_path) as archive:
        members = member_index(archive)
        db_hash = extract_member(archive, members, DB_MEMBER, dest / "map.db", required=True)
        version, spaces, world_id, counts = validate_database(dest / "map.db")
        hashes = extract_images(archive, members, dest / "images", spaces, world_id)
    counts["images"] = len(hashes)
    write_json(dest / "manifest.json", {
        "id": snapshot_id, "release": tag, "gameVersion": version,
        "importedAt": datetime.now(timezone.utc).isoformat(),
        "archiveSha256": snapshot_id, "archiveBytes": size, "databaseSha256": db_hash,
        "worldSpaceId": world_id, "imageSha256": hashes, "provenance": provenance, "counts": counts,
    })
    sync_dir(dest)
    dest.rename(snapshot_dir(root, snapshot_id))
    sync_dir(root / "snapshots")


def verify_file(path, expected):
    with path.open("rb") as source:
        if hashlib.file_digest(source, "sha256").hexdigest() != expected:
            raise ValueError(f"Snapshot checksum mismatch: {path.name}.")


def verify_snapshot(root, snapshot_id):
    directory = snapshot_dir(root, snapshot_id)
    manifest = read_manifest(root, snapshot_id)
    images = manifest["imageSha256"]
    if (not isinstance(images, dict) or str(manifest["worldSpaceId"]) not in images
            or manifest["counts"]["images"] != len(images)):
        raise ValueError(f"Incomplete image inventory in {snapshot_id}.")
    verify_file(directory / "map.db", manifest["databaseSha256"])
    for space_id, checksum in images.items():
        if not re.fullmatch(r"[0-9]+", space_id):
            raise ValueError(f"Invalid space ID in snapshot: {space_id}.")
        verify_file(directory / "images" / f"{space_id}.jpg", checksum)
    return manifest


def run(options, root, stage):
    if options.rollback is not None:
        verify_snapshot(root, options.rollback)
        select_snapshot(root, stage, options.rollback)
        return options.rollback

    if options.archive is None:
        release = latest_stable()
        snapshot_id, size, source = release_asset(release)
        tag = release["tag_name"]
    else:
        snapshot_id, tag = options.sha256.lower(), options.tag
        size = None
        source = {"source": "local", "file": options.archive.name}

    exists = snapshot_dir(root, snapshot_id).exists()
    archive_path = stage / ASSET_NAME
    # A local import always verifies the supplied bytes, even if the claimed
    # digest is already installed. Extract the same bytes that were hashed.
    if options.archive is not None or not exists:
        stream = (options.archive.open("rb") if options.archive is not None else
                  urlopen(Request(source["url"], headers={"User-Agent": "Map76-web"}), timeout=60))
        with stream:
            actual, size = copy_checked(stream, archive_path, expected_size=size)
        if actual != snapshot_id:
            raise ValueError(f"Archive SHA-256 mismatch: expected {snapshot_id}, received {actual}.")
    if exists:
        if verify_snapshot(root, snapshot_id)["archiveBytes"] != size:
            raise ValueError("Archive size does not match the installed snapshot.")
    else:
        publish(archive_path, root, stage, snapshot_id, tag, size, source)
    select_snapshot(root, stage, snapshot_id)
    return snapshot_id


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--archive", type=Path, help="import a local release ZIP")
    mode.add_argument("--rollback", metavar="ID", help="select an installed snapshot by SHA-256")
    parser.add_argument("--sha256", metavar="HEX", help="expected SHA-256 of the local ZIP")
    parser.add_argument("--tag", help="upstream release tag for the local ZIP")
    options = parser.parse_args(argv)
    if options.archive is not None:
        if not DIGEST.fullmatch((options.sha256 or "").lower()) or not (options.tag or "").strip():
            parser.error("--archive requires --sha256 HEX and --tag TAG")
    elif options.sha256 is not None or options.tag is not None:
        parser.error("--sha256 and --tag require --archive")
    root = data_root()
    try:
        with update_workspace(root) as stage:
            snapshot_id = run(options, root, stage)
    except (OSError, ValueError, KeyError, sqlite3.Error, zipfile.BadZipFile, HTTPException,
            EOFError, RuntimeError) as error:
        print(f"Map update failed: {error}", file=sys.stderr)
        return 1
    print(f"Active snapshot: {snapshot_id}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
