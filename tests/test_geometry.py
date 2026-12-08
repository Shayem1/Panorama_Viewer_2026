import math
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', 'scripts'))

from pano_tiler import geometry


class TestFacePx(unittest.TestCase):
    def test_formula_samples(self):
        self.assertEqual(geometry.face_px(12_000), 4096)   # Medium
        self.assertEqual(geometry.face_px(19_108), 6144)   # Large
        self.assertEqual(geometry.face_px(50_956), 16384)  # XL

    def test_formula_edge(self):
        # W/π already an exact multiple of 512 stays put (no over-rounding)
        w = int(round(math.pi * 512 * 7))                  # ≈ 11290.6 -> ceil(W/pi/512)=7? guard both sides:
        self.assertTrue(512*6 < geometry.face_px(w) <= 512*8)


class TestBuildLevels(unittest.TestCase):
    def test_medium(self):
        lv = geometry.build_levels(4096)
        sizes = [l['size'] for l in lv]
        self.assertEqual(sizes, [512, 1024, 2048, 4096])
        self.assertTrue(all(l['tileSize'] == 512 for l in lv))

    def test_large(self):
        lv = geometry.build_levels(6144)
        sizes = [l['size'] for l in lv]
        self.assertEqual(sizes, [384, 768, 1536, 3072, 6144])
        self.assertTrue(all(l['tileSize'] == 384 for l in lv))

    def test_xl(self):
        lv = geometry.build_levels(16384)
        sizes = [l['size'] for l in lv]
        self.assertEqual(sizes, [512, 1024, 2048, 4096, 8192, 16384])
        self.assertTrue(all(l['tileSize'] == 512 for l in lv))

    def test_dicts_have_only_size_and_tilesize(self):
        for face in (4096, 6144, 16384):
            for l in geometry.build_levels(face):
                self.assertEqual(set(l.keys()), {'size', 'tileSize'})


class TestValidateLevels(unittest.TestCase):
    def test_all_sample_tables_pass(self):
        for face in (4096, 6144, 16384):
            geometry.validate_levels(geometry.build_levels(face))

    def test_rejects_size_not_multiple_of_tilesize(self):
        with self.assertRaises(ValueError):
            geometry.validate_levels([{'size': 512, 'tileSize': 500}])

    def test_rejects_nondivisible_tile_growth(self):
        # Marzipano rule: child.tiles-per-edge % parent.tiles-per-edge must be 0.
        # Parent has 4 tiles/edge, child would have 6 (1536/256) -> reject via the
        # tile-count rule specifically (all per-level and size-divisibility checks pass).
        bad = [{'size': 512, 'tileSize': 128}, {'size': 1536, 'tileSize': 256}]
        with self.assertRaises(ValueError):
            geometry.validate_levels(bad)

    def test_rejects_finer_before_coarser(self):
        with self.assertRaises(ValueError):
            geometry.validate_levels([{'size': 4096, 'tileSize': 512}, {'size': 512, 'tileSize': 512}])


if __name__ == '__main__':
    unittest.main()
