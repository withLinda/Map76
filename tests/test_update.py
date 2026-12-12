import ctypes
import errno
import hashlib
import io
import json
import os
import shutil
import sqlite3
import subprocess
import sys
import threading
import zipfile
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace

import pytest

from conftest import INTERIOR, STASH, WORLD, WORLD_IMAGE, fixture_jpeg
from map76 import snapshots, update


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def args(archive, tag="2.1.1.0"):
    return ["--archive", str(archive), "--sha256", digest(archive), "--tag", tag]


@pytest.fixture
def store(tmp_path, monkeypatch):
    root = tmp_path / "map data"
    monkeypatch.setenv("MAP76_DATA", str(root))
    return root


def active(store):
    return json.loads((store / "active.json").read_text())


def snapshot(store, archive):
    return store / "snapshots" / digest(archive)


def test_offline_cli_publishes_only_verified_map_files(store, archive_factory):
    archive = archive_factory(members={
        "Mappalachia.exe": b"unused", "img/wrld/APPALACHIA.jpg": b"satellite",
        "../other.jpg": b"unused", "img/cell/Vault-Tec Ag Research Center.jpg": b"wrong name",
    })
    run = subprocess.run([sys.executable, "-m", "map76.update", *args(archive)],
                         capture_output=True, text=True, env={**os.environ, "HTTPS_PROXY": "http://127.0.0.1:1"})
    assert run.returncode == 0, run.stderr
    assert active(store) == {"id": digest(archive)}
    directory = snapshot(store, archive)
    manifest = json.loads((directory / "manifest.json").read_text())
    assert manifest["id"] == manifest["archiveSha256"] == digest(archive)
    assert manifest["release"] == "2.1.1.0"
    assert manifest["gameVersion"] == "1.7.28.12"
    assert datetime.fromisoformat(manifest["importedAt"]).tzinfo
    assert manifest["databaseSha256"] == digest(archive.parent / "Mappalachia.db")
    assert manifest["counts"]["placements"] == 5
    assert manifest["counts"]["groups"] == 5
    assert manifest["provenance"]["source"] == "local"
    assert {f.relative_to(directory).as_posix() for f in directory.rglob("*") if f.is_file()} == {
        "manifest.json", "map.db", f"images/{WORLD}.jpg",
    }
    assert not list(store.rglob("other.jpg"))
    assert (directory / "images" / f"{WORLD}.jpg").read_bytes() == fixture_jpeg()
    with closing(sqlite3.connect(directory / "map.db")) as db:
        assert db.execute("SELECT referenceFormID, spaceFormID FROM Position WHERE instanceFormID=0x133b1"
                          ).fetchone() == (STASH, INTERIOR)
        assert db.execute("SELECT teleportsToFormID FROM Position WHERE instanceFormID=0x12e11"
                          ).fetchone() == (INTERIOR,)


def test_documented_rollback_listing_continues_past_damaged_manifests(store, archive_factory):
    archive = archive_factory()
    assert update.main(args(archive)) == 0
    # These sort before the installed digest. Include invalid JSON, wrong
    # shape, missing fields, and a directory without its manifest.
    names = [f"{n:064x}" for n in range(4)]
    for name, content in zip(names, ["{", "null", "{}", None], strict=True):
        directory = store / "snapshots" / name
        directory.mkdir()
        if content is not None:
            (directory / "manifest.json").write_text(content)
    guide = (Path(__file__).resolve().parents[1] / "docs" / "maintenance.md").read_text(encoding="utf-8")
    listing = guide.split("**Roll back:**", 1)[1].split(".venv/bin/python - <<'PY'\n", 1)[1].split("\nPY\n", 1)[0]
    run = subprocess.run([sys.executable, "-"], input=listing, capture_output=True, text=True)
    assert run.returncode == 0, run.stderr
    assert run.stdout.split()[:3] == [digest(archive), "2.1.1.0", "1.7.28.12"]
    assert all(name in run.stderr for name in names)


