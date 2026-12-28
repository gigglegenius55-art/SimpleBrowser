"""Country gateway (pure Python, no Qt).

The browser is pointed ONCE at this local SOCKS5 server (127.0.0.1). The gateway forwards every connection to whatever route
is selected right now, so switching country is instant - no restart, no new browser window:

    direct   the connection goes out normally
    socks5   through a SOCKS5 server (a VPN provider's proxy, Tor, your own server)       host NAMES are sent on, never looked up here
    http     through an HTTP proxy with CONNECT                                            (DNS happens at the proxy)
    https    through a TLS-encrypted HTTP proxy with CONNECT                               (credentials encrypted, DNS at proxy)
    blocked  the KILL SWITCH: every connection is refused (used while a route is connecting or when it is down)

Nothing ever falls back to a direct connection by itself. If the chosen route fails, the connection fails.
Switching route or enabling the kill switch also closes existing relays from the previous route so nothing leaks."""
import base64
import selectors
import socket
import socketserver
import ssl
import struct
import threading

CONNECT_TIMEOUT = 15
IDLE_TIMEOUT = 300
BUF = 65536


class RouteError(Exception):
    def __init__(self, msg, code=5):
        super().__init__(msg)
        self.code = code            # SOCKS5 reply code sent back to the browser (5 = refused, 2 = not allowed, 4 = host unreachable)


def _recvn(sock, n):
    data = b""
    while len(data) < n:
        chunk = sock.recv(n - len(data))
        if not chunk:
            raise RouteError("connection closed during handshake", 1)
        data += chunk
    return data


def _tune_socket(sock):
    try:
        sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
    except OSError:
        pass


def _safe_close(sock):
    try:
        sock.shutdown(socket.SHUT_RDWR)
    except OSError:
        pass
    try:
        sock.close()
    except OSError:
        pass


def _is_ip(host):
    for fam in (socket.AF_INET, socket.AF_INET6):
        try:
            socket.inet_pton(fam, host)
            return fam
        except (OSError, ValueError):
            pass
    return None


def _socks5_request_bytes(host, port):
    fam = _is_ip(host)
    if fam == socket.AF_INET:
        addr = b"\x01" + socket.inet_pton(fam, host)
    elif fam == socket.AF_INET6:
        addr = b"\x04" + socket.inet_pton(fam, host)
    else:
        try:
            h = host.encode("ascii")
        except UnicodeEncodeError:
            h = host.encode("idna")
        if len(h) > 255:
            raise RouteError("host name too long for SOCKS5", 4)
        addr = b"\x03" + bytes([len(h)]) + h              # the NAME goes to the far end: no local DNS lookup
    return b"\x05\x01\x00" + addr + struct.pack(">H", port)


def _via_socks5(spec, host, port):
    s = socket.create_connection((spec["host"], int(spec["port"])), timeout=CONNECT_TIMEOUT)
    _tune_socket(s)
    try:
        user, pw = spec.get("user") or "", spec.get("password") or ""
        if user:
            s.sendall(b"\x05\x02\x00\x02")
        else:
            s.sendall(b"\x05\x01\x00")
        ver, method = _recvn(s, 2)
        if ver != 5 or method == 0xFF:
            raise RouteError("the SOCKS5 server refused our login method", 2)
        if method == 2:
            u, p = user.encode("utf-8"), pw.encode("utf-8")
            if len(u) > 255 or len(p) > 255:
                raise RouteError("SOCKS5 user name or password is too long (max 255 bytes)", 2)
            s.sendall(b"\x01" + bytes([len(u)]) + u + bytes([len(p)]) + p)
            if _recvn(s, 2)[1] != 0:
                raise RouteError("the SOCKS5 server rejected the user name / password", 2)
        s.sendall(_socks5_request_bytes(host, port))
        head = _recvn(s, 4)
        if head[1] != 0:
            raise RouteError(f"the SOCKS5 server could not connect (code {head[1]})", 4 if head[1] in (3, 4) else 5)
        atyp = head[3]
        _recvn(s, {1: 4, 4: 16}.get(atyp, 0) if atyp != 3 else _recvn(s, 1)[0])
        _recvn(s, 2)
        s.settimeout(None)
        return s
    except Exception:
        s.close()
        raise


