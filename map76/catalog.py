"""Build the browser's search index and independently fetchable placement blocks."""

import gzip
import json
import struct
from itertools import groupby
from pathlib import Path


BLOCK_SIZE = 8192
POINT = struct.Struct("<Iddd")  # Unsigned form ID, then SQLite's full-precision x, y, z.


def write_catalog(db, directory: Path) -> None:
    pins = directory / "pins"
    pins.mkdir()
    positions = db.execute("""
        SELECT spaceFormID, referenceFormID, lockLevel, label, instanceFormID, x, y, z
        FROM Position NOT INDEXED WHERE initiallyDisabled = 0
        ORDER BY spaceFormID, referenceFormID, lockLevel, label, instanceFormID
    """)
    block = bytearray()
    ranges = {}
    total = 0
    for key, rows in groupby(positions, lambda row: row[:4]):
        start = total
        for row in rows:
            block.extend(POINT.pack(*row[4:]))
            total += 1
            if total % BLOCK_SIZE == 0:
                (pins / f"{total // BLOCK_SIZE - 1}.bin").write_bytes(block)
                block.clear()
        ranges[key] = (total - start, start)
    if block:
        (pins / f"{total // BLOCK_SIZE}.bin").write_bytes(block)

    # Sort once at build time so every filtered page has the same order as queries.search.
    groups = []
    entities = {}
    for row in db.execute("""
        SELECT g.spaceFormID, g.referenceFormID, g.lockLevel, g.label, g.count,
               e.displayName, e.editorID, e.signature
        FROM Position_PreGrouped g JOIN Entity e ON e.entityFormID = g.referenceFormID
        WHERE g.initiallyDisabled = 0
        ORDER BY g.count DESC, g.spaceFormID, g.referenceFormID, g.lockLevel, g.label
    """):
        count, start = ranges.pop(row[:4])
        if count != row[4]:
            raise ValueError("Placement counts changed during export.")
        entities[row[1]] = row[5:]
        groups.append((*row[:5], start))
    if ranges:
        raise ValueError("Some placements have no matching search group.")
    index = {"entities": entities, "groups": groups, "blockSize": BLOCK_SIZE}
    raw = json.dumps(index, ensure_ascii=False, separators=(",", ":"), allow_nan=False).encode()
    (directory / "search.bin").write_bytes(gzip.compress(raw, compresslevel=6, mtime=0))
