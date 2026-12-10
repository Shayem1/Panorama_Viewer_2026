"""Cull-pass gates (round 29): deep cells keep tiles only down to the keep level.

Owner ruling 2026-12-10: "anything after the lowest quality tier is redundant for
blurred regions". A cell is DEEP when all four of its corners sit below the privacy
line at their own corner longitudes (same face-plane rays as stamp.cell_latlon,
corners at dx,dy in {0,1}). cull_tree deletes deep cells at levels > keepLevel,
never touches z<=keepLevel, never touches straddling or sharp cells, and never
touches the non-tile files; write_manifest then records exactly the kept tiles.

The tree grids follow the engine law: face size doubles per level, cells per side
n = 2^z (meta.levels has an extra z0 entry - cull matches entries by face SIZE, not
position; a planted bad grid makes cull refuse rather than guess).

Truth tables are hand-computed from the corner math. For the FLAT line at lat -30 on
the f face, the cell's HIGHEST corner is the top edge (dy=0) at the corner longitude
FARTHEST from face centre (larger |lx| lifts a negative-lat corner toward 0), so a
cell is deep exactly when that corner dips under the line: with s = row/n - 0.5 the
condition is lx_max^2 < 3*s^2 - 0.25 (needs s > 0.2887).
  n=16: row 13 (s=0.3125) -> |lx_max| < 0.2073 -> cols 5..10; row 14 (s=0.375) ->
  < 0.4146 -> cols 2..13; row 15 (s=0.4375) -> all 16 cols. (34 deep)
  n=32: row 26 -> cols 10..21; row 27 -> cols 6..25; row 28 -> cols 3..28;
  row 29 -> cols 1..30; rows 30,31 -> all 32. (152 deep)
  'u' face: lat is always >= +35 deg -> never deep.
  WAVY line [[-180,1.1],[0,-5],[180,1.1], n=32: cell (31,16) top corner lat ~-43 vs
  boundary -5..-4.88 -> deep; cell (17,16) top corner lat -3.57 > boundary -4.88
  -> straddling; cell (0,16) sharp.
"""
import hashlib
import json
import math
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', 'scripts'))

from pano_tiler import cull

FLAT = [[-180.0, -30.0], [180.0, -30.0]]
WAVY = [[-180.0, 1.1], [0.0, -5.0], [180.0, 1.1]]

LEVELS = {1: 2, 2: 4, 3: 8, 4: 16, 5: 32}  # z -> n = 2^z per face; faces f and u
FACES = ['f', 'u']
TILE_PX = 512

# planted deep cells (spec = FLAT, keepLevel 3); hand-computed in the docstring
PLANT_Z4 = (['tiles/z4/f13_%d.jpg' % c for c in range(5, 11)] +
            ['tiles/z4/f14_%d.jpg' % c for c in range(2, 14)] +
            ['tiles/z4/f15_%d.jpg' % c for c in range(0, 16)])
PLANT_Z5 = (['tiles/z5/f26_%d.jpg' % c for c in range(10, 22)] +
            ['tiles/z5/f27_%d.jpg' % c for c in range(6, 26)] +
            ['tiles/z5/f28_%d.jpg' % c for c in range(3, 29)] +
            ['tiles/z5/f29_%d.jpg' % c for c in range(1, 31)] +
            ['tiles/z5/f30_%d.jpg' % c for c in range(0, 32)] +
            ['tiles/z5/f31_%d.jpg' % c for c in range(0, 32)])
PLANTED = sorted(PLANT_Z4 + PLANT_Z5)


def _write_spec(td, boundary=None, band=False):
    path = os.path.join(td, 'spec.json')
    if band:
        regions = [{'latFrom': -90.0, 'latTo': -35.0, 'blurFactor': 96,
                    'stampText': 'BLURRED FOR PRIVACY'}]
    else:
        regions = [{'latFrom': -90.0, 'latTo': 90.0, 'blurFactor': 96,
                    'stampText': 'BLURRED FOR PRIVACY', 'boundaryByLon': boundary}]
    with open(path, 'w', encoding='utf-8') as f:
        json.dump({'regions': regions}, f)
    return path


