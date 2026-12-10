"""CLI: tile one equirectangular panorama into webroot/pano/<id>/."""
import argparse
import os
import sys
import time


def _peak_rss_mb():
    # PeakWorkingSetSize is the trustworthy field on this Windows build
    # (verified in research/probe_rss4.py: 3 GB alloc -> ~3086 MB; the
    # WorkingSetSize field reads ~0 and PageFaultCount is not a size).
    try:
        import ctypes, ctypes.wintypes

        class PMC(ctypes.Structure):
            _fields_ = [
                ("cb", ctypes.c_ulong),
                ("PageFaultCount", ctypes.c_size_t),  # SIZE_T -> forces x64 alignment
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
        k32 = ctypes.WinDLL("kernel32")
        k32.GetCurrentProcess.restype = ctypes.wintypes.HANDLE
        fn = psapi.GetProcessMemoryInfo
        fn.restype = ctypes.c_int
        fn.argtypes = [ctypes.wintypes.HANDLE, ctypes.POINTER(PMC), ctypes.c_uint]
        pmc = PMC()
        ok = fn(k32.GetCurrentProcess(), ctypes.byref(pmc), ctypes.sizeof(pmc))
        if not ok:
            return -k32.GetLastError()
        return max(pmc.PeakWorkingSetSize, pmc.WorkingSetSize) / (1024.0 * 1024.0)
    except Exception as exc:
        print("  (RSS probe unavailable: %s)" % exc)
    return -1.0


def main(argv=None):
    ap = argparse.ArgumentParser(description="Tile an equirectangular panorama for Panoviewer.")
    ap.add_argument("src")
    ap.add_argument("--id", dest="pano_id", default=None)
    ap.add_argument("--out", default=os.path.join("webroot", "pano"))
    # python: pure-Pillow/numpy, flat ~1-2 GB peak (slow on huge inputs).
    # hugin: nona child at top level + face downsample chain (~12x faster but the
    #        child holds the whole decoded source in RAM; needs vendor/hugin/).
    ap.add_argument("--engine", choices=["python", "hugin"], default="python")
    # Publish stamps: every tile + preview band gets the ownership mark; regions that
    # name a stampText (the privacy zone from the publish spec) read their label instead.
    ap.add_argument("--watermark", action="store_true")
    ap.add_argument("--spec", default=None)
    # Cull pass (owner ruling 2026-12-10): deep cells (all four corners below the privacy
    # line) keep tiles only to this zoom level; above it the kept ancestor serves them.
    # Needs --spec (the boundary comes from it); with no --spec the pass is inert.
    ap.add_argument("--cull-keep-level", type=int, default=3)
    ap.add_argument("--no-cull", action="store_true")
    args = ap.parse_args(argv)
    if args.watermark and not args.spec:
        print("error: --watermark needs --spec (the publish region spec)")
        sys.exit(2)

    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    from pano_tiler import cull, engine, stamp
    if args.engine == 'hugin':
        from pano_tiler import hugin_engine
        if not hugin_engine.find_nona():
            print("error: Hugin not found at vendor/hugin/Hugin/bin/nona.exe — "
                  "use --engine python or install Hugin there")
            sys.exit(2)
        writer = hugin_engine.write_pano_hugin
    else:
        writer = engine.write_pano
    t0 = time.time()
    meta = writer(args.src, args.out, args.pano_id)
    dt = time.time() - t0
    pano_dir = os.path.join(args.out, meta['id'])
    culled = 0
    manifest_path = None
    cull_result = None
    if args.spec and not args.no_cull:
        cull_result = cull.cull_tree(pano_dir, args.spec, args.cull_keep_level)
        if cull_result['keepLevels'] is None:
            print("cull: spec has no boundaryByLon region - pass skipped")
        else:
            culled = len(cull_result['removed'])
            print("cull: removed %d tiles (keep z<=%d)" % (culled, args.cull_keep_level))
    stamped = 0
    if args.watermark:
        import publish_prep
        regions = publish_prep.parse_spec(args.spec)
        blackouts = publish_prep.parse_blackouts(args.spec)
        stamped = stamp.stamp_tiles(pano_dir, regions, meta['faces'],
                                    blackouts=blackouts)
    # Round 30 (2026-12-10): the manifest is written on EVERY run - cull or no-cull -
    # because the site's R2 sync is manifest-driven; keepLevels reports the cull state
    # honestly (null = tree shipped whole).
    manifest_keep = cull_result['keepLevels'] if cull_result is not None else None
    manifest_path = cull.write_manifest(
        pano_dir, args.spec, manifest_keep,
        os.path.join(os.path.dirname(os.path.abspath(__file__)), '..',
                     'manifests', meta['id'] + '.json'))
    n_files = 0
    root = os.path.join(args.out, meta['id'])
    for dirpath, _, files in os.walk(root):
        n_files += len(files)
    # write_pano reports an EWSet-reset-aware peak; the raw probe would read a
    # post-eviction value on this Windows build (see engine._sample_peak_mb).
    peak = meta.get('peakRSS_MB') or _peak_rss_mb()
    if manifest_path:
        print("manifest: %s" % manifest_path)
    print("pano=%s face=%dx%d levels=%d tilePx=%d files=%d stamped=%d culled=%d elapsed=%.1fs peakRSS_MB=%.0f"
          % (meta['id'], meta['src']['width'], meta['src']['height'],
             len(meta['levels']), meta['tilePx'], n_files, stamped, culled, dt, peak))


if __name__ == "__main__":
    main()
