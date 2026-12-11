"""Storage shared by the importer and readers of immutable map snapshots."""

import fcntl
import json
import os
import re
import shutil
from contextlib import contextmanager
from pathlib import Path


DIGEST = re.compile(r"[0-9a-f]{64}")


def data_root(directory=None):
    return Path(directory if directory is not None else os.environ.get("MAP76_DATA", "data"))


def snapshot_dir(root, snapshot_id):
    if not isinstance(snapshot_id, str) or not DIGEST.fullmatch(snapshot_id):
        raise ValueError("Expected a 64-character lowercase snapshot ID.")
    return Path(root) / "snapshots" / snapshot_id


def read_manifest(root, snapshot_id):
    directory = snapshot_dir(root, snapshot_id)
    manifest = json.loads((directory / "manifest.json").read_text())
    if (not isinstance(manifest, dict) or manifest.get("id") != snapshot_id
            or manifest.get("archiveSha256") != snapshot_id
            or not manifest.get("gameVersion") or not manifest.get("release")
            or not isinstance(manifest.get("worldSpaceId"), int)
            or not (directory / "map.db").is_file()
            or not (directory / "images" / f"{manifest['worldSpaceId']}.jpg").is_file()):
        raise ValueError(f"Incomplete snapshot: {snapshot_id}")
    return manifest


def active_manifest(root):
    pointer = json.loads((Path(root) / "active.json").read_text())
    return read_manifest(root, pointer["id"])


def sync_dir(path):
    fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def write_json(path, value):
    with path.open("x", encoding="utf-8") as out:
        json.dump(value, out, indent=2, allow_nan=False)
        out.write("\n")
        out.flush()
        os.fsync(out.fileno())


@contextmanager
def update_workspace(root):
    root.mkdir(mode=0o700, parents=True, exist_ok=True)
    with (root / ".update.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        (root / "snapshots").mkdir(exist_ok=True)
        # Only this lock holder owns the staging directory. A killed writer
        # can leave it behind, but no reader ever resolves a snapshot here.
        stage = root / ".map76-stage"
        if stage.exists():
            shutil.rmtree(stage)
        stage.mkdir(mode=0o700)
        try:
            yield stage
        finally:
            shutil.rmtree(stage)


def select_snapshot(root, stage, snapshot_id):
    write_json(stage / "active.json", {"id": snapshot_id})
    os.replace(stage / "active.json", root / "active.json")
    sync_dir(root)