def _build_tree(td):
    """Synthetic 2-face tree, z1..z5, engine-law grids (n = 2^z), unique bytes per tile."""
    base = os.path.join(td, 'pano')
    os.makedirs(base, exist_ok=True)
    meta = {'id': 'culltest', 'tilePx': TILE_PX,
            'levels': [{'size': LEVELS[z] * TILE_PX, 'tileCount': LEVELS[z]}
                       for z in sorted(LEVELS)],
            'faces': FACES}
    with open(os.path.join(base, 'pano.json'), 'w', encoding='utf-8') as f:
        json.dump(meta, f)
    n_total = 0
    for z, n in LEVELS.items():
        zdir = os.path.join(base, 'tiles', 'z%d' % z)
        os.makedirs(zdir)
        for face in FACES:
            for row in range(n):
                for col in range(n):
                    body = ('%s-z%d-%d-%d' % (face, z, row, col)).encode('ascii')
                    with open(os.path.join(zdir, '%s%d_%d.jpg' % (face, row, col)), 'wb') as f:
                        f.write(body)
                    n_total += 1
    with open(os.path.join(base, 'preview.jpg'), 'wb') as f:
        f.write(b'preview')
    with open(os.path.join(base, 'index.html'), 'wb') as f:
        f.write(b'<html></html>')
    return base, n_total


class TestDeepCell(unittest.TestCase):
    def test_flat_line_truth_table(self):
        true = [('f', 13, 5, 16), ('f', 13, 10, 16), ('f', 15, 0, 16), ('f', 14, 2, 16),
                ('f', 26, 10, 32), ('f', 26, 21, 32), ('f', 29, 30, 32), ('f', 31, 0, 32)]
        false = [('f', 13, 4, 16), ('f', 14, 1, 16), ('f', 26, 22, 32), ('f', 25, 16, 32),
                 ('f', 27, 26, 32), ('f', 28, 29, 32), ('f', 0, 0, 32),
                 ('u', 0, 0, 32), ('u', 31, 16, 32)]
        for face, row, col, n in true:
            self.assertTrue(cull.deep_cell(face, row, col, n, FLAT),
                            'planted deep (%s%d_%d n%d) read False' % (face, row, col, n))
        for face, row, col, n in false:
            self.assertFalse(cull.deep_cell(face, row, col, n, FLAT),
                             'planted non-deep (%s%d_%d n%d) read True' % (face, row, col, n))

    def test_wavy_line_truth_table(self):
        self.assertTrue(cull.deep_cell('f', 31, 16, 32, WAVY))
        self.assertFalse(cull.deep_cell('f', 17, 16, 32, WAVY))
        self.assertFalse(cull.deep_cell('f', 0, 16, 32, WAVY))
        self.assertFalse(cull.deep_cell('u', 31, 16, 32, WAVY))


