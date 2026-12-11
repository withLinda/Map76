"""HTTP access to versioned Mappalachia map snapshots."""

import os
import sqlite3
from contextlib import closing
from pathlib import Path

from flask import Blueprint, Flask, Response, abort, g, request
from PIL import Image
from werkzeug.exceptions import HTTPException

from map76 import queries, tiles
from map76.snapshots import DIGEST, active_manifest, data_root, read_manifest, snapshot_dir
from map76.update import validate_manifest


def number(value, name, maximum=0xFFFFFFFF):
    if (not value or len(value) > 10 or not value.isascii() or not value.isdecimal()
            or int(value) > maximum):
        abort(400, f"{name} must be a decimal integer from 0 to {maximum}.")
    return int(value)


def arguments(*allowed):
    if len(request.query_string) > 32768:
        abort(400, "Query string is too long.")
    if any(key not in allowed or len(values) != 1 for key, values in request.args.lists()):
        abort(400, "Unknown or repeated query parameter.")
    return request.args


def text(args, name, maximum):
    value = args.get(name)
    if value is not None and (len(value) > maximum or "\x00" in value):
        abort(400, f"{name} must contain at most {maximum} characters and no NUL.")
    return value


def database():
    if "db" not in g:
        g.db = queries.connect(g.directory / "map.db")
    return g.db


def get_space(space_id):
    row = database().execute("SELECT isWorldspace FROM Space WHERE spaceFormID = ?", (space_id,)).fetchone()
    if row is None:
        abort(404, "Unknown space.")
    return row


def check_inventory(directory, manifest):
    validate_manifest(manifest, directory.name)
    expected = {f"{space}.jpg" for space in manifest["imageSha256"]}
    with os.scandir(directory / "images") as entries:
        present = {entry.name for entry in entries if entry.is_file(follow_symlinks=False)}
    if not expected.issubset(present):
        raise ValueError("Missing map image.")


def create_app(data_dir=None):
    app = Flask(__name__)
    root = data_root(data_dir).resolve()
    if root.is_relative_to(Path(app.static_folder).resolve()):
        raise ValueError("The map data directory must be outside the public static folder.")

    version = Blueprint("version", __name__, url_prefix="/api/<snapshot_id>")

    @app.get("/api/status")
    def status():
        arguments()
        try:
            manifest = active_manifest(root)
            directory = snapshot_dir(root, manifest["id"])
            check_inventory(directory, manifest)
            with closing(queries.connect(directory / "map.db")) as db:
                row = db.execute("SELECT value FROM Meta WHERE key = 'GameVersion'").fetchone()
                if row is None or row["value"] != manifest["gameVersion"]:
                    raise ValueError("Database and manifest versions differ.")
        except (OSError, ValueError, TypeError, KeyError, sqlite3.Error):
            return {"ready": False, "error": "No ready map. An operator can run python -m map76.update."}, 503
        return {key: manifest[key] for key in ("id", "release", "gameVersion")} | {"ready": True}

    @version.url_value_preprocessor
    def load_snapshot(endpoint, values):
        snapshot_id = values.pop("snapshot_id")
        if not DIGEST.fullmatch(snapshot_id):
            abort(400, "Expected a 64-character lowercase snapshot ID.")
        g.directory = snapshot_dir(root, snapshot_id)
        if not g.directory.is_dir():
            abort(404, "Unknown snapshot.")
        try:
            g.manifest = read_manifest(root, snapshot_id)
            check_inventory(g.directory, g.manifest)
        except (OSError, ValueError, KeyError):
            abort(503, "This map snapshot is incomplete.")

    @app.teardown_request
    def close_database(error):
        db = g.pop("db", None)
        if db is not None:
            db.close()

    @app.errorhandler(HTTPException)
    def http_error(error):
        response = error.get_response()
        response.data = app.json.dumps({"error": error.description})
        response.content_type = "application/json"
        return response

    @app.errorhandler(sqlite3.Error)
    def database_error(error):
        app.logger.exception("Could not read map database.")
        return {"error": "The map database could not be read."}, 503

    @app.after_request
    def cache_policy(response):
        if request.blueprint == version.name and response.status_code == 200:
            response.headers["Cache-Control"] = "public, max-age=31536000, immutable"
        elif request.path.startswith("/api/"):
            response.headers["Cache-Control"] = "no-store"
        return response

    @version.get("/spaces")
    def list_spaces():
        arguments()
        return queries.spaces(database(), g.manifest["imageSha256"])

    @version.get("/search")
    def search():
        args = arguments("q", "space", "offset")
        query = text(args, "q", 128) or ""
        offset = number(args.get("offset", "0"), "offset", 0x7FFFFFFF)
        space = None
        if args.get("space"):
            space = number(args["space"], "space")
            get_space(space)
        return queries.search(database(), query, space, offset)

    @version.get("/points")
    def points():
        args = arguments("space", "base", "lock", "label", "offset")
        space, base = number(args.get("space"), "space"), number(args.get("base"), "base")
        offset = number(args.get("offset", "0"), "offset", 0x7FFFFFFF)
        lock, label = text(args, "lock", 1024), text(args, "label", 1024)
        get_space(space)
        return queries.points(database(), space, base, lock, label, offset)

    @version.get("/context/<space>")
    def context(space):
        arguments()
        space_id = number(space, "space")
        info = get_space(space_id)
        return queries.context(database(), space_id, g.manifest["worldSpaceId"], info["isWorldspace"])

    @version.get("/tiles/<space>/<zoom>/<x>/<y>.jpg")
    def tile(space, zoom, x, y):
        arguments()
        space_id = number(space, "space")
        level = number(zoom, "zoom", tiles.MAX_ZOOM)
        maximum = (1 << level) - 1
        column, row = number(x, "x", maximum), number(y, "y", maximum)
        if str(space_id) not in g.manifest["imageSha256"]:
            abort(404, "This space has no map image.")
        path = g.directory / "images" / f"{space_id}.jpg"
        try:
            data = tiles.tile(path, level, column, row)
        except (OSError, Image.DecompressionBombError):
            abort(503, "This map image could not be read.")
        return Response(data, mimetype="image/jpeg")

    app.register_blueprint(version)
    return app
