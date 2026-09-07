import os, subprocess, sys, time
from playwright.sync_api import sync_playwright

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PORT = 8798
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
    seen = []
    def on_resp(r):
        if "/tiles/" in r.url or "preview.jpg" in r.url:
            seen.append((r.status, r.request.resource_type, r.url))
    pg.on("response", on_resp)
    errs = []
    pg.on("console", lambda m: errs.append(m.text) if m.type == "error" else None)

    url = "http://127.0.0.1:%d/pano/medium-sized-panorama/?yaw=90&pitch=0&fov=90" % PORT
    t0 = time.time()
    pg.goto(url, wait_until="load", timeout=60000)
    print("goto done in %.1fs" % (time.time() - t0))
    for i in range(25):
        pg.wait_for_timeout(500)
        from collections import Counter
        c = Counter(s for s, _, _ in seen)
        print("t=%4.1fs tiles_seen=%d by_status=%s" % (time.time() - t0, len(seen), dict(c)))
        if time.time() - t0 > 12: break

    print("--- first 8 tile urls ---")
    for s, rt, u in seen[:8]:
        print(" ", s, u)
    print("--- console errors ---")
    for e in errs[:8]: print("  ", e)
    b.close(); p.stop()
finally:
    server.terminate()
    try: server.wait(timeout=5)
    except Exception: server.kill()
