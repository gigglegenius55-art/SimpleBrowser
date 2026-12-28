"""
fastdl - multi-connection (segmented) downloader for Simple Browser.

Splits a file into parts, downloads them at the same time over several
connections, supports pause / resume (also after restart) and auto-retry.
No Qt imports, so it can be tested on its own.
"""
import json
import os
import threading
import time
import urllib.request

CHUNK = 256 * 1024
MIN_SEG = 512 * 1024      # never make parts smaller than this
MAX_RETRIES = 6           # per part, in a row, before the download pauses with an error


def probe(url, headers):
    """Return (final_url, total_size) if the server supports byte ranges, else None."""
    h = dict(headers)
    h["Range"] = "bytes=0-0"
    try:
        req = urllib.request.Request(url, headers=h)
        with urllib.request.urlopen(req, timeout=10) as r:
            if r.status != 206:
                return None
            total = int(r.headers.get("Content-Range", "").rsplit("/", 1)[1])
            return r.geturl(), total
    except Exception:
        return None


def read_sidecar(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


class SegDownload:
    def __init__(self, url, tmp, final, total, segs, headers, sidecar):
        self.url, self.tmp, self.final = url, tmp, final
        self.total, self.segs = total, segs          # segs: [[start, end, next_byte], ...]
        self.headers, self.sidecar = headers, sidecar
        self.state = "idle"       # idle | running | paused | done | failed
        self.error = ""
        self.cancelled = False
        self.gen = 0              # bumping this stops every running worker
        self.lock = threading.Lock()
        self.threads = []
        self.last_save = 0.0

    @classmethod
    def create(cls, url, tmp, final, total, headers, sidecar, conns):
        n = max(1, min(int(conns), total // MIN_SEG))
        size = -(-total // n)
        segs = []
        for i in range(n):
            a = i * size
            b = min(total - 1, a + size - 1)
            if a <= b:
                segs.append([a, b, a])
        with open(tmp, "wb") as f:
            f.truncate(total)
        d = cls(url, tmp, final, total, segs, headers, sidecar)
        d.save_sidecar()
        return d

    @classmethod
    def from_sidecar(cls, sidecar, tmp, final, headers):
        j = read_sidecar(sidecar)
        if os.path.getsize(tmp) != j["total"]:
            raise ValueError("partial file changed")
        return cls(j["url"], tmp, final, j["total"], j["segs"], headers, sidecar)

    def received(self):
        return sum(max(0, min(s[2], s[1] + 1) - s[0]) for s in self.segs)

    def alive(self, gen):
        return self.gen == gen and not self.cancelled

    def save_sidecar(self):
        self.last_save = time.monotonic()
        static = {k: v for k, v in self.headers.items() if k.lower() not in ("cookie", "range")}
        try:
            tmp = self.sidecar + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump({"url": self.url, "total": self.total,
                           "segs": self.segs, "static": static}, f)
            os.replace(tmp, self.sidecar)
        except OSError:
            pass

    def start(self):
        with self.lock:
            if self.cancelled or self.state in ("running", "done"):
                return
            self.gen += 1
            gen = self.gen
            self.state, self.error = "running", ""
            todo = [i for i, s in enumerate(self.segs) if s[2] <= s[1]]
        if not todo:
            self.check_done(gen)
            return
        self.threads = []
        for i in todo:
            t = threading.Thread(target=self.worker, args=(i, gen), daemon=True)
            t.start()
            self.threads.append(t)

    def pause(self):
        with self.lock:
            self.gen += 1
            if self.state == "running":
                self.state = "paused"
        for t in self.threads:
            t.join(0.05)
        self.save_sidecar()

    def cancel(self):
        with self.lock:
            self.cancelled = True
            self.gen += 1
        threading.Thread(target=self._cleanup, daemon=True).start()

    def _cleanup(self):
        for t in self.threads:
            t.join(10)
        for p in (self.tmp, self.sidecar):
            try:
                os.remove(p)
            except OSError:
                pass

    def fail(self, msg, gen):
        with self.lock:
            if self.gen != gen:
                return
            self.gen += 1
            self.state, self.error = "failed", msg
        self.save_sidecar()

    def check_done(self, gen):
        with self.lock:
            if self.gen != gen or self.state != "running":
                return
            if not all(s[2] > s[1] for s in self.segs):
                return
            try:
                os.replace(self.tmp, self.final)
            except OSError as ex:
                self.state, self.error = "failed", f"cannot finish file: {ex}"
                return
            self.state = "done"
        try:
            os.remove(self.sidecar)
        except OSError:
            pass

    def worker(self, i, gen):
        s = self.segs[i]
        retries = 0
        while self.alive(gen) and s[2] <= s[1]:
            try:
                h = dict(self.headers)
                h["Range"] = f"bytes={s[2]}-{s[1]}"
                req = urllib.request.Request(self.url, headers=h)
                with urllib.request.urlopen(req, timeout=8) as r:
                    if r.status != 206:
                        raise IOError(f"server answered {r.status}")
                    with open(self.tmp, "r+b") as f:
                        f.seek(s[2])
                        while self.alive(gen) and s[2] <= s[1]:
                            chunk = r.read(min(CHUNK, s[1] - s[2] + 1))
                            if not chunk:
                                raise IOError("connection closed early")
                            f.write(chunk)
                            f.flush()
                            s[2] += len(chunk)
                retries = 0
            except Exception as ex:
                if not self.alive(gen):
                    return
                retries += 1
                if retries > MAX_RETRIES:
                    self.fail(str(ex) or "connection lost", gen)
                    return
                time.sleep(min(retries * 1.5, 8))
        if self.alive(gen):
            self.check_done(gen)