def _via_http(spec, host, port, use_tls=False):
    raw = socket.create_connection((spec["host"], int(spec["port"])), timeout=CONNECT_TIMEOUT)
    _tune_socket(raw)
    s = raw
    try:
        if use_tls:
            ctx = ssl.create_default_context()
            s = ctx.wrap_socket(raw, server_hostname=spec["host"])
        target = f"[{host}]:{port}" if _is_ip(host) == socket.AF_INET6 else f"{host}:{port}"
        req = f"CONNECT {target} HTTP/1.1\r\nHost: {target}\r\n"
        if spec.get("user"):
            tok = base64.b64encode(f"{spec['user']}:{spec.get('password') or ''}".encode("utf-8")).decode("ascii")
            req += f"Proxy-Authorization: Basic {tok}\r\n"
        s.sendall((req + "\r\n").encode("ascii"))
        buf = b""
        while b"\r\n\r\n" not in buf and len(buf) < 16384:
            chunk = s.recv(4096)
            if not chunk:
                raise RouteError("the HTTP proxy closed the connection", 4)
            buf += chunk
        status = buf.split(b"\r\n", 1)[0].split()
        if len(status) < 2 or status[1] != b"200":
            raise RouteError("the HTTP proxy refused: " + buf.split(b"\r\n", 1)[0].decode("latin1", "replace"), 5)
        s.settimeout(None)
        return s
    except Exception:
        s.close()
        raise


def connect_via(spec, host, port):
    kind = (spec or {}).get("kind", "blocked")
    if kind == "blocked":
        raise RouteError("kill switch: no route is selected", 2)
    if kind == "direct":
        s = socket.create_connection((host, port), timeout=CONNECT_TIMEOUT)
        _tune_socket(s)
        s.settimeout(None)
        return s
    if kind == "socks5":
        return _via_socks5(spec, host, port)
    if kind == "http":
        return _via_http(spec, host, port, use_tls=False)
    if kind == "https":
        return _via_http(spec, host, port, use_tls=True)
    raise RouteError("unknown route", 5)


def _relay(a, b):
    sel = selectors.DefaultSelector()
    peers = {a: b, b: a}
    open_reads = {a, b}
    try:
        sel.register(a, selectors.EVENT_READ)
        sel.register(b, selectors.EVENT_READ)
        while open_reads:
            events = sel.select(IDLE_TIMEOUT)
            if not events:
                break
            for key, _ in events:
                s = key.fileobj
                data = s.recv(BUF)
                peer = peers[s]
                if not data:
                    try:
                        sel.unregister(s)
                    except (KeyError, ValueError, OSError):
                        pass
                    open_reads.discard(s)
                    try:
                        peer.shutdown(socket.SHUT_WR)
                    except OSError:
                        pass
                    continue
                peer.sendall(data)
    except (OSError, ValueError):
        pass
    finally:
        sel.close()


