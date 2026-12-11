"""Bounded, process-local caches for XYZ tiles from immutable square JPEGs."""

from functools import lru_cache
from io import BytesIO
from threading import Lock

from PIL import Image


TILE_SIZE = 256
MAX_ZOOM = 4


@lru_cache(maxsize=1)
def _source(path):
    native = TILE_SIZE << MAX_ZOOM
    with path.open("rb") as source:
        image = Image.open(source, formats=["JPEG"])
        image.draft("RGB", (native, native))
        image.thumbnail((native, native), Image.Resampling.LANCZOS)
        image.load()
        return image if image.mode == "RGB" else image.convert("RGB")


_decode_lock = Lock()


@lru_cache(maxsize=512)
def tile(path, zoom, x, y):
    # Concurrent misses for a phone viewport share a single source decode.
    # Hold a reference to its pixels, even if another space replaces the cached one.
    with _decode_lock:
        image = _source(path)
    span = image.width / (1 << zoom)
    box = (x * span, y * span, (x + 1) * span, (y + 1) * span)
    with image.resize((TILE_SIZE, TILE_SIZE), Image.Resampling.LANCZOS, box=box) as region:
        with BytesIO() as output:
            region.save(output, format="JPEG", quality=85)
            return output.getvalue()
