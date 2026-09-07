"""Measure peak working set (RSS) of a full RGB decode of the XL panorama."""
import ctypes, ctypes.wintypes, sys
from PIL import Image

Image.MAX_IMAGE_PIXELS = None


def peak_rss_mb():
    class PMC(ctypes.Structure):
        _fields_ = [
            ("cb", ctypes.c_ulong),
            ("PageFaultCount", ctypes.c_ulong),
            ("PeakWorkingSetSize", ctypes.c_uint64),
            ("WorkingSetSize", ctypes.c_uint64),
            ("QuotaPeakPagedPoolUsage", ctypes.c_uint64),
            ("QuotaPagedPoolUsage", ctypes.c_uint64),
            ("QuotaPeakNonPagedPoolUsage", ctypes.c_uint64),
            ("QuotaNonPagedPoolUsage", ctypes.c_uint64),
            ("PagefileUsage", ctypes.c_uint64),
            ("PeakPagefileUsage", ctypes.c_uint64),
        ]

    psapi = ctypes.CDLL("psapi.dll")
    k32 = ctypes.windll.kernel32
    fn = psapi.GetProcessMemoryInfo
    fn.restype = ctypes.c_int
    fn.argtypes = [ctypes.wintypes.HANDLE, ctypes.POINTER(PMC), ctypes.c_uint]

    pmc = PMC()
    ok = fn(k32.GetCurrentProcess(), ctypes.byref(pmc), ctypes.sizeof(pmc))
    if not ok:
        return -(k32.GetLastError())
    return pmc.PeakWorkingSetSize / 1e6


path = "Extremely large panorama.jpg"
w, h = (50956, 25478)
print(f"source {w}x{h} raw RGB bytes ~{(w*h*3)/1e6:.0f} MB")

img = Image.open(path)
before = peak_rss_mb()
print("RSS before load MB:", round(before, 1))
buf = img.load()          # force full decode
after = peak_rss_mb()
print("peak RSS after FULL decode MB:", round(after, 1))
img.close()