class _Handler(socketserver.BaseRequestHandler):
    def handle(self):
        gw = self.server.gateway
        c = self.request
        _tune_socket(c)
        up = None
        pair = None
        try:
            c.settimeout(20)
            ver, n = _recvn(c, 2)
            _recvn(c, n)
            if ver != 5:
                return
            c.sendall(b"\x05\x00")
            ver, cmd, _, atyp = _recvn(c, 4)
            if ver != 5:
                return
            if atyp == 1:
                host = socket.inet_ntoa(_recvn(c, 4))
            elif atyp == 3:
                host = _recvn(c, _recvn(c, 1)[0]).decode("utf-8", "replace")        # browsers send ASCII / punycode names
            elif atyp == 4:
                host = socket.inet_ntop(socket.AF_INET6, _recvn(c, 16))
            else:
                c.sendall(b"\x05\x08\x00\x01\x00\x00\x00\x00\x00\x00")
                return
            port = struct.unpack(">H", _recvn(c, 2))[0]
            if cmd != 1:                                           # CONNECT only (no UDP: browsers fall back to TCP)
                c.sendall(b"\x05\x07\x00\x01\x00\x00\x00\x00\x00\x00")
                return
            spec, gen = gw._snapshot()
            try:
                up = connect_via(spec, host, port)
            except RouteError as e:
                gw._fail(str(e))
                c.sendall(bytes([5, e.code if 1 <= e.code <= 8 else 5]) + b"\x00\x01\x00\x00\x00\x00\x00\x00")
                return
            except OSError as e:
                gw._fail(f"{spec.get('kind')}: {e}")
                c.sendall(b"\x05\x04\x00\x01\x00\x00\x00\x00\x00\x00")
                return
            pair = (c, up)
            if not gw._register_pair(gen, pair):
                # route switched or kill switch engaged while connecting: never leak this socket!
                _safe_close(up)
                up = None
                c.sendall(b"\x05\x02\x00\x01\x00\x00\x00\x00\x00\x00")
                return
            gw._ok(spec.get("kind"))
            c.sendall(b"\x05\x00\x00\x01\x00\x00\x00\x00\x00\x00")
            c.settimeout(None)
            _relay(c, up)
        except (RouteError, OSError, struct.error, ValueError):
            pass
        finally:
            if pair is not None:
                gw._unregister_pair(pair)
            if up is not None:
                try:
                    up.close()
                except OSError:
                    pass


class _Server(socketserver.ThreadingTCPServer):
    allow_reuse_address = True
    daemon_threads = True
    request_queue_size = 128


class Gateway:
    def __init__(self, host="127.0.0.1"):
        self.host = host
        self.port = 0
        self.upstream = {"kind": "blocked"}
        self.last_error = ""
        self.counts = {}
        self._srv = None
        self._lock = threading.Lock()
        self._gen = 0
        self._active = set()

    def start(self, port=0):
        try:
            self._srv = _Server((self.host, int(port)), _Handler)
        except OSError:
            self._srv = _Server((self.host, 0), _Handler)          # that port is taken: use a free one
        self._srv.gateway = self
        self.port = self._srv.server_address[1]
        threading.Thread(target=self._srv.serve_forever, daemon=True).start()
        return self.port

    def stop(self):
        self._close_active()
        if self._srv:
            self._srv.shutdown()
            self._srv.server_close()
            self._srv = None

    def _snapshot(self):
        with self._lock:
            return dict(self.upstream), self._gen

    def _register_pair(self, gen, pair):
        with self._lock:
            if gen != self._gen:
                return False
            self._active.add(pair)
            return True

    def _unregister_pair(self, pair):
        with self._lock:
            self._active.discard(pair)

    def _close_active(self):
        with self._lock:
            pairs = list(self._active)
            self._active.clear()
        for c, up in pairs:
            _safe_close(up)
            _safe_close(c)

    def set_upstream(self, spec):
        """Switch route NOW and close existing relays from the previous route.
        spec = {"kind": direct|socks5|http|https|blocked, "host", "port", "user", "password", "label"}"""
        new_spec = dict(spec or {"kind": "blocked"})
        with self._lock:
            changed = new_spec != self.upstream
            self.upstream = new_spec
            self.last_error = ""
            if changed:
                self._gen += 1
                pairs = list(self._active)
                self._active.clear()
            else:
                pairs = []
        for c, up in pairs:
            _safe_close(up)
            _safe_close(c)

    def _fail(self, msg):
        with self._lock:
            self.last_error = msg
            self.counts["failed"] = self.counts.get("failed", 0) + 1

    def _ok(self, kind):
        with self._lock:
            self.counts[kind] = self.counts.get(kind, 0) + 1
