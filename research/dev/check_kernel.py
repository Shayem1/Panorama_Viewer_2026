"""Verify cubic B-spline formula + downsample_ratio_for expected values for plan tests."""
import math
import numpy as np


def w_plan(t):
    t = abs(float(t))
    if t <= 1.0:
        return 0.5 * (t + 2.0) ** 3 - 1.5 * (t + 1.0) ** 2 + 0.75
    if t < 2.0:
        return -0.5 * t ** 3 + 2.5 * (t - 1.0) ** 2 - 2.0 * (t - 1.0)
    return 0.0


def w_ref(t):
    # cardinal cubic B-spline M4, centered
    a = abs(float(t))
    if a <= 1.0:
        return 1.5 * t * t * t - 2.5 * t * t + 1.0
    if a < 2.0:
        return -0.5 * t ** 3 + 2.5 * (t - 1.0) ** 2 - 2.0 * (t - 1.0)
    return 0.0


print("t      w_plan   w_ref")
for t in [0, 0.5, 0.9, 1.0, 1.3, 1.5, 1.75, 1.99]:
    print("%-6g  %.6f  %.6f" % (t, w_plan(t), w_ref(t)))

# grid partition of unity: sum of shifted M4 over integers == 1 for all x
xs = np.linspace(-2.0, 2.0, 9) * 0.5
for x in xs[:5]:
    s = sum(w_ref(x - k) for k in range(-3, 4))
    sp = sum(w_plan(x - k) for k in range(-3, 4))
    print("x=%.2f ref_sum=%.6f plan_sum=%.6f" % (x, s, sp))

# ---- downsample_ratio_for replica (as written in the cleaned plan) ----
_LINF = {
    'f': ((1.0, 0.0), (1.0, 0.0), (0.0, 0.0, -0.5)),
    'b': ((-1.0, 0.0), (1.0, 0.0), (0.0, 0.0, +0.5)),
    'l': ((0.0, -0.5), (1.0, 0.0), (-1.0, 0.0, 0.0)),
    'r': ((0.0, +0.5), (1.0, 0.0), (+1.0, 0.0, 0.0)),
    'u': ((1.0, 0.0), (0.0, +0.5), (0.0, +1.0, 0.0)),
    'd': ((1.0, 0.0), (0.0, -0.5), (0.0, -1.0, 0.0)),
}


def ratio(face, S, W):
    H = int(round(W / 2.0))
    n = 64
    g = np.arange(n + 1, dtype=np.float64) / n
    LX, LY = np.meshgrid(-0.5 + g, 0.5 - g)
    a_x, b_x = _LINF[face][0]
    a_y, b_y = _LINF[face][1]
    a_z, b_z, c_z = _LINF[face][2]
    vx = a_x * LX + b_x
    vy = a_y * LY + b_y
    vz = a_z * LX + b_z * LY + c_z
    lon = np.arctan2(vx, -vz)
    lat = np.arcsin(np.clip(vy / np.sqrt(vx * vx + vy * vy + vz * vz), -1.0, 1.0))
    u = (W / 2.0 + lon * W / (2.0 * math.pi)) % W
    vpx = H / 2.0 - lat * H / math.pi
    step_out = S / n
    du_row = np.minimum(np.abs(np.diff(u, axis=1)), W - np.abs(np.diff(u, axis=1)))
    dv_col = np.abs(np.diff(vpx, axis=0))
    return float(max(du_row.max() / step_out, dv_col.max() / step_out, 1e-9))


for face in 'fudlrb':
    print("ratio %-2s S4096 W8000: %.3f" % (face, ratio(face, 4096, 8000)))

print("ratio f S512  W8000: %.3f" % ratio('f', 512, 8000))
# real samples at top level (expect ~1.0 for side faces)
for name, W in [('Medium', 12000), ('Large', 19108), ('XL', 50956)]:
    F = int(math.ceil(W / math.pi / 512) * 512)
    print("%s: F=%d ratio f=%.3f u=%.3f" % (name, F, ratio('f', F, W), ratio('u', F, W)))
