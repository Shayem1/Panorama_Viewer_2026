"""Verify URL write-back sign: after an in-page drag, ?pitch must equal rendered center latitude."""
import os, subprocess, sys, time, re
from PIL import Image
Image.MAX_IMAGE_PIXELS = None
sys.dont_write_bytecode = True

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PORT = 8797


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
        url = "http://127.0.0.1:%d/pano/syn-check/?yaw=45&pitch=30&fov=90" % PORT
        pg.goto(url, wait_until="load")
        for _ in range(20):
            pg.wait_for_timeout(300)
            if "pitch=" not in (pg.evaluate("location.search")): break
        # drag from center toward lower-left (changes both yaw and pitch)
        pg.mouse.move(400, 300); pg.mouse.down()
        for i in range(12):
            pg.mouse.move(400 - i * 6, 300 + i * 9, steps=2); pg.wait_for_timeout(30)
        pg.mouse.up()
        pg.wait_for_timeout(800)   # > 400ms debounce
        search = pg.evaluate("location.search")
        m = re.search(r"pitch=(-?[\d.]+)", search)
        pitch_url = float(m.group(1)) if m else None
        shot = Image.open(BytesIO(pg.screenshot())).convert("RGB")
        r, g, bl = shot.getpixel((400, 300))
        lat = bl / 255 * 180 - 90
        lon = r / 255 * 360 - 180
        ok = pitch_url is not None and abs(pitch_url - lat) <= 4
        print("url:", search)
        print("rendered center: lon=%.2f lat=%.2f ; url pitch=%s" % (lon, lat, pitch_url))
        print("RESULT:", "PASS" if ok else "FAIL")
        pg.close(); b.close(); p.stop()
    finally:
        server.terminate()
        try: server.wait(timeout=5)
        except Exception: server.kill()

main()
