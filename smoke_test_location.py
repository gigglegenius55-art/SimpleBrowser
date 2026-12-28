"""Smoke test: does the browser really give websites the FAKE location?

Put this file in the SimpleBrowser folder (next to browser.py and the locationprivacy folder), then:
    python smoke_test_location.py
A browser window opens for a few seconds. It uses a temporary data folder, so your real
bookmarks, history and settings are not touched. Last line says  SMOKE TEST PASSED  or  FAILED.
"""
import os
import sys
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, HTTPServer

os.environ["APPDATA"] = tempfile.mkdtemp()                  # keep real settings untouched
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

PAGE = b"""<!doctype html><title>waiting</title><body>location test page
<script>
navigator.geolocation.getCurrentPosition(
  function (p) { document.title = 'OK:' + p.coords.latitude + ',' + p.coords.longitude; },
  function (e) { document.title = 'ERR:' + e.code; });
</script></body>"""


class H(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def do_GET(self):
        self.send_response(200)
        self.send_header("Content-Type", "text/html")
        self.send_header("Content-Length", str(len(PAGE)))
        self.end_headers()
        self.wfile.write(PAGE)


srv = HTTPServer(("127.0.0.1", 0), H)
threading.Thread(target=srv.serve_forever, daemon=True).start()
URL = f"http://127.0.0.1:{srv.server_address[1]}/"

import browser as B                                          # noqa: E402
from PyQt6.QtCore import QUrl                                # noqa: E402
from PyQt6.QtWidgets import QApplication                     # noqa: E402

app = QApplication(sys.argv)                                 # Chromium needs the real argv
w = B.Browser()
w.show()
results, counter = [], [0]


def pump(seconds):
    end = time.time() + seconds
    while time.time() < end:
        app.processEvents()
        time.sleep(0.02)


def ask(view):
    """Load the test page in `view` and return the title the page set (OK:lat,lon / ERR:code)."""
    counter[0] += 1
    view.setUrl(QUrl("about:blank"))                   # start from a clean page so an old title is never read
    end = time.time() + 5
    while time.time() < end and view.title().startswith(("OK:", "ERR:")):
        app.processEvents()
        time.sleep(0.02)
    view.setUrl(QUrl(f"{URL}?run={counter[0]}"))
    end = time.time() + 15
    while time.time() < end:
        app.processEvents()
        t = view.title()
        if t.startswith(("OK:", "ERR:")):
            return t
        time.sleep(0.02)
    return "TIMEOUT (title was %r)" % view.title()


def check(name, got, want):
    ok = got == want
    results.append(ok)
    print(("PASS  " if ok else "FAIL  ") + f"{name}: got {got!r}" + ("" if ok else f", expected {want!r}"))


pump(1.0)
loc = w.location
view = w.add_tab(QUrl("about:blank"))
pump(0.5)

# 1. Simulated + user allows -> the page must receive the FAKE place (Paris)
loc.prompter = lambda host, preview, cb: cb("allow_once")
loc.set_mode("simulated")
loc.apply_location(48.8566, 2.3522, 50, "FR", "Ile-de-France", "Paris")
check("simulated, allowed -> fake Paris coordinates", ask(view), "OK:48.8566,2.3522")

# 2. Change the fake place -> a new request gets the new place
loc.apply_location(51.5074, -0.1278, 100, "GB", "England", "London")
check("fake place changed -> London coordinates", ask(view), "OK:51.5074,-0.1278")

# 3. Simulated but the user says no -> permission denied
loc.prompter = lambda host, preview, cb: cb("deny")
check("simulated, user denies -> ERR:1", ask(view), "ERR:1")

# 4. Block mode -> refused without even asking
asked = []
loc.prompter = lambda host, preview, cb: (asked.append(host), cb("allow_once"))
loc.set_mode("block")
check("block mode -> ERR:1", ask(view), "ERR:1")
check("block mode -> user never prompted", asked, [])

# 5. Real mode + user denies -> nothing reaches the page
loc.prompter = lambda host, preview, cb: cb("deny")
loc.set_mode("simulated")
loc.set_mode("real")
check("real mode, user denies -> ERR:1", ask(view), "ERR:1")

print()
print("SMOKE TEST PASSED" if all(results) else "SMOKE TEST FAILED")
sys.stdout.flush()
os._exit(0 if all(results) else 1)
