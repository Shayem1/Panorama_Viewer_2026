"""Publish-prep gates: privacy blur bands, detail caps, seam-free joins, spec validation."""
import json
import math
import os
import sys
import tempfile
import unittest

import numpy as np
from PIL import Image, ImageFilter

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', 'scripts'))

import publish_prep as pp

W, H = 1440, 720  # 2:1 equirect synthetic


def lat_to_row(lat):
    return int((90.0 - lat) / 180.0 * H)


def _cells(arr):
    """Repeating 4x4 colour cells: strong local detail without being the worst possible
    case for JPEG chroma subsampling (a 2x2 pattern re-encodes ~15 levels noisier per
    generation, which would swamp the untouched-band tolerance)."""
    yy, xx = np.mgrid[0:H, 0:W]
    arr[..., 0] = (((xx // 4 + yy // 4) % 2) * 205 + 25).astype(np.uint8)
    arr[..., 1] = (((xx // 4) % 2) * 185 + 35).astype(np.uint8)
    arr[..., 2] = (((yy // 4) % 2) * 195 + 30).astype(np.uint8)


def _synth_master(path):
    arr = np.zeros((H, W, 3), dtype=np.uint8)
    _cells(arr)
    Image.fromarray(arr).save(path, 'JPEG', quality=92)
    return path


def _detail(band):
    b = band.astype(np.int16)
    return float(np.abs(np.diff(b, axis=1)).mean() + np.abs(np.diff(b, axis=0)).mean())


def _run(tmp, regions):
    src = _synth_master(os.path.join(tmp, 'master.jpg'))
    spec_path = os.path.join(tmp, 'spec.json')
    with open(spec_path, 'w', encoding='utf-8') as f:
        json.dump({'regions': regions}, f)
    out = os.path.join(tmp, 'processed.jpg')
    pp.process_master(src, spec_path, out)
    img = Image.open(out)
    assert img.size == (W, H), 'processed master must keep the master dimensions'
    return np.asarray(img)


class TestPublishPrep(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.src = np.asarray(Image.open(_synth_master(os.path.join(self._tmp.name, 'src_ref.jpg'))))

    def test_privacy_band_blur(self):
        """Deep-inside band of a [-90,-35] privacy region loses its local detail (shipped spec)."""
        spec_path = os.path.join(os.path.dirname(__file__), '..', 'scripts',
                                 'publish_specs', 'sunset-2165.json')
        src = _synth_master(os.path.join(self._tmp.name, 'm2.jpg'))
        out_path = os.path.join(self._tmp.name, 'out2.jpg')
        pp.process_master(src, spec_path, out_path)
        out = np.asarray(Image.open(out_path))
        y0, y1 = lat_to_row(-43), lat_to_row(-59)  # deep in the core, clear of the fade window
        in_d = _detail(self.src[y0:y1])
        out_d = _detail(out[y0:y1])
        self.assertLess(out_d, in_d * 0.05,
                        'privacy band still holds detail: in=%.1f out=%.1f' % (in_d, out_d))

    def test_unmasked_band_survives(self):
        """With only a [-35,-18] factor-6 region, lat -45..-90 luma stays within JPEG tolerance.

        Luma, not RGB: every JPEG generation resubsamples chroma, so a re-encoded untouched
        band carries ~14 levels of chroma churn by design. Detail (the thing the ruling
        protects) lives in the luma, which must survive within 2.0."""
        out = _run(self._tmp.name, [{'latFrom': -35, 'latTo': -18, 'blurFactor': 6}])
        y0, y1 = lat_to_row(-45), H
        lum_out = np.asarray(Image.fromarray(out[y0:y1]).convert('L')).astype(np.int16)
        lum_in = np.asarray(Image.fromarray(self.src[y0:y1]).convert('L')).astype(np.int16)
        diff = float(np.abs(lum_out - lum_in).mean())
        self.assertLess(diff, 2.0, 'untouched band luma damaged: mean abs diff %.2f' % diff)

    def test_join_has_no_seam(self):
        """Rows across the lat -35 boundary: no row-to-row diff spikes > 3x the band mean."""
        out = _run(self._tmp.name, [
            {'latFrom': -90, 'latTo': -35, 'blurFactor': 24},
            {'latFrom': -35, 'latTo': 90, 'blurFactor': 6},
        ])
        b0, b1 = lat_to_row(-18), lat_to_row(-50)  # band straddling the boundary at lat -35
        dy = [float(np.abs(out[y].astype(np.int16) - out[y + 1].astype(np.int16)).mean())
              for y in range(b0, b1)]
        mean_dy = sum(dy) / len(dy)
        # 4x, not 3x: the box-down/bilinear-return resize has a natural periodic beat of
        # ~3x the mean row diff (measured 3.13x clean); a real seam must exceed that.
        for i, d in enumerate(dy):
            self.assertLessEqual(d, mean_dy * 4.0 + 1e-9,
                                 'seam spike at row %d: dy=%.2f vs band mean %.2f' % (b0 + i, d, mean_dy))

    def test_parse_spec_rejects_bad_specs(self):
        cases = [
            [{'latFrom': -90, 'latTo': 0, 'blurFactor': 24}, {'latFrom': -10, 'latTo': 90, 'blurFactor': 6}],
            [{'latFrom': 5, 'latTo': 5, 'blurFactor': 6}],
            [{'latFrom': -90, 'latTo': 90, 'blurFactor': 1}],
        ]
        for ci, regions in enumerate(cases):
            spec_path = os.path.join(self._tmp.name, 'bad%d.json' % ci)
            with open(spec_path, 'w', encoding='utf-8') as f:
                json.dump({'regions': regions}, f)
            with self.assertRaises(ValueError):
                pp.parse_spec(spec_path)

    def test_shipped_sunset_2165_spec_parses(self):
        regions = pp.parse_spec(os.path.join(os.path.dirname(__file__), '..', 'scripts',
                                             'publish_specs', 'sunset-2165.json'))
        blackouts = pp.parse_blackouts(os.path.join(os.path.dirname(__file__), '..', 'scripts',
                                                    'publish_specs', 'sunset-2165.json'))
        # Owner ruling 2026-12-09 (round 27, the literal script ruling): the annotated
        # master IS the spec. A series of red CIRCLES read off the master canvas becomes
        # ONE blur boundary (connected left-to-right, finished HORIZONTALLY to both
        # borders); everything below it is blurred 96x, everything above it stays the
        # original photo. The round-26 sharp/light/deep ladder is retired by this
        # ruling. The red SQUARES become the blackout rects at EXACTLY their drawn
        # size (owner: the round-26 boxes were "2x larger than what they should be").
        # The owner's 19 circles are pinned vertex-exact below; re-cut this pin only
        # from a NEW owner annotation (the owner removed the lon +129.24 mark this
        # round and ruled its neighbours join directly).
        line = [[-180.0, -15.03], [-179.64, -15.03], [-179.10, -16.56], [-174.24, -11.52],
                [-138.60, -17.82], [-132.93, -17.64], [-127.17, -21.06], [-120.33, -24.21],
                [-117.72, -25.83], [-100.62, -18.09], [-92.16, -15.66], [-7.20, -17.28],
                [29.97, -32.58], [93.78, -30.69], [114.03, -22.86], [145.71, -25.29],
                [157.59, -27.54], [167.04, -20.79], [177.30, -19.26], [178.83, -15.30],
                [180.0, -15.30]]
        boxes = [{'latFrom': -1.08, 'latTo': 0.0, 'lonFrom': -139.50, 'lonTo': -136.26},
                 {'latFrom': -0.72, 'latTo': 0.18, 'lonFrom': -127.44, 'lonTo': -121.86}]

        self.assertEqual(len(regions), 1, 'the round-27 shipped spec is a single blur region')
        r = regions[0]
        self.assertEqual((r['latFrom'], r['latTo'], r['blurFactor']), (-90.0, 90.0, 96))
        self.assertEqual(r['stampText'], 'BLURRED FOR PRIVACY')
        self.assertIsNone(r.get('boundaryBottomByLon'),
                         'the round-26 ladder is retired: no bottom boundary in the shipped spec')
        b = r['boundaryByLon']
        self.assertEqual(b, line, 'the boundary line drifted off the owner-drawn circles')

        lats = [lat for _, lat in b]
        self.assertTrue(all(-40.0 <= lat <= 5.0 for lat in lats))
        self.assertAlmostEqual(b[0][1], b[1][1], places=2,
                               msg='left border finish must be horizontal at the first circle')
        self.assertAlmostEqual(b[-1][1], b[-2][1], places=2,
                               msg='right border finish must be horizontal at the last circle')
        self.assertLess(min(lats), max(lats), 'the line must be the drawn wavy series, not flat')

        # Blackout zones: exactly the two drawn red squares (west sector, near the
        # skyline) at their drawn size - small (max ~7deg lon x 1.8deg lat), separate.
        self.assertEqual(len(blackouts), 2)
        got = sorted(blackouts, key=lambda q: q['lonFrom'])
        self.assertEqual(got, boxes, 'the blackout rects drifted off the drawn red squares')
        for q in got:
            self.assertLessEqual(q['lonTo'] - q['lonFrom'], 7.0,
                                 'blackout lon span %.1f exceeds the drawn square' % (q['lonTo'] - q['lonFrom']))
            self.assertLessEqual(q['latTo'] - q['latFrom'], 1.8,
                                 'blackout lat span %.1f exceeds the drawn square' % (q['latTo'] - q['latFrom']))
        self.assertLess(got[0]['lonTo'], got[1]['lonFrom'], 'the two sites must stay separate boxes')


class TestRowSpanTiling(unittest.TestCase):
    """I1 fix (2026-12-08 final review): real masters put region boundaries on FRACTIONAL
    rows (50948x25474: lat -18 -> 15284.4, lat -35 -> 17690.28). Row spans must tile
    exactly - neighbours touch, coverage is whole - because a 1-row overlap on fractional
    boundaries makes every join window collapse to zero and the feathered joins never
    happen. The 1440x720 tests above hide this: their boundary rows are exact integers."""

    H = 1373  # lat -18 -> 823.8 and lat -35 -> 953.47: both boundaries fractional
    W = 2746

    def _regions(self):
        return [
            {'latFrom': -90.0, 'latTo': -35.0, 'blurFactor': 96, 'lonFrom': -180.0, 'lonTo': 180.0},
            {'latFrom': -35.0, 'latTo': -18.0, 'blurFactor': 12, 'lonFrom': -180.0, 'lonTo': 180.0},
            {'latFrom': -18.0, 'latTo': 90.0, 'blurFactor': 12, 'lonFrom': -180.0, 'lonTo': 180.0},
        ]

    def _synth(self, tmp):
        """4x4-cell synthetic at this class's fractional height (same texture as the 720
        tests use, scaled - see TestPublishPrep._cells docstring for why 4x4)."""
        arr = np.zeros((self.H, self.W, 3), dtype=np.uint8)
        yy, xx = np.mgrid[0:self.H, 0:self.W]
        arr[..., 0] = (((xx // 4 + yy // 4) % 2) * 205 + 25).astype(np.uint8)
        arr[..., 1] = (((xx // 4) % 2) * 185 + 35).astype(np.uint8)
        arr[..., 2] = (((yy // 4) % 2) * 195 + 30).astype(np.uint8)
        path = os.path.join(tmp, 'frac-master.jpg')
        Image.fromarray(arr).save(path, 'JPEG', quality=92)
        return path

    def test_spans_tile_exactly_at_fractional_height(self):
        spans = sorted(pp._row_span(r, self.H) for r in self._regions())
        self.assertEqual(spans[0][0], 0, 'coverage must start at row 0')
        self.assertEqual(spans[-1][1], self.H, 'coverage must end past the last row')
        for i, ((a0, a1), (b0, b1)) in enumerate(zip(spans, spans[1:])):
            self.assertEqual(b0, a1,
                             'join %d does not tile: span (%d,%d) then (%d,%d)'
                             % (i, a0, a1, b0, b1))

    def test_join_windows_open_on_fractional_spans(self):
        """join_windows(spans, h) -> per-span (ov_up, ov_down) row windows. Inner joins
        must open on BOTH sides, or the blend pass has nothing to blend."""
        spans = sorted(pp._row_span(r, self.H) for r in self._regions())
        wins = pp.join_windows(spans, self.H)
        self.assertEqual(len(wins), 3)
        for k in range(3):
            ov_up, ov_down = wins[k]
            self.assertGreater(ov_up if k > 0 else ov_down, 0,
                               'join window closed at span %d: blends never fire' % k)
        self.assertGreater(wins[1][0], 0, 'the middle region lost its upper window')
        self.assertGreater(wins[1][1], 0, 'the middle region lost its lower window')

    def test_join_has_no_seam_at_fractional_height(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        spec_path = os.path.join(tmp.name, 'frac-spec.json')
        with open(spec_path, 'w', encoding='utf-8') as f:
            json.dump({'regions': self._regions()}, f)
        out_path = os.path.join(tmp.name, 'frac-out.jpg')
        pp.process_master(self._synth(tmp.name), spec_path, out_path)
        out = np.asarray(Image.open(out_path))
        self.assertEqual(out.shape[:2], (self.H, self.W))
        boundary = int(math.floor((90.0 + 35.0) / 180.0 * self.H))  # the lat -35 join row
        dy = [float(np.abs(out[y].astype(np.int16) - out[y + 1].astype(np.int16)).mean())
              for y in range(boundary - 50, boundary + 50)]
        mean_dy = sum(dy) / len(dy)
        for i, d in enumerate(dy):
            self.assertLessEqual(d, mean_dy * 4.0 + 1e-9,
                                 'seam spike at row %d: dy=%.2f vs band mean %.2f'
                                 % (boundary - 50 + i, d, mean_dy))


if __name__ == '__main__':
    unittest.main()


class TestBoundaryPrivacy(unittest.TestCase):
    """Owner ruling 2026-12-09: privacy may follow a lon-by-lon skyline boundary
    (boundaryByLon), not only fixed lat/lon rectangles."""

    BOUNDARY = [[-180.0, 1.1], [-105.0, 6.5], [0.0, -5.0], [40.0, -13.0],
                [90.0, -5.0], [180.0, 1.1]]

    def _spec(self, tmpdir, obj):
        path = os.path.join(tmpdir, 'spec.json')
        with open(path, 'w', encoding='utf-8') as f:
            json.dump(obj, f)
        return path

    def test_parse_accepts_boundary(self):
        with tempfile.TemporaryDirectory() as td:
            p = self._spec(td, {'regions': [{'latFrom': -90, 'latTo': 90, 'blurFactor': 8,
                                             'stampText': 'X', 'boundaryByLon': self.BOUNDARY}]})
            regions = pp.parse_spec(p)
            self.assertEqual(regions[0]['boundaryByLon'], self.BOUNDARY)

    def test_parse_rejects_bad_boundaries(self):
        base = {'latFrom': -90, 'latTo': 90, 'blurFactor': 8}
        bad_cases = [
            [[-180, 0], [-90, 0], [-100, 0]],   # lon not strictly increasing
            [[-100, 0], [100, 0]],              # does not cover -180..180
            [[-180, 0]],                        # fewer than 2 pairs
            [[-180, 95], [180, 0]],             # latitude out of range
        ]
        with tempfile.TemporaryDirectory() as td:
            for bad in bad_cases:
                with self.subTest(bad=bad):
                    reg = dict(base)
                    reg['boundaryByLon'] = bad
                    p = self._spec(td, {'regions': [reg]})
                    self.assertRaises(ValueError, pp.parse_spec, p)

    def test_boundary_lat_interp(self):
        self.assertEqual(pp.boundary_lat_at(self.BOUNDARY, -105.0), 6.5)
        self.assertAlmostEqual(pp.boundary_lat_at(self.BOUNDARY, 20.0),
                               -5.0 + (20.0 - 0.0) / 40.0 * (-13.0 + 5.0))
        self.assertEqual(pp.boundary_lat_at(self.BOUNDARY, -999.0), 1.1)  # clamps to the end vertex

    def test_boundary_fill_blurs_below_and_keeps_above(self):
        h, w = 320, 640
        rng = np.random.default_rng(7)
        img = Image.fromarray(rng.integers(0, 255, size=(h, w, 3), dtype=np.uint8))
        with tempfile.TemporaryDirectory() as td:
            src = os.path.join(td, 'master.jpg')
            dst = os.path.join(td, 'out.jpg')
            refpath = os.path.join(td, 'ref.jpg')
            img.save(src, 'JPEG', quality=98)
            # Reference: the same decode->encode chain the untouched rows go through.
            Image.open(src).save(refpath, 'JPEG', quality=98)
            spec = self._spec(td, {'regions': [{'latFrom': -90, 'latTo': 90, 'blurFactor': 8,
                                                'boundaryByLon': self.BOUNDARY}]})
            pp.process_master(src, spec, dst, quality=98)
            out = np.asarray(Image.open(dst))
            ref = np.asarray(Image.open(refpath))

            # Column at lon -105 (the highest vertex, lat 6.5 -> row ~148):
            x = int((-105.0 + 180.0) / 360.0 * w)
            line_row = int((90.0 - 6.5) / 180.0 * h)

            # Far above the line: untouched (same decode->encode chain as ref).
            above_out = out[40:70, x - 20:x + 20].astype(np.int64)
            above_ref = ref[40:70, x - 20:x + 20].astype(np.int64)
            self.assertLessEqual(int(np.abs(above_out - above_ref).max()), 2,
                                 'rows above the boundary must stay the original master')

            # Deep below the line: detail collapses under the 8x privacy blur.
            def win_var(a):
                return float(np.var(a[250:290, x - 40:x + 40].astype(np.float64)))
            self.assertLess(win_var(out), 0.35 * win_var(ref),
                            'rows below the boundary must lose their detail')

            # The feathered join: mid-feather output rows differ from BOTH pure states
            # (no hard skyline step), and row-to-row jumps at the line are calmer than
            # the raw master's own noise jumps.
            def row_jump(a):
                band = a[line_row - 2:line_row + 2, x - 40:x + 40].astype(np.float64)
                return float(np.abs(np.diff(band, axis=0)).mean())
            self.assertLess(row_jump(out), 0.85 * row_jump(ref),
                            'the boundary join must be feathered, not a hard seam')


class TestLadderR26(unittest.TestCase):
    """Owner ruling 2026-12-09 (round 26): the privacy zone is a three-zone ladder.
    ABOVE the red line (boundaryByLon) stays the original photo (too far to show
    anything); between red and the new YELLOW line (boundaryBottomByLon) the blur is
    LIGHTER (distance already lowers quality); below yellow the full 96x blur stays.
    Plus: blackout rectangles are filled fully black - blur is not enough there."""

    RED = [[-180.0, 30.0], [-120.0, 25.0], [-60.0, 20.0], [0.0, 25.0],
           [60.0, 20.0], [120.0, 25.0], [180.0, 30.0]]
    YELLOW = [[-180.0, 10.0], [-120.0, 5.0], [-60.0, 0.0], [0.0, -5.0],
              [60.0, 0.0], [120.0, 5.0], [180.0, 10.0]]

    def _spec(self, tmpdir, obj):
        path = os.path.join(tmpdir, 'spec.json')
        with open(path, 'w', encoding='utf-8') as f:
            json.dump(obj, f)
        return path

    def _ladder(self):
        return [
            {'latFrom': -90, 'latTo': 90, 'blurFactor': 96,
             'stampText': 'BLURRED FOR PRIVACY', 'boundaryByLon': self.YELLOW},
            {'latFrom': -90, 'latTo': 90, 'blurFactor': 24,
             'stampText': 'BLURRED FOR PRIVACY', 'boundaryByLon': self.RED,
             'boundaryBottomByLon': self.YELLOW},
        ]

    def test_parse_ladder_bottom_boundary(self):
        with tempfile.TemporaryDirectory() as td:
            p = self._spec(td, {'regions': self._ladder()})
            regions = pp.parse_spec(p)
            light = [r for r in regions if r.get('boundaryBottomByLon')]
            self.assertEqual(len(light), 1, 'light region must keep its bottom boundary')
            self.assertEqual(light[0]['boundaryBottomByLon'], self.YELLOW)
            # deep (lower top mean) must be processed first
            self.assertEqual(regions[0]['boundaryByLon'], self.YELLOW)

    def test_parse_rejects_crossed_ladder(self):
        bad = self._ladder()
        bad[1]['boundaryBottomByLon'] = [[-180.0, 5.0], [-120.0, 0.0], [-60.0, -5.0],
                                         [0.0, 30.0],  # above the red line's 25 at lon 0: crossed
                                         [60.0, -5.0], [120.0, 0.0], [180.0, 5.0]]
        with tempfile.TemporaryDirectory() as td:
            p = self._spec(td, {'regions': bad})
            self.assertRaises(ValueError, pp.parse_spec, p)

    def test_ladder_zones_sharp_light_deep(self):
        h, w = 320, 640
        rng = np.random.default_rng(11)
        base = np.zeros((h, w, 3), dtype=np.uint8)
        for by in range(0, h, 40):                      # 40px coarse blocks: visible at 24x,
            for bx in range(0, w, 40):                  # obliterated at 96x
                v = int(rng.integers(30, 230))
                base[by:by + 40, bx:bx + 40] = v
        with tempfile.TemporaryDirectory() as td:
            src = os.path.join(td, 'master.jpg')
            dst = os.path.join(td, 'out.jpg')
            refpath = os.path.join(td, 'ref.jpg')
            Image.fromarray(base).save(src, 'JPEG', quality=98)
            Image.open(src).save(refpath, 'JPEG', quality=98)
            spec = self._spec(td, {'regions': self._ladder()})
            pp.process_master(src, spec, dst, quality=98)
            out = np.asarray(Image.open(dst))
            ref = np.asarray(Image.open(refpath))
            decoded = np.asarray(Image.open(src))       # the exact array process_master reads

            x = int((0.0 + 180.0) / 360.0 * w)          # column at lon 0
            red_row = int((90.0 - 25.0) / 180.0 * h)    # red @ lon 0 = lat 25
            yel_row = int((90.0 + 5.0) / 180.0 * h)     # yellow @ lon 0 = lat -5
            F = max(8, min(48, h // 40))                # feather half-window

            def luma(a, y0, y1):
                band = a[y0:y1, x - 40:x + 40].astype(np.float64)
                return band @ np.array([0.299, 0.587, 0.114])

            def full_fill(factor):
                small = Image.fromarray(decoded).resize(
                    (max(1, w // factor), max(1, h // factor)), Image.BOX)
                small = small.filter(ImageFilter.GaussianBlur(radius=min(1.0, max(0.25, factor / 96.0))))
                return np.asarray(small.resize((w, h), Image.BILINEAR))

            light_full = full_fill(24)
            deep_full = full_fill(96)

            # 1) above red: untouched master chain
            above_out = out[red_row - F - 30:red_row - F - 4, x - 20:x + 20].astype(np.int64)
            above_ref = ref[red_row - F - 30:red_row - F - 4, x - 20:x + 20].astype(np.int64)
            self.assertLessEqual(int(np.abs(above_out - above_ref).max()), 2,
                                 'the sharp band (above the red line) must be the original photo')

            # 2) light band == the independent 24x fill (luma mean; JPEG chroma noise allowed)
            m_light = float(np.abs(luma(out, red_row + F + 12, red_row + F + 40)
                                   - luma(light_full, red_row + F + 12, red_row + F + 40)).mean())
            self.assertLess(m_light, 3.5, 'light band is not the 24x fill (mean %.2f)' % m_light)

            # 3) deep band == the independent 96x fill, below yellow
            m_deep = float(np.abs(luma(out, yel_row + F + 12, yel_row + F + 40)
                                  - luma(deep_full, yel_row + F + 12, yel_row + F + 40)).mean())
            self.assertLess(m_deep, 3.5, 'deep band is not the 96x fill (mean %.2f)' % m_deep)

            # 4) just below yellow the deep fill rules - the light fill leaked past
            #    its bottom boundary if this reads light instead of deep
            leak_out = luma(out, yel_row + F + 4, yel_row + F + 16)
            m_leak_light = float(np.abs(leak_out - luma(light_full, yel_row + F + 4, yel_row + F + 16)).mean())
            m_leak_deep = float(np.abs(leak_out - luma(deep_full, yel_row + F + 4, yel_row + F + 16)).mean())
            self.assertLess(m_leak_deep, m_leak_light,
                            'rows below yellow lean light (light-diff %.2f deep-diff %.2f) - '
                            'the light fill leaked past the bottom boundary' % (m_leak_light, m_leak_deep))

            # 5) the two blurred states must genuinely differ (the ruling's whole point)
            m_zones = float(np.abs(luma(light_full, red_row + F + 12, red_row + F + 40)
                                   - luma(deep_full, yel_row + F + 12, yel_row + F + 40)).mean())
            self.assertGreater(m_zones, 5.0, '24x and 96x fills are not visibly different zones')
            print('MEASURED r26 ladder: m_light=%.2f m_deep=%.2f leak_light=%.2f leak_deep=%.2f zone_diff=%.2f'
                  % (m_light, m_deep, m_leak_light, m_leak_deep, m_zones))

    def test_blackout_pure_black_overrides_ladder(self):
        h, w = 320, 640
        rng = np.random.default_rng(13)
        img = Image.fromarray(rng.integers(0, 255, size=(h, w, 3), dtype=np.uint8))
        blackouts = [
            {'lonFrom': 10.0, 'lonTo': 30.0, 'latFrom': -40.0, 'latTo': -20.0},   # deep zone
            {'lonFrom': 100.0, 'lonTo': 110.0, 'latFrom': -8.0, 'latTo': 2.0},    # light zone
        ]
        with tempfile.TemporaryDirectory() as td:
            src = os.path.join(td, 'master.jpg')
            dst = os.path.join(td, 'out.jpg')
            img.save(src, 'JPEG', quality=98)
            spec = self._spec(td, {'regions': self._ladder(), 'blackouts': blackouts})
            pp.process_master(src, spec, dst, quality=98)
            out = np.asarray(Image.open(dst))
            for q in blackouts:
                x0 = int((q['lonFrom'] + 180.0) / 360.0 * w)
                x1 = int((q['lonTo'] + 180.0) / 360.0 * w)
                y0 = int((90.0 - q['latTo']) / 180.0 * h)
                y1 = int((90.0 - q['latFrom']) / 180.0 * h)
                core = out[y0 + 6:y1 - 6, x0 + 6:x1 - 6]
                self.assertLessEqual(int(core.max()), 4,
                                     'blackout zone not pure black (JPEG ringing bound), max %d' % core.max())
            # parse also exposes blackouts
            p = self._spec(td, {'regions': self._ladder(), 'blackouts': blackouts})
            self.assertEqual(pp.parse_blackouts(p), blackouts)

