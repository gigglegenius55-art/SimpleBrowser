"""Proxy / VPN path in the REAL browser. A made-up host name that exists in no DNS is opened:
   * with the proxy OFF it must fail (control: proves the host is unreachable on its own),
   * through an HTTP proxy it must load, and the proxy must have received the host name,
   * through a SOCKS5 server it must load, and the server must have received the host NAME (address type 'domain'),
     which proves the browser did not resolve it locally (no DNS leak)."""
import os, sys, socket, socketserver, subprocess, tempfile, threading, time
HERE = os.path.dirname(os.path.abspath(__file__)); HOST = "only-the-proxy-knows.example"
def child(mode):
    tmp = tempfile.mkdtemp(); os.environ["APPDATA"] = tmp; os.environ["HOME"] = tmp
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen"); os.environ.setdefault("QTWEBENGINE_DISABLE_SANDBOX", "1")
    sys.path.insert(0, HERE)
    import PyQt6.QtCore as C
    ini = os.path.join(tmp, "s.ini")
    class TS(C.QSettings):
        def __init__(self, *a):
            if len(a) == 2 and all(isinstance(x, str) for x in a): super().__init__(ini, C.QSettings.Format.IniFormat)
            else: super().__init__(*a)
    C.QSettings = TS
    LOG = []
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
    class HP(BaseHTTPRequestHandler):                        # an HTTP proxy: gets absolute URLs
        def log_message(self, *a): pass
        def do_GET(self):
            LOG.append(("http", self.path)); b = b"PROXY-OK"
            self.send_response(200); self.send_header("Content-Type", "text/html"); self.send_header("Content-Length", str(len(b))); self.end_headers(); self.wfile.write(b)
    class S5(socketserver.BaseRequestHandler):               # a SOCKS5 server that also plays the web server
        def handle(self):
            c = self.request
            try:
                c.recv(262); c.sendall(b"\x05\x00")
                h = c.recv(4); atyp = h[3]
                if atyp == 3: n = c.recv(1)[0]; name = c.recv(n).decode()
                elif atyp == 1: name = socket.inet_ntoa(c.recv(4))
                else: name = "ipv6"
                port = int.from_bytes(c.recv(2), "big"); LOG.append(("socks5", atyp, name, port))
                c.sendall(b"\x05\x00\x00\x01\x00\x00\x00\x00\x00\x00"); data = b""
                while b"\r\n\r\n" not in data: data += c.recv(4096)
                b = b"SOCKS-OK"; c.sendall(b"HTTP/1.1 200 OK\r\nContent-Type: text/html\r\nContent-Length: %d\r\nConnection: close\r\n\r\n%s" % (len(b), b))
            except Exception: pass
    class TCP(socketserver.ThreadingTCPServer): allow_reuse_address = True; daemon_threads = True
    hp = ThreadingHTTPServer(("127.0.0.1", 0), HP); threading.Thread(target=hp.serve_forever, daemon=True).start()
    sp = TCP(("127.0.0.1", 0), S5); threading.Thread(target=sp.serve_forever, daemon=True).start()
    if mode != "off":
        s = C.QSettings("x", "x"); s.setValue("proxy_mode", "manual"); s.setValue("proxy_scheme", "http" if mode == "http" else "socks5")
        s.setValue("proxy_host", "127.0.0.1"); s.setValue("proxy_port", (hp if mode == "http" else sp).server_address[1]); s.sync()
    else:
        s = C.QSettings("x", "x"); s.setValue("proxy_mode", "off"); s.sync()
    import browser as B
    from PyQt6.QtCore import QUrl
    from PyQt6.QtWidgets import QApplication, QMessageBox
    app = QApplication(sys.argv); QMessageBox.question = staticmethod(lambda *a, **k: QMessageBox.StandardButton.Yes)
    w = B.Browser(); w.show()
    def pump(x):
        t = time.time()
        while time.time() - t < x: app.processEvents(); time.sleep(0.02)
    pump(1.0); v = w.add_tab(None); v.setUrl(QUrl(f"http://{HOST}:8080/hello")); pump(8.0)
    out = []; v.page().runJavaScript("document.body ? document.body.innerText : ''", out.append); pump(0.5)
    print("RESULT", repr((out[0] if out else "")[:40]), "| active proxy:", B.PROXY.label(), "| proxy log:", LOG, flush=True); os._exit(0)
def run(mode):
    p = subprocess.run([sys.executable, __file__, "--child", mode], capture_output=True, text=True, timeout=120)
    for line in (p.stdout or "").splitlines():
        if line.startswith("RESULT"): return line
    return "NO RESULT"
if __name__ == "__main__":
    if len(sys.argv) > 2 and sys.argv[1] == "--child": child(sys.argv[2]); sys.exit(0)
    res = []
    def check(name, ok, extra=""): res.append(bool(ok)); print(("PASS  " if ok else "FAIL  ") + name + (f"   [{extra}]" if extra else ""))
    off, http, s5 = run("off"), run("http"), run("socks5")
    check("proxy OFF: the made-up host is NOT reachable (control)", "PROXY-OK" not in off and "SOCKS-OK" not in off, off[:90])
    check("HTTP proxy: the page loads through the proxy", "PROXY-OK" in http, http[:90])
    check("HTTP proxy: the proxy received the host name", HOST in http and "'http'" in http)
    check("SOCKS5: the page loads through the server", "SOCKS-OK" in s5, s5[:90])
    check("SOCKS5: the browser sent the host NAME (address type 3), it did NOT resolve it locally", "('socks5', 3, '%s'" % HOST in s5, s5[-110:])
    print(); print(f"{sum(res)}/{len(res)} passed"); print("PROXY PASSED" if all(res) else "PROXY FAILED"); sys.exit(0 if all(res) else 1)
