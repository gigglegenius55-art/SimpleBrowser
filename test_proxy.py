"""VPN / proxy test. Usage: python test_proxy.py http|socks   (settings are read at start-up, so one mode per process)"""
import hashlib, os, re, socket, struct, sys, tempfile, threading, time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
MODE = sys.argv[1] if len(sys.argv) > 1 else "http"
tmp = tempfile.mkdtemp(); os.environ["APPDATA"] = tmp
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import PyQt6.QtCore as _C                           # tests use their own temporary settings file, never your real settings
class _TempSettings(_C.QSettings):
    def __init__(self, *a):
        if len(a) == 2 and all(isinstance(x, str) for x in a): super().__init__(os.path.join(tmp, "test-settings.ini"), _C.QSettings.Format.IniFormat)
        else: super().__init__(*a)
_C.QSettings = _TempSettings
DATA = os.urandom(6 * 1024 * 1024); MD5 = hashlib.md5(DATA).hexdigest()
seen = []                                              # hostnames the proxy was asked for
PAGE = lambda t: f"<!doctype html><title>{t}</title><body>proxied</body>".encode()

class ProxyHandler(BaseHTTPRequestHandler):            # an HTTP proxy: gets absolute URLs
    protocol_version = "HTTP/1.1"
    def log_message(self, *a): pass
    def do_GET(self):
        host = re.match(r"https?://([^/:]+)", self.path).group(1); seen.append((host, self.headers.get("Range")))
        if host == "files.test":
            a, b, code = 0, len(DATA) - 1, 200; m = re.match(r"bytes=(\d+)-(\d*)", self.headers.get("Range", ""))
            if m: a = int(m.group(1)); b = int(m.group(2)) if m.group(2) else b; code = 206
            self.send_response(code); self.send_header("Content-Length", str(b - a + 1))
            if code == 206: self.send_header("Content-Range", f"bytes {a}-{b}/{len(DATA)}")
            self.end_headers(); self.wfile.write(DATA[a:b + 1])
        else:
            body = PAGE("VIA-HTTP-PROXY"); self.send_response(200); self.send_header("Content-Type", "text/html"); self.send_header("Content-Length", str(len(body))); self.end_headers(); self.wfile.write(body)

def socks_server(port_holder):                         # a SOCKS5 server: any CONNECT gets a tiny web server behind it
    ls = socket.socket(); ls.bind(("127.0.0.1", 0)); ls.listen(20); port_holder.append(ls.getsockname()[1])
    def serve(c):
        try:
            c.recv(262); c.sendall(b"\x05\x00")
            h = c.recv(4); assert h[3] == 3, "expected a domain name (remote DNS)"
            n = c.recv(1)[0]; host = c.recv(n).decode(); c.recv(2); seen.append((host, "socks"))
            c.sendall(b"\x05\x00\x00\x01\x00\x00\x00\x00\x00\x00")
            req = b""
            while b"\r\n\r\n" not in req: req += c.recv(4096)
            body = PAGE("VIA-SOCKS5") if host != "api.ipify.org" else b"203.0.113.7"
            c.sendall(b"HTTP/1.1 200 OK\r\nContent-Type: text/html\r\nContent-Length: %d\r\nConnection: close\r\n\r\n" % len(body) + body)
        except Exception: pass
        finally: c.close()
    def loop():
        while True:
            c, _ = ls.accept(); threading.Thread(target=serve, args=(c,), daemon=True).start()
    threading.Thread(target=loop, daemon=True).start()

holder = []
if MODE == "http":
    srv = ThreadingHTTPServer(("127.0.0.1", 0), ProxyHandler); holder.append(srv.server_address[1]); threading.Thread(target=srv.serve_forever, daemon=True).start()
else:
    socks_server(holder)
from PyQt6.QtCore import QSettings
q = QSettings("SimpleBrowser", "SimpleBrowser")
for k, v in (("mode", "manual"), ("scheme", "http" if MODE == "http" else "socks5"), ("host", "127.0.0.1"), ("port", holder[0]), ("user", ""), ("bypass", "<-loopback>")):
    q.setValue("proxy_" + k, v)
