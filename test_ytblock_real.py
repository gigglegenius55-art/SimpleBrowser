"""YouTube ad removal, tested in the REAL browser against a mock of YouTube's player and data (no network).
The mock page is served under the host name www.youtube.com; the same page under another host must be left untouched."""
import os, sys, tempfile, threading, time
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
tmp = tempfile.mkdtemp(); os.environ["APPDATA"] = tmp; os.environ["HOME"] = tmp
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen"); os.environ.setdefault("QTWEBENGINE_DISABLE_SANDBOX", "1")
import PyQt6.QtCore as _C
class _TS(_C.QSettings):
    def __init__(self, *a):
        if len(a) == 2 and all(isinstance(x, str) for x in a): super().__init__(os.path.join(tmp, "s.ini"), _C.QSettings.Format.IniFormat)
        else: super().__init__(*a)
_C.QSettings = _TS
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
PAGE = b"""<!doctype html><title>yt mock</title><body>
<script>var ytInitialPlayerResponse = {videoDetails:{title:'t'}, streamingData:{ok:1}, adPlacements:[{a:1}], playerAds:[{b:2}], adSlots:[{c:3}]};</script>
<div class="html5-video-player ad-showing" id="pl"><video id="vid"></video><button class="ytp-skip-ad-button" id="skip">Skip</button></div>
<ytd-ad-slot-renderer style="display:block;height:50px">AD</ytd-ad-slot-renderer>
<ytd-rich-item-renderer style="display:block;height:50px">REAL VIDEO ROW</ytd-rich-item-renderer>
<script>
var v = document.getElementById('vid'); window.__t = null; window.__clicked = false; v.muted = false; v.playbackRate = 1.5;
Object.defineProperty(v, 'duration', {get: function(){ return 30; }});
Object.defineProperty(v, 'currentTime', {get: function(){ return window.__t === null ? 0 : window.__t; }, set: function(x){ window.__t = x; }});
document.getElementById('skip').addEventListener('click', function(){ window.__clicked = true; });
window.apiTest = async function(){
  var r = await (await fetch('/youtubei/v1/player')).json();
  var j = JSON.parse('{"adPlacements":[1],"playerAds":[2],"keep":3}');
  return JSON.stringify({initAd:[ytInitialPlayerResponse.adPlacements, ytInitialPlayerResponse.playerAds, ytInitialPlayerResponse.adSlots].map(function(x){return x===undefined}),
     initKeep: !!ytInitialPlayerResponse.streamingData, fetchAd: r.adPlacements === undefined, fetchKeep: r.streamingData && r.streamingData.ok, parseAd: j.adPlacements === undefined && j.playerAds === undefined, parseKeep: j.keep});
};
</script></body>"""
API = b'{"streamingData":{"ok":1},"adPlacements":[{"x":1}],"playerAds":[{"y":2}]}'
class H(BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def do_GET(self):
        b, ct = (API, "application/json") if self.path.startswith("/youtubei") else (PAGE, "text/html")
        self.send_response(200); self.send_header("Content-Type", ct); self.send_header("Content-Length", str(len(b))); self.end_headers(); self.wfile.write(b)
srv = ThreadingHTTPServer(("127.0.0.1", 0), H); PORT = srv.server_address[1]; threading.Thread(target=srv.serve_forever, daemon=True).start()
os.environ["QTWEBENGINE_CHROMIUM_FLAGS"] = '--host-resolver-rules="MAP * 127.0.0.1:%d"' % PORT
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
    while not out and time.time() - t < 8: pump(0.05)
    return out[0] if out else None
def open_page(host):
    v = w.add_tab(None); v.setUrl(QUrl(f"http://{host}:{PORT}/watch")); t0 = time.time()
    while js(v, "typeof apiTest") != "function" and time.time() - t0 < 15: pump(0.3)
    return v
results = []
def check(name, ok, extra=""): results.append(bool(ok)); print(("PASS  " if ok else "FAIL  ") + name + (f"   [{extra}]" if extra else ""))
pump(1.0)
v = open_page("www.youtube.com"); pump(1.5)
import json
st = js(v, "[document.getElementById('vid').muted, document.getElementById('vid').playbackRate, window.__t, window.__clicked].join(',')")
check("an ad that starts is muted, jumped to its end (30 s) and 'Skip' is clicked", st and st.split(",")[0] == "true" and st.split(",")[2] == "30" and st.split(",")[3] == "true", str(st))
js(v, "document.getElementById('pl').classList.remove('ad-showing'); 1"); pump(1.0)
st = js(v, "[document.getElementById('vid').muted, document.getElementById('vid').playbackRate].join(',')")
check("when the ad is over, your sound and your playback speed (1.5x) come back", st == "false,1.5", str(st))
d = js(v, "[getComputedStyle(document.querySelector('ytd-ad-slot-renderer')).display, getComputedStyle(document.querySelector('ytd-rich-item-renderer')).display].join(',')")
check("ad rows are hidden, real video rows stay visible", d == "none,block", str(d))
r = js(v, "apiTest().then(function(x){ window.__api = x; }); 1"); pump(1.0); r = json.loads(js(v, "window.__api") or "{}")
check("ad data is removed from the first page data, fetch() answers and JSON.parse (real data kept)",
      r.get("initAd") == [True, True, True] and r.get("initKeep") and r.get("fetchAd") and r.get("fetchKeep") == 1 and r.get("parseAd") and r.get("parseKeep") == 3, str(r))
o = open_page("www.not-youtube.example"); pump(1.5)
st = js(o, "[document.getElementById('vid').muted, window.__t, window.__clicked, getComputedStyle(document.querySelector('ytd-ad-slot-renderer')).display, typeof ytInitialPlayerResponse.adPlacements].join(',')")
check("the same page on a different site is left completely alone", st == "false,,false,block,object" or st == "false,null,false,block,object", str(st))
print(); print(f"{sum(results)}/{len(results)} passed"); print("YTBLOCK PASSED" if all(results) else "YTBLOCK FAILED")
sys.stdout.flush(); os._exit(0 if all(results) else 1)
