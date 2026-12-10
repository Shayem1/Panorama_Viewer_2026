# Panoviewer — Plan / Decision Log

Platform: Windows 11 + PowerShell 5.1 (all paths repo-relative unless stated otherwise)
Started: 2026-08-26T19:49Z (DCP msg m0014)

## Mission
Local-first webapp + Python tiler for viewing huge equirectangular panoramas (up to ~51k×25.5k px).
File layout must stay Cloudflare-deployable later (static assets; deep-linkable `/pano/<id>/` URLs, no gallery UI).

## Facts from exploration (m0004–m0012)
- Samples in working dir (all 2:1 equirectangular JPEGs, EXIF orientation=1):
  | file | dims | MP | size |
  |---|---|---|---|
  | Medium sized panorama.JPG | 12,000×6,000 | 72 | 32.7 MB |
  | Large sized panorama.jpg | 19,108×9,554 | 183 | 140.7 MB |
  | Extremely large panorama.jpg | 50,956×25,478 | ~1,298 (1.3 GPixel) | 945.8 MB |
- Toolchain: Python 3.14.4 + Pillow 12.2.0, Node v24.15.0, npm 11.13.0 (`npm.cmd` needed — .ps1 blocked by exec policy).
- Shell note: inline `$var` gets stripped by the shell layer → put logic in .py/.ps1/.bat files, not one-liners with `$`.
- Pillow raises DecompressionBombError on Large + Extremely large unless `Image.MAX_IMAGE_PIXELS = None` (or raised).

## User decisions
- (m0013) Cloudflare scope: **local app for now**; keep layout CF-compatible; no CF config yet.
- (m0013) Content model: **deep-linkable URLs, no gallery UI** (`/pano/<id>/` style).
- (m0001) Use off-the-shelf viewer lib (Pannellum or similar); tiler may be basic preset (512px tiles, LOD tiers).
- (m0001) Perf: parallel tile loading **in packs** (not 100k sequential single-tile requests); FOV-driven; don't load more detail than a 4K monitor can resolve.
- (m0001) Verify logic/structure on all three sample sizes before full implementation. Extreme image must not crash anything.
- (m0001) Ask questions when unsure, even trivial ones.
- (m0029) **Approved Option A**: Marzipano viewer + cube-face tile pyramid; custom pure-Python tiler (Pillow only — no Hugin/nona dependency). Original face-size amendment was W/4 (=H/2).
- (m0029) **Rule: monitor `further_instructions.md`** in project root — same authority as user prompts; strikethrough-mark instructions once read. Check for new root files periodically.
- (m0034, from `further_instructions.md`, supersedes W/4): **top-level cube face size = Pannellum convention `8 * ceil(W/π / 8)` px** — "division by 4 over samples, division by pi keeps native pixel data". Verified: matches pannellum/utils/multires/generate.py default exactly. File marked read (strikethrough).
  - Implies per-sample top face: Medium 12,000→3,824 px; Large 19,108→6,088 px; XL 50,956→16,224 px.
- (m0037) Research libs installed in `research/node_modules` (`install_libs.bat`, npm.cmd): pannellum@2.5.7 + marzipano@0.10.2 — read source to confirm APIs before committing.
- (m0089) **Spec approved by user** → proceeding to implementation plan via writing-plans skill. Spec: `plan/design.md` v1.
- (m0042) **Face size snapped UP to next 512 px multiple** (user OK'd, "13k side → 16384 or similar"). Final formula: `face = ceil(W/π / 512) × 512`. Samples: Medium → **4096**, Large → **6144**, XL → **16384** px face. (XL lands exactly on user's example.)

## Resolved questions
- Tile format: **cube-face pyramid** (Option A). Equirect multitile rejected: beyond ~8–16k width it hits GPU single-texture limits; cube faces scale to 65,536 px face in Marzipano's own demo (`demos/cube-multi-res`).
- Viewer lib: **Marzipano** (chosen over Pannellum multires for better FOV-driven HLOD + work-pool concurrency knobs); tiler still emits the Pannellum W/π face convention per user instruction.

## Open questions (in flight)
- Panorama ID scheme: proposed = slugified source filename (`extremely-large-panorama`); "preselected set" = the 3 samples for now. Needs explicit confirmation at design sign-off.

## Research notes (from m0025–m0031, libs installed in research/)
- Pannellum multires: `<level>/<face><row>_<col>.jpg` + `fallback/`, config.json; generator reprojects via Hugin nona (we avoid that dep).
- Marzipano 0.10.2 API: `new Marzipano.Viewer(el, {sceneLimit})`, `ImageUrlSource` (+`fromString('{f}{z}{x}{y}' template)`), `CubeGeometry([{size,tileSize}...])` (coarse→fine), `RectilinearView({yaw,pitch,fov}, limiter)`, `viewer.createScene(...)`. Face order 'fudlrb'.
- Marzipano CubeGeometry hard rules: per level `size % tileSize == 0`; parent/child: `child.size % parent.size == 0` and child tileCount ≡ parent tileCount (×2^k up the chain). → With sizes not all multiples of a common tile px, use **per-level tileSize** keeping grid count constant.
- FOV-driven loading + load concurrency live in TileSearcher/WorkPool (source opts configurable) — satisfies "load in packs". `stage: {progressive: true}` for coarse-to-fine first paint.
- View limiter `traditional(maxResolution, maxVFov, maxHFov)` caps zoom at ~1 source px per device px → matches "don't load more detail than a 4K monitor can resolve"; yaw/pitch/roll clampers available for edge behavior.

## Confirmed library contract (read from installed source, 2026-08-26)
Marzipano `src/geometries/Cube.js`, `views/Rectilinear.js`, `sources/{ImageUrl.js,TileLoader.js}`:

