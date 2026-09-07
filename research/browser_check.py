"""End-to-end render check: open each pano in headless Chromium, probe known view
directions (wide fov=90 + zoomed fov=28), verify the rendered center pixel matches the
source image at the predicted equirect coordinate.

The (yaw,pitch) -> (srcX,srcY) mapping has two sign freedoms we don't want to hardcode
(Marzipano's positive-yaw / positive-pitch directions). So for each pano we render all
probes once, then brute-force the 4 (syaw, spitch) conventions and keep the one that best
reproduces the source. A correct tiler+viewer => some convention fits tightly everywhere;
garbage / swapped faces / pole flips / mirrors => no convention fits.

Matching uses min(point-match over a small neighborhood, block-average match): point for
zoom probes (near-native), block-average absorbs downsample blur when Marzipano renders a
coarse level at wide fov."""
import os
import subprocess
import sys
import time

from PIL import Image

Image.MAX_IMAGE_PIXELS = None
sys.dont_write_bytecode = True

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PORT = 8799
VP_W, VP_H = 800, 600
TOL = 28.0          # per-probe RGB distance threshold for "matches source"

_LOG = open(os.path.join(ROOT, "research", "browser_check.log"), "a")


def log(msg=""):
    print(msg)
    _LOG.write(msg + "\n")
    _LOG.flush()


# (name, yaw_deg, pitch_deg, fov_deg)
PROBES = [
    ("f-center", 0, 0, 90), ("b-center", 180, 0, 90),
    ("r-center", 90, 0, 90), ("l-center", -90, 0, 90),
    ("fr-edge", 45, 0, 90), ("lf-edge", -45, 0, 90),
    ("u-30", 30, 60, 90), ("u-120", 120, 60, 90), ("u-150", 150, 60, 90),
    ("d-210", 210, -60, 90), ("d-300", 300, -60, 90), ("d-330", 330, -60, 90),
    # zoomed probes: force top-level tiles under the center pixel
    ("f-zoom", -10, -20, 28),
    ("r-zoom", 95, 30, 28),
    ("b-zoom", 172, -18, 28),
    ("u-zoom", 40, 62, 28),
    ("d-zoom", -140, -58, 28),
]


def wait_http(url, timeout=20):
    import urllib.request
    t0 = time.time()
    while time.time() - t0 < timeout:
        try:
            with urllib.request.urlopen(url, timeout=2) as r:
                return r.status == 200
        except Exception:
            time.sleep(0.3)
    return False


def dist(a, b):
    return sum((x - y) ** 2 for x, y in zip(a, b)) ** 0.5