class TestCullTree(unittest.TestCase):
    def test_removes_exactly_planted_deep_cells_at_levels_above_keep(self):
        with tempfile.TemporaryDirectory() as td:
            base, n_total = _build_tree(td)
            spec = _write_spec(td, FLAT)
            result = cull.cull_tree(base, spec, 3)
            self.assertEqual(result['keepLevels'], 3)
            self.assertEqual(sorted(result['removed']), PLANTED,
                             'removed set != planted deep cells')
            self.assertEqual(len(PLANT_Z4), 34, 'z4 plant count drifted')
            self.assertEqual(len(PLANT_Z5), 152, 'z5 plant count drifted')
            self.assertEqual(len(PLANTED), 186)
            for rel in PLANTED:
                self.assertFalse(os.path.exists(os.path.join(base, rel)),
                                 'planted deep tile survived: %s' % rel)
            # everything else survives: z1..z3 fully, z4/z5 minus the planted list
            for z, n in LEVELS.items():
                for face in FACES:
                    for row in range(n):
                        for col in range(n):
                            rel = 'tiles/z%d/%s%d_%d.jpg' % (z, face, row, col)
                            exists = os.path.exists(os.path.join(base, rel))
                            if z <= 3 or rel not in PLANTED:
                                self.assertTrue(exists, 'kept tile was deleted: %s' % rel)
            self.assertEqual(n_total - len(PLANTED),
                             sum(len(os.listdir(os.path.join(base, 'tiles', 'z%d' % z)))
                                 for z in LEVELS))
            # non-tile files untouched
            for name in ('preview.jpg', 'index.html'):
                self.assertTrue(os.path.exists(os.path.join(base, name)))
            # pano.json carries the cull block
            meta = json.load(open(os.path.join(base, 'pano.json'), encoding='utf-8'))
            self.assertEqual(meta['cull']['keepLevels'], 3)
            self.assertEqual(meta['cull']['boundaryByLon'], FLAT)

    def test_band_only_spec_skips_cull(self):
        """Ruling (round 29): a spec of plain lat/lon bands has no line to judge cells
        against - the pass is inert (no removals, no cull block), matching the old CLI
        behaviour those specs had before cull existed."""
        with tempfile.TemporaryDirectory() as td:
            base, n_total = _build_tree(td)
            path = _write_spec(td, band=True)
            result = cull.cull_tree(base, path, 3)
            self.assertEqual(result['removed'], [])
            self.assertIsNone(result['keepLevels'])
            meta = json.load(open(os.path.join(base, 'pano.json'), encoding='utf-8'))
            self.assertNotIn('cull', meta)
            self.assertEqual(n_total,
                             sum(len(os.listdir(os.path.join(base, 'tiles', 'z%d' % z)))
                                 for z in LEVELS))

    def test_bad_grid_refuses_instead_of_guessing(self):
        """Mutation tooth: if the tree's grids stop following the engine law (meta has no
        face-size match for a level), cull refuses loudly instead of deleting a wrong
        coordinate mapping - the exact mistake the off-by-one z0 entry would cause."""
        with tempfile.TemporaryDirectory() as td:
            base, _ = _build_tree(td)
            meta_path = os.path.join(base, 'pano.json')
            meta = json.load(open(meta_path, encoding='utf-8'))
            meta['levels'][4]['size'] = 12345  # z5 face size sabotaged
            json.dump(meta, open(meta_path, 'w', encoding='utf-8'))
            spec = _write_spec(td, FLAT)
            self.assertRaises(ValueError, cull.cull_tree, base, spec, 3)


class TestManifest(unittest.TestCase):
    def test_manifest_records_exactly_the_kept_tiles(self):
        with tempfile.TemporaryDirectory() as td:
            base, _ = _build_tree(td)
            spec = _write_spec(td, FLAT)
            cull.cull_tree(base, spec, 3)
            out = os.path.join(td, 'manifest.json')
            cull.write_manifest(base, spec, 3, out)
            man = json.load(open(out, encoding='utf-8'))
            self.assertEqual(man['id'], 'culltest')
            self.assertEqual(man['keepLevels'], 3)
            keys = [o['key'] for o in man['objects']]
            self.assertEqual(keys, sorted(keys), 'objects must be sorted by key')
            self.assertEqual(len(keys), len(set(keys)), 'duplicate keys')
            disk = set()
            for z in LEVELS:
                zdir = os.path.join(base, 'tiles', 'z%d' % z)
                for fname in os.listdir(zdir):
                    disk.add('culltest/tiles/z%d/%s' % (z, fname))
            self.assertEqual(set(keys), disk, 'manifest key set != kept tile set')
            for o in man['objects']:
                rel = o['key'].split('culltest/')[1]
                raw = open(os.path.join(base, rel), 'rb').read()
                self.assertEqual(o['bytes'], len(raw), 'byte count mismatch %s' % o['key'])
                self.assertEqual(o['sha256'], hashlib.sha256(raw).hexdigest(),
                                 'sha mismatch %s' % o['key'])
            self.assertTrue(all(k.startswith('culltest/tiles/') for k in keys),
                            'manifest carries keys outside tiles/')
            self.assertEqual(man['levels'],
                             [{'z': z, 'tileCount': len(os.listdir(
                                 os.path.join(base, 'tiles', 'z%d' % z)))}
                              for z in sorted(LEVELS)])