**CubeGeometry level validation** (`_validateWithParentLevel`, Cube.js:377): for each consecutive pair (coarser=parent i-1, finer=child i):
- child.size % parent.size === 0 (sizes double up the chain)
- child.numTiles % parent.numTiles === 0 (grid count doubles; must stay a power-of-two multiple)
- per level: size % tileSize === 0
→ **Final geometry rule:** pick `N0 = smallest power of two ≥ F/512`, tile px `T = F/N0` (≤512, always integer since F=m·512). Levels coarsest→finest: `{size: T·2^k, tileSize: T}` for k=0..log2(N0); top size = F. Every transition is exactly ×2 in both size and tile count → validates cleanly.
  - Medium F=4096: N0=8, T=512 → sizes 512,1024,2048,4096 (tile counts 1,2,4,8)
  - Large  F=6144: N0=16,T=384 → sizes 384,768,...,6144 (counts 1..16)
  - XL     F=16384:N0=32,T=512 → sizes 512,...,16384 (counts 1..32)

**Preview strip = native feature** (`ImageUrl.fromString` opts, ImageUrl.js:143-188): pass `cubeMapPreviewUrl` + `cubeMapPreviewFaceOrder='bdflru'`. For z=0 tiles the source returns `{url, rect:{x:0,y:i/6,w:1,h:1/6}}`; TileLoader crops via `stage.loadImage(url, rect)`. → **Tiler emits ONE `preview.jpg` = six T×T faces stacked vertically in bdflru order (image W=T, H=6T); level z=0 renders from it. No tiles/z0 dir needed.**

**View limiter** (`Rectilinear.js:955-986`):
- `limit.resolution(size)`: minFov = 2·atan(pixelRatio()·height/size) → at max zoom exactly **1 device px per source px**. Pass top face size F as `maxResolution`.
- `limit.traditional(maxResolution, maxVFov, maxHFov)` = composition of resolution + vfov(0,max) + hfov(0,max) + pitch(±π/2). Use this.

**Concurrency / loading**: `ImageUrlSource` opts include `concurrency` (default 4; raise to ~8-16 for "load in packs"), `retryDelay` (default 10000ms), timeout. Progressive coarse-to-fine via stage `{progressive:true}`.

**Face/axis conventions** (Cube.js:37-70, 109-162): faceList order `'fudlrb'`; front = **-z**, up = **+y**; tile row y=0 is the **top** of a face; in-face local plane z=-0.5 with x right / y up before per-face rotation (rotX then rotY, ZXY order). Tiler must mirror these exactly or panoramas render mirrored/rotated.
Equirect mapping used: lon = atan2(v.x, -v.z), lat = asin(v.y); src_px_x = W/2 + lon·W/(2π) (wrap ±π), src_px_y = H/2 − lat·H/π (clamp [0,H]).

**Memory (measured on XL sample)**: full RGB decode peaks **~5.2 GB RSS** (raw ~3.9 GB). Target ceiling 100k×50k ≈ 15 GB raw → full-decode would be ~18-20 GB.
→ **Tiler memory strategy:** never hold a whole-image decode. Per cube face, compute its equirectangular source bounding window, decode just that window (fresh `Image.open` per pass), high-quality resample into the face grid, slice + write tiles, release. Peak ≈ one source window (~1-2 GB XL) + one output face. Scales to ceiling.

## Files created so far
- `plan/decisions.md` (this file) — decision log, DCP timestamps.
- `plan/design.md` — **design spec v1, USER-APPROVED (m0089)** (tiler geometry + reprojection, Marzipano contract usage, viewer/serving, verification gates).
- `plan/2026-08-26-panoviewer-build.md` — implementation plan, Tasks 1–7 (geometry/reprojection/engine/CLI+samples/webroot/viewer.js/e2e gates), self-reviewed; awaiting user approval.
- `scripts/probe_images.py` — image probe tool (dims/MP/ratio/exif; sets MAX_IMAGE_PIXELS=None). Verified on all 3 samples.
- `scripts/probe_lazydecode.py`, `scripts/probe_fulldecode_ram.py` — Pillow lazy-decode + RSS probes (Windows psapi via ctypes, needs `ctypes.wintypes`; GetProcessMemoryInfo lives in psapi.dll).
- `research/install_libs.bat`, `research/package.json`, `research/node_modules/{pannellum,marzipano}`.
- Sample JPGs in project root: `Medium sized panorama.JPG` (12,000×6,000), `Large sized panorama.jpg` (19,108×9,554), `Extremely large panorama.jpg` (50,956×25,478).

## Execution log (inline, executing-plans)
- (Task1) geometry module done; tables re-verified by unit tests. 2 plan bugs fixed during execution: (a) `test_rejects_nonpower_two_growth` table actually PASSED Marzipano rules → replaced with `test_rejects_nondivisible_tile_growth` ([512@128]→[1536@256]: sizes OK, tile counts 4→6 rejected); (b) plan's `validate_levels` used parent tileSize instead of tiles-per-edge (`pn = prev[0]//prev[1]`). All 10 tests PASS.
- (Task2) reproject module done; mapping verified against hand-computed vectors. Plan bug fixed during execution: `dir_to_uv` did NOT normalize its input, so lat=asin(y_raw) was wrong for FACE_DIRS plane points (|v|≠1; front-face window came out ±30° instead of ±45°, u/d windows collapsed to 5px bands). Fix: normalize v inside dir_to_uv (+zero-vector guard → image center); plan file synced. All 18 tests PASS incl. full-width u/d seam-wrap windows.
- (Task3) tiler engine done; synthetic e2e + marker placement pass. Plan bugs fixed during execution: (a) `_WindowedSource.get` referenced undefined `y0y` (→`y0c`) — would have crashed on ANY write_pano call; (b) plan's single-marker test was geometrically wrong at W=256/T=512: the front band is upscaled ~8x vertically, so a ±3-row lat-0 marker spans rows [~235,~281] and topmost-yellow 0.4598 failed the plan's `my/(t-1)≈0.5 ±0.0039` delta → replaced with two-marker test: A (yellow @ lon+45/lat0, ON the f|r edge) asserts right-of-center + row band [0.46t,0.55t]; B (red @ lon+20/lat+20, interior) asserts centroid ≈(0.683t, 0.290t). Bounds probe-verified before locking (face rows are linear in tan(lat), not lat — a naive estimate missed by ~14px); the pair catches pole-swap AND vertical mirror. Full suite: 31 tests PASS (geometry 10 + reproject 18 + engine 3).

