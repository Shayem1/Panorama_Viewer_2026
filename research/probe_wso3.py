"""Bisect OpenProcess mask bits for WSO success."""
import ctypes as ct
from ctypes import wintypes as wt
import os, subprocess, sys, time

k32 = ct.WinDLL('kernel32', use_last_error=True)

Masks = [0x10, 0x410, 0x1010, 0x1410, 0xF810, 0x1F810, 0x1FF0FF, 0x1F0FFF]
for m in Masks:
    child = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(2)'])
    h = k32.OpenProcess(m, False, child.pid)
    if not h:
        print("mask %06x: OpenProcess FAILED err=%d" % (m, ct.get_last_error()), flush=True)
        child.wait()
        continue
    r = k32.WaitForSingleObject(h, 50)
    ok = (int(r) != -1)
    print("mask %06x: WSO ret=%d err=%d -> %s" % (m, r, ct.get_last_error(), "WORKS" if ok else "FAIL"), flush=True)
    k32.CloseHandle(h)
    child.wait(timeout=10)
