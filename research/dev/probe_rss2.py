"""Phase-by-phase RSS probe for the XL tiling pipeline + EmptyWorkingSet check."""
import ctypes, os, sys, time
sys.path.insert(0, 'scripts')


def rss():
    import ctypes.wintypes as wt
    class PMC(ctypes.Structure):
        _fields_ = [("cb", ctypes.c_ulong), ("PageFaultCount", ctypes.c_ulong),
                    ("PeakWorkingSetSize", ctypes.c_uint64), ("WorkingSetSize", ctypes.c_uint64)]
    psapi = ctypes.CDLL("psapi.dll")
    k32 = ctypes.windll.kernel32
    fn = psapi.GetProcessMemoryInfo
    fn.restype = ctypes.c_int
    fn.argtypes = [wt.HANDLE, ctypes.POINTER(PMC), ctypes.c_uint]
    pmc = PMC()
    ok = fn(k32.GetCurrentProcess(), ctypes.byref(pmc), ctypes.sizeof(pmc))
    if not ok:
        return -k32.GetLastError(), -1
    return pmc.WorkingSetSize / 1048576.0, pmc.PeakWorkingSetSize / 1048576.0


def ewset():
    k32 = ctypes.windll.kernel32
    psapi = ctypes.CDLL("psapi.dll")
    h = k32.OpenProcess(0x100, False, os.getpid())   # PROCESS_SET_QUOTA
    r = bool(psapi.EmptyWorkingSet(h))
    k32.CloseHandle(h)
    return r


from PIL import Image
import numpy as np
Image.MAX_IMAGE_PIXELS = None

ws, pk = rss(); print("baseline ws=%.0f peak=%.0f" % (ws, pk))

# --- EmptyWorkingSet capability test on a known 2GB live block
blk = bytearray(2 << 30)
for i in range(0, len(blk), 4096):
    blk[i] = 1
ws, pk = rss(); print("after touch 2GB ws=%.0f peak=%.0f" % (ws, pk))
print("EWSet ->", ewset())
ws, pk = rss(); print("after EWSet   ws=%.0f peak=%.0f" % (ws, pk))
