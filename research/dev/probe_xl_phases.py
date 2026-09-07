"""Clean per-phase RSS probes for the XL JPEG (fresh process per phase via -p arg)."""
import sys

PHASE = sys.argv[1] if len(sys.argv) > 1 else "markers"


def peak_mb():
    sys.path.insert(0, 'scripts')
    from tile_pano import _peak_rss_mb
    return round(_peak_rss_mb(), 1)


if PHASE == "markers":
    f = open('Extremely large panorama.jpg', 'rb')
    data = f.read(4096)
    f.close()
    i, out = 0, []
    while i < len(data) - 3:
        if data[i] != 0xFF or data[i + 1] == 0x00:
            i += 1
            continue
        marker = data[i + 1]
        ln = int.from_bytes(data[i + 2:i + 4], 'big')
        out.append('FF%02X(%d)' % (marker, ln))
        if marker in (0xD8, 0x01) or 0xD0 <= marker <= 0xD9:
            i += 2
        else:
            i += 2 + ln
    print('first-4KB markers:', out[:25])

elif PHASE == "band":
    from PIL import Image
    Image.MAX_IMAGE_PIXELS = None
    img = Image.open('Extremely large panorama.jpg')
    W, H = img.size
    crop = img.crop((0, 0, W, 7752))
    print('after full-width band crop, peak MB:', peak_mb())
    import numpy as np
    a = np.asarray(crop.convert('RGB'), dtype=np.uint8)
    print('asarray', a.shape, 'contig', bool(a.flags['C_CONTIGUOUS']),
          'sum-check px(0,0)=', tuple(int(x) for x in a[0, 0]), 'peak MB:', peak_mb())

elif PHASE == "corner":
    from PIL import Image
    Image.MAX_IMAGE_PIXELS = None
    img = Image.open('Extremely large panorama.jpg')
    crop = img.crop((100, 100, 6100, 2600))
    print('after corner crop, peak MB:', peak_mb())
    import numpy as np
    a = np.asarray(crop.convert('RGB'), dtype=np.uint8)
    nz = (a > 0).any(axis=2).sum()
    print('asarray', a.shape, 'nonblack px:', int(nz), 'px(1500,1500)=', tuple(int(x) for x in a[1500, 1500]),
          'peak MB:', peak_mb())

else:
    print('unknown phase')
