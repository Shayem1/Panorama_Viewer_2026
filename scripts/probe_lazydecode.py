"""Probe: can we lazily decode row bands of a huge JPEG (peak RSS bounded)?"""
import ctypes, sys
from PIL import Image

Image.MAX_IMAGE_PIXELS = None


def peak_rss_mb():
    class PROCESS_MEMORY_COUNTERS(ctypes.Structure):
        _fields_ = [
            ("cb", ctypes.c_ulong),
            ("PageFaultCount", ctypes.c_ulong),
            ("PeakWorkingSetSize", ctypes.c_size_t),
            ("WorkingSetSize", ctypes.c_size_t),
            ("QuotaPeakPagedPoolUsage", ctypes.c_size_t),
            ("QuotaPagedPoolUsage", ctypes.c_size_t),
            ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t),
            ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
            ("PagefileUsage", ctypes.c_size_t),
            ("PeakPagefileUsage", ctypes.c_size_t),
        ]

    pmc = PROCESS_MEMORY_COUNTERS()
    k32 = ctypes.windll.kernel32
    psapi = ctypes.windll.psapi
    ok = psapi.GetProcessMemoryInfo(k32.GetCurrentProcess(),
                                    ctypes.byref(pmc), ctypes.sizeof(pmc))
    if not ok:
        return -(k32.GetLastError())
    return pmc.PeakWorkingSetSize / 1e6


path = "Extremely large panorama.jpg"
img = Image.open(path)
print("size:", img.size, "mode:", img.mode)

w, h = img.size
bands = [(0, 0, w, 256), (0, h // 2 - 128, w, h // 2 + 128), (0, h - 256, w, h)]
for i, box in enumerate(bands):
    band = img.crop(box)
    px = list(band.getdata())[:64]
    print(f"band {i} box={box} ok size={band.size} mode={band.mode}")

band_peak = peak_rss_mb()
print("peak RSS after bands MB:", round(band_peak, 1))

if len(sys.argv) > 1 and sys.argv[1] == "full":
    img2 = Image.open(path)
    img2.load()  # full decode of the whole image
    print("peak RSS after FULL decode MB:", round(peak_rss_mb(), 1))
img.close()
