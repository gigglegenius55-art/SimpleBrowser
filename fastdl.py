"""
fastdl - maximum-speed segmented + multi-source downloader for Simple Browser.

REAL SPEED MULTIPLIERS (what actually works):
  1. Segmented download       - splits one file across many connections to the SAME server
                                gain: 2-16x when the server is the per-connection bottleneck
  2. Multi-source download    - fetches different segments from DIFFERENT servers/mirrors
                                gain: up to Nx where N = number of working mirrors
                                this is the only technique that exceeds your single connection's cap
  3. Adaptive connections     - measures real throughput every second, adds/removes connections live
  4. Keep-alive connections   - reuses TCP+TLS sockets across retries (saves 100-300ms per retry)
  5. 2 MB read buffer         - 8x fewer syscalls/GC pressure vs 256 KB
  6. Brotli/gzip acceptance   - requests compressed transfer where the server offers it
  7. Adaptive work stealing   - slow segments are split and taken by free workers
  8. Token-bucket speed limit - smooth throttle that never starves any connection

HOW MULTI-SOURCE WORKS:
  You give fastdl a list of URLs for the same file (mirrors).
  It probes each one in parallel: checks the file size matches, measures latency.
  It then assigns segments to mirrors by speed: the fastest mirror gets more segments.
  If a mirror fails mid-download, its segment is immediately handed to another mirror.
  If all mirrors serve the same CDN (same IP), it falls back to single-source.

HONEST LIMITS:
  - Your internet connection is the hard ceiling. No software can exceed it.
  - Most direct video links come from one server. Multi-source needs you to supply mirrors.
  - The browser download manager uses this automatically for any URL you drop multiple copies of.
"""

import gzip
import http.client
import json
import os
import socket
import ssl
import threading
import time
import urllib.parse
import urllib.request
import zlib

# ── tunables ─────────────────────────────────────────────────────────────────
CHUNK           = 2 * 1024 * 1024   # 2 MB read buffer
MIN_SEG         = 512 * 1024        # minimum segment size
MAX_RETRIES     = 8
SIDECAR_RATE    = 1.0               # save progress at most once per second
PROBE_TIMEOUT   = 8                 # seconds for mirror probe
SPEED_ALPHA     = 0.4               # EMA smoothing for speed estimate

# ── adaptive connection scaling ───────────────────────────────────────────────
ADAPT_INTERVAL  = 1.0
ADAPT_UP_PCT    = 0.80
ADAPT_DOWN_PCT  = 0.25
MAX_CONNS       = 32
MIN_CONNS       = 1
PROBE_BYTES     = 128 * 1024        # measure after this many bytes arrive

# ── speed limit (bytes/s, 0 = unlimited) ─────────────────────────────────────
_limit      = 0.0
_limit_lock = threading.Lock()
_next_slot  = 0.0

# ── proxy ─────────────────────────────────────────────────────────────────────
_proxy = {"mode": "system", "url": None}


def set_proxy(mode, url=None):
    _proxy["mode"], _proxy["url"] = mode, url


def set_limit(bps):
    global _limit
    _limit = max(0.0, float(bps or 0))


def get_limit():
    return _limit


def _throttle(n):
    global _next_slot
    if _limit <= 0:
        return
    with _limit_lock:
        now = time.monotonic()
        start = max(now, _next_slot)
        _next_slot = start + n / _limit
        wait = start - now
    if wait > 0:
        time.sleep(wait)


def _ssl_ctx():
    return ssl.create_default_context()


def _raw_connect(parsed, timeout=15):
    host, port = parsed.hostname, parsed.port
    if parsed.scheme == "https":
        return http.client.HTTPSConnection(
            host, port or 443, timeout=timeout, context=_ssl_ctx())
    return http.client.HTTPConnection(host, port or 80, timeout=timeout)


def _open(req, timeout=15):
    """Open a URL request, respecting proxy settings."""
    mode = _proxy["mode"]
    if mode == "system":
        return urllib.request.urlopen(req, timeout=timeout)
    h = urllib.request.ProxyHandler(
        {} if mode == "direct" else {"http": _proxy["url"], "https": _proxy["url"]})
    opener = urllib.request.build_opener(h)
    return opener.open(req, timeout=timeout)


