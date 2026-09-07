"""Raw WSO diagnostic against a 3s python child."""
import ctypes as ct
from ctypes import wintypes as wt
import os, subprocess, sys, time

k32 = ct.WinDLL('kernel32', use_last_error=True)
child = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(3)'])
h = k32.OpenProcess(0x1010, False, child.pid)
print("pid=%d handle=%s err=%d" % (child.pid, h, ct.get_last_error()), flush=True)

t_end = time.time() + 6.0
while time.time() < t_end:
    r = k32.WaitForSingleObject(h, 150)
    if int(r) == -1:
        print("WSO failed err=%d" % ct.get_last_error(), flush=True)
        break
    else:
        print("WSO ret=%d (0=signaled, 258=timeout)" % r, flush=True)
rc = child.wait(timeout=10)
print("child rc:", rc, flush=True)
