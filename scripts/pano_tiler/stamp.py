"""Per-tile stamps on a finished panorama tree: ownership marks and privacy-zone labels.

Every tile and every preview band gets a small bottom-right near-white stamp, under the
same area budget the site renditions use (<= 1.5% of the tile). The text is chosen from
the publish region spec by the tile cell's CENTRE latitude/longitude: tiles inside a
region that names a stampText (the privacy zone) read "BLURRED FOR PRIVACY"; every other
tile carries the default ownership mark. Because every tile of every zoom level is stamped
independently, the mark survives any zoom, crop or screenshot.
"""
import json
import math
import os
import re

import numpy as np
from PIL import Image, ImageDraw, ImageFont

DEFAULT_TEXT = 'SKYWORKSDOMAIN'
FACE_CHARS = 'fudlrb'
INK = (245, 245, 245, 191)  # near-white at 0.75 alpha, the site stamp look
INSET = 8
AREA_BUDGET = 0.015  # 1.5% of the tile, the site renditions' cap
WIDTH_CAP = 0.42     # text box width cap, as a fraction of the tile
MIN_FONT = 12
JPEG_QUALITY = 90

_TILE_RE = re.compile(r'^([a-z])(\d+)_(\d+)\.jpg$')
_font_cache = {}


def _font(size):
    # Pillow >= 10.1's built-in scalable default font: no external .ttf dependency
    # (this Pillow build ships none, and the tool must run on any box it's cloned onto).
    key = int(size)
    if key not in _font_cache:
        _font_cache[key] = ImageFont.load_default(size)
    return _font_cache[key]


def cell_latlon(face, row, col, face_size, tile_px):
    """Equirect (lat, lon) degrees of the centre of tile cell (row, col) on `face`.

    Mirrors pano_tiler.reproject exactly: FACE_DIRS face-plane points, then
    dir_to_uv's spherical read (normalised vector, lon = atan2(x, -z))."""
    n = face_size // tile_px
    lx = -0.5 + (col + 0.5) / n
    ly = 0.5 - (row + 0.5) / n
    if face == 'f':
        x, y, z = lx, ly, -0.5
    elif face == 'b':
        x, y, z = -lx, ly, 0.5
    elif face == 'l':
        x, y, z = -0.5, ly, -lx
    elif face == 'r':
        x, y, z = 0.5, ly, lx
    elif face == 'u':
        x, y, z = lx, 0.5, ly
    elif face == 'd':
        x, y, z = lx, -0.5, -ly
    else:
        raise ValueError('bad face %r' % face)
    norm = math.sqrt(x * x + y * y + z * z)
    if norm == 0.0:
        return (0.0, 0.0)
    x, y, z = x / norm, y / norm, z / norm
    lat = math.degrees(math.asin(max(-1.0, min(1.0, y))))
    lon = math.degrees(math.atan2(x, -z))
    return lat, lon


def stampbox_latlon(face, row, col, face_size, tile_px):
    """Equirect (lat, lon) of the CENTRE of a tile's bottom-right stamp box (the nominal
    210x30 corner region, inset INSET from the tile edges). Round 27 owner ruling
    2026-12-09: the small drawn no-photo squares often touch only this corner of the
    tiles just above them - the stamp must not paint marks over a no-photo zone."""
    n = face_size // tile_px
    off_x = (tile_px / 2.0 - INSET - 105.0) / face_size   # box centre right of tile centre
    off_y = (tile_px / 2.0 - INSET - 15.0) / face_size    # box centre below tile centre
    lx = -0.5 + (col + 0.5) / n + off_x
    ly = 0.5 - (row + 0.5) / n - off_y
    if face == 'f':
        x, y, z = lx, ly, -0.5
    elif face == 'b':
        x, y, z = -lx, ly, 0.5
    elif face == 'l':
        x, y, z = -0.5, ly, -lx
    elif face == 'r':
        x, y, z = 0.5, ly, lx
    elif face == 'u':
        x, y, z = lx, 0.5, ly
    elif face == 'd':
        x, y, z = lx, -0.5, -ly
    else:
        raise ValueError('bad face %r' % face)
    norm = math.sqrt(x * x + y * y + z * z)
    if norm == 0.0:
        return (0.0, 0.0)
    x, y, z = x / norm, y / norm, z / norm
    lat = math.degrees(math.asin(max(-1.0, min(1.0, y))))
    lon = math.degrees(math.atan2(x, -z))
    return lat, lon


def blackout_hit(blackouts, lat, lon):
    """Centre-in-a-blackout test (round 26 owner ruling 2026-12-09)."""
    for q in blackouts or ():
        if q['latFrom'] <= lat <= q['latTo'] and q['lonFrom'] <= lon <= q['lonTo']:
            return True
    return False


