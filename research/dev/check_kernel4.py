"""Final: verify corrected M4 closed form against FFT ground truth."""
import numpy as np

L = 1 << 20
d = 8 / L
xx = np.arange(L) * d
b = ((xx >= 0) & (xx < 1)).astype(float)
M = np.fft.irfft(np.fft.rfft(b, L) ** 4, L) * d ** 3


def f(t):
    i = int(round((float(t) + 2.0) / d))
    return float(M[min(max(i, 0), L - 1)])


def wform(t):
    a = np.abs(np.atleast_1d(np.asarray(t, dtype=float)))
    o = np.zeros_like(a)
    m1 = a <= 1.0
    am = a[m1]
    o[m1] = 0.5 * am ** 3 - am ** 2 + 2.0 / 3.0
    m2 = (a > 1.0) & (a < 2.0)
    am = a[m2]
    o[m2] = ((2.0 - am) ** 3) / 6.0
    return o


grid = np.linspace(-2.0, 2.0, 8193)
truth = np.array([f(t) for t in grid])
cand = wform(grid)
print("max |M - form|:", float(np.max(np.abs(truth - cand))))

# spot values vs exact rationals
for a, exact in [(0.5, 25 / 52 + 0), (1.0, 1 / 6), (1.5, 1 / 48)]:
    print("w(%.2f): form=%.9f truth=%.9f" % (a, float(wform([a])[0]), f(a)))

# PoU + symmetry on fine sweep
ts = np.linspace(-1.99, 1.99, 401)
sums = [float(np.sum(wform((t - k).astype(float))[0]) for k in range(-2, 3)) for t in ts[::40]]
print("PoU min/max:", min(sums), max(sums))

# exact rational check of key values from formula
from fractions import Fraction as F
def wf(a):
    a = abs(F(a))
    if a <= 1:
        return F(1,2)*a**3 - a**2 + F(2,3)
    if a < 2:
        return (F(2)-a)**3 / 6
    return F(0)
print("exact w(0),w(1/2),w(1),w(3/2):", wf(0), wf(F(1,2)), wf(1), wf(F(3,2)))
