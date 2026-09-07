"""Find minimal WSO-working OpenProcess mask by flipping bits."""
import ctypes as ct
from ctypes import wintypes as wt
import os, subprocess, sys, time

k32 = ct.WinDLL('kernel32', use_last_error=True)
ALL = 0x1F0FFF

def test(m):
    child = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(1.5)'])
    h = k32.OpenProcess(m, False, child.pid)
    if not h:
        r_str = "open-FAIL err=%d" % ct.get_last_error()
    else:
        r = k32.WaitForSingleObject(h, 40)
        r_str = ("WORKS(%d)" % r) if int(r) != -1 else "wsos-fail err=%d" % ct.get_last_error()
        k32.CloseHandle(h)
    child.wait(timeout=8)
    print("%06x: %s" % (m, r_str), flush=True)

# bits present in PROCESS_ALL_ACCESS
bits = [b for b in range(32) if ALL >> b & 1]
print("ALL=%06x bits=%s" % (ALL, bits), flush=True)
for b in bits:
    test(ALL ^ (1 << b))
