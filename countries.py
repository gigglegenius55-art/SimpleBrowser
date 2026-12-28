"""Country router (pure Python, no Qt): decides which route the gateway uses.

  Direct          no VPN
  Tor             any exit, or an exit in one chosen country
  My servers      proxies you paste in per country (a VPN provider's SOCKS5/HTTP servers, or your own server)

KILL SWITCH (on by default): while a route is connecting, and if it fails, the gateway refuses everything. It never falls back to
a direct connection behind your back. With the kill switch off, a failed route returns to the one you had before."""
import json
import os
import re
import secrets
import socket
import ssl
import struct
import threading
import time
from urllib.parse import unquote, urlsplit

import gateway as G
import torctl

BOOTSTRAP_TIMEOUT = 150


def parse_servers(text):
    """Lines like  'DE socks5://user:pass@host:1080  Frankfurt'  ->  ({'DE': [spec, ...]}, [error text, ...])"""
    out, errors = {}, []
    for n, raw in enumerate((text or "").splitlines(), 1):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        parts = line.split(None, 2)
        if len(parts) < 2 or not re.fullmatch(r"[A-Za-z]{2}", parts[0]):
            errors.append(f"line {n}: start with a two-letter country code, then the server address")
            continue
        try:
            u = urlsplit(parts[1] if "://" in parts[1] else "socks5://" + parts[1])
            scheme = {"socks5": "socks5", "socks5h": "socks5", "http": "http", "https": "https"}.get(u.scheme)
            if not scheme or not u.hostname:
                raise ValueError("use socks5://host:port, http://host:port or https://host:port")
            port = u.port or (1080 if scheme == "socks5" else (443 if scheme == "https" else 8080))
        except ValueError as e:
            errors.append(f"line {n}: {e}")
            continue
        label = parts[2].lstrip("# ").strip() if len(parts) > 2 else ""
        out.setdefault(parts[0].upper(), []).append({"kind": scheme, "host": u.hostname, "port": port, "user": unquote(u.username or ""),
                                                      "password": unquote(u.password or ""), "label": label or f"{parts[0].upper()} server"})
    return out, errors


def socks5_get(gw_port, host, port, path, tls=True, timeout=25):
    """Fetch a page THROUGH the gateway (the same route the browser uses). Returns the body text."""
    s = socket.create_connection(("127.0.0.1", gw_port), timeout=timeout)
    try:
        s.sendall(b"\x05\x01\x00")
        if G._recvn(s, 2) != b"\x05\x00":
            raise OSError("the gateway refused the SOCKS5 handshake")
        h = host.encode("ascii")
        s.sendall(b"\x05\x01\x00\x03" + bytes([len(h)]) + h + struct.pack(">H", port))
        rep = G._recvn(s, 4)
        if rep[1] != 0:
            raise OSError(f"the gateway refused the connection (code {rep[1]}): kill switch or route down")
        atyp = rep[3]
        if atyp == 1:
            G._recvn(s, 4)
        elif atyp == 3:
            G._recvn(s, G._recvn(s, 1)[0])
        elif atyp == 4:
            G._recvn(s, 16)
        G._recvn(s, 2)
        if tls:
            s = ssl.create_default_context().wrap_socket(s, server_hostname=host)
        s.sendall(f"GET {path} HTTP/1.1\r\nHost: {host}\r\nUser-Agent: curl/8\r\nConnection: close\r\n\r\n".encode())
        data = b""
        while True:
            c = s.recv(65536)
            if not c:
                break
            data += c
        return data.split(b"\r\n\r\n", 1)[-1].decode("utf-8", "replace")
    finally:
        s.close()


def parse_trace(text):
    """Cloudflare's /cdn-cgi/trace -> {'ip': ..., 'loc': 'DE'}"""
    d = dict(l.split("=", 1) for l in text.splitlines() if "=" in l)
    return {"ip": d.get("ip", ""), "loc": d.get("loc", "")}


EXIT_CACHE_TTL = 300


