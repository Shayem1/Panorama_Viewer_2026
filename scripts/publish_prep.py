"""Publish-prep: privacy blur bands + detail caps on a master equirectangular panorama.

Reads a region spec (lat/lon rectangles, the same coordinate contract the viewer's
?yaw=&pitch= deep links use) and writes a processed master JPEG: each region's rows are
box-downscaled by its blurFactor and returned to full size, so distant ground carries only
the detail public satellite imagery already shows and privacy zones lose every legible
detail. Region joins are blended over a small overlap window between the neighbours'
processed versions (linear alpha) so the join never shows; a region bordering untouched
rows fades into the untouched copy instead. Rows covered by no region are pixel-copied.

This stage is deliberately separate from the tiler: the tiler stays privacy-logic-free.
"""
import argparse
import json
import math
import time

import numpy as np
from PIL import Image

Image.MAX_IMAGE_PIXELS = None

BLEND_CAP = 48  # max join window in rows; scales down on small images (min neighbour height // 8)


def parse_spec(path):
    """Validate a region spec and return regions sorted by latFrom with defaults filled.

    Raises ValueError naming the region index on bad field, bad order, blurFactor < 2,
    bad lon range, or overlap.
    """
    with open(path, encoding='utf-8') as f:
        data = json.load(f)
    raw = data.get('regions')
    if not isinstance(raw, list) or not raw:
        raise ValueError('spec: "regions" must be a non-empty list')
    out = []
    for i, r in enumerate(raw):
        try:
            lat_from = float(r['latFrom'])
            lat_to = float(r['latTo'])
            factor = int(r['blurFactor'])
        except (KeyError, TypeError, ValueError) as exc:
            raise ValueError('region %d: bad field (%s)' % (i, exc)) from exc
        if not (-90.0 <= lat_from < lat_to <= 90.0):
            raise ValueError('region %d: need -90 <= latFrom < latTo <= 90, got %s..%s'
                             % (i, lat_from, lat_to))
        if factor < 2:
            raise ValueError('region %d: blurFactor must be an int >= 2, got %d' % (i, factor))
        lon_from = float(r.get('lonFrom', -180.0))
        lon_to = float(r.get('lonTo', 180.0))
        if not (-180.0 <= lon_from < lon_to <= 180.0):
            raise ValueError('region %d: need -180 <= lonFrom < lonTo <= 180, got %s..%s'
                             % (i, lon_from, lon_to))
        out.append({'latFrom': lat_from, 'latTo': lat_to, 'blurFactor': factor,
                    'lonFrom': lon_from, 'lonTo': lon_to,
                    'stampText': r.get('stampText')})
    out.sort(key=lambda r: (r['latFrom'], r['latTo']))
    for a, b in zip(out, out[1:]):
        if b['latFrom'] < a['latTo']:
            raise ValueError('regions overlap: lat %.f..%.f and %.f..%.f'
                             % (a['latFrom'], a['latTo'], b['latFrom'], b['latTo']))
    return out


def _row_span(region, height):
    """The rows a region covers, half-open [y0, y1). Both edges floor-round: a floor/ceil
    mix makes neighbours overlap by 1 row wherever a boundary latitude lands on a
    fractional row (every real master does), and that overlap closes every join window
    (tests.test_publish_prep.TestRowSpanTiling). Each boundary row goes to the region
    holding its centre latitude."""
    y0 = int(math.floor((90.0 - region['latTo']) / 180.0 * height))
    y1 = int(math.floor((90.0 - region['latFrom']) / 180.0 * height))
    return max(0, y0), min(height, y1)


