"""Direct test of _child_peak_mb against a short-lived python child (no threads)."""
import os, subprocess, sys, time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'scripts'))
from pano_tiler import hugin_engine as he

code = "import time; time.sleep(5)"
proc = subprocess.Popen([sys.executable, '-c', code], stdout=subprocess.DEVNULL)
t0 = time.time()
peak = he._child_peak_mb(proc.pid)
dt = time.time() - t0
rc = proc.wait(timeout=10)
print("elapsed: %.2fs (expect ~5s), child rc=%d, peak MB=%.1f" % (dt, rc, peak))
