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
from urllib.parse import urlsplit
from urllib.request import Request, urlopen

from PIL import Image

from .snapshots import (
    DIGEST, data_root, exchange_directories, read_manifest_record, select_snapshot, snapshot_dir, sync_dir,
    update_workspace, write_json,
)


RELEASES = "https://api.github.com/repos/AHeroicLlama/Mappalachia/releases"
ASSET_NAME = "Mappalachia.zip"
DB_MEMBER = "data/Mappalachia.db"
WORLD_IMAGE = "img/wrld/Appalachia_menu.jpg"
CHUNK = 1024 * 1024
COORDINATE_VALIDATION = 1
# Mappalachia's numeric 0.x releases use the PTS channel.
STABLE_TAG = re.compile(r"v?[1-9][0-9]*(?:\.[0-9]+){1,3}")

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
            and STABLE_TAG.fullmatch(release["tag_name"]) is not None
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


def https_url(value):
    if not isinstance(value, str):
        return False
    parts = urlsplit(value)
    return parts.scheme == "https" and bool(parts.hostname)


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
    if not https_url(url) or type(size) is not int or size < 1:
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


def check_coordinates(db):
    for table, axes, scope in (("Position", "xyz", "initiallyDisabled = 0"), ("MapMarker", "xy", "1")):
        # Unary + disables column affinity: numeric-looking text must not pass as a JSON number.
        finite = " AND ".join(f"+{axis} BETWEEN :low AND :high" for axis in axes)
        invalid = db.execute(f"SELECT 1 FROM {table} WHERE {scope} AND ({finite}) IS NOT TRUE LIMIT 1",
                             {"low": -sys.float_info.max, "high": sys.float_info.max}).fetchone()
        if invalid:
            raise ValueError(f"{table} contains missing or non-finite map coordinates.")


def check_group_counts(db):
    # Scan Position sequentially once. Its shipped indexes do not cover all
    # five keys. EXCEPT compares nullable labels and locks with SQL set semantics.
    groups, placements, declared, missing = db.execute("""
        WITH actual AS MATERIALIZED (
            SELECT referenceFormID, lockLevel, label, spaceFormID, initiallyDisabled, count(*) AS n
            FROM Position NOT INDEXED
            GROUP BY referenceFormID, lockLevel, label, spaceFormID, initiallyDisabled
        ), missing AS (
            SELECT * FROM actual
            EXCEPT
            SELECT g.referenceFormID, g.lockLevel, g.label, g.spaceFormID, g.initiallyDisabled, g.count
            FROM Position_PreGrouped AS g
            JOIN Entity AS e ON e.entityFormID = g.referenceFormID
            JOIN Space AS s ON s.spaceFormID = g.spaceFormID
        )
        SELECT count(*), sum(n), (SELECT count(*) FROM Position_PreGrouped),
               EXISTS (SELECT 1 FROM missing)
        FROM actual
    """).fetchone()
    # Every actual tuple must occur in the declared set. Equal cardinality
    # then excludes extra or duplicate declared rows, even identical duplicates.
    if missing or groups != declared or not groups:
        raise ValueError("Grouped search keys or counts do not match placements and their parents.")
    return groups, placements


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
        check_coordinates(db)
        groups, placements = check_group_counts(db)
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


def build_snapshot(archive_path, dest, snapshot_id, tag, size, provenance):
    dest.mkdir(mode=0o700)
    with zipfile.ZipFile(archive_path) as archive:
        members = member_index(archive)
        db_hash = extract_member(archive, members, DB_MEMBER, dest / "map.db", required=True)
        version, spaces, world_id, counts = validate_database(dest / "map.db")
        hashes = extract_images(archive, members, dest / "images", spaces, world_id)
    counts["images"] = len(hashes)
    manifest = {
        "id": snapshot_id, "release": tag, "gameVersion": version,
        "coordinateValidation": COORDINATE_VALIDATION,
        "importedAt": datetime.now(timezone.utc).isoformat(),
        "archiveSha256": snapshot_id, "archiveBytes": size, "databaseSha256": db_hash,
        "worldSpaceId": world_id, "imageSha256": hashes, "provenance": provenance, "counts": counts,
    }
    validate_manifest(manifest, snapshot_id)
    write_json(dest / "manifest.json", manifest)
    sync_dir(dest)


def validate_manifest(manifest, snapshot_id):
    def required_text(key):
        value = manifest.get(key)
        if not isinstance(value, str) or not value.strip():
            raise ValueError(f"Missing or invalid manifest field: {key}.")
        return value

    def positive_integer(value):
        return type(value) is int and value > 0

    if manifest.get("id") != snapshot_id or manifest.get("archiveSha256") != snapshot_id:
        raise ValueError("Manifest ID does not match the archive digest.")
    required_text("gameVersion")
    if not STABLE_TAG.fullmatch(required_text("release")):
        raise ValueError("Expected a stable release tag in the manifest.")
    if datetime.fromisoformat(required_text("importedAt")).tzinfo is None:
        raise ValueError("Manifest importedAt must include a time zone.")
    if not DIGEST.fullmatch(required_text("databaseSha256")) or not positive_integer(manifest.get("archiveBytes")):
        raise ValueError("Invalid manifest database checksum or archive size.")
    counts = manifest.get("counts")
    if not isinstance(counts, dict) or not all(
        positive_integer(counts.get(k)) for k in ("images", "groups", "placements", "spaces")
    ):
        raise ValueError("Invalid manifest counts.")
    world = manifest.get("worldSpaceId")
    images = manifest.get("imageSha256")
    if (type(world) is not int or not 0 <= world <= 0xFFFFFFFF
            or not isinstance(images, dict) or str(world) not in images or len(images) != counts["images"]):
        raise ValueError("Incomplete manifest image inventory.")
    for space, checksum in images.items():
        if (not re.fullmatch(r"0|[1-9][0-9]{0,9}", space) or int(space) > 0xFFFFFFFF
                or not isinstance(checksum, str) or not DIGEST.fullmatch(checksum)):
            raise ValueError("Invalid image ID or checksum in the manifest.")
    source = manifest.get("provenance")
    if isinstance(source, dict):
        if source.get("source") == "local":
            filename = source.get("file")
            if isinstance(filename, str) and filename.strip() and Path(filename).name == filename:
                return
        if source.get("source") == "github":
            url = source.get("url")
            if (https_url(url)
                    and all(positive_integer(source.get(k)) for k in ("assetId", "releaseId"))):
                return
    raise ValueError("Missing or invalid manifest provenance.")


