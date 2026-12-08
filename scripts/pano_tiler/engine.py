"""Tiling pipeline: equirect JPEG -> cube-face pyramid + preview + metadata.

Memory strategy (design.md section 4.3): the source is decoded ONCE into a temporary
row-major uint8 .npy file, then every level/face streams windows from it via stdio
seek/read (_NpyFileSource). File-cache pages stay in the system cache rather than
this process's working set (mmap would charge them to us, and this Windows build
refuses EmptyWorkingSet — verified in research/probe_rss3.py), so:

  Pass A peak = one full-size decode buffer (~W*H*3 bytes; Pillow commits it even for
               partial decodes) + one ~1 GB band chunk.
  Pass B peak = one source window (<=~1.2 GB on XL) + one S*S output face
               (rendered and freed per face) + row-strip temporaries.

A 100k x 50k source therefore needs at most ~one full frame buffer live, never the
whole image plus all faces (~38 GB would otherwise be required).
"""
import json
import os
import tempfile

import numpy as np
from PIL import Image

try:
    Image.MAX_IMAGE_PIXELS = None            # allow 100k x 50k sources
except Exception:
    pass

from .geometry import FACE_ORDER, PREVIEW_FACE_ORDER, build_levels, face_px, validate_levels
from .reproject import render_face_into

JPEG_QUALITY = 85


_MEM_PEAK_MB = 0.0


def _sample_peak_mb():
    """Read PeakWorkingSetSize into a running max.

    On this Windows build EmptyWorkingSet() RESETS PeakWorkingSetSize down to the
    post-eviction working set (verified in research/probe_rss4.py: 3086 MB ->
    ~1 MB after EWSet, regrows as pages re-fault). So sampling BEFORE every
    eviction and keeping the max reconstructs the true process peak."""
    global _MEM_PEAK_MB
    try:
        import ctypes, ctypes.wintypes as wt

        class PMC(ctypes.Structure):
            _fields_ = [('cb', ctypes.c_ulong), ('pfc', ctypes.c_size_t)] + \
                       [(n, ctypes.c_uint64) for n in (
                           'PeakWorkingSetSize', 'WorkingSetSize', 'QuotaPeakPagedPoolUsage',
                           'QuotaPagedPoolUsage', 'QuotaPeakNonPagedPoolUsage',
                           'QuotaNonPagedPoolUsage', 'PagefileUsage', 'PeakPageFileUsage')]

        psapi = ctypes.WinDLL('psapi.dll')
        k32 = ctypes.WinDLL('kernel32')
        k32.GetCurrentProcess.restype = wt.HANDLE
        fn = psapi.GetProcessMemoryInfo
        fn.restype = ctypes.c_int
        fn.argtypes = [wt.HANDLE, ctypes.POINTER(PMC), ctypes.c_uint]
        pmc = PMC()
        if fn(k32.GetCurrentProcess(), ctypes.byref(pmc), ctypes.sizeof(pmc)):
            v = max(pmc.PeakWorkingSetSize, pmc.WorkingSetSize) / 1048576.0
            if v > _MEM_PEAK_MB:
                _MEM_PEAK_MB = v
    except Exception:
        pass


def peak_mb():
    """High-water working set since process start (MB), EWSet-reset aware."""
    _sample_peak_mb()
    return _MEM_PEAK_MB


def _empty_working_set():
    """Evict this process's working-set pages (incl. file-backed) so peak RSS
    stays bounded by one decode buffer + one face window instead of accumulating
    the whole intermediate file in the OS cache. No-op where unsupported."""
    _sample_peak_mb()  # record this interval's high-water mark before EWSet resets it
    try:
        import ctypes, os as _os
        global _EWS_OK
        psapi = ctypes.WinDLL('psapi.dll')
        k32 = ctypes.WinDLL('kernel32')
        # PROCESS_SET_QUOTA | PROCESS_QUERY_INFORMATION — both required on this
        # Windows build (0x100 alone fails with ACCESS_DENIED; verified 2GB
        # eviction in research/probe_rss2.py). Re-opened per call: cheap.
        h = k32.OpenProcess(0x1100, False, _os.getpid())
        if h:
            try:
                psapi.EmptyWorkingSet(h)
                _EWS_OK += 1
            finally:
                k32.CloseHandle(h)
    except Exception:
        pass