def main():
    from io import BytesIO
    from playwright.sync_api import sync_playwright

    server = subprocess.Popen(
        [sys.executable, os.path.join(ROOT, "scripts", "serve.py"), "--port", str(PORT)],
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        assert wait_http("http://127.0.0.1:%d/pano/" % PORT), "server did not start"

        p = sync_playwright().start()
        browser = p.chromium.launch(args=["--disable-gpu"])
        page = browser.new_page(viewport={"width": VP_W, "height": VP_H}, device_scale_factor=1)
        errors = []
        tile_hits = {}
        page.on("console", lambda m: errors.append(m.text) if m.type == "error" else None)
        page.on("response", lambda r: tile_hits.update({r.url: tile_hits.get(r.url, 0) + 1})
                if ("/tiles/" in r.url or "preview.jpg" in r.url) and r.status < 400 else None)

        def total_tiles():
            return sum(tile_hits.values())

        def reset_tiles():
            tile_hits.clear()

        def wait_tiles(min_count=6, stable_ms=900, timeout_s=25):
            t0 = last_change = time.time()
            last_n = -1
            while time.time() - t0 < timeout_s:
                n = total_tiles()
                if n != last_n:
                    last_n, last_change = n, time.time()
                if n >= min_count and (time.time() - last_change) * 1000 >= stable_ms:
                    return True
                page.wait_for_timeout(120)
            log("    (tile wait timed out at %d tiles)" % total_tiles())

        def take_shot():
            return Image.open(BytesIO(page.screenshot())).convert("RGB")

        all_ok = True
        try:
            for pano_id in ["medium-sized-panorama", "large-sized-panorama", "extremely-large-panorama"]:
                src_name = {"medium-sized-panorama": "Medium sized panorama.JPG",
                            "large-sized-panorama": "Large sized panorama.jpg",
                            "extremely-large-panorama": "Extremely large panorama.jpg"}[pano_id]
                log("=== %s ===" % pano_id)
                src = Image.open(os.path.join(ROOT, src_name))
                W, H = src.size
                src.load()

                # --- render every probe once; keep the center-pixel color ---
                rendered = {}
                for name, yaw_deg, pitch_deg, fov in PROBES:
                    reset_tiles()
                    page.goto("http://127.0.0.1:%d/pano/%s/?yaw=%d&pitch=%d&fov=%d"
                              % (PORT, pano_id, yaw_deg, pitch_deg, fov))
                    wait_tiles(min_count=6)
                    shot = take_shot()
                    rendered[name] = shot.getpixel((VP_W // 2, VP_H // 2))

                # --- evaluate each of the 4 sign conventions against the source ---
                def probe_dist(name):
                    for n2, yaw_deg, pitch_deg, _fov in PROBES:
                        if n2 == name:
                            break
                    return (name, yaw_deg, pitch_deg)

                conv_totals = {}
                for syaw in (1, -1):
                    for spitch in (1, -1):
                        per = {}
                        for name in rendered:
                            _, yaw_deg, pitch_deg = probe_dist(name)
                            u_frac = (0.5 + syaw * yaw_deg / 360) % 1.0
                            v_frac = 0.5 - spitch * pitch_deg / 180.0
                            u = int(u_frac * W)
                            v = min(H - 1, max(0, int(v_frac * H)))
                            d_point = None
                            for dx in range(-7, 8):
                                xu = (u + dx) % W
                                for dy in (-2, -1, 0, 1, 2):
                                    c = src.getpixel((xu, min(H - 1, max(0, v + dy))))
                                    d = dist(rendered[name], c)
                                    if d_point is None or d < d_point:
                                        d_point = d
                            x0 = max(0, u - 4)
                            y0 = max(0, v - 4)
                            blk = src.crop((x0, y0, min(W, x0 + 9), min(H, y0 + 9)))
                            avg = [sum(ch) / (len(blk.getdata())) for ch in zip(*blk.getdata())]
                            d_block = dist(rendered[name], avg)
                            per[name] = min(d_point, d_block)
                        conv_totals[(syaw, spitch)] = sum(per.values())

                best = min(conv_totals, key=conv_totals.get)
                log("  convention totals (syaw,spitch): " +
                    ", ".join("%s=%d" % (k, int(v)) for k, v in conv_totals.items()))

                per_best = {}
                for name in rendered:
                    _, yaw_deg, pitch_deg = probe_dist(name)
                    u_frac = (0.5 + best[0] * yaw_deg / 360) % 1.0
                    v_frac = 0.5 - best[1] * pitch_deg / 180.0
                    u = int(u_frac * W)
                    v = min(H - 1, max(0, int(v_frac * H)))
                    d_point = None
                    for dx in range(-7, 8):
                        xu = (u + dx) % W
                        for dy in (-2, -1, 0, 1, 2):
                            c = src.getpixel((xu, min(H - 1, max(0, v + dy))))
                            d = dist(rendered[name], c)
                            if d_point is None or d < d_point:
                                d_point = d
                    x0 = max(0, u - 4)
                    y0 = max(0, v - 4)
                    blk = src.crop((x0, y0, min(W, x0 + 9), min(H, y0 + 9)))
                    avg = [sum(ch) / len(blk.getdata()) for ch in zip(*blk.getdata())]
                    per_best[name] = (min(d_point, dist(rendered[name], avg)), d_point)

                fails = [n for n, (d, _dp) in per_best.items() if d > TOL]
                all_ok = all_ok and not fails
                log("  best convention (syaw=%+d spitch=%+d): %d probes, %d fails"
                    % (best[0], best[1], len(PROBES), len(fails)))
                for name in per_best:
                    d, dp = per_best[name]
                    flag = "PASS" if d <= TOL else "FAIL"
                    log("    %-10s match=%5.1f (point=%5.1f)  %s" % (name, d, dp, flag))

                # seam continuity across a face boundary: view centered on the f|r edge (yaw=45)
                reset_tiles()
                page.goto("http://127.0.0.1:%d/pano/%s/?yaw=45&pitch=0&fov=90" % (PORT, pano_id))
                wait_tiles(min_count=6)
                shot = take_shot()
                row = [shot.getpixel((x, VP_H // 2)) for x in range(0, VP_W, 2)]
                seams = sum(1 for a, b in zip(row, row[1:]) if dist(a, b) > 70)
                log("  seam-jumps across f|r edge (yaw=45): %d" % seams)

            browser.close()
        finally:
            p.stop()
    finally:
        server.terminate()
        try:
            server.wait(timeout=5)
        except Exception:
            server.kill()

    log("\nconsole errors: %d" % len(errors))
    for e in errors[:10]:
        log("   " + e)
    log("\nRESULT: %s" % ("PASS" if all_ok else "FAIL"))
    sys.exit(0 if all_ok else 1)


if __name__ == "__main__":
    main()
