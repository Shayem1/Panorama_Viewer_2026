"""Compare a nona-emitted face TIFF against our own render_face_into output.

Usage: python research/cmp_nona.py <face.tif> <src.jpg> <faceChar> <S>
Prints mean/max abs pixel difference and saves side-by-side 256px downsamples.
"""
import os
import sys

from PIL import Image
Image.MAX_IMAGE_PIXELS = None

PROJ = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(PROJ)
sys.path.insert(0, os.path.join(ROOT, "scripts"))

from pano_tiler.reproject import render_face_into  # noqa: E402


def main():
    tif_path, src_path, face, S = sys.argv[1], sys.argv[2], sys.argv[3], int(sys.argv[4])
    src_img = Image.open(src_path).convert("RGB")
    W, H = src_img.size

    class Getter:
        def get(self, box):
            x0, y0, x1, y1 = (int(v) for v in box)
            x0c, y0c = max(0, x0), max(0, y0)
            x1c, y1c = min(W, x1), min(H, y1)
            if x1c <= x0c or y1c <= y0c:
                return None
            return src_img.crop((x0c, y0c, x1c, y1c))

    mine = render_face_into(face, S, Getter().get, W, H)

    import numpy as np
    a = np.asarray(mine.convert("RGB"), dtype=np.int16)
    b = np.asarray(Image.open(tif_path).convert("RGB"), dtype=np.int16)
    if a.shape != b.shape:
        print("SHAPE MISMATCH mine=%s nona=%s" % (a.shape, b.shape))
        return
    d = np.abs(a - b)
    print("face=%s S=%d  mean|diff|=%.3f  max=%d  p99.9=%.1f"
          % (face, S, d.mean(), d.max(), np.percentile(d, 99.9)))

    # side-by-side downsample for eyeballing: [mine | nona] at 256px each
    pair = Image.new("RGB", (512, 256))
    pair.paste(mine.resize((256, 256), Image.LANCZOS), (0, 0))
    pair.paste(Image.open(tif_path).convert("RGB").resize((256, 256), Image.LANCZOS), (256, 0))
    out = os.path.join(PROJ, "cmp_%s.png" % face)
    pair.save(out)
    print("saved", out)


if __name__ == "__main__":
    main()
