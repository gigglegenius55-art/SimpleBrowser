"""Anonymous Mode in the REAL engine: self-test page, headers, tracking links, HTTPS-only, kill switch,
monitor, incognito, emergency wipe, dashboard. Hostnames *.test are mapped to this PC, so no internet is needed."""
import json, os, sys, tempfile, threading, time
tmp = tempfile.mkdtemp(); os.environ["APPDATA"] = tmp
os.environ["QTWEBENGINE_CHROMIUM_FLAGS"] = "--host-resolver-rules=\"MAP *.test 127.0.0.1\""
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import PyQt6.QtCore as _C
class _TempSettings(_C.QSettings):
    def __init__(self, *a):
        if len(a) == 2 and all(isinstance(x, str) for x in a): super().__init__(os.path.join(tmp, "test-settings.ini"), _C.QSettings.Format.IniFormat)
        else: super().__init__(*a)
_C.QSettings = _TempSettings
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
SEEN = []
class H(BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def do_GET(self):
        SEEN.append(self.path)
        if self.path.startswith("/echo"):
            body = json.dumps({"path": self.path, "dnt": self.headers.get("DNT"), "gpc": self.headers.get("Sec-GPC"),
                               "ua": self.headers.get("User-Agent"), "lang": self.headers.get("Accept-Language")}).encode()
            ctype = "text/plain"
        elif self.path.startswith("/canvas"):
            body = (b"<!doctype html><title>reader</title><script>var c=document.createElement('canvas');c.width=20;c.height=20;"
                    b"c.getContext('2d').fillRect(0,0,9,9);c.toDataURL();navigator.hardwareConcurrency;</script>ok"); ctype = "text/html"
        else:
            body = b"<!doctype html><title>plain</title>ok"; ctype = "text/html"
        self.send_response(200); self.send_header("Content-Type", ctype); self.send_header("Content-Length", str(len(body)))
        self.end_headers(); self.wfile.write(body)
srv = ThreadingHTTPServer(("127.0.0.1", 0), H); threading.Thread(target=srv.serve_forever, daemon=True).start()
PORT = srv.server_address[1]; SITE = f"http://a.test:{PORT}"; LOOP = f"http://127.0.0.1:{PORT}"
import browser as B
import anondata as AD
from types import SimpleNamespace
from PyQt6.QtCore import QUrl
from PyQt6.QtWidgets import QApplication
app = QApplication(sys.argv)
w = B.Browser(); w.show()
results = []
def pump(sec):
    t = time.time()
    while time.time() - t < sec: app.processEvents(); time.sleep(0.01)
def wait(cond, sec=10):
    t = time.time()
    while not cond() and time.time() - t < sec: app.processEvents(); time.sleep(0.01)
    return cond()
def check(name, ok, extra=""):
    results.append(bool(ok)); print(("PASS  " if ok else "FAIL  ") + name + (f"   [{extra}]" if extra else ""))
def js(view, code):
    out = []; view.page().runJavaScript(code, out.append); wait(lambda: out, 5); return out[0] if out else None
def go(view, url, settle=0.4):
    view.setUrl(QUrl(url)); wait(lambda: view.url().toString().startswith(url.split("?")[0][:20]) and not view.page().isLoading(), 10); pump(settle)
def echo(url):
    v = w.add_tab(None); go(v, url); txt = js(v, "document.body.innerText") or "{}"
    try: return json.loads(txt)
    except ValueError: return {}

# ---------------------------------------------------------------- defaults
check("Anonymous mode is OFF by default and the toolbar badge is hidden", not w.anon.enabled and not w.anon_tb.isVisible() and w.anon.script("n").startswith("/*"))
w.toggle_anon(True); pump(0.3)
check("switching it on shows the badge, persists, and activates protections", w.anon.enabled and w.anon_tb.isVisible() and w.anon.active_count() >= 15 and w.prefs.value("anon/enabled", False, type=bool))
check("Privacy menu toggle follows", w.anon_toggle.isChecked())

# ---------------------------------------------------------------- the self-test page, inside the real engine
v = w.run_privacy_selftest()
check("self-test page finishes", wait(lambda: v.title().startswith("selftest done"), 20), v.title())
res = js(v, "window.__sbResults") or []
bad = [r for r in res if r.get("pass") is False]
check(f"STANDARD level: every active protection works ({len(res)} checks)", len(res) >= 8 and not bad, "; ".join(f'{r["name"]}: {r["detail"]}' for r in bad))
w.anon.set_level("strict"); w.anon_changed("none")
v2 = w.run_privacy_selftest(); wait(lambda: v2.title().startswith("selftest done"), 20)
res2 = js(v2, "window.__sbResults") or []; bad2 = [r for r in res2 if r.get("pass") is False]
check(f"STRICT level: every active protection works ({len(res2)} checks, incl. media list + WebRTC off)", len(res2) > len(res) and not bad2, "; ".join(f'{r["name"]}: {r["detail"]}' for r in bad2))
w.anon.set_level("standard"); w.anon_changed("none")

# ---------------------------------------------------------------- network layer
e = echo(f"{SITE}/echo?keep=1&utm_source=spam&fbclid=zzz")
check("tracking parameters are stripped from the link (utm_, fbclid), others kept", e.get("path") == "/echo?keep=1", e.get("path"))
check("Do-Not-Track and Global Privacy Control headers are sent", e.get("dnt") == "1" and e.get("gpc") == "1", str((e.get("dnt"), e.get("gpc"))))
check("user-agent is generic (Windows/Chrome, no QtWebEngine) and language is en-US", "Windows NT 10.0" in (e.get("ua") or "") and "QtWebEngine" not in (e.get("ua") or "") and (e.get("lang") or "").startswith("en-US"), e.get("ua"))
policy_off = SimpleNamespace(thirdParty=True)
check("cookie filter refuses third-party cookies, allows first-party", w.anon.cookie_allowed(SimpleNamespace(thirdParty=True, firstPartyUrl=QUrl("https://site.test/"))) is False and w.anon.cookie_allowed(SimpleNamespace(thirdParty=False, firstPartyUrl=QUrl("https://site.test/"))) is True)

w.anon.set_feature("https_only", True); w.anon_changed("none")
before = len(SEEN); v = w.add_tab(None); v.setUrl(QUrl(f"{SITE}/x")); pump(2.5)
check("HTTPS-only: a plain http:// request never reaches the server", len(SEEN) == before)
e = echo(f"{LOOP}/echo")
check("HTTPS-only: loopback / local addresses are exempt", e.get("path") == "/echo")
w.anon.set_feature("https_only", False); w.anon_changed("none")

w.anon.set_feature("require_proxy", True); w.anon_changed("none")
before = len(SEEN); v = w.add_tab(None); v.setUrl(QUrl(f"{SITE}/y")); pump(2.0)
check("KILL SWITCH: with no proxy configured, nothing leaves the browser", len(SEEN) == before)
e = echo(f"{LOOP}/echo"); check("   ...but local addresses still work", e.get("path") == "/echo")
w.anon.set_feature("require_proxy", False); w.anon_changed("none")
e = echo(f"{SITE}/echo"); check("   ...and switching the kill switch off restores browsing", e.get("path") == "/echo")

# ---------------------------------------------------------------- monitor
v = w.add_tab(None); go(v, f"{SITE}/canvas", 1.2)
check("monitor: the site that read canvas + hardware is listed", wait(lambda: "a.test" in w.anon.log and {"canvas", "hardware"} <= w.anon.log["a.test"], 6), str(w.anon.log))

# ---------------------------------------------------------------- dashboard
w.show_anon(); pg = w.pages["anon"]
check("dashboard has a checkbox for every protection", set(pg.boxes) == set(AD.KEYS))
pg.boxes["canvas"].setChecked(False); pump(0.3)
check("unticking a box changes the policy live", w.anon.state["canvas"] is False and w.anon.js_on()["canvas"] is False)
pg.on_reset(); pump(0.3)
check("'Reset to level defaults' restores it", w.anon.state["canvas"] is True)
pg.master.setChecked(False); pump(0.3)
check("master switch off: policy off, badge hidden, script empty", not w.anon.enabled and not w.anon_tb.isVisible() and w.anon.script("n").startswith("/*"))
w.toggle_anon(True)

# ---------------------------------------------------------------- incognito + wipe
iw = w.new_incognito(f"{SITE}/"); pump(0.5)
check("incognito windows keep Anonymous Mode on, with their own fingerprint seed", iw.anon.enabled and iw.anon.seed != w.anon.seed)
w.history.data[:] = [{"t": "x", "u": "https://x.example/", "ts": time.time()}]
w.emergency_wipe(confirm=False); pump(0.8)
check("emergency wipe: history emptied, incognito windows closed, pages blanked",
      w.history.data == [] and iw not in B.Browser.windows and all(x.url().toString() in ("about:blank", "") for x in w.web_views()))
print(); print(f"{sum(results)}/{len(results)} passed"); print("ANON PASSED" if all(results) else "ANON FAILED")
sys.stdout.flush(); os._exit(0 if all(results) else 1)
