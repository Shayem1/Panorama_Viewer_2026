"""Pure math for the cube-face LOD pyramid. No I/O, no PIL."""
import math

FACE_ORDER = 'fudlrb'            # Marzipano faceList order
PREVIEW_FACE_ORDER = 'bdflru'    # preview.jpg band order top->bottom (Marzipano default)


def face_px(width):
    """Top-level cube face size: Pannellum W/pi convention snapped up to 512 px."""
    return int(math.ceil(width / math.pi / 512.0)) * 512


def build_levels(face):
    """Coarsest->finest level dicts for a top face of `face` px (a multiple of 512).

    Level k has size T*2^k and constant tileSize T where T = F/N0,
    N0 = smallest power of two >= F/512. Every transition is exactly x2 in
    both size and tile count, which satisfies Marzipano's CubeGeometry
    _validateWithParentLevel rules for every level pair."""
    assert face % 512 == 0 and face > 0, 'face must be a positive multiple of 512'
    n0 = max(1, face // 512)
    if not (n0 & (n0 - 1)) == 0:      # not a power of two -> round up
        n0 = 1 << ((n0 - 1).bit_length())
    t = face // n0
    levels = []
    size = t
    while True:
        levels.append({'size': size, 'tileSize': t})
        if size == face:
            break
        size *= 2
    return levels


def level_num_tiles(size, tile_size):
    """Tiles per edge at a level (Marzipano numHorizontal == numVertical for cubes)."""
    return size // tile_size


def validate_levels(levels):
    """Mirror of marzipano src/geometries/Cube.js _validateWithParentLevel.

    levels: coarsest -> finest list of {'size','tileSize'} dicts."""
    if not levels:
        raise ValueError('levels must not be empty')
    prev = None
    for lvl in levels:
        size, ts = lvl['size'], lvl['tileSize']
        if size % ts != 0 or size <= 0 or ts <= 0:
            raise ValueError('level size must be a positive multiple of tileSize')
        n = size // ts
        if prev is not None:
            pn = prev[0] // prev[1]              # parent tiles-per-edge
            # child.size % parent.size == 0 and child.numTiles % parent.numTiles == 0
            if size % prev[0] != 0 or n % pn != 0:
                raise ValueError(
                    'level transition violates CubeGeometry rules: '
                    'size/tileCount must be an integer multiple of the previous level')
        prev = (size, ts)
    return None
