"""Read direct placement groups, points and map context from an imported database."""

import sqlite3


EXACT_KEY_LIMIT = 1024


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
        SELECT g.rowid AS group_id, g.spaceFormID AS space, g.referenceFormID AS base, g.label, g.lockLevel AS lock,
               coalesce(nullif(e.displayName, ''), e.editorID) AS name, e.editorID AS editor,
               e.signature AS category, g.count
        FROM Position_PreGrouped AS g JOIN Entity AS e ON e.entityFormID = g.referenceFormID
        WHERE {" AND ".join(filters)}
        ORDER BY g.count DESC, g.spaceFormID, g.referenceFormID, g.lockLevel, g.label
        LIMIT :limit OFFSET :offset
    """, params, 50, offset)
    for item in result["items"]:
        rowid = item.pop("group_id")
        if any(value is not None and (len(value) > EXACT_KEY_LIMIT or "\x00" in value)
               for value in (item["lock"], item["label"])):
            # Row IDs are stable within one immutable database. Use a string so even
            # signed 64-bit IDs outside JavaScript's safe-integer range round-trip.
            item["group"] = str(rowid)
    return result


def group_keys(db, space, base, group):
    return db.execute("""
        SELECT lockLevel, label FROM Position_PreGrouped
        WHERE rowid = ? AND spaceFormID = ? AND referenceFormID = ? AND initiallyDisabled = 0
    """, (group, space, base)).fetchone()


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
