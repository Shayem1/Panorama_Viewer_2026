"""Phase-cost benchmark for the XL sample (research/dev/bench_phases.py).

Times, on the real 50,956x25,478 source:
  A) Pass A decode: engine._decode_to_npy (full Pillow decode -> .npy)
  B) Reprojection of one side face ('f') and one pole face ('u') at S=16384
  C) JPEG-encoding the 1,024 tiles of the 'f' face (z5), q=85
Then extrapolates to a whole-XL run. No output is kept (temp dir cleanup).
"""
import os
import sys
import tempfile
import time

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(ROOT, "scripts"))

from PIL import Image
Image.MAX_IMAGE_PIXELS = None
os.environ.pop("PANOTILER_RSS_LOG", None)

SRC = os.path.join(ROOT, "Extremely large panorama.jpg")
F = 16384          # top-level face size for XL (face_px(50956))
TILE_PX = 512
N = F // TILE_PX   # 32 tiles per edge at z5


def main():
    from pano_tiler.engine import (_decode_to_npy, _ArraySource, JPEG_QUALITY)
    from pano_tiler.reproject import render_face_into

    with tempfile.TemporaryDirectory(prefix="benchpano_") as td:
        npy_path = os.path.join(td, "src.npy")

        # ---- Phase A: decode source to .npy ---------------------------------
        t0 = time.time()
        W, H = _decode_to_npy(SRC, npy_path)
        tA = time.time() - t0
        print("A  decode->npy   : %7.1f s   (%d x %d)" % (tA, W, H))

        import numpy as np
        arr = np.load(npy_path, mmap_mode="r")
        source = _ArraySource(arr)

        # ---- Phase B: reproject top-level faces -----------------------------
        t0 = time.time()
        fimg = render_face_into("f", F, lambda box: source.get(box), W, H)
        tf_reproj = time.time() - t0
        print("B  reproj 'f'    : %7.1f s   (S=%d cubic)" % (tf_reproj, F))

        # ---- Phase C: slice + JPEG-encode the 'f' face tiles ---------------
        tile_dir = os.path.join(td, "tiles")
        os.makedirs(tile_dir)
        t0 = time.time()
        for row in range(N):
            for col in range(N):
                fimg.crop((col * TILE_PX, row * TILE_PX,
                           (col + 1) * TILE_PX, (row + 1) * TILE_PX)) \
                    .save(os.path.join(tile_dir, "f%d_%d.jpg" % (row, col)),
                          "JPEG", quality=JPEG_QUALITY)
        te_f = time.time() - t0
        fimg.close()
        face_px_count = F * F
        print("C  encode 'f'    : %7.1f s   (%d tiles of %d px)"
              % (te_f, N * N, TILE_PX * TILE_PX))

        t0 = time.time()
        uimg = render_face_into("u", F, lambda box: source.get(box), W, H)
        tu_reproj = time.time() - t0
        uimg.close()
        print("B2 reproj 'u'    : %7.1f s   (S=%d nearest)" % (tu_reproj, F))

        # ---- Extrapolate to the whole XL run --------------------------------
        levels_sq = sum((F // 2 ** k) ** 2 for k in range(6))  # z0..z5: F, F/2 ... F/32
        scale = levels_sq / float(F * F)                        # ~1.333
        reproj_total = (4 * tf_reproj + 2 * tu_reproj) * scale
        encode_px_total = 6 * sum(4 ** k for k in range(6)) * TILE_PX * TILE_PX
        encode_total = te_f / (face_px_count) * encode_px_total
        print("\n--- extrapolated XL totals ---")
        print("  pass A (decode)      : %7.1f s" % tA)
        print("  reproject all levels : %7.1f s   (%d Mpx out, mixed cubic/nearest)"
              % (reproj_total, levels_sq * 6 / 1e6))
        print("  JPEG encode all lvl  : %7.1f s   (%.2f Gpx tiles)"
              % (encode_total, encode_px_total / 1e9))
        est = tA + reproj_total + encode_total
        print("  ESTIMATED TOTAL      : %7.1f s  (~%.1f min)  [prod run was ~2006 s]"
              % (est, est / 60.0))


if __name__ == "__main__":
    main()