class CountryRouter:
    def __init__(self, gateway, data_dir, tor_path="", kill_switch=True, tor_factory=None):
        self.gw, self.data_dir = gateway, data_dir
        self.tor_path, self.kill_switch = tor_path, kill_switch
        self._tor_factory = tor_factory or (lambda path, d: torctl.TorProcess(path, d))
        self.tor = None
        self.route = {"kind": "direct", "cc": "", "label": "Direct (no VPN)"}
        self.progress, self.error, self.busy = 0, "", False
        self._gen = 0
        self._lock = threading.Lock()
        self._exits_cache = ({}, 0.0, None)
        self.servers_path = os.path.join(data_dir, "country_servers.txt")
        self.servers = {}
        self.load_servers()

    # ---- servers you paste in
    def load_servers(self):
        try:
            with open(self.servers_path, encoding="utf-8") as f:
                self.servers, _ = parse_servers(f.read())
        except OSError:
            self.servers = {}

    def save_servers(self, text):
        servers, errors = parse_servers(text)
        if errors:
            return errors
        os.makedirs(self.data_dir, exist_ok=True)
        tmp = self.servers_path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            f.write(text)
        try:
            os.chmod(tmp, 0o600)
        except OSError:
            pass
        os.replace(tmp, self.servers_path)
        self.servers = servers
        return []

    def servers_text(self):
        try:
            with open(self.servers_path, encoding="utf-8") as f:
                return f.read()
        except OSError:
            return ("# One server per line:  <country code> <address>  [name]\n"
                    "# DE socks5://user:password@de1.example.com:1080  Frankfurt\n"
                    "# US https://us1.example.com:443\n")

    # ---- routes
    def use_direct(self):
        with self._lock:
            self._gen += 1
            self.busy, self.error = False, ""
            self.route = {"kind": "direct", "cc": "", "label": "Direct (no VPN)"}
        self.gw.set_upstream({"kind": "direct"})

    def use_server(self, cc, idx=0):
        with self._lock:
            self._gen += 1
            lst = self.servers.get(cc.upper(), [])
            if idx >= len(lst):
                self.error = f"no server saved for {cc.upper()}"
                return False
            spec = dict(lst[idx])
            self.busy, self.error = False, ""
            self.route = {"kind": "server", "cc": cc.upper(), "label": spec["label"]}
        self.gw.set_upstream(spec)
        return True

    def use_tor(self, cc=None):
        """Connect through Tor (exit in `cc`, or any exit). Returns at once; progress is in status()."""
        with self._lock:
            self._gen += 1
            gen = self._gen
            previous = dict(self.gw.upstream)
            self.busy, self.error, self.progress = True, "", 0
            self.route = {"kind": "tor", "cc": (cc or "").upper(), "label": "Tor" + (f" ({cc.upper()})" if cc else "")}
        if self.kill_switch:
            self.gw.set_upstream({"kind": "blocked"})                     # nothing leaves while the route is being built
        threading.Thread(target=self._tor_job, args=(gen, cc, previous), daemon=True).start()

    def _tor_job(self, gen, cc, previous):
        def alive():
            with self._lock:
                return gen == self._gen
        try:
            if self.tor is None or not self.tor.alive():
                path = self.tor_path or torctl.find_tor()
                if not path:
                    raise RuntimeError("the Tor program was not found (install Tor Browser, or choose tor.exe in 'Tor program...')")
                self._exits_cache = ({}, 0.0, None)
                self.tor = self._tor_factory(path, os.path.join(self.data_dir, "tor"))
                if not self.tor.start():
                    raise RuntimeError(self.tor.error or "Tor did not start")
            t0 = time.time()
            while alive():
                pct, _ = self.tor.control.bootstrap()
                self.progress = pct
                if pct >= 100:
                    break
                if time.time() - t0 > BOOTSTRAP_TIMEOUT:
                    raise RuntimeError(f"Tor could not connect to its network (stuck at {pct}%) - is Tor blocked on this network?")
                time.sleep(1)
            if not alive():
                return
            self.tor.control.set_exit_country(cc)
            if not alive():
                return
            with self._lock:
                if gen != self._gen:
                    return
                label = self.route["label"]
                self.busy = False
            self.gw.set_upstream({"kind": "socks5", "host": "127.0.0.1", "port": self.tor.socks_port, "user": "sb" + secrets.token_hex(6),
                                  "password": "x", "label": label})          # a new login = new circuits for the new country
        except Exception as e:
            restore = None
            with self._lock:
                if gen != self._gen:
                    return
                self.error, self.busy = str(e), False
                if not self.kill_switch:
                    restore = previous
                    if previous.get("kind") == "direct":
                        self.route = {"kind": "direct", "cc": "", "label": "Direct (no VPN)"}
            if restore is not None:
                self.gw.set_upstream(restore)

    def exit_countries(self):
        """{'DE': 120, ...} real exit counts when Tor is running (cached 5 min), else the usual list."""
        tor = self.tor
        if tor and tor.alive() and self.progress >= 100:
            cached, ts, cached_tor = self._exits_cache
            if cached and cached_tor is tor and time.monotonic() - ts < EXIT_CACHE_TTL:
                return cached
            try:
                got = tor.control.exit_countries()
                if got:
                    out = {k.upper(): v for k, v in got.items()}
                    self._exits_cache = (out, time.monotonic(), tor)
                    return out
            except Exception:
                pass
        return {c.upper(): 0 for c in torctl.STATIC_EXITS}

    def status(self):
        with self._lock:
            k = self.route["kind"]
            cc = self.route["cc"]
            label = self.route["label"]
            busy = self.busy
            error = self.error
            progress = self.progress
        if not error and not busy and k == "tor" and self.tor is not None and not self.tor.alive():
            error = "Tor stopped unexpectedly"
        if error:
            text = ("BLOCKED (kill switch) - " if self.kill_switch and k != "direct" else "") + error
        elif busy:
            text = f"Connecting to {label}... {progress}%"
        elif k == "direct":
            text = "Direct - no VPN"
        else:
            text = f"Connected: {label}"
        return {"text": text, "kind": k, "cc": cc, "busy": busy, "error": error, "progress": progress,
                "blocked": self.gw.upstream.get("kind") == "blocked"}

    def check_exit(self):
        """What the websites see: {'ip', 'loc'} read through the gateway (the same route as the browser)."""
        return parse_trace(socks5_get(self.gw.port, "www.cloudflare.com", 443, "/cdn-cgi/trace"))

    def shutdown(self):
        if self.tor:
            self.tor.stop()
