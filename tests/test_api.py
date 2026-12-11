import hashlib
import io
import json
import os
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

import pytest
from flask import Flask
from PIL import Image

from conftest import INTERIOR, STASH, WORLD, WORLD_IMAGE, fixture_jpeg
from map76 import queries, update
from map76.app import create_app


@pytest.fixture
def site(tmp_path, monkeypatch, archive_factory):
    root = tmp_path / "map data #1?"
    monkeypatch.setenv("MAP76_DATA", str(root))
    app = create_app(root)
    app.testing = True

    def install(**kwargs):
        archive = archive_factory(**kwargs)
        digest = hashlib.sha256(archive.read_bytes()).hexdigest()
        assert update.main(["--archive", str(archive), "--sha256", digest, "--tag", "2.1.1.0"]) == 0
        return "/api/" + digest

    return app.test_client(), install, root


def placement(db, instance, *, space=WORLD, base=STASH, lock="", label="", destination=None, disabled=0):
    db.execute("""INSERT INTO Position
        (instanceFormID,spaceFormID,referenceFormID,x,y,z,lockLevel,label,
         teleportsToFormID,initiallyDisabled,rotX,rotY,rotZ)
        VALUES (?,?,?,1,2,3,?,?,?,?,0,0,0)""", (instance, space, base, lock, label, destination, disabled))


def points_args(item):
    return {key: item[key] for key in ("space", "base", "label", "lock") if item[key] is not None}


def jpeg(color):
    with io.BytesIO() as buffer:
        Image.new("RGB", (256, 256), color).save(buffer, "JPEG")
        return buffer.getvalue()


def tile_color(response):
    assert response.status_code == 200
    assert response.mimetype == "image/jpeg"
    with Image.open(io.BytesIO(response.data)) as tile:
        assert tile.format == "JPEG"
        assert tile.size == (256, 256)
        return tile.getpixel((128, 128))


def test_status_sees_first_import_replacement_and_rollback_without_restarting(site):
    client, install, _ = site
    status = client.get("/api/status")
    assert status.status_code == 503
    assert status.json["ready"] is False
    assert "map76.update" in status.json["error"]
    assert status.cache_control.no_store

    old = install()
    old_id = old.split("/")[-1]
    status = client.get("/api/status")
    assert status.json == {"ready": True, "id": old_id, "gameVersion": "1.7.28.12", "release": "2.1.1.0"}
    assert status.cache_control.no_store
    tile = f"/tiles/{WORLD}/1/1/0.jpg"
    assert tile_color(client.get(old + tile)) == pytest.approx((0, 0, 255), abs=3)

    new = install(prepare=lambda db: db.execute("UPDATE Entity SET displayName='Spare change' WHERE entityFormID=?",
                                                (STASH,)), members={WORLD_IMAGE: jpeg("orange")})
    assert client.get("/api/status").json["id"] == new.split("/")[-1]
    assert tile_color(client.get(new + tile)) == pytest.approx((255, 165, 0), abs=3)
    assert client.get(new + "/search?q=spare").json["items"]
    assert client.get(old + "/search?q=spare").json == {"items": [], "more": False}
    assert tile_color(client.get(old + tile)) == pytest.approx((0, 0, 255), abs=3)
    assert update.main(["--rollback", old_id]) == 0
    assert client.get("/api/status").json["id"] == old_id
    assert client.get(new + "/search?q=spare").json["items"]


def test_duplicate_spaces_have_own_ids_calibration_and_optional_image(site):
    client, install, _ = site

    def sister(db):
        db.execute("""INSERT INTO Space SELECT 123,'Sister',spaceDisplayName,0,1,100,200,300,0,0
                      FROM Space WHERE spaceFormID=?""", (INTERIOR,))
        placement(db, 777, space=123)

    version = install(prepare=sister, members={"img/cell/Sister.jpg": jpeg("orange")})
    reply = client.get(version + "/spaces")
    spaces = {space["id"]: space for space in reply.json}
    assert spaces[WORLD] == {"id": WORLD, "name": "Appalachia", "editor": "APPALACHIA", "world": True,
                             "cx": -500, "cy": 135, "range": 582550, "image": True}
    assert spaces[INTERIOR] == {"id": INTERIOR, "name": "Vault-Tec Ag Research Center", "editor": "VTecAgCenter01",
                                "world": False, "cx": -215.91340661793947, "cy": 1247.9536760821939,
                                "range": 3820.86108751595, "image": False}
    assert spaces[123] == {"id": 123, "name": spaces[INTERIOR]["name"], "editor": "Sister", "world": False,
                           "cx": 100, "cy": 200, "range": 300, "image": True}
    assert client.get(version + f"/tiles/{INTERIOR}/0/0/0.jpg").status_code == 404
    assert tile_color(client.get(version + "/tiles/123/0/0/0.jpg")) == pytest.approx((255, 165, 0), abs=3)
    assert client.get(version + "/context/123").json == {"landmarks": [], "entrances": []}
    [sister_group] = client.get(version + "/search?space=123&q=caps+stash").json["items"]
    assert sister_group["space"] == 123
    assert client.get(version + "/points", query_string=points_args(sister_group)).json["items"] == [
        {"id": 777, "x": 1, "y": 2, "z": 3}]
    assert reply.cache_control.public and reply.cache_control.immutable


