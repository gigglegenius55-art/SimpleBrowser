"""Real-Chromium tests: pop-up / new-page-ad blocker, media controls, media viewer, speed-limit menu."""
import json, math, os, struct, sys, tempfile, threading, time, wave
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
tmp = tempfile.mkdtemp(); os.environ["APPDATA"] = tmp
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import PyQt6.QtCore as _C                           # tests use their own temporary settings file, never your real settings
class _TempSettings(_C.QSettings):
    def __init__(self, *a):
        if len(a) == 2 and all(isinstance(x, str) for x in a): super().__init__(os.path.join(tmp, "test-settings.ini"), _C.QSettings.Format.IniFormat)
        else: super().__init__(*a)
_C.QSettings = _TempSettings

WAV = tmp + "/tone.wav"
with wave.open(WAV, "w") as f:
    f.setnchannels(1); f.setsampwidth(2); f.setframerate(8000)
    f.writeframes(b"".join(struct.pack("<h", int(6000 * math.sin(2 * math.pi * 440 * n / 8000))) for n in range(8000 * 20)))

PORT = [0]
def page(body, title="T"): return f"<!doctype html><title>{title}</title><body style='margin:0'>{body}</body>".encode()
def routes():
    P, AD = PORT[0], f"http://localhost:{PORT[0]}"
    return {
      "/hijack": page(f"<div id=big style='height:300px;background:#ddd'>empty area</div><a id=lnk href='/page2' target=_blank style='display:block;height:40px'>real link</a>"
                      f"<script>document.addEventListener('click',function(){{window.open('{AD}/ad?hijack')}});</script>", "hijack"),
      "/button": page("<button id=b1 style='width:200px;height:50px' onclick=\"window.open('/page2')\">same site</button>"
                      f"<button id=b2 style='width:200px;height:50px' onclick=\"window.open('{AD}/ad?foreign')\">other site</button>", "button"),
      "/script": page(f"<script>setTimeout(function(){{var a=document.createElement('a');a.href='{AD}/ad?script';a.target='_blank';document.body.appendChild(a);a.click();}},300);</script>", "script"),
      "/timer": page(f"<script>setTimeout(function(){{window.open('{AD}/ad?timer')}},300);</script>", "timer"),
      "/form": page(f"<form id=f action='{AD}/ad?form' target=_blank method=get></form><script>setTimeout(function(){{document.getElementById('f').submit()}},300);</script>", "form"),
      "/overlay": page(f"<p style='height:400px'>article text</p><a id=ov href='{AD}/ad?overlay' target=_blank style='position:fixed;left:0;top:0;width:100%;height:100%;opacity:0;z-index:9'></a>", "overlay"),
      "/page2": page("page two", "PAGE2"), "/ad": page("advert", "AD"),
      "/media": page("<audio id=a src='/tone.wav' loop></audio><video id=v width=400 height=300 style='display:block'></video>", "media"),
    }
