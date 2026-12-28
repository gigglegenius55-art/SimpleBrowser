"""Tor, driven from the browser (pure Python, no Qt).

Tor sends your traffic through three relays; the LAST one (the exit) decides which country the websites think you are in.
`ExitNodes {de}` + `StrictNodes 1` makes Tor use only exits in Germany. Changing country is a control-port command, so it is
instant for new connections. No Tor server is needed from us: this just starts the tor program (from Tor Browser or the
Tor Expert Bundle) and talks to it on 127.0.0.1.

Honest limits: Tor is slower than a VPN, some sites block it, and a country only works if Tor has exit relays there."""
import binascii
import os
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import time

CC_RE = re.compile(r"^[a-z]{2}$")

# countries that normally have Tor exit relays (used until the real list is read from the running Tor)
STATIC_EXITS = ("de nl fr us gb se ch ca ro ru fi at cz pl lu ie no dk bg ua lt lv ee hu it es pt be sk si hr rs md il jp sg hk kr tw in au nz "
                "br ar cl mx za tr is cy gr").split()


def find_tor(saved=""):
    """Path of a tor program, or ''. Looks in: the saved path, TOR env var, Tor Browser, our own folder, PATH."""
    cands = [saved, os.environ.get("SB_TOR", "")]
    home = os.path.expanduser("~")
    for base in (os.environ.get("LOCALAPPDATA", ""), os.environ.get("ProgramFiles", ""), os.path.join(home, "Desktop"), home,
                 os.path.join(home, "Downloads")):
        if base:
            cands += [os.path.join(base, "Tor Browser", "Browser", "TorBrowser", "Tor", "tor.exe"),
                      os.path.join(base, "tor-expert-bundle", "tor", "tor.exe"), os.path.join(base, "tor", "tor.exe")]
    cands += [shutil.which("tor") or "", shutil.which("tor.exe") or "", "/usr/sbin/tor", "/usr/bin/tor", "/usr/local/bin/tor"]
    for c in cands:
        if c and os.path.isfile(c):
            return c
    return ""


def _geoip_files(tor_path):
    d = os.path.dirname(tor_path)
    for root in (os.path.join(d, "..", "Data", "Tor"), os.path.join(d, "..", "data"), os.path.join(d, "data"), d, "/usr/share/tor"):
        g, g6 = os.path.join(root, "geoip"), os.path.join(root, "geoip6")
        if os.path.isfile(g):
            return os.path.abspath(g), os.path.abspath(g6) if os.path.isfile(g6) else ""
    return "", ""


def _free_port():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    p = s.getsockname()[1]
    s.close()
    return p


def parse_ns(text):
    """Router status text ('r ...' and 's ...' lines) -> [(ip, flags set)]"""
    out, ip = [], None
    for line in text.splitlines():
        if line.startswith("r "):
            parts = line.split()
            ip = parts[6] if len(parts) > 6 else None
        elif line.startswith("s ") and ip:
            out.append((ip, set(line[2:].split())))
            ip = None
    return out


