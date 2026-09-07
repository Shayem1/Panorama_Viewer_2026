"""Dump full-res screenshots + center pixel colors for several probe views; repeat twice
to check run-to-run stability of the rendered frames."""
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
        probes = [("yaw90", "?yaw=90&pitch=0&fov=90"), ("yawneg90", "?yaw=-90&pitch=0&fov=90")]
        for run in (1, 2):
            print("### run %d" % run)
            for name, q in probes:
                url = "http://127.0.0.1:%d/pano/medium-sized-panorama/%s" % (PORT, q)
                pg.goto(url, wait_until="load")
                pg.wait_for_timeout(6000)   # generous settle time
                shot = Image.open(BytesIO(pg.screenshot())).convert("RGB")
                path = os.path.join(ROOT, "research", "%s_run%d.png" % (name, run))
                shot.save(path)
                c = shot.getpixel((400, 300))
                print("  %-9s center px=%s  saved %s" % (name, c, os.path.basename(path)))
        b.close(); p.stop()
    finally:
        server.terminate()
        try: server.wait(timeout=5)
        except Exception: server.kill()

main()
