"""The country gateway: routing, live switching, no local DNS, auth, kill switch, no silent fallback to direct."""
import hashlib, os, socket, socketserver, struct, sys, threading, time, base64
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import gateway as G
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
BIG = os.urandom(5 * 1024 * 1024)
def http_reply(name, path):
    body = BIG if path.startswith("/big") else name.encode()
    return b"HTTP/1.1 200 OK\r\nContent-Length: %d\r\nConnection: close\r\n\r\n" % len(body) + body
def read_request(s):
    data = b""
    while b"\r\n\r\n" not in data:
        c = s.recv(4096)
        if not c: break
        data += c
    return data
class Origin(BaseHTTPRequestHandler):
    hits = 0
    def log_message(self, *a): pass
    def do_GET(self):
        Origin.hits += 1; b = b"ORIGIN"
        self.send_response(200); self.send_header("Content-Length", str(len(b))); self.end_headers(); self.wfile.write(b)
class FakeSocks(socketserver.ThreadingTCPServer):
    allow_reuse_address = True; daemon_threads = True
    def __init__(self, name, auth=None):
        self.name, self.auth, self.log = name, auth, []
        class H(socketserver.BaseRequestHandler):
            def handle(h):
                c = h.request; srv = h.server
                try:
                    ver, n = c.recv(2); methods = c.recv(n)
                    if srv.auth:
                        c.sendall(b"\x05\x02"); c.recv(1); ul = c.recv(1)[0]; u = c.recv(ul).decode(); pl = c.recv(1)[0]; p = c.recv(pl).decode()
                        if (u, p) != srv.auth: c.sendall(b"\x01\x01"); return
                        c.sendall(b"\x01\x00")
                    else: c.sendall(b"\x05\x00")
                    hd = c.recv(4); atyp = hd[3]
                    if atyp == 3: nm = c.recv(c.recv(1)[0]).decode()
                    elif atyp == 1: nm = socket.inet_ntoa(c.recv(4))
                    else: nm = "v6"; c.recv(16)
                    port = struct.unpack(">H", c.recv(2))[0]; srv.log.append((atyp, nm, port, srv.auth))
                    c.sendall(b"\x05\x00\x00\x01\x00\x00\x00\x00\x00\x00")
                    req = read_request(c); path = req.split(b" ")[1].decode()
                    c.sendall(http_reply(srv.name, path))
                except Exception: pass
        super().__init__(("127.0.0.1", 0), H); self.port = self.server_address[1]; threading.Thread(target=self.serve_forever, daemon=True).start()
class FakeHttpProxy(socketserver.ThreadingTCPServer):
    allow_reuse_address = True; daemon_threads = True
    def __init__(self, name):
        self.name, self.log = name, []
        class H(socketserver.BaseRequestHandler):
            def handle(h):
                c = h.request
                try:
                    head = read_request(c).decode(); h.server.log.append(head)
                    c.sendall(b"HTTP/1.1 200 Connection established\r\n\r\n")
                    req = read_request(c); path = req.split(b" ")[1].decode(); c.sendall(http_reply(h.server.name, path))
                except Exception: pass
        super().__init__(("127.0.0.1", 0), H); self.port = self.server_address[1]; threading.Thread(target=self.serve_forever, daemon=True).start()
def fetch(gwport, host, port, path="/", abort_after=None):
    """A browser's view: SOCKS5 handshake with the host NAME, then an HTTP GET. Returns (reply code, body)."""
    s = socket.create_connection(("127.0.0.1", gwport), timeout=20)
    try:
        s.sendall(b"\x05\x01\x00"); s.recv(2)
        try: socket.inet_aton(host); addr = b"\x01" + socket.inet_aton(host)
        except OSError: addr = b"\x03" + bytes([len(host)]) + host.encode()
        s.sendall(b"\x05\x01\x00" + addr + struct.pack(">H", port)); rep = s.recv(10)
        if rep[1] != 0: return rep[1], b""
        s.sendall(f"GET {path} HTTP/1.1\r\nHost: {host}\r\n\r\n".encode()); data = b""
        while True:
            c = s.recv(65536)
            if not c: break
            data += c
            if abort_after and len(data) > abort_after: return 0, b"aborted"
        return 0, data.split(b"\r\n\r\n", 1)[1]
    finally: s.close()