def test_group_identity_round_trips_for_unnamed_objects_and_disabled_points_are_excluded(site):
    client, install, _ = site
    version = install(prepare=lambda db: placement(db, 200, lock=None))
    reply = client.get(version + "/search", query_string={"q": "Caps  Stash", "space": WORLD})
    assert reply.cache_control.immutable
    assert reply.json["more"] is False
    items = reply.json["items"]
    assert len(items) == 2
    assert {row["lock"] for row in items} == {None, ""}
    for item in items:
        assert item == {"space": WORLD, "base": STASH, "label": "", "lock": item["lock"],
                        "name": "LPI_Loot_CapsStash_Tin", "editor": "LPI_Loot_CapsStash_Tin",
                        "category": "LVLI", "count": 1}
        points = client.get(version + "/points", query_string=points_args(item))
        assert points.cache_control.immutable
        expected = ({"id": 200, "x": 1, "y": 2, "z": 3} if item["lock"] is None else
                    {"id": 0x7EC7, "x": 88494.2890625, "y": -41853.2109375, "z": 24880.638671875})
        assert points.json == {"items": [expected], "more": False}

    interior = client.get(version + "/search", query_string={"q": "caps stash", "space": INTERIOR}).json["items"]
    assert {(row["lock"], row["label"]) for row in interior} == {("", ""), ("RequiresKey", "Test locker")}
    found = [client.get(version + "/points", query_string=points_args(row)).json["items"][0] for row in interior]
    assert sorted(found, key=lambda p: p["id"]) == [
        {"id": 101, "x": 20, "y": -30, "z": 40},
        {"id": 0x133B1, "x": -763.5094, "y": 2781.3699, "z": 312.7044},
    ]


def test_search_matches_literal_wildcards_backslashes_display_name_and_label(site):
    client, install, _ = site
    version = install(prepare=lambda db: placement(db, 200, base=100, label=r"100%_off\sale"))
    for q in ("%", "%_", "\\", "off sale"):
        reply = client.get(version + "/search", query_string={"q": q}).json
        assert [row["label"] for row in reply["items"]] == [r"100%_off\sale"]
    # '_' matches real underscores in the stash editor ID, but not the unlabelled door.
    items = client.get(version + "/search", query_string={"q": "_"}).json["items"]
    assert len(items) == 4 and all(row["base"] == STASH or row["label"] for row in items)
    assert client.get(version + "/search?q=locker").json["items"][0]["label"] == "Test locker"
    assert client.get(version + "/search?q=%27").json == {"items": [], "more": False}


def test_search_and_points_page_through_whole_group_in_stable_order(site):
    client, install, _ = site

    def many(db):
        for i in range(59):
            placement(db, 1000 + i, label=f"Tied group {i:02d}")
        for i in range(510):
            placement(db, 2000 + i, label="Many")

    version = install(prepare=many)

    def pages(route, args):
        first = client.get(version + route, query_string=args).json
        assert first["items"] and first["more"] is True
        second = client.get(version + route, query_string={**args, "offset": len(first["items"])}).json
        assert second["items"] and second["more"] is False
        assert client.get(version + route, query_string=args).json == first
        all_items = first["items"] + second["items"]
        assert client.get(version + route, query_string={**args, "offset": len(all_items)}).json == {
            "items": [], "more": False}
        return all_items

    rows = pages("/search", {"space": WORLD, "q": "tied"})
    assert sorted(r["label"] for r in rows) == [f"Tied group {i:02d}" for i in range(59)]
    [group] = client.get(version + "/search?q=Many").json["items"]
    assert group["count"] == 510
    points = pages("/points", points_args(group))
    assert [p["id"] for p in points] == list(range(2000, 2510))
    assert any(row["space"] == INTERIOR for row in client.get(version + "/search?q=&space=").json["items"])


