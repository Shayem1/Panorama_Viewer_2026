"""Rigorous convention check: build a synthetic equirect pano whose pixels ENCODE their own
(lon,lat) into color channels, tile it, view at probe (yaw,pitch), read the screen-center
pixel -> decode the lon/lat actually being looked at. Fit  lon = a*yaw+b, lat = c*pitch+d.

Encoding (invertible):
    R = ((lon+180) mod 360)/360 * 255     [longitude]
    B = ((lat+90 ) mod 180)/180 * 255     [latitude]
    G = 0 (unused / dark to keep channels separable)
"""
import os, subprocess, sys, time, math
from PIL import Image
Image.MAX_IMAGE_PIXELS = None
sys.dont_write_bytecode = True

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
PORT = 8795
W, H = 1200, 600


def make_synthetic(path):
    img = Image.new("RGB", (W, H))
    px = img.load()
    for y in range(H):
        lat = (H / 2.0 - y) * 180.0 / H            # top=+90 ... bottom=-90 (deg); matches srcY=H/2-lat*H/pi (2:1)
        bch = int((lat + 90.0) / 180.0 * 255)      # bijective lat->B over [-90,90]
        for x in range(W):
            u_frac = x / W                          # tiler: srcX/W = 0.5+lon/360 (mod 1) -> lon_deg = u*360-180 in [-180,180)
            rch = int(u_frac * 255)                # R encodes longitude bijectively; seam at x=0/W is the true +-180 wrap
            px[x, y] = (rch, 0, bch)
    img.save(path, quality=97)


def decode_rgb(rgb):
    r, g, bb = rgb[0], rgb[1], rgb[2]
    lon = (r / 255.0 * 360.0) - 180.0              # -> [-180,180)
    lat = (bb / 255.0 * 180.0) - 90.0             # -> [-90,90]
    return lon, lat


def main():
    from io import BytesIO
    from playwright.sync_api import sync_playwright

    # build + tile synthetic pano
    os.makedirs(os.path.join(ROOT, "webroot", "pano"), exist_ok=True)
    syn_src = os.path.join(ROOT, "research", "_syn_pano.jpg")
    make_synthetic(syn_src)
    from scripts.pano_tiler.engine import write_pano
    out_dir = os.path.join(ROOT, "webroot", "pano", "syn-check")
    # clean previous
    import shutil
    if os.path.isdir(out_dir):
        shutil.rmtree(out_dir)
    t0 = time.time()
    meta_path = write_pano(syn_src, os.path.join(os.path.dirname(os.path.dirname(out_dir)), "pano"), pano_id="syn-check")
    print("tiled synthetic in %.1fs" % (time.time() - t0))

    server = subprocess.Popen([sys.executable, os.path.join(ROOT, "scripts", "serve.py"), "--port", str(PORT)],
                              stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        import urllib.request
        for _ in range(40):
            try:
                urllib.request.urlopen("http://127.0.0.1:%d/pano/" % PORT, timeout=2); break
            except Exception: time.sleep(0.3)
        p = sync_playwright().start()
        b = p.chromium.launch(args=["--disable-gpu"])
        pg = b.new_page(viewport={"width": 800, "height": 600})

        probes = [(0, 0), (90, 0), (-90, 0), (180, 0), (45, 30), (-45, -30), (0, 60), (0, -60)]
        rows = []
        print("probe(yaw,pitch)  centerRGB    viewed_lon  viewed_lat   errLon(deg vs yaw)  errLat(deg vs pitch)")
        for yaw, pit in probes:
            url = "http://127.0.0.1:%d/pano/syn-check/?yaw=%d&pitch=%d&fov=90" % (PORT, yaw, pit)
            pg.goto(url, wait_until="load")
            # let tiles load fully; sample after a stable settle
            last = None; stable = 0
            for i in range(60):
                pg.wait_for_timeout(300)
                shot = Image.open(BytesIO(pg.screenshot())).convert("RGB")
                c = shot.getpixel((400, 300))
                if last is not None and abs(c[0]-last[0]) + abs(c[1]-last[1]) + abs(c[2]-last[2]) < 6:
                    stable += 1
                else:
                    stable = 0
                last = c
                if stable >= 5: break
            lon, lat = decode_rgb(last)
            rows.append((yaw, pit, last, lon, lat))
            print("  (%4d,%4d)      %s   %8.2f    %7.2f     %+8.2f          %+8.2f"
                  % (yaw, pit, str(last), lon, lat, lon - yaw, lat - pit))
        b.close(); p.stop()

        # fit signs: for the four equator probes, viewed_lon vs yaw should be a clean +/- mapping
        print("\n--- interpretation ---")
        eq = [r for r in rows if r[1] == 0]
        for (yaw, pit, rgb, lon, lat) in eq:
            # normalize delta to [-180,180)
            dl = ((lon - yaw + 180) % 360) - 180
            print("  yaw=%4d -> viewed_lon=%7.2f   delta(lon-yaw)=%+8.2f" % (yaw, lon, dl))
    finally:
        server.terminate()
        try: server.wait(timeout=5)
        except Exception: server.kill()

main()