q.sync()

import browser as B, fastdl, netproxy
from PyQt6.QtCore import QUrl
from PyQt6.QtWidgets import QApplication
app = QApplication(sys.argv); w = B.Browser(); w.show()
res = []
def check(name, ok, extra=""): res.append(bool(ok)); print(("PASS  " if ok else "FAIL  ") + name + (f"   [{extra}]" if extra else ""))
def pump(sec):
    t = time.time()
    while time.time() - t < sec: app.processEvents(); time.sleep(0.01)
def wait(cond, sec=15):
    t = time.time()
    while not cond() and time.time() - t < sec: app.processEvents(); time.sleep(0.01)
    return cond()

pump(1)
check("settings loaded as active proxy", w.proxy.active and w.proxy.scheme == ("http" if MODE == "http" else "socks5"), w.proxy.label())
flags = os.environ["QTWEBENGINE_CHROMIUM_FLAGS"]
check("engine started with the proxy and the WebRTC leak guard", "--proxy-server=" in flags and "disable_non_proxied_udp" in flags)
check("🛡 VPN indicator is shown in the toolbar", w.vpn_act.isVisible())
v = w.current_view(); v.setUrl(QUrl(f"http://site-{MODE}.test/hello"))
ok = wait(lambda: v.title() in ("VIA-HTTP-PROXY", "VIA-SOCKS5"))
check("page for a name that only the proxy can reach loads (traffic goes through it)", ok and v.title() == ("VIA-HTTP-PROXY" if MODE == "http" else "VIA-SOCKS5"), v.title())
check("the proxy saw the request", any(h == f"site-{MODE}.test" for h, _ in seen), str(seen[:2]))
if MODE == "http":
    check("fast downloads stay on for an HTTP proxy", w.fast_enabled())
    r = fastdl.probe("http://files.test/big.bin", {})
    check("fast-download range probe goes through the proxy", r is not None and r[1] == len(DATA), str(r))
    final = tmp + "/big.bin"; dl = fastdl.SegDownload.create("http://files.test/big.bin", final + ".part", final, len(DATA), {}, final + ".json", 6); dl.start()
    wait(lambda: dl.state in ("done", "failed"), 40)
    check("fast download through the proxy: file is identical", dl.state == "done" and hashlib.md5(open(final, "rb").read()).hexdigest() == MD5, dl.state)
    check("   ...using several connections", sum(1 for h, rg in seen if h == "files.test" and rg) >= 3, f"{sum(1 for h, rg in seen if h == 'files.test')} requests")
else:
    check("fast downloads switch off for SOCKS5 (the browser's own downloader is used)", not w.fast_enabled())
    netproxy.IP_CHECK_TLS, netproxy.IP_CHECK_PORT = False, 80   # local mock server has no TLS cert for api.ipify.org
    ok, text = netproxy.check_ip(w.proxy)
    netproxy.IP_CHECK_TLS, netproxy.IP_CHECK_PORT = True, 443
    check("'Check my address' works through SOCKS5", ok and text == "203.0.113.7", f"{ok} {text}")
    bad = netproxy.check_ip(netproxy.ProxyConfig("manual", "socks5", "127.0.0.1", 1))
    check("a dead server gives a clear error, not a crash", bad[0] is False and bad[1], bad[1][:60])
for u in ("", "x y", "a" * 5): pass
check("validation: missing address", netproxy.ProxyConfig("manual", "http", "", 80).validate() is not None)
check("validation: SOCKS5 + user name is refused with an explanation", "SOCKS5" in (netproxy.ProxyConfig("manual", "socks5", "h", 1, "bob").validate() or ""))
print(); print(f"{sum(res)}/{len(res)} passed"); print(f"PROXY[{MODE}] PASSED" if all(res) else f"PROXY[{MODE}] FAILED")
sys.stdout.flush(); os._exit(0 if all(res) else 1)
