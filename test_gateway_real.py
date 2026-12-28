"""Country gateway in the REAL browser: live switching between countries, the clock and location following, and the kill switch."""
import os, socket, socketserver, struct, sys, tempfile, threading, time
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
tmp = tempfile.mkdtemp(); os.environ["APPDATA"] = tmp; os.environ["HOME"] = tmp
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen"); os.environ.setdefault("QTWEBENGINE_DISABLE_SANDBOX", "1")
import PyQt6.QtCore as _C
INI = os.path.join(tmp, "s.ini")
class _TS(_C.QSettings):
    def __init__(self, *a):
        if len(a) == 2 and all(isinstance(x, str) for x in a): super().__init__(INI, _C.QSettings.Format.IniFormat)
        else: super().__init__(*a)
_C.QSettings = _TS
_s = _C.QSettings("x", "x"); _s.setValue("gateway/enabled", True); _s.setValue("gateway/route", "direct"); _s.setValue("gateway/kill_switch", True); _s.sync()
PAGE = lambda n: ("<!doctype html><title>%s</title><body>%s|<script>document.write(Intl.DateTimeFormat().resolvedOptions().timeZone)</script></body>" % (n, n)).encode()
def reply(n): b = PAGE(n); return b"HTTP/1.1 200 OK\r\nContent-Type: text/html\r\nContent-Length: %d\r\nConnection: close\r\n\r\n" % len(b) + b
def read_req(c):
    d = b""
    while b"\r\n\r\n" not in d:
        x = c.recv(4096)
        if not x: break
        d += x
    return d
class Socks(socketserver.ThreadingTCPServer):
    allow_reuse_address = True; daemon_threads = True
    def __init__(self, name):
        self.name, self.log = name, []
        class H(socketserver.BaseRequestHandler):
            def handle(h):
                c = h.request
                try:
                    c.recv(2 + 0); c.recv(8); c.sendall(b"\x05\x00"); hd = c.recv(4)
                    nm = c.recv(c.recv(1)[0]).decode() if hd[3] == 3 else socket.inet_ntoa(c.recv(4)); c.recv(2)
                    h.server.log.append((hd[3], nm)); c.sendall(b"\x05\x00\x00\x01\x00\x00\x00\x00\x00\x00"); read_req(c); c.sendall(reply(h.server.name))
                except Exception: pass
        super().__init__(("127.0.0.1", 0), H); self.port = self.server_address[1]; threading.Thread(target=self.serve_forever, daemon=True).start()
class HttpProxy(socketserver.ThreadingTCPServer):
    allow_reuse_address = True; daemon_threads = True
    def __init__(self, name):
        self.name, self.log = name, []
        class H(socketserver.BaseRequestHandler):
            def handle(h):
                c = h.request
                try:
                    head = read_req(c).decode(); h.server.log.append(head.split("\r\n")[0]); c.sendall(b"HTTP/1.1 200 OK\r\n\r\n"); read_req(c); c.sendall(reply(h.server.name))
                except Exception: pass
        super().__init__(("127.0.0.1", 0), H); self.port = self.server_address[1]; threading.Thread(target=self.serve_forever, daemon=True).start()
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
class Origin(BaseHTTPRequestHandler):
    hits = 0
    def log_message(self, *a): pass
    def do_GET(self):
        Origin.hits += 1; b = PAGE("ORIGIN"); self.send_response(200); self.send_header("Content-Type", "text/html"); self.send_header("Content-Length", str(len(b))); self.end_headers(); self.wfile.write(b)
DE, JP, US = Socks("DE-SERVER"), Socks("JP-SERVER"), HttpProxy("US-SERVER")
origin = ThreadingHTTPServer(("0.0.0.0", 0), Origin); threading.Thread(target=origin.serve_forever, daemon=True).start(); OP = origin.server_address[1]
try:
    t = socket.socket(socket.AF_INET, socket.SOCK_DGRAM); t.connect(("10.255.255.255", 1)); LAN = t.getsockname()[0]; t.close()
    if LAN.startswith("127."): LAN = None
except OSError: LAN = None
os.makedirs(os.path.join(tmp, "SimpleBrowser"), exist_ok=True)
open(os.path.join(tmp, "SimpleBrowser", "country_servers.txt"), "w").write(
    f"DE socks5://127.0.0.1:{DE.port}  Frankfurt\nJP socks5://127.0.0.1:{JP.port}  Tokyo\nUS http://u:p@127.0.0.1:{US.port}  New York\n")