def stamp_text_for_cell(regions, face, row, col, face_size, tile_px, default=DEFAULT_TEXT,
                        blackouts=None):
    """One stamp text per tile, decided by the cell centre. Returns None when the cell
    must not be stamped at all (inside a blackout zone - pure black carries no label).
    A lat/lon band region matches its band; a boundaryByLon region matches every centre
    BELOW its top line (owner ruling 2026-12-09) but, when it names a bottom line too,
    only down to it - so a red/yellow ladder of regions labels both blurred bands while
    the sharp band above the top line keeps the default mark (round 26). The line math
    is publish_prep.boundary_lat_at, shared by contract."""
    lat, lon = cell_latlon(face, row, col, face_size, tile_px)
    if blackouts and blackout_hit(blackouts, lat, lon):
        return None
    boundary_lat_at = None
    for r in regions:
        b = r.get('boundaryByLon')
        if b is not None:
            if boundary_lat_at is None:
                from publish_prep import boundary_lat_at  # cached in sys.modules after the first hit
            if lat < boundary_lat_at(b, lon):
                bottom = r.get('boundaryBottomByLon')
                if bottom is None or lat >= boundary_lat_at(bottom, lon):
                    return r.get('stampText') or default
            continue
        if r['latFrom'] <= lat < r['latTo'] and r['lonFrom'] <= lon < r['lonTo']:
            return r.get('stampText') or default
    return default


def stamp_layout(text, tile_px):
    """Biggest readable stamp box: width <= 42% of the tile, ink area <= 1.5% budget."""
    best = None
    for size in range(MIN_FONT, 41):
        f = _font(size)
        x0, y0, x1, y1 = f.getbbox(text)
        w, h = x1 - x0, y1 - y0
        if w > WIDTH_CAP * tile_px or w * h > AREA_BUDGET * tile_px * tile_px:
            break
        best = (size, w, h)
    if best is None:
        raise ValueError('no legal stamp size for %r at tile %d' % (text, tile_px))
    size, w, h = best
    return {'font': _font(size), 'w': w, 'h': h}


def _stamp_image(img, text, lay):
    """Draw the bottom-right stamp on an RGB PIL image (returns a new RGB image)."""
    w_px, h_px = img.size
    over = Image.new('RGBA', (w_px, h_px), (0, 0, 0, 0))
    draw = ImageDraw.Draw(over)
    x0, y0, x1, y1 = lay['font'].getbbox(text)
    draw.text((w_px - INSET - x1, h_px - INSET - y1), text, font=lay['font'], fill=INK)
    return Image.alpha_composite(img.convert('RGBA'), over).convert('RGB')


def draw_stamp(img, text, tile_px):
    """Public single-image stamp: returns a NEW RGB image carrying the bottom-right mark,
    same ink and area budget as the tile pass. For standalone published renditions that
    are not part of a tile tree (e.g. a site's portfolio strip). The caller's image is
    never modified."""
    return _stamp_image(img, text, stamp_layout(text, tile_px))


def stamp_tiles(base_dir, regions, faces_order=None, default=DEFAULT_TEXT, blackouts=None):
    """Stamp every tile of every z level plus the preview bands of a finished pano dir.

    Tiles whose centre falls in a blackout zone are skipped entirely (round 26: pure
    black carries no mark and no label). Returns the stamped file count (tiles +
    preview bands). No files are added or removed.
    """
    with open(os.path.join(base_dir, 'pano.json'), encoding='utf-8') as fh:
        meta = json.load(fh)
    tile_px = meta['tilePx']
    levels = meta['levels']  # coarsest->finest; z<k> dir == levels[k]
    count = 0
    layout_cache = {}

    def layout_for(text, tpx):
        key = (text, tpx)
        if key not in layout_cache:
            layout_cache[key] = stamp_layout(text, tpx)
        return layout_cache[key]

    for k in range(1, len(levels)):
        zdir = os.path.join(base_dir, 'tiles', 'z%d' % k)
        if not os.path.isdir(zdir):
            continue
        face_size = levels[k]['size'] if 'size' in levels[k] else levels[k]['tileCount'] * tile_px
        for fname in sorted(os.listdir(zdir)):
            m = _TILE_RE.match(fname)
            if not m or m.group(1) not in FACE_CHARS:
                continue
            face, row, col = m.group(1), int(m.group(2)), int(m.group(3))
            text = stamp_text_for_cell(regions, face, row, col, face_size, tile_px, default,
                                       blackouts=blackouts)
            if text is None:
                continue  # blackout tile: stays pure black, untouched
            if blackouts and blackout_hit(blackouts, *stampbox_latlon(face, row, col,
                                                                      face_size, tile_px)):
                continue  # round 27: the tile's stamp corner is in a no-photo zone
            path = os.path.join(zdir, fname)
            img = Image.open(path)
            out = _stamp_image(img, text, layout_for(text, tile_px))
            img.close()
            out.save(path, 'JPEG', quality=JPEG_QUALITY)
            count += 1

    prev_path = os.path.join(base_dir, 'preview.jpg')
    if os.path.exists(prev_path):
        prev = Image.open(prev_path)
        w_px, h_px = prev.size
        band = h_px // 6
        order = meta.get('previewFaceOrder', 'bdflru')
        for idx, face in enumerate(order):
            text = stamp_text_for_cell(regions, face, 0, 0, band, band, default,
                                       blackouts=blackouts)
            if text is None:
                continue
            if blackouts and band >= 240 and blackout_hit(
                    blackouts, *stampbox_latlon(face, 0, 0, band, band)):
                continue  # round 27: the band's stamp corner is in a no-photo zone
            strip = prev.crop((0, idx * band, w_px, (idx + 1) * band))
            stamped = _stamp_image(strip, text, layout_for(text, band))
            prev.paste(stamped, (0, idx * band))
            count += 1
        prev.save(prev_path, 'JPEG', quality=90)
        prev.close()
    return count