def test_duplicate_names_and_windows_image_case(store, archive_factory):
    def sister(db):
        db.execute("""INSERT INTO Space SELECT 123, 'Sister', spaceDisplayName, 0, 1,
                   centerX, centerY, maxRange, 0, 0 FROM Space WHERE spaceFormID=?""", (INTERIOR,))
    archive = archive_factory(prepare=sister, members={"img/cell/vTECagcenter01.JPG": fixture_jpeg()})
    assert update.main(args(archive)) == 0
    assert {p.name for p in (snapshot(store, archive) / "images").iterdir()} == {
        f"{WORLD}.jpg", f"{INTERIOR}.jpg",
    }


def test_unusable_optional_image_gets_grid(store, archive_factory):
    archive = archive_factory(members={"img/cell/VTecAgCenter01.jpg": b"not a JPEG"})
    assert update.main(args(archive)) == 0
    assert not (snapshot(store, archive) / "images" / f"{INTERIOR}.jpg").exists()


@pytest.mark.parametrize("overrides", [
    {"after_groups": "ALTER TABLE Position DROP COLUMN teleportsToFormID"},
    {"after_groups": "DROP TABLE MapMarker"},
    {"after_groups": "DELETE FROM Meta WHERE key='GameVersion'"},
    {"after_groups": "UPDATE Space SET maxRange=0 WHERE isWorldspace=0"},
    {"after_groups": "UPDATE Space SET centerX=1e999"},
    {"after_groups": "UPDATE Position_PreGrouped SET count=count+1"},
    {"after_groups": "UPDATE Position_PreGrouped SET label='wrong' WHERE spaceFormID=75171"},
    {"world_image": False},
    {"members": {WORLD_IMAGE: b"broken JPEG"}},
    {"members": {"img/wrld/APPALACHIA_MENU.JPG": b"ambiguous duplicate"}},
])
def test_invalid_candidates_leave_working_snapshot_selected(store, archive_factory, overrides):
    good = archive_factory()
    assert update.main(args(good)) == 0
    bad = archive_factory(**overrides)
    assert update.main(args(bad)) != 0
    assert active(store) == {"id": digest(good)}
    assert not snapshot(store, bad).exists()


def test_offline_digest_checked_even_when_claimed_id_already_exists(store, archive_factory):
    good = archive_factory()
    assert update.main(args(good)) == 0
    bad = archive_factory(members={"extra": b"changed"})
    assert update.main(["--archive", str(bad), "--sha256", digest(good), "--tag", "2.1.1.0"]) != 0
    assert active(store) == {"id": digest(good)}
    assert list((store / "snapshots").iterdir()) == [snapshot(store, good)]


@pytest.mark.parametrize("table,column,value,where", [
    ("Position", "x", "1e999", "instanceFormID=0x133B1"),
    ("Position", "y", "-1e999", "instanceFormID=101"),
    ("Position", "z", "NULL", "instanceFormID=0x12E11"),
    ("MapMarker", "x", "NULL", "label='Vault 76'"),
    ("MapMarker", "y", "1e999", "label='Foundation'"),
    ("MapMarker", "x", "'unknown'", "label='Vault 76'"),
])
def test_rejects_invalid_served_coordinates(store, archive_factory, table, column, value, where):
    good = archive_factory()
    assert update.main(args(good)) == 0

    def prepare(db):
        # An older or less strict schema can contain NULL or non-numeric values.
        db.executescript(f"""
            ALTER TABLE {table} RENAME TO original;
            CREATE TABLE {table} AS SELECT * FROM original;
            DROP TABLE original;
            INSERT INTO Position (instanceFormID, spaceFormID, referenceFormID, x, y, z,
                lockLevel, label, initiallyDisabled, rotX, rotY, rotZ)
            SELECT instanceFormID + 100000, spaceFormID, referenceFormID, x, y, z,
                lockLevel, label, initiallyDisabled, rotX, rotY, rotZ FROM Position;
            UPDATE {table} SET {column}={value} WHERE {where};
        """)

    bad = archive_factory(prepare=prepare)
    assert update.main(args(bad)) == 1
    assert active(store) == {"id": digest(good)}
    assert not snapshot(store, bad).exists()


def test_disabled_coordinates_are_not_served_or_required(store, archive_factory):
    archive = archive_factory(after_groups="UPDATE Position SET x=1e999 WHERE initiallyDisabled=1")
    assert update.main(args(archive)) == 0


