# AGENTS.md — Panoviewer

Local-first web viewer + Python tiler for huge equirectangular panoramas (tested to 50,956×25,478 px; headroom to 100k×50k). User-facing docs: `README.md`. Decision log with DCP-timestamped entries: `plan/decisions.md` — keep appending as decisions are made.

## Repository layout
- Two branches by design: **`dev`** = full development tree (tests, plan/, research/, this file); **`main`** = barebones release subset (scripts + webroot/app + docs only). Tags mark releases: `v1.0.0-alpha-dev` / `v1.0.0-alpha`.
- Personal/local data must never be committed: source panoramas, generated `webroot/pano/` output, `.env`-style files, and anything under the ignore rules in `.gitignore`. Keep that list current when new local-only artifacts appear.
- `vendor/hugin/` is intentionally untracked (~128 MB of re-downloadable binaries) — see README "Installing the Hugin engine".

## Environment quirks (Windows)
- Shell is PowerShell 5.1: use `;` not `&&`; no heredocs; inline `$var` gets stripped by the shell layer — put non-trivial commands in `.ps1`/`.bat` files and run with `powershell -ExecutionPolicy Bypass` or a `.cmd` shim (`npm.cmd`).
- Python 3.14 prints harmless DeprecationWarning noise on import; filter output with `| Select-String -NotMatch DeprecationWarning`.
- PowerShell console shows mojibake for UTF-8 files (console codepage). The files are fine — never "fix" encoding based on console display.

## Commands
- Tests use stdlib **unittest** (pytest is NOT installed): `python -m unittest discover tests` (~3 s, 31 tests). One module: `python -m unittest tests.test_reproject`.
- Tile a panorama: `python scripts\tile_pano.py SRC [--id ID] [--out DIR] [--engine python|hugin]`. Sample filenames contain spaces — quote them.
- Validate one tiled output (file counts/names per level): `python scripts\check_layout.py <pano-id>` (assumes `webroot/pano/<id>/`).
- Self-terminating server smoke test: `python scripts\smoke_serve.py`. Dev server: `python scripts\serve.py` — stop it when done; never leave servers running unattended.

## Architecture facts not obvious from filenames
- Two tiling engines, identical output contract: default `--engine python` (pure Pillow/numpy, flat ~1–2 GB peak) and `--engine hugin` (runs vendored Hugin nona once at top face size + exact /2 downsample chain; fastest but the child holds a full source decode, ~4.8 GB on XL). Both engines use the same pyramid scheme: each face is rendered from source ONCE at the top level, and every coarser tile level plus the preview bands are an exact /2 box chain of it (`engine._write_pyramid`/`_half`). Coarse-level pixels differ slightly between engines (filtering) — expected.
- Output layout is a hard contract shared by tiler, viewer, and tests: `webroot/pano/<id>/{index.html, pano.json, preview.jpg, tiles/z<k>/<face><row>_<col>.jpg}` with **no `tiles/z0` dir** — Marzipano renders level 0 from the stacked six-face strip in `preview.jpg` (W=T, H=6T, bands top→bottom b,d,f,l,r,u) via `cubeMapPreviewUrl`.
- Face conventions mirror Marzipano exactly: order `'fudlrb'`, front = −z, tile row y=0 is the TOP of a face. The reprojection math in `scripts/pano_tiler/reproject.py` (unit-normalize direction vectors before asin; lon=atan2(x,−z); srcX = W/2 + lon·W/(2π) wrapped) is locked by marker tests — don't change it without updating `tests/test_reproject.py`.
- Level tables must satisfy Marzipano CubeGeometry validation (size%tileSize==0 per level; size and tile-count divisibility up the chain). Use `geometry.build_levels` / `validate_levels`; never hand-write a level table.
- Viewer bootstrap (`webroot/app/viewer.js`) fetches sibling `pano.json`, builds geometry from `meta.levels` (coarsest first) and MUST call `scene.switchTo()` after `createScene`. Deep-link params: `?yaw=` longitude (deg, east+), `pitch`= latitude (deg, north/up+), `fov`; the viewer debounces them back into the URL via replaceState.
- Marzipano is vendored at `webroot/app/lib/marzipano.js`; re-vendor with `python scripts\vendor_marzipano.py` after updating `research/node_modules`.

## Memory constraints (critical for huge inputs)
- Never full-decode a source in-process: XL fully decoded ≈ 5.2 GB RSS; the python engine peaks ~1.2 GB via banded decode + `EmptyWorkingSet` trims + mmap'd intermediate (`scripts/pano_tiler/engine.py`). Preserve that strategy when modifying the tiler.
- Pillow raises DecompressionBombError on large images unless `Image.MAX_IMAGE_PIXELS=None` (already set in both engines).
- Verify tiler changes against all three sample images before calling work done: `python` engine is ~1.85× faster since the 2026-09-01 speed pass — Medium ~1.1 min, Large ~2.6 min, XL ~33 → **~17.8 min** (all re-measured); `hugin` unchanged (~2.5 min on XL).

## Working agreements for this workspace
- Check `Further_instructions.md` in the repo root before starting work — it has the same authority as the user; mark applied items with a strikethrough + note. That file is git-ignored (local only) and is never committed.
- Ask when unsure, even for trivia.
- Keep shell command batches short (a couple of KB); prefer script files over long inline commands.
