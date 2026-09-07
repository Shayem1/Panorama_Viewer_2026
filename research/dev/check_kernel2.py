"""Ground-truth cardinal cubic B-spline M4 via FFT convolution of four boxes."""
import numpy as np

L = 1 << 20
d = 8.0 / L                                # absolute grid over [0, 8); b^4 support is [0,4], no circular aliasing (ring width 8 > 4)
xx = np.arange(L) * d
b2 = ((xx >= 0) & (xx < 1)).astype(float)
M4u = np.fft.irfft(np.fft.rfft(b2, L) ** 4, L)

def M4(t):
    t = np.atleast_1d(np.asarray(t, dtype=float))
    xi = np.clip(t + 2.0, 0.0, 8.0 - d)    # g(t) = (b^4)(t+2); out of [−2,6] is zero anyway
    idx = np.clip(np.round(xi / d).astype(int), 0, L - 1)
    return M4u[idx]

for t in [0, .5, .9, 1.0, 1.3, 1.5, 1.75, 1.99]:
    print("M4(%8.3f) = %.12f" % (t, M4(t)[0]))

ts = np.linspace(-2.5, 2.5, 201)
sums = [float(np.sum(M4(ts[i] - k))) for i in range(len(ts))]
print("PoU min/max:", min(sums), max(sums))

def cA(t):   # |t|<=1: 1.5a^3-2.5a^2+1 ; 1<a<2: -0.5a^3+2.5(a-1)^2-2(a-1)
    a = np.abs(np.atleast_1d(np.asarray(t, float)))
    o = np.zeros_like(a)
    m1 = a <= 1
    o[m1] = 1.5 * a[m1]**3 - 2.5 * a[m1]**2 + 1.0
    m2 = (a > 1) & (a < 2)
    am = a[m2]
    o[m2] = -0.5*am**3 + 2.5*(am-1)**2 - 2*(am-1)
    return o

print("cA at [0,.5,1,1.5,2]:", cA([0, .5, 1.0, 1.5, 2.0]))

tt = np.linspace(0, 1, 41); yv = M4(tt)[0]
c = np.polyfit(tt, yv, 3)
print("polyfit [0,1]:", c, " maxres:", float(np.max(np.abs(np.polyval(c, tt) - yv))))

tt2 = np.linspace(1.0 + 1e-9, 2.0 - 1e-9, 41); yv2 = M4(tt2)[0]
c2 = np.polyfit(tt2, yv2, 3)
print("polyfit [1,2]:", c2, " maxres:", float(np.max(np.abs(np.polyval(c2, tt2) - yv2))))

for num, den in [(0,1),(1,2),(3,4),(7,8),(5,4),(9,8),(7,4),(15,8)]:
    t = num / den
    v = float(M4(t)[0])
    print("M4(%s/%s)=%r  *6=%r" % (num, den, v, v * 6))