def _dbg(phase):
    """Append a phase checkpoint + current working-set size when PANOTILER_RSS_LOG is set."""
    path = os.environ.get('PANOTILER_RSS_LOG')
    if not path:
        return
    try:
        import ctypes, ctypes.wintypes as wt

        class PMCA(ctypes.Structure):
            # Standard x64 layout: cb@0, PageFaultCount(SIZE_T)@8, PeakWS@16, WS@24.
            _fields_ = [('cb', ctypes.c_ulong), ('pfc', ctypes.c_size_t)] + \
                       [(n, ctypes.c_uint64) for n in (
                           'PeakWorkingSetSize', 'WorkingSetSize', 'QuotaPeakPagedPoolUsage',
                           'QuotaPagedPoolUsage', 'QuotaPeakNonPagedPoolUsage',
                           'QuotaNonPagedPoolUsage', 'PagefileUsage', 'PeakPagefileUsage')]

        psapi = ctypes.WinDLL('psapi.dll')
        k32 = ctypes.WinDLL('kernel32')
        fn = psapi.GetProcessMemoryInfo
        fn.restype = ctypes.c_int
        fn.argtypes = [wt.HANDLE, ctypes.POINTER(PMCA), ctypes.c_uint]
        pmc = PMCA()
        ok = fn(k32.GetCurrentProcess(), ctypes.byref(pmc), ctypes.sizeof(pmc))
        if not ok:
            ws = float('nan')
        else:
            # On this Windows build WorkingSetSize reads near-zero; PeakWorkingSetSize
            # tracks the live set (verified in research/probe_slots2.py). Report max.
            ws = max(pmc.PeakWorkingSetSize, pmc.WorkingSetSize) / 1048576.0
    except Exception:
        ws = float('nan')
    with open(path, 'a', encoding='utf-8') as fh:
        fh.write('%s\tws=%.0fMB\teks_ok=%d\n' % (phase, ws, _EWS_OK))


_EWS_OK = 0


# Pass A decodes the source ONCE (full load) through an eviction-wrapped reader:
# every ~256 MB of file reads we EmptyWorkingSet, so resident memory stays near
# (recently decoded frame rows + one read window) instead of letting the full
# buffer and the whole JPEG's file cache coexist. The frame is then streamed out
# in vertical bands this many rows tall via crop().tobytes() + stdio; each crop
# re-faults only its own rows from the page file.
BAND_ROWS = 1024


class _EvictingReader:
    """File-like passthrough that evicts the process working set every ~32 MB read.

    During the one-shot JPEG decode, firing EmptyWorkingSet frequently keeps
    already-decoded frame rows (dirty private pages) and the input file cache
    paged out as decoding progresses, so WS stays near a small rolling window
    instead of climbing to the full frame + whole-file cache (~5 GB on XL)."""

    def __init__(self, fobj):
        self._f = fobj
        self._budget = 32 << 20

    def read(self, n=-1):
        data = self._f.read(n)
        self._budget -= len(data)
        if self._budget <= 0:
            _empty_working_set()
            self._budget = 32 << 20
        return data

    def __getattr__(self, name):
        return getattr(self._f, name)


def _decode_to_npy(src_path, npy_path):
    """Pass A: decode the source once into a uint8 (H, W, 3) .npy file.

    Returns (W, H). Peak RSS stays near one recent frame window + one band chunk
    (XL: far below the ~4 GB full-buffer + file-cache sum of an unevicted run).
    """
    probe = Image.open(src_path)
    W, H = probe.size
    mode = probe.mode
    probe.close()

    import numpy.lib.format as nfmt
    with open(npy_path, 'wb') as f:
        nfmt.write_array_header_1_0(f, {'descr': np.dtype(np.uint8).str,
                                        'fortran_order': False, 'shape': (H, W, 3)})
        fh = open(src_path, 'rb')
        img = Image.open(_EvictingReader(fh))
        try:
            if mode != 'RGB':
                img = img.convert('RGB')
            img.load()                       # one full decode; EWSet every ~32 MB read
            _empty_working_set()             # drop whatever cache remains + unpin frame rows
            n_bands = (H + BAND_ROWS - 1) // BAND_ROWS
            for bi, y0 in enumerate(range(0, H, BAND_ROWS)):
                y1 = min(y0 + BAND_ROWS, H)
                band = img.crop((0, y0, W, y1)).tobytes()   # re-faults this row range only
                f.write(band)
                _empty_working_set()        # evict frame rows + .npy cache pages between bands
                if os.environ.get('PANOTILER_RSS_LOG') and bi % 4 == 3:
                    _dbg('A band %d/%d' % (bi + 1, n_bands))
        finally:
            img.close()
            fh.close()                       # Pillow does not own file objects we pass in
        _empty_working_set()
    return W, H


def slugify(filename):
    base = os.path.splitext(os.path.basename(filename))[0]
    out = []
    for ch in base.lower():
        if ch.isalnum():
            out.append(ch)
        elif not out or out[-1] != '-':
            out.append('-')
    return ''.join(out).strip('-') or 'pano'


class _ArraySource:
    """Serves RGB windows (clamped to bounds) from a numpy array as zero-copy views."""

    def __init__(self, arr):
        self.arr = np.ascontiguousarray(arr)
        self.H, self.W, _ = self.arr.shape

    def get(self, box):
        x0, y0, x1, y1 = box
        x0c, y0c = max(0, int(x0)), max(0, int(y0))
        x1c, y1c = min(self.W, int(x1)), min(self.H, int(y1))
        if x1c <= x0c or y1c <= y0c:
            return None
        return self.arr[y0c:y1c, x0c:x1c]


def _render_face(source, W, H, face, S):
    return render_face_into(face, S, lambda box: source.get(box), W, H)


