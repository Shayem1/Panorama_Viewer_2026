"""Fast definitive EWSet test - no PIL, pure ctypes. 12s cap."""
import sys, time, ctypes
if hasattr(sys.stdout, "reconfigure"):
    try: sys.stdout.reconfigure(line_buffering=True)
    except Exception: pass
from ctypes import CDLL, sizeof, byref, c_ulong, c_size_t, c_uint64, c_uint, c_int
import ctypes.wintypes as wt, os

k32 = CDLL("kernel32", use_last_error=True)
psapi = CDLL("psapi", use_last_error=True)

class PMC(ctypes.Structure):
    _fields_ = [("cb", c_ulong), ("PageFaultCount", c_size_t),
                ("PeakWorkingSetSize", c_uint64), ("WorkingSetSize", c_uint64),
                ("QuotaPeakPagedPoolUsage", c_uint64), ("QuotaPagedPoolUsage", c_uint64),
                ("QuotaPeakNonPagedPoolUsage", c_uint64), ("QuotaNonPagedPoolUsage", c_uint64),
                ("PageFileUsage", c_uint64), ("PeakPageFileUsage", c_uint64)]

psapi.GetProcessMemoryInfo.argtypes = [wt.HANDLE, wt.LPVOID, c_uint]
psapi.GetProcessMemoryInfo.restype = c_int
k32.GetCurrentProcess.restype = wt.HANDLE

def gpmi(h):
    pc = PMC()
    r = psapi.GetProcessMemoryInfo(h, byref(pc), sizeof(pmc_global))
    return (r != 0), (pc.WorkingSetSize / 1e6 if r else -1)

pmc_global = PMC()

h_self = k32.GetCurrentProcess()
ok, ws = gpmi(h_self)
print(f"self: GPMI_ok={ok} ws_MB={ws:.0f}", flush=True)

# big private allocation
big = bytearray(3 * 1024**3)
for i in range(0, len(big), 67*1024):
    big[i] = 1
ok, ws = gpmi(h_self)
print(f"after alloc+touch: GPMI_ok={ok} ws_MB={ws:.0f}", flush=True)

h = k32.OpenProcess(0x100, False, os.getpid())
r = psapi.EmptyWorkingSet(h)
print(f"EWSet(handle={h}): returned={bool(r)}", flush=True)
time.sleep(1.5)
ok, ws = gpmi(h_self)
print(f"after EWSet: GPMI_ok={ok} ws_MB={ws:.0f}", flush=True)

# re-fault 256MB of it and time it (page-in speed check)
t0 = time.time()
acc = 0
for i in range(0, 3 * 1024**3, 67*1024):
    acc += big[i]
dt = time.time() - t0
print(f"re-touch full 3GB took {dt:.2f}s (acc={acc})", flush=True)
ok, ws = gpmi(h_self)
print(f"final ws_MB={ws:.0f}", flush=True)
print("DONE", flush=True)
