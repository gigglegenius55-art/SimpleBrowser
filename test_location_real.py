"""Mock location in the REAL browser: a page asks navigator.geolocation and must get the chosen country's coordinates."""
import os, sys, tempfile, threading, time
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
tmp = tempfile.mkdtemp(); os.environ["APPDATA"] = tmp; os.environ["HOME"] = tmp
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen"); os.environ.setdefault("QTWEBENGINE_DISABLE_SANDBOX", "1")
import PyQt6.QtCore as _C
class _TS(_C.QSettings):
    def __init__(self, *a):
        if len(a) == 2 and all(isinstance(x, str) for x in a): super().__init__(os.path.join(tmp, "s.ini"), _C.QSettings.Format.IniFormat)
        else: super().__init__(*a)
_C.QSettings = _TS
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
PAGE = b"""<!doctype html><title>geo</title><script>
window.ask = function(){ window.__geo = 'pending';
  navigator.geolocation.getCurrentPosition(
    function(p){ window.__geo = {lat:p.coords.latitude, lon:p.coords.longitude, acc:p.coords.accuracy}; },
    function(e){ window.__geo = {error:e.code+':'+e.message}; }, {timeout:6000, maximumAge:0}); };
</script>ok"""
class H(BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def do_GET(self):
        self.send_response(200); self.send_header("Content-Type", "text/html"); self.send_header("Content-Length", str(len(PAGE))); self.end_headers(); self.wfile.write(PAGE)
srv = ThreadingHTTPServer(("127.0.0.1", 0), H); threading.Thread(target=srv.serve_forever, daemon=True).start()
URL = f"http://localhost:{srv.server_address[1]}/"
import browser as B
from PyQt6.QtCore import QUrl
from PyQt6.QtWidgets import QApplication, QMessageBox
app = QApplication(sys.argv); QMessageBox.question = staticmethod(lambda *a, **k: QMessageBox.StandardButton.Yes)
w = B.Browser(); w.show(); L = w.location
def pump(s):
    t = time.time()
    while time.time() - t < s: app.processEvents(); time.sleep(0.02)
def js(v, code):
    out = []; v.page().runJavaScript(code, out.append); t = time.time()
    while not out and time.time() - t < 6: pump(0.05)
    return out[0] if out else None
def geo(v):
    js(v, "ask(); 1"); t = time.time(); r = "pending"
    while time.time() - t < 12:
        pump(0.3); r = js(v, "window.__geo")
        if r not in (None, "pending"): break
    return r
results = []
def check(name, ok, extra=""): results.append(bool(ok)); print(("PASS  " if ok else "FAIL  ") + name + (f"   [{extra}]" if extra else ""))
L.set_mode("simulated"); L.set_jitter(0.0); L.sites.set("localhost", "simulated")
v = w.add_tab(None); v.setUrl(QUrl(URL)); t0 = time.time()
while js(v, "typeof ask") != "function" and time.time() - t0 < 15: pump(0.3)
WANT = [("JP", "Tokyo"), ("US", "New York"), ("BR", "Brasilia"), ("DE", "Berlin"), ("IN", "Mumbai"), ("AU", "Sydney"), ("ZA", "Johannesburg"), ("GB", "London"), ("CA", "Toronto"), ("AE", "Dubai"), ("SG", "Singapore"), ("MX", "Mexico City")]
ok_n = 0; shown = []
for cc, city in WANT:
    c = L.db.get_city(cc, city) or (L.db.cities(cc) or [None])[0]
    if c is None: continue
    L.apply_location(c.lat, c.lon, 50, cc, c.region, c.name)                     # switched LIVE: the page is NOT reloaded
    r = geo(v); good = isinstance(r, dict) and "lat" in r and abs(r["lat"] - c.lat) < 0.01 and abs(r["lon"] - c.lon) < 0.01
    ok_n += good; shown.append(f"{cc}:{'ok' if good else r}")
check(f"website receives the mock coordinates for {len(shown)} countries, switched live without reloading", ok_n == len(shown), " ".join(shown))
L.sites.remove("localhost"); L.set_mode("block"); r = geo(v)            # (a per-site rule would rightly override the global mode)
check("'Block location' mode: the website is refused (no coordinates leak)", isinstance(r, dict) and "error" in r, str(r))
L.set_mode("simulated"); L.sites.set("localhost", "simulated"); c = L.db.get_city("FR", "Paris"); L.apply_location(c.lat, c.lon, 50, "FR", c.region, c.name); r = geo(v)
check("back to simulated: coordinates return", isinstance(r, dict) and "lat" in r and abs(r["lat"] - c.lat) < 0.01, str(r))
from zoneinfo import ZoneInfo
import datetime as _dt
def reload_and_tz(v):
    v.setUrl(QUrl(URL + "?r=%d" % time.time())); t0 = time.time()
    while js(v, "typeof ask") != "function" and time.time() - t0 < 15: pump(0.3)
    pump(0.5)
    return js(v, "JSON.stringify([Intl.DateTimeFormat().resolvedOptions().timeZone, new Date().getTimezoneOffset(), new Date().getHours(), new Date().toLocaleString('en-US',{hourCycle:'h23',hour:'numeric'})])")
def expect(tzname):
    n = _dt.datetime.now(_dt.timezone.utc).astimezone(ZoneInfo(tzname)); return -int(n.utcoffset().total_seconds() // 60), n.hour
import json as _j
for cc, city, zone in (("FR", "Paris", "Europe/Paris"), ("JP", "Tokyo", "Asia/Tokyo"), ("US", "Los Angeles", "America/Los_Angeles"), ("IN", "Mumbai", "Asia/Kolkata")):
    c = L.db.get_city(cc, city); L.apply_location(c.lat, c.lon, 50, cc, c.region, c.name)
    r = _j.loads(reload_and_tz(v) or "[]"); off, hr = expect(zone)
    check(f"mock location {city}: the page's clock is {zone} (zone, offset, hour all match)", len(r) == 4 and r[0] in (zone, "Asia/Calcutta") and r[1] == off and abs(r[2] - hr) <= 1 and r[2] == int(r[3]), f"page says {r}, expected offset {off} hour {hr}")
L.sites.remove("localhost"); L.set_mode("real"); r = _j.loads(reload_and_tz(v) or "[]")
check("real-location mode: the clock is left alone (the machine's own zone)", len(r) == 4 and r[0] in ("UTC", "Etc/UTC"), str(r))
print(); print(f"{sum(results)}/{len(results)} passed"); print("LOCATION PASSED" if all(results) else "LOCATION FAILED")
sys.stdout.flush(); os._exit(0 if all(results) else 1)
