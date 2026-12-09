"""owner_marks: the round-27 script ruling, made tooling (owner 2026-12-09).

"make a script that sees the red squares and blacks them out, and finds the series of
red circles, connects them left to right (+ horizontal finish to the boarder) and blurs
everything below that line."

Two jobs:

  candidates(IMG)   - see the red marks in an annotated FULL panorama frame. The owner
                      annotates the whole equirect export, so pixels map straight to the
                      contract: lon = x/W*360-180, lat = 90 - y/H*180. Pen-red shapes are
                      classified by geometry: wide flat strokes are SQUARES (no-photo
                      zones, blackout rects at exactly their drawn size); small round
                      marks are CIRCLE DOTS (the blur boundary). A candidate grid image
                      supports visual confirmation - candidates are candidates: warm-toned
                      scene content (sunlit roads, tan streaks, lens flare near the sun)
                      can look red to a mask, so the CONFIRMED marks always come from the
                      owner's review and live in the marks record.

  build_spec(marks) - the confirmed marks record -> the publish spec JSON: one 96x blur
                      region whose boundaryByLon is the dots connected left to right with
                      horizontal finishes to both -180/+180 borders (everything below is
                      blurred, everything above stays original), plus blackouts at exactly
                      the drawn square rects.

CLI:
  python scripts\owner_marks.py candidates ANNOTATED.jpg [--grid CANDGRID.jpg]
  python scripts\owner_marks.py spec --marks scripts\publish_specs\sunset-2165-marks.json --out spec.json
"""
import argparse
import json
import math
import sys

import numpy as np
from PIL import Image, ImageDraw

Image.MAX_IMAGE_PIXELS = None


def _dilate(m):
    return m | np.roll(m, 1, 0) | np.roll(m, -1, 0) | np.roll(m, 1, 1) | np.roll(m, -1, 1) \
        | np.roll(np.roll(m, 1, 0), 1, 1) | np.roll(np.roll(m, -1, 0), 1, 1) \
        | np.roll(np.roll(m, 1, 0), -1, 1) | np.roll(np.roll(m, -1, 0), -1, 1)


def candidates(path):
    """Return {'squares': [...], 'dots': [...]} from an annotated full-frame image.

    Pen-red strict mask: strongly saturated red, clearly not scene content. Components
    are one dilation step so a hatched circle merges; small components (<5 real pixels)
    are noise. Shape law (measured on the owner's round-27 frame): a SQUARE is wide and
    flat (w >= 14 px, 4 <= h <= 14 px, w >= 2.2*h); a DOT is a small blob (<= 18 px
    across). Squares carry lonFrom/lonTo/latFrom/latTo (outer bbox edge +1 mapping);
    dots carry their bbox centre.
    """
    a = np.asarray(Image.open(path).convert('RGB'), dtype=np.float64)
    h, w = a.shape[:2]
    r, g, b = a[..., 0], a[..., 1], a[..., 2]
    red = (r > 120) & (g < 90) & (b < 90) & (r - g > 55) & (r - b > 45)
    m2 = _dilate(red)

    lab = np.zeros((h, w), dtype=np.int32)
    comps = []
    cur = 0
    for sy in range(h):
        for sx in range(w):
            if not m2[sy, sx] or lab[sy, sx]:
                continue
            cur += 1
            lab[sy, sx] = cur
            stack = [(sy, sx)]
            ys0 = ys1 = sy
            xs0 = xs1 = sx
            while stack:
                y, x = stack.pop()
                if y < ys0: ys0 = y
                if y > ys1: ys1 = y
                if x < xs0: xs0 = x
                if x > xs1: xs1 = x
                for dy in (-1, 0, 1):
                    for dx in (-1, 0, 1):
                        ny, nx = y + dy, x + dx
                        if 0 <= ny < h and 0 <= nx < w and m2[ny, nx] and not lab[ny, nx]:
                            lab[ny, nx] = cur
                            stack.append((ny, nx))
            real = int(red[ys0:ys1 + 1, xs0:xs1 + 1].sum())
            if real < 5:
                continue
            wd, ht = xs1 - xs0 + 1, ys1 - ys0 + 1

            def lon(px):
                return round((px) / w * 360.0 - 180.0, 2)

            def lat(py):
                return round(90.0 - (py) / h * 180.0, 2)

            if wd >= 14 and 4 <= ht <= 14 and wd >= 2.2 * ht:
                comps.append({'kind': 'square',
                              'lonFrom': lon(xs0), 'lonTo': lon(xs1 + 1),
                              'latFrom': lat(ys1 + 1), 'latTo': lat(ys0),
                              'real': real, 'px': [xs0, xs1, ys0, ys1]})
            elif wd <= 18 and ht <= 18:
                comps.append({'kind': 'dot',
                              'lon': round(((xs0 + xs1) / 2.0) / w * 360.0 - 180.0, 2),
                              'lat': round(90.0 - ((ys0 + ys1) / 2.0) / h * 180.0, 2),
                              'real': real})
            # wide tall components (text labels?) are neither - left out
    squares = sorted([c for c in comps if c['kind'] == 'square'], key=lambda c: c['lonFrom'])
    dots = sorted([{'lon': c['lon'], 'lat': c['lat'], 'real': c['real']}
                   for c in comps if c['kind'] == 'dot'], key=lambda c: c['lon'])
    return {'squares': squares, 'dots': dots}


