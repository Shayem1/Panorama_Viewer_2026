"""Standalone test of the child-RSS watcher logic."""
import ctypes
import subprocess
import sys
import time

sys.path.insert(0, ".")
from try_nona import _K32, _PSAPI, PMC, sample_ws_mb


def main():
    proc = subprocess.Popen(["timeout", "/t", "8", "/nobreak"],
                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    handle = _K32.OpenProcess(0x1000, False, proc.pid)
    print("handle =", handle)
    if not handle:
        import ctypes.wintypes
        err = ctypes.GetLastError()
        print("OpenProcess failed, err =", err)
        return
    n = 0
    best = 0.0
    while True:
        v = sample_ws_mb(handle)
        if v is not None and n % 5 == 0:
            print("sample ws_MB = %.1f" % v)
            best = max(best, v)
        n += 1
        r = _K32.WaitForSingleObject(handle, 200)
        if r == 0:
            print("child exited after", n, "samples; peak %.1f MB" % best)
            break
    proc.wait()


if __name__ == "__main__":
    main()
