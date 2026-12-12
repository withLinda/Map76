"""Bounded, process-local caches for XYZ tiles from immutable square JPEGs."""

from functools import lru_cache
from io import BytesIO
from threading import Lock

from PIL import Image

from map76.snapshots import file_identity


TILE_SIZE = 256
MAX_ZOOM = 4


@lru_cache(maxsize=1)
def _source(path, identity):
    native = TILE_SIZE << MAX_ZOOM
    with path.open("rb") as source:
        image = Image.open(source, formats=["JPEG"])
        image.draft("RGB", (native, native))
        image.thumbnail((native, native), Image.Resampling.LANCZOS)
        image.load()
        return image if image.mode == "RGB" else image.convert("RGB")


_decode_lock = Lock()


@lru_cache(maxsize=512)
def _tile(path, identity, zoom, x, y):
    # Concurrent misses for a phone viewport share a single source decode.
    # Hold a reference to its pixels, even if another space replaces the cached one.
    with _decode_lock:
        image = _source(path, identity)
    span = image.width / (1 << zoom)
    box = (x * span, y * span, (x + 1) * span, (y + 1) * span)
    with image.resize((TILE_SIZE, TILE_SIZE), Image.Resampling.LANCZOS, box=box) as region:
        with BytesIO() as output:
            region.save(output, format="JPEG", quality=85)
            return output.getvalue()


def tile(path, zoom, x, y):
    return _tile(path, file_identity(path.stat()), zoom, x, y)


def export_tiles(path, destination, *, world):
    """Cut each resized level once. Indoor levels 2–4 use larger tiles at the same scale."""
    image = _source(path, file_identity(path.stat()))
    first = 0 if world else 2
    size = TILE_SIZE << first
    for zoom in range(first, MAX_ZOOM + 1):
        side = TILE_SIZE << zoom
        level = image if image.size == (side, side) else image.resize((side, side), Image.Resampling.LANCZOS)
        for x in range(0, side, size):
            column = destination / str(zoom) / str(x // size)
            column.mkdir(parents=True)
            for y in range(0, side, size):
                with level.crop((x, y, x + size, y + size)) as part:
                    part.save(column / f"{y // size}.jpg", "JPEG", quality=85)
