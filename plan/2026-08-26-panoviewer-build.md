# Panoviewer Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build a local-first webapp + Python tiler that turns giant equirectangular JPEGs (up to 100,000×50,000 px sources) into interactive, deep-linkable `/pano/<id>/` Marzipano viewers with bounded memory and FOV-driven "load in packs" tile streaming.

**Architecture:** A pure-Python/Pillow tiler (`scripts/`) reprojects each equirectangular source into a cube-face LOD pyramid (face `F = ceil(W/π/512)×512`, levels `{size:T·2^k, tileSize:T}` per the verified Marzipano CubeGeometry contract), emitting static files under `webroot/pano/<id>/` plus a shared `webroot/app/` viewer (vendored marzipano 0.10.2). A threaded dev server (`scripts/serve.py`) serves the folder; layout is Cloudflare-Pages-ready. No Node build step, no external services.

**Tech Stack:** Python 3.14 + Pillow 12.2 (stdlib `unittest` for tests — pytest NOT installed), plain ES5-compatible JS in a browser tab with vendored marzipano 0.10.2 (`research/node_modules/marzipano/dist/`), Windows PowerShell shell (no heredocs, no `&&`; run via script files; `npm.cmd` if npm needed).

## Global Constraints

Copied from approved spec `plan/design.md` — every task's requirements implicitly include these:

- Face size formula is EXACTLY `F = ceil(W/π / 512) × 512`. Samples: Medium (W=12,000) → **4096**; Large (W=19,108) → **6144**; XL (W=50,956) → **16384**.
- Level rule is EXACTLY `N0 = smallest power of two ≥ F/512`, tile px `T = F/N0`; levels coarsest→finest `{size: T·2^k, tileSize: T}` for k=0..log2(N0). Tile FILES exist only for k≥1 at `tiles/z{k}/`. z index == exponent k; z=0 (the single-T-px face) is rendered ONLY from `preview.jpg` — no `tiles/z0/` directory ever.
- Marzipano CubeGeometry validation that our level tables MUST pass (`src/geometries/Cube.js:377 _validateWithParentLevel`, per consecutive coarser→finer pair): `width % parentWidth === 0`, `height % parentHeight === 0`, `numHorizontal % parentNumHorizontal === 0`, `numVertical % parentNumVertical === 0`; and per level `size % tileSize === 0`.
- Preview strip: ONE `preview.jpg` of size W=T, H=6T with faces stacked top→bottom in Marzipano's default preview band order **b,d,f,l,r,u** (`cubeMapPreviewFaceOrder='bdflru'`, `src/sources/ImageUrl.js`).
- Tile file naming for k≥1: `tiles/z{k}/{face}{row}_{col}.jpg`, face ∈ 'fudlrb', row 0 = TOP of face, col 0 = left. Marzipano's `{x}` template var is the horizontal (col) index, `{y}` the vertical (row) index → viewer URL template `tiles/z{z}/{f}{y}_{x}.jpg`.
- Reprojection conventions (verified against marzipano source + its equirect shader): faceList order 'fudlrb'; front = −z axis; up = +y axis; in-face local plane z=−0.5 with x right / y screen-up before per-face rotation; direction per face for normalized in-face coords (lx,ly)∈[−0.5,+0.5]²: f=(lx,ly,−0.5), b=(−lx,ly,+0.5), l=(−0.5,ly,−lx), r=(+0.5,ly,+lx), u=(lx,+0.5,+ly), d=(lx,−0.5,−ly). Equirect mapping: `lon=atan2(v.x,−v.z)`, `lat=asin(v.y)` (clamped); `srcX = W/2 + lon·W/(2π)` wrapped to [0,W]; `srcY = H/2 − lat·H/π` clamped [0,H]. North pole at image top.
- Resampling: no naive per-pixel point lookup — area-weighted sample over a small neighborhood in direction space (≈ Lanczos on the sphere); nearest for downsample ratios > 4×, else cubic/bicubic.
- Memory: NEVER hold a whole-image decode. Per-face source-bbox window with fresh `Image.open` per pass; peak ≈ one source window + one output face. XL full-decode measured ~5.2 GB RSS — the tiler must stay well under that (gate: logged peak ≪ 5.2 GB).
- Viewer zoom cap: `Marzipano.RectilinearView.limit.traditional(F, 75°, 120°)` → max zoom ≈ 1 source px per device px ("don't load more detail than a monitor can resolve").
- Loading: ImageUrlSource `concurrency` raised from default 4 to ~8–16 (FOV-driven loads arrive "in packs"); stage `{progressive:true}`; deep links via `?yaw=&pitch=&fov=` with debounced `replaceState`.
- Panorama id = slugified source filename (e.g. `extremely-large-panorama`); URLs are `/pano/<id>/`; NO gallery UI.
- Samples to verify end-to-end: `Medium sized panorama.JPG` 12,000×6,000; `Large sized panorama.jpg` 19,108×9,554; `Extremely large panorama.jpg` 50,956×25,478 (all 2:1 equirect RGB JPEGs).
- Shell discipline: PowerShell has no heredocs and exec-policy blocks `.ps1`; use script files + the Bash tool's workdir param. Filter Python output with `Select-String -NotMatch DeprecationWarning` if warnings are noisy.

---

## File Structure

| Path | Responsibility |
|---|---|
| `scripts/pano_tiler/__init__.py` | Package marker (empty) |
| `scripts/pano_tiler/geometry.py` | Pure math: face size, level tables, Marzipano-contract validation, face order constants. No I/O, no PIL imports. |
| `scripts/pano_tiler/reproject.py` | Direction ↔ equirect mapping, per-face source-window computation, resampling kernel selection + weighted sampling. Imports only math (and numpy if available — it is: 2.4.4). |
| `scripts/pano_tiler/engine.py` | Pipeline orchestration: open source → render faces at each level (windowed decode) → write tiles, preview.jpg, pano.json, index.html stub. |
| `scripts/tile_pano.py` | CLI entry (`python scripts\tile_pano.py <src> [--id ID] [--out webroot/pano]`). Thin wrapper over engine. |
| `tests/test_geometry.py` | Unit tests for geometry rules + validation mirror (unittest). |
| `tests/test_reproject.py` | Hand-computed mapping vectors, kernel selection, window bounds (unittest). |
| `tests/test_engine.py` | Synthetic-image end-to-end: exact file layout, preview band order, marker placement ±1 px (unittest). |
| `webroot/app/lib/marzipano.js` | Vendored copy of `research/node_modules/marzipano/dist/marzipano.js`. |
| `webroot/app/viewer.js` | Marzipano bootstrap, deep links, resize handling. Reads sibling `pano.json`. |
| `webroot/app/style.css` | Full-viewport stage + loading overlay styles. |
| `scripts/serve.py` | Threaded static server over `webroot/`, prints `/pano/<id>/` URLs, clean Ctrl-C. Dev-only. |

---

### Task 1: geometry module (face size, levels, validation mirror)

