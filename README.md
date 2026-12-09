# Panoviewer — v1.0.0-alpha

A local-first web viewer for **huge equirectangular panoramas** (tested to 50,956×25,478 px, ~1.3 GPixel; designed with headroom for 100k×50k). A Python tiler reprojects the source into a Marzipano cube-face tile pyramid (pure-Pillow engine by default, optional fast Hugin/nona engine); a small static web app renders it interactively on desktop and phones. The output is plain files under `webroot/` — deployable to Cloudflare Pages (or any static host) as-is, no build step.

Status: functional alpha. All scripts work end-to-end; not yet release-hardened.

> Branches: this branch (`dev`) carries the full development tree (tests, plan docs, research tooling). The `main` branch is a barebones subset with only what's needed to run the program. Tags: `v1.0.0-alpha-dev` / `v1.0.0-alpha`.

## Requirements

- **Python 3.10+** with `Pillow` and `numpy` (tested on Python 3.14 / Pillow 12.x). Tiling only.
- **Hugin/nona (optional)** — needed only for the fast `--engine hugin`; install as described below (`vendor/hugin/`, not committed to git).
- **Node.js + npm** — only if you need to re-vendor the viewer library (`research/install_libs.bat`).
- Any modern browser with WebGL (desktop or mobile) for viewing.

## Quickstart

```bat
python scripts\tile_pano.py "path\to\your-panorama.jpg" --out webroot\pano
python scripts\serve.py
```

Then open the URL printed by `serve.py`, e.g. `http://localhost:8000/pano/your-panorama/`. Drag to look around, scroll/pinch to zoom. The current view is continuously written back into the address bar (`?yaw=&pitch=&fov=`), so any view is a shareable deep link — `yaw`/`pitch` are the longitude (deg, east +) and latitude (deg, north/up +) of the point you're looking at.

## Tiling — `scripts/tile_pano.py`

```
python scripts\tile_pano.py SRC [--id ID] [--out DIR] [--engine python|hugin]
```

- Re-projects an equirectangular RGB JPEG into six cube faces at native pixel density (face size = source width / π, rounded up to a multiple of 512 px), then slices each face into a coarse-to-fine tile pyramid.
- `--id` defaults to the slugified filename (`"my panorama.jpg"` → `my-panorama`).
- Writes `webroot/pano/<id>/`:
  - `index.html` — static stub loading the shared app from `/app/`
  - `pano.json` — geometry metadata (levels, tile size, face order)
  - `preview.jpg` — six faces stacked vertically; gives an **instant first paint** before any tile loads
  - `tiles/z<k>/<face><row>_<col>.jpg` — pyramid tiles (z1 = coarsest)
- Prints a summary line with level table, file count and **peak RSS**.

### Engines (`--engine`, default `python`)

Both engines produce the same output layout (verified pixel-close against each other).

| | `python` (default) | `hugin` |
|---|---|---|
| How it works | Pure Pillow/numpy: banded decode, windowed per-face reprojection at the top level + exact /2 box chain for all coarser levels and preview bands (`scripts/pano_tiler/engine.py`) | Runs Hugin's `nona` once at the top face size, then an exact /2 downsample chain for all coarser levels (`scripts/pano_tiler/hugin_engine.py`) |
| Speed (1.3 GPixel) | ~18 min | **~2.5 min** (~7× faster) |
| Peak RSS (1.3 GPixel) | **1.2 GB** | ~4.8 GB — the `nona` child holds the fully decoded source plus six faces |

Rule of thumb: use `hugin` for speed on anything up to a few GPixel; use the default `python` when you need flat ~1–2 GB memory on huge inputs (e.g. 100k×50k) and can wait. If Hugin is not found under `vendor/hugin/`, the CLI exits with an error telling you to install it or pass no flag / `--engine python`.

