"""VPN / proxy support: send all browser traffic (and fast downloads) through a server you choose.

A browser cannot be a VPN on its own - it needs a server. This module lets you enter the proxy or SOCKS5
server that your VPN provider (or Tor) gives you; every page, image and download then leaves through it.
Settings are read before the web engine starts, so a change needs a restart of the browser.
"""
import json
import re
import socket
import ssl
import struct
import urllib.parse
import urllib.request
from dataclasses import dataclass

from PyQt6.QtCore import QSettings

ORG = "SimpleBrowser"
SCHEMES = ("http", "https", "socks5")
PRESETS = {
    "Tor service (port 9050)": ("socks5", "127.0.0.1", 9050),
    "Tor Browser running (port 9150)": ("socks5", "127.0.0.1", 9150),
}
IP_CHECK_HOST = "api.ipify.org"
IP_CHECK_PORT = 443
IP_CHECK_TLS = True


def _recvn(sock, n):
    buf = b""
    while len(buf) < n:
        chunk = sock.recv(n - len(buf))
        if not chunk:
            raise OSError("connection closed during SOCKS5 handshake")
        buf += chunk
    return buf


@dataclass
class ProxyConfig:
    mode: str = "off"            # off = direct | system = Windows proxy settings | manual = the server below
    scheme: str = "http"
    host: str = ""
    port: int = 0
    user: str = ""
    bypass: str = ""             # e.g. "localhost;127.0.0.1;*.lan"   (empty = browser default)

    # ---- storage (the password is never saved: it is asked for once per session)
    @classmethod
    def load(cls, prefs=None):
        p = prefs or QSettings(ORG, ORG)
        try:
            port = int(p.value("proxy_port", 0))
        except (TypeError, ValueError):
            port = 0
        mode = str(p.value("proxy_mode", "system"))
        scheme = str(p.value("proxy_scheme", "http"))
        return cls(mode if mode in ("off", "system", "manual") else "off",
                   scheme if scheme in SCHEMES else "http", str(p.value("proxy_host", "")), port,
                   str(p.value("proxy_user", "")), str(p.value("proxy_bypass", "")))

    def save(self, prefs=None):
        p = prefs or QSettings(ORG, ORG)
        for k, v in (("mode", self.mode), ("scheme", self.scheme), ("host", self.host), ("port", self.port),
                     ("user", self.user), ("bypass", self.bypass)):
            p.setValue("proxy_" + k, v)

    # ---- checks
    def validate(self):
        """None if usable, else a message for the person."""
        if self.mode != "manual":
            return None
        if not re.fullmatch(r"[A-Za-z0-9._-]+|\[[0-9A-Fa-f:]+\]", self.host or ""):
            return "Enter the server address, for example 127.0.0.1 or proxy.example.com."
        if not 1 <= int(self.port or 0) <= 65535:
            return "The port must be a number between 1 and 65535."
        if self.scheme not in SCHEMES:
            return "Choose the server type."
        if self.scheme == "socks5" and self.user:
            return ("The browser engine cannot sign in to a SOCKS5 server with a user name. Use an HTTP proxy, "
                    "or a SOCKS5 server that trusts your IP address.")
        return None

    @property
    def active(self):
        return self.mode == "manual" and self.validate() is None

    def label(self):
        return {"off": "direct connection", "system": "Windows proxy settings"}.get(
            self.mode, f"{self.scheme}://{self.host}:{self.port}")

    # ---- engine flags
    def chromium_flags(self):
        if self.mode == "off":
            return ["--no-proxy-server"]
        if self.mode == "system" or not self.active:
            return []
        flags = [f"--proxy-server={self.scheme}://{self.host}:{self.port}",
                 "--force-webrtc-ip-handling-policy=disable_non_proxied_udp"]   # stop WebRTC revealing the real IP
        if self.bypass.strip():
            flags.append(f"--proxy-bypass-list={self.bypass.strip()}")
        return flags

    # ---- downloads (urllib)
    def fast_downloads_ok(self):
        """The fast downloader speaks HTTP proxies; for SOCKS5 / HTTPS proxies the browser's own downloader is used."""
        return not self.active or self.scheme == "http"

    def urllib_mode(self, password=""):
        """-> (mode, url) for fastdl.set_proxy"""
        if self.mode == "off":
            return "direct", None
        if self.active and self.scheme == "http":
            cred = f"{urllib.parse.quote(self.user)}:{urllib.parse.quote(password)}@" if self.user and password else ""
            return "url", f"http://{cred}{self.host}:{self.port}"
        return "system", None



def _socks5_get_ip(cfg, timeout):
    """Minimal SOCKS5 client: asks api.ipify.org over HTTPS (through the server) for the address it sees."""
    s = socket.create_connection((cfg.host, cfg.port), timeout=timeout)
    try:
        s.sendall(b"\x05\x01\x00")
        if _recvn(s, 2) != b"\x05\x00":
            raise OSError("the SOCKS5 server wants a sign-in or refused the connection")
        host = IP_CHECK_HOST.encode("ascii")
        s.sendall(b"\x05\x01\x00\x03" + bytes([len(host)]) + host + struct.pack(">H", IP_CHECK_PORT))
        reply = _recvn(s, 4)
        if reply[1] != 0:
            raise OSError(f"the SOCKS5 server could not reach the internet (code {reply[1]})")
        atyp = reply[3]
        if atyp == 1:
            _recvn(s, 4)
        elif atyp == 3:
            _recvn(s, _recvn(s, 1)[0])
        elif atyp == 4:
            _recvn(s, 16)
        _recvn(s, 2)
        if IP_CHECK_TLS:
            s = ssl.create_default_context().wrap_socket(s, server_hostname=IP_CHECK_HOST)
        s.sendall(f"GET / HTTP/1.1\r\nHost: {IP_CHECK_HOST}\r\nConnection: close\r\n\r\n".encode("ascii"))
        data = b""
        while True:
            chunk = s.recv(4096)
            if not chunk:
                break
            data += chunk
        return data.split(b"\r\n\r\n", 1)[-1].decode("ascii", "replace").strip()
    finally:
        s.close()


def check_ip(cfg, password="", timeout=12):
    """Ask a public service which address it sees when we connect the way the browser will.
    Returns (ok, text). The only request is to api.ipify.org, and only when the person presses the button."""
    try:
        if cfg.active and cfg.scheme == "socks5":
            ip = _socks5_get_ip(cfg, timeout)
        else:
            if cfg.active and cfg.scheme in ("http", "https"):
                mode, url = cfg.urllib_mode(password)
                handler = urllib.request.ProxyHandler({"http": url, "https": url} if url else {})
            elif cfg.mode == "off":
                handler = urllib.request.ProxyHandler({})
            else:
                handler = urllib.request.ProxyHandler()
            with urllib.request.build_opener(handler).open(f"https://{IP_CHECK_HOST}/", timeout=timeout) as r:
                ip = r.read(200).decode("ascii", "replace").strip()
        if not re.fullmatch(r"[0-9A-Fa-f:.]{3,45}", ip):
            return False, "The server answered, but not with an address."
        return True, ip
    except Exception as ex:
        return False, str(ex) or ex.__class__.__name__