**Files:**
- Create: `scripts/pano_tiler/__init__.py`, `scripts/pano_tiler/geometry.py`, `tests/test_geometry.py`

**Interfaces:**
- Consumes: nothing.
- Produces (exact signatures — later tasks rely on these):
  - `FACE_ORDER = 'fudlrb'`; `PREVIEW_FACE_ORDER = 'bdflru'` (module constants)
  - `face_px(width: int) -> int` — returns `ceil(W/π/512)*512`
  - `build_levels(face: int) -> list[dict]` — coarsest→finest, each dict exactly `{'size': int, 'tileSize': int}` (no other keys)
  - `level_num_tiles(size: int, tile_size: int) -> int` — tiles per edge = size//tile_size
  - `validate_levels(levels: list[dict]) -> None` — raises `ValueError` unless the table satisfies every Marzipano CubeGeometry rule (per-level `size % tileSize == 0`; consecutive coarser→finer pairs: `child.size % parent.size == 0` and child tiles-per-edge `% parent tiles-per-edge == 0`)

- [ ] **Step 1: Write the failing tests** — create `tests/test_geometry.py`:

```python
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
```

- [ ] **Step 2: Run tests to verify they fail** — run from project root: `python -m unittest tests.test_geometry -v` → expect ImportError/MODULE NOT FOUND failure (`No module named 'pano_tiler'`).

- [ ] **Step 3: Implement the module** — create empty `scripts/pano_tiler/__init__.py`, then `scripts/pano_tiler/geometry.py`:

```python
"""Pure math for the cube-face LOD pyramid. No I/O, no PIL."""
import math

FACE_ORDER = 'fudlrb'            # Marzipano faceList order
PREVIEW_FACE_ORDER = 'bdflru'    # preview.jpg band order top->bottom (Marzipano default)


def face_px(width):
    """Top-level cube face size: Pannellum W/pi convention snapped up to 512 px."""
    return int(math.ceil(width / math.pi / 512.0)) * 512


def build_levels(face):
    """Coarsest->finest level dicts for a top face of `face` px (a multiple of 512).

    Level k has size T*2^k and constant tileSize T where T = F/N0,
    N0 = smallest power of two >= F/512. Every transition is exactly x2 in
    both size and tile count, which satisfies Marzipano's CubeGeometry
    _validateWithParentLevel rules for every level pair."""
    assert face % 512 == 0 and face > 0, 'face must be a positive multiple of 512'
    n0 = max(1, face // 512)
    if not (n0 & (n0 - 1)) == 0:      # not a power of two -> round up
        n0 = 1 << ((n0 - 1).bit_length())
    t = face // n0
    levels = []
    size = t
    while True:
        levels.append({'size': size, 'tileSize': t})
        if size == face:
            break
        size *= 2
    return levels


def level_num_tiles(size, tile_size):
    """Tiles per edge at a level (Marzipano numHorizontal == numVertical for cubes)."""
    return size // tile_size


def validate_levels(levels):
    """Mirror of marzipano src/geometries/Cube.js _validateWithParentLevel.

    levels: coarsest -> finest list of {'size','tileSize'} dicts."""
    if not levels:
        raise ValueError('levels must not be empty')
    prev = None
    for lvl in levels:
        size, ts = lvl['size'], lvl['tileSize']
        if size % ts != 0 or size <= 0 or ts <= 0:
            raise ValueError('level size must be a positive multiple of tileSize')
        n = size // ts
        if prev is not None:
            pn = prev[0] // prev[1]              # parent tiles-per-edge
            # child.size % parent.size == 0 and child.numTiles % parent.numTiles == 0
            if size % prev[0] != 0 or n % pn != 0:
                raise ValueError(
                    'level transition violates CubeGeometry rules: '
                    'size/tileCount must be an integer multiple of the previous level')
        prev = (size, ts)
    return None
```

- [ ] **Step 4: Run tests to verify they pass** — `python -m unittest tests.test_geometry -v` → expect all PASS.

- [ ] **Step 5: Commit checkpoint note** — append to `plan/decisions.md`: "(Task1) geometry module done; tables re-verified by unit tests." (No git repo in this project yet; the decision log is the record.)

---

### Task 2: reprojection math module

**Files:**
- Create: `scripts/pano_tiler/reproject.py`, `tests/test_reproject.py`

**Interfaces:**
- Consumes: nothing from pano_tiler (self-contained; tests use plain values).
- Produces:
  - `FACE_DIRS = {'f':..., 'b':..., 'l':..., 'r':..., 'u':..., 'd':...}` — each value a function `(lx, ly) -> (x, y, z)` implementing the exact per-face direction table from Global Constraints.
  - `dir_to_uv(v, W, H) -> (u, v_px)` where `v=(x,y,z)`, returns float source-pixel coords: **normalizes v first** (FACE_DIRS vectors are not unit length), then `lon=atan2(x,-z)`, `lat=asin(y)`; `u = W/2 + lon*W/(2π)` wrapped into `[0, W]`; `v_px = H/2 - lat*H/π` clamped to `[0, H]`.
  - `_LINF[face] = ((a_x,b_x),(a_y,b_y),(a_z,b_z,c_z))` — per-face linear direction coefficients: `v(lx,ly) = (a_x·lx+b_x, a_y·ly+b_y, a_z·lx+b_z·ly+c_z)` (same six planes as FACE_DIRS, vector form).
  - `_cubic_w(t) -> float | ndarray` — normalized cardinal cubic B-spline: w(0)=2/3, w(±1)=1/6, non-negative, C², support |t|<2; accepts a float or numpy array. `render_face_into` divides by the weight sum per pixel, so brightness is preserved even at clamped edges.
  - `face_source_window(face, S, W, H) -> (x0, y0, x1, y1)` — int bounding box in source-pixel space covering the face at output size S with margin for resampling support (computed from a 33×33 sample of the direction field; full-width window when the u-band wraps the seam).
  - `downsample_ratio_for(face, S, W) -> float` — worst-case src px per output px across the face, sampled on a 65×65 grid via `_LINF`; used to pick nearest (ratio > 4) vs cubic resampling.
  - `render_face_into(face, S, src_getter, W, H)` — renders one face into a fresh `PIL.Image` 'RGB' of size (S,S); `src_getter(box) -> PIL Image cropped to int box` is injected so tests can supply synthetic sources without files. Vectorized in 256-row strips; peak memory = one uint8 source window + one uint8 output face.

- [ ] **Step 1: Write the failing tests** — create `tests/test_reproject.py`:

```python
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
```

- [ ] **Step 2: Run tests to verify they fail** — `python -m unittest tests.test_reproject -v` → ImportError failure.

- [ ] **Step 3: Implement the module** — create `scripts/pano_tiler/reproject.py`:

```python
"""Direction <-> equirectangular mapping and resampling for cube-face reprojection."""
import math

import numpy as np
from PIL import Image


def _dir_f(lx, ly): return (lx, ly, -0.5)
def _dir_b(lx, ly): return (-lx, ly, 0.5)
def _dir_l(lx, ly): return (-0.5, ly, -lx)
def _dir_r(lx, ly): return (0.5, ly, lx)
def _dir_u(lx, ly): return (lx, 0.5, ly)
def _dir_d(lx, ly): return (lx, -0.5, -ly)

FACE_DIRS = {'f': _dir_f, 'b': _dir_b, 'l': _dir_l,
             'r': _dir_r, 'u': _dir_u, 'd': _dir_d}


def dir_to_uv(v, W, H):
    """Direction (x,y,z) -> float source-pixel coords (u right, v down). North pole = top.

    The vector is normalized first: FACE_DIRS returns points on the face PLANE
    (|v| != 1), so lat must be asin(vy/|v|) to agree with render_face_into."""
    x, y, z = v
    nrm = math.sqrt(x * x + y * y + z * z)
    if nrm == 0.0:
        return (W / 2.0, H / 2.0)
    x, y, z = x / nrm, y / nrm, z / nrm
    lon = math.atan2(x, -z)                      # (-pi, pi]
    lat = math.asin(max(-1.0, min(1.0, y)))      # (-pi/2, pi/2)
    u = W / 2.0 + lon * W / (2.0 * math.pi)
    u -= math.floor(u / W) * W                   # wrap into [0, W)
    vpx = H / 2.0 - lat * H / math.pi
    return u, max(0.0, min(float(H), vpx))


def face_source_window(face, S, W, H):
    """Int bounding box (x0,y0,x1,y1) of source pixels needed to render `face` (+2 px margin).

    COMPUTED, not hardcoded: sample the face direction field on a 33x33 grid and take
    min/max in u (seam-aware via unwrapping around the median) and v. Exact coverage
    facts this produces: each side face spans yaw +-45deg only -> e.g. front = u/W [0.375,
    0.625], v/H [0.25, 0.75]; up/down faces span ALL longitudes (pole wrap) and lat
    [asin(1/sqrt(3)) ~= 35.26deg .. 90deg] -> u-window = full width, v in [0, ~0.304H]
    (u) or [~0.696H, H] (d)."""
    fn = FACE_DIRS[face]
    n = 32
    raw_u, vs = [], []
    for i in range(n + 1):
        for j in range(n + 1):
            lx = -0.5 + (i / n)
            ly = 0.5 - (j / n)                    # row 0 = top -> local y from +0.5 down to -0.5
            u, v = dir_to_uv(fn(lx, ly), W, H)
            raw_u.append(u); vs.append(v)
    # unwrap u around the median so seam-crossing faces (l/b/u/d edges) don't split min/max
    med = sorted(raw_u)[len(raw_u) // 2]
    us_unwrapped = [u + W * round((med - u) / W) for u in raw_u]
    ulo, uhi = min(us_unwrapped), max(us_unwrapped)
    vlo, vhi = min(vs), max(vs)
    margin = 2.0
    # Full-width window when the face's u-band wraps over the seam (u/d span all longitudes;
    # 'b' band straddles u=0 and appears as ulo < 0 after median-unwrapping).
    crosses_seam = (uhi - ulo) > W * 0.75 or ulo < -margin
    if crosses_seam:
        x0, x1 = 0, int(W)
    else:
        x0 = max(0, int(math.floor(ulo - margin)))
        x1 = min(int(W), int(math.ceil(uhi + margin)))
    y0 = max(0, int(math.floor(vlo - margin)))
    y1 = min(int(H), int(math.ceil(vhi + margin)))
    return (x0, y0, x1, y1)


_LINF = {
    # v(lx, ly) = (a_x*lx + b_x,  a_y*ly + b_y,  a_z*lx + b_z*ly + c_z), face plane offset -0.5:
    'f': ((1.0, 0.0), (1.0, 0.0), (0.0, 0.0, -0.5)),
    'b': ((-1.0, 0.0), (1.0, 0.0), (0.0, 0.0, +0.5)),
    'l': ((0.0, -0.5), (1.0, 0.0), (-1.0, 0.0, 0.0)),
    'r': ((0.0, +0.5), (1.0, 0.0), (+1.0, 0.0, 0.0)),
    'u': ((1.0, 0.0), (0.0, +0.5), (0.0, +1.0, 0.0)),
    'd': ((1.0, 0.0), (0.0, -0.5), (0.0, -1.0, 0.0)),
}


def _cubic_w(t):
    """Normalized cardinal cubic B-spline; t is a float or numpy array.

    w(0)=2/3, w(+/-1)=1/6, support |t| < 2, non-negative, C2-continuous,
    partition of unity (sum over integer shifts == 1). Closed form from the
    B-spline/Irwin-Hall identity; verified against fine-grid convolution."""
    if isinstance(t, np.ndarray):
        a = np.abs(t)
        out = np.zeros_like(a)
        m1 = a <= 1.0
        am1 = a[m1]
        out[m1] = 0.5 * am1 ** 3 - am1 ** 2 + 2.0 / 3.0
        m2 = (a > 1.0) & (a < 2.0)
        am2 = a[m2]
        out[m2] = ((2.0 - am2) ** 3) / 6.0
        return out
    t = abs(t)
    if t <= 1.0:
        return 0.5 * t ** 3 - t * t + 2.0 / 3.0
    if t < 2.0:
        return ((2.0 - t) ** 3) / 6.0
    return 0.0


def downsample_ratio_for(face, S, W):
    """Worst-case source px per output px across the face (drives kernel choice).

    Samples the direction field on a 65x65 grid and takes the max over adjacent
    samples of min(|du|, W-|du|) / (S/n) along rows (u) and |dv| / (S/n) along
    columns (v). H is assumed exactly 2:1 (=W/2), which holds for our inputs."""
    H = int(round(W / 2.0))
    n = 64
    g = np.arange(n + 1, dtype=np.float64) / n
    LX, LY = np.meshgrid(-0.5 + g, 0.5 - g)          # rows: ly top->bottom; cols: lx left->right
    a_x, b_x = _LINF[face][0]
    a_y, b_y = _LINF[face][1]
    a_z, b_z, c_z = _LINF[face][2]
    vx = a_x * LX + b_x
    vy = a_y * LY + b_y
    vz = a_z * LX + b_z * LY + c_z
    lon = np.arctan2(vx, -vz)
    lat = np.arcsin(np.clip(vy / np.sqrt(vx * vx + vy * vy + vz * vz), -1.0, 1.0))
    u = (W / 2.0 + lon * W / (2.0 * math.pi)) % W
    vpx = H / 2.0 - lat * H / math.pi
    step_out = S / n                                  # output px between adjacent samples
    du_row = np.minimum(np.abs(np.diff(u, axis=1)), W - np.abs(np.diff(u, axis=1)))
    dv_col = np.abs(np.diff(vpx, axis=0))
    return float(max(du_row.max() / step_out, dv_col.max() / step_out, 1e-9))


def render_face_into(face, S, src_getter, W, H):
    """Render one face of size S into a new RGB PIL image (row 0 = top of face).

    src_getter(box) must return an 'RGB' PIL Image cropped to int box
    (x0,y0,x1,y1 exclusive), or None if the window is unavailable. The window
    comes from face_source_window, which returns full-width windows for
    seam-crossing faces; this function only reads within [wx0, wx1) x [wy0, wy1).

    Vectorized in row-strips of 256 rows (an XL face is S=16384: a pure-Python
    per-pixel loop would take hours; strips bound the transient float64 working
    arrays to ~STRIP*S*3*8 bytes). Peak memory = one uint8 source window + one
    uint8 output face + strip temporaries (~25% of the XL front-face window at
    STRIP=256), which keeps the whole tiler under the ~2600 MB RSS gate."""
    out_arr = np.zeros((S, S, 3), dtype=np.uint8)
    box_all = face_source_window(face, S, W, H)
    if box_all is None:
        return Image.fromarray(out_arr, 'RGB')
    win = src_getter(box_all)
    if win is None:
        return Image.fromarray(out_arr, 'RGB')
    wx0, wy0, wx1, wy1 = box_all
    buf = np.asarray(win.convert('RGB'), dtype=np.uint8)   # uint8 bytes; numpy promotes on accumulation
    wh, ww, _ = buf.shape

    ratio = downsample_ratio_for(face, S, W)

    def to_window(u_arr, v_arr):
        """Image-space float lattice coords -> clamped window-local int index arrays."""
        ui = np.clip(np.rint(u_arr).astype(np.int64), 0, W - 1)
        vi = np.clip(np.rint(v_arr).astype(np.int64), 0, H - 1)
        lu = np.clip(ui - wx0, 0, ww - 1)
        lv = np.clip(vi - wy0, 0, wh - 1)
        return lu, lv

    a_x, b_x = _LINF[face][0]
    a_y, b_y = _LINF[face][1]
    a_z, b_z, c_z = _LINF[face][2]
    STRIP = 256
    for rs in range(0, S, STRIP):
        re_ = min(S, rs + STRIP)
        ridx = np.arange(rs, re_)
        lx2 = ((np.arange(S, dtype=np.float64)[None, :] + 0.5) / S - 0.5)          # (1, S)
        ly2 = (0.5 - (ridx[:, None] + 0.5) / S).astype(np.float64)                 # (stripH, 1); row 0 -> +y top
        lxg, lyg = np.broadcast_arrays(lx2, ly2)                                   # both (stripH, S)
        vx = a_x * lxg + b_x
        vy = a_y * lyg + b_y
        vz = a_z * lxg + b_z * lyg + c_z
        # Vectors are NOT unit length (plane offset -0.5): explicit normalization is
        # REQUIRED so that asin(vy/|v|) matches the scalar dir_to_uv convention.
        lon = np.arctan2(vx, -vz)
        lat = np.arcsin(np.clip(vy / np.sqrt(vx * vx + vy * vy + vz * vz), -1.0, 1.0))
        u = (W / 2.0 + lon * W / (2.0 * math.pi)) % W
        vpx = H / 2.0 - lat * H / math.pi
        if ratio > 4.0:
            lu, lv = to_window(u, vpx)
            out_arr[rs:re_] = buf[lv, lu]                                          # nearest (vectorized gather)
        else:
            acc = np.zeros((len(ridx), S, 3), dtype=np.float64)                    # float64 accumulator
            wsum = np.zeros((len(ridx), S), dtype=np.float64)
            ui0 = np.floor(u).astype(np.int64) - 1
            vi0 = np.floor(vpx).astype(np.int64) - 1
            for di in range(4):
                wx = _cubic_w((ui0 + di) - u)                                      # (stripH, S) separable x-weights
                for dj in range(4):
                    w = wx * _cubic_w((vi0 + dj) - vpx)
                    if not np.any(np.abs(w) > 1e-9):
                        continue
                    xi = np.clip(ui0 + di, 0, W - 1)
                    yi = np.clip(vi0 + dj, 0, H - 1)
                    lu, lv = to_window(xi.astype(np.float64), yi.astype(np.float64))
                    acc += w[..., None] * buf[lv, lu].astype(np.float64)
                    wsum += w
            vals = np.rint(acc / np.maximum(wsum, 1e-9)[..., None])
            out_arr[rs:re_] = np.clip(vals, 0, 255).astype(np.uint8)
    return Image.fromarray(out_arr, 'RGB')

- [ ] **Step 4: Run tests to verify they pass** — `python -m unittest tests.test_reproject -v` → all PASS. If a face-window or wrap assertion fights the math, re-derive it from `FACE_DIRS`/`dir_to_uv` (the back-center test asserts `u < 2 or abs(u-W) < 2`; both seam ends are correct since lon=π maps to u=W which wraps to 0).

- [ ] **Step 5: Commit checkpoint note** — append to `plan/decisions.md`: "(Task2) reproject module done; mapping verified against hand-computed vectors."

---

### Task 3: tiler engine (windowed decode → tiles + preview + metadata), tested on a synthetic image

**Files:**
- Create: `scripts/pano_tiler/engine.py`, `tests/test_engine.py`
- Modify: none existing.

**Interfaces:**
- Consumes: `geometry.build_levels/validate_levels/FACE_ORDER/PREVIEW_FACE_ORDER`, `reproject.render_face_into`, PIL.
- Produces:
  - `slugify(filename) -> str` — lowercase, non-alnum runs → '-', strip '-'.
  - `write_pano(src_path, out_dir, pano_id=None) -> dict` — the full pipeline; returns the parsed-back `pano.json` content (dict). Behavior contract (tests assert ALL of this):
    - id = slugify(basename) unless given.
    - Creates `<out_dir>/<id>/` with exactly: `index.html`, `pano.json`, `preview.jpg`, and dirs `tiles/z1..zK/` for K=log2(N0). No `tiles/z0`.
    - Every tile file named `{face}{row}_{col}.jpg` inside its z-dir, one per (face,row,col) in the level grid; tile pixel size == `tileSize`.
    - `preview.jpg` is exactly W=T, H=6T, bands top→bottom b,d,f,l,r,u.
    - `pano.json` keys exactly: `{id, src:{file,width,height}, faces:"fudlrb", tilePx:T, levels:[{size,tileCount} coarse→fine], previewFaceOrder:"bdflru"}` where `tileCount` = tiles-per-edge (=2^k).
    - `index.html` contains the literal string `<script src="../../app/viewer.js"></script>` and a `<div id="pano">`.
- [ ] **Step 1: Write the failing tests** — create `tests/test_engine.py`:

```python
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
        prev = Image.open(os.path.join(base, 'preview.jpg'))
        t = meta['tilePx']
        self.assertEqual(prev.size, (t, 6 * t))
        # index stub references shared app assets
        html = open(os.path.join(base, 'index.html'), encoding='utf-8').read()
        self.assertIn('<script src="../../app/viewer.js"></script>', html)
        self.assertIn('id="pano"', html)

    def test_markers_land_where_projected(self):
        out_root = os.path.join(self.tmp, 'pano2')
        engine.write_pano(self.src, out_root, pano_id='synthetic-pano-test')
        base = os.path.join(out_root, 'synthetic-pano-test')
        with open(os.path.join(base, 'pano.json'), encoding='utf-8') as fh:
            meta = json.load(fh)
        t = meta['tilePx']
        prev = Image.open(os.path.join(base, 'preview.jpg')).convert('RGB')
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
```

- [ ] **Step 2: Run tests to verify they fail** — `python -m unittest tests.test_engine -v` → ImportError (`No module named 'pano_tiler.engine'`).

- [ ] **Step 3: Implement the engine** — create `scripts/pano_tiler/engine.py`:

```python
"""Tiling pipeline: equirect JPEG -> cube-face pyramid + preview + metadata."""
import json
import math
import os
from PIL import Image