The `python` engine's flat-memory strategy: the decoder runs in row bands while `EmptyWorkingSet` pages decoded frames out to pagefile between bands, and tiling reads windowed slices from an mmap'd intermediate (each face is rendered once; coarser levels are /2 box chains of it). Measured peaks are far below one full-resolution frame (a naive full decode of the 1.3 GPixel sample costs ~5.2 GB; the tiler peaks at **1.2 GB**).

### Installing the Hugin engine (optional)

`--engine hugin` expects a vendored Hugin install laid out exactly like this:

```
vendor/hugin/
  Hugin/bin/nona.exe      <- nona binary (plus its bin/ DLLs and exiftool_files/)
  System64/*.dll          <- runtime DLLs the installer places next to Hugin/
```

Download a Windows build of [Hugin](https://hugintool.org/download.html) (mirror: SourceForge, `projects/hugin/files/Hugin/`) and install or unzip it so that `nona.exe` lands at `vendor/hugin/Hugin/bin/nona.exe` with the `System64/` DLL folder directly under `vendor/hugin/`. The folder is intentionally **not committed** to git (it's ~128 MB of re-downloadable binaries).

### Benchmarks

Benchmark machine: Windows 11 Pro, AMD Ryzen 9 7945HX (16C/32T), 96 GB RAM, Radeon RX 9070 XT + Radeon 610M graphics. Python engine re-measured after the 2026-09-01 speed pass; hugin numbers unchanged:

| Sample | Source px | Levels / tile px | Engine | Tiling time | Peak RSS |
|---|---|---|---|---|---|
| 72 MP sample | 12,000×6,000 | 4 levels, 512 px | `python` | ~1.1 min | **310 MB** |
| | | | `hugin` | **8 s** | 282 MB |
| 183 MP sample | 19,108×9,554 | 5 levels, 384 px | `python` | ~2.6 min | **269 MB** |
| | | | `hugin` | **23 s** | 679 MB |
| 1.3 GPixel sample | 50,956×25,478 (1,298 MP) | 6 levels, 512 px | `python` | ~17.8 min | **1,165 MB** |
| | | | `hugin` | **~2.5 min** | 4,751 MB |

Peak RSS is the tiler process for `python` and the `nona` child process for `hugin` (the dominant term in each case). Output size per sample: ~13.9 MB / 507 files (72 MP), ~21.8 MB / 2,043 (183 MP), ~261 MB / 8,187 (1.3 GPixel) — identical for both engines.

## Serving — `scripts/serve.py`

Threaded static server over `webroot/` (so tile requests load **in parallel packs**, not sequentially). Dev-only; Ctrl-C stops it cleanly. Options: `--port` (default 8000), `--webroot`. It prints the URL of every `/pano/<id>/` found.

## Viewing — `webroot/app/`

- `viewer.js` — fetches sibling `pano.json`, builds a Marzipano `CubeGeometry` + `ImageUrlSource` (concurrency 12, FOV-driven tile search), and a `RectilinearView` limited by the owner zoom law (2026-12-09): the view's vertical FOV is clamped to **2°–90°**, and the on-screen readout is a multiplier `50° / fov` — fov 50° = 1.0x, zoom-in caps at **25x** (fov 2°, owner round 25). Wheel, buttons and pinch all honour the same limits on every device. (The earlier density cap `limit.traditional(topFacePx, 75°, 120°)` was retired: its floor moved with each device's pixel count, so a stated zoom % meant different things on different screens.) Opening with no parameters lands on the owner default view `?yaw=154.81&pitch=-3.04&fov=20`; the on-screen controls (zoom buttons + live counter, Home, full screen, info panel) are built by `viewer.js` itself — the stub page stays pipeline-generated. Wheel zoom anchors at the cursor: whatever is under the pointer stays under it while zooming.
- `lib/marzipano.js` — vendored Marzipano (Apache-2.0); re-vendor with `python scripts\vendor_marzipano.py` after updating `research/node_modules`.
- Tile loading is pack-based: up to 12 requests in flight, coarse-to-fine progressive compositing; on the largest sample a typical view loads ~44–100 of the 8,184 tiles.

## Layout (dev branch)