def test_context_only_uses_enabled_direct_outdoor_doors_for_this_interior(site):
    client, install, _ = site

    def doors(db):
        placement(db, 501, base=100, destination=INTERIOR, disabled=1)
        placement(db, 502, base=100, space=INTERIOR, destination=INTERIOR)
        placement(db, 503, base=100, destination=INTERIOR)
        placement(db, 504, base=100, space=INTERIOR, destination=WORLD)

    version = install(prepare=doors)
    context = client.get(version + f"/context/{INTERIOR}")
    assert context.json == {"landmarks": [], "entrances": [
        {"id": 503, "space": WORLD, "x": 1, "y": 2, "z": 3},
        {"id": 0x12E11, "space": WORLD, "x": -118731.046875, "y": 17103.208984375, "z": 2467.45385742187},
    ]}
    assert context.cache_control.immutable
    assert client.get(version + f"/context/{WORLD}").json == {"landmarks": [
        {"name": "Foundation", "x": 37448.71484375, "y": -102945.9921875},
        {"name": "Vault 76", "x": -103674.5703125, "y": 93906.375},
    ], "entrances": []}


def test_parallel_viewport_tiles_use_xyz_top_left_and_are_repeatable(site):
    client, install, _ = site
    version = install(members={WORLD_IMAGE: fixture_jpeg()})
    paths = ["1/1/0", "1/0/1", "4/15/0", "4/0/15", "4/15/15", "4/0/0"]
    colors = [(0, 0, 255), (0, 128, 0), (0, 0, 255), (0, 128, 0), (255, 255, 0), (255, 0, 0)]

    def request_tile(path):
        return client.application.test_client().get(f"{version}/tiles/{WORLD}/{path}.jpg")

    # Observe real JPEG reads on the server before opening the responses on the client.
    with patch.object(Image, "open", wraps=Image.open) as image_open:
        with ThreadPoolExecutor(max_workers=6) as pool:
            viewport = list(pool.map(request_tile, paths))
        assert image_open.call_count == 1
    for path, response, color in zip(paths, viewport, colors, strict=True):
        assert tile_color(response) == pytest.approx(color, abs=3)
        assert response.cache_control.public and response.cache_control.immutable and response.cache_control.max_age > 0
        assert request_tile(path).data == response.data


def test_invalid_and_oversized_inputs_give_uncached_json_errors(site):
    client, install, _ = site
    version = install()
    for suffix in ("/search?offset=-1", "/search?offset=1.2", "/search?offset=99999999999999",
                   "/search?space=4no", "/search?space=4294967296", "/search?q=%00Door",
                   "/search?q=" + "a" * 500, "/search?space=1&space=2", "/search?limit=99999",
                   "/points?space=1", "/points?base=2", "/points?space=1&base=0x42",
                   "/context/-1", f"/tiles/{WORLD}/5/0/0.jpg", f"/tiles/{WORLD}/4/0/16.jpg",
                   f"/tiles/{WORLD}/1/2/1.jpg", f"/tiles/{WORLD}/0/-1/0.jpg"):
        response = client.get(version + suffix)
        assert response.status_code == 400, suffix
        assert response.json["error"] and response.cache_control.no_store
    for suffix in ("/search?space=222", "/context/222", "/points?space=222&base=100", "/tiles/222/0/0/0.jpg"):
        response = client.get(version + suffix)
        assert response.status_code == 404, suffix
        assert response.json["error"] and response.cache_control.no_store
    assert client.get("/api/not-a-digest/spaces").status_code == 400
    unknown = client.get("/api/" + "0" * 64 + "/spaces")
    assert unknown.status_code == 404 and unknown.json["error"]


def test_missing_data_and_incomplete_version_never_serve_cached_success(site):
    client, install, root = site
    version = install()
    assert client.get(version + "/spaces").status_code == 200
    (root / "snapshots" / version.split("/")[-1] / "map.db").unlink()
    assert client.get("/api/status").json["ready"] is False
    response = client.get(version + "/spaces")
    assert response.status_code == 503 and response.json["error"] and response.cache_control.no_store
    for bad in ("{", "[]", '{"id":3}'):
        (root / "active.json").write_text(bad)
        response = client.get("/api/status")
        assert response.status_code == 503 and response.json["ready"] is False


