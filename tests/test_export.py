import gzip
import json
import re
import struct
import shutil
import subprocess
from contextlib import closing, contextmanager
from pathlib import Path

import pytest
from PIL import Image

from conftest import INTERIOR, STASH, WORLD, fixture_jpeg
from map76 import queries
from map76.snapshots import data_root, snapshot_dir


def split_group(db):
    db.executemany("""
        INSERT INTO Position (instanceFormID,spaceFormID,referenceFormID,x,y,z,lockLevel,label,initiallyDisabled,
                              rotX,rotY,rotZ)
        VALUES (?,?,?,1.123456789,2.000000002,3.14,NULL,'',0,0,0,0)
    """, ((i, WORLD, STASH) for i in range(100000, 108189)))


def test_catalog_matches_sqlite(tmp_path, install_snapshot):
    from map76.catalog import write_catalog

    digest = install_snapshot(prepare=split_group)
    with closing(queries.connect(snapshot_dir(data_root(), digest) / "map.db")) as db:
        write_catalog(db, tmp_path)
        catalog = json.loads(gzip.decompress((tmp_path / "search.bin").read_bytes()))
        assert catalog["entities"][str(STASH)] == ["", "LPI_Loot_CapsStash_Tin", "LVLI"]
        blocks = [(tmp_path / f"pins/{i}.bin").read_bytes() for i in range(2)]
        assert [len(b) for b in blocks] == [8192 * 28, 28]
        records = list(struct.iter_unpack("<Iddd", b"".join(blocks)))
        assert len(records) == 8193
        expected = queries.search(db, "", None, 0)["items"]
        assert len(expected) == len(catalog["groups"]) == 5
        for item, (space, base, lock, label, count, start) in zip(expected, catalog["groups"]):
            assert (space, base, lock, label, count) == tuple(
                item[k] for k in ("space", "base", "lock", "label", "count"))
            points = [tuple(p[k] for k in ("id", "x", "y", "z"))
                      for offset in range(0, count, 500)
                      for p in queries.points(db, space, base, lock, label, offset)["items"]]
            assert records[start:start + count] == points


def test_export_versions_and_limits(tmp_path, install_snapshot):
    from map76.export import build, check_limits

    output = tmp_path / "dist"
    first = install_snapshot()
    build(data_root(), output)
    second = install_snapshot(prepare=split_group)
    report = build(data_root(), output)
    status = json.loads((output / "status.json").read_text())
    assert status["ready"] and status["id"] == second and status["previous"] == first
    assert report["files"] == sum(f.is_file() for f in output.rglob("*"))
    assert (output / "404.html").is_file() and (output / "index.html").is_file()
    assert not [p for p in output.rglob("*") if p.suffix in {".db", ".zip", ".py"}]
    for digest in (first, second):
        base = output / "maps/v1" / digest
        assert (base / "search.bin").is_file()
        assert json.loads((base / f"context/{INTERIOR}.json").read_text())["entrances"][0]["id"] == 0x12E11
        assert not (base / f"tiles/{INTERIOR}").exists()
    check_limits(20000, 25 * 1024**2)
    for count, size in ((20001, 10), (10, 25 * 1024**2 + 1)):
        with pytest.raises(ValueError, match="Pages"):
            check_limits(count, size)