- (Task4) CLI + all three samples tiled; XL RSS gate PASSED after memory rework. Run history: v1 (full-decode engine) XL peakRSS **16,606 MB** FAIL; v3 (`.npy` mmap tiling) XL **6,710 MB** — still high because `_empty_working_set()` was a silent no-op (psapi.EmptyWorkingSet rejects the `GetCurrentProcess` pseudo-handle; needs `OpenProcess(PROCESS_SET_QUOTA=0x100)` with proper ctypes argtypes/restypes). Final engine: decode once via `_EvictingReader` (EWSet every 32 MB read) → extract row-bands to `.npy` with EWSet between bands; tiling reads windows from the mmap'd array, renders/slices/frees per face. EWS pages the modified decoded frame out to pagefile, so WS after each trim is only ~3–7 MB (that's why in-run `_dbg` checkpoints read tiny — they fire right after an EWSet; true peaks must be sampled externally or via the process's own high-water tracker). FINAL NUMBERS: Medium peakRSS **358 MB** / 170 s; Large **673 MB** / 331 s (internal GPMI high-water); XL ≈ **2.5 GB** (external Get-Process sampling, max 2,544 MB across the run — internal print lost to broken pipe because the orphan-launch watchdog closed early) / ~2,400 s. All ≪ 5,200 MB hard limit and at/under the ~2,600 MB target. `check_layout.py` OK for all ids; file counts Medium 507 / Large 2,043 / XL 8,187 (preview+json+index + Σ 6·n² per level). Full suite still 31 PASS. Scaling note: for a 100k×50k source Pass A peak stays ~one band window (+pagefile churn), tiling pass is O(window+face) — flat in image size.
- (ops note) `scripts/watch_rss.ps1` + `research/launch_xl.bat`: orphan-launch pattern (`Start-Process -WindowStyle Hidden powershell ... ; exit`) so the tiler survives watchdog death; stdout to a log file, polling via Get-Process WorkingSet64. Learned: `-RedirectStandardOutput` pipes die with their parent — prefer `StandardOutputFileName`.
- (Task7) E2E verification gates — ALL PASS. Browser checks against `python scripts/serve.py` on :8765 (Playwright + CDP):
  - **Rendering, all samples**: Medium & Large render real content (screenshot std≈43 vs blank ≈0; `pano-front-75.jpg`); XL renders (`xl-maxzoom-front.jpg`, std 19.1). Preview-strip first paint instant; zero failed tile requests in any session (only console error = favicon.ico 404, cosmetic). One transient headless-Chrome "Could not get WebGL context" after repeated XL loads — recovered on plain retry (env resource limit, not app bug; viewer's designed error path showed the failure cleanly instead of hanging).
  - **Density gate (max zoom ≈ 1 source px / device px)**: measured max-zoom fov vs limiter theory `2·atan(dpr·h/F)`: XL desktop dpr=1 h≈746 → floor 8.52°, observed **8.5°** ✓; phone dpr=3 h=844 → floor **17.58°**, observed clamp at **17.6°** ✓ (limiter correctly adapts to devicePixelRatio).
  - **Parallel packs + FOV-driven loading**: resource-timing concurrency analysis shows maxConcurrent = **12 in flight simultaneously** (all samples); XL loads only ~44–100 of 8,184 tile files for a given view (<1.3%) — never sequential single tiles, never over-fetches the pyramid.
  - **Seam/pole continuity** (`research/check_seams.py`, objective pixel analysis): f|r face boundary at yaw=45 → per-channel median step across boundary R5.9 G4.9 B4.5 (of 255) vs 10.2 baseline adjacent-pixel diff away from boundaries — NO brightness discontinuity. North-pole view (pitch=89, u-face all-longitude wrap): max local gradient spike only 1.25× median content gradient → no tile-grid step lines.
  - **Phone (390×844 dpr3, iPhone UA, CDP touch)**: canvas backing store = 1170px = 390×3 ✓ stage sizes correctly on resize; one-finger swipe yaw 0→**12.51°**; two-finger pinch-out fov 45→**17.6°** (hit density floor); debounced URL write-back produced shareable deep link `?yaw=12.51&pitch=0.00&fov=17.6` ✓ full touch interactivity proven.
  - Artifacts: root-level screenshots `pano-front-75.jpg`, `xl-maxzoom-front.jpg`, `xl-seam-yaw45.jpg`, `xl-pole-up.jpg`; analysis script `research/check_seams.py`.
  - **ALL SEVEN TASKS COMPLETE.** Full test suite 31 PASS. Remaining optional work (not required): real-GPU browser pass for final visual sign-off, favicon.ico to silence the one console 404, CF Pages deploy config when wanted.
- (Task 4/7 re-verification, 2026-08-31) Fixed RSS measurement and re-ran all three samples with the final engine. Root cause of bad numbers: on this Windows build `EmptyWorkingSet()` **resets** `PeakWorkingSetSize` down to the post-eviction working set (research/probe_rss4.py: ~3 GB touched allocation → peak 3,086 MB; after EWSet WorkingSet ≈1.5 MB). So an end-of-run GPMI read reports only ~9 MB (post-final-EWSet), and earlier "≥2.5 GB" figures came from external polling of a superseded run. Also confirmed `PROCESS_MEMORY_COUNTERS.PageFaultCount` is a PAGE COUNT, not bytes (struct reads that treated it as SIZE_T were misaligned/garbage). Fix: `engine._sample_peak_mb()` / `peak_mb()` sample PeakWS **before every EWSet** plus at write_pano start/end and keep the max → true process peak reported as `meta['peakRSS_MB']` in tile_pano.py's summary. FINAL NUMBERS (supersede earlier entries): Medium **310 MB** / 123.6 s; Large **269 MB** / 279.8 s; XL **1,166 MB** / 2,005.8 s — all far under the ~2,600 MB target and the ~5,200 MB full-decode baseline. check_layout OK ×3 (file counts unchanged: 507/2,043/8,187); full suite still 31 PASS. Fresh browser re-render of the regenerated tiles (research/recheck_render.py): XL + Medium both RENDERED (canvas std ≈71 vs blank≈0), zero console errors; server auto-stopped with no orphans (Windows has no subprocess SIGINT — use terminate/kill). Phase checkpoints: research/xl_rss_v5.tsv (~92 successful EWSet trims, post-trim WS 3–7 MB). Root cleaned of stray run logs (moved to research/).
- (Final polish, 2026-08-31) Closed two `ResourceWarning` leaks surfaced by the post-completion test pass: `_decode_to_npy` now closes the source file handle it wraps in `_EvictingReader` itself (`img.close()` does not close caller-supplied fp — Pillow only owns handles it opened), and `test_engine.py` uses `with` blocks for index.html/preview.jpg opens. Suite re-run with `-W error::ResourceWarning`: 31/31 PASS, zero warnings. smoke_serve.py green (200s on /pano/medium-sized-panorama/ + marzipano.js), server self-terminated.
- (Cleanup + README, 2026-09-01) User asked to clean the project mess and document everything. **Moved** 43 one-shot dev artifacts into `research/dev/` (probe_*.py/ps1/bat scripts, check_kernel*, inspect_marzipano(2), parse_choco/parse_sf/dump_dll_exports/turbojpeg_probe, all xl_run*/xl_rss* logs & tsvs, probe txt outputs, _tob_test.jpg, recheck_*.jpg verification shots). **Deleted:** `research/nona_test` (3.9 GB Hugin TIF comparison outputs — regenerable via try_nona.py + vendor/hugin), `research/tj/`, `research/hugin_dl/` + `dl_test/` (~140 MB download leftovers), `research/lib/turbojpeg.dll` (dead end). **Moved** root-level verification screenshots (`pano-front-75.jpg`, `xl-maxzoom-front.jpg`, `xl-seam-yaw45.jpg`, `xl-pole-up.jpg`) into `research/`. **Kept:** `vendor/hugin` (128 MB, needed to re-run the nona cross-check), `research/node_modules` + package files + install_libs.bat (vendoring source of truth), reusable verifiers `check_seams.py` / `recheck_render.py` / `try_nona.py` / `cmp_nona.py` + cmp_*.png. Result: root = plan/ research/ scripts/ tests/ vendor/ webroot/ + user files only; research/ ~4.1 GB → **9 MB**. **Created root `README.md`:** requirements, quickstart, tiler CLI + flat-memory strategy note + measured performance table (310/269/**1,166** MB peak RSS; 507/2,043/8,187 files; ~2/4.7/33 min), serve.py + viewer usage with deep-link params and density floors (~8.5° desktop / ~17.6° phone dpr3), full layout tree (incl. research/dev description), verification commands, add-a-panorama workflow, Cloudflare Pages deploy note (webroot is plain static).

- (Task7 addendum - URL convention deep-dive + pitch fix, 2026-09-01) Deep links were only spot-checked before; pinned them down rigorously with a color-coded synthetic pano (`research/syn_conv.py`: RGB encodes lon/lat per pixel -> tiled with the real engine to `webroot/pano/syn-check/`, Playwright screenshots at ?yaw/?pitch, decode center pixel). Findings: (1) **viewed_lon = yaw** (errors <=2.5 deg = JPEG/resample noise on a 0.3 deg/px gradient); seam rows at yaw +/-170 and 180 are monotonic and correctly ordered (`research/inspect_y180.py`). (2) **Marzipano's native pitch is INVERTED vs its own docs**: ?pitch=+30 looked at lat -30. Proved three independent ways: synthetic B-channel decode; source `src/views/Rectilinear.js` coordinatesToScreen ray uses y = -sin(pitch) while the doc comment claims "pitch > 0 rotates upwards" (their doc bug); and preview-band analysis of syn-check proving OUR tiles are correct (u band meanB~203 -> lat +53 deg north, d ~ -55, l/r R=63/190 -> +/-90 deg) so the inversion is Marzipano's, not the tiler's. **Fix:** `webroot/app/viewer.js` now negates pitch at BOTH url boundaries (load + debounced write-back), yaw untouched -> deep-link contract: ?yaw = longitude of view center (east +), ?pitch = latitude (north/up +). Verified by `research/verify_pitch_fix.py`: ?yaw=45&pitch=+30 -> rendered lat +30.7, pitch=-30 -> -30.0, PASS. README deep-link line updated with the lon/lat semantics. Follow-up finding: `limit.traditional(F, 75deg, 120deg)` = compose(resolution(minFov from below), vfov(0,75) hard cap, hfov(0,120 aspect-converted), pitch +-90) — so ?fov requests above 75 are silently clamped to 75 (observed: fov=90 -> 75.0 in URL after boot); effective deep-link fov range is [density floor, 75]. viewer.js qnum now clamps fov input to [20, 75] instead of [30, 120]; write-back round-trip verified with an actual drag (URL pitch == rendered center lat within ~1.2 deg).

- (2026-09-01) Re-verified the hugin/nona engine end-to-end after workspace cleanup: tile_pano.py with --engine hugin on Medium -> nona 6.5 s (vs ~130 s python), child peak ~282 MB, check_layout OK, preview bands MAD <= 0.01 vs python-engine output (no mirror/offset). Test dir removed afterwards.

- (2026-09-01) README dual-engine update. Fresh hugin benchmarks (this machine): Large 22.7 s / child peak ~679 MB; XL 147.9 s (~2.5 min) / child peak ~4751 MB (nona child itself 118 s); Medium 8.4 s / 282 MB (prior). Bench runs used --out _bench, deleted after. README now documents --engine {python,hugin} with trade-off table + per-sample benchmark rows for both engines; vendor/hugin noted as required only in hugin mode.

- (2026-09-01) **Python-engine speed pass** (user asked "any more optimisations without increasing memory"; approved implementing top candidates on the smaller samples first). Changes: (1) `engine.py` — replaced per-level `_write_level_tiles` + separate `_write_preview` with `_write_pyramid`: each face is rendered from source ONCE at the top level, then every coarser tile level AND the T×T preview band are exact /2 PIL-BOX chains of it (`_half`; verified = 2×2 area mean ±1 LSB rounding). Same pyramid scheme as the hugin/nona engine; also cuts .npy page-in traffic ~5x (one render pass instead of one per level). Peak memory unchanged (still one source window + one S² face). (2) `reproject.py` cubic path: float32 accumulators + f32 kernel evals (weights ≤ ⅔, wsum≈1 → |acc| near 0..255; NEP50 keeps f32×u8 in f32, no temp upcast); int fast-path in `to_window` (skips rint/astype round-trip on the 4×4 tap indices); `lx2` hoisted out of the strip loop. Marker math untouched (`tests/test_reproject.py` 18 PASS). A/B (this machine; shadow copy of pre-change code under plan/.bench_old/, runner run_bench.py, compare_ab.py): Medium **125.5 s → 68.1 s (1.84×)**, Large **287.2 s → 153.8 s (1.87×)**; peak RSS identical (310 / 269 MB) and file counts identical (507 / 2,043). Old-code runs reproduced the documented baseline (123.6/279.8 s, same peaks) → machine stable. Pixel diff old-vs-new: top level max Δ ≤ 5 (f32 rounding + JPEG re-encode only); coarser levels differ BY DESIGN (cubic-then-box vs direct per-level re-render): mean Δ ≈ 1–3/255, edge maxima up to ~172 at coarsest z — visually fine, matches hugin pyramid behavior. Full suite 31 PASS in 2.2 s. XL expected ≈ 19 min (was 2,005.8 s); to be confirmed on next full run.

## DCP compression log
Append an entry here whenever context is compressed: timestamp, block IDs (bN/mNNNN), what was dropped and why. Keeps this file the durable record after compaction. Timestamps UTC.

- (created 2026-08-26) Initial creation — no compressions yet. Blocks in use: m0001–m0014 raw (uncompressed).
- (2026-08-29, this session) Compressed blocks **b6** ("plan Tasks 5-7 authored + vectorized-reproject cleanup"), **b7** ("Task 2 plan finalization + verified cubic kernel") and **b8** ("Tasks 1-2 executed & passing; user chose inline execution"). Dropped: plan-authoring iterations, FFT ground-truth scratch for the cubic kernel (research/check_kernel*.py), Tasks 1/2 run transcripts. Kept in the blocks' summaries: exact Marzipano API contract (mirrored in "Confirmed library contract" above), N0/T level rule, bdflru preview-strip convention, verified `_cubic_w` closed form + measured downsample ratios (side ~0.6-1.0x cubic, u/d ~31-50x nearest at top level), Task 1/2 execution fix log (in Execution log above).
- (2026-08-26T10:39Z) Compressed raw range **m0001→m0032 into block b1** `[Compressed conversation section]` ("Panoviewer brainstorming & library research", 32 msgs). Dropped: verbatim Q&A turns, full file-read dumps of pannellum/marzipano sources (findings distilled into Research notes above), probe tool output text. Kept in summary: user rules/constraints, sample table + toolchain, all decisions m0013–m0034, library API findings, Option A architecture outline. Raw m0033+ remain uncompressed (further_instructions.md read & marked).
- (2026-08-26T11:49Z) Compressed raw range **m0048→m0077 into block b2** ("Marzipano API verification + tiler memory probing", 30 msgs). Dropped: marzipano source file dumps (Cube.js/Rectilinear.js/ImageUrl.js), iterative probe scripts + failing runs, RAM-probe outputs. Kept in summary and now durably in "Confirmed library contract" section above: exact CubeGeometry validation rules → N0/T geometry rule, native preview-strip mechanism, limiter semantics, concurrency opts, face-axis conventions; measured XL full-decode peak ~5219 MB RSS → per-face windowed reprojection decision. Also this evening: design spec written to `plan/design.md` (self-reviewed).
- (2026-08-26, post-m0094) User **approved** the spec (m0089). Compressed raw range m0078→m0087 into block **b3** ("Spec written, self-reviewed & approved", 10 msgs): dropped = full design.md write + edit echoes (durable in `plan/design.md`); kept = file pointers + approval status. Next: invoke writing-plans skill.
- (2026-08-27) Writing-plans session: implementation plan authored at **`plan/2026-08-26-panoviewer-build.md`** — Tasks 1–7 + self-review notes, no placeholders (verified by marker scan). Key correction during authoring: the draft cubic resampling kernel in Task 2 was mathematically wrong; replaced with verified closed form w(a)=½a³−a²+⅔ for a≤1, (2−a)³/6 for 1<a<2 (ground truth via FFT box-convolution of unit square; render normalizes by weight-sum so only kernel shape matters). Measured `downsample_ratio_for`: side faces ≈0.93–0.99 at sample top levels → cubic; up/down faces ≈47–50 → nearest (intended). Compressed m0135→m0169 into block **b7** ("Task 2 plan cleanup + kernel fix"): dropped = fragmented draft render_face_into iterations, check_kernel*.py probe runs.
- (2026-08-29) Compressed the Tasks 3–4 execution history into active block **b11** (sub-sections b6–b10): dropped = Task-3/Task-4 plan re-reads, y0y fix + marker-test iteration details (durable in Execution log above), v2/v3 engine diffs, all research/probe_*.py probe runs and failed XL run transcripts. Kept in the block: final module APIs/files, per-run-version RSS numbers, the EWSet root-cause chain, memory-strategy decision. Task 4 then COMPLETED this session (see Execution log): final Medium/Large/XL re-runs + layout checks.

(m0486) User re-read further_instructions.md request: file unchanged; confirmed KEEP face_px multiple-of-512 rounding (vs strict Pannellum 8*ceil(W/pi/8)); the Read-and-applied note in that file was corrected to state actual behavior (Medium 4096 = +7.1% over native, Large 6144, XL 16384). No code change.
- (2026-08-29, end-of-session) Compressed the Task 7 verification tail (pole/seam objective analysis, phone CDP touch test, cleanup) into a new active block. Dropped: raw tool transcripts of screenshot captures + PIL checks (findings now in Execution log Task7 entry above). Kept in summary: all measured gate values + final project state.
- (2026-09-01) Compressed the workspace-cleanup + README session (raw m0826→m0NNN, after block b15) into a new active block **b16** ("Workspace cleanup + README"). Dropped: directory-size measurement iterations (incl. a bad "research 27 MB node_modules" reading — actual npm tree is ~3.8 MB), PowerShell quoting/array-interpolation failures in Move-Item, per-file move lists (durable in Execution log above). Kept in summary: final layout + footprint, moved/deleted/kept classification, README.md content map, the U+FFFD corruption repair on line 113.
- (2026-09-01) Compressed the post-Task-7 deep-link-semantics session (37 msgs) into a new active block. Dropped: NCC cross-correlation iterations in research/find_center.py, failed heredoc attempts, intermediate probe outputs. Kept in summary: syn_conv.py method + all decisive probes; the Marzipano pitch doc-bug (Rectilinear.js coordinatesToScreen y=-sin(pitch)); viewer.js fix (?pitch negated at both URL boundaries -> ?yaw=lon east+, ?pitch=lat north+); fov cap [20,75] from limit.traditional vfov 75; verification via research/verify_pitch_fix.py + verify_writeback.py (all PASS). Files: webroot/app/viewer.js modified; README.md deep-link line updated.
- (2026-09-01) Compressed the python-tiler optimization survey (full source reads + XL cost model, pre-implementation) into active block **b1**. Dropped: verbatim dumps of engine.py/reproject.py/geometry.py/tile_pano.py (durable in code). Kept: pipeline facts (Pass A _decode_to_npy/_EvictingReader, Pass B per-level render), cost model (~2.15 Gpx rendered at full trig+gather cost on XL; top level 1.61 Gpx + ~0.54 Gpx coarser), ranked candidate list that became the speed pass above.

- (2026-12-09, owner round 23) Zoom law ruling (Skyworks site owner): zoom percent is defined as 50deg / fov * 100 (fov 50 = 100 percent). fov clamp 12.5..90 deg replaces limit.traditional() - the density cap's floor moved with each device's pixel count, so the stated 400 percent cap would mean different zooms on different screens. 400 percent cap = fov 12.5. Wheel zoom anchored at the cursor (controls.scrollZoom:false + screenToCoordinates drift correction); buttons step 1.25x, wheel step 1.15x. Base view no-params open = ?yaw=154.81&pitch=-3.04&fov=20 (owner-picked showcase view); Home tweens there (easeInOutCubic, reduced-motion jumps). In-view controls (info/fullscreen/Home/zoom buttons/live counter) are built by viewer.js - the pipeline stub page stays untouched. Info panel copy states the coverage honesty: the source photo covers 360 x 150 degrees, the overhead cap is computer-filled as a separate step. Fullscreen animates the stage with cubic-bezier(.65,0,.35,1). Live A/B proof + lanes: Skyworks repo (vitest 421 / playwright 495 / lhci x2) green pre-deploy; site byte-mirror re-pinned (viewer.js 1fa85eb1.., style.css 8502e314..).
- (2026-12-09, owner round 24) Zoom law amendment: the shipped 400%/fov-12.5 cap sat BELOW the old density cap's deepest zoom (~fov 4.3 on desktop) - owner caught it live. New cap 12.5x = fov 4.0 (deeper than the old cap was on every device); the readout is a multiplier (2.5x), not a percentage. Fullscreen: the view expands/contracts via pure-scale keyframes, no opacity fade. Info panel: dropped the copy the host page already carries (privacy line lives only on the page). Privacy extension (owner red-line annotation on the master photo): sunset-2165 privacy region switched from the lat -90..-35 nadir cap to a boundaryByLon skyline line (15 vertices, lat -12.9..+6.5, read off the owner's annotated master with a ~0.5deg upward safety bias): everything below the line blurred 96x down to the nadir, everything above stays original. publish_prep gains _process_boundary (per-column feathered fill) + boundary_lat_at; stamp labels by tile centre with the same line math; retires round 20 distant-sharp scope below the skyline; site privacy-note copy recut.
- (2026-12-09, owner round 25 + incident) ROUND-24 TILING INCIDENT: the round-24 re-tile used the WRONG master - the repo test sample 'Extremely large panorama.jpg' (50956x25478) is a different panorama (owner identified it as the Lake Jindabyne sample; matches webroot/pano/dang-these-mountains-are-blue). The real processed master lived at the repo root as sunset-2165-processed.jpg (50948x25474 - the deployed pano.json src name/size); a 'processed*' filter missed it and the new --out name silently OVERWROTE it. Consequence: live production served Jindabyne tiles (stamped) from deploy 93f27bc6. Owner supplied the true master: 'D:\Pictures\Sorted folder\Panoramas\glenfield sunset 1.3gp.jpg' (50948x25474). Fix (round 25): reprocess from the true master; LESSONS: (1) verify the source identity BEFORE a re-tile (render/inspect one tile or preview band from the new processed file before stamping 8k files); (2) never overwrite the processed master path - write re-tile outputs to a new name; (3) the old good trees remain recoverable from prior Pages deployments (cfc0bcbf hosted the intact round-23 tree). Also round 25 rulings: boundary follows the near skyline in EVERY longitude sector (never below lat -1.5; owner viewer-view confirmation that the red line covers the residential band), blur reconstruction smoothed (gaussian-at-small-scale + bicubic return - the 96x BOX facets had stretched into flat slab mosaics in the low-pitch zones), max zoom extended to 25x = fov 2.0.
- (2026-12-09, owner round 26) PRIVACY LADDER + MILITARY BLACKOUTS. Owner's ruling: the
  round-25 flat skyline blur over-blurred the far band. New ladder (drawn on the owner's
  viewer screenshot, read back with scripts/boundary_measure.py): above the RED line the
  photo is original ("too far to show anything"); RED..YELLOW gets a lighter 24x blur
  ("distance has already reduced quality, blur can be less intensive"); below YELLOW the
  full 96x blur stays exactly as now. Extracted floors: red -19.6, yellow -31.9 at the
  deepest longitudes; outside the drawn sector (lon -92..35) both lines ride the round-25
  skyline curve so behaviour there is unchanged. Method lesson: the red line the owner
  RE-DREW this round is the authority - the round-24 git line (dip -12.9) was a broken
  digitisation and was NOT restored.
  MILITARY NO-PHOTO ZONES: two facility complexes (owner: Holsworthy airfield + camp,
  satellite picture supplied) must be FULLY BLACK - blur is never enough. Blackout boxes
  (master contract coords): lon -156.5..-149.5 lat -2.5..+0.6 (airfield incl. its SE
  clearing/depot) and lon -142.5..-133.5 lat -3.0..+0.6 (camp complex incl. its east
  clearings). Placement method: bright-cluster detection in the TRUE master + visual
  match with the satellite picture - NOT the military screenshot's projection: a nearly
  flat skyline cannot anchor yaw, and the boundary_measure fit drifted ~6-9deg in lon
  there (its lat/fov part was fine). Civilian whites at lon ~132 (city towers), ~158-166
  (warehouse/intermodal roofs) and the lon ~171 quarry were found by the same detector
  and deliberately NOT blacked out - only the two matched facility clusters are.
  Process order: blackouts are applied after all blur fills (black always wins); hard
  edges on purpose; blackout-centred tiles carry no stamp at all. Verified live-tree
  witnesses: b16_23/b16_24 (airfield) and b16_29/b16_30 (camp) centre windows 100% black,
  every stamp counter 0; b17_23 just below the airfield box keeps the privacy label and
  the deep blur (ladder continues around the sites).

- (2026-12-09, owner round 27) SINGLE CIRCLE-LINE RULING + DRAWN-SIZE BLACKOUTS + owner_marks tool + stamp corner rule. Owner ruling (literal): "make a script that sees the red squares and blacks them out, and finds the series of red circles, connects them left to right (+ horizontal finish to the boarder) and blurs everything below that line. And use that modified image as the bassis for the panorama for the site." The round-26 sharp/light/deep ladder is retired ("this blur is not remotely correct. At no point does the blur reach up that high") and the round-26 blackout boxes are retired ("2x larger than what they should be"). New authority: the owner's annotation ON the full panorama frame - direct mapping lon = x/W*360-180, lat = 90 - y/H*180 (boundary_measure.py stays for viewer-screenshot annotations only; the round-24 git boundary line stays retired: broken digitisation, never restore).
  MARKS: 19 confirmed circles (the owner struck the lon +129.24 mark this round: "join the adjacent dots"), floor -32.58 crown -11.52; line = circles left-to-right + horizontal finishes at -180/+180. 2 drawn red squares = blackout rects at EXACTLY the drawn size: lon -139.5..-136.26 lat -1.08..0.0 and lon -127.44..-121.86 lat -0.72..+0.18. Method: strict pen-red mask candidates (r>120, g<90, b<90, r-g>55, r-b>45; squares w>=14, 4<=h<=14, w>=2.2h; dots <=18px) + owner visual confirmation; rejected marks were warm-toned scene content (sunlit roads lon -19..-14, tan streaks lon +118.8..+163, high mark lon -128.4/lat -8.3, noise lon -27.4) + the red lens-flare zone near the sun. Re-derive lines/squares only from a NEW owner annotation.
  TOOLING: scripts/owner_marks.py - candidates() (sees marks in an annotated full frame + review grid) and build_spec() (confirmed record -> spec JSON). scripts/publish_specs/sunset-2165-marks.json is the confirmed record; gate tests/test_owner_marks.py proves shipped sunset-2165.json == build_spec(marks) and candidates() recovers drawn marks from a synthetic busy frame. Candidates are candidates - scene reds can pass any mask, so the confirmed record governs the spec.
  STAMP CORNER RULE (round 27): the drawn squares are small and touch only the stamp corner of the tiles just above them; a mark painted over a no-photo zone misrepresents it. stamp.stampbox_latlon computes each tile's 210x30 stamp-box centre; a tile whose stamp-box centre falls inside a blackout is not stamped at all (round-26 blackout-centre rule unchanged). Tree effect: exactly 3 z5 tiles (l15_3/4/5 above the camp square) skip their marks; their black bands measure 100% black with stamp counters 0.
  GATES: shipped-spec witness re-cut to a vertex-exact pin (21 vertices + 2 exact boxes; witnessed red-first against the old ladder spec); TestStampboxBlackoutR27 red-first; suite 72/72.
  TREE: rebuilt from the TRUE master with NEW processed filename sunset-2165-processed-r27.jpg; 8187 files, 8190 tiles, 8187 stamped (3 stamp-corner skips). z5 measurements: all 6 blackout core windows 100% pure black; ground bands directly below each square 0% black mean luma 62.9-67.4 (teeth against oversized boxes); sharp witnesses f17_20 1074/5.65/2.81, r16_16 1073/7.03/3.69 (was 96x-blurred in round 26 - the blur-too-high fix, proven on the same tile), near-line sharp r25_16 (0.06deg above line) 969/3.50/1.86; blur witnesses l23_24 813/0.24/0.59, f22_16 808/0.47/0.54 (1.1deg below line), d16_16 818/0.69/0.33.


== ROUND 29 (2026-12-10): tiler CULL pass + sha256 manifest - deep cells stop storing tiles above z3 ==
OWNER RULING: "anything after the lowest quality tier is redundant for blurred regions - useless
bandwidth + file counts." The site side now keeps the tree in a private Cloudflare R2 bucket served
by a Pages Function (URLs unchanged); this repo provides the cull + manifest that make the bucket small.
RULES IMPLEMENTED:
- A cell is DEEP when all four corners (stamp.cell_latlon face rays at dx,dy in {0,1}) sit below the
  privacy line at their own corner longitudes (publish_prep.boundary_lat_at). Deep cells keep tiles
  for z <= keepLevel (3) and lose every tile above it - the served ancestor covers them: z5 deep ->
  nearest kept z4/z3 rendition (blur blocks are already far below tile-px at those tiers; e2e gates
  re-measured at the served tiers prove blur stays blur: ancestor d16 max 4.82 vs z3 sharp floor 8.63).
- Straddling/sharp cells keep EVERY level (real photographic detail must never be culled).
- cull.py matches zoom grids by FACE SIZE (entry size == tilePx * 2^z): meta carries an extra z0
  levels entry - position-based mapping is an off-by-one (witnessed: first run culled 586 wrong tiles;
  golden 2479 = z4 479 + z5 2000 caught it; planted bad-grid test now refuses loud instead of guessing).
- Band-only specs (no boundaryByLon region): cull pass inert (skip + no manifest) - keeps the old CLI
  wiring tests green without weakening them. Multiple boundary regions: refused (ambiguous).
- pano.json gains a cull block {keepLevels, boundaryByLon}; manifests/<id>.json lists every kept tile
  {key, bytes, sha256} sorted - it drives the site's R2 diff-sync (planSync) and the e2e/live byte gates.
- tile_pano order: writer -> CULL -> stamp (stamps see the kept tree; stamp-skip rule unchanged) ->
  manifest (hashes post-stamp bytes). --cull-keep-level (default 3), --no-cull to disable.
MEASURED: real tree cull removed 2,479 (z4 479 + z5 2000), tree 5,705 tiles + trio = 5,708 files,
manifest 5,705 objects (z4 1057 kept, z5 4144 kept). JS/Python cull parity pinned by goldens 479/2000
(site tests/pano-tile-path.test.ts). Viewer suite 77/77 (cull gates 5 new: truth tables hand-computed,
band-skip, bad-grid refusal, tree-removal exactness, manifest identity).
LESSONS: grid n must come from the engine law (face = tilePx*2^z), never from list position; cull runs
BEFORE stamp or manifest hashes lie about bytes that change; the site's privacy gates had to be
re-pinned at the SERVED tier after culling (a z5 URL returning z3 bytes needs z3-scale thresholds -
measured with margins in the site e2e comments).


== ROUND 30 (2026-12-10): full-tree ship - ancestor serving is dead ==
OWNER REPORT (live site): blurred zone showed duplicated tiles at 3x zoom. Root cause: the
round-29 design - cull.py deleted deep z4/z5 tiles and the site Function served the nearest
kept ancestor on request. 16 z5 cells share one z3 ancestor, so the ancestor image painted
once per quad cell: duplication. The tile BYTES were gated (manifest sha/bytes); the
GEOMETRY was never gated. Lesson: a serving fallback must be proven in pixels, not in bytes.
RULING (owner): restore the full tree. tile_pano runs --no-cull for the shipped site;
manifest keepLevels null reports the whole-tree state honestly. The site Function now serves
exact or 404 only. cull.py stays for file-count-bound static hosting; NEVER pair culling
with ancestor serving.
VIEWER CHANGES: tile_pano writes the manifest on EVERY run (the site's R2 sync is
manifest-driven - a missing manifest silently starves it); write_manifest tolerates spec=None
(boundary null). test_cull TestCliManifestWiring added red-first (witnessed: --no-cull run
wrote no manifest; after the fix 80/80 viewer suite green).
RE-TILE WITNESS: --no-cull run from sunset-2165-processed-r27.jpg: 8,184 tiles + trio = 8,187
files, stamped 8,187, culled 0, manifest 8,184 objects. The site e2e privacy witnesses
(round-27 z5 measurements: sharp f17_20 1074/5.65/2.81 etc., blur caps 1.2/1.0) passed
UNCHANGED against the re-rendered tree - the pipeline is deterministic end to end.

