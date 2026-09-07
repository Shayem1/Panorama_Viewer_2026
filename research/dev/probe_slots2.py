"""Confirm the ctypes PROCESS_MEMORY_COUNTERS layout against known live pages."""
import ctypes, os, time
from ctypes import c_ulong, c_size_t, c_uint64, Structure
import ctypes.wintypes as wt


class PMCB(Structure):
    _fields_ = [('cb', c_ulong), ('pfc', c_size_t)] + \
               [(n, c_uint64) for n in (
                   'PeakWorkingSetSize', 'WorkingSetSize', 'QuotaPeakPagedPoolUsage',
                   'QuotaPagedPoolUsage', 'QuotaPeakNonPagedPoolUsage',
                   'QuotaNonPagedPoolUsage', 'PagefileUsage', 'PeakPagefileUsage')]


psapi = ctypes.CDLL('psapi.dll')
k32 = ctypes.WinDLL('kernel32')
fn = psapi.GetProcessMemoryInfo
fn.restype = ctypes.c_int
fn.argtypes = [wt.HANDLE, ctypes.POINTER(PMCB), ctypes.c_uint]

print('sizeof', ctypes.sizeof(PMCB))
for nm, _ in PMCB._fields_:
    print(nm, getattr(PMCB, nm).offset)


def show(label):
    pmc = PMCB()
    ok = fn(k32.GetCurrentProcess(), ctypes.byref(pmc), ctypes.sizeof(pmc))
    print('%s ok=%d PFC=%.0f PeakWS=%.1fMB WS=%.1fMB PagefileUsage=%.1fMB' % (
        label, ok, pmc.pfc, pmc.PeakWorkingSetSize / 1048576.0,
        pmc.WorkingSetSize / 1048576.0, pmc.PagefileUsage / 1048576.0))


show('baseline')
blk = bytearray(2 << 30)
for i in range(0, len(blk), 4096):
    blk[i] = 1
time.sleep(0.2)
show('after_touch_2GB')
h = k32.OpenProcess(0x1100, False, os.getpid())
print('EWSet ->', bool(psapi.EmptyWorkingSet(h)))
k32.CloseHandle(h)
time.sleep(0.3)
show('after_EWSet')