def _save_tiles(fimg, zdir, face, size, tile_px):
    n = size // tile_px
    for row in range(n):
        for col in range(n):
            fimg.crop((col * tile_px, row * tile_px,
                       (col + 1) * tile_px, (row + 1) * tile_px)) \
                .save(os.path.join(zdir, '%s%d_%d.jpg' % (face, row, col)),
                      'JPEG', quality=JPEG_QUALITY)


def _half(img):
    """Exact /2 area-average downsample of an even-sized RGB face image."""
    return img.resize((img.width // 2, img.height // 2), Image.BOX)


def _write_pyramid(source, W, H, base, levels, prev_path):
    """Render each face ONCE at the top level from source; every coarser level (and the
    T x T preview band) is an exact /2 box chain of it — the same pyramid scheme as the
    hugin engine. Peak memory = one source window + one S*S face, identical to before."""
    T = levels[0]['tileSize']
    zdirs = {}
    for k in range(1, len(levels)):
        d = os.path.join(base, 'tiles', 'z%d' % k)
        os.makedirs(d, exist_ok=True)
        zdirs[k] = d
    prev = Image.new('RGB', (T, 6 * T))
    band_row = {face: i for i, face in enumerate(PREVIEW_FACE_ORDER)}
    for face in FACE_ORDER:
        img = _render_face(source, W, H, face, levels[-1]['size'])
        try:
            k = len(levels) - 1
            while True:
                size = levels[k]['size']
                if size != img.size[0]:
                    img = _half(img)
                if k == 0:
                    prev.paste(img, (0, band_row[face] * T))   # z0 only exists in the preview strip
                else:
                    _save_tiles(img, zdirs[k], face, size, T)
                if k == 0:
                    break
                k -= 1
        finally:
            img.close()
            _empty_working_set()   # drop this face's source pages before the next face
            if os.environ.get('PANOTILER_RSS_LOG'):
                _dbg('B face=%s' % face)
    prev.save(prev_path, 'JPEG', quality=90)


def write_pano(src_path, out_dir, pano_id=None):
    src_path = os.path.abspath(src_path)
    pano_id = pano_id or slugify(src_path)
    if os.environ.get('PANOTILER_RSS_LOG'):
        _dbg('start')
    probe = Image.open(src_path)
    W, H = probe.size
    probe.close()

    F = face_px(W)
    levels = build_levels(F)                 # coarsest -> finest
    validate_levels(levels)
    T = levels[0]['tileSize']

    base = os.path.join(out_dir, pano_id)
    os.makedirs(base, exist_ok=True)

    with tempfile.TemporaryDirectory(prefix='panotile_') as td:
        npy_path = os.path.join(td, 'src.npy')
        dw, dh = _decode_to_npy(src_path, npy_path)
        if (dw, dh) != (W, H):
            raise RuntimeError('source dims changed during decode: %s vs %s' % ((dw, dh), (W, H)))
        arr = np.load(npy_path, mmap_mode='r')   # file-backed read; pages evict under pressure
        source = _ArraySource(arr)
        if os.environ.get('PANOTILER_RSS_LOG'):
            _dbg('B start (mmap ready)')

        _write_pyramid(source, W, H, base, levels, os.path.join(base, 'preview.jpg'))
        del source, arr   # drop the memmap (releases its file handle so cleanup can remove src.npy)

    return write_outputs(base, pano_id, os.path.basename(src_path), W, H, levels, 'python')


def write_outputs(base, pano_id, src_file, W, H, levels, engine_name, peak=None):
    """Write pano.json + index.html for a finished panorama directory.

    `base` must already contain preview.jpg and tiles/z1../ from whichever
    engine produced them; this only finalizes metadata and the page stub.
    `peak` (MB) defaults to this process's EWSet-reset-aware high-water mark."""
    _sample_peak_mb()  # capture the interval after the final EWSet
    T = levels[0]['tileSize']
    meta = {
        'id': pano_id,
        'src': {'file': src_file, 'width': W, 'height': H},
        'faces': FACE_ORDER,
        'tilePx': T,
        'levels': [{'size': lv['size'], 'tileCount': lv['size'] // T} for lv in levels],
        'previewFaceOrder': PREVIEW_FACE_ORDER,
        'engine': engine_name,
        'peakRSS_MB': round(peak_mb() if peak is None else max(peak_mb(), peak), 1),
    }
    with open(os.path.join(base, 'pano.json'), 'w', encoding='utf-8') as fh:
        json.dump(meta, fh, indent=2)

    html = ('<!doctype html>\n<html lang="en"><head><meta charset="utf-8">\n'
            '<meta name="viewport" content="width=device-width, initial-scale=1, maximum-scale=1, user-scalable=no">\n'
            '<title>%s</title>\n<link rel="stylesheet" href="../../app/style.css">\n'
            '</head><body>\n<main id="pano" aria-label="Panorama viewer">\n'
            '<div id="loading">Loading panorama&#8230;</div>\n</main>\n'
            '<script src="../../app/lib/marzipano.js"></script>\n'
            '<script src="../../app/viewer.js"></script>\n</body></html>' % pano_id)
    with open(os.path.join(base, 'index.html'), 'w', encoding='utf-8') as fh:
        fh.write(html)

    return meta
