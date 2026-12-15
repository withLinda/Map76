"""Build a standalone Map76 site from the active verified local snapshot."""

import json
import shutil
import sqlite3
import sys
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory

from map76 import queries, tiles
from map76.assets import PUBLIC_ASSETS
from map76.catalog import write_catalog
from map76.feedback import build_feedback
from map76.snapshots import (
    DIGEST, active_snapshot_id, data_root, exchange_directories, snapshot_dir, update_workspace,
)
from map76.update import verify_snapshot


FORMAT = "v1"
STATIC = Path(__file__).resolve().parent / "static"


class ExportCleanupError(OSError):
    """The new site is already installed, but removing temporary files failed."""


def write_json(path, value):
    path.write_text(json.dumps(value, separators=(",", ":"), allow_nan=False), encoding="utf-8")


def write_site(stage):
    for name in PUBLIC_ASSETS | {"pages.js", "search-worker.js"}:
        source = STATIC / name
        if source.resolve() != source or not source.is_file() or not source.stat().st_size:
            raise ValueError(f"Missing, empty or linked static asset: {name}")
        if name == "index.html":
            continue
        target = stage / "static" / name
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source, target)
    index = (STATIC / "index.html").read_text(encoding="utf-8")
    entry = '<script defer src="/static/app.js"></script>'
    if index.count(entry) != 1:
        raise ValueError("Cannot locate the map script in index.html.")
    scripts = '<script id="static-source" defer src="/static/pages.js"></script>\n  ' + entry
    (stage / "index.html").write_text(index.replace(entry, scripts), encoding="utf-8")
    (stage / "404.html").write_text(
        '<!doctype html><html lang="en"><title>Not found</title><h1>Page not found</h1>'
        '<a href="/">Open Map 76</a></html>', encoding="utf-8")


def write_snapshot(root, digest, destination):
    manifest = verify_snapshot(root, digest)
    source = snapshot_dir(root, digest)
    destination.mkdir(parents=True)
    (destination / "context").mkdir()
    with closing(queries.connect(source / "map.db")) as db:
        spaces = queries.spaces(db, manifest["imageSha256"])
        write_json(destination / "spaces.json", spaces)
        write_catalog(db, destination)
        for space in spaces:
            key = str(space["id"])
            context = queries.context(db, space["id"], manifest["worldSpaceId"], space["world"])
            write_json(destination / "context" / f"{key}.json", context)
            if space["image"]:
                tiles.export_tiles(source / "images" / f"{key}.jpg", destination / "tiles" / key,
                                   world=space["world"])
    return {key: manifest[key] for key in ("id", "release", "gameVersion")}


def previous_version(output, active):
    if output.is_symlink() or (output.exists() and not output.is_dir()):
        raise ValueError("Expected a dedicated export output folder.")
    if not output.exists() or not any(output.iterdir()):
        return None
    try:
        status = json.loads((output / "status.json").read_text(encoding="utf-8"))
        if (status["format"] != FORMAT or not DIGEST.fullmatch(status["id"])
                or not (output / "maps" / FORMAT / status["id"] / "search.bin").is_file()):
            raise ValueError
        previous = status["id"] if status["id"] != active else status["previous"]
        if previous is not None and not DIGEST.fullmatch(previous):
            raise ValueError
        return previous
    except (KeyError, TypeError, ValueError, OSError) as error:
        raise ValueError(f"Refusing to replace an unrelated output folder: {output}") from error


def check_limits(files, largest):
    if files > 20000 or largest > 25 * 1024**2:
        raise ValueError(f"Above Pages Free limits: {files:,} files, largest {largest:,} bytes.")


def contains(parent, path):
    # Path.resolve() preserves case aliases on macOS. Compare existing directories by identity.
    return path.is_relative_to(parent) or (parent.exists() and any(
        candidate.exists() and parent.samefile(candidate) for candidate in (path, *path.parents)
    ))


def build(root: Path, output: Path) -> dict:
    root = root.resolve()
    public = output.resolve()
    if contains(public, root) or contains(root, public):
        raise ValueError("Keep the public output separate from the private data directory.")
    installed = False
    try:
        with update_workspace(root), TemporaryDirectory(prefix=".map76-export-", dir=output.parent) as temporary:
            active = active_snapshot_id(root)
            previous = previous_version(output, active)
            stage = Path(temporary)
            write_site(stage)
            build_feedback(stage / "feedback")
            maps = stage / "maps" / FORMAT
            status = write_snapshot(root, active, maps / active)
            if previous:
                write_snapshot(root, previous, maps / previous)
            write_json(stage / "status.json", {**status, "ready": True, "previous": previous, "format": FORMAT})
            sizes = [path.stat().st_size for path in stage.rglob("*") if path.is_file()]
            check_limits(len(sizes), max(sizes))
            report = {"files": len(sizes), "total": sum(sizes), "largest": max(sizes),
                      "search": (maps / active / "search.bin").stat().st_size}
            print(f"{report['files']:,} files, {report['total']:,} bytes total, "
                  f"{report['largest']:,} bytes largest, {report['search']:,} bytes for search.")
            if output.exists():
                exchange_directories(stage, output)
            else:
                stage.rename(output)
            installed = True
            return report
    except OSError as error:
        if installed:
            raise ExportCleanupError(f"New site installed in {output}, but cleanup failed: {error}") from error
        raise


def main():
    try:
        build(data_root(), Path("dist"))
    except ExportCleanupError as error:
        print(error, file=sys.stderr)
        return 3
    except (OSError, ValueError, KeyError, TypeError, sqlite3.Error) as error:
        print(f"Export failed: {error}", file=sys.stderr)
        return 1
    print("Static map ready in dist/")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