@pytest.mark.parametrize("damage", ["release", "inventory", "interior_image"])
def test_incomplete_snapshot_is_unavailable_to_status_and_version_routes(site, damage):
    client, install, root = site
    version = install(members={"img/cell/VTecAgCenter01.jpg": fixture_jpeg()})
    directory = root / "snapshots" / version.split("/")[-1]
    if damage == "interior_image":
        (directory / "images" / f"{INTERIOR}.jpg").unlink()
    else:
        path = directory / "manifest.json"
        manifest = json.loads(path.read_text())
        if damage == "release":
            manifest["release"] = ["2.1.1.0"]
        else:
            del manifest["imageSha256"][str(WORLD)]
        path.write_text(json.dumps(manifest))
    status = client.get("/api/status")
    assert status.status_code == 503 and status.json["ready"] is False
    for route in ("/search", f"/tiles/{WORLD}/0/0/0.jpg"):
        response = client.get(version + route)
        assert response.status_code == 503 and response.json["error"] and response.cache_control.no_store


def test_reader_rejects_database_writes_and_handles_a_damaged_database(site):
    client, install, root = site
    version = install()
    path = root / "snapshots" / version.split("/")[-1] / "map.db"
    with closing(queries.connect(path)) as db:
        with pytest.raises(sqlite3.OperationalError, match="readonly"):
            db.execute("DELETE FROM Position")
    path.write_bytes(b"broken fixture")
    status = client.get("/api/status")
    assert status.status_code == 503 and status.json["ready"] is False
    response = client.get(version + "/search")
    assert response.status_code == 503 and response.json["error"] and response.cache_control.no_store


def test_old_active_snapshot_with_bad_coordinates_never_serves_infinity(site):
    client, install, root = site
    version = install()
    directory = root / "snapshots" / version.split("/")[-1]
    db_path = directory / "map.db"
    with closing(sqlite3.connect(db_path)) as db, db:
        db.execute("UPDATE MapMarker SET x=1e999 WHERE label='Vault 76'")
    path = directory / "manifest.json"
    manifest = json.loads(path.read_text())
    manifest.pop("coordinateValidation", None)  # Manifest from before the coordinate checks.
    manifest["databaseSha256"] = hashlib.sha256(db_path.read_bytes()).hexdigest()
    path.write_text(json.dumps(manifest))
    for route in (version + f"/context/{WORLD}", "/api/status"):
        response = client.get(route)
        assert response.status_code == 503 and response.cache_control.no_store
        assert response.json["error"] and b"Infinity" not in response.data


def test_no_download_route_for_private_sources(site):
    client, install, _ = site
    version = install()
    directory = "/snapshots/" + version.split("/")[-1]
    for prefix in ("", "/static", "/data", "/static/data"):
        for suffix in ("/map.db", "/manifest.json", f"/images/{WORLD}.jpg"):
            assert client.get(prefix + directory + suffix).status_code == 404


def test_rejects_data_directory_inside_public_static_folder(site):
    client, _, _ = site
    with pytest.raises(ValueError, match="static"):
        create_app(Path(client.application.static_folder) / "map data")


def test_static_serves_only_listed_client_assets(site, tmp_path):
    client, _, _ = site
    client.application.static_folder = str(tmp_path / "public")
    public = Path(client.application.static_folder)
    (public / "vendor/leaflet").mkdir(parents=True)
    for name in ("app.js", "vendor/leaflet/leaflet.css", "map.db", "vendor/leaflet/data.zip"):
        (public / name).write_text(name)
    (public / "style.css").symlink_to(public / "map.db")
    for name in ("app.js", "vendor/leaflet/leaflet.css"):
        assert client.get("/static/" + name).data == name.encode()
    for name in ("map.db", "vendor/leaflet/data.zip", "style.css"):
        assert client.get("/static/" + name).status_code == 404


def test_static_rejects_case_alias_with_nonexistent_data_descendants(tmp_path, monkeypatch):
    public = tmp_path / "static"
    public.mkdir()
    alias = tmp_path / "STATIC"
    if not alias.exists():
        # On case-sensitive volumes, exercise an equivalent filesystem alias.
        alias.symlink_to(public, target_is_directory=True)
    assert alias.samefile(public)
    monkeypatch.setattr(Flask, "static_folder", property(lambda self: str(public), Flask.static_folder.fset))
    with pytest.raises(ValueError, match="static"):
        create_app(alias / "not-yet-created" / "map data")


