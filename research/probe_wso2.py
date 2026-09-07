"""Control matrix for WSO access-denied."""
import ctypes as ct
from ctypes import wintypes as wt
import os, subprocess, sys, time

k32 = ct.WinDLL('kernel32', use_last_error=True)

# A: does WSO work at all? Use an event.
ev = k32.CreateEventW(None, True, False, None)
print("A: CreateEvent h=%s err=%d" % (ev, ct.get_last_error()), flush=True)
r = k32.WaitForSingleObject(ev, 10)
print("A: WSO on event ret=%d (expect 258 timeout), err=%d" % (r, ct.get_last_error()), flush=True)

# B: fresh child; open with FULL access; sample WSO across its lifetime.
child = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(4)'])
h = k32.OpenProcess(0x1F0FFF, False, child.pid)   # PROCESS_ALL_ACCESS-ish (minus WOW64 bits)
print("B: OpenProcess(ALL) h=%s err=%d" % (h, ct.get_last_error()), flush=True)
for i in range(6):
    r = k32.WaitForSingleObject(h, 10)
    print("B%d: WSO ret=%d err=%d alive=%s" % (i, r, ct.get_last_error(), not child.poll()), flush=True)