def test_damaged_database_not_selected(store, tmp_path):
    archive = tmp_path / "bad.zip"
    with zipfile.ZipFile(archive, "w") as output:
        output.writestr("data/Mappalachia.db", b"SQLite format 3\x00" + bytes(2048))
        output.writestr(WORLD_IMAGE, fixture_jpeg())
    assert update.main(args(archive)) != 0
    assert not (store / "active.json").exists()


def test_repeat_changed_data_and_rollback(store, archive_factory):
    a = archive_factory()
    b = archive_factory(after_groups="UPDATE Position SET x=53 WHERE instanceFormID=101")
    assert update.main(args(a)) == 0
    first_manifest = (snapshot(store, a) / "manifest.json").read_bytes()
    assert update.main(args(a)) == 0
    assert (snapshot(store, a) / "manifest.json").read_bytes() == first_manifest
    assert update.main(args(b)) == 0
    assert active(store) == {"id": digest(b)}
    assert (snapshot(store, a) / "manifest.json").read_bytes() == first_manifest
    assert update.main(["--rollback", digest(a)]) == 0
    assert active(store) == {"id": digest(a)}
    assert (snapshot(store, b) / "map.db").is_file()


def test_rollback_rejects_partial_directory_and_damaged_payload(store, archive_factory):
    old = archive_factory()
    new = archive_factory(members={"extra": b"new"})
    assert update.main(args(old)) == update.main(args(new)) == 0
    partial = store / "snapshots" / ("f" * 64)
    partial.mkdir()
    (partial / "manifest.json").write_text(json.dumps({"id": partial.name}))
    old_image = snapshot(store, old) / "images" / f"{WORLD}.jpg"
    old_image.write_bytes(bytes(old_image.stat().st_size))
    for candidate in [partial.name, "../" + digest(old), digest(old)]:
        assert update.main(["--rollback", candidate]) != 0
        assert active(store) == {"id": digest(new)}


def test_interrupted_selection_retries_after_snapshot_publish(store, archive_factory, monkeypatch):
    old = archive_factory()
    new = archive_factory(after_groups="UPDATE Position SET y=222 WHERE instanceFormID=101")
    assert update.main(args(old)) == 0
    replace = os.replace

    def disk_error(src, dst):
        if Path(dst) == store / "active.json":
            raise OSError("simulated failure before active selection")
        return replace(src, dst)

    with monkeypatch.context() as m:
        m.setattr(os, "replace", disk_error)
        assert update.main(args(new)) != 0
    assert active(store) == {"id": digest(old)}
    assert (snapshot(store, new) / "manifest.json").is_file()
    assert update.main(args(new)) == 0
    assert active(store) == {"id": digest(new)}


def test_killed_writer_cannot_publish_half_an_archive(store, archive_factory, tmp_path):
    old = archive_factory()
    new = archive_factory(after_groups="UPDATE Position SET y=80 WHERE instanceFormID=101")
    assert update.main(args(old)) == 0
    pipe = tmp_path / "incoming.zip"
    os.mkfifo(pipe)
    command = args(new)
    command[1] = str(pipe)
    with subprocess.Popen([sys.executable, "-m", "map76.update", *command]) as writer:
        with pipe.open("wb", buffering=0) as incoming:
            incoming.write(new.read_bytes()[:40])
            writer.kill()
            writer.wait(timeout=5)
    assert active(store) == {"id": digest(old)}
    assert not snapshot(store, new).exists()
    assert update.main(args(new)) == 0
    assert active(store) == {"id": digest(new)}
    assert not list(store.rglob("*.zip"))


def test_manifest_reader_rejects_incomplete_payload(store, archive_factory):
    archive = archive_factory()
    assert update.main(args(archive)) == 0
    assert snapshots.active_manifest(store)["id"] == digest(archive)
    (snapshot(store, archive) / "map.db").unlink()
    with pytest.raises((FileNotFoundError, ValueError)):
        snapshots.active_manifest(store)


LATEST = "https://api.github.com/repos/AHeroicLlama/Mappalachia/releases/latest"
LIST = LATEST.removesuffix("/latest") + "?per_page=100&page=1"
DOWNLOAD = "https://github.com/AHeroicLlama/Mappalachia/releases/download/2.1.1.0/Mappalachia.zip"