class TorControl:
    """Minimal Tor control-port client."""

    def __init__(self, port, host="127.0.0.1", timeout=15):
        self.sock = socket.create_connection((host, port), timeout=timeout)
        self.f = self.sock.makefile("rb")

    def close(self):
        try:
            self.sock.close()
        except OSError:
            pass

    def _reply(self):
        lines, code = [], 0
        while True:
            raw = self.f.readline()
            if not raw:
                raise ConnectionError("tor closed the control connection")
            line = raw.decode("utf-8", "replace").rstrip("\r\n")
            code, sep, rest = line[:3], line[3:4], line[4:]
            if sep == "+":                                  # a data block: lines until a single '.'
                block = [rest]
                while True:
                    l2 = self.f.readline().decode("utf-8", "replace").rstrip("\r\n")
                    if l2 == ".":
                        break
                    block.append(l2[1:] if l2.startswith("..") else l2)
                lines.append("\n".join(block))
            else:
                lines.append(rest)
                if sep == " ":
                    return code, lines

    def cmd(self, line):
        self.sock.sendall(line.encode() + b"\r\n")
        code, lines = self._reply()
        return code == "250", lines

    def authenticate(self, cookie_path, wait=10):
        t0 = time.time()
        while not os.path.isfile(cookie_path) and time.time() - t0 < wait:
            time.sleep(0.1)
        with open(cookie_path, "rb") as f:
            ok, lines = self.cmd("AUTHENTICATE " + binascii.hexlify(f.read()).decode())
        if not ok:
            raise PermissionError("tor refused the control cookie: " + " ".join(lines))

    def getinfo(self, key):
        ok, lines = self.cmd("GETINFO " + key)
        if not ok:
            return None
        v = lines[0]
        return v.split("=", 1)[1] if "=" in v else v

    def set_exit_country(self, cc):
        """cc = 'de' ... or None for 'any exit'. Strict: if there is no exit there, connections fail (they do not go elsewhere)."""
        if cc is None:
            ok, lines = self.cmd("SETCONF ExitNodes StrictNodes")
        else:
            cc = cc.lower()
            if not CC_RE.match(cc):
                raise ValueError("country code must be two letters")
            ok, lines = self.cmd("SETCONF ExitNodes={%s} StrictNodes=1" % cc)
        if not ok:
            raise RuntimeError("tor: " + " ".join(lines))
        self.newnym()

    def newnym(self):
        return self.cmd("SIGNAL NEWNYM")[0]

    def bootstrap(self):
        """(percent, summary) of Tor's start-up."""
        v = self.getinfo("status/bootstrap-phase") or ""
        m = re.search(r"PROGRESS=(\d+)", v)
        s = re.search(r'SUMMARY="([^"]*)"', v)
        return (int(m.group(1)) if m else 0), (s.group(1) if s else "")

    def exit_countries(self):
        """{country: number of usable exits}, read from the live network list (empty until Tor has bootstrapped)."""
        text = self.getinfo("ns/all")
        if not text:
            return {}
        out = {}
        for ip, flags in parse_ns(text):
            if {"Exit", "Running", "Valid"} <= flags and "BadExit" not in flags:
                cc = self.getinfo("ip-to-country/" + ip)
                if cc and CC_RE.match(cc):
                    out[cc] = out.get(cc, 0) + 1
        return out


class TorProcess:
    def __init__(self, tor_path, data_dir):
        self.tor_path, self.data_dir = tor_path, data_dir
        self.socks_port = self.control_port = 0
        self.proc = None
        self.control = None
        self.error = ""

    def torrc(self):
        d = self.data_dir.replace("\\", "/")
        g, g6 = _geoip_files(self.tor_path)
        lines = [f'DataDirectory "{d}"', f"SocksPort 127.0.0.1:{self.socks_port} IsolateSOCKSAuth",
                 "SocksPolicy accept 127.0.0.1", "SocksPolicy reject *",
                 f"ControlPort 127.0.0.1:{self.control_port}",
                 "CookieAuthentication 1", "CookieAuthFileGroupReadable 0",
                 f'CookieAuthFile "{d}/control_auth_cookie"', "ClientOnly 1", "AvoidDiskWrites 1",
                 "SafeLogging 1",
                 'Log notice file notices.log']      # (relative: tor does not strip quotes here, and Windows paths may hold spaces)
        if g:
            lines.append(f'GeoIPFile "{g.replace(chr(92), "/")}"')
        if g6:
            lines.append(f'GeoIPv6File "{g6.replace(chr(92), "/")}"')
        return "\n".join(lines) + "\n"

    def start(self, wait=25):
        os.makedirs(self.data_dir, mode=0o700, exist_ok=True)
        try:
            os.chmod(self.data_dir, 0o700)
        except OSError:
            pass
        self.socks_port, self.control_port = _free_port(), _free_port()
        rc = os.path.join(self.data_dir, "torrc")
        with open(rc, "w", encoding="utf-8") as f:
            f.write(self.torrc())
        flags = 0x08000000 if sys.platform == "win32" else 0            # no console window on Windows
        try:
            self.proc = subprocess.Popen([self.tor_path, "-f", rc], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, creationflags=flags, cwd=self.data_dir)
        except OSError as e:
            self.error = f"could not start tor: {e}"
            return False
        t0 = time.time()
        while time.time() - t0 < wait:
            if self.proc.poll() is not None:
                self.error = "tor stopped at start-up (see notices.log in " + self.data_dir + ")"
                return False
            try:
                self.control = TorControl(self.control_port, timeout=15)
                self.control.authenticate(os.path.join(self.data_dir, "control_auth_cookie"))
                return True
            except (OSError, PermissionError, ConnectionError):
                if self.control:
                    self.control.close()
                self.control = None
                time.sleep(0.3)
        self.error = "tor did not open its control port in time"
        self.stop()
        return False

    def alive(self):
        return self.proc is not None and self.proc.poll() is None

    def stop(self):
        if self.control:
            try:
                self.control.cmd("SIGNAL SHUTDOWN")
            except Exception:
                pass
            self.control.close()
            self.control = None
        if self.proc and self.proc.poll() is None:
            try:
                self.proc.terminate()
                self.proc.wait(5)
            except Exception:
                self.proc.kill()
        self.proc = None
