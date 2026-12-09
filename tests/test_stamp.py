"""Stamp gates: cell->lat/lon mapping, per-zone stamp text, stamps reaching tiles+preview, area budget, CLI wiring."""
import json
import os
import shutil
import sys
import tempfile
import unittest

import numpy as np
from PIL import Image

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', 'scripts'))

import publish_prep as pp
import tile_pano
from pano_tiler import engine, stamp

PRIVACY_TEXT = 'BLURRED FOR PRIVACY'
DEFAULT_TEXT = 'SKYWORKSDOMAIN'

# Regions used by the stamp tests: boundary at lat -10 so an f-face z1 cell
# (centre lat -26.6, top edge lat 0) straddles it with its centre below.
STAMP_REGIONS = [
    {'latFrom': -90, 'latTo': -10, 'blurFactor': 24, 'stampText': PRIVACY_TEXT,
     'lonFrom': -180.0, 'lonTo': 180.0},
    {'latFrom': -10, 'latTo': 90, 'blurFactor': 6, 'stampText': None,
     'lonFrom': -180.0, 'lonTo': 180.0},
]


def _dark_master(path, w=1800, h=900):
    """Dark 4x4 colour cells: no pixel near 200, so stamp ink is unambiguous."""
    yy, xx = np.mgrid[0:h, 0:w]
    arr = np.zeros((h, w, 3), dtype=np.uint8)
    arr[..., 0] = (((xx // 4 + yy // 4) % 2) * 45 + 20).astype(np.uint8)
    arr[..., 1] = (((xx // 4) % 2) * 50 + 25).astype(np.uint8)
    arr[..., 2] = (((yy // 4) % 2) * 40 + 30).astype(np.uint8)
    Image.fromarray(arr).save(path, 'JPEG', quality=92)


def _bright_in_box(arr, box_w=210, box_h=30, inset=8):
    """Pixels > 200 in the bottom-right stamp box (minus the inset margin)."""
    h, w = arr.shape[0], arr.shape[1]
    box = arr[h - inset - box_h:h - inset, w - inset - box_w:w - inset]
    lum = box.astype(np.int16) @ np.array([0.299, 0.587, 0.114])
    return int((lum > 200).sum())


class TestCellLatlon(unittest.TestCase):
    def test_down_face_centres_are_deep_south(self):
        lat, lon = stamp.cell_latlon('d', 8, 8, 8192, 512)  # nadir-adjacent cell of an n=16 grid
        self.assertLess(lat, -80.0, 'd-face centre cell lat %.1f should be deep south' % lat)
        self.assertTrue(-180.0 <= lon <= 180.0)

    def test_up_face_centres_are_deep_north(self):
        lat, lon = stamp.cell_latlon('u', 8, 8, 8192, 512)
        self.assertGreater(lat, 80.0)

    def test_side_face_centre_rows_are_near_equator(self):
        for face in ('f', 'b', 'l', 'r'):
            for row in (7, 8):  # n=16: the two rows straddling the face centre
                lat, _ = stamp.cell_latlon(face, row, 8, 8192, 512)
                self.assertLess(abs(lat), 5.0,
                                '%s face centre row lat %.1f should hug the equator' % (face, lat))

    def test_matches_reproject_convention(self):
        # Mirror reproject.dir_to_uv's lon = atan2(x, -z): the r-face centre points to lon +90.
        lat, lon = stamp.cell_latlon('r', 8, 8, 8192, 512)
        self.assertGreater(lon, 80.0, 'r-face centre lon %.1f should sit near +90' % lon)


class TestStampTextSelection(unittest.TestCase):
    def test_boundary_cell_takes_one_text_by_centre(self):
        # f-face z1 (face 1024, n=2): row 1 centre lat ~-26.6 (below the -10 boundary),
        # row 0 centre lat ~+26.6 (above). The boundary-straddling cell gets the privacy
        # text; its neighbour the default. Exactly one text per tile, never two.
        below = stamp.stamp_text_for_cell(STAMP_REGIONS, 'f', 1, 0, 1024, 512)
        above = stamp.stamp_text_for_cell(STAMP_REGIONS, 'f', 0, 0, 1024, 512)
        self.assertEqual(below, PRIVACY_TEXT)
        self.assertEqual(above, DEFAULT_TEXT)

    def test_region_without_stamp_text_falls_back_to_default(self):
        self.assertEqual(stamp.stamp_text_for_cell(STAMP_REGIONS, 'f', 0, 1, 1024, 512), DEFAULT_TEXT)


class TestStampReachesTiles(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.out_dir = os.path.join(self._tmp.name, 'out')
        master = os.path.join(self._tmp.name, 'synthetic.jpg')
        _dark_master(master)
        self.meta = engine.write_pano(master, self.out_dir, 'synthetic')
        self.base = os.path.join(self.out_dir, 'synthetic')
        self.pre_dir = os.path.join(self._tmp.name, 'pre')
        shutil.copytree(os.path.join(self.base, 'tiles'), self.pre_dir)

    def test_stamp_count_equals_tiles_plus_preview_bands(self):
        n = stamp.stamp_tiles(self.base, STAMP_REGIONS, self.meta['faces'])
        n_tiles = sum(lv['tileCount'] ** 2 for lv in self.meta['levels'][1:]) * 6
        self.assertEqual(n, n_tiles + 6)
        walked = 0
        for _d, _f, fs in os.walk(os.path.join(self.base, 'tiles')):
            walked += len(fs)
        self.assertEqual(walked, n_tiles)

    def test_privacy_zone_tile_gains_the_label_ink(self):
        stamp.stamp_tiles(self.base, STAMP_REGIONS, self.meta['faces'])
        # d-face z1 exists (n=2, faces fudlrb); centre-ish d-tiles are deep south.
        tile = os.path.join(self.base, 'tiles', 'z1', 'd0_0.jpg')
        pre = os.path.join(self.pre_dir, 'z1', 'd0_0.jpg')
        after = _bright_in_box(np.asarray(Image.open(tile)))
        before = _bright_in_box(np.asarray(Image.open(pre)))
        self.assertLessEqual(before, 10, 'unstamped dark tile already had stamp-box ink')
        self.assertGreaterEqual(after, 60, 'privacy label ink missing from d-face tile')

    def test_default_zone_tile_gains_the_mark_ink(self):
        stamp.stamp_tiles(self.base, STAMP_REGIONS, self.meta['faces'])
        # f-face z1 row 0 col 1: centre lat ~+26.6 -> default text.
        tile = os.path.join(self.base, 'tiles', 'z1', 'f0_1.jpg')
        pre = os.path.join(self.pre_dir, 'z1', 'f0_1.jpg')
        after = _bright_in_box(np.asarray(Image.open(tile)))
        before = _bright_in_box(np.asarray(Image.open(pre)))
        self.assertLessEqual(before, 10)
        self.assertGreaterEqual(after, 60)

    def test_preview_bands_are_stamped(self):
        stamp.stamp_tiles(self.base, STAMP_REGIONS, self.meta['faces'])
        prev = np.asarray(Image.open(os.path.join(self.base, 'preview.jpg')))
        # Band order from pano.json (previewFaceOrder, default bdflru): 'd' band is deep
        # south -> label ink must appear in that band's stamp box. Preview is T wide, 6T tall.
        order = self.meta.get('previewFaceOrder', 'bdflru')
        band = order.index('d')
        T = prev.shape[0] // 6
        box = prev[band * T:T * (band + 1)]
        self.assertGreaterEqual(_bright_in_box(box), 60, 'preview d-band lost its label')

    def test_no_new_files_appear(self):
        before = sorted(os.path.relpath(os.path.join(d, f), self.base)
                        for d, _dd, fs in os.walk(self.base) for f in fs)
        stamp.stamp_tiles(self.base, STAMP_REGIONS, self.meta['faces'])
        after = sorted(os.path.relpath(os.path.join(d, f), self.base)
                       for d, _dd, fs in os.walk(self.base) for f in fs)
        self.assertEqual(before, after)


class TestStampAreaBudget(unittest.TestCase):
    def test_stamp_box_under_15_percent_of_tile(self):
        for text in (DEFAULT_TEXT, PRIVACY_TEXT):
            lay = stamp.stamp_layout(text, 512)
            self.assertLessEqual(lay['w'] * lay['h'], int(0.015 * 512 * 512),
                                 '%s stamp box %dx%d over 1.5%% budget' % (text, lay['w'], lay['h']))
            self.assertGreaterEqual(lay['h'], 12, 'stamp must stay readable at full zoom')


class TestCliWiring(unittest.TestCase):
    def test_watermark_flag_stamps_and_requires_spec(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        master = os.path.join(tmp.name, 'm.jpg')
        _dark_master(master)
        spec = os.path.join(tmp.name, 'spec.json')
        with open(spec, 'w', encoding='utf-8') as f:
            json.dump({'regions': [{'latFrom': -90, 'latTo': 90, 'blurFactor': 3}]}, f)
        out = os.path.join(tmp.name, 'out')
        tile_pano.main([master, '--id', 'cli', '--out', out, '--engine', 'python', '--watermark', '--spec', spec])
        tile = np.asarray(Image.open(os.path.join(out, 'cli', 'tiles', 'z1', 'f0_0.jpg')))
        self.assertGreaterEqual(_bright_in_box(tile), 60, '--watermark run left tiles unstamped')

    def test_no_flag_means_no_stamp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        master = os.path.join(tmp.name, 'm.jpg')
        _dark_master(master)
        out = os.path.join(tmp.name, 'out')
        tile_pano.main([master, '--id', 'cli', '--out', out, '--engine', 'python'])
        tile = np.asarray(Image.open(os.path.join(out, 'cli', 'tiles', 'z1', 'f0_0.jpg')))
        self.assertLessEqual(_bright_in_box(tile), 10, 'tiles stamped without --watermark')

    def test_watermark_without_spec_exits_2(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        master = os.path.join(tmp.name, 'm.jpg')
        _dark_master(master)
        with self.assertRaises(SystemExit) as cm:
            tile_pano.main([master, '--id', 'cli', '--out', os.path.join(tmp.name, 'o'), '--watermark'])
        self.assertEqual(cm.exception.code, 2)


class TestDrawStamp(unittest.TestCase):
    """I4 fix (2026-12-08 final review): the site pipeline stamps the portfolio strip -
    a standalone published rendition. stamp.py must expose the single-image draw publicly
    (the site tools import it; only stamp_tiles used it privately so far)."""

    @staticmethod
    def _stamp_ink(arr):
        """Near-white stamp ink pixels in the bottom-right box: the composite of INK
        (245 at 0.75 alpha) on a near-black base lands ~186-201 luma; >170 separates it
        from an unstamped dark image (luma < 25)."""
        h, w = arr.shape[0], arr.shape[1]
        box = arr[h - 8 - 30:h - 8, w - 8 - 210:w - 8]
        lum = box.astype(np.float64) @ np.array([0.299, 0.587, 0.114])
        return int((lum > 170).sum())

    def test_draw_stamp_returns_a_stamped_copy(self):
        img = Image.new('RGB', (512, 512), (10, 12, 14))
        out = stamp.draw_stamp(img, DEFAULT_TEXT, 512)
        self.assertEqual(out.size, (512, 512))
        self.assertGreater(self._stamp_ink(np.asarray(out)), 100,
                           'draw_stamp left the mark ink out')

    def test_draw_stamp_does_not_mutate_the_input(self):
        img = Image.new('RGB', (512, 512), (10, 12, 14))
        before = np.asarray(img).copy()
        stamp.draw_stamp(img, DEFAULT_TEXT, 512)
        self.assertTrue(np.array_equal(np.asarray(img), before),
                        'draw_stamp drew onto the caller image')


if __name__ == '__main__':
    unittest.main()


class TestBoundaryStamping(unittest.TestCase):
    """Owner ruling 2026-12-09: a boundaryByLon region labels every tile whose CENTRE
    falls below the skyline line - the same centre rule the lat/lon bands use, and the
    line math is publish_prep.boundary_lat_at (cross-file contract, proven here)."""

    SPEC = {'regions': [{'latFrom': -90, 'latTo': 90, 'blurFactor': 8,
                         'stampText': PRIVACY_TEXT,
                         'boundaryByLon': [[-180.0, 1.1], [0.0, -5.0], [180.0, 1.1]]}]}

    def test_centre_below_and_above_the_line(self):
        with tempfile.TemporaryDirectory() as td:
            p = os.path.join(td, 'spec.json')
            with open(p, 'w', encoding='utf-8') as f:
                json.dump(self.SPEC, f)
            regions = pp.parse_spec(p)

            def text_for(face, row, col):
                lat, lon = stamp.cell_latlon(face, row, col, 1024, 512)
                return stamp.stamp_text_for_cell(regions, face, row, col, 1024, 512), lat, lon

            # f-face row 1 col 1: centre lat ~ -23 lon ~ +26 -> below the line (-5-ish)
            t_below, lat_b, lon_b = text_for('f', 1, 1)
            self.assertEqual(t_below, PRIVACY_TEXT, 'centre below the line: lat=%.1f lon=%.1f' % (lat_b, lon_b))

            # f-face row 0 col 0: centre lat ~ +23 -> above the line -> default mark
            t_above, lat_a, lon_a = text_for('f', 0, 0)
            self.assertEqual(t_above, DEFAULT_TEXT, 'centre above the line: lat=%.1f lon=%.1f' % (lat_a, lon_a))

            # The two centres straddle the line consistently with publish_prep's own math:
            lat_line_b = pp.boundary_lat_at(regions[0]['boundaryByLon'], lon_b)
            self.assertLess(lat_b, lat_line_b)
            lat_line_a = pp.boundary_lat_at(regions[0]['boundaryByLon'], lon_a)
            self.assertGreater(lat_a, lat_line_a)


class TestLadderStampR26(unittest.TestCase):
    """Owner ruling 2026-12-09 (round 26): the red/yellow ladder labels both blurred
    bands (above red = original photo = default mark) and blackout zones carry NO
    stamp at all - a label would be a lie about pure black."""

    RED = [[-180.0, 30.0], [-120.0, 25.0], [-60.0, 20.0], [0.0, 25.0],
           [60.0, 20.0], [120.0, 25.0], [180.0, 30.0]]
    YELLOW = [[-180.0, 10.0], [-120.0, 5.0], [-60.0, 0.0], [0.0, -5.0],
              [60.0, 0.0], [120.0, 5.0], [180.0, 10.0]]
    BLACKOUTS = [{'lonFrom': 20.0, 'lonTo': 30.0, 'latFrom': -30.0, 'latTo': -20.0}]

    def _spec_obj(self):
        return {'regions': [
            {'latFrom': -90, 'latTo': 90, 'blurFactor': 96,
             'stampText': PRIVACY_TEXT, 'boundaryByLon': self.YELLOW},
            {'latFrom': -90, 'latTo': 90, 'blurFactor': 24,
             'stampText': PRIVACY_TEXT, 'boundaryByLon': self.RED,
             'boundaryBottomByLon': self.YELLOW},
        ], 'blackouts': self.BLACKOUTS}

    def test_ladder_and_blackout_cell_rule(self):
        """Scan an 8x8 f-face grid; every cell's stamp text must match the ruling:
        inside blackout -> no stamp; below yellow -> privacy; red..yellow -> privacy;
        above red -> default."""
        with tempfile.TemporaryDirectory() as td:
            p = os.path.join(td, 'spec.json')
            with open(p, 'w', encoding='utf-8') as f:
                json.dump(self._spec_obj(), f)
            regions = pp.parse_spec(p)
            blackouts = pp.parse_blackouts(p)
            n = 0
            for row in range(8):
                for col in range(8):
                    lat, lon = stamp.cell_latlon('f', row, col, 4096, 512)
                    got = stamp.stamp_text_for_cell(regions, 'f', row, col, 4096, 512,
                                                    blackouts=blackouts)
                    in_black = any(q['latFrom'] <= lat <= q['latTo'] and
                                   q['lonFrom'] <= lon <= q['lonTo'] for q in blackouts)
                    yel = pp.boundary_lat_at(self.YELLOW, lon)
                    red = pp.boundary_lat_at(self.RED, lon)
                    if in_black:
                        want = None
                    elif lat < yel or lat < red:
                        want = PRIVACY_TEXT
                    else:
                        want = DEFAULT_TEXT
                    self.assertEqual(got, want,
                                     'cell lat=%.1f lon=%.1f: want %r got %r' % (lat, lon, want, got))
                    n += 1
            self.assertEqual(n, 64)

    def test_stamp_tiles_skips_blackout_cells(self):
        """A tile whose centre sits in a blackout is left byte-identical (pure black
        survives); its neighbour gets the normal mark."""
        with tempfile.TemporaryDirectory() as td:
            p = os.path.join(td, 'spec.json')
            with open(p, 'w', encoding='utf-8') as f:
                json.dump(self._spec_obj(), f)
            regions = pp.parse_spec(p)
            blackouts = pp.parse_blackouts(p)

            base = os.path.join(td, 'pano')
            z1 = os.path.join(base, 'tiles', 'z1')
            os.makedirs(z1)
            with open(os.path.join(base, 'pano.json'), 'w', encoding='utf-8') as f:
                json.dump({'id': 'test', 'tilePx': 512,
                           'levels': [{'size': 512, 'tileCount': 1}, {'size': 1024, 'tileCount': 2}],
                           'faces': ['f', 'r', 'b', 'l', 'u', 'd']}, f)
            # f-face z1: 2x2 grid. (1,1) centre lat ~ -26.6 lon ~ +26.6 -> inside the
            # blackout. (0,0) centre lat ~ +26.6 lon ~ -26.6 -> above red -> default.
            blk_lat, blk_lon = stamp.cell_latlon('f', 1, 1, 1024, 512)
            self.assertTrue(any(q['latFrom'] <= blk_lat <= q['latTo'] and
                                q['lonFrom'] <= blk_lon <= q['lonTo'] for q in blackouts))
            _dark_master(os.path.join(z1, 'f1_1.jpg'), 512, 512)
            _dark_master(os.path.join(z1, 'f0_0.jpg'), 512, 512)
            before = {n: open(os.path.join(z1, n), 'rb').read() for n in ('f1_1.jpg', 'f0_0.jpg')}

            count = stamp.stamp_tiles(base, regions, blackouts=blackouts)
            self.assertEqual(count, 1, 'exactly the non-blackout tile may be stamped')
            self.assertEqual(open(os.path.join(z1, 'f1_1.jpg'), 'rb').read(), before['f1_1.jpg'],
                             'blackout tile was stamped - it must stay pure black')
            self.assertNotEqual(open(os.path.join(z1, 'f0_0.jpg'), 'rb').read(), before['f0_0.jpg'])
            after = np.asarray(Image.open(os.path.join(z1, 'f0_0.jpg')).convert('RGB'))
            self.assertGreater(_bright_in_box(after), 20, 'neighbour tile lost its ownership mark')


class TestStampboxBlackoutR27(unittest.TestCase):
    """Owner ruling 2026-12-09 (round 27): the drawn no-photo squares are small and exact,
    so they touch only the stamp corner of the tiles just above them. A mark painted over
    a no-photo zone would still misrepresent it - a tile whose STAMP BOX centre falls in a
    blackout rect is not stamped at all, even when the tile centre is ordinary ground."""

    SPEC = {'regions': [{'latFrom': -90, 'latTo': 90, 'blurFactor': 8,
                         'stampText': PRIVACY_TEXT, 'lonFrom': -180.0, 'lonTo': 180.0}],
            'blackouts': [{'lonFrom': 35.0, 'lonTo': 40.0, 'latFrom': -40.0, 'latTo': -35.0}]}

    def test_stampbox_latlon_geometry(self):
        # The stamp box sits low-right inside its tile: its centre sits lower in latitude
        # and further right in longitude than the tile centre (z5 f-face, lat ~ 0).
        lat_c, lon_c = stamp.cell_latlon('f', 16, 16, 16384, 512)
        lat_s, lon_s = stamp.stampbox_latlon('f', 16, 16, 16384, 512)
        self.assertLess(lat_s, lat_c)
        self.assertGreater(lon_s, lon_c)
        self.assertLess(lat_c - lat_s, 2.2, 'stamp box drifts too far from its tile centre')

    def test_stampbox_inside_blackout_is_skipped(self):
        with tempfile.TemporaryDirectory() as td:
            p = os.path.join(td, 'spec.json')
            with open(p, 'w', encoding='utf-8') as f:
                json.dump(self.SPEC, f)
            regions = pp.parse_spec(p)
            blackouts = pp.parse_blackouts(p)

            # z1 f-face cell (1,1): centre lat -26.6 lon +26.6 - ordinary privacy ground -
            # but its 210x30 stamp box centre lands at lat ~ -37 lon ~ +38: INSIDE the
            # blackout rect. The tile must not be stamped.
            slat, slon = stamp.stampbox_latlon('f', 1, 1, 1024, 512)
            self.assertTrue(any(q['latFrom'] <= slat <= q['latTo'] and
                                q['lonFrom'] <= slon <= q['lonTo'] for q in blackouts))
            clat, clon = stamp.cell_latlon('f', 1, 1, 1024, 512)
            self.assertFalse(any(q['latFrom'] <= clat <= q['latTo'] and
                                 q['lonFrom'] <= clon <= q['lonTo'] for q in blackouts))

            base = os.path.join(td, 'pano')
            z1 = os.path.join(base, 'tiles', 'z1')
            os.makedirs(z1)
            with open(os.path.join(base, 'pano.json'), 'w', encoding='utf-8') as f:
                json.dump({'id': 'test', 'tilePx': 512,
                           'levels': [{'size': 512, 'tileCount': 1}, {'size': 1024, 'tileCount': 2}],
                           'faces': ['f', 'r', 'b', 'l', 'u', 'd']}, f)
            names = ('f0_0.jpg', 'f0_1.jpg', 'f1_0.jpg', 'f1_1.jpg')
            for n in names:
                _dark_master(os.path.join(z1, n), 512, 512)
            before = {n: open(os.path.join(z1, n), 'rb').read() for n in names}

            count = stamp.stamp_tiles(base, regions, blackouts=blackouts)
            self.assertEqual(count, 3, 'only the tile whose stamp corner hits the blackout is skipped')
            self.assertEqual(open(os.path.join(z1, 'f1_1.jpg'), 'rb').read(), before['f1_1.jpg'],
                             'a mark was painted over the blackout stamp corner')
            for n in ('f0_0.jpg', 'f0_1.jpg', 'f1_0.jpg'):
                self.assertNotEqual(open(os.path.join(z1, n), 'rb').read(), before[n])
                after = np.asarray(Image.open(os.path.join(z1, n)).convert('RGB'))
                self.assertGreater(_bright_in_box(after), 20, 'normal tile lost its mark')

