"""Identify which raw struct offset holds WS/peak on this Windows build, and map phase peaks."""
import ctypes, os, time, subprocess
from ctypes import c_ulong, c_uint64, Structure


class PMCA(Structure):
    _fields_ = [('cb', c_ulong), ('PageFaultCount', c_ulong)] + \
               [(n, c_uint64) for n in (
                   'PeakWorkingSetSize', 'WorkingSetSize', 'QuotaPeakPagedPoolUsage',
                   'QuotaPagedPoolUsage', 'QuotaPeakNonPagedPoolUsage',
                   'QuotaNonPagedPoolUsage', 'PagefileUsage', 'PeakPagefileUsage')]


def os_truth():
    out = subprocess.check_output(
        ['powershell', '-NoProfile', '-Command',
         '$p=Get-Process -Id %d; "$($p.WorkingSet64) $($p.PeakWorkingSet64)"' % os.getpid()])
    ws, pk = out.decode().strip().split()
    return int(ws) / 1048576.0, int(pk) / 1048576.0


def snap(label):
    import ctypes.wintypes as wt
    psapi = ctypes.CDLL('psapi.dll')
    k32 = ctypes.WinDLL('kernel32')
    fn = psapi.GetProcessMemoryInfo
    fn.restype = ctypes.c_int
    fn.argtypes = [wt.HANDLE, ctypes.POINTER(PMCA), ctypes.c_uint]
    pmc = PMCA()
    ok = fn(k32.GetCurrentProcess(), ctypes.byref(pmc), ctypes.sizeof(pmc))
    raw = (ctypes.c_ubyte * 72).from_address(ctypes.addressof(pmc))
    v = [int.from_bytes(bytes(raw[o:o + 8]), 'little') / 1048576.0 for o in range(0, 64, 8)]
    try:
        t_ws, t_pk = os_truth()
        truth = 'OS ws=%.0f pk=%.0f' % (t_ws, t_pk)
    except Exception as e:
        truth = 'os-err %s' % e
    print('%s ok=%d slots[8..64)MB=[%s]  %s' % (label, ok, ', '.join('%.0f' % x for x in v), truth))
    return pmc


def main():
    snap('baseline')
    blk = bytearray(2 << 30)
    for i in range(0, len(blk), 4096):
        blk[i] = 1
    time.sleep(0.2)
    snap('after_touch_2GB')

    import ctypes.wintypes as wt
    k32 = ctypes.WinDLL('kernel32')
    psapi = ctypes.CDLL('psapi.dll')
    h = k32.OpenProcess(0x1100, False, os.getpid())
    psapi.EmptyWorkingSet(h)
    k32.CloseHandle(h)
    time.sleep(0.3)
    snap('after_EWSet')


if __name__ == '__main__':
    main()
