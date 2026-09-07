"""Does load_only skip decoding? Time it and verify pixels."""
import sys, time
sys.path.insert(0, 'scripts')
from tile_pano import _peak_rss_mb
from PIL import Image
Image.MAX_IMAGE_PIXELS = None
import numpy as np

box = (2000, 10000, 4000, 10500)   # 2000x500 region
t0 = time.time()
img = Image.open('Extremely large panorama.jpg')
img.load_only = box
img.load()
dt1 = time.time() - t0
print('load_only(small box): %.1fs  peak MB %s' % (dt1, round(_peak_rss_mb(), 1)))

inside = img.getpixel((2500, 10100))     # inside box
outside_top = img.getpixel((3000, 50))   # far outside box (top rows)
print('inside px:', inside, ' outside px:', outside_top)

t1 = time.time()
ref = Image.open('Extremely large panorama.jpg').crop(box).convert('RGB')
dt2 = time.time() - t1
print('fresh full crop of same box: %.1fs  peak MB %s' % (dt2, round(_peak_rss_mb(), 1)))
a = np.asarray(ref)
b = np.array(img.crop(box))
print('box match after load_only: identical=', bool((a == b).all()),
      'ref mean', round(float(a.mean()), 3), 'loadonly-crop mean', round(float(b.mean()), 3))
