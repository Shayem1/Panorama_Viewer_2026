"""Tiling path via Hugin nona (fast, higher memory) — scripts/pano_tiler/hugin_engine.py.

Strategy: run nona as a child process ONCE at the top-level face size F. nona loads
the whole source image into RAM (~W*H*3 bytes plus six faces), so this path trades
peak memory for speed (XL measured: ~118 s in nona vs ~1940 s numpy reprojection —
see plan/decisions.md). All coarser levels are then built by downsampling the six
face TIFFs in-process with an exact /2 box chain, so no level is ever re-derived
from the source.

Peak memory = max(nona child, one F-px face + one half-size working image here),
which on a 16 GB machine limits this path to roughly <=35 MPixel sources; use the
default `--engine python` for anything bigger (flat ~1-2 GB profile).

Requires the vendored Hugin under vendor/hugin/ (Hugin/bin/nona.exe + System64 DLLs).
"""
import os
import subprocess
import threading
import time

from PIL import Image

try:
    Image.MAX_IMAGE_PIXELS = None            # allow 100k x 50k sources
except Exception:
    pass

from .engine import JPEG_QUALITY, _empty_working_set, slugify, write_outputs
from .geometry import FACE_ORDER, PREVIEW_FACE_ORDER, build_levels, face_px, validate_levels


_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
HUGIN_DIR = os.path.join(_ROOT, 'vendor', 'hugin')
NONA_EXE = os.path.join(HUGIN_DIR, 'Hugin', 'bin', 'nona.exe')
DLL_DIRS = [os.path.join(HUGIN_DIR, 'System64'), os.path.join(HUGIN_DIR, 'Hugin', 'bin')]

# nona emits face0000..face0005 in PTO i-line order (verified: research/cmp_nona.py)
NONA_FACE_ORDER = ['f', 'b', 'u', 'd', 'l', 'r']


def find_nona():
    """Return the nona.exe path if a usable vendored Hugin is present, else None."""
    if os.path.isfile(NONA_EXE) and all(os.path.isdir(d) for d in DLL_DIRS):
        return NONA_EXE
    return None


def build_pto(src_abs, F):
    """PTO project mapping the equirect source to six F-px cube faces.

    Template verified against pannellum's generate.py defaults (research/cmp_nona.py)."""
    with Image.open(src_abs) as im:
        W, H = im.size
    img_line = ('i a0 b0 c0 d0 e0 f4 h{h} w{w} n"{n}" r0 v360'
                .format(h=H, w=W, n=src_abs))
    return "\n".join([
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
    ])


def _child_peak_mb(pid):
    """Sample the child's Peak/WorkingSet every ~150 ms until it exits; return peak MB."""
    import ctypes, ctypes.wintypes as wt

    class PMC(ctypes.Structure):
        # Standard x64 layout: cb@0, PageFaultCount(SIZE_T)@8, PeakWS@16, WS@24.
        _fields_ = [('cb', ctypes.c_ulong), ('pfc', ctypes.c_size_t)] + \
                   [(n, ctypes.c_uint64) for n in (
                       'PeakWorkingSetSize', 'WorkingSetSize', 'QuotaPeakPagedPoolUsage',
                       'QuotaPagedPoolUsage', 'QuotaPeakNonPagedPoolUsage',
                       'QuotaNonPagedPoolUsage', 'PagefileUsage', 'PeakPageFileUsage')]

    psapi = ctypes.WinDLL('psapi.dll')
    k32 = ctypes.WinDLL('kernel32')
    k32.OpenProcess.restype = wt.HANDLE
    fn = psapi.GetProcessMemoryInfo
    fn.restype = ctypes.c_int
    fn.argtypes = [wt.HANDLE, ctypes.POINTER(PMC), ctypes.c_uint]
    # PROCESS_ALL_ACCESS: GetProcessMemoryInfo needs QUERY_LIMITED_INFORMATION and
    # WaitForSingleObject on a process handle empirically requires this full mask —
    # bit-bisection showed it fails (ERROR_ACCESS_DENIED) without high bits.
    h = k32.OpenProcess(0x1F0FFF, False, pid)
    if not h:
        print("  [watch] OpenProcess failed, err=%s" % k32.GetLastError())
        return -1.0
    best = 0.0
    pmc = PMC()
    try:
        while True:
            if fn(h, ctypes.byref(pmc), ctypes.sizeof(pmc)):
                v = max(pmc.PeakWorkingSetSize, pmc.WorkingSetSize) / 1048576.0
                best = max(best, v)
            if k32.WaitForSingleObject(h, 150) == 0:   # WAIT_OBJECT_0: child exited
                break
    finally:
        k32.CloseHandle(h)
    return best


