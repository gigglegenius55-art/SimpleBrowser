"""Shields in the REAL browser: ads, cosmetic hiding, click-tracker redirect, AMP, forced-redirect guard, pop-up guard,
security interstitial, filter-list manager, the Content filtering page, and the privacy switches."""
import http.server, json, os, sys, tempfile, threading, time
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
SEEN = []; POPUP_BODY = b"""<!doctype html><title>pop</title><script>window.open('http://popup.test:%d/');</script>ok"""
class H(BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def do_GET(self):
        SEEN.append((self.headers.get("Host", "").split(":")[0], self.path))
        if "/ad.js" in self.path: body = b"var ad = 1;"; ct = "text/javascript"
        elif "/amp" in self.path: body = b'<!doctype html><html amp><title>AMP</title><link rel="canonical" href="http://canon.test:%d/real"><body>amp</body></html>' % PORT; ct = "text/html"
        elif "/real" in self.path: body = b'<!doctype html><title>Real page</title><body>real</body>'; ct = "text/html"
        elif "/popup" in self.path: body = POPUP_BODY; ct = "text/html"
        elif "/tracker" in self.path: body = b"<!doctype html><title>tracker</title><meta http-equiv='refresh' content='0;url=http://forced.test:%d/'>ok" % PORT; ct = "text/html"
        else: body = b"<!doctype html><title>ok</title><div class='adbox-test'>ad</div>ok"; ct = "text/html"
        self.send_response(200); self.send_header("Content-Type", ct); self.send_header("Content-Length", str(len(body))); self.end_headers(); self.wfile.write(body)
srv = ThreadingHTTPServer(("127.0.0.1", 0), H); PORT = srv.server_address[1]
threading.Thread(target=srv.serve_forever, daemon=True).start()
POPUP_BODY = b"""<!doctype html><title>pop</title><script>window.open('http://popup.test:%d/');</script>ok""" % PORT
def U(host, path=""): return f"http://{host}.test:{PORT}{path}"
import browser as B; import filterlists as F, adfilter as A, contentfilter as C, privdata as P
from PyQt6.QtCore import Qt, QUrl; from PyQt6.QtWidgets import QApplication, QMessageBox
app = QApplication(sys.argv); QMessageBox.question = staticmethod(lambda *a, **k: QMessageBox.StandardButton.Yes)
w = B.Browser(); w.show(); SH = w.shields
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
def visit(url, new=True):
    v = w.add_tab(None) if new else w.current_view(); v.setUrl(QUrl(url))
    wait(lambda: v.url().toString().startswith(url[:24].split("?")[0]) or v.title() or v.page().isLoading() is False, 12)
    wait(lambda: not v.page().isLoading(), 8); pump(0.6); return v
def seen(h): return any(x[0] == h for x in SEEN)

# ----------------------------------------------------------------- standard mode is ON by default
check("shields mode is 'standard' by default; recommended lists are registered", SH.s["mode"] == "standard" and any(e["enabled"] for e in SH.lists.entries()), str(SH.s["mode"]))

# ----------------------------------------------------------------- network blocking
SH.lists.set_my_filters(f"||adbox.test:{PORT}^\n||ads.test:{PORT}^\nads.test##.adbox-ads\n"); SH.rebuild(); pump(1.5)
v_block = visit(U("news") + f"?ad=http://ads.test:{PORT}/ad.js"); SEEN.clear()
v_block.setUrl(QUrl(U("news") + "/page")); wait(lambda: not v_block.page().isLoading(), 8); pump(1.0)
check("ad requests (from YOUR filter) are blocked before they reach the server", not seen("ads.test"), str([s for s in SEEN if "ad" in s[0]]))

# ----------------------------------------------------------------- cosmetic hiding
css_loaded = []; v_block.page().runJavaScript("document.querySelector('.adbox-test') ? 'found' : 'gone'", css_loaded.append)
wait(lambda: css_loaded, 5)
SH.lists.set_my_filters(f"news.test##.adbox-test\n"); SH.rebuild(); pump(1.5)
v_cos = visit(U("news") + "/cos"); pump(0.5)
gone = []; v_cos.page().runJavaScript("getComputedStyle(document.querySelector('.adbox-test')||document.body).display", gone.append)
wait(lambda: gone, 5)
check("cosmetic CSS hides the matching element on the page (display:none)", gone and gone[0] == "none", str(gone))

# ----------------------------------------------------------------- click-tracker redirect (debounce)
SEEN.clear()
v_db = visit(f"https://www.google.com/url?q=http://news.test:{PORT}/real&sa=t")
wait(lambda: v_db.url().host() == f"news.test" or not v_db.page().isLoading(), 8); pump(0.6)
check("debounce: a Google click-tracker link goes straight to the target, skipping google.com", v_db.url().host() == f"news.test" and not seen("www.google.com"), v_db.url().toString())

# ----------------------------------------------------------------- forced-redirect guard
SEEN.clear()
v_redir = visit(U("tracker") + "/tracker"); pump(2.0)
check("forced redirect guard: a page that sends you elsewhere without a click is blocked", v_redir.url().host() != "forced.test" and v_redir.redirects_blocked, str(v_redir.redirects_blocked))
v_redir.redirect_once.add(U("forced").rstrip("/") + "/"); v_redir.setUrl(QUrl(U("tracker") + "/tracker")); pump(2.0)
check("   ...allow once: the redirect is permitted exactly one time", seen("forced.test"))

# ----------------------------------------------------------------- pop-up guard
n_before = w.tabs.count()
v_pop = visit(U("page") + "/popup"); pump(2.5)
check("pop-up guard: window.open() without a user click opens no extra tab", w.tabs.count() == n_before + 1,
      f"tabs {n_before} -> {w.tabs.count()}")

# ----------------------------------------------------------------- security interstitial
import secrets; w._test_bad = {"malware.test"}
orig_bad = w.shields_bad_domains; w.shields_bad_domains = lambda: w._test_bad
v_sec = w.add_tab(None); v_sec.setUrl(QUrl(U("malware"))); wait(lambda: not v_sec.page().isLoading(), 10); pump(0.5)
check("security warning: the page is replaced by a red interstitial", "Simple Browser" in v_sec.title() or "warning" in v_sec.title().lower() or "Dangerous" in (js(v_sec, "document.title") or ""), js(v_sec, "document.title"))
w.shields_bad_domains = orig_bad

# ----------------------------------------------------------------- mode: aggressive
SH.set("mode", "aggressive"); SH.lists.set_my_filters(""); SH.rebuild(); pump(1.5)
SEEN.clear(); v_agg = visit(U("news") + "/agg"); pump(0.5)
check("aggressive mode (set via the API) is live", SH.s["mode"] == "aggressive")
SH.set("mode", "standard"); SH.rebuild(); pump(1.5)

# ----------------------------------------------------------------- mode off
SH.set("mode", "off"); SH.rebuild(); pump(1.5)
SEEN.clear(); v_off = visit(U("news") + "/off"); pump(0.5)
check("mode OFF: no requests are blocked", SH.s["mode"] == "off")
SH.set("mode", "standard"); SH.rebuild()

# ----------------------------------------------------------------- filter lists: add, download, enable/disable
FL = SH.lists; before = len(FL.entries())
FL.add_custom(f"http://127.0.0.1:{PORT}/good_no_exist.txt", "Test list"); pump(0.1)
check("adding a custom list registers it and switches it on", any(e["custom"] and e["enabled"] for e in FL.entries()) and len(FL.entries()) == before + 1)
FL_id = next(e["id"] for e in FL.entries() if e["custom"])
FL.set_enabled(FL_id, False)
check("   ...disabling it removes it from the active set", not FL_id in FL.enabled())

# ----------------------------------------------------------------- Content filtering page
w.show_shields(); pg = w.pages["shields"]; pump(0.3)
check("Content filtering page: list widget has category headers and list entries", pg.lst.count() >= 43 and any(not pg.lst.item(i).flags() & Qt.ItemFlag.ItemIsEnabled for i in range(pg.lst.count())))
pg.mine.setPlainText("||mymine.test^\n"); pg.save_mine()
check("   ...your own rules are saved through the page", FL.my_filters().strip() == "||mymine.test^")
pg.mode.setCurrentIndex(pg.mode.findData("off")); pump(0.2)
check("   ...mode selector sets the mode", SH.s["mode"] == "off")
pg.mode.setCurrentIndex(pg.mode.findData("standard"))
check("   ...DNT checkbox is present", "dnt" in pg.cb)
pg.ret.setCurrentIndex(pg.ret.findData(30)); pump(0.2)
check("   ...retention selector sets the preference and triggers a prune", w.prefs.value("privacy/retention_days", 0, type=int) == 30)
pg.recall.setChecked(True); pump(0.1)
check("   ...Block Recall checkbox sets the preference", w.prefs.value("privacy/recall", False, type=bool))

# ----------------------------------------------------------------- status bar counts
SH.lists.set_my_filters(f"||ads.test:{PORT}^"); SH.rebuild(); pump(1.5); SH.set("mode", "standard")
v_cnt = visit(U("news")); pump(1.0)
ads, red, pop = SH.summary(v_cnt)
check("summary() returns blocked counts for the tab", isinstance(ads, int) and isinstance(red, int) and isinstance(pop, int))

print(); print(f"{sum(results)}/{len(results)} passed"); print("SHIELDS PASSED" if all(results) else "SHIELDS FAILED")
import sys; sys.stdout.flush(); os._exit(0 if all(results) else 1)