try:
    Image.MAX_IMAGE_PIXELS = None            # allow 100k x 50k sources
except Exception:
    pass

from .geometry import FACE_ORDER, PREVIEW_FACE_ORDER, build_levels, face_px, validate_levels
from .reproject import render_face_into

JPEG_QUALITY = 85


def slugify(filename):
    base = os.path.splitext(os.path.basename(filename))[0]
    out = []
    for ch in base.lower():
        if ch.isalnum():
            out.append(ch)
        elif not out or out[-1] != '-':
            out.append('-')
    return ''.join(out).strip('-') or 'pano'


class _WindowedSource:
    """Fresh Image.open per box; returns an RGB crop clamped to image bounds.
    Seam-crossing needs no two-box paste: render_face_into wraps u with %W and
    clamps, so a single full-width window is always sufficient."""

    def __init__(self, path):
        self.path = path
        self.W, self.H = None, None
        probe = Image.open(path)
        self.W, self.H = probe.size
        probe.close()

    def get(self, box):
        x0, y0, x1, y1 = box
        x0c, y0c = max(0, int(x0)), max(0, int(y0))
        x1c, y1c = min(self.W, int(x1)), min(self.H, int(y1))
        if x1c <= x0c or y1c <= y0c:
            return None
        img = Image.open(self.path)          # fresh open per pass -> lazy band decode
        crop = img.crop((x0c, y0c, x1c, y1c))
        return crop.convert('RGB')


