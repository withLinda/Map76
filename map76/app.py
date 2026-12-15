"""HTTP access to versioned Mappalachia map snapshots."""

import os
import re
import sqlite3
from functools import lru_cache
from pathlib import Path

from flask import Blueprint, Flask, Response, abort, g, request, send_from_directory
from PIL import Image
from werkzeug.exceptions import HTTPException

from map76 import feedback, queries, tiles
from map76.assets import PUBLIC_ASSETS
from map76.snapshots import DIGEST, active_snapshot_id, data_root, file_identity, read_manifest, snapshot_dir
from map76.update import COORDINATE_VALIDATION, check_coordinates, validate_manifest


class MapApp(Flask):
    def send_static_file(self, filename):
        if filename not in PUBLIC_ASSETS:
            abort(404)
        path = Path(self.static_folder).resolve() / filename
        if path.resolve() != path:
            abort(404)
        return super().send_static_file(filename)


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


@lru_cache(maxsize=32)
def checked_manifest(root, snapshot_id, manifest_file, db_file, image_directory):
    # The identity arguments invalidate this entry when a file or inventory changes.
    manifest = read_manifest(root, snapshot_id)
    validate_manifest(manifest, snapshot_id)
    if manifest.get("coordinateValidation") != COORDINATE_VALIDATION:
        check_coordinates(database())
    expected = {f"{space}.jpg" for space in manifest["imageSha256"]}
    with os.scandir(g.directory / "images") as entries:
        present = {entry.name for entry in entries if entry.is_file(follow_symlinks=False)}
    if not expected.issubset(present):
        raise ValueError("Missing map image.")
    row = database().execute("SELECT value FROM Meta WHERE key = 'GameVersion'").fetchone()
    if row is None or row["value"] != manifest["gameVersion"]:
        raise ValueError("Database and manifest versions differ.")
    return manifest


def ready_manifest(root, snapshot_id):
    g.directory = snapshot_dir(root, snapshot_id)
    return checked_manifest(root, snapshot_id, file_identity((g.directory / "manifest.json").stat()),
                            file_identity((g.directory / "map.db").stat()),
                            file_identity((g.directory / "images").stat()))


def create_app(data_dir=None):
    app = MapApp(__name__)
    app.config["FEEDBACK_DIR"] = feedback.PROJECT / "dist"
    root = data_root(data_dir).resolve()
    public = Path(app.static_folder).resolve()
    # A not-yet-created data path can descend from a differently cased alias.
    if root.is_relative_to(public) or (public.exists() and any(
        parent.exists() and parent.samefile(public) for parent in (root, *root.parents)
    )):
        raise ValueError("The map data directory must be outside the public static folder.")

    version = Blueprint("version", __name__, url_prefix="/api/<snapshot_id>")

    @app.get("/")
    def index():
        return app.send_static_file("index.html")

    @app.get("/feedback/", defaults={"name": "index.html"})
    @app.get("/feedback/privacy/", defaults={"name": "privacy/index.html"})
    @app.get("/feedback/_astro/<filename>")
    def feedback_page(name=None, filename=None):
        directory = app.config["FEEDBACK_DIR"]
        try:
            files = feedback.public_files(directory)
        except (OSError, ValueError):
            abort(503, "Feedback is unavailable. Build the feedback pages first.")
        path = name or f"_astro/{filename}"
        if path not in files:
            abort(404)
        return send_from_directory(directory, path)

    @app.get("/api/status")
    def status():
        arguments()
        try:
            manifest = ready_manifest(root, active_snapshot_id(root))
        except (OSError, ValueError, TypeError, KeyError, sqlite3.Error):
            return {"ready": False, "error": "No ready map. An operator can run python -m map76.update."}, 503
        return {key: manifest[key] for key in ("id", "release", "gameVersion")} | {"ready": True}

    @version.url_value_preprocessor
    def load_snapshot(endpoint, values):
        snapshot_id = values.pop("snapshot_id")
        if not DIGEST.fullmatch(snapshot_id):
            abort(400, "Expected a 64-character lowercase snapshot ID.")
        directory = snapshot_dir(root, snapshot_id)
        if not directory.is_dir():
            abort(404, "Unknown snapshot.")
        try:
            g.manifest = ready_manifest(root, snapshot_id)
        except (OSError, ValueError, KeyError, sqlite3.Error):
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
    @version.get("/search/v2")  # Fresh cache key for encoded-size-aware groups; keep old clients working.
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
        args = arguments("space", "base", "lock", "label", "group", "offset")
        space, base = number(args.get("space"), "space"), number(args.get("base"), "base")
        offset = number(args.get("offset", "0"), "offset", 0x7FFFFFFF)
        lock, label = text(args, "lock", queries.EXACT_KEY_LIMIT), text(args, "label", queries.EXACT_KEY_LIMIT)
        get_space(space)
        if "group" in args:
            if lock is not None or label is not None:
                abort(400, "Supply group or exact lock and label, not both.")
            token = args["group"]
            if DIGEST.fullmatch(token):
                keys = queries.group_keys(database(), space, base, token)
            elif re.fullmatch(r"-?[0-9]{1,19}", token) and -(1 << 63) <= int(token) < (1 << 63):
                keys = queries.legacy_group_keys(database(), space, base, int(token))
            else:
                abort(400, "Invalid group key.")
            if keys is None:
                return {"items": [], "more": False}
            lock, label = keys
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
