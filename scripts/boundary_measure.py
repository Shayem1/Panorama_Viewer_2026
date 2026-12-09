"""boundary_measure: turn the owner's annotated viewer screenshots back into master
lat/lon geometry (privacy zone lines, blackout boxes).

Method: the viewer renders the equirect master with a Marzipano RectilinearView
(vertical fov degrees <= 90). For a fitted (yaw, pitch, fov) triple, every screenshot
pixel maps to a viewing ray -> master lat/lon. We fit the triple so that:
  (1) the measured sky/land skyline in the shot matches the master's skyline curve
      (content-based yaw+shape anchor), and
  (2) optionally the drawn GREEN ink curve matches the known implemented boundary
      lat curve (absolute vertical anchor).
Canvas crop offsets are absorbed by pitch/yaw (degenerate pair) - harmless: any
pixel's lat/lon is right as long as the fit explains the data.

Commands:
  skyline-cache --master <jpg> --out <json>
  measure --master-cache <json> --shot <img> [--green-spec <spec.json>]
          --out <json> [--overlay <png>] [--fov-lo 55 --fov-hi 92]
"""
import argparse
import json
import math
import os
import time

import numpy as np
from PIL import Image, ImageDraw

Image.MAX_IMAGE_PIXELS = None
DEG = math.pi / 180.0


# ---------- shared helpers ----------

def load_luma(path, max_w):
    im = Image.open(path).convert('RGB')
    w, h = im.size
    if w > max_w:
        im = im.resize((max_w, max(int(h * max_w / w), 1)), Image.BOX)
    a = np.asarray(im, dtype=np.float64)
    lum = 0.299 * a[..., 0] + 0.587 * a[..., 1] + 0.114 * a[..., 2]
    return a, lum


def ink_masks(a):
    """Hand-drawn stroke masks: green / red / yellow."""
    r, g, b = a[..., 0], a[..., 1], a[..., 2]
    red = (r > 140) & (g < 95) & (b < 95)
    green = (g > 130) & (r < 115) & (b < 115)
    yellow = (r > 160) & (g > 130) & (b < 110) & (np.abs(r - g) < 90)
    return {'red': red, 'green': green, 'yellow': yellow}


def col_transitions(lum, ink, max_depth=1000, min_drop=30):
    """Per column: the row where the sky->land brightness cliff is. Strategy:
    start below the black zenith band, then find where the running mean drops the
    most (sky window vs a later window). Returns (W,) row index or -1. Ink pixels
    are filled from nearest non-ink neighbours so strokes don't fake cliffs."""
    h, w = lum.shape
    out = np.full(w, -1, dtype=np.int64)
    k1, k2, gap = 30, 30, 40
    for x in range(w):
        col = lum[:, x]
        if ink is not None:
            mask = ink[:, x]
            if mask.any():
                ys = np.nonzero(mask)[0]
                good = np.nonzero(~mask)[0]
                if good.size >= 2:
                    col = col.copy()
                    col[ys] = np.interp(ys, good, col[good])
        above = col > 25
        s = -1
        for y in range(0, h - gap - k2 - 6):
            if above[y:y + 6].all():
                s = y
                break
        if s < 0:
            continue
        cs = np.concatenate(([0.0], np.cumsum(col)))
        y_hi = min(s + max_depth, h - gap - k2)
        if y_hi <= s + 4:
            continue
        m1 = (cs[s + k1:y_hi + k1] - cs[s:y_hi]) / k1
        m2 = (cs[s + gap + k2:y_hi + gap + k2] - cs[s + gap:y_hi + gap]) / k2
        diff = m1 - m2
        j = int(np.argmax(diff))
        if diff[j] >= min_drop:
            y = s + j + k1 // 2
            if 0 < y < h - 2:
                out[x] = y
    return out


# ---------- master skyline cache ----------

def cmd_skyline_cache(args):
    a, lum = load_luma(args.master, 5000)
    h, w = lum.shape
    ys2 = col_transitions(lum, None)
    lons = np.linspace(-180.0, 180.0, w)
    lat = 90.0 - (ys2.astype(np.float64) + 0.5) / h * 180.0
    valid = ys2 >= 0
    cache = {'masterW': w, 'masterH': h, 'cols': [[round(float(l), 3), -1.0, round(float(y), 1)]
                                    for l, y in zip(lons, ys2)]}
    with open(args.out, 'w', encoding='utf-8') as f:
        json.dump(cache, f)
    good = int(valid.sum())
    print('skyline cache: %d/%d columns valid -> %s' % (good, w, args.out))
    if good:
        print('lat range %.2f..%.2f' % (lat[valid].min(), lat[valid].max()))