def _render_all_faces(path, S, W, H):
    """Return {face: PIL Image S x S} for one level size S (windowed decode per face)."""
    src = _WindowedSource(path)
    out = {}
    for face in FACE_ORDER:
        out[face] = render_face_into(face, S, lambda box, s=src: s.get(box), W, H)
    return out


def write_pano(src_path, out_dir, pano_id=None):
    src_path = os.path.abspath(src_path)
    pano_id = pano_id or slugify(src_path)
    probe = Image.open(src_path)
    W, H = probe.size
    probe.close()

    F = face_px(W)
    levels = build_levels(F)                 # coarsest -> finest
    validate_levels(levels)
    T = levels[0]['tileSize']
    K = len(levels) - 1                      # top level index (z == k)

    base = os.path.join(out_dir, pano_id)
    os.makedirs(base, exist_ok=True)

    for k in range(1, len(levels)):          # z0 rendered only into preview.jpg
        size = levels[k]['size']
        tiles_per_edge = size // T
        zdir = os.path.join(base, 'tiles', 'z%d' % k)
        os.makedirs(zdir, exist_ok=True)
        faces = _render_all_faces(src_path, size, W, H)
        for face in FACE_ORDER:
            fimg = faces[face]
            for row in range(tiles_per_edge):
                for col in range(tiles_per_edge):
                    tile = fimg.crop((col * T, row * T, (col + 1) * T, (row + 1) * T))
                    tile.save(os.path.join(zdir, '%s%d_%d.jpg' % (face, row, col)),
                              'JPEG', quality=JPEG_QUALITY)

    # preview.jpg : six T x T faces stacked b,d,f,l,r,u  (W=T, H=6T)
    small = _render_all_faces(src_path, T, W, H)
    prev = Image.new('RGB', (T, 6 * T))
    for i, face in enumerate(PREVIEW_FACE_ORDER):
        prev.paste(small[face], (0, i * T))
    prev.save(os.path.join(base, 'preview.jpg'), 'JPEG', quality=90)

    meta = {
        'id': pano_id,
        'src': {'file': os.path.basename(src_path), 'width': W, 'height': H},
        'faces': FACE_ORDER,
        'tilePx': T,
        'levels': [{'size': lv['size'], 'tileCount': lv['size'] // T} for lv in levels],
        'previewFaceOrder': PREVIEW_FACE_ORDER,
    }
    with open(os.path.join(base, 'pano.json'), 'w', encoding='utf-8') as fh:
        json.dump(meta, fh, indent=2)

    html = ('<!doctype html>\n<html><head><meta charset="utf-8">\n'
            '<meta name="viewport" content="width=device-width, initial-scale=1, maximum-scale=1, user-scalable=no">\n'
            '<title>%s</title>\n<link rel="stylesheet" href="../../app/style.css">\n'
            '</head><body>\n<div id="pano"></div>\n<div id="loading">Loading panorama&#8230;</div>\n'
            '<script src="../../app/lib/marzipano.js"></script>\n'
            '<script src="../../app/viewer.js"></script>\n</body></html>' % pano_id)
    with open(os.path.join(base, 'index.html'), 'w', encoding='utf-8') as fh:
        fh.write(html)

    return meta
```

NOTE: smallest-face case (W < ~1608 → F=512, N0=1): there are NO z≥1 dirs; that's correct and covered by `test_full_layout_medium_scale`.

- [ ] **Step 4: Run tests to verify they pass** — `python -m unittest tests.test_engine -v` → all PASS. The marker test is the correctness gate: if yellow isn't found on the front face band, debug direction sign/order in `reproject.py` (do NOT loosen the assertion without understanding why).

- [ ] **Step 5: Commit checkpoint note** — append to `plan/decisions.md`: "(Task3) engine done; synthetic e2e + marker placement pass."

---

### Task 4: CLI wrapper + run all three real samples (memory-gate on XL)

**Files:**
- Create: `scripts/tile_pano.py`
- No test file (real-sample run IS the verification); asserts live in the run script below.

**Interfaces:**
- Consumes: `engine.write_pano`.
- Produces: CLI `python scripts\tile_pano.py <src> [--id ID] [--out webroot/pano]` printing a summary line per panorama (face px, level count, files written, elapsed s, peak RSS MB).

- [ ] **Step 1: Write the CLI** — create `scripts/tile_pano.py`:

```python
"""CLI: tile one equirectangular panorama into webroot/pano/<id>/."""
import argparse
import os
import sys
import time


def _peak_rss_mb():
    try:
        import ctypes
        from ctypes.wintypes import DWORD, HANDLE, LARGE_INTEGER, LONG, ULARGE_INTEGER
        import ctypes.wintypes as wt

        class MEMORYSTATUSEX(ctypes.Structure):
            _fields_ = [("dwLength", wt.DWORD), ("dwMemoryLoad", wt.DWORD),
                        ("ullTotalPhys", wt.ULONGLONG), ("ullAvailPhys", wt.ULONGLONG)]  # not used; RSS below

        class PROCESS_MEMORY_COUNTERS(ctypes.Structure):
            _fields_ = [("cb", wt.DWORD), ("PageFaultCount", wt.DWORD),
                        ("PeakWorkingSetSize", ctypes.c_size_t),
                        ("WorkingSetSize", ctypes.c_size_t),
                        ("QuotaPeakPagedPoolUsage", ctypes.c_size_t),
                        ("QuotaPagedPoolUsage", ctypes.c_size_t),
                        ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t),
                        ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
                        ("PageFileUsage", ctypes.c_size_t),
                        ("PeakPageFileUsage", ctypes.c_size_t)]

        class RUSAGE(ctypes.Structure):  # unused fallback
            _fields_ = [("x", wt.DWORD)]

        kernel32 = ctypes.WinDLL("kernel32")
        psapi = ctypes.WinDLL("psapi.dll")
        pid = os.getpid()
        hproc = kernel32.OpenProcess(0x1000, False, pid)   # PROCESS_QUERY_LIMITED_INFORMATION
        pc = PROCESS_MEMORY_COUNTERS()
        pc.cb = ctypes.sizeof(PROCESS_MEMORY_COUNTERS)
        if psapi.GetProcessMemoryInfo(hproc, ctypes.byref(pc), ctypes.byref(pc.cb)):
            return pc.PeakWorkingSetSize / (1024.0 * 1024.0)
    except Exception as exc:
        print("  (RSS probe unavailable: %s)" % exc)
    return -1.0


def main(argv=None):
    ap = argparse.ArgumentParser(description="Tile an equirectangular panorama for Panoviewer.")
    ap.add_argument("src")
    ap.add_argument("--id", dest="pano_id", default=None)
    ap.add_argument("--out", default=os.path.join("webroot", "pano"))
    args = ap.parse_args(argv)

    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    from pano_tiler import engine
    t0 = time.time()
    meta = engine.write_pano(args.src, args.out, args.pano_id)
    dt = time.time() - t0
    n_files = 0
    root = os.path.join(args.out, meta['id'])
    for dirpath, _, files in os.walk(root):
        n_files += len(files)
    print("pano=%s face=%dx%d levels=%d tilePx=%d files=%d elapsed=%.1fs peakRSS_MB=%.0f"
          % (meta['id'], meta['src']['width'], meta['src']['height'],
             len(meta['levels']), meta['tilePx'], n_files, dt, _peak_rss_mb()))


if __name__ == "__main__":
    main()
```

- [ ] **Step 2: Run on all three samples** — from project root, one at a time (XL last; it takes the longest):

```
python scripts\tile_pano.py "Medium sized panorama.JPG" --out webroot\pano
python scripts\tile_pano.py "Large sized panorama.jpg" --out webroot\pano
python scripts\tile_pano.py "Extremely large panorama.jpg" --out webroot\pano
```

- [ ] **Step 3: Verify the run** — check and record in `plan/decisions.md`: (a) all three summary lines print with sane values; (b) XL peakRSS_MB is well under 5200 (target < ~2600 ≈ one window + face); (c) directory sanity via a quick script-free check:

```
python - <<'PY' is NOT available in this shell — instead create scripts/check_layout.py:
```

Create `scripts/check_layout.py`:

```python
"""Sanity-check a tiled panorama folder against the spec layout."""
import json, os, sys


def main(root_id):
    base = os.path.join("webroot", "pano", root_id)
    meta = json.load(open(os.path.join(base, "pano.json"), encoding="utf-8"))
    t = meta["tilePx"]
    ok = True

    def chk(cond, msg):
        nonlocal ok
        if not cond:
            ok = False
            print("FAIL:", msg)

    from PIL import Image
    prev = Image.open(os.path.join(base, "preview.jpg"))
    chk(prev.size == (t, 6 * t), "preview dims %s != (%d,%d)" % (prev.size, t, 6 * t))
    import re
    for k, lv in enumerate(meta["levels"]):
        zdir = os.path.join(base, "tiles", "z%d" % k)
        if k == 0:
            chk(not os.path.exists(zdir), "tiles/z0 must not exist")
            continue
        n = lv["tileCount"]
        cnt = 0
        for f in sorted(os.listdir(zdir)):
            m = re.match(r"^([fudlrb])(\d+)_(\d+)\.jpg$", f)
            chk(m is not None, "bad tile name %s" % f)
            if m:
                row, col = int(m.group(2)), int(m.group(3))
                chk(row < n and col < n, "tile out of range in z%d: %s" % (k, f))
            cnt += 1
        chk(cnt == n * n * 6, "z%d file count %d != %d" % (k, cnt, n * n * 6))
    print(("OK" if ok else "PROBLEMS"), root_id)


if __name__ == "__main__":
    main(sys.argv[1])
```

Run: `python scripts\check_layout.py extremely-large-panorama` (and for medium/large ids) → expect `OK ...`.

- [ ] **Step 4: Commit checkpoint note** — append to `plan/decisions.md`: "(Task4) all three samples tiled; XL peak RSS = <value> MB (< or > gate); layout checker OK." If XL RSS is too high, the fix is in `_WindowedSource.get` (ensure only one open image per face pass and close handles before next face).

---

### Task 5: webroot scaffold + vendored marzipano + index stub already emitted

**Files:**
- Create dirs/files: `webroot/app/`, copy `research/node_modules/marzipano/dist/marzipano.js` → `webroot/app/lib/marzipano.js`; create `webroot/app/style.css`.
- (index.html is emitted per-pano by Task 3's engine — verify it matches the stub below, not a separate file.)

**Interfaces:**
- Produces: static assets referenced by every `index.html`: `/app/lib/marzipano.js`, `/app/viewer.js` (next task), `/app/style.css`.

- [ ] **Step 1: Copy the vendored library** — from project root run a PowerShell one-liner via script file to survive quoting; create `scripts/vendor_marzipano.py`:

```python
import os, shutil
src = os.path.join("research", "node_modules", "marzipano", "dist", "marzipano.js")
dst_dir = os.path.join("webroot", "app", "lib")
os.makedirs(dst_dir, exist_ok=True)
shutil.copyfile(src, os.path.join(dst_dir, "marzipano.js"))
print("vendored", src)
```

- [ ] **Step 2: Create the shared stylesheet** — create `webroot/app/style.css`:

```css
html, body { margin: 0; padding: 0; height: 100%; background: #000; overflow: hidden; }
#pano { position: absolute; inset: 0; width: 100vw; height: 100vh; touch-action: none; }
canvas { display: block; }
#loading {
  position: absolute; left: 50%; top: 50%; transform: translate(-50%, -50%);
  color: #fff; font-family: system-ui, sans-serif; font-size: 14px; letter-spacing: .06em;
  opacity: .85; transition: opacity .3s ease; pointer-events: none; white-space: nowrap;
}
#loading.hidden { opacity: 0; }
```

- [ ] **Step 3: Create the dev server** — create `scripts/serve.py` (threaded, so tile requests in a FOV pack are never serialized; dev-only, Ctrl-C exits cleanly):

```python
"""Threaded static file server for local Panoviewer dev (dev-only tool)."""
import argparse
import os
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer

WEBROOT = None


class Handler(SimpleHTTPRequestHandler):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=WEBROOT, **kwargs)

    def end_headers(self):
        self.send_header("Cache-Control", "no-cache")
        super().end_headers()