def release(archive):
    return {"id": 123, "tag_name": "2.1.1.0", "name": "Live game update", "draft": False,
            "prerelease": False, "assets": [
                {"name": "patch_spotlight.7z.001"},
                {"id": 456, "name": "Mappalachia.zip", "state": "uploaded", "size": archive.stat().st_size,
                 "digest": "sha256:" + digest(archive), "browser_download_url": DOWNLOAD},
            ]}


def github(monkeypatch, responses):
    def open_response(request, timeout):
        data = responses[request.full_url]
        if callable(data):
            data = data()
        return io.BytesIO(data if isinstance(data, bytes) else json.dumps(data).encode())
    monkeypatch.setattr(update, "urlopen", open_response)


def test_stable_discovery_skips_other_channels_and_reuses_verified_digest(store, archive_factory, monkeypatch):
    archive = archive_factory()
    stable = release(archive)
    spotlight = dict(stable, tag_name="spotlight")
    responses = {LATEST: spotlight, LIST: [
        spotlight, dict(stable, tag_name="3.0.0.0", draft=True),
        dict(stable, tag_name="0.2.2172.0", prerelease=True),
        dict(stable, tag_name="0.2.2171.0", name="Public Test Server build"), stable,
    ], DOWNLOAD: archive.read_bytes()}
    github(monkeypatch, responses)
    assert update.main([]) == 0
    manifest = json.loads((snapshot(store, archive) / "manifest.json").read_text())
    assert manifest["release"] == "2.1.1.0"
    assert manifest["provenance"]["assetId"] == 456
    assert manifest["provenance"]["releaseId"] == 123
    del responses[DOWNLOAD]
    assert update.main([]) == 0
    assert active(store) == {"id": digest(archive)}


@pytest.mark.parametrize("mode", ["offline", "online", "offline repair"])
def test_reused_digest_refuses_different_release_tag(store, archive_factory, monkeypatch, capsys, mode):
    first = archive_factory()
    other = archive_factory(members={"different": b"release"})
    assert update.main(args(first)) == update.main(args(other)) == 0
    directory = snapshot(store, first)
    manifest = (directory / "manifest.json").read_bytes()
    if mode == "offline repair":
        (directory / "images" / f"{WORLD}.jpg").unlink()
    incoming = "2.1.2.0"
    if mode == "online":
        github(monkeypatch, {LATEST: dict(release(first), tag_name=incoming)})
    assert update.main([] if mode == "online" else args(first, tag=incoming)) == 1
    message = capsys.readouterr().err
    assert "tag" in message.lower() and "2.1.1.0" in message and incoming in message
    assert active(store) == {"id": digest(other)}
    assert (directory / "manifest.json").read_bytes() == manifest


@pytest.mark.parametrize("problem", [
    "digest", "size", "short body", "duplicate", "missing digest", "invalid digest", "malformed assets",
])
def test_failed_github_candidate_can_be_retried(store, archive_factory, monkeypatch, problem):
    archive = archive_factory()
    stable = release(archive)
    asset = stable["assets"][1]
    responses = {LATEST: stable, DOWNLOAD: archive.read_bytes()}
    if problem == "digest":
        asset["digest"] = "sha256:" + "f" * 64
    elif problem == "size":
        asset["size"] += 1
    elif problem == "duplicate":
        stable["assets"].append(asset)
    elif problem == "missing digest":
        del asset["digest"]
    elif problem == "invalid digest":
        asset["digest"] = {"sha256": digest(archive)}
    elif problem == "malformed assets":
        stable["assets"] = None
    else:
        responses[DOWNLOAD] = archive.read_bytes()[:16]
    github(monkeypatch, responses)
    assert update.main([]) != 0
    assert not (store / "active.json").exists()
    responses.update({LATEST: release(archive), DOWNLOAD: archive.read_bytes()})
    assert update.main([]) == 0
    assert active(store) == {"id": digest(archive)}


