"""EWSet rights matrix + real verification via PeakWorkingSetSize (trustworthy here)."""
import sys, time, os, ctypes, ctypes.wintypes as wt
if hasattr(sys.stdout, "reconfigure"):
    try: sys.stdout.reconfigure(line_buffering=True)
    except Exception: pass

class PMC(ctypes.Structure):
    _fields_ = [("cb", ctypes.c_ulong), ("PageFaultCount", ctypes.c_size_t)] + \
               [(n, ctypes.c_uint64) for n in (
                   "PeakWorkingSetSize", "WorkingSetSize", "QuotaPeakPagedPoolUsage",
                   "QuotaPagedPoolUsage", "QuotaPeakNonPagedPoolUsage",
                   "QuotaNonPagedPoolUsage", "PagefileUsage", "PeakPageFileUsage")]

k32 = ctypes.WinDLL("kernel32")
psapi = ctypes.CDLL("psapi.dll")
k32.GetCurrentProcess.restype = wt.HANDLE
gmi = psapi.GetProcessMemoryInfo
gmi.restype = ctypes.c_int
gmi.argtypes = [wt.HANDLE, ctypes.POINTER(PMC), ctypes.c_uint]

def peak_mb():
    pc = PMC(); pc.cb = ctypes.sizeof(PMC)
    if gmi(k32.GetCurrentProcess(), ctypes.byref(pc), ctypes.sizeof(PMC)):
        return pc.PeakWorkingSetSize / 1048576.0
    return -1

print("baseline peak_MB=%.0f" % peak_mb(), flush=True)
big = bytearray(3 * 1024**3)
for i in range(0, len(big), 997):
    big[i] = 1
p1 = peak_mb()
print("after alloc+touch: peak_MB=%.0f" % p1, flush=True)

def try_ews(rights, name):
    h = k32.OpenProcess(rights, False, os.getpid())
    if not h:
        print(f"{name}: OpenProcess FAILED err={ctypes.GetLastError()}")
        return
    r = psapi.EmptyWorkingSet(h)
    el = ctypes.GetLastError()
    t0 = time.time()
    acc = 0
    for i in range(0, len(big), 997):
        acc += big[i]
    dt = time.time() - t0
    print(f"{name}: EWSet={bool(r)} err={el} re-touch-3GB {dt:.2f}s peak_MB={peak_mb():.0f}", flush=True)
    k32.CloseHandle(h)

try_ews(0x100, "SET_QUOTA       ")
try_ews(0x500, "SETQ|QUERY_INFO ")
try_ews(0x1100, "engine-0x1100   ")
print("END", flush=True)