def load_master_cache(path):
    c = json.load(open(path, encoding='utf-8'))
    arr = np.array(c['cols'], dtype=np.float64)  # lon, top, y (reduced coords)
    lons = arr[:, 0]
    tops = arr[:, 2]
    h_reduced = arr[:, 2].max() * 0 + 2500  # unknown exact reduced h; recompute below
    return c


# ---------- projection model ----------

def project(xs, ys, cx, cy, fx, fy, yaw_deg, pitch_deg):
    """Screenshot px -> (lon_deg, lat_deg) through the rectilinear ray model."""
    u = (xs - cx) / fx
    v = (cy - ys) / fy
    th = yaw_deg * DEG
    ph = pitch_deg * DEG
    ct, st = math.cos(th), math.sin(th)
    x1 = u * ct + (-1.0) * st
    z1 = -u * st + (-1.0) * ct
    y2 = v * math.cos(ph) - z1 * math.sin(ph)
    n = np.sqrt(u * u + v * v + 1.0)
    lat = np.degrees(np.arcsin(np.clip(y2 / n, -1, 1)))
    lon = np.degrees(np.arctan2(x1, -z1))
    return lon, lat


# ---------- measure / fit ----------

def fit_cost(lum, ink_by_col_sky, x_sky, y_sky, x_gr, y_gr, green_spec, cache_cols, cache_h,
             W, H, cx, cy, fx, fy, yaw, pitch):
    lon, lat = project(x_sky, y_sky, cx, cy, fx, fy, yaw, pitch)
    # master skyline lat at those lons (interp over cache columns)
    clon = cache_cols[:, 0]
    clat = 90.0 - (cache_cols[:, 2] + 0.5) / cache_h * 180.0
    valid = (cache_cols[:, 2] >= 0)
    clon_v, clat_v = clon[valid], clat[valid]
    mlat = np.interp(lon, clon_v, clat_v)
    err = lat - mlat
    err = np.clip(err, -1.5, 1.5)          # robust: cap detection wobble
    cost = float((err ** 2).sum())
    if green_spec is not None:
        lon_g, lat_g = project(x_gr, y_gr, cx, cy, fx, fy, yaw, pitch)
        glat = green_lat_at(green_spec, lon_g)
        eg = np.clip(lat_g - glat, -2.0, 2.0)
        cost += 1.5 * float((eg ** 2).sum())
    return cost


def green_lat_at(spec, lons):
    b = spec['regions'][0]['boundaryByLon']
    lons = np.atleast_1d(lons)
    out = np.empty_like(lons, dtype=np.float64)
    for i, lo in enumerate(lons):
        if lo <= b[0][0]:
            out[i] = b[0][1]
            continue
        if lo >= b[-1][0]:
            out[i] = b[-1][1]
            continue
        for (l1, t1), (l2, t2) in zip(b, b[1:]):
            if lo <= l2:
                out[i] = t1 + (lo - l1) / (l2 - l1) * (t2 - t1)
                break
    return out


def topmost_runs(ink, min_cols_gap=3):
    """Per column topmost ink run centroid -> (x array, y array) with gaps."""
    h, w = ink.shape
    xs, ys = [], []
    for x in range(w):
        rows = np.nonzero(ink[:, x])[0]
        if rows.size:
            xs.append(x)
            ys.append(rows[:6].mean() if rows.size >= 6 else rows.mean())
    return np.array(xs, dtype=np.float64), np.array(ys, dtype=np.float64)


def rectify_curve(ink, calib, color_name):
    """Ink curve px -> lat/lon sample points; then simplified vertex list per lon bin."""
    a = ink
    xs, ys = topmost_runs(a)
    if xs.size == 0:
        return []
    lon, lat = project(xs, ys, calib['cx'], calib['cy'], calib['fx'], calib['fy'],
                       calib['yaw'], calib['pitch'])
    order = np.argsort(lon)
    lon, lat = lon[order], lat[order]
    verts = []
    step = 7.5
    lo0 = -180.0
    for lo in np.arange(-180.0, 180.0001, step):
        sel = (lon >= lo - step / 2) & (lon < lo + step / 2)
        if sel.sum() < 3:
            continue
        # median lat in window; weighted toward the measured band center
        verts.append([round(float(lo), 2), round(float(np.median(lat[sel])), 2)])
    if not verts:
        return []
    # ensure endpoints cover -180..180 via edge extension
    if verts[0][0] > -180.0:
        verts.insert(0, [-180.0, verts[0][1]])
    if verts[-1][0] < 180.0:
        verts.append([180.0, verts[-1][1]])
    return verts