def test_imports_are_serialized_from_discovery_through_activation(store, archive_factory, monkeypatch):
    remote = archive_factory()
    local = archive_factory(after_groups="UPDATE Position SET x=7 WHERE instanceFormID=101")
    downloading, resume = threading.Event(), threading.Event()

    def delayed_download():
        downloading.set()
        assert resume.wait(5)
        return remote.read_bytes()

    github(monkeypatch, {LATEST: release(remote), DOWNLOAD: delayed_download})
    with ThreadPoolExecutor(2) as pool:
        first = pool.submit(update.main, [])
        assert downloading.wait(5)
        second = pool.submit(update.main, args(local))
        try:
            with pytest.raises(TimeoutError):
                second.result(timeout=0.2)
        finally:
            resume.set()
        assert first.result() == second.result() == 0
    assert active(store) == {"id": digest(local)}
    assert (snapshot(store, remote) / "map.db").exists()


@pytest.mark.parametrize("sql", [
    "UPDATE Position_PreGrouped SET lockLevel=NULL WHERE initiallyDisabled=1",
    "UPDATE Position_PreGrouped SET label='different' WHERE initiallyDisabled=1",
    "UPDATE Position_PreGrouped SET initiallyDisabled=0 WHERE initiallyDisabled=1",
    """UPDATE Position_PreGrouped SET count=count+1 WHERE initiallyDisabled=1;
       UPDATE Position_PreGrouped SET count=count-1 WHERE label='Test locker'""",
    """INSERT INTO Position_PreGrouped SELECT * FROM Position_PreGrouped WHERE initiallyDisabled=1;
       DELETE FROM Position_PreGrouped WHERE label='Test locker'""",
    """UPDATE Position_PreGrouped SET count=1 WHERE label='Test locker';
       INSERT INTO Position_PreGrouped SELECT * FROM Position_PreGrouped WHERE label='Test locker'""",
    """UPDATE Position_PreGrouped SET referenceFormID=900 WHERE initiallyDisabled=1;
       UPDATE Position SET referenceFormID=900 WHERE initiallyDisabled=1""",
    """UPDATE Position_PreGrouped SET spaceFormID=900 WHERE initiallyDisabled=1;
       UPDATE Position SET spaceFormID=900 WHERE initiallyDisabled=1""",
])
def test_rejects_wrong_group_keys_counts_and_parents(store, archive_factory, sql):
    def add_second_placement(db):
        db.execute("""INSERT INTO Position
            (instanceFormID,spaceFormID,referenceFormID,x,y,z,lockLevel,label,initiallyDisabled,rotX,rotY,rotZ)
            SELECT 103,spaceFormID,referenceFormID,x,y,z,lockLevel,label,0,0,0,0
            FROM Position WHERE instanceFormID=101""")

    good = archive_factory(prepare=add_second_placement)
    assert update.main(args(good)) == 0
    bad = archive_factory(prepare=add_second_placement, after_groups=sql)
    assert update.main(args(bad)) == 1
    assert active(store) == {"id": digest(good)}


def test_snapshot_is_private_even_under_shared_root(store, archive_factory):
    store.mkdir()
    store.chmod(0o755)
    archive = archive_factory()
    run = subprocess.run([sys.executable, "-m", "map76.update", *args(archive)], umask=0)
    assert run.returncode == 0
    directory = snapshot(store, archive)
    assert directory.parent.stat().st_mode & 0o777 == 0o700
    assert directory.stat().st_mode & 0o777 == 0o700
    retained = archive_factory(members={"old": b""})
    assert update.main(args(retained)) == 0
    snapshot(store, retained).chmod(0o755)
    directory.parent.chmod(0o755)
    directory.chmod(0o755)  # Directory made by the original importer.
    assert update.main(["--rollback", digest(archive)]) == 0
    assert directory.parent.stat().st_mode & 0o777 == 0o700
    assert directory.stat().st_mode & 0o777 == 0o700