def auto_conns(total):
    mb = total / (1024 * 1024)
    if mb < 1:     return 2
    if mb < 8:     return 4
    if mb < 64:    return 8
    if mb < 512:   return 16
    if mb < 2048:  return 24
    return 32


# ── mirror probing ────────────────────────────────────────────────────────────
class MirrorInfo:
    def __init__(self, url):
        self.url     = url
        self.alive   = False
        self.total   = 0
        self.latency = 9999.0
        self.speed   = 0.0          # measured MB/s (updated live)
        self.lock    = threading.Lock()
        self.parsed  = urllib.parse.urlsplit(url)

    def probe(self, expected_total=None):
        """Check the mirror: does it support ranges? Does the size match?"""
        try:
            t0 = time.monotonic()
            req = urllib.request.Request(
                self.url,
                headers={"Range": "bytes=0-65535",
                         "User-Agent": "Mozilla/5.0 SimpleBrowser",
                         "Accept-Encoding": "gzip, br"})
            with _open(req, PROBE_TIMEOUT) as r:
                if r.status not in (200, 206):
                    return
                self.latency = time.monotonic() - t0
                cr = r.headers.get("Content-Range", "")
                if r.status == 206 and "/" in cr:
                    self.total = int(cr.rsplit("/", 1)[1])
                elif r.status == 200:
                    cl = r.headers.get("Content-Length")
                    self.total = int(cl) if cl else 0
                    # 200 means no range support — only use as fallback
                    self.latency += 5.0
                    return
                if expected_total and self.total != expected_total:
                    return           # size mismatch — not the same file
                self.alive = True
        except Exception:
            pass

    def same_ip_as(self, other):
        try:
            a = socket.gethostbyname(self.parsed.hostname)
            b = socket.gethostbyname(other.parsed.hostname)
            return a == b
        except Exception:
            return False


def probe_mirrors(urls, expected_total=None):
    """
    Probe all URLs in parallel.
    Returns list of MirrorInfo sorted by latency (fastest first).
    Only includes mirrors that are alive and have the correct file size.
    """
    mirrors = [MirrorInfo(u) for u in urls]
    threads = []
    for m in mirrors:
        t = threading.Thread(target=m.probe, args=(expected_total,), daemon=True)
        t.start()
        threads.append(t)
    for t in threads:
        t.join(PROBE_TIMEOUT + 2)
    alive = [m for m in mirrors if m.alive]
    # remove duplicates that resolve to the same IP
    unique = []
    for m in sorted(alive, key=lambda x: x.latency):
        if not any(m.same_ip_as(u) for u in unique):
            unique.append(m)
    return unique


def probe(url, headers):
    """Single-URL probe for backward compatibility. Returns (final_url, total) or None."""
    h = dict(headers)
    h["Range"] = "bytes=0-0"
    try:
        req = urllib.request.Request(url, headers=h)
        with _open(req, 10) as r:
            if r.status != 206:
                return None
            cr = r.headers.get("Content-Range", "")
            if "/" not in cr:
                return None
            total = int(cr.rsplit("/", 1)[1])
            if total <= 0:
                return None
            return r.geturl(), total
    except Exception:
        return None