def detect_boxes(ink):
    """Closed drawn rectangles -> list of (x0, y0, x1, y1). Simple column clustering."""
    h, w = ink.shape
    col_runs = []
    for x in range(w):
        rows = np.nonzero(ink[:, x])[0]
        if rows.size == 0:
            col_runs.append(None)
            continue
        # cluster rows into runs
        runs = []
        start = rows[0]
        prev = rows[0]
        for r in rows[1:]:
            if r - prev > 4:
                runs.append((start, prev))
                start = r
            prev = r
        runs.append((start, prev))
        col_runs.append(runs)
    boxes = []
    x = 0
    while x < w:
        if col_runs[x] is None or len(col_runs[x]) < 2:
            x += 1
            continue
        x0 = x
        tops, bots = [], []
        while x < w and col_runs[x] is not None and len(col_runs[x]) >= 2:
            runs = col_runs[x]
            tops.append(runs[0][0])
            bots.append(runs[-1][1])
            x += 1
        x1 = x - 1
        if x1 - x0 < 30:
            continue
        boxes.append((x0, int(np.median(tops)), x1, int(np.median(bots))))
    return boxes


def cmd_measure(args):
    a, lum = load_luma(args.shot, 2000)
    H, W = lum.shape
    masks = ink_masks(a)
    ink_any = masks['red'] | masks['green'] | masks['yellow']

    cache = json.load(open(args.master_cache, encoding='utf-8'))
    cache_cols = np.array(cache['cols'], dtype=np.float64)
    cache_h = cache['masterH'] if 'masterH' in cache else 2500

    trans = col_transitions(lum, ink_any)
    heavy_ink = ink_any.sum(axis=0) > 14
    idx = np.nonzero((trans >= 0) & ~heavy_ink)[0]
    xs = idx.astype(np.float64)
    ys = trans[idx].astype(np.float64)
    print('shot %dx%d, skyline cols=%d' % (W, H, xs.size))

    green_spec = None
    if args.green_spec:
        green_spec = json.load(open(args.green_spec, encoding='utf-8'))
        gx, gy = topmost_runs(masks['green'])
        sel = gx >= 0
        gx, gy = gx[sel], gy[sel]
        print('green ink cols=%d' % gx.size)
    else:
        gx, gy = np.zeros(0), np.zeros(0)

    cx, cy = W / 2.0, H / 2.0
    aspect = W / H

    def make_fxy(fov_v):
        fy = (H / 2.0) / math.tan(fov_v * DEG / 2.0)
        hfov = 2.0 * math.degrees(math.atan(math.tan(fov_v * DEG / 2.0) * aspect))
        fx = (W / 2.0) / math.tan(hfov * DEG / 2.0)
        return fx, fy

    best = None
    t0 = time.time()

    def try_grid(yaw_rng, pitch_rng, fov_rng, fx_mode):
        nonlocal best
        for fov in fov_rng:
            fx, fy = make_fxy(fov)
            for pitch in pitch_rng:
                for yaw in yaw_rng:
                    c = fit_cost(None, None, xs, ys, gx, gy, green_spec,
                                  cache_cols, cache_h, W, H, cx, cy, fx, fy, yaw, pitch)
                    if best is None or c < best[0]:
                        best = (c, yaw, pitch, fov)

    yr = np.arange(-180.0, 180.5, 4.0)
    pr = np.arange(-16.0, 16.5, 3.0)
    fr = np.arange(args.fov_lo, args.fov_hi + 0.1, 6.0)
    try_grid(yr, pr, fr, 'v')
    print('coarse best: cost=%.1f yaw=%.1f pitch=%.1f fov=%.1f (%.1fs)' % (*best, time.time() - t0))

    b = best
    yr = np.arange(b[1] - 5, b[1] + 5.1, 0.5)
    pr = np.arange(b[2] - 5, b[2] + 5.1, 0.5)
    fr = np.arange(max(args.fov_lo, b[3] - 9), min(args.fov_hi, b[3] + 9.1), 2.0)
    try_grid(yr, pr, fr, 'v')
    print('mid best: cost=%.1f yaw=%.2f pitch=%.2f fov=%.2f' % best)

    b = best
    yr = np.arange(b[1] - 1.5, b[1] + 1.51, 0.1)
    pr = np.arange(b[2] - 1.5, b[2] + 1.51, 0.1)
    fr = np.arange(max(args.fov_lo, b[3] - 3), min(args.fov_hi, b[3] + 3.1), 0.5)
    try_grid(yr, pr, fr, 'v')
    print('fine best: cost=%.1f yaw=%.2f pitch=%.2f fov=%.2f' % best)

    cost, yaw, pitch, fov = best
    fx, fy = make_fxy(fov)
    calib = {'shotW': W, 'shotH': H, 'cx': cx, 'cy': cy, 'fx': fx, 'fy': fy,
             'yaw': yaw, 'pitch': pitch, 'fovV': fov, 'costPerCol': cost / max(1, xs.size)}
    print('calib:', json.dumps({k: (round(v, 4) if isinstance(v, float) else v)
                                for k, v in calib.items()}))

    out = {'calib': calib, 'curves': {}, 'boxes': {}}
    for name in ('red', 'green', 'yellow'):
        out['curves'][name] = rectify_curve(masks[name], calib, name)

    boxes_px = detect_boxes(masks['red'])
    for i, (x0, y0, x1, y1) in enumerate(boxes_px):
        pts = [(x0, y0), (x1, y0), (x0, y1), (x1, y1), ((x0 + x1) / 2, y0), ((x0 + x1) / 2, y1)]
        lons, lats = project(np.array([p[0] for p in pts], dtype=np.float64),
                             np.array([p[1] for p in pts], dtype=np.float64),
                             cx, cy, fx, fy, yaw, pitch)
        out['boxes']['box%d' % i] = {'lonFrom': round(float(lons.min()), 2),
                                     'lonTo': round(float(lons.max()), 2),
                                     'latFrom': round(float(lats.min()), 2),
                                     'latTo': round(float(lats.max()), 2),
                                     'px': [x0, y0, x1, y1]}

    with open(args.out, 'w', encoding='utf-8') as f:
        json.dump(out, f, indent=2)
    print('measure out ->', args.out)

    if args.overlay:
        im = Image.open(args.shot).convert('RGB').resize((W, H))
        d = ImageDraw.Draw(im)
        lon_sky, lat_sky = project(xs, ys, cx, cy, fx, fy, yaw, pitch)
        d.line([(x, y) for x, y in zip(xs, ys)], fill=(0, 255, 255), width=2)
        mlon = cache_cols[:, 0]
        mlat = 90.0 - (cache_cols[:, 2] + 0.5) / cache_h * 180.0
        valid = cache_cols[:, 2] >= 0
        pred_lat = np.interp(lon_sky, mlon[valid], mlat[valid])
        # predicted skyline pixel rows: invert lat -> ray v -> py
        for lo, pl in zip(lon_sky, pred_lat):
            th, ph = yaw * DEG, pitch * DEG
            u = math.tan((lo - yaw) * DEG) if abs(lo - yaw) < 89 else 0.0
            # reconstruct v for lat pl: y2 = sin(pl)*n; solve numerically over v
            lo2 = lo
            # binary search v in [-3,3]
            lo_v, hi_v = -4.0, 4.0
            for _ in range(40):
                v = (lo_v + hi_v) / 2
                x1 = u * math.cos(th) - math.sin(th)
                z1 = -u * math.sin(th) - math.cos(th)
                y2 = v * math.cos(ph) - z1 * math.sin(ph)
                nrm = math.sqrt(u * u + v * v + 1.0)
                la = math.degrees(math.asin(max(-1, min(1, y2 / nrm))))
                if la < pl:
                    lo_v = v
                else:
                    hi_v = v
            v = (lo_v + hi_v) / 2
            py = cy - v * fy
            px = cx + u * fx
            if 0 <= px < W and 0 <= py < H:
                d.point((px, py), fill=(255, 0, 255))
        for name, col in (('red', (255, 60, 60)), ('green', (60, 220, 60)), ('yellow', (255, 220, 0))):
            xs2, ys2 = topmost_runs(masks[name])
            if xs2.size:
                d.line([(x, y) for x, y in zip(xs2, ys2)], fill=col, width=1)
        im.save(args.overlay)
        print('overlay ->', args.overlay)


def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest='cmd', required=True)
    p1 = sub.add_parser('skyline-cache')
    p1.add_argument('--master', required=True)
    p1.add_argument('--out', required=True)
    p1.set_defaults(fn=cmd_skyline_cache)
    p2 = sub.add_parser('measure')
    p2.add_argument('--master-cache', required=True)
    p2.add_argument('--shot', required=True)
    p2.add_argument('--green-spec')
    p2.add_argument('--out', required=True)
    p2.add_argument('--overlay')
    p2.add_argument('--fov-lo', type=float, default=55.0)
    p2.add_argument('--fov-hi', type=float, default=92.0)
    p2.set_defaults(fn=cmd_measure)
    args = ap.parse_args()
    args.fn(args)


if __name__ == '__main__':
    main()