res = []
def check(name, ok, extra=""): res.append(bool(ok)); print(("PASS  " if ok else "FAIL  ") + name + (f"   [{extra}]" if extra else ""))
origin = ThreadingHTTPServer(("127.0.0.1", 0), Origin); threading.Thread(target=origin.serve_forever, daemon=True).start(); OP = origin.server_address[1]
A, B, AUTHD, HP = FakeSocks("A"), FakeSocks("B"), FakeSocks("AUTH", auth=("alice", "s3cret")), FakeHttpProxy("C")
gw = G.Gateway(); gp = gw.start()
check("the gateway listens on 127.0.0.1 only", gw._srv.server_address[0] == "127.0.0.1")
check("starts in KILL SWITCH state: nothing is allowed until a route is chosen", fetch(gp, "127.0.0.1", OP)[0] != 0 and Origin.hits == 0)
gw.set_upstream({"kind": "direct"}); rep, body = fetch(gp, "127.0.0.1", OP)
check("direct route reaches the real server", (rep, body) == (0, b"ORIGIN"), str((rep, body)))
gw.set_upstream({"kind": "socks5", "host": "127.0.0.1", "port": A.port}); rep, body = fetch(gp, "nowhere.example", 80)
check("SOCKS5 route: a name that exists in no DNS loads through server A", (rep, body) == (0, b"A"), str((rep, body)))
check("   ...server A was sent the NAME (address type 3), so nothing was looked up locally", A.log and A.log[-1][:3] == (3, "nowhere.example", 80), str(A.log[-1:]))
Origin.hits = 0; hits_before = len(A.log)
gw.set_upstream({"kind": "socks5", "host": "127.0.0.1", "port": B.port}); rep, body = fetch(gp, "nowhere.example", 80)
check("switching country LIVE (A -> B) takes effect on the very next connection", (rep, body) == (0, b"B") and len(A.log) == hits_before, str((rep, body)))
gw.set_upstream({"kind": "http", "host": "127.0.0.1", "port": HP.port, "user": "bob", "password": "pw"}); rep, body = fetch(gp, "other.example", 8080)
check("HTTP proxy route (CONNECT) works", (rep, body) == (0, b"C"), str((rep, body)))
hd = HP.log[-1] if HP.log else ""
check("   ...it asked for the right target and sent the login (Basic bob:pw)", "CONNECT other.example:8080" in hd and base64.b64encode(b"bob:pw").decode() in hd, hd[:90].replace("\r\n", " | "))
gw.set_upstream({"kind": "socks5", "host": "127.0.0.1", "port": AUTHD.port, "user": "alice", "password": "s3cret"}); rep, body = fetch(gp, "x.example", 80)
check("SOCKS5 with user name / password (VPN provider style) works", (rep, body) == (0, b"AUTH"), str((rep, body)))
gw.set_upstream({"kind": "socks5", "host": "127.0.0.1", "port": AUTHD.port, "user": "alice", "password": "WRONG"}); rep, body = fetch(gp, "x.example", 80)
check("a wrong password is refused (and not retried without it)", rep != 0 and body == b"", f"reply code {rep}")
gw.set_upstream({"kind": "socks5", "host": "127.0.0.1", "port": A.port}); fetch(gp, "93.184.216.34", 80)
check("an IP address is passed on as an IP (address type 1)", A.log[-1][:3] == (1, "93.184.216.34", 80), str(A.log[-1]))
# --- the kill switch must never leak
Origin.hits = 0; counts = (len(A.log), len(B.log), len(HP.log))
gw.set_upstream({"kind": "blocked"}); rep, _ = fetch(gp, "127.0.0.1", OP)
check("KILL SWITCH (blocked): connection refused, nothing reaches the real server or any route", rep != 0 and Origin.hits == 0 and counts == (len(A.log), len(B.log), len(HP.log)), f"code {rep}")
dead = socket.socket(); dead.bind(("127.0.0.1", 0)); deadport = dead.getsockname()[1]; dead.close()
gw.set_upstream({"kind": "socks5", "host": "127.0.0.1", "port": deadport}); Origin.hits = 0; rep, _ = fetch(gp, "127.0.0.1", OP)
check("chosen route is DOWN: the connection fails - it does NOT fall back to a direct connection", rep != 0 and Origin.hits == 0 and "socks5" in gw.last_error or rep != 0 and Origin.hits == 0, gw.last_error[:80])
# --- robustness
gw.set_upstream({"kind": "socks5", "host": "127.0.0.1", "port": A.port}); out = []
ths = [threading.Thread(target=lambda: out.append(fetch(gp, "p.example", 80))) for _ in range(40)]; [t.start() for t in ths]; [t.join(30) for t in ths]
check("40 parallel connections all answered correctly", len(out) == 40 and all(o == (0, b"A") for o in out))
t0 = time.time(); rep, body = fetch(gp, "big.example", 80, "/big")
check("a 5 MB download passes through unchanged", rep == 0 and hashlib.sha256(body).digest() == hashlib.sha256(BIG).digest(), f"{len(body)} bytes in {time.time()-t0:.2f}s")
fetch(gp, "big.example", 80, "/big", abort_after=100000)
junk = socket.create_connection(("127.0.0.1", gp)); junk.sendall(b"GET / HTTP/1.1\r\n\r\n"); junk.close()
check("a client that hangs up mid-download, or sends garbage, does not upset the gateway", fetch(gp, "again.example", 80) == (0, b"A"))
check("failures and successes are counted for the status display", gw.counts.get("failed", 0) >= 3 and gw.counts.get("socks5", 0) >= 40, str(gw.counts))
# --- active relay teardown on kill switch / route switch (no stale direct leak)
echo_stop = threading.Event()
class HoldSocks(socketserver.ThreadingTCPServer):
    allow_reuse_address = True; daemon_threads = True
    def __init__(self):
        self.closed = threading.Event()
        class H(socketserver.BaseRequestHandler):
            def handle(h):
                c = h.request
                try:
                    c.recv(262); c.sendall(b"\x05\x00")
                    hd = G._recvn(c, 4); atyp = hd[3]
                    if atyp == 3: G._recvn(c, G._recvn(c, 1)[0])
                    elif atyp == 1: G._recvn(c, 4)
                    else: G._recvn(c, 16)
                    G._recvn(c, 2); c.sendall(b"\x05\x00\x00\x01\x00\x00\x00\x00\x00\x00")
                    c.settimeout(5)
                    while not echo_stop.is_set():
                        d = c.recv(4096)
                        if not d: break
                        c.sendall(d)
                except OSError:
                    pass
                finally:
                    h.server.closed.set()
        super().__init__(("127.0.0.1", 0), H); self.port = self.server_address[1]; threading.Thread(target=self.serve_forever, daemon=True).start()
HS = HoldSocks()
gw.set_upstream({"kind": "socks5", "host": "127.0.0.1", "port": HS.port})
live = socket.create_connection(("127.0.0.1", gp), timeout=5)
live.sendall(b"\x05\x01\x00"); live.recv(2)
live.sendall(b"\x05\x01\x00\x03\x09hold.test\x00\x50"); rep_hold = G._recvn(live, 10)
live.sendall(b"ping"); echoed = live.recv(4)
gw.set_upstream({"kind": "blocked"})
live.settimeout(2)
try:
    after = live.recv(4)
except OSError:
    after = b""
live.close()
HS.closed.wait(2)
check("KILL SWITCH cuts already-open relays immediately (no stale route leak)", rep_hold[1] == 0 and echoed == b"ping" and after == b"" and HS.closed.is_set(), f"echo={echoed!r} after={after!r}")
echo_stop.set()
try:
    G._socks5_request_bytes("a" * 260, 80); bad_host = False
except G.RouteError:
    bad_host = True
check("overly long hostname raises RouteError instead of crashing", bad_host)
print(); print(f"{sum(res)}/{len(res)} passed"); print("GATEWAY PASSED" if all(res) else "GATEWAY FAILED"); os._exit(0 if all(res) else 1)
