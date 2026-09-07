import math
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', 'scripts'))

from pano_tiler import reproject as rp


class TestFaceDirs(unittest.TestCase):
    def test_front_center_is_minus_z(self):
        x, y, z = rp.FACE_DIRS['f'](0.0, 0.0)
        self.assertEqual((x, y), (0.0, 0.0))
        self.assertAlmostEqual(z, -0.5, places=9)

    def test_up_center_is_plus_y(self):
        x, y, z = rp.FACE_DIRS['u'](0.0, 0.0)
        self.assertEqual((x, z), (0.0, 0.0))
        self.assertAlmostEqual(y, 0.5, places=9)

    def test_left_right_back(self):
        self.assertAlmostEqual(rp.FACE_DIRS['l'](0, 0)[0], -0.5, places=9)
        self.assertAlmostEqual(rp.FACE_DIRS['r'](0, 0)[0], +0.5, places=9)
        self.assertAlmostEqual(rp.FACE_DIRS['b'](0, 0)[2], +0.5, places=9)

    def test_corner_magnitude(self):
        for f in 'fudlrb':
            x, y, z = rp.FACE_DIRS[f](+0.5, -0.5)   # bottom-right corner of any face
            self.assertAlmostEqual(math.sqrt(x*x + y*y + z*z), math.sqrt(3.0) / 2.0, places=9)


class TestDirToUv(unittest.TestCase):
    W = 4000
    H = 2000

    def test_front_center_maps_to_image_center(self):
        u, v = rp.dir_to_uv((0, 0, -1), self.W, self.H)
        self.assertAlmostEqual(u, self.W / 2.0, places=6)
        self.assertAlmostEqual(v, self.H / 2.0, places=6)

    def test_back_center_wraps_to_seam(self):
        u, v = rp.dir_to_uv((0, 0, +1), self.W, self.H)   # lon = pi -> u = W (seam wrap)
        self.assertTrue(u < 2 or abs(u - self.W) < 2)
        self.assertAlmostEqual(v, self.H / 2.0, places=6)

    def test_poles_clamp(self):
        u, vtop = rp.dir_to_uv((0, 1, 0), self.W, self.H)   # north pole
        self.assertLessEqual(vtop, 0.5)                      # clamps to image top row area
        u2, vbot = rp.dir_to_uv((0, -1, 0), self.W, self.H)
        self.assertGreaterEqual(vbot, self.H - 1.0)

    def test_quarter_turn_is_quarter_width(self):
        # yaw +90 deg from front: direction (sin90,0,-cos90)=(1,0,0)... use exact 45deg instead:
        a = math.radians(45)
        d = (math.sin(a), 0.0, -math.cos(a))     # lon = +45 deg -> u = W/2 + W*45/360
        u, v = rp.dir_to_uv(d, self.W, self.H)
        self.assertAlmostEqual(u, self.W / 2.0 + self.W * (45.0 / 360.0), places=6)


class TestCubicWeight(unittest.TestCase):
    def test_known_values(self):
        self.assertAlmostEqual(rp._cubic_w(0.0), 2.0 / 3.0, places=9)
        self.assertAlmostEqual(rp._cubic_w(1.0), 1.0 / 6.0, places=9)
        self.assertEqual(rp._cubic_w(2.5), 0.0)

    def test_support_and_evenness(self):
        self.assertGreater(rp._cubic_w(1.75), 0.0)          # still inside |t| < 2 support
        self.assertAlmostEqual(rp._cubic_w(-1.3), rp._cubic_w(1.3), places=9)   # even kernel

    def test_partition_of_unity(self):
        self.assertAlmostEqual(sum(rp._cubic_w(float(t)) for t in range(-2, 3)), 1.0, places=9)

    def test_array_support(self):
        import numpy as np
        w = rp._cubic_w(np.array([0.0, 0.5, -0.5, 1.5, 2.4]))
        self.assertEqual(w.shape, (5,))
        self.assertAlmostEqual(float(w[0]), 2.0 / 3.0, places=9)
        self.assertEqual(float(w[4]), 0.0)                  # |t| >= 2 -> zero weight


class TestDownsampleRatio(unittest.TestCase):
    def test_side_face_near_native(self):
        # S=4096 ~= W/pi for W=8000: front face is ~native density (stretch < 2x)
        self.assertLess(rp.downsample_ratio_for('f', S=4096, W=8000), 2.5)

    def test_up_face_pole_stretches(self):
        # pole rows sweep ALL longitudes -> ratio >> side faces at same size
        r_u = rp.downsample_ratio_for('u', S=4096, W=8000)
        r_f = rp.downsample_ratio_for('f', S=4096, W=8000)
        self.assertGreater(r_u, 3.0)
        self.assertGreater(r_u / r_f, 1.5)

    def test_coarser_face_is_higher_ratio(self):
        # ratio scales ~1/S: an 8x coarser face samples ~8x more source px per out px
        # (measured 4.972 vs 0.621 for S=512 vs S=4096 at W=8000)
        r_big = rp.downsample_ratio_for('f', S=4096, W=8000)
        r_small = rp.downsample_ratio_for('f', S=512, W=8000)
        self.assertAlmostEqual(r_small / r_big, 8.0, delta=0.5)


class TestFaceSourceWindow(unittest.TestCase):
    def test_front_window_is_center_band(self):
        x0, y0, x1, y1 = rp.face_source_window('f', S=4096, W=8000, H=4000)
        # front face spans yaw +-45deg -> u/W [0.375, 0.625]; lat +-45deg (edge centers) -> v/H [0.25, 0.75] (+margin)
        self.assertTrue(2995 <= x0 < 3010 and 4990 < x1 <= 5005)
        self.assertTrue(995 <= y0 < 1005 and 2995 < y1 <= 3005)

    def test_up_window_is_full_width_top_band(self):
        x0, y0, x1, y1 = rp.face_source_window('u', S=4096, W=8000, H=4000)
        self.assertEqual(x0, 0)                  # full width (pole wrap)
        self.assertEqual(y0, 0)
        self.assertLessEqual(y1 - y0, int(0.32 * 4000))   # ~0.304H + margin

    def test_down_window_is_full_width_bottom_band(self):
        x0, y0, x1, y1 = rp.face_source_window('d', S=4096, W=8000, H=4000)
        self.assertEqual(x0, 0)
        self.assertEqual(y1, 4000)
        self.assertGreaterEqual(4000 - y0, int(0.29 * 4000))


if __name__ == '__main__':
    unittest.main()
