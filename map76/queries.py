"""Read direct placement groups, points and map context from an imported database."""

import hashlib
import json
import sqlite3
from urllib.parse import quote_plus


EXACT_KEY_LIMIT = 1024
# Combined encoded values. Reserve the rest of Gunicorn's 4094-byte request
# line for the digest path, parameter names, decimal IDs, offset and HTTP version.
EXACT_VALUE_BYTE_BUDGET = 3800


def connect(path):
    db = sqlite3.connect(path.as_uri() + "?mode=ro&immutable=1", uri=True)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA trusted_schema=OFF")
    return db


def spaces(db, images):
    rows = db.execute("""
        SELECT spaceFormID AS id, spaceDisplayName AS name, spaceEditorID AS editor,
               isWorldspace AS world, centerX AS cx, centerY AS cy, maxRange AS range
        FROM Space ORDER BY world DESC, name COLLATE NOCASE, id
    """)
    return [dict(row, world=bool(row["world"]), image=str(row["id"]) in images) for row in rows]


def page(db, sql, params, size, offset):
    rows = db.execute(sql, {**params, "limit": size + 1, "offset": offset}).fetchall()
    return {"items": [dict(row) for row in rows[:size]], "more": len(rows) > size}


def compact_key(space, base, lock, label):
    values = [value for value in (lock, label) if value is not None]
    if all(len(value) <= EXACT_KEY_LIMIT and "\x00" not in value for value in values):
        # URLSearchParams leaves '*' literal but encodes '~', unlike quote_plus.
        encoded_bytes = sum(len(quote_plus(value, safe="*").replace("~", "%7E")) for value in values)
        if encoded_bytes <= EXACT_VALUE_BYTE_BUDGET:
            return None
    # JSON preserves null, empty strings, and field boundaries without normalization.
    fields = json.dumps([space, base, lock, label], ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(fields.encode("utf-8")).hexdigest()


def search(db, text, space, offset):
    filters = ["g.initiallyDisabled = 0"]
    params = {}
    if space is not None:
        filters.append("g.spaceFormID = :space")
        params["space"] = space
    words = text.split()
    if words:
        # Spaces match intervening text, e.g. "caps stash" → "LPI_Loot_CapsStash_Tin".
        escaped = [word.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") for word in words]
        params["pattern"] = "%" + "%".join(escaped) + "%"
        filters.append(r"""(e.displayName LIKE :pattern ESCAPE '\' OR e.editorID LIKE :pattern ESCAPE '\'
                            OR g.label LIKE :pattern ESCAPE '\')""")
    result = page(db, f"""
        SELECT g.spaceFormID AS space, g.referenceFormID AS base, g.label, g.lockLevel AS lock,
               coalesce(nullif(e.displayName, ''), e.editorID) AS name, e.editorID AS editor,
               e.signature AS category, g.count
        FROM Position_PreGrouped AS g JOIN Entity AS e ON e.entityFormID = g.referenceFormID
        WHERE {" AND ".join(filters)}
        ORDER BY g.count DESC, g.spaceFormID, g.referenceFormID, g.lockLevel, g.label
        LIMIT :limit OFFSET :offset
    """, params, 50, offset)
    for item in result["items"]:
        key = compact_key(item["space"], item["base"], item["lock"], item["label"])
        if key is not None:
            item["group"] = key
    return result


def group_keys(db, space, base, group):
    candidates = db.execute("""
        SELECT lockLevel, label FROM Position_PreGrouped
        WHERE spaceFormID = ? AND referenceFormID = ? AND initiallyDisabled = 0
    """, (space, base))
    for lock, label in candidates:
        if compact_key(space, base, lock, label) == group:
            return lock, label
    return None


def legacy_group_keys(db, space, base, rowid):
    # WITHOUT ROWID removes the implicit column, but permits a declared one.
    if db.execute("PRAGMA main.table_list('Position_PreGrouped')").fetchone()["wr"]:
        columns = db.execute("PRAGMA main.table_xinfo('Position_PreGrouped')")
        if not any(column["name"].lower() == "rowid" for column in columns):
            return None
    return db.execute("""
        SELECT lockLevel, label FROM Position_PreGrouped
        WHERE rowid = ? AND spaceFormID = ? AND referenceFormID = ? AND initiallyDisabled = 0
    """, (rowid, space, base)).fetchone()


def points(db, space, base, lock, label, offset):
    return page(db, """
        SELECT instanceFormID AS id, x, y, z FROM Position
        WHERE referenceFormID = :base AND lockLevel IS :lock AND label IS :label
          AND spaceFormID = :space AND initiallyDisabled = 0
        ORDER BY instanceFormID LIMIT :limit OFFSET :offset
    """, {"space": space, "base": base, "lock": lock, "label": label}, 500, offset)


def context(db, space, world, is_world):
    landmarks = db.execute("""
        SELECT label AS name, x, y FROM MapMarker WHERE spaceFormID = ?
        ORDER BY label, x, y
    """, (space,))
    entrances = [] if is_world else db.execute("""
        SELECT instanceFormID AS id, spaceFormID AS space, x, y, z FROM Position
        WHERE spaceFormID = ? AND teleportsToFormID = ? AND initiallyDisabled = 0
        ORDER BY instanceFormID
    """, (world, space))
    return {"landmarks": [dict(row) for row in landmarks], "entrances": [dict(row) for row in entrances]}