import browser as B
from PyQt6.QtCore import QUrl
from PyQt6.QtWidgets import QApplication, QMessageBox
app = QApplication(sys.argv); QMessageBox.question = staticmethod(lambda *a, **k: QMessageBox.StandardButton.Yes)
w = B.Browser(); w.show(); R = w.router
def pump(s):
    t = time.time()
    while time.time() - t < s: app.processEvents(); time.sleep(0.02)
def page(url):
    v = w.add_tab(None); v.setUrl(QUrl(url)); out = []; t0 = time.time()
    while time.time() - t0 < 20:
        pump(0.4); out = []; v.page().runJavaScript("document.body ? document.body.innerText : ''", out.append); pump(0.2)
        if out and out[0] and "|" in out[0]: break
    return (out[0] if out else "").strip(), v
res = []
def check(name, ok, extra=""): res.append(bool(ok)); print(("PASS  " if ok else "FAIL  ") + name + (f"   [{extra}]" if extra else ""))
pump(1.0)
check("the browser talks to ONE local gateway address (Chromium is set to it, not to any server)", B.GATEWAY is not None and B.PROXY.port == B.GATEWAY.port and B.PROXY.scheme == "socks5", f"port {B.GATEWAY.port}")
if LAN:
    txt, _ = page(f"http://{LAN}:{OP}/"); check("Direct route: a normal page loads through the gateway", txt.startswith("ORIGIN") and B.GATEWAY.counts.get("direct", 0) >= 1, txt)
else: print("SKIP  no non-loopback address here for the Direct check")
w.select_route("server", "DE"); txt, _ = page("http://only.proxy.knows.example:8080/")
check("country DE (SOCKS5 server): the page loads via server DE, and its clock is Germany's", txt == "DE-SERVER|Europe/Berlin", txt)
check("   ...server DE received the host NAME (no local DNS lookup)", DE.log and DE.log[-1] == (3, "only.proxy.knows.example"), str(DE.log[-1:]))
w.select_route("server", "JP"); de_hits = len(DE.log); txt, _ = page("http://only.proxy.knows.example:8080/?2")
check("switch to JP LIVE (no restart): next page via server JP, clock Tokyo", txt == "JP-SERVER|Asia/Tokyo" and len(DE.log) == de_hits, txt)
w.select_route("server", "US"); txt, _ = page("http://only.proxy.knows.example:8080/?3")
check("switch to US (HTTP proxy with login): next page via server US, clock New York", txt == "US-SERVER|America/New_York" and any("CONNECT only.proxy.knows.example:8080" in l for l in US.log), txt)
check("the mock location moved to the same country (US) in the same click", w.location.mode == "simulated" and w.location.current.get("country") == "US", str(w.location.current.get("country")))
# ---- kill switch
R.tor_path = "/nonexistent/tor"; w.select_route("tor", "fr")
for _ in range(100):
    if not R.busy: break
    pump(0.1)
st = R.status(); hits = (len(DE.log), len(JP.log), len(US.log)); Origin.hits = 0
check("Tor not available + kill switch ON: status says BLOCKED and the gateway refuses everything", st["blocked"] and st["text"].startswith("BLOCKED (kill switch)"), st["text"])
if LAN:
    txt, _ = page(f"http://{LAN}:{OP}/"); pump(1.0)
    check("   ...a direct page cannot be opened (nothing leaks around the blocked route)", Origin.hits == 0 and not txt.startswith("ORIGIN"), f"origin hits {Origin.hits}")
check("   ...and no other country's server was used as a fallback", hits == (len(DE.log), len(JP.log), len(US.log)))
w.refresh_conn_label(); check("the status bar shows the blocked state in red", "BLOCKED" in w.conn_lbl.text() and "d33" in w.conn_lbl.styleSheet(), w.conn_lbl.text().strip())
w.select_route("direct"); pump(0.5)
check("back to Direct: route, location mode and saved setting all return", R.status()["kind"] == "direct" and w.location.mode == "real" and w.prefs.value("gateway/route") == "direct", f"mode={w.location.mode}")
if LAN:
    txt, _ = page(f"http://{LAN}:{OP}/?back"); check("   ...and pages load directly again", txt.startswith("ORIGIN"), txt)
print(); print(f"{sum(res)}/{len(res)} passed"); print("GATEWAYREAL PASSED" if all(res) else "GATEWAYREAL FAILED"); sys.stdout.flush(); os._exit(0 if all(res) else 1)
