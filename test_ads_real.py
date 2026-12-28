"""Ads in the REAL browser. Every host name is mapped to a local server, so if the browser ever contacts an ad
network the server sees the request. Loads a page that tries to pull scripts/images/frames from every built-in
ad domain (Google AdSense / Ad Manager, Amazon, exchanges, game-site and pop-up networks, YouTube ad endpoints)."""
import os, sys, tempfile, threading, time
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
tmp = tempfile.mkdtemp(); os.environ["APPDATA"] = tmp; os.environ["HOME"] = tmp
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen"); os.environ.setdefault("QTWEBENGINE_DISABLE_SANDBOX", "1")
import PyQt6.QtCore as _C
class _TS(_C.QSettings):
    def __init__(self, *a):
        if len(a) == 2 and all(isinstance(x, str) for x in a): super().__init__(os.path.join(tmp, "s.ini"), _C.QSettings.Format.IniFormat)
        else: super().__init__(*a)
_C.QSettings = _TS
import adhosts
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
SEEN = []
PAGE = ''
class H(BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def do_GET(self):
        SEEN.append(self.headers.get("Host", "").split(":")[0] + self.path.split("?")[0])
        if self.path.startswith("/page"):
            body = PAGE.encode(); ct = "text/html"
        else:
            body = b"/* x */"; ct = "text/javascript"
        self.send_response(200); self.send_header("Content-Type", ct); self.send_header("Content-Length", str(len(body))); self.end_headers(); self.wfile.write(body)
srv = ThreadingHTTPServer(("127.0.0.1", 0), H); PORT = srv.server_address[1]
threading.Thread(target=srv.serve_forever, daemon=True).start()
# every host name resolves to the local server (port 80 is rewritten to it), so URLs look exactly like real ones
os.environ["QTWEBENGINE_CHROMIUM_FLAGS"] = '--host-resolver-rules="MAP * 127.0.0.1:%d"' % PORT
paths = ["/pagead/js/adsbygoogle.js", "/show_ads.js", "/gampad/ads?x=1", "/pagead/ads?client=1"]
tags = [f'<script src="http://{h}/ad.js"></script>' for h in adhosts.HOSTS]
tags += [f'<img src="http://{h}/px.gif">' for h in adhosts.HOSTS[:40]]
tags += [f'<iframe src="http://{h}/frame"></iframe>' for h in adhosts.HOSTS[:25]]
tags += [f'<script src="http://content.test{p}"></script>' for p in paths]
tags += [f'<script src="http://www.youtube.com{p}"></script>' for p in ("/api/stats/ads?a=1", "/pagead/viewthroughconversion/1/", "/ptracking?a=1")]
tags += [f'<script src="http://ads.gamesite.test/serve.js"></script>', f'<script src="http://adservice.google.de/adsid.js"></script>']
CONTROL = [f'<script src="http://cdn.content.test/app.js"></script>', f'<script src="http://fonts.googleapis.com/f.js"></script>',
           f'<script src="http://www.gstatic.com/g.js"></script>', f'<script src="http://i.ytimg.com/y.js"></script>']
PAGE = ("<!doctype html><title>ads</title><body><ins class='adsbygoogle' style='display:block;height:90px'>AD</ins>"
        "<div data-ad-slot='123' style='height:50px'>AD2</div><div id='real' style='height:20px'>content</div>"
        + "".join(tags) + "".join(CONTROL) + "</body>")
import browser as B
from PyQt6.QtCore import QUrl
from PyQt6.QtWidgets import QApplication, QMessageBox
app = QApplication(sys.argv); QMessageBox.question = staticmethod(lambda *a, **k: QMessageBox.StandardButton.Yes)
w = B.Browser(); w.show()
def pump(s):
    t = time.time()
    while time.time() - t < s: app.processEvents(); time.sleep(0.02)
def js(v, code):
    out = []; v.page().runJavaScript(code, out.append); t = time.time()
    while not out and time.time() - t < 6: pump(0.05)
    return out[0] if out else None
results = []
def check(name, ok, extra=""):
    results.append(bool(ok)); print(("PASS  " if ok else "FAIL  ") + name + (f"   [{extra}]" if extra else ""))
pump(1.0)
v = w.add_tab(None); v.setUrl(QUrl(f"http://news.test:{PORT}/page")); pump(7.0)
ad_hosts = set(adhosts.HOSTS) | {"ads.gamesite.test", "adservice.google.de"}
hit_hosts = sorted({s.split("/")[0] for s in SEEN} & ad_hosts)
hit_paths = [s for s in SEEN if s.startswith("content.test/pagead") or s.startswith("content.test/show_ads") or s.startswith("content.test/gampad")]
hit_yt = [s for s in SEEN if s.startswith("www.youtube.com/")]
n_res = len(adhosts.HOSTS) + 40 + 25
check("the page really loaded", any(s == "news.test/page" for s in SEEN))
check("normal content IS fetched (control: cdn.content.test, fonts.googleapis.com, gstatic, ytimg)",
      all(any(s.startswith(h) for s in SEEN) for h in ("cdn.content.test/", "fonts.googleapis.com/", "www.gstatic.com/", "i.ytimg.com/")))
check(f"ZERO of {len(adhosts.HOSTS)} ad networks were contacted (scripts, images and frames)", not hit_hosts, f"contacted: {hit_hosts[:6]}")
check("ad URL patterns blocked on a normal host (/pagead/, /show_ads.js, /gampad/ads)", not hit_paths, str(hit_paths))
check("YouTube ad/tracking endpoints blocked (/api/stats/ads, /pagead/, /ptracking)", not hit_yt, str(hit_yt))
check("ads.<anything> third-party and adservice.google.<tld> blocked", not any(s.startswith(("ads.gamesite.test", "adservice.google.de")) for s in SEEN))
disp = js(v, "[getComputedStyle(document.querySelector('ins.adsbygoogle')).display, getComputedStyle(document.querySelector('[data-ad-slot]')).display, getComputedStyle(document.getElementById('real')).display].join(',')")
check("ad boxes are hidden on the page, real content is not", disp == "none,none,block", str(disp))
print(); print(f"{sum(results)}/{len(results)} passed"); print("ADS PASSED" if all(results) else "ADS FAILED")
sys.stdout.flush(); os._exit(0 if all(results) else 1)