class TestCliManifestWiring(unittest.TestCase):
    """Round 30 (2026-12-10): the site's R2 sync is manifest-driven, so tile_pano must
    write the manifest on EVERY run - cull or no-cull - and report the cull state honestly
    (keepLevels null when the tree ships whole). With --no-cull the old wiring wrote no
    manifest at all: the site sync would silently starve. (The ancestor-serving incident
    retired culling for the shipped site; the full tree must still reach the bucket.)"""

    REPO = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))

    def _cli(self, tmp, extra):
        from tests.test_stamp import _dark_master
        import tile_pano
        master = os.path.join(tmp, 'm.jpg')
        _dark_master(master)
        spec = os.path.join(tmp, 'spec.json')
        with open(spec, 'w', encoding='utf-8') as f:
            json.dump({'regions': [{
                'latFrom': -90.0, 'latTo': 90.0, 'blurFactor': 96,
                'stampText': 'BLURRED FOR PRIVACY',
                'boundaryByLon': [[-180.0, -30.0], [180.0, -30.0]],
            }]}, f)
        out = os.path.join(tmp, 'out')
        tile_pano.main([master, '--id', 'manifestcli', '--out', out, '--engine', 'python',
                        '--spec', spec] + extra)
        return out

    def _disk_tile_keys(self, out):
        base = os.path.join(out, 'manifestcli')
        keys = set()
        for dirpath, _dd, files in os.walk(os.path.join(base, 'tiles')):
            for f in files:
                zdir = os.path.basename(dirpath)
                keys.add('manifestcli/tiles/%s/%s' % (zdir, f))
        return base, keys

    def test_no_cull_run_writes_manifest_covering_the_whole_tree(self):
        man_path = os.path.join(self.REPO, 'manifests', 'manifestcli.json')
        try:
            with tempfile.TemporaryDirectory() as tmp:
                out = self._cli(tmp, ['--no-cull'])
                base, disk = self._disk_tile_keys(out)
                self.assertTrue(os.path.exists(man_path),
                                '--no-cull run wrote NO manifest - the site sync starves')
                man = json.load(open(man_path, encoding='utf-8'))
                self.assertIsNone(man['keepLevels'],
                                  'unculled manifest must honestly carry keepLevels null')
                self.assertEqual(sorted(o['key'] for o in man['objects']), sorted(disk),
                                 'manifest key set != full tile tree on disk')
                meta = json.load(open(os.path.join(base, 'pano.json'), encoding='utf-8'))
                self.assertNotIn('cull', meta, '--no-cull run wrote a cull block into pano.json')
        finally:
            if os.path.exists(man_path):
                os.remove(man_path)

    def test_boundary_run_manifest_reports_the_cull(self):
        man_path = os.path.join(self.REPO, 'manifests', 'manifestcli.json')
        try:
            with tempfile.TemporaryDirectory() as tmp:
                out = self._cli(tmp, [])  # default: cull on, keep 3
                _base, disk = self._disk_tile_keys(out)
                self.assertTrue(os.path.exists(man_path), 'cull run wrote no manifest')
                man = json.load(open(man_path, encoding='utf-8'))
                self.assertEqual(man['keepLevels'], 3)
                self.assertEqual(sorted(o['key'] for o in man['objects']), sorted(disk),
                                 'manifest key set != culled tile tree on disk')
        finally:
            if os.path.exists(man_path):
                os.remove(man_path)


if __name__ == '__main__':
    unittest.main()
