"""Test the Hugin nona reprojection pipeline on sample panoramas.

Builds a PTO project (same template as pannellum/utils/multires/generate.py),
runs nona to emit 6 cube-face TIFFs, reports timing + peak RSS of the child.
Face order emitted by nona (order of i-lines): f b u d l r.
"""
import ctypes
import os
import subprocess
import sys
import time

from PIL import Image
Image.MAX_IMAGE_PIXELS = None

PROJ = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(PROJ)
NONA = os.path.join(ROOT, "vendor", "hugin", "Hugin", "bin", "nona.exe")
SYSTEM64 = os.path.join(ROOT, "vendor", "hugin", "System64")


class PMC(ctypes.Structure):
    _fields_ = [
        ("cb", ctypes.c_ulong),
        ("PageFaultCount", ctypes.c_size_t),
        ("PeakWorkingSetSize", ctypes.c_uint64),
        ("WorkingSetSize", ctypes.c_uint64),
        ("QuotaPeakPagedPoolUsage", ctypes.c_uint64),
        ("QuotaPagedPoolUsage", ctypes.c_uint64),
        ("QuotaPeakNonPagedPoolUsage", ctypes.c_uint64),
        ("QuotaNonPagedPoolUsage", ctypes.c_uint64),
        ("PagefileUsage", ctypes.c_uint64),
        ("PeakPagefileUsage", ctypes.c_uint64),
    ]

_PSAPI = ctypes.CDLL("psapi.dll")
_K32 = ctypes.CDLL("kernel32.dll")
_PSAPI.GetProcessMemoryInfo.argtypes = [ctypes.c_void_p, ctypes.POINTER(PMC), ctypes.c_uint]


def sample_ws_mb(handle):
    pc = PMC()
    pc.cb = ctypes.sizeof(pc)
    if _PSAPI.GetProcessMemoryInfo(handle, ctypes.byref(pc), pc.cb):
        return int(pc.WorkingSetSize) / (1024 * 1024)
    return None


def watch_peak(pid, stop_evt):
    """Sample the child's WorkingSet every ~150 ms until stop_evt; return peak MB."""
    # PROCESS_QUERY_LIMITED_INFORMATION
    handle = _K32.OpenProcess(0x1000, False, pid)
    if not handle:
        print("  [watch] could not open process handle")
        return -1.0
    best = 0.0
    try:
        while not stop_evt.is_set():
            v = sample_ws_mb(handle)
            if v is not None:
                best = max(best, v)
            _K32.WaitForSingleObject(handle, 150)  # exits early if child died
    finally:
        _K32.CloseHandle(handle)
    return best


def build_pto(src_abs, out_prefix, F):
    from PIL import Image
    with Image.open(src_abs) as im:
        W, H = im.size
    img_line = ('i a0 b0 c0 d0 e0 f4 h{h} w{w} n"{n}" r0 v360'
                .format(h=H, w=W, n=src_abs))
    lines = [
        "p E0 R0 f0 h{F} w{F} n\"TIFF_m\" u0 v90".format(F=F),
        "m g1 i0 m2 p0.00784314",
        img_line + " p0 y0",      # 0 front
        img_line + " p0 y180",    # 1 back
        img_line + " p-90 y0",    # 2 up
        img_line + " p90 y0",     # 3 down
        img_line + " p0 y90",     # 4 left
        img_line + " p0 y-90",    # 5 right
        "v",
        "*",
    ]
    return "\n".join(lines)


def main():
    src = sys.argv[1]
    outdir = sys.argv[2]
    F = int(sys.argv[3]) if len(sys.argv) > 3 else 0
    os.makedirs(outdir, exist_ok=True)
    src_abs = os.path.abspath(src)
    from pano_tiler.geometry import face_px
    if not F:
        with Image.open(src_abs) as im:
            F = face_px(im.size[0])
    pto_path = os.path.abspath(os.path.join(outdir, "cubic.pto"))
    with open(pto_path, "w", encoding="utf-8") as f:
        f.write(build_pto(src_abs, "face", F))
    print("F =", F)

    import threading
    env = dict(os.environ)
    env["PATH"] = SYSTEM64 + os.pathsep + os.path.dirname(NONA) + os.pathsep + env.get("PATH", "")
    t0 = time.time()
    # run nona with cwd=outdir so relative output prefix works
    proc = subprocess.Popen(
        [NONA, "-d", "-o", "face", pto_path],
        cwd=outdir, env=env,
        stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    stop_evt = threading.Event()
    peak_holder = [-1.0]

    def poller():
        peak_holder[0] = watch_peak(proc.pid, stop_evt)

    th = threading.Thread(target=poller, daemon=True)
    th.start()
    for line in iter(proc.stdout.readline, b""):
        print("  [nona]", line.decode(errors="replace").rstrip())
    proc.wait()
    stop_evt.set()
    th.join(timeout=10)
    elapsed = time.time() - t0
    faces = sorted(os.listdir(outdir))
    print("exit =", proc.returncode, "elapsed_s = %.1f" % elapsed,
          "peakRSS_MB(child) ~%.0f" % peak_holder[0])
    for fn in faces:
        p = os.path.join(outdir, fn)
        if os.path.isfile(p):
            print("  %-24s %8.1f MB" % (fn, os.path.getsize(p) / 1e6))


if __name__ == "__main__":
    sys.path.insert(0, os.path.join(ROOT, "scripts"))
    main()