@pytest.mark.parametrize(("field", "value"), [
    ("importedAt", None), ("importedAt", "yesterday"), ("importedAt", "2026-12-11"),
    ("release", 2110), ("gameVersion", ["1.7"]), ("archiveBytes", -5),
    ("counts", {"images": 1}), ("counts", {"images": 1, "spaces": True, "groups": 5, "placements": 5}),
    ("provenance", None), ("provenance", {"source": "local", "file": ""}),
    ("provenance", {"source": "github", "url": "https://github.com", "assetId": False, "releaseId": 1}),
    ("provenance", {"source": "github", "url": "https://", "assetId": 2, "releaseId": 1}),
    ("provenance", {"source": "unknown"}),
])
def test_rollback_refuses_malformed_manifest(store, archive_factory, field, value):
    old = archive_factory()
    current = archive_factory(members={"other": b""})
    assert update.main(args(old)) == update.main(args(current)) == 0
    path = snapshot(store, old) / "manifest.json"
    manifest = json.loads(path.read_text())
    if value is None:
        del manifest[field]
    else:
        manifest[field] = value
    path.write_text(json.dumps(manifest))
    assert update.main(["--rollback", digest(old)]) == 1
    assert active(store) == {"id": digest(current)}


@pytest.mark.parametrize("tag", ["2.1.1.0-PTS", "spotlight", "0.2.2172.0", "2.1.1.0-rc1"])
def test_offline_refuses_nonstable_release_tag(store, archive_factory, tag):
    assert update.main(args(archive_factory(), tag)) == 1
    assert not (store / "active.json").exists()


@pytest.mark.parametrize("unsupported", ["missing syscall", "filesystem"])
def test_offline_repair_uses_verified_bytes_before_switching(store, archive_factory, monkeypatch, capsys, unsupported):
    damaged = archive_factory()
    healthy = archive_factory(members={"other": b""})
    assert update.main(args(damaged)) == update.main(args(healthy)) == 0
    directory = snapshot(store, damaged)
    (directory / "map.db").write_bytes(b"corrupt")
    (directory / "manifest.json").write_text("{}")
    image = directory / "images" / f"{WORLD}.jpg"
    image.write_bytes(b"old image")
    before = directory.stat().st_ino
    bad_args = args(damaged)
    bad_args[1] = str(healthy)
    assert update.main(bad_args) == 1
    assert (directory / "map.db").read_bytes() == b"corrupt"
    assert active(store) == {"id": digest(healthy)}
    def not_supported(*args):
        ctypes.set_errno(errno.ENOTSUP)
        return -1

    libc = SimpleNamespace()
    if unsupported == "filesystem":
        libc.renamex_np = libc.renameat2 = not_supported
    with monkeypatch.context() as m:
        m.setattr(ctypes, "CDLL", lambda *a, **kw: libc)
        assert update.main(args(damaged)) == 1
    assert "--rollback" in capsys.readouterr().err
    assert active(store) == {"id": digest(healthy)}
    assert directory.stat().st_ino == before
    assert (directory / "manifest.json").read_text() == "{}"
    assert image.read_bytes() == b"old image"
    assert (directory / "map.db").read_bytes() == b"corrupt"
    assert update.main(args(damaged)) == 0
    assert digest(directory / "map.db") == digest(damaged.parent / "Mappalachia.db")
    assert update.main(["--rollback", digest(healthy)]) == 0


def test_repair_swap_precedes_selection_and_survives_fault(store, archive_factory, monkeypatch):
    target = archive_factory()
    healthy = archive_factory(members={"other": b""})
    assert update.main(args(target)) == update.main(args(healthy)) == 0
    directory = snapshot(store, target)
    image = directory / "images" / f"{WORLD}.jpg"
    image.write_bytes(b"old image")
    (directory / "map.db").write_bytes(b"old database")
    (directory / "manifest.json").write_text("{}")
    old_inode = directory.stat().st_ino
    healthy_dir = snapshot(store, healthy)
    healthy_inode = healthy_dir.stat().st_ino
    sync = update.sync_dir

    def fail_after_swap(path):
        if path == store / ".map76-stage":
            displaced = path / "snapshot"
            assert displaced.stat().st_ino == old_inode
            assert (displaced / "map.db").read_bytes() == b"old database"
            assert (displaced / "manifest.json").read_text() == "{}"
            raise OSError("injected sync error after publication")
        sync(path)

    with image.open("rb") as old_image, (directory / "map.db").open("rb") as old_db:
        with monkeypatch.context() as m:
            m.setattr(update, "sync_dir", fail_after_swap)
            assert update.main(args(target)) == 1
        assert old_image.read() == b"old image"
        assert old_db.read() == b"old database"
    assert active(store) == {"id": digest(healthy)}
    assert healthy_dir.stat().st_ino == healthy_inode
    assert snapshots.read_manifest(store, digest(healthy))["id"] == digest(healthy)
    assert directory.stat().st_ino != old_inode
    assert snapshots.read_manifest(store, digest(target))["id"] == digest(target)
    assert digest(directory / "map.db") == digest(target.parent / "Mappalachia.db")
    assert image.read_bytes() == fixture_jpeg()
    repaired_inode = directory.stat().st_ino
    assert update.main(args(target)) == 0
    assert active(store) == {"id": digest(target)}
    assert directory.stat().st_ino == repaired_inode


