from PIL import Image
import numpy as np

def seam_step(path):
    a = np.asarray(Image.open(path).convert('RGB'), dtype=np.int16)
    H, W, _ = a.shape
    cx = W // 2
    rows = slice(int(H * 0.3), int(H * 0.7))
    left = a[rows, cx - 4:cx].mean(axis=1)        # (nrows,3)
    right = a[rows, cx:cx + 4].mean(axis=1)       # (nrows,3)
    step = np.median(np.abs(left - right), axis=0)  # per-channel median across boundary
    diffs = []
    for x in [cx - 320, cx - 256, cx + 256, cx + 320]:
        if 1 < x < W - 8:
            d = np.abs(a[rows, x:x + 4] - a[rows, x + 4:x + 8]).mean()
            diffs.append(d)
    return step, float(np.mean(diffs))

step, base = seam_step('xl-seam-yaw45.jpg')
print(f'seam: per-channel median boundary step R{step[0]:.2f} G{step[1]:.2f} B{step[2]:.2f} | baseline(8px-apart, no boundary) {base:.2f}')

a = np.asarray(Image.open('xl-pole-up.jpg').convert('RGB'), dtype=np.int16)
H, W, _ = a.shape
print(f'pole: shape {a.shape}, std {a.std():.1f}')
vg = np.abs(a[1:, 80:-80, :] - a[:-1, 80:-80, :]).mean(axis=(1, 2))
hg = np.abs(a[80:-80, 1:, :] - a[80:-80, :-1, :]).mean(axis=(0, 2))

def spikes(g, name):
    med = np.median(g)
    top = sorted(np.argsort(g)[::-1][:6].tolist())
    print(f'{name}: median {med:.3f} | top: ' + ', '.join(f'y={i}:{g[i]:.2f}' if name.startswith('row') else f'x={i}:{g[i]:.2f}' for i in top))

spikes(vg, 'row-boundary')
spikes(hg, 'col-boundary')