@pytest.mark.parametrize("replace", ["manifest", "database"])
def test_version_mismatch_blocks_all_warm_routes_until_repaired(site, replace):
    client, install, root = site
    version = install()
    routes = ["/api/status", *(version + suffix for suffix in
              ("/spaces", "/search", f"/points?space={WORLD}&base={STASH}",
               f"/context/{WORLD}", f"/tiles/{WORLD}/0/0/0.jpg"))]
    assert all(client.get(url).status_code == 200 for url in routes)
    path = root / "snapshots" / version.split("/")[-1] / ("manifest.json" if replace == "manifest" else "map.db")
    original = path.read_bytes()
    temporary = path.with_suffix(".replacement")
    temporary.write_bytes(original)
    if replace == "manifest":
        temporary.write_bytes(original.replace(b"1.7.28.12", b"1.7.28.13"))
    else:
        with closing(sqlite3.connect(temporary)) as db, db:
            db.execute("UPDATE Meta SET value='1.7.28.13' WHERE key='GameVersion'")
    stamp = path.stat().st_mtime_ns
    os.utime(temporary, ns=(stamp, stamp))
    temporary.replace(path)
    for url in routes:
        response = client.get(url)
        assert response.status_code == 503 and response.cache_control.no_store, url
    temporary.write_bytes(original)
    temporary.replace(path)
    assert all(client.get(url).status_code == 200 for url in routes)


def test_warm_and_new_tiles_read_restored_pixels_after_same_digest_repair(site, tmp_path):
    client, install, root = site
    version = install()
    digest = version.split("/")[-1]
    path = root / "snapshots" / digest / "images" / f"{WORLD}.jpg"
    path.write_bytes(jpeg("orange"))
    route = f"{version}/tiles/{WORLD}/1/"
    assert tile_color(client.get(route + "1/0.jpg")) == pytest.approx((255, 165, 0), abs=3)
    [archive] = tmp_path.glob("*/Mappalachia.zip")
    assert update.main(["--archive", str(archive), "--sha256", digest, "--tag", "2.1.1.0"]) == 0
    assert tile_color(client.get(route + "1/0.jpg")) == pytest.approx((0, 0, 255), abs=3)
    assert tile_color(client.get(route + "0/1.jpg")) == pytest.approx((0, 128, 0), abs=3)


def test_search_and_points_without_rowid(site):
    client, install, _ = site
    label = "Map locker " + "x" * 1024

    def placements(db):
        placement(db, 301, label=label, lock=None)
        placement(db, 302, label=label, lock="")
        placement(db, 303, label=label, lock=None, space=INTERIOR)

    version = install(prepare=placements, after_groups="""
        ALTER TABLE Position_PreGrouped RENAME TO old_groups;
        CREATE TABLE Position_PreGrouped (
            storage_key TEXT PRIMARY KEY, spaceFormID INTEGER NOT NULL, referenceFormID INTEGER NOT NULL,
            lockLevel TEXT, label TEXT, count INTEGER NOT NULL, initiallyDisabled INTEGER NOT NULL
        ) WITHOUT ROWID;
        INSERT INTO Position_PreGrouped SELECT printf('bucket-%d', rowid), * FROM old_groups;
        DROP TABLE old_groups;
    """)
    reply = client.get(version + "/search", query_string={"q": "Door", "space": WORLD})
    assert reply.status_code == 200
    [ordinary] = reply.json["items"]
    assert "group" not in ordinary
    assert client.get(version + "/points", query_string=points_args(ordinary)).json["items"][0]["id"] == 0x12E11

    rows = client.get(version + "/search?q=Map+locker").json["items"]
    assert len(rows) == 3
    expected = {(WORLD, None): 301, (WORLD, ""): 302, (INTERIOR, None): 303}
    for row in rows:
        args = {"space": row["space"], "base": row["base"], "group": row["group"]}
        assert client.get(version + "/points", query_string=args).json == {
            "items": [{"id": expected[row["space"], row["lock"]], "x": 1, "y": 2, "z": 3}], "more": False}
        assert not client.get(version + "/points", query_string={**args, "group": "1"}).json["items"]
    assert len({row["group"] for row in rows}) == 3