def test_tile_alignment(tmp_path, install_snapshot):
    from map76.export import build

    digest = install_snapshot(members={"img/cell/VTecAgCenter01.jpg": fixture_jpeg()})
    output = tmp_path / "dist"
    build(data_root(), output)
    tiles = output / "maps/v1" / digest / "tiles"
    assert len(list(tiles.rglob("*.jpg"))) == 341 + 21
    for space, size, edge in ((WORLD, 256, 15), (INTERIOR, 1024, 3)):
        for x, y, channel in ((0, 0, 0), (edge, 0, 2), (0, edge, 1)):
            with Image.open(tiles / f"{space}/4/{x}/{y}.jpg") as tile:
                assert tile.size == (size, size)
                rgb = tile.getpixel((size // 2, size // 2))
                assert rgb.index(max(rgb)) == channel


def test_failed_rebuild(tmp_path, install_snapshot):
    from map76.export import build

    digest = install_snapshot()
    output = tmp_path / "dist"
    output.mkdir()
    unrelated = output / "notes.txt"
    unrelated.write_text("Keep this file")
    with pytest.raises(ValueError, match="output"):
        build(data_root(), output)
    assert unrelated.read_text() == "Keep this file"
    output = tmp_path / "site"
    build(data_root(), output)
    before = (output / "status.json").read_bytes()
    (snapshot_dir(data_root(), digest) / "map.db").write_bytes(b"broken")
    with pytest.raises(ValueError, match="checksum"):
        build(data_root(), output)
    assert (output / "status.json").read_bytes() == before
    assert (output / f"maps/v1/{digest}/pins/0.bin").is_file()


def test_failed_feedback_export(tmp_path, install_snapshot, monkeypatch):
    from map76.export import build

    install_snapshot()
    output = tmp_path / "dist"
    build(data_root(), output)
    board = output / "feedback"
    previous = (output / "status.json").read_bytes()
    assert b"https://feedback.withlinda.dev" in (board / "index.html").read_bytes()
    assert b"127.0.0.1" not in (board / "index.html").read_bytes()
    install_snapshot(prepare=split_group)

    # Break the output at the external build boundary, before Python validates it.
    def broken_build(command, **kwargs):
        if failure == "error":
            raise subprocess.CalledProcessError(1, command)
        target = Path(command[command.index("--outDir") + 1])
        shutil.copytree(board, target)
        css = next((target / "_astro").glob("*.css"))
        if failure == "missing":
            css.unlink()
        elif failure == "empty":
            (target / "privacy/index.html").write_bytes(b"")
        elif failure == "linked":
            css.unlink()
            css.symlink_to(data_root() / "active.json")
        elif failure == "extra":
            (target / "private.db").write_bytes(b"private")
        elif failure == "hardlink":
            css.unlink()
            css.hardlink_to(data_root() / "active.json")
        elif failure == "unused":
            (target / "_astro/unused.12345678.js").write_text("private")
        elif failure == "form":
            form = next((target / "_astro").glob("FeedbackForm.*.js"))
            html = target / "index.html"
            html.write_text(re.sub(r"<script[^>]*" + re.escape(form.name) + r"[^>]*></script>", "", html.read_text()))
            form.unlink()
        elif failure == "oversize":
            with css.open("ab") as stream:
                stream.truncate(25 * 1024**2 + 1)

    monkeypatch.setattr(subprocess, "run", broken_build)
    for failure in ("error", "missing", "empty", "linked", "extra", "oversize", "hardlink", "unused", "form"):
        with pytest.raises(ValueError, match="Pages" if failure == "oversize" else "(?i)feedback"):
            build(data_root(), output)
        assert (output / "status.json").read_bytes() == previous
        assert (board / "index.html").is_file()


@pytest.mark.parametrize("inner", ["private", "site"])
def test_case_alias_cannot_nest_private_and_public_files(tmp_path, inner):
    from map76.export import build

    outer = tmp_path / "dist"
    outer.mkdir()
    alias = tmp_path / "DIST"
    if not alias.exists():
        pytest.skip("Case-sensitive volume")
    assert alias.samefile(outer)
    nested = alias / "nested"
    root, output = (nested, outer) if inner == "private" else (outer, nested)
    with pytest.raises(ValueError, match="separate"):
        build(root, output)
    assert not (root / ".update.lock").exists()


@pytest.mark.parametrize("name", ["style.css", "search-worker.js", "vendor/leaflet"])
def test_unsafe_assets_cannot_replace_site(tmp_path, install_snapshot, monkeypatch, name):
    from map76 import export

    digest = install_snapshot()
    output = tmp_path / "dist"
    export.build(data_root(), output)
    original = export.STATIC
    source = shutil.copytree(original, tmp_path / "static")
    monkeypatch.setattr(export, "STATIC", source)
    asset = source / name
    if name == "style.css":
        asset.unlink()
        asset.symlink_to(snapshot_dir(data_root(), digest) / f"images/{WORLD}.jpg")
    elif name == "vendor/leaflet":
        asset.rename(tmp_path / "external")
        asset.symlink_to(tmp_path / "external")
    else:
        asset.write_bytes(b"")
    with pytest.raises(ValueError, match="asset"):
        export.build(data_root(), output)
    for file in ("style.css", "search-worker.js", "vendor/leaflet/leaflet.js"):
        assert (output / "static" / file).read_bytes() == (original / file).read_bytes()


def test_cleanup_error_reports_installed_export(tmp_path, install_snapshot, monkeypatch, capsys):
    from map76 import export

    monkeypatch.chdir(tmp_path)
    install_snapshot()
    assert export.main() == 0
    next_id = install_snapshot(prepare=split_group)
    workspace = export.update_workspace

    @contextmanager
    def cleanup_error(root):
        with workspace(root) as stage:
            yield stage
        raise OSError("cleanup error")

    monkeypatch.setattr(export, "update_workspace", cleanup_error)
    assert export.main() == 3
    assert json.loads((tmp_path / "dist/status.json").read_text())["id"] == next_id
    assert "installed" in capsys.readouterr().err