def verify_file(path, expected):
    with path.open("rb") as source:
        if hashlib.file_digest(source, "sha256").hexdigest() != expected:
            raise ValueError(f"Snapshot checksum mismatch: {path.name}.")


def image_ids(directory):
    return {path.stem for path in directory.glob("*.jpg") if path.stem.isdecimal()}


def verify_snapshot(root, snapshot_id, *, expected_tag=None):
    directory = snapshot_dir(root, snapshot_id)
    if directory.is_symlink():
        raise OSError(f"Refusing to use a linked snapshot directory: {directory}")
    # Tighten directories published by versions that inherited the caller's umask.
    directory.chmod(0o700)
    if (directory / "images").is_symlink():
        raise OSError(f"Refusing to use a linked image directory: {directory}")
    manifest = read_manifest_record(root, snapshot_id)
    installed_tag = manifest.get("release")
    if (expected_tag is not None and isinstance(installed_tag, str) and STABLE_TAG.fullmatch(installed_tag)
            and installed_tag != expected_tag):
        # A tag conflict cannot be repaired by re-extracting the same archive.
        raise RuntimeError(f"Release tag mismatch for {snapshot_id}: installed {installed_tag}, incoming {expected_tag}.")
    validate_manifest(manifest, snapshot_id)
    verify_file(directory / "map.db", manifest["databaseSha256"])
    version, _, world, counts = validate_database(directory / "map.db")
    if (version != manifest["gameVersion"] or world != manifest["worldSpaceId"]
            or any(manifest["counts"][key] != count for key, count in counts.items())):
        raise ValueError("Manifest does not match the installed database.")
    images = manifest["imageSha256"]
    if image_ids(directory / "images") != images.keys():
        raise ValueError("Installed images do not match the manifest inventory.")
    for space_id, checksum in images.items():
        verify_file(directory / "images" / f"{space_id}.jpg", checksum)
    return manifest


def install_snapshot(fresh, directory):
    if not directory.exists():
        fresh.rename(directory)
        return
    exchange_directories(fresh, directory)
    sync_dir(fresh.parent)


def run(options, root, stage):
    if options.rollback is not None:
        verify_snapshot(root, options.rollback)
        return options.rollback

    if options.archive is None:
        release = latest_stable()
        snapshot_id, size, source = release_asset(release)
        tag = release["tag_name"]
    else:
        snapshot_id, tag = options.sha256.lower(), options.tag
        if not STABLE_TAG.fullmatch(tag):
            raise ValueError("Expected a stable Mappalachia release tag, such as 2.1.1.0.")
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
        try:
            if verify_snapshot(root, snapshot_id, expected_tag=tag)["archiveBytes"] != size:
                raise ValueError("Archive size does not match the installed snapshot.")
            return snapshot_id
        except (ValueError, FileNotFoundError, sqlite3.DatabaseError) as error:
            if options.archive is None:
                raise ValueError(f"{error} Repair with --archive PATH --sha256 {snapshot_id} --tag {tag}.") from error
    fresh = stage / "snapshot"
    build_snapshot(archive_path, fresh, snapshot_id, tag, size, source)
    install_snapshot(fresh, snapshot_dir(root, snapshot_id))
    return snapshot_id


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--archive", type=Path, help="import a local stable ZIP or repair its installed snapshot")
    mode.add_argument("--rollback", metavar="ID", help="select an installed snapshot by SHA-256")
    parser.add_argument("--sha256", metavar="HEX", help="trusted SHA-256 of the local stable ZIP (also used for repair)")
    parser.add_argument("--tag", help="operator-supplied stable release tag for the local ZIP")
    options = parser.parse_args(argv)
    if options.archive is not None:
        if not DIGEST.fullmatch((options.sha256 or "").lower()) or not (options.tag or "").strip():
            parser.error("--archive requires --sha256 HEX and --tag TAG")
    elif options.sha256 is not None or options.tag is not None:
        parser.error("--sha256 and --tag require --archive")
    root = data_root()
    activated = None
    try:
        with update_workspace(root) as stage:
            snapshot_id = run(options, root, stage)
            # A retry may reuse files renamed by a writer that failed its fsync.
            directory = snapshot_dir(root, snapshot_id)
            for path in (directory / "images", directory, directory.parent):
                sync_dir(path)
            select_snapshot(root, stage, snapshot_id)
            activated = snapshot_id
            sync_dir(root)
    except (OSError, ValueError, KeyError, sqlite3.Error, zipfile.BadZipFile, HTTPException,
            EOFError, RuntimeError) as error:
        if activated is not None:
            print(f"Activated snapshot {activated}, but finalization failed: {error}", file=sys.stderr)
            return 3
        print(f"Map update failed before activation: {error}", file=sys.stderr)
        return 1
    print(f"Active snapshot: {snapshot_id}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
