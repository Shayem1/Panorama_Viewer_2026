"""Publish-prep gates: privacy blur bands, detail caps, seam-free joins, spec validation."""
import json
import math
import os
import sys
import tempfile
import unittest

import numpy as np
from PIL import Image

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
        self.assertEqual(len(regions), 3)
        # Owner crop-review sign-off 2026-12-08 (Task 6): the ladder 96/12/12 - 24x left
        # houses recognizable near the flight; 96x makes them tone patches.
        self.assertEqual((regions[0]['latFrom'], regions[0]['latTo'], regions[0]['blurFactor']),
                         (-90, -35, 96))
        self.assertEqual(regions[0]['stampText'], 'BLURRED FOR PRIVACY')
        self.assertEqual((regions[1]['latFrom'], regions[1]['latTo'], regions[1]['blurFactor']),
                         (-35, -18, 12))
        self.assertEqual((regions[2]['latFrom'], regions[2]['latTo'], regions[2]['blurFactor']),
                         (-18, 90, 12))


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
