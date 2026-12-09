"""Owner-marks gates (round 27, 2026-12-09): the script ruling made tooling.

The owner's ruling was literal: "make a script that sees the red squares and blacks them
out, and finds the series of red circles, connects them left to right (+ horizontal
finish to the border) and blurs everything below that line."

owner_marks.py is that script. It has two jobs:
  candidates(): read an annotated FULL panorama frame (the owner draws on the whole
      equirect export; pixels map straight to lat/lon) and list every red mark,
      classified into squares (the no-photo zones) and circle dots (the blur line).
  build_spec(): turn the confirmed marks record into the publish spec JSON -
      one 96x blur region whose boundary is the dots connected left-to-right with
      horizontal finishes to both borders, plus blackout rects at the drawn square size.
Gates: the shipped sunset-2165 spec must be exactly what build_spec produces from the
committed marks record, and candidates() must recover drawn marks from a synthetic frame.
"""
import json
import os
import sys
import tempfile
import unittest

import numpy as np
from PIL import Image, ImageDraw

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', 'scripts'))

import owner_marks

HERE = os.path.dirname(__file__)
MARKS = os.path.join(HERE, '..', 'scripts', 'publish_specs', 'sunset-2165-marks.json')
SPEC = os.path.join(HERE, '..', 'scripts', 'publish_specs', 'sunset-2165.json')


class TestBuildSpec(unittest.TestCase):
    def test_shipped_spec_is_exactly_build_spec_output(self):
        marks = json.load(open(MARKS, encoding='utf-8'))
        built = owner_marks.build_spec(marks)
        shipped = json.load(open(SPEC, encoding='utf-8'))
        self.assertEqual(built, shipped,
                         'the shipped spec is not what build_spec produces from the marks record')

    def test_line_shape_is_the_ruling(self):
        marks = json.load(open(MARKS, encoding='utf-8'))
        built = owner_marks.build_spec(marks)
        b = built['regions'][0]['boundaryByLon']
        self.assertEqual(b[0][0], -180.0)
        self.assertEqual(b[-1][0], 180.0)
        # horizontal finishes sit AT the first/last circle latitudes
        self.assertEqual(b[0][1], b[1][1])
        self.assertEqual(b[-1][1], b[-2][1])
        # dots connected left to right, strictly increasing
        lons = [lon for lon, _ in b]
        self.assertEqual(lons, sorted(lons))
        self.assertEqual(len(b), len(marks['dots']) + 2)
        # the drawn series is wavy, not flat
        lats = [lat for _, lat in b]
        self.assertLess(min(lats), max(lats))


class TestCandidates(unittest.TestCase):
    """candidates() sees the marks a person actually drew: filled red squares (wide and
    flat) and small red circles, on a busy mid-tone frame, through JPEG round-trip."""

    DOTS = [(-179.5, -15.0), (-160.0, -12.0), (-140.0, -17.5), (-120.0, -24.0),
            (-100.0, -18.0), (-75.0, -23.0), (-50.0, -16.0), (-20.0, -17.0),
            (15.0, -25.0), (45.0, -32.0), (90.0, -30.0), (179.6, -14.5)]
    SQUARES = [(-139.50, -136.26, -1.08, 0.00), (-127.44, -121.86, -0.72, 0.18)]

    def _draw(self, path):
        W, H = 2000, 1000
        # busy mid-tone "ground" so marks are not trivially separable from background
        yy, xx = np.mgrid[0:H, 0:W]
        base = np.zeros((H, W, 3), dtype=np.uint8)
        base[..., 0] = (110 + 60 * np.abs(np.sin(xx / 90.0) * np.cos(yy / 70.0))).astype(np.uint8)
        base[..., 1] = (100 + 50 * np.abs(np.cos(xx / 60.0 + yy / 130.0))).astype(np.uint8)
        base[..., 2] = (95 + 45 * np.abs(np.sin(yy / 50.0 + xx / 210.0))).astype(np.uint8)
        im = Image.fromarray(base).convert('RGB')
        d = ImageDraw.Draw(im)

        def px(lon):
            return (lon + 180.0) / 360.0 * W

        def py(lat):
            return (90.0 - lat) / 180.0 * H

        for lon, lat in self.DOTS:
            x, y = px(lon), py(lat)
            r = 3.2
            d.ellipse([x - r, y - r, x + r, y + r], fill=(235, 25, 25))
        for lon0, lon1, lat0, lat1 in self.SQUARES:
            d.rectangle([px(lon0), py(lat1), px(lon1), py(lat0)], fill=(235, 25, 25))
        im.save(path, 'JPEG', quality=90)

    def test_candidates_recovers_drawn_marks(self):
        with tempfile.TemporaryDirectory() as td:
            p = os.path.join(td, 'annotated.jpg')
            self._draw(p)
            res = owner_marks.candidates(p)
            squares, dots = res['squares'], res['dots']

            self.assertEqual(len(squares), len(self.SQUARES),
                             'squares seen: %s' % [(round(s['lonFrom'], 1), round(s['lonTo'], 1)) for s in squares])
            for got in squares:
                best = min(self.SQUARES, key=lambda q: abs((q[0] + q[1]) / 2 - (got['lonFrom'] + got['lonTo']) / 2))
                self.assertLess(abs((got['lonFrom'] + got['lonTo']) / 2 - (best[0] + best[1]) / 2), 0.5,
                                'square centre lon off: %s' % got)
                self.assertLess(abs(got['latTo'] - best[3]), 0.5)

            self.assertEqual(len(dots), len(self.DOTS),
                             'dots seen: %d' % len(dots))
            for want_lon, want_lat in self.DOTS:
                near = [d_ for d_ in dots if abs(d_['lon'] - want_lon) < 0.6 and abs(d_['lat'] - want_lat) < 0.6]
                self.assertEqual(len(near), 1, 'dot at (%.2f, %.2f) seen as %s' % (want_lon, want_lat, near))


if __name__ == '__main__':
    unittest.main()