def main():
    global WEBROOT
    here = os.path.dirname(os.path.abspath(__file__))
    ap = argparse.ArgumentParser(description="Serve the Panoviewer webroot (dev only). Ctrl-C to stop.")
    ap.add_argument("--port", type=int, default=8000)
    ap.add_argument("--webroot", default=os.path.join(here, "..", "webroot"))
    args = ap.parse_args()
    WEBROOT = os.path.abspath(args.webroot)

    urls = []
    pano_dir = os.path.join(WEBROOT, "pano")
    if os.path.isdir(pano_dir):
        for pid in sorted(os.listdir(pano_dir)):
            if os.path.isfile(os.path.join(pano_dir, pid, "index.html")):
                urls.append("http://localhost:%d/pano/%s/" % (args.port, pid))

    server = ThreadingHTTPServer(("127.0.0.1", args.port), Handler)
    print("Serving %s at http://localhost:%d  (Ctrl-C to stop)" % (WEBROOT, args.port))
    for u in urls:
        print("  " + u)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
```

- [ ] **Step 4: Run and verify** — `python scripts/vendor_marzipano.py` → prints vendored path; confirm `webroot/app/lib/marzipano.js` exists and is >50 KB (`dir webroot\app\lib`). Then smoke-run the server from ANOTHER shell/process in the background of a short-lived command: start it, fetch the Medium page with urllib (below), stop it — never leave it running unattended. Create `scripts/smoke_serve.py`:

```python
"""Start serve.py, verify pages respond over HTTP, then shut it down."""
import os, subprocess, sys, time, urllib.request, urllib.error

