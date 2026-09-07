"""Probe RSS through one banded-decode cycle on the XL image."""
import ctypes, os, sys, time
sys.path.insert(0, 'scripts')
_k32 = ctypes.WinDLL("kernel32")


def peak_mb():
    class PMC(ctypes.Structure):
        _fields_ = [("cb", ctypes.c_ulong), ("PageFaultCount", ctypes.c_size_t),
                    ("PeakWorkingSetSize", ctypes.c_uint64), ("WorkingSetSize", ctypes.c_uint64),
                    ("QuotaPeakPagedPoolUsage", ctypes.c_uint64), ("QuotaPagedPoolUsage", ctypes.c_uint64),
                    ("QuotaPeakNonPagedPoolUsage", ctypes.c_uint64), ("QuotaNonPagedPoolUsage", ctypes.c_uint64),
                    ("PageFileUsage", ctypes.c_uint64), ("PeakPageFileUsage", ctypes.c_uint64)]
    psapi = ctypes.WinDLL("psapi.dll")
    pc = PMC(); pc.cb = ctypes.sizeof(PMC)
    h = _k32.GetCurrentProcess()
    if psapi.GetProcessMemoryInfo(h, ctypes.byref(pc), ctypes.c_uint(ctypes.sizeof(PMC))):
        return pc.WorkingSetSize / 1048576.0, pc.PeakWorkingSetSize / 1048576.0
    return -1, -1


from PIL import Image
Image.MAX_IMAGE_PIXELS = None

print("baseline", peak_mb())
W, H = 50956, 25478
BAND = 2048
import numpy as np
for bi in range(3):
    y0, y1 = bi * BAND, min((bi + 1) * BAND, H)
    img = Image.open("Extremely large panorama.jpg")
    print("after open band", bi, peak_mb())
    img.load_only = (0, y0, W, y1)
    t0 = time.time()
    img.load()
    ws, pk = peak_mb(); print("after load   ", ws, "peak", pk, "load_s=%.1f" % (time.time() - t0))
    crop = img.crop((0, y0, W, y1))
    ws, pk = peak_mb(); print("after crop   ", ws, "peak", pk)
    a = np.asarray(crop, dtype=np.uint8)
    ws, pk = peak_mb(); print("after asarray", ws, "peak", pk, "base_is_none=", a.base is None)
    b = a.tobytes()
    ws, pk = peak_mb(); print("after tobytes", ws, "peak", pk, "len_mb=", len(b) // 1048576)
    del b, a, crop
    img.close()
    import ctypes as c2
    psapi = c2.WinDLL('psapi.dll')
    h = _k32.OpenProcess(0x100, False, os.getpid())   # PROCESS_SET_QUOTA
    ok = bool(psapi.EmptyWorkingSet(h)) if h else "no-handle"
    ws, pk = peak_mb(); print("after EWSet  ", ok, "ws", ws, "peak", pk)
