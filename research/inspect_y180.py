"""Inspect a full screenshot at yaw=180: decode R-channel lon along the horizontal center row."""
import os, subprocess, sys, time
from PIL import Image
Image.MAX_IMAGE_PIXELS = None
sys.dont_write_bytecode = True

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PORT = 8795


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
        for yaw in (170, -170, 180):
            pg.goto("http://127.0.0.1:%d/pano/syn-check/?yaw=%d&pitch=0&fov=90" % (PORT, yaw), wait_until="load")
            last = None; stable = 0
            for i in range(60):
                pg.wait_for_timeout(300)
                shot = Image.open(BytesIO(pg.screenshot())).convert("RGB")
                c = tuple(shot.getpixel((x, 300))[0] for x in (100, 400, 700))
                if last is not None and sum(abs(a - bb) for a, bb in zip(c, last)) < 6: stable += 1
                else: stable = 0
                last = c
                if stable >= 5: break
            row = [shot.getpixel((x, 300))[0] for x in range(0, 800, 25)]
            lons = ["%6.1f" % (r / 255 * 360 - 180) for r in row]
            print("yaw=%4d R-row: %s" % (yaw, " ".join(lons)))
        b.close(); p.stop()
    finally:
        server.terminate()
        try: server.wait(timeout=5)
        except Exception: server.kill()

main()
