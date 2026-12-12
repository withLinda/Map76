import gzip
import json
import struct
from contextlib import closing

from conftest import STASH, WORLD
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
