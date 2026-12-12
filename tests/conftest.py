import hashlib
import io
import sqlite3
import zipfile
from contextlib import closing, contextmanager
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from tempfile import mkdtemp
from threading import Thread

import pytest
from PIL import Image

from map76 import update


WORLD = 2480661
INTERIOR = 75171
STASH = 0x00528649
WORLD_IMAGE = "img/wrld/Appalachia_menu.jpg"

# The subset of final Preprocessor tables used by the web map.
SCHEMA = """
CREATE TABLE Meta (key TEXT NOT NULL UNIQUE PRIMARY KEY, value TEXT) STRICT;
CREATE TABLE Entity (entityFormID INTEGER PRIMARY KEY, displayName TEXT, editorID TEXT NOT NULL,
    signature TEXT NOT NULL, boundX1 INTEGER, boundY1 INTEGER, boundZ1 INTEGER,
    boundX2 INTEGER, boundY2 INTEGER, boundZ2 INTEGER) STRICT;
CREATE TABLE Space (spaceFormID INTEGER PRIMARY KEY, spaceEditorID TEXT NOT NULL,
    spaceDisplayName TEXT NOT NULL, isWorldspace INTEGER NOT NULL, isInstanceable INTEGER NOT NULL,
    centerX REAL NOT NULL, centerY REAL NOT NULL, maxRange REAL NOT NULL,
    northAngle REAL NOT NULL, isPrimaryWorldspace INTEGER NOT NULL) STRICT;
CREATE TABLE Position (spaceFormID INTEGER NOT NULL REFERENCES Space(spaceFormID),
    x REAL NOT NULL, y REAL NOT NULL, z REAL NOT NULL, lockLevel TEXT, primitiveShape TEXT,
    boundX REAL, boundY REAL, boundZ REAL, rotX REAL NOT NULL, rotY REAL NOT NULL, rotZ REAL NOT NULL,
    referenceFormID INTEGER NOT NULL REFERENCES Entity(entityFormID),
    teleportsToFormID INTEGER REFERENCES Space(spaceFormID), label TEXT NOT NULL,
    instanceFormID INTEGER PRIMARY KEY, initiallyDisabled INTEGER NOT NULL) STRICT;
CREATE TABLE Position_PreGrouped (spaceFormID INTEGER NOT NULL REFERENCES Space(spaceFormID),
    referenceFormID INTEGER NOT NULL REFERENCES Entity(entityFormID), lockLevel TEXT, label TEXT,
    count INTEGER NOT NULL, initiallyDisabled INTEGER NOT NULL) STRICT;
CREATE TABLE MapMarker (x REAL NOT NULL, y REAL NOT NULL, label TEXT NOT NULL,
    icon TEXT NOT NULL, spaceFormID INTEGER NOT NULL REFERENCES Space(spaceFormID)) STRICT;
"""


def fixture_jpeg():
    image = Image.new("RGB", (256, 256), "red")
    image.paste("blue", (128, 0, 256, 128))
    image.paste("green", (0, 128, 128, 256))
    image.paste("yellow", (128, 128, 256, 256))
    data = io.BytesIO()
    image.save(data, "JPEG")
    return data.getvalue()


@pytest.fixture
def archive_factory(tmp_path):
    """Make a private ZIP; prepare(db) can add placements before groups are built."""
    def make(*, prepare=None, after_groups="", members=None, world_image=True):
        directory = Path(mkdtemp(dir=tmp_path))
        db_path = directory / "Mappalachia.db"
        with closing(sqlite3.connect(db_path)) as db, db:
            db.executescript(SCHEMA)
            db.execute("INSERT INTO Meta VALUES ('GameVersion', '1.7.28.12')")
            db.executemany("INSERT INTO Space VALUES (?,?,?,?,?,?,?,?,?,?)", [
                (WORLD, "APPALACHIA", "Appalachia", 1, 0, -500, 135, 582550, 0, 1),
                (INTERIOR, "VTecAgCenter01", "Vault-Tec Ag Research Center", 0, 0,
                 -215.91340661793947, 1247.9536760821939, 3820.86108751595, 0, 0),
            ])
            db.executemany(
                "INSERT INTO Entity (entityFormID,displayName,editorID,signature) VALUES (?,?,?,?)",
                [(STASH, "", "LPI_Loot_CapsStash_Tin", "LVLI"),
                 (100, "Door", "TestDoor", "DOOR")],
            )
            db.executemany("""
                INSERT INTO Position
                (instanceFormID,spaceFormID,referenceFormID,x,y,z,lockLevel,label,
                 teleportsToFormID,initiallyDisabled,rotX,rotY,rotZ) VALUES (?,?,?,?,?,?,?,?,?,?,0,0,0)
            """, [
                (0x00007EC7, WORLD, STASH, 88494.2890625, -41853.2109375, 24880.638671875,
                 "", "", None, 0),
                (0x000133B1, INTERIOR, STASH, -763.5094, 2781.3699, 312.7044, "", "", None, 0),
                (0x00012E11, WORLD, 100, -118731.046875, 17103.208984375, 2467.45385742187,
                 None, "", INTERIOR, 0),
                (101, INTERIOR, STASH, 20, -30, 40, "RequiresKey", "Test locker", None, 0),
                (102, WORLD, STASH, 0, 0, 0, "", "", None, 1),
            ])
            db.executemany("INSERT INTO MapMarker VALUES (?,?,?,?,?)", [
                (-103674.5703125, 93906.375, "Vault 76", "Vault76Marker", WORLD),
                (37448.71484375, -102945.9921875, "Foundation", "SettlementMarker", WORLD),
            ])
            if prepare:
                prepare(db)
            db.execute("""
                INSERT INTO Position_PreGrouped
                SELECT spaceFormID, referenceFormID, lockLevel, label, COUNT(*), initiallyDisabled
                FROM Position GROUP BY spaceFormID, referenceFormID, lockLevel, label, initiallyDisabled
            """)
            db.executescript(after_groups)
        archive = directory / "Mappalachia.zip"
        files = {WORLD_IMAGE: fixture_jpeg()} if world_image else {}
        files.update(members or {})
        with zipfile.ZipFile(archive, "w", zipfile.ZIP_DEFLATED) as output:
            output.write(db_path, "data/Mappalachia.db")
            for name, contents in files.items():
                output.writestr(name, contents)
        return archive

    return make


@pytest.fixture
def install_snapshot(tmp_path, archive_factory, monkeypatch):
    monkeypatch.setenv("MAP76_DATA", str(tmp_path / "private"))

    def install(**kwargs):
        archive = archive_factory(**kwargs)
        digest = hashlib.sha256(archive.read_bytes()).hexdigest()
        assert update.main(["--archive", str(archive), "--sha256", digest, "--tag", "2.1.1.0"]) == 0
        return digest

    return install


@pytest.fixture(scope="module")
def chrome():
    pw = pytest.importorskip("playwright.sync_api")
    with pw.sync_playwright() as driver:
        browser = driver.chromium.launch(channel="chrome")
        yield browser
        browser.close()


@contextmanager
def static_server(directory):
    class Handler(SimpleHTTPRequestHandler):
        def log_message(self, *args):
            pass

    with ThreadingHTTPServer(("127.0.0.1", 0), partial(Handler, directory=str(directory))) as server:
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            yield f"http://127.0.0.1:{server.server_port}"
        finally:
            server.shutdown()
            thread.join()
