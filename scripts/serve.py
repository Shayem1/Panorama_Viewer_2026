"""Threaded static file server for local Panoviewer dev (dev-only tool)."""
import argparse
import os
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer

WEBROOT = None


class Handler(SimpleHTTPRequestHandler):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=WEBROOT, **kwargs)

    def end_headers(self):
        self.send_header("Cache-Control", "no-cache")
        super().end_headers()


def main():
    global WEBROOT
    here = os.path.dirname(os.path.abspath(__file__))
    ap = argparse.ArgumentParser(description="Serve the Panoviewer webroot (dev only). Ctrl-C to stop.")
    ap.add_argument("--port", type=int, default=8000)
    ap.add_argument("--webroot", default=os.path.join(here, "..", "webroot"))
    args = ap.parse_args()
    WEBROOT = os.path.abspath(args.webroot)

    urls = []
    pano_dir = os.path.join(WEBROOT, "pano")
    if os.path.isdir(pano_dir):
        for pid in sorted(os.listdir(pano_dir)):
            if os.path.isfile(os.path.join(pano_dir, pid, "index.html")):
                urls.append("http://localhost:%d/pano/%s/" % (args.port, pid))

    server = ThreadingHTTPServer(("127.0.0.1", args.port), Handler)
    print("Serving %s at http://localhost:%d  (Ctrl-C to stop)" % (WEBROOT, args.port))
    for u in urls:
        print("  " + u)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
