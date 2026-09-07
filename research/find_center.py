"""Pin down the exact (yaw,pitch)->(u,v) convention Marzipano uses, via NCC on a
tripled (horizontally repeated) grayscale source so seam-wrapping views are found."""
import os, subprocess, sys, time
from PIL import Image
Image.MAX_IMAGE_PIXELS = None
sys.dont_write_bytecode = True

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PORT = 8796


def ncc(a, b):
    n = len(a)
    ma = sum(a) / n
    mb = sum(b) / n
    sa = (sum((x - ma) ** 2 for x in a)) ** 0.5
    sb = (sum((x - mb) ** 2 for x in b)) ** 0.5
    if sa < 1e-9 or sb < 1e-9:
        return 0.0
    return sum((x - ma) * (y - mb) for x, y in zip(a, b)) / (sa * sb)


def main():
    from io import BytesIO
    from playwright.sync_api import sync_playwright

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

        probes = [
            ("yaw0_p0",   0, 0),
            ("yaw90_p0",  90, 0),
            ("yaw180_p0", 180, 0),
            ("yaw270_p0", -90, 0),
            ("yaw45_p30", 45, 30),
            ("yaw-45_p-30", -45, -30),
        ]

        for pano_id in ["medium-sized-panorama"]:
            print("=== %s ===" % pano_id)
            src = Image.open(os.path.join(ROOT, "Medium sized panorama.JPG"))
            W, H = src.size
            small = src.resize((W // 8, H // 8), Image.BILINEAR).convert("L")
            Ws, Hs = small.size
            tripled = Image.new("L", (Ws * 3, Hs))
            for i in range(3):
                tripled.paste(small, (i * Ws, 0))
            del src

            DU, DV = int(0.11 * Ws), int(0.16 * Hs)

            def shot_gray():
                last = None; stable = 0; g = None
                for i in range(50):
                    pg.wait_for_timeout(400)
                    g = list(Image.open(BytesIO(pg.screenshot())).convert("L").resize((100, 75)).getdata())
                    if last is not None and sum(abs(x - y) for x, y in zip(g, last)) < 200:
                        stable += 1
                    else:
                        stable = 0
                    last = g
                    if stable >= 4: break
                return g

            def score(uc_frac, vc_frac):
                cx = int((uc_frac % 1.0) * Ws) + Ws   # tripled coords -> no wrap issues
                cy = int(vc_frac * Hs)
                x0, y0 = max(Ws // 2 - DU, cx - DU), max(0, cy - DV)
                x1, y1 = min(3 * Ws - Ws // 2 + DU, cx + DU), min(Hs, cy + DV)
                blk = tripled.crop((x0, y0, x1, y1)).resize((100, 75), Image.BILINEAR)
                return ncc(last_g, list(blk.getdata()))

            for label, yaw_deg, pitch_deg in probes:
                pg.goto("http://127.0.0.1:%d/pano/%s/?yaw=%d&pitch=%d&fov=90" % (PORT, pano_id, yaw_deg, pitch_deg), wait_until="load")
                last_g = shot_gray()

                best_c = None
                for iu in range(36):
                    uc = 0.0 + (iu + 0.5) * (1.0 / 36)      # full wrap-around u search
                    for iv in range(20):
                        vc = 0.08 + (iv + 0.5) * (0.84 / 20)
                        c = score(uc, vc)
                        if best_c is None or c > best_c[2]:
                            best_c = (uc % 1.0, vc, c)
                uc0, vc0, _cb = best_c
                best_f = None
                for iu in range(-8, 9):
                    for iv in range(-10, 11):
                        uc = (uc0 + iu * (1.0 / 36) / 8) % 1.0
                        vc = vc0 + iv * (0.84 / 20) / 10
                        if not (0.05 < vc < 0.95):
                            continue
                        c = score(uc, vc)
                        if best_f is None or c > best_f[2]:
                            best_f = (uc, vc, c)
                    pred_u = (0.5 + yaw_deg / 360.0) % 1.0        # syaw=+1
                pred_v = min(0.99, max(0.01, 0.5 + pitch_deg / 180.0))   # spitch=-1 (positive pitch -> larger v = south)
                print("%-14s found u=%.4f v=%.4f ncc=%.3f   | pred(syaw+1,spitc-1): u=%.4f v=%.4f"
                      % ((label,) + tuple(best_f) + (pred_u, pred_v)))
        b.close(); p.stop()
    finally:
        server.terminate()
        try: server.wait(timeout=5)
        except Exception: server.kill()

main()
