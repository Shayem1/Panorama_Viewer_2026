"""Cull pass (owner ruling 2026-12-10, round 29): tiles of fully-private cells stop
at the keep level.

A cell is DEEP when all four of its corners sit below the privacy line at their own
corner longitudes. The corner rays mirror pano_tiler.stamp.cell_latlon exactly (same
face-plane table), only at cell EDGES (dx, dy in {0, 1}) instead of the centre. Deep
cells keep tiles for levels <= keep_level and lose every tile above it: the deep
zone's z4/z5 renditions rebuild nothing the z3 tile does not already show (blur
residual gates prove it), so storing them is bandwidth and file count for nothing.
Cells that straddle the line, or sit above it, keep every zoom level - those tiles
carry real photographic detail.

cull_tree also patches pano.json with a "cull" block (keepLevels + the boundary it
was computed from) so the serving layer can answer pruned requests from the kept
ancestor without re-deriving anything. write_manifest records the kept tree
(sha256 + bytes per tile) for the bucket sync (site repo scripts/upload-r2.mjs).
"""
import datetime
import hashlib
import json
import math
import os

import publish_prep


def corner_latlon(face, row, col, n, dx, dy):
    """Equirect (lat, lon) of corner (dx, dy) of cell (row, col) on `face` in an n x n
    grid. Mirrors stamp.cell_latlon's face-plane table; corners are lx=-0.5+(col+dx)/n,
    ly=0.5-(row+dy)/n."""
    lx = -0.5 + (col + dx) / n
    ly = 0.5 - (row + dy) / n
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
    lat = math.degrees(math.asin(max(-1.0, min(1.0, y / norm))))
    lon = math.degrees(math.atan2(x, -z))
    return lat, lon


def deep_cell(face, row, col, n, boundary):
    """True when every corner of the cell is below the privacy line, each judged at
    its own corner longitude (publish_prep.boundary_lat_at)."""
    for dx in (0, 1):
        for dy in (0, 1):
            lat, lon = corner_latlon(face, row, col, n, dx, dy)
            if lat >= publish_prep.boundary_lat_at(boundary, lon):
                return False
    return True


def spec_boundary(spec_path):
    """The privacy line a cull decision is taken from, or None for a spec built only
    from plain lat/lon bands (that mode has no line to judge cells against, so the
    cull pass is inert there - tile_pano prints the skip). More than one boundary
    region is ambiguous and refused."""
    regions = publish_prep.parse_spec(spec_path)
    bounded = [r['boundaryByLon'] for r in regions if r.get('boundaryByLon')]
    if len(bounded) > 1:
        raise ValueError('cull refuses a spec with %d boundaryByLon regions' % len(bounded))
    return bounded[0] if bounded else None


def _face_size(meta, level_z):
    """Cells per side for zoom level z (1-based, matches tiles/zN dir names). The engine
    doubles face size per level (face = tilePx * 2^z) and meta includes an extra z0 entry,
    so match by size, not by list position - a silent off-by-one would cull wrong cells."""
    expected = meta['tilePx'] * (2 ** level_z)
    for entry in meta['levels']:
        if entry['size'] == expected:
            return entry['size'] // meta['tilePx']
    raise ValueError('pano.json has no level with face size %d (z%d) - refusing to guess'
                     % (expected, level_z))


def cull_tree(base_dir, spec_path, keep_level):
    """Delete deep cells' tiles for every zoom level above keep_level; patch pano.json
    with the cull block. Returns {'removed': [paths relative to base_dir], 'keepLevels'}."""
    boundary = spec_boundary(spec_path)
    meta_path = os.path.join(base_dir, 'pano.json')
    with open(meta_path, encoding='utf-8') as f:
        meta = json.load(f)
    if boundary is None:
        return {'removed': [], 'keepLevels': None}
    removed = []
    tiles_root = os.path.join(base_dir, 'tiles')
    zs = sorted(int(d[1:]) for d in os.listdir(tiles_root)
                if d.startswith('z') and os.path.isdir(os.path.join(tiles_root, d)))
    for z in zs:
        if z <= keep_level:
            continue
        n = _face_size(meta, z)
        if n < 2:
            continue
        zdir = os.path.join(tiles_root, 'z%d' % z)
        if not os.path.isdir(zdir):
            continue
        for face in meta['faces']:
            for row in range(n):
                for col in range(n):
                    if not deep_cell(face, row, col, n, boundary):
                        continue
                    fname = '%s%d_%d.jpg' % (face, row, col)
                    path = os.path.join(zdir, fname)
                    if os.path.exists(path):
                        os.remove(path)
                        removed.append('tiles/z%d/%s' % (z, fname))
    meta['cull'] = {'keepLevels': keep_level, 'boundaryByLon': boundary}
    with open(meta_path, 'w', encoding='utf-8') as f:
        json.dump(meta, f)
    return {'removed': sorted(removed), 'keepLevels': keep_level}


def write_manifest(base_dir, spec_path, keep_level, out_path):
    """Record the tile tree as it stands (run AFTER cull + stamp): every kept tile
    with bytes + sha256, keys sorted, covering tiles only."""
    boundary = spec_boundary(spec_path) if spec_path else None
    with open(os.path.join(base_dir, 'pano.json'), encoding='utf-8') as f:
        meta = json.load(f)
    pano_id = meta['id']
    objects = []
    levels = []
    tiles_root = os.path.join(base_dir, 'tiles')
    for zdir in sorted(os.listdir(tiles_root)):
        zdir_path = os.path.join(tiles_root, zdir)
        if not (zdir.startswith('z') and os.path.isdir(zdir_path)):
            continue
        names = sorted(os.listdir(zdir_path))
        levels.append({'z': int(zdir[1:]), 'tileCount': len(names)})
        for name in names:
            raw = open(os.path.join(zdir_path, name), 'rb').read()
            objects.append({'key': '%s/tiles/%s/%s' % (pano_id, zdir, name),
                            'bytes': len(raw),
                            'sha256': hashlib.sha256(raw).hexdigest()})
    manifest = {
        'generated': datetime.datetime.now(datetime.timezone.utc).isoformat(),
        'id': pano_id,
        'keepLevels': keep_level,
        'boundaryByLon': boundary,
        'levels': levels,
        'objects': objects,
    }
    manifest['objects'].sort(key=lambda o: o['key'])
    os.makedirs(os.path.dirname(os.path.abspath(out_path)), exist_ok=True)
    with open(out_path, 'w', encoding='utf-8') as f:
        json.dump(manifest, f, indent=1)
    return out_path