class H(BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def do_GET(self):
        path = self.path.split("?")[0]
        if path == "/tone.wav": body, ct = open(WAV, "rb").read(), "audio/wav"
        else: body, ct = routes().get(path, b"404"), "text/html"
        a, b, code = 0, len(body) - 1, 200
        rng = self.headers.get("Range")
        if rng and path == "/tone.wav":                      # real servers support byte ranges, which is what makes seeking possible
            import re; m = re.match(r"bytes=(\d+)-(\d*)", rng); a = int(m.group(1)); b = int(m.group(2)) if m.group(2) else b; code = 206
        self.send_response(code); self.send_header("Content-Type", ct); self.send_header("Accept-Ranges", "bytes")
        if code == 206: self.send_header("Content-Range", f"bytes {a}-{b}/{len(body)}")
        self.send_header("Content-Length", str(b - a + 1)); self.end_headers()
        try: self.wfile.write(body[a:b + 1])
        except OSError: pass
srv = ThreadingHTTPServer(("127.0.0.1", 0), H); PORT[0] = srv.server_address[1]
threading.Thread(target=srv.serve_forever, daemon=True).start()
SITE = f"http://127.0.0.1:{PORT[0]}"

os.environ["QTWEBENGINE_CHROMIUM_FLAGS"] = (os.environ.get("QTWEBENGINE_CHROMIUM_FLAGS", "") + " --autoplay-policy=no-user-gesture-required").strip()
import browser as B
from PyQt6.QtCore import QPoint, Qt, QUrl
from PyQt6.QtGui import QColor, QImage
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication
app = QApplication(sys.argv)
w = B.Browser(); w.show(); w.download_dir = lambda: tmp
results = []
def pump(sec):
    t = time.time()
    while time.time() - t < sec: app.processEvents(); time.sleep(0.01)
def wait(cond, sec=8):
    t = time.time()
    while not cond() and time.time() - t < sec: app.processEvents(); time.sleep(0.01)
    return cond()
same = lambda a, b: os.path.normcase(os.path.abspath(a)) == os.path.normcase(os.path.abspath(b))
def check(name, ok, extra=""):
    results.append(bool(ok)); print(("PASS  " if ok else "FAIL  ") + name + (f"   [{extra}]" if extra else ""))
def js(view, code, world=None):
    out = []; (view.page().runJavaScript(code, world, out.append) if world is not None else view.page().runJavaScript(code, out.append))
    wait(lambda: out, 5); return out[0] if out else None
AW = B.QWebEngineScript.ScriptWorldId.ApplicationWorld.value
def open_site(path):
    v = w.current_view(); v.setUrl(QUrl(SITE + path)); pump(0.3)
    def ready():
        r = js(v, "location.pathname + '|' + document.readyState")          # fully loaded, and really this page
        return r == path + "|complete"
    t = time.time()
    while not ready() and time.time() - t < 15: pump(0.2)
    pump(0.6); return v
def click_el(v, sel):
    r = js(v, f"JSON.stringify(document.querySelector('{sel}').getBoundingClientRect())"); r = json.loads(r)
    pt = QPoint(int(r["left"] + r["width"] / 2), int(r["top"] + min(r["height"], 80) / 2))
    QTest.mouseClick(v.focusProxy() or v, Qt.MouseButton.LeftButton, pos=pt)
def tabs_n(): return sum(1 for i in range(w.tabs.count()) if isinstance(w.tabs.widget(i), B.WebView))
def close_extra(keep=1):
    while tabs_n() > keep:
        for i in range(w.tabs.count() - 1, -1, -1):
            if isinstance(w.tabs.widget(i), B.WebView) and w.tabs.widget(i) is not w.tabs.widget(0): w.close_tab(i); break
    w.tabs.setCurrentIndex(0)

pump(1.0)
v0 = w.current_view()
# ---------- 1. click-anywhere hijack
v = open_site("/hijack"); n = tabs_n()
click_el(v, "#big"); pump(1.2)
check("click on empty area: ad pop-up blocked", tabs_n() == n and len(v.pg_blocked) == 1, f"blocked={[b['how'] for b in v.pg_blocked]}")
check("   ...the 🛑 button appears with the count", w.popup_act.isVisible() and "1" in w.popup_act.text(), w.popup_act.text())
click_el(v, "#lnk"); pump(1.5)
newtab = [w.tabs.widget(i) for i in range(w.tabs.count()) if isinstance(w.tabs.widget(i), B.WebView) and w.tabs.widget(i) is not v0]
check("real link (target=_blank) still opens, hijack ad does not", tabs_n() == n + 1 and any(t.url().path() == "/page2" for t in newtab), f"tabs {n}->{tabs_n()}")
check("   ...and the hijack ad was reported", any("hijack" in b["url"] for b in v.pg_blocked))
close_extra()
# ---------- 2. buttons
v = open_site("/button"); n = tabs_n()
click_el(v, "#b1"); pump(1.5); check("button opening the site's own window: allowed", tabs_n() == n + 1); close_extra()
v = open_site("/button"); n = tabs_n(); click_el(v, "#b2"); pump(1.0)
check("button opening another site's window: blocked", tabs_n() == n and len(v.pg_blocked) == 1)
# ---------- 3. no click at all
for path, what in (("/script", "link created and clicked by a script"), ("/timer", "window.open from a timer"), ("/form", "hidden form sent to a new window")):
    v = open_site(path); n = tabs_n(); pump(1.5)
    check(f"{what}: blocked", tabs_n() == n and len(v.pg_blocked) + 0 >= (0 if path == "/timer" else 1), f"tabs {n}->{tabs_n()}, reported={len(v.pg_blocked)}")
# ---------- 4. invisible full-page link
v = open_site("/overlay"); n = tabs_n(); click_el(v, "#ov"); pump(1.2)
check("invisible full-page ad link: blocked", tabs_n() == n and any("invisible" in b["how"] for b in v.pg_blocked), f"{[b['how'] for b in v.pg_blocked]}")
# ---------- 5. settings: allow-list, strict, off
v = open_site("/hijack"); w.popups.allow_site("127.0.0.1"); pump(0.5); n = tabs_n(); click_el(v, "#big"); pump(1.5)
check("site on the allowed list: pop-ups open", tabs_n() == n + 1); close_extra(); w.popups.forget_site("127.0.0.1"); pump(0.5)
v = open_site("/hijack"); n = tabs_n(); click_el(v, "#big"); pump(1.0); check("removed from the list: blocked again", tabs_n() == n)
w.popups.set_mode("strict"); v = open_site("/button"); n = tabs_n(); click_el(v, "#b1"); pump(1.0)
check("strict mode: even the site's own button window is blocked", tabs_n() == n); 
w.popups.set_mode("off"); v = open_site("/hijack"); n = tabs_n(); click_el(v, "#big"); pump(1.5)
check("mode off: nothing is blocked", tabs_n() == n + 1); close_extra(); w.popups.set_mode("standard")

# ---------- 6. media controls
v = open_site("/media"); v.page().settings().setAttribute(B.QWebEngineSettings.WebAttribute.PlaybackRequiresUserGesture, False)
js(v, "document.getElementById('a').play()"); pump(0.6)
def cmd(c, a=None): return json.loads(js(v, B.mediactl.js(c, a), AW))
print("      state before:", cmd("seek", 0)); st = cmd("speed", "faster"); check("speed: faster", abs(st["rate"] - 1.25) < 1e-6, f"rate={st['rate']}")
st = cmd("speed", 2); check("speed: set 2x", st["rate"] == 2)
st = cmd("speed", "slower"); check("speed: slower", abs(st["rate"] - 1.75) < 1e-6, f"rate={st['rate']}")
t0 = cmd("seek", 0)["time"]; st = cmd("seek", 5); check("seek +5 s", st["time"] - t0 >= 4.5, f"{t0:.1f}->{st['time']:.1f}")
st = cmd("seek", -3); check("seek -3 s", st["time"] < t0 + 5 - 2, f"{st['time']:.1f}")
st = cmd("toggle"); check("play / pause toggles", st["paused"] is True); st = cmd("toggle"); check("   ...and back", st["paused"] is False)
check("mute on", cmd("mute")["muted"] is True); check("mute off", cmd("mute")["muted"] is False)
check("loop toggles", cmd("loop")["loop"] is False)           # the page's audio starts with loop on
w.media_cmd("speed", 1); pump(0.5); check("browser menu command reports status", "1x" in w.statusBar().currentMessage(), w.statusBar().currentMessage())
w.toggle_tab_mute(); check("mute this tab", v.page().isAudioMuted()); w.toggle_tab_mute()
js(v, "document.getElementById('a').pause()")
bar = None
QTest.mouseMove(v.focusProxy() or v, QPoint(150, 150)); pump(0.3); QTest.mouseMove(v.focusProxy() or v, QPoint(160, 160)); pump(0.5)
bar = js(v, "(function(){var h=document.documentElement.lastElementChild;return !!h && h.style.cssText.indexOf('2147483647')>=0})()", AW)
check("hover over a video shows the control bar", bar is True)
check("page cannot see the media-controls script", js(v, "typeof window.__lpMedia") == "undefined")

# ---------- 7. media viewer through the browser
imgs = []
for i, (cw, ch) in enumerate([(300, 200), (120, 120)], 1):
    p = f"{tmp}/pic{i}.png"; im = QImage(cw, ch, QImage.Format.Format_RGB32); im.fill(QColor(40 * i, 100, 200)); im.save(p); imgs.append(p)
w.open_media(imgs[0]); pump(0.5); viewer = w.pages.get("media")
check("Media Viewer tab opens a picture", viewer is not None and w.tabs.currentWidget() is viewer and same(viewer.current_path(), imgs[0]))
check("   ...with its folder's other pictures", [os.path.basename(p) for p in viewer.files] == ["pic1.png", "pic2.png"])
w.tabs.setCurrentIndex(0); v = w.current_view(); before = v.url().toString()
v.setUrl(QUrl.fromLocalFile(imgs[1])); pump(1.5)
check("a local picture opened in a web tab goes to the viewer instead", same(viewer.current_path(), imgs[1]) and v.url().toString() != QUrl.fromLocalFile(imgs[1]).toString(), v.url().toString()[:40])
txt = tmp + "/note.txt"; open(txt, "w").write("hi"); n = tabs_n(); w.open_media(txt); pump(0.8)
check("a non-media file opens as a normal tab", tabs_n() == n + 1)
check("viewer opens audio (wav)", w.pages["media"].open_path(WAV) and w.pages["media"].kind == "audio")
w.pages["media"].stop()
e = B.Entry(); e.name = "pic1.png"; e.folder = tmp; e.url = SITE + "/x"; e.state = "done"; e.total = e.received = 10; e.finished = e.started
card = B.DownloadCard(e, w.downloads); card.show(); card.update_view()
check("downloads card shows a View button for media", not card.b_view.isHidden())
e2 = B.Entry(); e2.name = "note.txt"; e2.folder = tmp; e2.state = "done"; e2.total = e2.received = 2; e2.finished = e2.started
c2 = B.DownloadCard(e2, w.downloads); c2.show(); c2.update_view(); check("   ...but not for other files", c2.b_view.isHidden())

# ---------- 8. custom download speed limit
w.set_speed_limit(3.5); w.refresh_speed_menu()
check("custom speed limit 3.5 MB/s is chosen and shown", w.lim_actions["custom"].isChecked() and "3.5" in w.lim_actions["custom"].text() and B.fastdl.get_limit() == 3_500_000)
w.set_speed_limit(5); w.refresh_speed_menu(); check("a preset value selects the preset", w.lim_actions[5].isChecked() and not w.lim_actions["custom"].isChecked())
w.set_speed_limit(0); w.refresh_speed_menu(); check("0 = unlimited", w.lim_actions[0].isChecked() and B.fastdl.get_limit() == 0)

print(); print(f"{sum(results)}/{len(results)} passed"); print("FEATURES PASSED" if all(results) else "FEATURES FAILED"); sys.stdout.flush(); os._exit(0 if all(results) else 1)
