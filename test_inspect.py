"""Phase 3 in the REAL engine: tracker blocking + per-site exceptions, connection monitor, cookie inspector, site data,
blocklists (file + web), per-site privacy (page script AND network headers), secure-DNS setting, dashboard.
Hostnames *.test are mapped to this PC; no internet needed."""
import json, os, sys, tempfile, threading, time
tmp = tempfile.mkdtemp(); os.environ["APPDATA"] = tmp
os.environ["NO_PROXY"] = "127.0.0.1,localhost"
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
GIF = bytes.fromhex("47494638396101000100800000000000ffffff21f90401000000002c00000000010001000002024401003b")
class H(BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def do_GET(self):
        host = (self.headers.get("Host") or "").split(":")[0]; SEEN.append((host, self.path.split("?")[0]))
        ctype, extra = "text/html", None
        if self.path.startswith("/page"):
            body = (b"<!doctype html><title>page</title><script>localStorage.setItem('k','v')</script>"
                    b"<img src='http://tracker.test:%d/px'><img src='http://other.test:%d/img'>ok" % (PORT, PORT)); extra = ("Set-Cookie", "c1=1; Path=/")
        elif self.path.startswith(("/px", "/img")): body, ctype = GIF, "image/gif"
        elif self.path.startswith("/echo"):
            body = json.dumps({"dnt": self.headers.get("DNT")}).encode(); ctype = "text/plain"
        elif self.path.startswith("/canvas"):
            body = (b"<!doctype html><title>x</title><script>var c=document.createElement('canvas');c.width=64;c.height=64;var x=c.getContext('2d');"
                    b"x.fillStyle='rgb(100,150,200)';x.fillRect(0,0,64,64);var d=x.getImageData(0,0,64,64).data,n=0;"
                    b"for(var i=0;i<d.length;i+=4)if(d[i]!=100||d[i+1]!=150||d[i+2]!=200)n++;document.title='diff='+n</script>")
        elif self.path.startswith("/list.txt"): body, ctype = b"! web list\n0.0.0.0 fromweb.test\n", "text/plain"
        else: body = b"<!doctype html><title>plain</title>ok"
        self.send_response(200); self.send_header("Content-Type", ctype); self.send_header("Content-Length", str(len(body)))
        if extra: self.send_header(*extra)
        self.end_headers(); self.wfile.write(body)
srv = ThreadingHTTPServer(("127.0.0.1", 0), H); PORT = srv.server_address[1]; threading.Thread(target=srv.serve_forever, daemon=True).start()
def U(host, path): return f"http://{host}.test:{PORT}{path}"
import browser as B
import anondata as AD, anonmode as AM, trackdata as TD
from PyQt6.QtCore import QUrl
from PyQt6.QtWidgets import QApplication, QMessageBox
app = QApplication(sys.argv)
QMessageBox.question = staticmethod(lambda *a, **k: QMessageBox.StandardButton.Yes)         # no dialogs in tests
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
def visit(url, new=True, settle=0.8, view=None):
    v = view or (w.add_tab(None) if new else w.current_view()); v.setUrl(QUrl(url))
    wait(lambda: v.url().toString().startswith(url[:24]) and not v.page().isLoading(), 10); pump(settle); return v
def has_c1(host): return any(k[2] == b"c1" and k[0].lstrip(".") == host for k in w.cookie_objs)
def seen(host, path=None): return any(h == host and (path is None or p == path) for h, p in SEEN)

# ------------------------------------------------------------------ categories + custom domain + monitor
check("defaults: ads + analytics + your lists ON, social OFF", w.trackers.on == {"ads": True, "analytics": True, "social": False, "custom": True})
w.lists.add_domain("tracker.test"); w.reload_lists()
check("a domain you add is blocked", w.trackers.match("tracker.test") == "custom" and "tracker.test" in w.lists.my_domains())
v1 = visit(U("news", "/page"))
check("the tracker request never reaches the server; the normal third party does", not seen("tracker.test") and seen("other.test", "/img"), str(SEEN))
d = w.monitor.for_page("news.test")
check("monitor: both third parties recorded, tracker marked blocked + categorised", set(d) == {"tracker.test", "other.test"} and d["tracker.test"]["blocked"] == 1 and d["tracker.test"]["cat"] == "custom" and d["other.test"]["blocked"] == 0, str(d))
# ------------------------------------------------------------------ per-site exception for trackers
w.anon.set_rule("news.test", {"mode": "custom", "f": {"trackers": False}}); SEEN.clear(); visit(U("news", "/page"), new=False)
check("per-site exception: 'allow trackers on this site' lets the request through", seen("tracker.test", "/px"), str(SEEN))
w.anon.remove_rule("news.test"); SEEN.clear(); visit(U("news", "/page"), new=False)
check("   ...and removing the rule blocks it again", not seen("tracker.test"))
# ------------------------------------------------------------------ inspector: this site, trackers across sites
visit(U("blog", "/page")); v1 = visit(U("news", "/page"))
w.show_inspector(); pg = w.pages["inspect"]; pg.tabs.setCurrentIndex(0); pg.refresh_site(); pump(0.3)
rows = {pg.site_tbl.item(r, 0).text(): [pg.site_tbl.item(r, c).text() for c in range(5)] for r in range(pg.site_tbl.rowCount())}
check("inspector 'This site' describes the page you came from (not the inspector tab)", "news.test" in pg.site_head.text() and "NOT encrypted" in pg.site_head.text(), pg.site_head.text()[:80])
check("   ...lists third parties with type, count, blocked", rows.get("tracker.test", [0] * 5)[2] == "Your lists" and rows["tracker.test"][4] == "yes" and rows.get("other.test", [0] * 5)[4] == "no", str(rows))
pg.tabs.setCurrentIndex(1); pg.refresh_trackers()
trk = {pg.trk_tbl.item(r, 0).text(): pg.trk_tbl.item(r, 2).text() for r in range(pg.trk_tbl.rowCount())}
check("'Trackers across sites': the tracker followed you across 2 sites", trk.get("tracker.test") == "2 site(s)", str(trk))
pg.tabs.setCurrentIndex(0); pg.refresh_site(); pg.site_tbl.selectRow([pg.site_tbl.item(r, 0).text() for r in range(pg.site_tbl.rowCount())].index("other.test")); pg.block_selected(pg.site_tbl)
check("'Block selected' adds the domain to your list", "other.test" in w.lists.my_domains() and w.trackers.match("other.test") == "custom")
# ------------------------------------------------------------------ cookies
check("cookie tracked for inspection (real cookie object)", wait(lambda: has_c1("news.test"), 5))
pg.tabs.setCurrentIndex(2); pg.ck_site.setChecked(True); pg.refresh_cookies()
names = [pg.ck_tbl.item(r, 1).text() for r in range(pg.ck_tbl.rowCount())]
check("cookie tab lists it (values never shown) and the 'only this site' filter works", "c1" in names and pg.ck_tbl.item(names.index("c1"), 6).text().endswith("B"), str(names))
pg.ck_tbl.selectRow(names.index("c1")); pg.delete_selected_cookies()
check("deleting the selected cookie removes only that site's cookie (the other site's stays)", wait(lambda: not has_c1("news.test"), 6) and has_c1("blog.test"))
# ------------------------------------------------------------------ site data
visit(U("news", "/page"), view=v1); pg.tabs.setCurrentIndex(3); pg.refresh_data()
check("site data tab reads localStorage of the page", wait(lambda: "localStorage:" in pg.data_head.text() and "1</b> item" in pg.data_head.text(), 8), pg.data_head.text()[:200])
pg.clear_site_data(); pump(1.0)
check("'Clear this site's data' empties localStorage and cookies", wait(lambda: js(v1, "localStorage.length") == 0, 6) and not has_c1("news.test"))
# ------------------------------------------------------------------ blocklists: dropped file, web list, category switch
open(os.path.join(w.lists.dir, "dropped.txt"), "w").write("0.0.0.0 dropped.test\n"); w.reload_lists()
check("a list file dropped into the lists folder is read", w.trackers.match("x.dropped.test") == "custom")
got = []; w.lists_updated.connect(got.append)
w.lists.add_source(f"http://127.0.0.1:{PORT}/list.txt", "Local test list"); w.update_lists_async(force=True)
check("a web list downloads in the background, then blocks", wait(lambda: got, 10) and "1 list(s) updated" in got[0] and w.trackers.match("fromweb.test") == "custom", str(got))
pg.tabs.setCurrentIndex(4); pg.refresh_lists(); pg.cat_boxes["social"].setChecked(True)
check("category checkbox: social switched on", w.trackers.on["social"] and w.trackers.match("connect.facebook.net") == "social" and w.prefs.value("trackers/social", False, type=bool))
pg.cat_boxes["social"].setChecked(False)
# ------------------------------------------------------------------ per-site anonymous mode (page script + headers)
w.toggle_anon(True); pump(0.5)
w.anon.set_rule("news.test", {"mode": "off"}); w.anon_changed("none")
tp = visit(U("blog", "/canvas")); tr = visit(U("news", "/canvas"))
check("protected site: canvas is noised; site with an 'off' rule: real canvas", wait(lambda: tp.title().startswith("diff="), 5) and int(tp.title().split("=")[1]) > 0 and tr.title() == "diff=0", f"{tp.title()} / {tr.title()}")
def dnt(host):
    v = visit(U(host, "/echo")); return (json.loads(js(v, "document.body.innerText") or "{}")).get("dnt")
check("network side agrees: DNT header on the protected site, none on the 'off' site", dnt("blog") == "1" and dnt("news") is None)
dlg = AM.SitePrivacyDialog(w, "www.bank.test"); dlg.mode.setCurrentIndex(2); dlg.rows["canvas"].setCurrentIndex(2); dlg.rows["trackers"].setCurrentIndex(1); dlg.save()
r = w.anon.sites.get("bank.test", {})
check("site dialog saves a custom rule (canvas OFF, trackers ON) for the registrable domain", r.get("mode") == "custom" and r["f"] == {"canvas": False, "trackers": True}, str(r))
w.show_anon(); ap = w.pages["anon"]
check("dashboard lists the sites with rules; Remove deletes one", any("bank.test" in ap.rules.item(i).text() for i in range(ap.rules.count())))
for i in range(ap.rules.count()):
    if "bank.test" in ap.rules.item(i).text(): ap.rules.setCurrentRow(i)
ap.remove_rule(); pump(0.3); check("   ...removed", "bank.test" not in w.anon.sites)
# ------------------------------------------------------------------ secure DNS setting (applies at next start)
pg.tabs.setCurrentIndex(5); pg.refresh_dns(); pg.dns_combo.setCurrentIndex(pg.dns_combo.findData("cloudflare")); pg.save_dns()
check("secure DNS: choice saved; builds the flags for the next start; not active this run", AD.doh_template(w.prefs).startswith("https://cloudflare-dns.com") and AD.doh_flags(w.prefs)[0] and not w.doh_active)
# ------------------------------------------------------------------ wipe
w.emergency_wipe(confirm=False); pump(0.6)
check("emergency wipe also clears the connection monitor and cookie list", w.monitor.across_sites() == [] and not w.cookie_objs)
print(); print(f"{sum(results)}/{len(results)} passed"); print("INSPECT PASSED" if all(results) else "INSPECT FAILED")
sys.stdout.flush(); os._exit(0 if all(results) else 1)