def test_legacy_decimal_key_uses_declared_rowid_on_without_rowid_table(site):
    client, install, _ = site
    version = install(prepare=lambda db: placement(db, 301, label="x" * 1025), after_groups="""
        ALTER TABLE Position_PreGrouped RENAME TO old_groups;
        CREATE TABLE Position_PreGrouped (
            RowID INTEGER PRIMARY KEY, spaceFormID INTEGER NOT NULL, referenceFormID INTEGER NOT NULL,
            lockLevel TEXT, label TEXT, count INTEGER NOT NULL, initiallyDisabled INTEGER NOT NULL
        ) WITHOUT ROWID;
        INSERT INTO Position_PreGrouped
        SELECT CASE WHEN length(label) > 1024 THEN 5 ELSE rowid + 10 END, * FROM old_groups;
        DROP TABLE old_groups;
    """)
    response = client.get(version + "/points", query_string={"space": WORLD, "base": STASH, "group": "5"})
    assert response.status_code == 200
    assert response.json == {"items": [{"id": 301, "x": 1, "y": 2, "z": 3}], "more": False}


def test_compact_group_selects_untransportable_lock_and_label_after_restart(site):
    client, install, root = site
    common = "Long key " + "🧭" * 4000

    def groups(db):
        for instance, lock, label in ((201, "", common), (202, "", common + "!"),
                                      (203, common, "Long lock"), (204, "A\x00B", "Long with NUL")):
            placement(db, instance, lock=lock, label=label)
        placement(db, 205, lock="", label=common, disabled=1)

    version = install(prepare=groups, after_groups="""
        UPDATE Position_PreGrouped SET rowid=-9223372036854775808 WHERE label='Long with NUL';
        UPDATE Position_PreGrouped SET rowid=9223372036854775807 WHERE label='Long lock';
    """)
    rows = client.get(version + "/search?q=Long").json["items"]
    assert len(rows) == 4
    fresh = create_app(root).test_client()
    expected = {("", common): 201, ("", common + "!"): 202, (common, "Long lock"): 203,
                ("A\x00B", "Long with NUL"): 204}
    for row in rows:
        key = row["group"]
        assert isinstance(key, str) and len(key) == 64
        args = {"space": WORLD, "base": STASH, "group": key}
        reply = fresh.get(version + "/points", query_string=args)
        assert reply.json == {"items": [{"id": expected[(row["lock"], row["label"])], "x": 1, "y": 2, "z": 3}],
                              "more": False}
        assert not fresh.get(version + "/points", query_string={**args, "space": INTERIOR}).json["items"]
        assert not fresh.get(version + "/points", query_string={**args, "base": 100}).json["items"]
        assert fresh.get(version + "/points", query_string={**args, "label": ""}).status_code == 400
        assert fresh.get(version + "/points", query_string={**args, "group": "1" * 80}).status_code == 400
        assert not fresh.get(version + "/points", query_string={**args, "offset": 1}).json["items"]
    # Older immutable search responses can still carry a decimal group key.
    for key, instance in (("-9223372036854775808", 204), ("9223372036854775807", 203)):
        args = {"space": WORLD, "base": STASH, "group": key}
        assert fresh.get(version + "/points", query_string=args).json["items"][0]["id"] == instance
    for token in ("9223372036854775808", "-9223372036854775809", "", "1.5"):
        assert fresh.get(version + "/points", query_string={"base": STASH, "space": WORLD, "group": token}
                          ).status_code == 400


def test_compact_key_accounts_for_encoded_lock_and_label_together(site):
    client, install, root = site
    pairs = [("", "é" * 700), ("é" * 350, "é" * 350), ("~" * 700, "~" * 700)]

    def add_groups(db):
        for index, (lock, label) in enumerate(pairs):
            placement(db, 800 + index, lock=lock, label=label)
        placement(db, 810, lock="a" * 900, label="b" * 900)

    version = install(prepare=add_groups)
    rows = client.get(version + "/search?q=caps+stash").json["items"]
    fresh = create_app(root).test_client()
    for index, pair in enumerate(pairs):
        row = next(row for row in rows if (row["lock"], row["label"]) == pair)
        assert "group" in row
        args = {"space": row["space"], "base": row["base"], "group": row["group"]}
        assert fresh.get(version + "/points", query_string=args).json["items"][0]["id"] == 800 + index
    assert "group" not in next(row for row in rows if row["lock"] == "a" * 900)