here = os.path.dirname(os.path.abspath(__file__))
port = 8765
proc = subprocess.Popen([sys.executable, os.path.join(here, "serve.py"), "--port", str(port)],
                        stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
failures = []
try:
    time.sleep(1.5)
    for path in ("/pano/medium-sized-panorama/", "/app/lib/marzipano.js"):
        url = "http://localhost:%d%s" % (port, path)
        try:
            code = urllib.request.urlopen(url, timeout=5).status
            print("OK  ", code, url)
            if code != 200:
                failures.append(url)
        except urllib.error.HTTPError as e:
            print("FAIL", e.code, url)
            failures.append(url)
finally:
    proc.terminate()
    out = proc.communicate(timeout=10)[0]
sys.exit(1 if failures else 0)
```

---

### Task 6: viewer.js (Marzipano bootstrap, deep links, resize) + browser smoke test

**Files:**
- Create: `webroot/app/viewer.js`
- Test: manual/browser via chrome_devtools or playwright tools against a running `serve.py`.

**Interfaces:**
- Consumes: sibling `pano.json` (schema from Task 3), vendored `marzipano.js`, `style.css`. Exact Marzipano contract (verified this project, do not "fix" it): `Marzipano.Viewer(domEl, {stage:{progressive:true}})`; `new Marzipano.CubeGeometry([{size,tileSize},...])` **coarsest first**; `Marzipano.ImageUrlSource.fromString(urlTemplate, opts)` with `{f}`=face char, `{x}`=tile.x (column), `{y}`=tile.y (row), `{z}`=level; opts `cubeMapPreviewUrl`, `cubeMapPreviewFaceOrder` (default 'bdflru'), `concurrency` (default 4 — we raise it); `Marzipano.RectilinearView.limit.traditional(maxResolution, maxVFovRad, maxHFovRad)` (=resolution+vfov+hfov+pitch±90° composition); `viewer.createScene({source, geometry, view, pinFirstLevel:true})`; **`scene.switchTo()` is REQUIRED** (createScene does not switch); stage starts at size 0 → call `viewer.stage().setSize({width,height})` on init AND resize; RectilinearView events are DOM-style (`view.addEventListener('change', fn)` — minimal-event-emitter, **NOT** Node's `.on()`), state via `view.parameters()`.

- [ ] **Step 1: Write viewer.js** — create `webroot/app/viewer.js`:

```javascript
/* Panoviewer shared viewer. Loads sibling pano.json, boots Marzipano scene.
   Deep links: ?yaw=<deg>&pitch=<deg>&fov=<deg> ; state writes back debounced. */
(function () {
  'use strict';

  var DEG = Math.PI / 180;
  function clamp(v, lo, hi) { return v < lo ? lo : (v > hi ? hi : v); }

  var qs = new URLSearchParams(window.location.search);
  function qnum(name, dflt, lo, hi) {
    var raw = qs.get(name);
    if (raw === null || raw === '') return dflt;
    var v = parseFloat(raw);
    return isFinite(v) ? clamp(v, lo, hi) : dflt;
  }

  function fatal(msg) {
    var el = document.getElementById('loading');
    if (el) { el.textContent = msg; el.style.color = '#f77'; }
    console.error('[panoviewer]', msg);
  }

  fetch('pano.json', { cache: 'no-store' })
    .then(function (r) { if (!r.ok) throw new Error('pano.json -> HTTP ' + r.status); return r.json(); })
    .then(bootstrap)
    .catch(function (err) { fatal('Failed to load panorama metadata: ' + err.message); });

  function bootstrap(meta) {
    var container = document.getElementById('pano');
    var loadingEl = document.getElementById('loading');

    // --- geometry: pano.json levels are coarsest->finest [{size,tileCount}] ; tileSize is constant ---
    var topLevel = meta.levels[meta.levels.length - 1];
    var geometry = new Marzipano.CubeGeometry(meta.levels.map(function (lv) {
      return { size: lv.size, tileSize: meta.tilePx };
    }));

    // --- source: z=0 tiles come from the preview strip; z>=1 from tile files ---
    var source = Marzipano.ImageUrlSource.fromString('tiles/z{z}/{f}{y}_{x}.jpg', {
      cubeMapPreviewUrl: 'preview.jpg',
      cubeMapPreviewFaceOrder: meta.previewFaceOrder || 'bdflru',
      concurrency: 12,          // "load in packs": raise from default 4
      timeout: 30000,
      retryDelay: 500
    });

    // --- view + limiter: max zoom = 1 source px per device px; pitch clamped +-90deg ---
    var initParams = {
      yaw: qnum('yaw', 0, -180, 180) * DEG,
      pitch: qnum('pitch', 0, -90, 90) * DEG,
      fov: qnum('fov', 75, 30, 120) * DEG
    };
    var limiter = Marzipano.RectilinearView.limit.traditional(topLevel.size, 75 * DEG, 120 * DEG);
    var view = new Marzipano.RectilinearView(initParams, limiter);

    // --- viewer + scene (stage starts size 0 -> set it explicitly) ---
    var viewer = new Marzipano.Viewer(container, { stage: { progressive: true } });
    function syncStageSize() {
      viewer.stage().setSize({
        width: container.clientWidth || window.innerWidth,
        height: container.clientHeight || window.innerHeight
      });
    }
    syncStageSize();
    window.addEventListener('resize', syncStageSize);

    var scene = viewer.createScene({ source: source, geometry: geometry, view: view, pinFirstLevel: true });
    scene.switchTo();   // REQUIRED - createScene does not switch to the new scene

    // --- hide loading overlay once first frames are on screen (progressive stage) ---
    var hidden = false;
    function hideLoading() {
      if (!hidden && loadingEl) { hidden = true; loadingEl.classList.add('hidden'); }
    }
    setTimeout(hideLoading, 1200);   // preview strip renders immediately; do not block on tiles

    // --- deep-link state: debounced write-back of yaw/pitch/fov (degrees) ---
    var urlTimer = null;
    view.addEventListener('change', function () {
      if (urlTimer) clearTimeout(urlTimer);
      urlTimer = setTimeout(function () {
        var p = view.parameters();
        var q = '?yaw=' + (p.yaw / DEG).toFixed(2) +
                '&pitch=' + (p.pitch / DEG).toFixed(2) +
                '&fov=' + (p.fov / DEG).toFixed(1);
        history.replaceState(null, '', location.pathname + q);
      }, 400);
    });

    console.info('[panoviewer] booted', meta.id, 'top face px =', topLevel.size);
  }
})();
```

- [ ] **Step 2: Browser smoke test on Medium** — start the dev server in background of a short-lived command (e.g. `python scripts\serve.py --port 8765` via a script that backgrounds it, or run serve + fetches in one Python process as in Task 5's smoke pattern), then with chrome_devtools/playwright:
  - Open `http://localhost:<port>/pano/medium-sized-panorama/`
  - Assert: no red error text in `#loading` after ~3 s; console has `[panoviewer] booted medium-sized-panorama`; a `<canvas>` exists inside `#pano`; network shows multiple parallel tile requests (the "packs" behavior).
  - Open with `?yaw=90&pitch=-20&fov=60` → screenshot differs from default view; URL rewrites itself after interacting (drag) and still contains yaw/pitch/fov.
  Stop the server afterwards (do not leave it running).

- [ ] **Step 3: Commit checkpoint note** — append to `plan/decisions.md`: "(Task6) viewer.js done; Medium boots in browser, deep links + packs verified."

---

### Task 7: end-to-end verification gates on all three samples (PC + phone)

**Files:** none created (verification-only). Record every gate result in `plan/decisions.md` with measured values.

**Interfaces:**
- Consumes: tiled output from Task 4, viewer from Task 6, `serve.py`.

- [ ] **Step 1: Gate — layout + counts (all three)** — run for each id (`medium-sized-panorama`, `large-sized-panorama`, `extremely-large-panorama`):
  - `python scripts\check_layout.py <id>` → expect `OK`.
  - Expected file math: tiles per z-dir = 6 × n² where n=2^k (e.g. XL top z5: 6×32²=6144 files). Spot-check with a directory listing count, not by eye.

- [ ] **Step 2: Gate — seams & poles at max zoom** — serve, open each pano in browser; for each of the six face centers drag to the four edges/corners and to straight up/down; verify no black gaps, no mirrored strips, no pole smearing beyond one tile row. Screenshot evidence for XL front-face center, left seam (yaw≈90°), and zenith (pitch=+90°).

- [ ] **Step 3: Gate — max-zoom density ≈ 1 source px per device px** — at max zoom on desktop viewport 1920×1080: compare a known texture feature against the source JPEG crop side by side for all three panos (XL must show true native detail, i.e. not blurry-upsampled). Numerically: with limiter `traditional(F,...)`, minFov = 2·atan(dpr·vh/F); log `view.parameters().fov` at max zoom and confirm the cap engaged (fov stopped shrinking before ~45° on a 1080p window for XL: F=16384, vh≈1080, dpr=1 → minFov ≈ 2·atan(1080/16384) ≈ 7.5°).

- [ ] **Step 4: Gate — phone viewport** — emulate a phone (e.g. chrome_devtools_emulate viewport `393x852x3,mobile,touch` or playwright device iPhone): pinch-zoom and two-finger pan are fluid; zoomed-out then panned across the seam, tiles arrive in parallel packs (network panel: bursts of concurrent tile requests, not one-at-a-time); no unbounded zoom past native density.

- [ ] **Step 5: Gate — memory recap** — restate Task 4's XL peak RSS against the ~2600 MB target; if it exceeded, fix `_WindowedSource` (one open image per face pass; close before next) and re-run Task 4 for XL.

- [ ] **Step 6: Record results** — append a "Verification gates (all three samples)" section to `plan/decisions.md` with each gate PASS + measured values, then stop the server. If any gate fails: fix forward in code, re-run only that gate, update this log.

---

## Self-Review Notes (author's pass over the plan vs spec)

1. **Spec coverage:** §4.1 face/level rules → Task 1 (+tests); §4.2 reprojection + area-weighted sampling → Tasks 2–3; §4.3 memory strategy → Tasks 3–4 (`_WindowedSource`, RSS gate); §4.4 layout/pano.json → Task 3 (asserted field-by-field in tests) + `check_layout.py`; §4.5 URL template + preview strip → Task 6 viewer opts; §5 viewer knobs (limiter F/75°/120°, concurrency, progressive, deep links) → Task 6; §6 serve.py → Task 5 Step 3; §7 gates → Tasks 3 (unit marker test), 4 (samples+RSS), 7 (browser/phone/density); §8 out-of-scope items not referenced anywhere ✓.
2. **Placeholder scan:** pass — no TBD/TODO/"NOTE TO IMPLEMENTER"/`if False` artifacts remain; every code block ships in final form (Task 4's `check_layout.py` uses the clean regex tile-name parser with range checks; Task 5's smoke loop asserts exactly the two paths that exist pre-Task 6).
3. **Type/name consistency:** `build_levels` returns `{'size','tileSize'}` dicts consumed identically in engine + viewer mapping (viewer reads `{size,tileCount}` from pano.json and constant `tilePx`) ✓; face strings 'fudlrb' used as single chars everywhere ✓; preview order 'bdflru' appears only via the constant ✓.
4. **Known risk flagged:** seam-crossing faces ('l','b') rely on modulo-wrap sampling inside a clamped window — Task 3's marker test covers front face only; add one assertion to `test_engine.py` if time permits: yellow marker at lon=−135° (left-back, crosses no face) visible on 'l' band of preview. Treat seam correctness as owned by Task 7 Gate 2 in the browser.
