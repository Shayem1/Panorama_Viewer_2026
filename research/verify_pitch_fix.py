"""Verify viewer.js pitch-negation: ?pitch=+30 must now show lat +30 (B~170), not -30."""
import os, subprocess, sys, time
from PIL import Image
Image.MAX_IMAGE_PIXELS = None
sys.dont_write_bytecode = True

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PORT = 8796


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
        ok = True
        for yaw, pitch in ((45, 30), (45, -30)):
            pg = b.new_page(viewport={"width": 800, "height": 600})
            url = "http://127.0.0.1:%d/pano/syn-check/?yaw=%d&pitch=%d&fov=90" % (PORT, yaw, pitch)
            pg.goto(url, wait_until="load")
            last = None; stable = 0; shot = None
            for i in range(60):
                pg.wait_for_timeout(300)
                shot = Image.open(BytesIO(pg.screenshot())).convert("RGB")
                c = tuple(shot.getpixel((x, y)) for x, y in ((400, 300), (200, 150)))
                if last is not None and sum(abs(a - bb) for a, bb in zip(sum(c, ()), sum(last, ()))) < 6: stable += 1
                else: stable = 0
                last = c
                if stable >= 5: break
            r, g, bl = shot.getpixel((400, 300))
            lat = bl / 255 * 180 - 90
            lon = r / 255 * 360 - 180
            want_lat = pitch
            good = abs(lat - want_lat) <= 4 and abs(lon - yaw) <= 4
            ok &= good
            print("?yaw=%d&pitch=%d -> center=(%d,%d,%d) lon=%.2f lat=%.2f (want lat ~%+.0f) %s"
                  % (yaw, pitch, r, g, bl, lon, lat, want_lat, "OK" if good else "FAIL"))
            pg.close()
        b.close(); p.stop()
        print("RESULT:", "PASS" if ok else "FAIL")
    finally:
        server.terminate()
        try: server.wait(timeout=5)
        except Exception: server.kill()

main()
