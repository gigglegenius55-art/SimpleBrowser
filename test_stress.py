"""Stress test: random pause/resume cycles with many connections - the file must always come out identical."""
import hashlib, os, random, re, sys, tempfile, threading, time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import importlib; fastdl = importlib.import_module(os.environ.get("FASTDL", "fastdl"))

DATA = os.urandom(12 * 1024 * 1024)
MD5 = hashlib.md5(DATA).hexdigest()

class H(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    def log_message(self, *a): pass
    def do_GET(self):
        a, b = 0, len(DATA) - 1
        m = re.match(r"bytes=(\d+)-(\d*)", self.headers.get("Range", ""))
        if m:
            a = int(m.group(1)); b = int(m.group(2)) if m.group(2) else b
            self.send_response(206); self.send_header("Content-Range", f"bytes {a}-{b}/{len(DATA)}")
        else:
            self.send_response(200)
        self.send_header("Content-Length", str(b - a + 1)); self.end_headers()
        pos = a
        try:
            while pos <= b:
                n = min(65536, b - pos + 1); self.wfile.write(DATA[pos:pos + n]); pos += n; time.sleep(float(os.environ.get("DELAY", "0.004")))
        except OSError:
            pass

srv = ThreadingHTTPServer(("127.0.0.1", 0), H); threading.Thread(target=srv.serve_forever, daemon=True).start()
URL = f"http://127.0.0.1:{srv.server_address[1]}/f.bin"
tmp = tempfile.mkdtemp()
RUNS, CONNS = int(sys.argv[1]) if len(sys.argv) > 1 else 25, int(sys.argv[2]) if len(sys.argv) > 2 else 16
bad = 0
for n in range(RUNS):
    final = os.path.join(tmp, f"s{n}.bin")
    dl = fastdl.SegDownload.create(URL, final + ".part", final, len(DATA), {}, final + ".json", CONNS)
    dl.start()
    for _ in range(random.randint(2, 5)):                      # several quick pause / resume cycles
        time.sleep(random.uniform(0.05, 0.3)); dl.pause(); time.sleep(random.uniform(0.0, 0.1)); dl.start()
    t = time.time()
    while dl.state not in ("done", "failed") and time.time() - t < 30: time.sleep(0.02)
    ok = dl.state == "done" and os.path.exists(final) and hashlib.md5(open(final, "rb").read()).hexdigest() == MD5
    if not ok:
        bad += 1
        print(f"run {n}: BAD  state={dl.state} err={dl.error!r} received={dl.received()}/{len(DATA)} parts={len(dl.segs)}")
print(f"{RUNS} runs, {CONNS} connections: {RUNS - bad} good, {bad} bad")
os._exit(1 if bad else 0)