def test_only_installed_snapshot_can_be_repaired_in_place(store, archive_factory):
    archive = archive_factory()
    assert update.main(args(archive)) == 0
    image = snapshot(store, archive) / "images" / f"{WORLD}.jpg"
    image.unlink()
    assert update.main(args(archive)) == 0
    assert image.read_bytes() == fixture_jpeg()
    assert snapshots.active_manifest(store)["id"] == digest(archive)


def test_repair_removes_unverified_interior_image(store, archive_factory):
    archive = archive_factory()
    assert update.main(args(archive)) == 0
    image = snapshot(store, archive) / "images" / f"{INTERIOR}.jpg"
    image.write_bytes(fixture_jpeg())
    assert update.main(["--rollback", digest(archive)]) == 1
    assert update.main(args(archive)) == 0
    assert not image.exists()


@pytest.mark.parametrize("invalid", [
    "UPDATE Position_PreGrouped SET label='wrong' WHERE initiallyDisabled=1",
    "UPDATE MapMarker SET x=1e999",
])
def test_rollback_checks_older_snapshots_with_valid_file_hashes(store, archive_factory, invalid):
    good = archive_factory()
    legacy = archive_factory(after_groups=invalid)
    assert update.main(args(good)) == 0
    destination = snapshot(store, legacy)
    shutil.copytree(snapshot(store, good), destination)
    db_path = legacy.parent / "Mappalachia.db"
    shutil.copyfile(db_path, destination / "map.db")
    path = destination / "manifest.json"
    manifest = json.loads(path.read_text())
    manifest.update(id=digest(legacy), archiveSha256=digest(legacy),
                    archiveBytes=legacy.stat().st_size, databaseSha256=digest(db_path))
    path.write_text(json.dumps(manifest))
    assert update.main(["--rollback", digest(legacy)]) == 1
    assert active(store) == {"id": digest(good)}


@pytest.mark.parametrize("fault", ["sync", "cleanup"])
def test_post_activation_error_reports_new_selection(store, archive_factory, monkeypatch, capsys, fault):
    old = archive_factory()
    new = archive_factory(members={"other": b""})
    assert update.main(args(old)) == 0
    capsys.readouterr()
    with monkeypatch.context() as m:
        if fault == "sync":
            sync = update.sync_dir
            def broken_sync(path):
                if path == store:
                    raise OSError("injected durability error")
                sync(path)
            m.setattr(update, "sync_dir", broken_sync)
        else:
            def broken_cleanup(path):
                raise OSError("injected cleanup error")
            m.setattr(snapshots.shutil, "rmtree", broken_cleanup)
        assert update.main(args(new)) == 3
    assert active(store) == {"id": digest(new)}
    assert digest(new) in capsys.readouterr().err
    assert update.main(args(new)) == 0


def test_retry_does_not_select_until_published_directory_is_synced(store, archive_factory, monkeypatch):
    old = archive_factory()
    new = archive_factory(members={"other": b""})
    assert update.main(args(old)) == 0
    sync = update.sync_dir

    def broken_sync(path):
        if path == store / "snapshots":
            raise OSError("injected snapshot directory sync error")
        sync(path)

    with monkeypatch.context() as m:
        m.setattr(update, "sync_dir", broken_sync)
        assert update.main(args(new)) == 1
        assert snapshot(store, new).is_dir()
        assert update.main(args(new)) == 1
        assert active(store) == {"id": digest(old)}
    assert update.main(args(new)) == 0
