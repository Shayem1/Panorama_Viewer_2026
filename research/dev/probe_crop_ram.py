"""Probe how much RSS an XL crop touches, and what Pillow holds internally."""
import sys
sys.path.insert(0, 'scripts')
from tile_pano import _peak_rss_mb

print('baseline MB:', round(_peak_rss_mb(), 1))

from PIL import Image
Image.MAX_IMAGE_PIXELS = None

img = Image.open('Extremely large panorama.jpg')
W, H = img.size
print('image', W, 'x', H, 'mode', img.mode)
box = (0, 0, W, 7752)   # full-width top band ~ u-face window
crop = img.crop(box)
print('after crop:', crop.size, crop.mode, 'peak MB:', round(_peak_rss_mb(), 1))

c = crop.convert('RGB')
import numpy as np
a = np.asarray(c, dtype=np.uint8)
print('asarray', a.shape, '%.0f MB' % (a.nbytes / 1e6), 'C_contig', bool(a.flags['C_CONTIGUOUS']),
      'peak MB:', round(_peak_rss_mb(), 1))

# second crop on the SAME open image - does it decode again?
crop2 = img.crop((0, H // 4, W // 2, H // 2))
a2 = np.asarray(crop2.convert('RGB'), dtype=np.uint8)
print('second crop', a2.shape, '%.0f MB' % (a2.nbytes / 1e6), 'peak MB:', round(_peak_rss_mb(), 1))
img.close()
