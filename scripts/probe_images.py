"""Probe sample panorama images: dimensions, megapixels, aspect ratio, EXIF orientation.

Usage: python scripts/probe_images.py [dir]
Reads JPEG/PNG headers only (lazy open) - safe for huge files.
"""
import os
import sys

from PIL import Image

DEFAULT_MAX_PX = Image.MAX_IMAGE_PIXELS  # capture before overriding
# Allow opening images far beyond the decompression-bomb threshold.
Image.MAX_IMAGE_PIXELS = None

try:
    from PIL import __version__ as pil_version
except Exception:
    pil_version = "unknown"


def main() -> int:
    target_dir = sys.argv[1] if len(sys.argv) > 1 else "."
    print(f"Pillow version : {pil_version}")
    print(f"MAX_IMAGE_PIXELS (warning threshold): {DEFAULT_MAX_PX:,} px")
    print(f"Hard error threshold (~4x warning)   : ~{DEFAULT_MAX_PX * 4:,} px\n")

    exts = {".jpg", ".jpeg", ".png", ".tif", ".tiff", ".webp", ".bmp"}
    files = sorted(
        f for f in os.listdir(target_dir) if os.path.splitext(f)[1].lower() in exts
    )
    if not files:
        print(f"No images found in {target_dir!r}")
        return 1

    for fname in files:
        path = os.path.join(target_dir, fname)
        size_mb = os.path.getsize(path) / (1024 * 1024)
        try:
            with Image.open(path) as im:
                w, h = im.size
                mpix = w * h / 1_000_000
                ratio = w / max(h, 1)
                mode = im.mode
                fmt = im.format
                orientation = None
                try:
                    exif = im.getexif()
                    if exif and 274 in exif:  # Orientation tag
                        orientation = exif[274]
                except Exception as e:
                    orientation = f"(exif read failed: {e})"
                status = "OK"
                if mpix * 1_000_000 > DEFAULT_MAX_PX * 4:
                    status = "WOULD RAISE DecompressionBombError by default"
                elif mpix * 1_000_000 > DEFAULT_MAX_PX:
                    status = "would warn (DecompressionBombWarning) by default"
                print(f"{fname}")
                print(f"  file size   : {size_mb:.1f} MB")
                print(f"  dimensions  : {w} x {h} px ({mpix:,.0f} MP, ratio {ratio:.3f})")
                print(f"  mode/format : {mode} / {fmt}, EXIF orientation={orientation}")
                print(f"  pillow limit: {status}\n")
        except Exception as e:
            print(f"{fname}: ERROR opening - {type(e).__name__}: {e}\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
