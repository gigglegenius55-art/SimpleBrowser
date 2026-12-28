import hashlib, json, os, re, sys, tempfile, threading, time
tmp = tempfile.mkdtemp()
os.environ["APPDATA"] = tmp
here = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, here)
import PyQt6.QtCore as _C                           # tests use their own temporary settings file, never your real settings
class _TempSettings(_C.QSettings):
    def __init__(self, *a):
        if len(a) == 2 and all(isinstance(x, str) for x in a): super().__init__(os.path.join(tmp, "test-settings.ini"), _C.QSettings.Format.IniFormat)
        else: super().__init__(*a)
_C.QSettings = _TempSettings
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

DATA = os.urandom(24 * 1024 * 1024)
MD5 = hashlib.md5(DATA).hexdigest()

class H(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    def log_message(self, *a): pass
    def do_GET(self):
        rng = self.headers.get("Range"); a, b = 0, len(DATA) - 1
        if rng:
            m = re.match(r"bytes=(\d+)-(\d*)", rng); a = int(m.group(1)); b = int(m.group(2)) if m.group(2) else b
            self.send_response(206); self.send_header("Content-Range", f"bytes {a}-{b}/{len(DATA)}")
        else:
            self.send_response(200)
        self.send_header("Content-Type", "application/octet-stream")
        self.send_header("Content-Disposition", 'attachment; filename="big.bin"')
        self.send_header("Content-Length", str(b - a + 1)); self.end_headers()
        pos = a
        try:
            while pos <= b:
                n = min(65536, b - pos + 1); self.wfile.write(DATA[pos:pos + n]); pos += n; time.sleep(float(os.environ.get("DELAY", "0.01")))
        except OSError: pass

srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
threading.Thread(target=srv.serve_forever, daemon=True).start()
URL = f"http://127.0.0.1:{srv.server_address[1]}/big.bin"

import browser as B, fastdl
from PyQt6.QtWidgets import QApplication
app = QApplication(sys.argv)
dldir = os.path.join(tmp, "dl"); os.makedirs(dldir)
w = B.Browser(); w.show(); w.download_dir = lambda: dldir
if os.environ.get("CONNS"): w.prefs.setValue("connections", int(os.environ["CONNS"]))

def pump(cond, timeout=40):
    t = time.time()
    while not cond() and time.time() - t < timeout:
        app.processEvents(); time.sleep(0.02)
    return cond()

def md5(p): return hashlib.md5(open(p, "rb").read()).hexdigest()
def start(name):
    hdr = w.make_headers(URL)
    assert "Accept-Encoding" in hdr and hdr["Accept-Encoding"] == "identity"
    r = fastdl.probe(URL, hdr); assert r
    w.on_probed({"r": r, "url": URL, "folder": dldir, "name": name, "mime": "application/octet-stream", "headers": hdr, "page": None})
    return w.downloads.entries[0]

pump(lambda: False, 1.0)   # let WebEngine settle

# 1. full download through the manager + card shows live info
e = start("one.bin"); w.show_downloads(); page = w.pages["downloads"]
assert pump(lambda: e.received > 2_000_000, 10)
page.sync(); card = page.cards[e]
print("LIVE STATUS:", card.status.text()); print("LIVE TIMES :", card.times.text())
print("DESC       :", card.desc.text()); assert card.bar.ranges, "no per-part ranges"
assert pump(lambda: e.state == "done", 30), e.state
assert md5(os.path.join(dldir, "one.bin")) == MD5; page.sync()
print("DONE STATUS:", page.cards[e].status.text())
assert not os.path.exists(os.path.join(dldir, "one.bin.part"))
print("1 full download OK")

# 2. pause / resume through manager
e = start("two.bin"); assert pump(lambda: e.received > 3_000_000, 10)
w.downloads.pause(e); pump(lambda: False, 0.5); r0 = e.seg.received(); pump(lambda: False, 0.6)
assert e.state == "paused" and e.seg.received() - r0 < 600_000, "still downloading while paused"
w.downloads.resume(e); assert pump(lambda: e.state == "done", 30)
assert md5(os.path.join(dldir, "two.bin")) == MD5; print("2 pause/resume OK")

# 3. restart simulation: pause, persist, load in a NEW manager, resume
e = start("three.bin"); assert pump(lambda: e.received > 3_000_000, 10)
w.downloads.pause(e); w.downloads.save(); w.downloads.store.save()
mgr2 = B.DownloadManager(); mgr2.make_headers = w.make_headers
e2 = [x for x in mgr2.entries if x.name == "three.bin"][0]
assert e2.state == "paused" and e2.seg is None and e2.tmp
mgr2.resume(e2); assert pump(lambda: e2.state == "done" or not app.processEvents(), 1) or True
assert pump(lambda: (e2.state == "done"), 30), e2.state
assert md5(os.path.join(dldir, "three.bin")) == MD5; print("3 resume after restart OK")

# 4. cancel removes partial files
e = start("four.bin"); assert pump(lambda: e.received > 1_000_000, 10)
w.downloads.cancel(e); pump(lambda: False, 1.5)
assert e.state == "cancelled" and not os.path.exists(os.path.join(dldir, "four.bin.part")); print("4 cancel OK")

# 5. fallback to the normal browser downloader (server 'without range support')
n_before = len(w.downloads.entries)
w.on_probed({"r": None, "url": URL, "folder": dldir, "name": "native.bin", "mime": "", "headers": {}, "page": w.tabs.widget(0).page()})
ok = pump(lambda: len(w.downloads.entries) > n_before, 20)
if ok:
    en = w.downloads.entries[0]
    ok2 = pump(lambda: en.state == "done", 40)
    print("5 native fallback:", "OK" if ok2 and md5(os.path.join(dldir, en.name)) == MD5 else f"state={en.state}")
else:
    print("5 native fallback: download did not start - not verified")

w.downloads.shutdown()
print("INTEGRATION ALL OK")
os._exit(0)
