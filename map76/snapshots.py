"""Storage shared by the importer and readers of immutable map snapshots."""

import ctypes
import errno
import fcntl
import json
import os
import re
import shutil
import sys
from contextlib import contextmanager
from pathlib import Path


DIGEST = re.compile(r"[0-9a-f]{64}")


def data_root(directory=None):
    return Path(directory if directory is not None else os.environ.get("MAP76_DATA", "data"))


def file_identity(stat):
    """Distinguish replacements and in-place changes, including within a snapshot ID."""
    return stat.st_dev, stat.st_ino, stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns


def snapshot_dir(root, snapshot_id):
    if not isinstance(snapshot_id, str) or not DIGEST.fullmatch(snapshot_id):
        raise ValueError("Expected a 64-character lowercase snapshot ID.")
    return Path(root) / "snapshots" / snapshot_id


def read_manifest_record(root, snapshot_id):
    directory = snapshot_dir(root, snapshot_id)
    manifest = json.loads((directory / "manifest.json").read_text())
    if (not isinstance(manifest, dict) or manifest.get("id") != snapshot_id
            or manifest.get("archiveSha256") != snapshot_id):
        raise ValueError(f"Incomplete snapshot: {snapshot_id}")
    return manifest


def read_manifest(root, snapshot_id):
    manifest = read_manifest_record(root, snapshot_id)
    directory = snapshot_dir(root, snapshot_id)
    if (not manifest.get("gameVersion") or not manifest.get("release")
            or not isinstance(manifest.get("worldSpaceId"), int)
            or not (directory / "map.db").is_file()
            or not (directory / "images" / f"{manifest['worldSpaceId']}.jpg").is_file()):
        raise ValueError(f"Incomplete snapshot: {snapshot_id}")
    return manifest


def active_snapshot_id(root):
    pointer = json.loads((Path(root) / "active.json").read_text())
    return pointer["id"]


def active_manifest(root):
    return read_manifest(root, active_snapshot_id(root))


def sync_dir(path):
    fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def exchange_directories(staged, installed):
    """Swap two complete trees, leaving the old tree in private staging."""
    libc = ctypes.CDLL(None, use_errno=True)
    src, dst = os.fsencode(staged), os.fsencode(installed)
    if sys.platform == "darwin":
        rename = getattr(libc, "renamex_np", None)
        argtypes = (ctypes.c_char_p, ctypes.c_char_p, ctypes.c_uint)
        args = (src, dst, 2)  # RENAME_SWAP
    elif sys.platform == "linux":
        rename = getattr(libc, "renameat2", None)
        argtypes = (ctypes.c_int, ctypes.c_char_p, ctypes.c_int, ctypes.c_char_p, ctypes.c_uint)
        args = (-100, src, -100, dst, 2)  # AT_FDCWD, RENAME_EXCHANGE
    else:
        rename = None
    if rename is not None:
        rename.argtypes = argtypes
        rename.restype = ctypes.c_int
        if rename(*args) == 0:
            return
        error = ctypes.get_errno()
        if error not in (errno.ENOSYS, errno.ENOTSUP, errno.EOPNOTSUPP, errno.EINVAL, errno.EXDEV):
            raise OSError(error, os.strerror(error), installed)
    raise OSError("Atomic directory exchange is unavailable; repair was not published. "
                  "Use --rollback ID for a healthy snapshot, or import the verified ZIP into a "
                  "new MAP76_DATA directory and switch the service to it.")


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
        snapshots = root / "snapshots"
        snapshots.mkdir(mode=0o700, exist_ok=True)
        if snapshots.is_symlink():
            raise OSError(f"Refusing to use a linked snapshots directory: {snapshots}")
        snapshots.chmod(0o700)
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
