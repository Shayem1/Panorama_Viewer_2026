import json
import math
import os
import shutil
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', 'scripts'))

from PIL import Image
from pano_tiler import geometry, engine


def make_synthetic(path, W=256, H=128):
    """Gradient with two known markers (verified by probe: see plan/decisions.md).

    Marker A (yellow 255,255,0) at lon=+45deg, lat=0.
      -> u = W/2 + W*45/360, v = H/2. Sits ON the f|r face edge; on face 'f' it is
         clipped to the right columns (xmin..T-1), vertically rows [~235, ~281] for T=512.
    Marker B (red 255,0,0) at lon=+20deg, lat=+20deg.
      -> fully interior to face 'f'; probe-verified centroid fractions (t=512): x 0.683, y 0.290.
    """
    img = Image.new('RGB', (W, H))
    px = img.load()
    for x in range(W):
        c = int(128 + 127 * math.sin(2 * math.pi * x / W))
        for y in range(H):
            px[x, y] = (c, 0 if y > H // 2 else 64, 255)

    def blob(u, v, color):
        for dx in range(-3, 4):
            for dy in range(-3, 4):
                px[(int(u) + dx) % W, (int(v) + dy) % H] = color

    u_a = int(W / 2 + W * 45.0 / 360.0)          # lon +45deg, lat 0
    v_a = H // 2
    blob(u_a, v_a, (255, 255, 0))                # marker A: yellow crosshair
    u_b = int(W / 2 + W * 20.0 / 360.0)          # lon +20deg
    v_b = int(H / 2 - (H / math.pi) * math.radians(20))   # lat +20deg
    blob(u_b, v_b, (255, 0, 0))                  # marker B: red crosshair
    img.save(path, 'JPEG', quality=95)


class TestEngine(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix='pano_test_')
        self.src = os.path.join(self.tmp, 'Synthetic Pano (test).jpg')
        make_synthetic(self.src)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_slugify(self):
        self.assertEqual(engine.slugify('Extremely Large Panorama.JPG'), 'extremely-large-panorama')

    def test_full_layout_medium_scale(self):
        # W=256 -> F = ceil(256/pi/512)*512 = 512 (smallest face; N0=1, T=512)
        out_root = os.path.join(self.tmp, 'pano')
        meta = engine.write_pano(self.src, out_root)
        base = os.path.join(out_root, 'synthetic-pano-test')
        self.assertEqual(meta['id'], 'synthetic-pano-test')
        for f in ('index.html', 'pano.json', 'preview.jpg'):
            self.assertTrue(os.path.isfile(os.path.join(base, f)), f)
        # N0 = 1 -> K=0 levels? Guard: smallest meaningful pyramid is one level (z0 only, preview-rendered).
        lv = meta['levels']
        self.assertEqual(lv[0]['size'], geometry.face_px(256))
        self.assertFalse(os.path.isdir(os.path.join(base, 'tiles', 'z0')))
        # preview dims: W=T H=6T
        with Image.open(os.path.join(base, 'preview.jpg')) as prev:
            t = meta['tilePx']
            self.assertEqual(prev.size, (t, 6 * t))
        # index stub references shared app assets
        with open(os.path.join(base, 'index.html'), encoding='utf-8') as fh:
            html = fh.read()
        self.assertIn('<script src="../../app/viewer.js"></script>', html)
        self.assertIn('id="pano"', html)

    def test_markers_land_where_projected(self):
        out_root = os.path.join(self.tmp, 'pano2')
        engine.write_pano(self.src, out_root, pano_id='synthetic-pano-test')
        base = os.path.join(out_root, 'synthetic-pano-test')
        with open(os.path.join(base, 'pano.json'), encoding='utf-8') as fh:
            meta = json.load(fh)
        t = meta['tilePx']
        with Image.open(os.path.join(base, 'preview.jpg')).convert('RGB') as prev:
            # band index 2 is 'f' in bdflru; front face at z0 is T x T with center ~ image center of pano
            fband = prev.crop((0, 2 * t, t, 3 * t)).load()

        def find(pred):
            return [(x, y) for y in range(t) for x in range(t) if pred(*fband[x, y])]

        ya = find(lambda r, g, b: r > 180 and g > 180 and b < 90)      # marker A (yellow)
        self.assertTrue(ya, 'marker A not found on front face')
        axmin = min(p[0] for p in ya)
        aymin = min(p[1] for p in ya) / (t - 1)
        aymax = max(p[1] for p in ya) / (t - 1)
        # lon +45deg -> right edge of the front face (marker spills onto face 'r'); well right of center:
        self.assertGreater(axmin, t // 2 + t // 16)
        # lat 0 marker spans rows ~[0.46t, 0.55t] at T=512 (probe-verified): catches pole swap / vertical shift
        self.assertAlmostEqual(aymin, 0.46, delta=0.03)
        self.assertAlmostEqual(aymax, 0.55, delta=0.03)

        yb = find(lambda r, g, b: r > 180 and g < 90 and b < 90)       # marker B (red)
        self.assertTrue(yb, 'marker B not found on front face')
        bx = sum(p[0] for p in yb) / len(yb) / (t - 1)
        by = sum(p[1] for p in yb) / len(yb) / (t - 1)
        # lon +20deg, lat +20deg -> centroid ~ (0.683t, 0.290t); row is curved (linear in tan(lat)), probe-verified:
        self.assertAlmostEqual(bx, 0.683, delta=0.02)
        self.assertAlmostEqual(by, 0.290, delta=0.02)


if __name__ == '__main__':
    unittest.main()