def _run_nona(src_abs, workdir):
    """Run nona in `workdir`; return (faces dict char->tiff path, elapsed_s, child_peak_mb)."""
    F = face_px(Image.open(src_abs).size[0])
    pto_path = os.path.join(workdir, 'cubic.pto')
    with open(pto_path, 'w', encoding='utf-8') as fh:
        fh.write(build_pto(src_abs, F))

    env = dict(os.environ)
    env['PATH'] = os.pathsep.join(DLL_DIRS + [env.get('PATH', '')])
    t0 = time.time()
    proc = subprocess.Popen([NONA_EXE, '-d', '-o', 'face', pto_path], cwd=workdir,
                            env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)

    peak_holder = [-1.0]

    def poller():
        peak_holder[0] = _child_peak_mb(proc.pid)

    th = threading.Thread(target=poller, daemon=True)
    th.start()
    for line in iter(proc.stdout.readline, b''):
        print("  [nona]", line.decode(errors='replace').rstrip())
    proc.wait()
    th.join(timeout=10)
    elapsed = time.time() - t0

    if proc.returncode != 0:
        raise RuntimeError('nona exited with code %s' % proc.returncode)
    faces = {}
    for i, ch in enumerate(NONA_FACE_ORDER):
        p = os.path.join(workdir, 'face%04d.tif' % i)
        if not os.path.isfile(p):
            raise RuntimeError('nona did not produce %s' % p)
        faces[ch] = p
    print("hugin: nona done in %.1f s (child peak RSS ~%.0f MB)" % (elapsed, peak_holder[0]))
    return faces, elapsed, max(peak_holder[0], 0.0)


def _write_face_pyramid(face_img, char, levels, T, base, preview):
    """Downsample one F-px face through every level, writing tiles + the preview band."""
    K = len(levels) - 1                     # finest z-index (levels[K]['size'] == F)
    cur = face_img
    for k in range(K, -1, -1):              # z=K ... z=0, exact /2 chain
        S = levels[k]['size']
        if cur.size[0] != S:
            old = cur
            cur = cur.resize((S, S), Image.BOX)   # box at exactly 0.5 scale = area average
            old.close()
        if k >= 1:
            zdir = os.path.join(base, 'tiles', 'z%d' % k)
            n = S // T
            for row in range(n):
                for col in range(n):
                    cur.crop((col * T, row * T, (col + 1) * T, (row + 1) * T)) \
                        .save(os.path.join(zdir, '%s%d_%d.jpg' % (char, row, col)),
                              'JPEG', quality=JPEG_QUALITY)
        else:
            band = PREVIEW_FACE_ORDER.index(char)
            preview.paste(cur, (0, band * T))


def write_pano_hugin(src_path, out_dir, pano_id=None):
    """Hugin-nona variant of engine.write_pano; same output layout and meta keys."""
    src_path = os.path.abspath(src_path)
    with Image.open(src_path) as im:
        W, H = im.size
    if pano_id is None:
        pano_id = slugify(os.path.basename(src_path))
    F = face_px(W)
    levels = build_levels(F)
    validate_levels(levels)
    T = levels[0]['tileSize']

    base = os.path.join(out_dir, pano_id)
    for k in range(1, len(levels)):          # z0 rendered only into preview.jpg
        os.makedirs(os.path.join(base, 'tiles', 'z%d' % k), exist_ok=True)

    import shutil
    # absolute: nona runs with cwd=workdir, so relative paths would not resolve
    workdir = os.path.abspath(os.path.join(base, '.hugin_tmp'))
    if os.path.isdir(workdir):
        shutil.rmtree(workdir)
    os.makedirs(workdir)
    child_peak = 0.0
    try:
        faces, _, child_peak = _run_nona(src_path, workdir)

        preview = Image.new('RGB', (T, 6 * T))
        for ch in FACE_ORDER:                # one face at a time; free each before the next
            img = Image.open(faces[ch])      # F x F TIFF
            _write_face_pyramid(img.convert('RGB') if img.mode != 'RGB' else img,
                                ch, levels, T, base, preview)
            img.close()
            _empty_working_set()             # drop face pages between faces
        preview.save(os.path.join(base, 'preview.jpg'), 'JPEG', quality=90)
        preview.close()
    finally:
        shutil.rmtree(workdir, ignore_errors=True)

    # child process RSS is not visible to our self-probe; report the worse of both
    return write_outputs(base, pano_id, os.path.basename(src_path), W, H, levels, 'hugin', peak=child_peak)
