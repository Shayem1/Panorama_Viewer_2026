# Panoviewer — Design Spec (v1)

Date: 2026-08-26 · Status: all sections approved verbally (tiler §4 = design §1; viewer/serving §5–6 = §2+§3) → **pending final user review of this doc**.
Companion files: `plan/decisions.md` (decision log), sample images in project root.

## 1. Purpose & scope

Local-first web app + Python tiler for interactive viewing of **very large equirectangular panoramas** (samples up to 50,956×25,478 px; must scale to ≥100k×50k). Desktop + phone. File layout stays Cloudflare-deployable (pure static files) though CF deployment is out of scope for now.

Hard requirements (user):
- Off-the-shelf viewer lib → **Marzipano 0.10.2** (vendored, MIT/Apache-2.0).
- Deliberate format decision: **cubemap-face tile pyramid** (not equirect multitile — GPU single-texture limits kill that past ~8–16k px width; Marzipano's own cube demo runs 65,536-px faces in production).
- Parallel tile loading **in packs** (work-pool concurrency), FOV-driven, never more detail than a 4K monitor can resolve.
- Tiler must not crash on the extreme sample; verify logic on all three samples before full build-out.

## 2. Inputs / samples

| file | dims | notes |
|---|---|---|
| Medium sized panorama.JPG | 12,000×6,000 | MPO variant JPEG |
| Large sized panorama.jpg | 19,108×9,554 | trips Pillow DecompressionBomb guard (raise `MAX_IMAGE_PIXELS`) |
| Extremely large panorama.jpg | 50,956×25,478 | ~1.3 GPixel; full RGB decode ≈ 5.2 GB RSS peak (measured) |

All 2:1 equirectangular, EXIF orientation=1. Panorama id = slugified filename (`extremely-large-panorama`). Deep-linkable per-pano URLs `/pano/<id>/`, **no gallery UI**.

## 3. Architecture (Option A — approved)

```
source.jpg ──► scripts/tile_pano.py ──► webroot/pano/<id>/{index.html, pano.json, preview.jpg, tiles/z1../}
                                                        │
webroot/app/{viewer.js, style.css, lib/marzipano.*} ◄──┘ (vendored Marzipano)
served by scripts/serve.py (threaded static server, dev only) → browser viewer (Marzipano HLOD cube scene)
```

## 4. Tiler (`scripts/tile_pano.py`, pure Python + Pillow)

### 4.1 Face sizing & level geometry
- Top face size: `F = ceil(W/π / 512) × 512` (Pannellum W/π convention per user instruction, snapped up to a 512-px multiple): Medium **4096**, Large **6144**, XL **16384**.
- Marzipano `CubeGeometry` validation (confirmed from source): each level `size % tileSize == 0`; consecutive levels: finer.size % coarser.size == 0 and finer.numTiles % coarser.numTiles == 0.
- Rule that always validates: `N0 = smallest power of two ≥ F/512`, tile px `T = F/N0`. Levels coarsest→finest (Marzipano order): `{size: T·2^k, tileSize: T}` for k = 0..log2(N0).
  - Medium: N0=8, T=512 → sizes 512/1024/2048/4096 (tiles per edge 1/2/4/8)
  - Large:  N0=16, T=384 → sizes 384…6144 (1…16)
  - XL:     N0=32, T=512 → sizes 512…16384 (1…32)
- z=0 level renders from the preview strip (§4.5), so tile **files** exist only for k≥1 dirs `tiles/z<k>/`.

### 4.2 Reprojection math (correctness core — mirror Marzipano exactly)
Per output face, per pixel: build unit direction vector in face-local plane (z=-0.5 convention, x right / y up; tile row y=0 = **top** of face), apply per-face rotation to world axes where **front = -z, up = +y**, then:
- `lon = atan2(v.x, -v.z)`, `lat = asin(v.y)`
- src x = W/2 + lon·W/(2π), wrapped ±π; src y = H/2 − lat·H/π, clamped [0,H]

Resample with high-quality filtering (area-weighted over a small neighborhood in direction space ≈ Lanczos on the sphere) — no naive point lookup. Cube corners (~41° off-axis, worst stretch) and poles handled by the same mapping; top/bottom faces square at F×F.

### 4.3 Memory strategy (measured constraint)
Full XL decode = ~5.2 GB RSS; 100k×50k target ≈ 18–20 GB → **never hold a whole-image decode.** For each face, compute its equirectangular source bounding window, fresh `Image.open` per pass over just that window (Pillow lazy JPEG band-decode), resample into the F×F grid, slice tiles, write JPEG q≈85, release. Peak ≈ one source window (~1–2 GB on XL) + one output face.

### 4.4 Output layout
```
webroot/pano/<id>/
  index.html          # stub: <div id="viewer"> + loads ../../app/viewer.js?pano=. (relative)
  pano.json           # {id, src:{file,width,height}, faces:"fudlrb", tilePx:T,
                      #   levels:[{size,tileCount} ...coarse→fine], previewFaceOrder:"bdflru"}
  preview.jpg         # W=T, H=6T — six T×T coarse faces stacked vertically in bdflru order
  tiles/z1/<face><row>_<col>.jpg … zN/    # row 0 = top of face; one file per tile
```

### 4.5 First-paint strategy (native Marzipano feature)
`ImageUrlSource.fromString(urlTemplate, {cubeMapPreviewUrl: "preview.jpg", cubeMapPreviewFaceOrder: "bdflru"})` — z=0 tiles are served as `{url, rect}` crops of the stacked preview image; TileLoader does `stage.loadImage(url, rect)`. So **one tiny request paints all six faces** before any real tile loads. URL template for k≥1: `<base>/tiles/z{k}/{f}{y}_{x}.jpg`.

## 5. Viewer (`webroot/app/`)
- Vendored `marzipano.js`+css from research/node_modules (no CDN; offline-capable).
- `viewer.js`: fetch sibling `pano.json` → build `CubeGeometry(levels)` + ImageUrlSource (§4.5) + `RectilinearView({yaw,pitch,fov})`.
- Limiter: `limit.traditional(F, 75°, 120°)` — confirmed semantics: minFov = 2·atan(devicePixelRatio·elementH/F) → **max zoom ≈ 1 source px per device px** (the "4K monitor" rule), plus v/hfov caps and pitch ±90°.
- Concurrency ~8–16 work-pool loads; `stage {progressive: true}` coarse-to-fine. Touch/pan/pinch native to Marzipano.
- **Deep links:** initial view from query params `?yaw=&pitch=&fov=`; on interaction end, debounced `history.replaceState` writes them back → every view is shareable.

## 6. Serving & ops
- `scripts/serve.py`: threaded static server over webroot (default :8000), prints each `/pano/<id>/` URL, clean Ctrl-C exit; dev only — never left running unattended.
- Web root = plain folder → CF Pages-deployable as-is later (no build step, no server logic).

## 7. Verification plan (gates before "done")
1. **Synthetic correctness**: generated test pano with known lon/lat markers + gradients; assert every marker lands within ±1 px of theoretical position on the correct face; check axis orientation (front=−z) and tile-row-top convention by eye vs Marzipano render.
2. **Library contract check**: construct `CubeGeometry` from each sample's level list in Node against installed marzipano before/while tiling — no assumed contracts.
3. **All three samples end-to-end**: run tiler (XL must complete; log peak RSS, expect ≪ full-decode 5.2 GB), open viewer on Medium first, then Large/XL; inspect seams at cube edges and poles at max zoom.
4. **Max-zoom density spot-check** on all three: at closest zoom, 1 screen px ≈ 1 source px (4K reference).
5. **Phone viewport check** (emulated): pinch/pan fluid, no over-fetch (network tab sanity: tiles load in packs, FOV-driven).

## 8. Out of scope (for now)
Cloudflare config/deployment, gallery UI, video panoramas, non-2:1 sources (tiler will still work but untested), HDR/exposure handling.
