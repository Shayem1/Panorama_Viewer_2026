"""Sanity-check a tiled panorama folder against the spec layout."""
import json, os, sys


def main(root_id):
    base = os.path.join("webroot", "pano", root_id)
    meta = json.load(open(os.path.join(base, "pano.json"), encoding="utf-8"))
    t = meta["tilePx"]
    ok = True

    def chk(cond, msg):
        nonlocal ok
        if not cond:
            ok = False
            print("FAIL:", msg)

    from PIL import Image
    prev = Image.open(os.path.join(base, "preview.jpg"))
    chk(prev.size == (t, 6 * t), "preview dims %s != (%d,%d)" % (prev.size, t, 6 * t))
    import re
    for k, lv in enumerate(meta["levels"]):
        zdir = os.path.join(base, "tiles", "z%d" % k)
        if k == 0:
            chk(not os.path.exists(zdir), "tiles/z0 must not exist")
            continue
        n = lv["tileCount"]
        cnt = 0
        for f in sorted(os.listdir(zdir)):
            m = re.match(r"^([fudlrb])(\d+)_(\d+)\.jpg$", f)
            chk(m is not None, "bad tile name %s" % f)
            if m:
                row, col = int(m.group(2)), int(m.group(3))
                chk(row < n and col < n, "tile out of range in z%d: %s" % (k, f))
            cnt += 1
        chk(cnt == n * n * 6, "z%d file count %d != %d" % (k, cnt, n * n * 6))
    print(("OK" if ok else "PROBLEMS"), root_id)


if __name__ == "__main__":
    main(sys.argv[1])
