import hashlib, os, re, sys, tempfile, threading, time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import fastdl as new
import fastdl_old as old

DATA = os.urandom(24 * 1024 * 1024)
MD5 = hashlib.md5(DATA).hexdigest()
SLOW_START = [None]            # a request that starts at this offset runs ~12x slower (a "bad connection")


class H(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    def log_message(self, *a): pass
    def do_GET(self):
        a, b = 0, len(DATA) - 1
        rng = self.headers.get("Range")
        if rng:
            m = re.match(r"bytes=(\d+)-(\d*)", rng); a = int(m.group(1)); b = int(m.group(2)) if m.group(2) else b
            self.send_response(206); self.send_header("Content-Range", f"bytes {a}-{b}/{len(DATA)}")
        else:
            self.send_response(200)
        self.send_header("Content-Length", str(b - a + 1)); self.end_headers()
        delay = 0.13 if a == SLOW_START[0] else 0.01       # 64 KB per 10 ms = 6.5 MB/s, slow one 0.5 MB/s
        pos = a
        try:
            while pos <= b:
                n = min(65536, b - pos + 1); self.wfile.write(DATA[pos:pos + n]); pos += n; time.sleep(delay)
        except OSError:
            pass

srv = ThreadingHTTPServer(("127.0.0.1", 0), H); threading.Thread(target=srv.serve_forever, daemon=True).start()
URL = f"http://127.0.0.1:{srv.server_address[1]}/f.bin"
tmp = tempfile.mkdtemp()
md5 = lambda p: hashlib.md5(open(p, "rb").read()).hexdigest()

def run(mod, name, conns=8, total=len(DATA)):
    final = os.path.join(tmp, name); dl = mod.SegDownload.create(URL, final + ".part", final, total, {}, final + ".json", conns)
    dl.start(); t = time.time()
    while dl.state not in ("done", "failed") and time.time() - t < 60: time.sleep(0.02)
    assert dl.state == "done" and md5(final) == MD5, (name, dl.state, dl.error)
    return time.time() - t, dl

# --- 1. one slow connection: old engine vs new engine
SLOW_START[0] = 3 * (-(-len(DATA) // 8))                     # the 4th of 8 equal parts is slow
t_old, _ = run(old, "old.bin")
t_new, dl = run(new, "new.bin")
print(f"one slow connection  : old {t_old:.2f}s   new {t_new:.2f}s   -> {t_old / t_new:.1f}x faster  (parts grew 8 -> {len(dl.segs)} by stealing)")
assert t_new < t_old / 2 and len(dl.segs) > 8, "work stealing did not help"
SLOW_START[0] = None

# --- 2. all connections healthy: stealing must not make it slower
t_old, _ = run(old, "old2.bin"); t_new, _ = run(new, "new2.bin")
print(f"all connections fine : old {t_old:.2f}s   new {t_new:.2f}s")
assert t_new < t_old * 1.5

# --- 3. speed limit
new.set_limit(4_000_000)
final = os.path.join(tmp, "lim.bin"); dl = new.SegDownload.create(URL, final + ".part", final, len(DATA), {}, final + ".json", 4)
t = time.time(); dl.start()
while dl.state not in ("done", "failed") and time.time() - t < 60 and dl.received() < 10_000_000: time.sleep(0.02)
dt = time.time() - t; got = dl.received(); dl.cancel(); time.sleep(1.0); new.set_limit(0)
rate = got / dt / 1e6
print(f"speed limit 4 MB/s   : got {got/1e6:.1f} MB in {dt:.2f}s = {rate:.1f} MB/s")
assert 2.8 <= rate <= 5.0, rate

# --- 4. auto connections by size
sizes = [1, 3, 10, 100, 2000]; print("auto connections     :", {f"{s} MB": new.auto_conns(s * 1048576) for s in sizes})
assert [new.auto_conns(s * 1048576) for s in sizes] == [2, 2, 4, 8, 12]

# --- 5. pause / resume / restart-resume / cancel still work with stealing
final = os.path.join(tmp, "pr.bin"); sc = final + ".json"
dl = new.SegDownload.create(URL, final + ".part", final, len(DATA), {}, sc, 8); dl.start()
while dl.received() < 3_000_000: time.sleep(0.01)
dl.pause(); got = dl.received(); assert 0 < got < len(DATA); time.sleep(0.4); assert dl.received() - got < 1_000_000, "kept going while paused"
del dl
dl2 = new.SegDownload.from_sidecar(sc, final + ".part", final, {}); assert dl2.received() >= got - 1
dl2.start(); t = time.time()
while dl2.state not in ("done", "failed") and time.time() - t < 60: time.sleep(0.02)
assert dl2.state == "done" and md5(final) == MD5; print("pause + restart-resume: OK, file identical")
final = os.path.join(tmp, "cx.bin"); sc = final + ".json"
dl = new.SegDownload.create(URL, final + ".part", final, len(DATA), {}, sc, 4); dl.start(); time.sleep(0.3); dl.cancel(); time.sleep(1.2)
assert not os.path.exists(final + ".part") and not os.path.exists(sc); print("cancel cleanup: OK")
print("FASTDL2 ALL OK"); os._exit(0)
