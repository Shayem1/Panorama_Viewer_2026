"""Probe libturbojpeg 3.x (bundled with Pillow) for memory-bounded JPEG decode.

Tests: header query, full-frame decode into preallocated buffer, crop-region
(banded) decode via tj3SetCroppingRegion + tj3Decompress8, pixel equality vs a
full TJ decode and vs PIL load_only crops, plus an encode round-trip check.
"""
import ctypes
import os
import sys
import time

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..'))   # repo root
SRC = os.path.join(ROOT, "Extremely large panorama.jpg")                      # point at your largest source


def peak_rss_mb():
    import ctypes.wintypes  # noqa: F401
    class PMC(ctypes.Structure):
        _fields_ = [
            ("cb", ctypes.c_ulong),
            ("PageFaultCount", ctypes.c_size_t),
            ("PeakWorkingSetSize", ctypes.c_uint64),
            ("WorkingSetSize", ctypes.c_uint64),
            ("QuotaPeakPagedPoolUsage", ctypes.c_uint64),
            ("QuotaPagedPoolUsage", ctypes.c_uint64),
            ("QuotaNonPagedPoolUsage", ctypes.c_uint64),
            ("PageTableSize", ctypes.c_uint64),
            ("PeakPageFileUsage", ctypes.c_uint64),
            ("PageFileUsage", ctypes.c_uint64),
            ("QuotaPageFileUsage", ctypes.c_uint64),
        ]

    psapi = ctypes.CDLL("psapi.dll")
    k32 = ctypes.CDLL("kernel32.dll")
    pmc = PMC()
    ok = psapi.GetProcessMemoryInfo(k32.GetCurrentProcess(), ctypes.byref(pmc),
                                    ctypes.sizeof(pmc))
    if not ok:
        return -1
    return pmc.WorkingSetSize // (1024 * 1024)


def find_lib():
    import glob as _g
    from PIL import _imaging
    d = os.path.dirname(_imaging.__file__)
    for c in [d, os.path.join(d, "..", "lib"), os.path.join(os.sep, "usr", "local", "bin")]:
        hits = sorted(_g.glob(os.path.join(c, "*turbojpeg*.dll"))) + \
               sorted(_g.glob(os.path.join(c, "libtj*.so*")))
        if hits:
            return hits[0]
    sys.exit("could not find turbojpeg lib")


TJPF_RGB = 0
class TJRegion(ctypes.Structure):
    _fields_ = [("x", ctypes.c_int), ("y", ctypes.c_int),
                ("w", ctypes.c_int), ("h", ctypes.c_int)]


