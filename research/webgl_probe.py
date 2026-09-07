import sys
from playwright.sync_api import sync_playwright

HTML = """<!doctype html><html><body><pre id="s">PENDING</pre>
<script>
try {
  var c = document.createElement('canvas');
  var gl = c.getContext('webgl') || c.getContext('experimental-webgl');
  if (!gl) throw new Error('no webgl context');
  document.getElementById('s').textContent = 'WEBGL_OK: ' + gl.getParameter(gl.VERSION);
} catch (e) {
  document.getElementById('s').textContent = 'WEBGL_FAIL: ' + e.message;
}
</script></body></html>"""

p = sync_playwright().start()
b = p.chromium.launch(args=["--disable-gpu"])
pg = b.new_page()
pg.set_content(HTML)
pg.wait_for_timeout(1500)
print("status:", pg.text_content("#s"))
b.close()
p.stop()