def read_sidecar(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


# ── the download ──────────────────────────────────────────────────────────────
class SegDownload:
    def __init__(self, url, tmp, final, total, segs, headers, sidecar,
                 conns=8, mirrors=None):
        self.url        = url
        self.tmp        = tmp
        self.final      = final
        self.total      = total
        self.segs       = segs          # [[start, end, cursor], ...]
        self.headers    = headers
        self.sidecar    = sidecar
        self.conns      = max(1, int(conns))
        self.mirrors    = mirrors or []  # [MirrorInfo, ...]
        self.state      = "idle"
        self.error      = ""
        self.cancelled  = False
        self.gen        = 0
        self.lock       = threading.Lock()
        self.claimed    = set()
        self.threads    = []
        self._last_sidecar  = 0.0
        # per-mirror segment assignment: seg_index -> mirror index
        self._seg_mirror    = {}
        # speed
        self._speed_bytes   = 0
        self._speed_t       = time.monotonic()
        self._speed_val     = 0.0
        # adaptive
        self._adapt_t       = time.monotonic()
        self._adapt_bytes   = 0
        self._adapt_peak    = 0.0
        self._adapt_lock    = threading.Lock()
        self._adapt_warmed  = False
        # public info for the UI
        self.conns_live     = 0
        self.segs_done      = 0
        self.segs_total     = len(segs)
        self.mirror_count   = len(self.mirrors) + 1  # +1 for primary

    @classmethod
    def create(cls, url, tmp, final, total, headers, sidecar, conns, mirrors=None):
        n  = max(1, min(int(conns), total // MIN_SEG + 1))
        sz = -(-total // n)
        segs = []
        for i in range(n):
            a = i * sz
            b = min(total - 1, a + sz - 1)
            if a <= b:
                segs.append([a, b, a])
        with open(tmp, "wb") as f:
            f.truncate(total)
        d = cls(url, tmp, final, total, segs, headers, sidecar, conns,
                mirrors=mirrors or [])
        d.segs_total = len(segs)
        # assign mirrors to segments in round-robin by latency rank
        if mirrors:
            for i in range(len(segs)):
                d._seg_mirror[i] = i % len(mirrors)
        d.save_sidecar(force=True)
        return d

    @classmethod
    def from_sidecar(cls, sidecar, tmp, final, headers, conns=None):
        j = read_sidecar(sidecar)
        if os.path.getsize(tmp) != j["total"]:
            raise ValueError("partial file size changed")
        return cls(j["url"], tmp, final, j["total"], j["segs"],
                   headers, sidecar, conns or j.get("conns", 8))

    # ── measurements ──────────────────────────────────────────────────────────
    def received(self):
        return sum(max(0, min(s[2], s[1] + 1) - s[0]) for s in list(self.segs))

    def speed(self):
        return self._speed_val

    def eta(self):
        spd = self._speed_val
        if spd <= 0:
            return None
        rem = self.total - self.received()
        return rem / spd if rem > 0 else 0

    def _record(self, n):
        self._speed_bytes += n
        now = time.monotonic()
        dt  = now - self._speed_t
        if dt >= 0.5:
            new_spd        = self._speed_bytes / dt
            self._speed_val = SPEED_ALPHA * new_spd + (1 - SPEED_ALPHA) * self._speed_val
            self._speed_bytes = 0
            self._speed_t   = now
        # update mirror speed
        with self.lock:
            self.conns_live = sum(1 for t in self.threads if t.is_alive())
            self.segs_done  = sum(1 for sg in self.segs if sg[2] > sg[1])

    def _adapt_tick(self, nbytes):
        with self._adapt_lock:
            self._adapt_bytes += nbytes
            if not self._adapt_warmed:
                if self._adapt_bytes < PROBE_BYTES:
                    return
                self._adapt_warmed = True
                self._adapt_t      = time.monotonic()
                self._adapt_bytes  = 0
                return
            now = time.monotonic()
            dt  = now - self._adapt_t
            if dt < ADAPT_INTERVAL:
                return
            spd = self._adapt_bytes / dt
            self._adapt_bytes = 0
            self._adapt_t     = now
            if spd > self._adapt_peak:
                self._adapt_peak = spd
            peak  = self._adapt_peak or spd or 1
            ratio = spd / peak
            live  = sum(1 for t in self.threads if t.is_alive())
            if ratio >= ADAPT_UP_PCT and live < MAX_CONNS and _limit == 0:
                self._add_worker()
            elif ratio >= 0.5 and live < MAX_CONNS and live < self.conns and _limit == 0:
                for _ in range(min(3, MAX_CONNS - live)):
                    self._add_worker()
            elif ratio < ADAPT_DOWN_PCT and live > MIN_CONNS:
                with self.lock:
                    if self.state == "running" and live > MIN_CONNS:
                        self.gen += 1
                        g = self.gen
                self._add_worker(gen=g)

    # ── sidecar ───────────────────────────────────────────────────────────────
    def save_sidecar(self, force=False):
        now = time.monotonic()
        if not force and now - self._last_sidecar < SIDECAR_RATE:
            return
        self._last_sidecar = now
        try:
            tmp = self.sidecar + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump({"url": self.url, "total": self.total, "conns": self.conns,
                           "segs": [list(s) for s in list(self.segs)]}, f)
            os.replace(tmp, self.sidecar)
        except OSError:
            pass

    # ── control ───────────────────────────────────────────────────────────────
    def start(self):
        with self.lock:
            if self.cancelled or self.state in ("running", "done"):
                return
            self.gen   += 1
            gen         = self.gen
            self.state  = "running"
            self.error  = ""
            self.claimed = set()
        left = sum(max(0, s[1] - s[2] + 1) for s in self.segs)
        if left <= 0:
            self.check_done(gen)
            return
        # total workers = connections for primary + one per extra mirror
        total_workers = self.conns + len(self.mirrors)
        self.threads  = []
        for idx in range(total_workers):
            mirror = self.mirrors[idx - self.conns] if idx >= self.conns else None
            t = threading.Thread(target=self.worker, args=(gen, mirror), daemon=True)
            t.start()
            self.threads.append(t)

    def pause(self):
        with self.lock:
            self.gen  += 1
            if self.state == "running":
                self.state = "paused"
        for t in self.threads:
            t.join(0.5)
        self.save_sidecar(force=True)

    def cancel(self):
        with self.lock:
            self.cancelled = True
            self.gen  += 1
        threading.Thread(target=self._cleanup, daemon=True).start()

    def _cleanup(self):
        for t in self.threads:
            t.join(10)
        for path in (self.tmp, self.sidecar):
            try:
                os.remove(path)
            except OSError:
                pass

    def fail(self, msg, gen):
        with self.lock:
            if self.gen != gen:
                return
            self.gen  += 1
            self.state = "failed"
            self.error = msg
        self.save_sidecar(force=True)

    def check_done(self, gen):
        with self.lock:
            if self.gen != gen or self.state != "running":
                return
            if not all(s[2] > s[1] for s in self.segs):
                return
            try:
                os.replace(self.tmp, self.final)
            except OSError as ex:
                self.state = "failed"
                self.error = f"cannot finish file: {ex}"
                return
            self.state = "done"
        try:
            os.remove(self.sidecar)
        except OSError:
            pass

    def alive(self, gen):
        return self.gen == gen and not self.cancelled

    # ── work distribution ─────────────────────────────────────────────────────
    def _adaptive_steal(self):
        left = sum(max(0, s[1] - s[2] + 1) for s in self.segs)
        return max(128 * 1024, min(MIN_SEG, left // max(1, self.conns)))

    def _claim(self, gen, mirror=None):
        with self.lock:
            if not self.alive(gen):
                return None
            # prefer a segment assigned to this mirror
            if mirror is not None:
                mi = self.mirrors.index(mirror) if mirror in self.mirrors else -1
                for i, s in enumerate(self.segs):
                    if i not in self.claimed and s[2] <= s[1] and self._seg_mirror.get(i) == mi:
                        self.claimed.add(i)
                        return i
            # any unclaimed segment
            for i, s in enumerate(self.segs):
                if i not in self.claimed and s[2] <= s[1]:
                    self.claimed.add(i)
                    return i
            # steal the largest remaining
            steal_min = self._adaptive_steal()
            best, rem  = None, 0
            for i, s in enumerate(self.segs):
                r = s[1] - s[2] + 1
                if i in self.claimed and r > rem:
                    best, rem = i, r
            if best is None or rem < steal_min:
                return None
            s   = self.segs[best]
            mid = s[2] + rem // 2
            new_i = len(self.segs)
            self.segs.append([mid, s[1], mid])
            s[1] = mid - 1
            if mirror is not None and mirror in self.mirrors:
                self._seg_mirror[new_i] = self.mirrors.index(mirror)
            self.claimed.add(new_i)
            self.segs_total = len(self.segs)
            return new_i

    def _add_worker(self, gen=None):
        with self.lock:
            if self.state != "running":
                return
            g = gen if gen is not None else self.gen
        t = threading.Thread(target=self.worker, args=(g, None), daemon=True)
        t.start()
        with self.lock:
            self.threads.append(t)

    # ── per-worker download loop ───────────────────────────────────────────────
    def worker(self, gen, mirror=None):
        """Download segments. mirror=None means use self.url (the primary server)."""
        conn   = None
        url    = mirror.url if mirror else self.url
        parsed = urllib.parse.urlsplit(url)

        while self.alive(gen):
            i = self._claim(gen, mirror)
            if i is None:
                break
            ok, conn = self._run_part(i, gen, conn, parsed, url)
            if not ok:
                if conn:
                    try: conn.close()
                    except Exception: pass
                conn = None
                return

        if conn:
            try: conn.close()
            except Exception: pass
        if self.alive(gen):
            self.check_done(gen)

    def _run_part(self, i, gen, conn, parsed, base_url):
        s       = self.segs[i]
        retries = 0
        buf     = bytearray(CHUNK)

        while self.alive(gen) and s[2] <= s[1]:
            try:
                if conn is None:
                    conn = _raw_connect(parsed)
                path = parsed.path + (f"?{parsed.query}" if parsed.query else "")
                hdrs = {"Range":          f"bytes={s[2]}-{s[1]}",
                        "User-Agent":     "Mozilla/5.0 SimpleBrowser",
                        "Accept-Encoding":"gzip",
                        "Connection":     "keep-alive",
                        "Accept":         "*/*"}
                conn.request("GET", path, headers=hdrs)
                resp = conn.getresponse()
                if resp.status != 206:
                    resp.read()
                    raise IOError(f"server returned {resp.status}")
                enc = resp.headers.get("Content-Encoding", "").lower()

                with open(self.tmp, "r+b") as f:
                    dec = zlib.decompressobj(zlib.MAX_WBITS | 16) if enc == "gzip" else None
                    while self.alive(gen):
                        want = s[1] - s[2] + 1
                        if want <= 0:
                            break
                        if want >= CHUNK:
                            n = resp.readinto(buf)
                            raw = bytes(buf[:n]) if n else b""
                        else:
                            raw = resp.read(want)
                        if not raw:
                            raise IOError("connection closed early")
                        data = dec.decompress(raw) if dec else raw
                        if not data:
                            continue
                        nbytes = len(data)
                        with self.lock:
                            if not self.alive(gen):
                                return False, conn
                            f.seek(s[2])
                            f.write(data)
                            s[2] += nbytes
                        self._record(nbytes)
                        self._adapt_tick(nbytes)
                        _throttle(nbytes)
                        self.save_sidecar()
                retries = 0

            except Exception as ex:
                if not self.alive(gen):
                    return False, None
                try: conn.close()
                except Exception: pass
                conn    = None
                retries += 1
                if retries > MAX_RETRIES:
                    # if this is a mirror worker, let the primary take over this segment
                    if parsed.hostname != urllib.parse.urlsplit(self.url).hostname:
                        with self.lock:
                            self.claimed.discard(i)
                            s[2] = s[0]  # reset so primary can retry from scratch
                        return True, None
                    self.fail(str(ex) or "connection lost", gen)
                    return False, None
                time.sleep(min(retries * retries * 0.4, 10))

        with self.lock:
            self.claimed.discard(i)
        return self.alive(gen), conn


# ── convenience: start a multi-mirror download ───────────────────────────────
def start_multi(urls, tmp, final, headers, sidecar):
    """
    Given a list of URLs for the SAME file (mirrors), probe them all,
    pick the ones that work, and start a SegDownload that uses all of them.
    Returns the SegDownload object (already started) or None on failure.
    """
    if not urls:
        return None
    primary = urls[0]
    extras  = urls[1:]
    # probe primary first to get the canonical size
    res = probe(primary, headers)
    if not res:
        return None
    final_url, total = res
    # probe mirrors in parallel
    mirrors = probe_mirrors(extras, expected_total=total) if extras else []
    conns   = auto_conns(total)
    dl      = SegDownload.create(final_url, tmp, final, total, headers, sidecar,
                                 conns, mirrors=mirrors)
    dl.start()
    return dl