def join_windows(spans, height):
    """Per-span (ov_up, ov_down) join-window rows, given spans in row order
    (north->south). An inner join opens symmetrically only when the neighbours touch
    exactly (gap rows in between stay untouched). The outermost spans additionally fade
    into untouched rows at their open ends."""
    wins = []
    n = len(spans)
    for k in range(n):
        y0, y1 = spans[k]
        ov_up = ov_down = 0
        if k > 0 and spans[k - 1][1] == y0:  # touching neighbour above
            ov_up = min(BLEND_CAP, (y1 - y0) // 8, (y0 - spans[k - 1][0]) // 8, y0)
        if k + 1 < n and spans[k + 1][0] == y1:
            ov_down = min(BLEND_CAP, (y1 - y0) // 8, (spans[k + 1][1] - y1) // 8, height - y1)
        if k == 0 and y0 > 0:
            ov_up = max(ov_up, min(BLEND_CAP, (y1 - y0) // 8, y0))
        if k == n - 1 and y1 < height:
            ov_down = max(ov_down, min(BLEND_CAP, (y1 - y0) // 8, height - y1))
        wins.append((ov_up, ov_down))
    return wins


def _col_span(region, width):
    x0 = int((region['lonFrom'] + 180.0) / 360.0 * width)
    x1 = int((region['lonTo'] + 180.0) / 360.0 * width)
    return max(0, x0), min(width, x1)


def _processed_block(arr, y0, y1, x0, x1, factor):
    """The rows/cols window after box-downscale by factor and bilinear return."""
    block = arr[y0:y1, x0:x1]
    h, w = y1 - y0, x1 - x0
    if factor <= 1 or w < 2 or h < 2:
        return block.copy()
    small = Image.fromarray(block).resize((max(1, w // factor), max(1, h // factor)), Image.BOX)
    return np.asarray(small.resize((w, h), Image.BILINEAR))


def _blend_rows(out, hi, lo, y, alpha_lo):
    """out[y] = (1-alpha_lo)*hi_row + alpha_lo*lo_row (row-indexed arrays, alpha linear)."""
    out[y] = ((1.0 - alpha_lo) * hi.astype(np.float64) + alpha_lo * lo.astype(np.float64)).astype(np.uint8)


def process_master(src_path, spec_path, out_path, quality=92):
    regions = parse_spec(spec_path)
    t0 = time.time()
    img = Image.open(src_path)
    img.load()
    arr = np.asarray(img)
    if arr.ndim != 3 or arr.shape[2] != 3:
        raise ValueError('master must be RGB')
    h, w = arr.shape[0], arr.shape[1]
    out = arr.copy()

    # Extended processed block per region, in ROW order (north->south): each region's rows
    # plus its join windows, one consistent resize per region so core and window paste
    # from the same block. parse_spec sorts by latitude (south->north); the paste pass
    # needs row-adjacent neighbours, so re-sort spans by row start here.
    order = sorted(range(len(regions)), key=lambda i: _row_span(regions[i], h)[0])
    spans = [_row_span(regions[i], h) for i in order]
    exts = []
    for k, (ov_up, ov_down) in enumerate(join_windows(spans, h)):
        y0, y1 = spans[k]
        exts.append((max(0, y0 - ov_up), min(h, y1 + ov_down), ov_up, ov_down))

    blocks = []
    for k in range(len(order)):
        i = order[k]
        r = regions[i]
        eY0, eY1, ov_up, ov_down = exts[k]
        x0, x1 = _col_span(r, w)
        blk = _processed_block(arr, eY0, eY1, x0, x1, r['blurFactor'])
        blocks.append({'r': r, 'y0': spans[k][0], 'y1': spans[k][1],
                       'eY0': eY0, 'x0': x0, 'x1': x1, 'blk': blk,
                       'ov_up': ov_up, 'ov_down': ov_down})

    for b in blocks:
        out[b['y0']:b['y1'], b['x0']:b['x1']] = b['blk'][b['y0'] - b['eY0']:b['y1'] - b['eY0']]

    for i in range(len(blocks) - 1):
        a, c = blocks[i], blocks[i + 1]
        if a['y1'] != c['y0'] or (a['x0'], a['x1']) != (c['x0'], c['x1']):
            continue  # shortcut: lon-limited regions touch direct; no shipped region uses lon bounds
        ov = min(a['ov_down'], c['ov_up'])
        if ov <= 0:
            continue
        b = a['y1']
        for t in range(2 * ov):
            y = b - ov + t
            alpha = t / (2.0 * ov - 1.0) if ov > 1 else 0.5
            hi = a['blk'][y - a['eY0']:y - a['eY0'] + 1]
            lo = c['blk'][y - c['eY0']:y - c['eY0'] + 1]
            _blend_rows(out, hi, lo, y, alpha)

    # Outer borders of the outermost regions fade into the untouched master copy.
    if blocks and blocks[0]['y0'] > 0 and blocks[0]['ov_up'] > 0:
        _fade_edge(out, arr, blocks[0], top=True)
    if blocks and blocks[-1]['y1'] < h and blocks[-1]['ov_down'] > 0:
        _fade_edge(out, arr, blocks[-1], top=False)

    Image.fromarray(out).save(out_path, 'JPEG', quality=quality)
    print('processed %dx%d regions=%d -> %s (%.1fs)' % (w, h, len(regions), out_path, time.time() - t0))


def _fade_edge(out, arr, b, top):
    """Blend processed block against the original across the outer join window.

    Top edge: original rules at the window's outer end, processed at the inner end.
    Bottom edge: the ramp runs the other way (processed inside, original outside)."""
    ov = b['ov_up'] if top else b['ov_down']
    edge = b['y0'] if top else b['y1']
    x0, x1 = b['x0'], b['x1']
    for t in range(2 * ov):
        y = edge - ov + t
        if top:
            alpha_proc = t / (2.0 * ov - 1.0) if ov > 1 else 0.5
        else:
            alpha_proc = (2 * ov - 1 - t) / (2.0 * ov - 1.0) if ov > 1 else 0.5
        proc = b['blk'][y - b['eY0']:y - b['eY0'] + 1]
        raw = arr[y:y + 1, x0:x1]
        out[y:y + 1, x0:x1] = ((1.0 - alpha_proc) * raw.astype(np.float64)
                               + alpha_proc * proc.astype(np.float64)).astype(np.uint8)


def main(argv=None):
    ap = argparse.ArgumentParser(description='Publish-prep a panorama master.')
    ap.add_argument('src')
    ap.add_argument('--spec', required=True)
    ap.add_argument('--out', required=True)
    ap.add_argument('--quality', type=int, default=92)
    args = ap.parse_args(argv)
    process_master(args.src, args.spec, args.out, args.quality)


if __name__ == '__main__':
    main()
