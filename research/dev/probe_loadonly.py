"""Probe XL JPEG structure + whether load_only band-decodes."""
import sys
sys.path.insert(0, 'scripts')
from tile_pano import _peak_rss_mb

print('baseline MB:', round(_peak_rss_mb(), 1))

f = open('Extremely large panorama.jpg', 'rb')
head = f.read(2)
ncomp = None
# scan for SOF markers to find precision/progressive + dimensions
i = 2
sofs = []
while i < f.tell() and len(sofs) < 3:
    b0, b1 = f.read(2)
    if b0 != 0xFF:
        break
    marker = b1
    if marker in (0xD8, 0x01) or 0xD0 <= marker <= 0xD7:
        continue
    ln = int.from_bytes(f.read(2), 'big')
    if 0xC0 <= marker <= 0xCF and marker not in (0xC4, 0xC8, 0xCC):
        f.seek(ln - 2, 1)
        sofs.append((marker, f.read(ln - 2)[:7]))
        i = f.tell()
    else:
        f.seek(f.tell() + ln - 2)
f.close()
print('SOFS:', sofs)

from PIL import Image
Image.MAX_IMAGE_PIXELS = None

# load_only test on a small box
img = Image.open('Extremely large panorama.jpg')
box = (100, 100, 6100, 2600)   # 5000x3000 corner region
img.load_only = box
img.load()
print('load_only peak MB:', round(_peak_rss_mb(), 1), 'size', img.size)
p_center = img.getpixel((3000, 2000))
del img

# compare: plain crop of same region on a fresh open
img2 = Image.open('Extremely large panorama.jpg')
c = img2.crop(box).convert('RGB')
print('crop peak MB:', round(_peak_rss_mb(), 1), 'pixel', c.getpixel((3000, 2000) if False else (2999, 1999)))
img2.close()
