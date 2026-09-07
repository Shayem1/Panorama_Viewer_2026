"""Verify EmptyWorkingSet bounds WS growth while touching np.memmap('r') pages."""
import ctypes, ctypes.wintypes as wt, os, tempfile
import numpy as np


def ewset():
    psapi = ctypes.WinDLL('psapi.dll'); k32 = ctypes.WinDLL('kernel32')
    h = k32.OpenProcess(0x1100, False, os.getpid())
    if h:
        try:
            psapi.EmptyWorkingSet(h)
        finally:
            k32.CloseHandle(h)


class PMC(ctypes.Structure):
    _fields_ = [('cb', ctypes.c_ulong), ('pfc', ctypes.c_size_t)] + \
               [(n, ctypes.c_uint64) for n in (
                   'PeakWorkingSetSize', 'WorkingSetSize', 'QuotaPeakPagedPoolUsage',
                   'QuotaPagedPoolUsage', 'QuotaPeakNonPagedPoolUsage',
                   'QuotaNonPagedPoolUsage', 'PagefileUsage', 'PeakPagefileUsage')]


def ws_mb():
    psapi = ctypes.WinDLL('psapi.dll'); k32 = ctypes.WinDLL('kernel32')
    fn = psapi.GetProcessMemoryInfo
    fn.restype = ctypes.c_int
    fn.argtypes = [wt.HANDLE, ctypes.POINTER(PMC), ctypes.c_uint]
    p = PMC()
    ok = fn(k32.GetCurrentProcess(), ctypes.byref(p), ctypes.sizeof(p))
    return max(p.PeakWorkingSetSize, p.WorkingSetSize) / 1048576.0


tmpdir = tempfile.mkdtemp(prefix='mmprobe_')
path = os.path.join(tmpdir, 'big.bin')
with open(path, 'wb') as f:
    chunk = (np.arange(64 * 1024 * 1024, dtype=np.uint8) % 251).tobytes()
    for _ in range(32):
        f.write(chunk)

arr = np.memmap(path, dtype=np.uint8, mode='r', shape=(2 ** 31,))
print('baseline ws=%.0f MB' % ws_mb(), flush=True)
CHUNK = 64 << 20
maxws = ws_mb()
for off in range(0, 2 ** 31, CHUNK):
    arr[off:off + CHUNK].sum()   # fault this 64 MB chunk into WS
    ewset()                      # evict all clean file-backed pages
    w = ws_mb(); maxws = max(maxws, w)
    if (off // CHUNK) % 16 == 0:
        print('touched=%.2f GB  ws=%.0f MB' % (off / 2 ** 30, w), flush=True)

print('RESULT maxWS_MB=%.0f  (bounded means well under 2048)' % maxws)
os.remove(path); os.rmdir(tmpdir)
