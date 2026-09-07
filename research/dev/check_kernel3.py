"""Verify M4 moments and candidate closed form against FFT ground truth."""
import math
import numpy as np

L = 1 << 20
d = 8 / L
xx = np.arange(L) * d
b = ((xx >= 0) & (xx < 1)).astype(float)
M = np.fft.irfft(np.fft.rfft(b, L) ** 4, L) * d ** 3


def f(t):
    i = int(round((float(t) + 2.0) / d))
    return float(M[min(max(i, 0), L - 1)])


# moments via the ring grid (width 8 > support width 4, no wrap)
tc = np.arange(L) * d - 2.0       # centered coordinate of each sample
w = M.copy()
print("moments M0..M4:", [float(np.sum(w * tc ** m)) for m in range(5)])

tstar = math.sqrt(7 / 6) - 0.5
a3 = sum(f(tstar - k) for k in (-2, -1, 0, 1, 2))
a1 = sum((k + tstar) * f(k + tstar) for k in (-2, -1, 0, 1, 2))   # x - (t-k) style: check first moment zero
print("t* =", tstar, " a3(x=t*) =", a3, " a1 =", a1)

# candidate closed form from derivation
def wform(t):
    a = np.abs(np.atleast_1d(np.asarray(t, float)))
    o = np.zeros_like(a)
    m1 = a <= 1.0
    am = a[m1]
    o[m1] = -2 * am ** 3 + (7 / 6) * am + 5 / 6
    m2 = (a > 1.0) & (a < 2.0)
    am = a[m2]
    o[m2] = ((am - 2) ** 3) / 6
    return o

truth = np.array([f(t) for t in np.linspace(-2, 2, 401)])
cand = wform(np.linspace(-2, 2, 401))
print("max |M - form| on [-2,2]:", float(np.max(np.abs(truth - cand))))

# what the PLAN's (wrong) formula gives for comparison
def wplan(t):
    a = np.abs(np.atleast_1d(np.asarray(t, float)))
    o = np.zeros_like(a)
    m1 = a <= 1.0
    am = a[m1]
    o[m1] = 0.5 * (am + 2.0) ** 3 - 1.5 * (am + 1.0) ** 2 + 0.75
    m2 = (a > 1.0) & (a < 2.0)
    am = a[m2]
    o[m2] = -0.5 * am ** 3 + 2.5 * (am - 1.0) ** 2 - 2.0 * (am - 1.0)
    return o

print("max |M - planform| on [-2,2]:", float(np.max(np.abs(truth - wplan(np.linspace(-2, 2, 401))))))
