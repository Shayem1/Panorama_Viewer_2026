"""Find where the rendered center pixel (yaw=0,pitch=0) actually comes from in source."""
import os, subprocess, sys, time
from PIL import Image
Image.MAX_IMAGE_PIXELS = None
sys.dont_write_bytecode = True

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PORT = 8797

def dist(a, b): return sum((x - y) ** 2 for x, y in zip(a, b)) ** 0.5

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
        for pano_id in ["medium-sized-panorama", "extremely-large-panorama"]:
            src_name = {"medium-sized-panorama": "Medium sized panorama.JPG",
                        "extremely-large-panorama": "Extremely large panorama.jpg"}[pano_id]
            print("=== %s ===" % pano_id)
            pg.goto("http://127.0.0.1:%d/pano/%s/?yaw=0&pitch=0&fov=90" % (PORT, pano_id), wait_until="load")
            # wait for tiles to settle: poll screenshot center stability
            last = None; stable = 0
            for i in range(60):
                pg.wait_for_timeout(500)
                shot = Image.open(BytesIO(pg.screenshot())).convert("RGB")
                c = shot.getpixel((400, 300))
                if last is not None and dist(c, last) < 2:
                    stable += 1
                else:
                    stable = 0
                last = c
                if stable >= 6: break
            print("center pixel:", last, "after %.1fs" % ((i + 1) * 0.5))

            src = Image.open(os.path.join(ROOT, src_name)); W, H = src.size; src.load()
            # scan full row v=H/2 for best match to center pixel (coarse then fine)
            best_u, bd = None, None
            for u in range(0, W, 3):
                d = min(dist(last, src.getpixel((u, min(H - 1, max(0, H // 2 + dy))))) for dy in (-8, -4, 0, 4, 8))
                if bd is None or d < bd: best_u, bd = u, d
            print("best row-match: u=%d (frac %.4f) d=%.1f" % (best_u, best_u / W, bd))
            # scan column near that u for v
            best_v, bv = None, None
            for v in range(0, H, 3):
                d = min(dist(last, src.getpixel((min(W - 1, max(0, (best_u + dx) % W)), v))) for dx in (-8, 0, 8))
                if bv is None or d < bv: best_v, bv = v, d
            print("best col-match: v=%d (frac %.4f) d=%.1f" % (best_v, best_v / H, bv))
        b.close(); p.stop()
    finally:
        server.terminate()
        try: server.wait(timeout=5)
        except Exception: server.kill()

main()