def candidate_grid(path, out_path, marks=None):
    """Zoomed candidate review grid (each strict-red mark cropped and indexed) so the
    owner's next annotation can be confirmed mark-by-mark before it becomes the record."""
    marks = marks or candidates(path)
    from PIL import Image as _I  # local re-import fine
    im = Image.open(path).convert('RGB')
    W, H = im.size
    items = ([('S', c['px'][0], c['px'][1], c['px'][2], c['px'][3],
               c['lonFrom'], c['latTo']) for c in marks['squares']] +
             [('D', max(0, int((c['lon'] + 180) / 360 * W) - 13),
               max(0, int((90 - c['lat']) / 180 * H) - 13), 0, 0, c['lon'], c['lat'])
              for c in marks['dots']])
    # normalize: squares use px bbox, dots recompute window
    tiles = []
    for kind, x0, x1, y0, y1, lon_v, lat_v in items:
        if kind == 'D':
            cx = (lon_v + 180) / 360 * W
            cy = (90 - lat_v) / 180 * H
            x0 = int(max(0, min(W - 26, cx - 13)))
            tiles.append((kind, im.crop((x0, int(max(0, min(H - 26, cy - 13))), x0 + 26,
                                        int(max(0, min(H - 26, cy - 13))) + 26)), lon_v, lat_v))
        else:
            tiles.append((kind, im.crop((x0, y0, x1 + 1, y1 + 1)), lon_v, lat_v))
    cols_n = 7
    TILE, PAD = 190, 14
    rows_n = (len(tiles) + cols_n - 1) // cols_n
    grid = Image.new('RGB', (cols_n * (TILE + PAD) + PAD, rows_n * (TILE + PAD + 22) + PAD), (12, 12, 12))
    d = ImageDraw.Draw(grid)
    for i, (kind, crop_im, lon_v, lat_v) in enumerate(tiles):
        crop_im = crop_im.resize((TILE, TILE), Image.NEAREST)
        gx = PAD + (i % cols_n) * (TILE + PAD)
        gy = PAD + (i // cols_n) * (TILE + PAD + 22)
        grid.paste(crop_im, (gx, gy))
        d.text((gx, gy + TILE + 3), "%s%d %+5.1f,%+5.1f" % (kind, i, lon_v, lat_v), fill=(255, 255, 0))
    grid.save(out_path, quality=90)
    return out_path


def build_spec(marks):
    """Confirmed marks record -> publish spec (round-27 ruling, mechanically).

    marks = {'dots': [[lon, lat], ...] (owner circles, any order - they get sorted),
             'squares': [{'lonFrom','lonTo','latFrom','latTo'}, ...]}
    The boundary adds exactly two vertices: horizontal border finishes at -180 and +180
    at the first/last circle latitudes ('+ horizontal finish to the boarder').
    """
    dots = sorted([[float(lo), float(t)] for lo, t in marks['dots']], key=lambda p: p[0])
    if len(dots) < 2:
        raise ValueError('marks record needs at least two circles')
    line = [[-180.0, dots[0][1]]] + dots + [[180.0, dots[-1][1]]]
    for i in range(1, len(line)):
        if line[i][0] <= line[i - 1][0]:
            raise ValueError('boundary lons must strictly increase (got %s after %s)'
                             % (line[i][0], line[i - 1][0]))
    blackouts = sorted([{'lonFrom': float(q['lonFrom']), 'lonTo': float(q['lonTo']),
                         'latFrom': float(q['latFrom']), 'latTo': float(q['latTo'])}
                        for q in marks['squares']], key=lambda q: q['lonFrom'])
    return {
        'regions': [{
            'latFrom': -90,
            'latTo': 90,
            'blurFactor': 96,
            'stampText': 'BLURRED FOR PRIVACY',
            'boundaryByLon': line,
        }],
        'blackouts': blackouts,
    }


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = ap.add_subparsers(dest='cmd', required=True)
    c = sub.add_parser('candidates', help='list red marks in an annotated full-frame image')
    c.add_argument('image')
    c.add_argument('--grid', help='also write a zoomed candidate review grid image')
    c.set_defaults(fn=lambda a: _cmd_candidates(a))
    s = sub.add_parser('spec', help='build the publish spec JSON from a confirmed marks record')
    s.add_argument('--marks', required=True)
    s.add_argument('--out', help='output path (default stdout)')
    s.set_defaults(fn=lambda a: _cmd_spec(a))
    args = ap.parse_args()
    args.fn(args)


def _cmd_candidates(a):
    res = candidates(a.image)
    print(json.dumps(res, indent=2))
    print('squares=%d dots=%d - review them all (scene reds can sneak in); '
          'only owner-confirmed marks belong in the marks record.'
          % (len(res['squares']), len(res['dots'])))
    if a.grid:
        candidate_grid(a.image, a.grid, marks=res)
        print('grid ->', a.grid)


def _cmd_spec(a):
    spec = build_spec(json.load(open(a.marks, encoding='utf-8')))
    txt = json.dumps(spec, indent=2)
    if a.out:
        with open(a.out, 'w', encoding='utf-8') as f:
            f.write(txt + '\n')
        print('spec ->', a.out)
    else:
        print(txt)


if __name__ == '__main__':
    main()
