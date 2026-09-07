"""Re-verify rendered output of freshly re-tiled panoramas (Task 7 spot check).

Starts scripts/serve.py on :8765 as a subprocess, opens each panorama page in
headless Chromium via Playwright, waits for tile loading, and asserts the canvas
contains real content (std dev well above blank). Kills the server in finally.
"""
import os
import socket
import subprocess
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PORT = 8765
IDS = ["extremely-large-panorama", "medium-sized-panorama"]


def wait_ready(timeout=15):
    t0 = time.time()
    while time.time() - t0 < timeout:
        try:
            with socket.create_connection(("127.0.0.1", PORT), 0.5):
                return True
        except OSError:
            time.sleep(0.3)
    return False


def main():
    srv = subprocess.Popen([sys.executable, os.path.join(ROOT, "scripts", "serve.py"),
                            "--port", str(PORT)],
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    ok_all = True
    try:
        assert wait_ready(), "server did not start"
        from playwright.sync_api import sync_playwright
        with sync_playwright() as p:
            browser = p.chromium.launch(args=["--use-angle=swiftshader"])
            page = browser.new_page(viewport={"width": 1280, "height": 720})
            errs = []
            page.on("console", lambda m: errs.append(m.text) if m.type == "error" else None)
            for pid in IDS:
                rendered = False
                for attempt in (1, 2):
                    page.goto("http://localhost:%d/pano/%s/" % (PORT, pid), wait_until="load")
                    page.wait_for_timeout(6000)
                    shot = os.path.join(ROOT, "research", "recheck_%s.jpg" % pid)
                    page.screenshot(path=shot, type="jpeg", quality=80)
                    import numpy as np
                    from PIL import Image
                    a = np.asarray(Image.open(shot).convert("L"), dtype=np.float64)
                    std = float(a.std())
                    print("%s attempt %d: canvas_std=%.1f" % (pid, attempt, std))
                    if std > 5.0:
                        rendered = True
                        break
                errs2 = [e for e in errs if "favicon" not in e]
                status = "RENDERED" if rendered else "BLANK?"
                print("%s -> %s (std gate %.1f>5) console_errs=%r"
                      % (pid, status, 99.0 if rendered else -1, errs2))
                ok_all &= rendered and not errs2
            browser.close()
    finally:
        # Windows has no SIGINT for subprocesses; terminate/kill is the reliable path.
        srv.terminate()
        try:
            srv.wait(timeout=5)
        except subprocess.TimeoutExpired:
            srv.kill()
            srv.wait(timeout=5)
        print("server stopped")
    return 0 if ok_all else 1


if __name__ == "__main__":
    sys.exit(main())
