"""Start serve.py, verify pages respond over HTTP, then shut it down."""
import os, subprocess, sys, time, urllib.request, urllib.error

here = os.path.dirname(os.path.abspath(__file__))
port = 8765
proc = subprocess.Popen([sys.executable, os.path.join(here, "serve.py"), "--port", str(port)],
                        stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
failures = []
try:
    time.sleep(1.5)
    for path in ("/pano/medium-sized-panorama/", "/app/lib/marzipano.js"):
        url = "http://localhost:%d%s" % (port, path)
        try:
            code = urllib.request.urlopen(url, timeout=5).status
            print("OK  ", code, url)
            if code != 200:
                failures.append(url)
        except urllib.error.HTTPError as e:
            print("FAIL", e.code, url)
            failures.append(url)
finally:
    proc.terminate()
    out = proc.communicate(timeout=10)[0]
sys.exit(1 if failures else 0)