```
webroot/            static site root (deploy this folder)
  app/              shared viewer: index stub assets, viewer.js, style.css, lib/marzipano.js
  pano/<id>/        one folder per panorama (generated; git-ignored — index.html, pano.json, preview.jpg, tiles/)
scripts/            tile_pano.py, serve.py, check_layout.py, smoke_serve.py, vendor_marzipano.py,
                    probe_*.py dev probes, and the pano_tiler package:
  pano_tiler/       geometry.py, reproject.py, engine.py, hugin_engine.py
tests/              unittest suite (51 tests) — python -m unittest discover tests
plan/               design spec + build log + decisions.md decision log
research/           dev tools & evidence: node_modules/ (pannellum+marzipano via install_libs.bat),
                    seam/pole analysis (check_seams.py), headless render checks, Hugin/nona comparison
                    scripts, browser-verification shots, dev/ probe scripts + local logs
vendor/hugin/       vendored Hugin/nona install — required for `--engine hugin` (not committed; see above)
```

## Verification commands

```
python -m unittest discover tests            # 51 unit/integration tests
python scripts\check_layout.py webroot\pano\<id>   # per-level file count/name checks
python scripts\smoke_serve.py                # server smoke test (self-terminating)
python research\check_seams.py               # objective seam/pole continuity analysis (needs serve.py running or start its own)
```

Full end-to-end gates were run against all three samples: rendering, first-paint-from-preview-strip, zero failed tile requests, the zoom-law clamp (fov 2°–90° with the 25x cap on every device), parallel-pack loading, seam/pole continuity, and phone-viewport touch (swipe/pinch + deep-link write-back). See `plan/decisions.md` for measured values.

## Adding a new panorama

Drop any equirectangular RGB JPEG in place, run the tiler with its path, refresh `serve.py`'s output or restart it — the new `/pano/<slug>/` page appears automatically (no registry or build step). Sources should be 2:1 equirectangular; larger sources take proportionally longer but use roughly constant memory.

## Publishing a panorama (privacy blur + watermarks)

Two commands prepare a panorama for public web display:

```bat
python scripts\publish_prep.py SRC.jpg --spec scripts\publish_specs\sunset-2165.json --out processed.jpg
python scripts\tile_pano.py processed.jpg --engine hugin --watermark --spec scripts\publish_specs\sunset-2165.json
```

`publish_prep` reads a region spec JSON: plain lat/lon rectangles, and/or `boundaryByLon`
privacy lines. A privacy line region blurs everything below it (to -90); when a region also
names `boundaryBottomByLon`, it blurs only the band between its two lines (a blur ladder -
supported machinery). The shipped sunset-2165 spec follows the owner's round-27 ruling: ONE
blur line built from the red circles the owner drew on the full panorama frame - connected
left to right, finished horizontally to both borders; everything below is 96x-blurred,
everything above stays the original photo. Spec `blackouts` rectangles are filled fully
black after every blur region (no-photo military sites - blur is never enough there) at
exactly the size drawn, and tiles centred in them carry no stamp at all. Joins between
zones are feathered per column so no seam shows. When an annotation is drawn on the full
equirect frame, its pixels map straight to lat/lon (`lon = x/W*360-180`, `lat = 90 -
y/H*180`); `scripts/boundary_measure.py` handles the harder case of lines drawn on a
viewer *screenshot* (fits yaw/pitch/fov against the master skyline first). `--watermark`
then stamps every tile and every preview
band: the `SKYWORKSDOMAIN` ownership mark by default, and the region's own `stampText`
(for example `BLURRED FOR PRIVACY`) inside regions that name one. Region lat/lon coordinates
match the viewer's `?yaw=&pitch=` deep links, so you can name regions straight from the
viewer's own view. The stamp text is chosen per tile by the tile's centre position, at every
zoom level.

## Deployment note

`webroot/` is a plain static tree with relative-safe absolute paths from root — point Cloudflare Pages (or S3/GS) at it directly. No server code ships in the deployed app. `serve.py` exists only for local development.