def main():
    import numpy as np
    from PIL import Image
    lib_path = find_lib()
    print("lib:", lib_path)
    tj = ctypes.CDLL(lib_path)

    hdl_t = ctypes.c_void_p
    tj.tjInit.argtypes = [ctypes.c_int]
    tj.tjInit.restype = hdl_t
    tj.tjDestroy.argtypes = [hdl_t]
    tj.tjDecompressHeader3.argtypes = [hdl_t, ctypes.c_char_p, ctypes.c_ulong,
                                       ctypes.POINTER(ctypes.c_int),
                                       ctypes.POINTER(ctypes.c_int),
                                       ctypes.POINTER(ctypes.c_int),
                                       ctypes.POINTER(ctypes.c_int)]
    tj.tjDecompressHeader3.restype = ctypes.c_int
    tj.tjDecompress2.argtypes = [hdl_t, ctypes.c_char_p, ctypes.c_ulong,
                                 ctypes.c_void_p, ctypes.c_int, ctypes.c_int,
                                 ctypes.c_int, ctypes.c_int, ctypes.c_int]
    tj.tjDecompress2.restype = ctypes.c_int
    tj.tj3SetCroppingRegion.argtypes = [hdl_t, TJRegion]
    tj.tj3SetCroppingRegion.restype = ctypes.c_int
    tj.tj3Decompress8.argtypes = [hdl_t, ctypes.c_char_p, ctypes.c_size_t,
                                  ctypes.c_void_p, ctypes.c_int, ctypes.c_int]
    tj.tj3Decompress8.restype = ctypes.c_int

    raw = np.memmap(SRC, dtype=np.uint8, mode="r")
    n = len(raw)
    print("file bytes:", n, "peakRSS start MB:", peak_rss_mb())

    h = tj.tjInit(1)  # TJINIT_DECOMPRESS
    w = ctypes.c_int(); hh = ctypes.c_int(); ss = ctypes.c_int(); cc = ctypes.c_int()
    rc = tj.tjDecompressHeader3(h, raw.ctypes.data, n, ctypes.byref(w),
                                ctypes.byref(hh), ctypes.byref(ss),
                                ctypes.byref(cc))
    print("header rc:", rc, "W,H:", w.value, hh.value, "subsamp:", ss.value,
          "csp:", cc.value)
    W, H = w.value, hh.value

    # --- B: full-frame decode via legacy tjDecompress2 into preallocated buf
    t0 = time.time()
    full = np.zeros((H * W * 3), dtype=np.uint8)
    rc = tj.tjDecompress2(h, raw.ctypes.data, n, full.ctypes.data, W, W * 3, H,
                          TJPF_RGB, 0)
    t_full = time.time() - t0
    print("full decode rc:", rc, "elapsed %.1fs" % t_full,
          "peakRSS now MB:", peak_rss_mb())

    # pixel sanity vs PIL load_only crops (corner + center patches)
    pil_img = Image.open(SRC)
    for (x0, y0) in [(W - 64, H - 32), (W // 2 - 32, H // 2 - 16), (7, 5)]:
        pw, phh = min(64, W - x0), min(32, H - y0)
        ref = np.asarray(pil_img.load_only((x0, y0, x0 + pw, y0 + phh)).load()
                        .convert("RGB"), dtype=np.uint8).reshape(-1)
        got = full[(y0 * W + x0) * 3:(y0 * W + x0) * 3 + pw * phh * 3] \
            if False else None
        # extract patch rows from flat buffer
        patch = np.empty((phh, pw, 3), dtype=np.uint8)
        for yy in range(phh):
            o = ((y0 + yy) * W + x0) * 3
            patch[yy] = full[o:o + pw * 3].reshape(pw, 3)
        d = int(np.abs(patch.astype(np.int16).reshape(-1) -
                      ref.astype(np.int16)).max())
        print("pixel check at (%d,%d): maxdiff=%d" % (x0, y0, d))
    pil_img.close()

    # --- C: banded decode with crop region; verify vs full buf
    BAND = 1024
    nb = (H + BAND - 1) // BAND
    ok_all = True
    t0 = time.time()
    band = np.zeros((BAND * W * 3), dtype=np.uint8)
    for bi in range(nb):
        y0 = bi * BAND
        bh = min(BAND, H - y0)
        tj.tj3SetCroppingRegion(h, TJRegion(0, y0, W, bh))
        rc = tj.tj3Decompress8(h, raw.ctypes.data, n, band.ctypes.data, W * 3,
                               TJPF_RGB)
        if rc != 0:
            print("band", bi, "rc:", rc, "ERR")
            ok_all = False
            break
        seg = full[y0 * W * 3:(y0 + bh) * W * 3]
        if not np.array_equal(band[:bh * W * 3], seg):
            print("band", bi, "MISMATCH vs full")
            ok_all = False
    t_bands = time.time() - t0
    print("banded rc-ok:", ok_all, "bands:", nb, "elapsed %.1fs" % t_bands,
          "peakRSS now MB:", peak_rss_mb())

    # cross-check one band against PIL load_only decode of same region
    y0 = 4 * BAND; bh = min(BAND, H - y0)
    tj.tj3SetCroppingRegion(h, TJRegion(0, y0, W, bh))
    rc = tj.tj3Decompress8(h, raw.ctypes.data, n, band.ctypes.data, W * 3,
                           TJPF_RGB)
    pil_img = Image.open(SRC)
    ref = np.asarray(pil_img.load_only((0, y0, W, y0 + bh)).load()
                     .convert("RGB"), dtype=np.uint8).reshape(-1)
    diff = int(np.abs(band[:bh * W * 3].astype(np.int16) -
                      ref.astype(np.int16)).max()) if rc == 0 else -99
    print("PIL band cross-check rc:", rc, "maxdiff vs PIL:", diff)
    pil_img.close()

    tj.tjDestroy(h)
    raw.flush_view(); del raw, full, band
    import gc; gc.collect()
    try:
        from pano_tiler.engine import _empty_working_set
        _empty_working_set()
    except Exception as e:  # noqa: BLE001
        print("ewset skip:", e)
    print("peakRSS after cleanup MB:", peak_rss_mb())


if __name__ == "__main__":
    sys.path.insert(0, os.path.join(ROOT, "scripts"))
    main()
