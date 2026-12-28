"""The merged theme system in the REAL browser: 27 themes in the menu, icons for every button (theme pictures, drawn styles,
your own files), installing every kind of file (also the earlier file format), incognito windows, history grouped by day."""
import json, os, sys, tempfile, threading, time
tmp = tempfile.mkdtemp(); os.environ["APPDATA"] = tmp
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import PyQt6.QtCore as _C                           # temporary settings file, never your real settings
class _TempSettings(_C.QSettings):
    def __init__(self, *a):
        if len(a) == 2 and all(isinstance(x, str) for x in a): super().__init__(os.path.join(tmp, "test-settings.ini"), _C.QSettings.Format.IniFormat)
        else: super().__init__(*a)
_C.QSettings = _TempSettings
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
class H(BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def do_GET(self):
        if self.path.startswith("/read"):        # only reports what this browser profile already has
            body = b"<!doctype html><title>x</title><script>document.title='C='+document.cookie+'|L='+(localStorage.getItem('x')||'none')</script>"
            cookie = None
        else:                                    # /set : stores a cookie + localStorage value
            body = b"<!doctype html><title>Cookie page</title><body>hello<script>localStorage.setItem('x','secret')</script></body>"
            cookie = "sb=1; Path=/"
        self.send_response(200); self.send_header("Content-Type", "text/html")
        if cookie: self.send_header("Set-Cookie", cookie)
        self.send_header("Content-Length", str(len(body))); self.end_headers(); self.wfile.write(body)
srv = ThreadingHTTPServer(("127.0.0.1", 0), H); threading.Thread(target=srv.serve_forever, daemon=True).start()
SITE = f"http://127.0.0.1:{srv.server_address[1]}/set"
READ = SITE.replace("/set", "/read")
import browser as B
import themedata as TD, themes as TH, zipfile
from PyQt6.QtCore import Qt, QUrl
from PyQt6.QtGui import QColor, QImage
from PyQt6.QtWidgets import QApplication
app = QApplication(sys.argv)
w = B.Browser(); w.show()
results = []
def pump(sec):
    t = time.time()
    while time.time() - t < sec: app.processEvents(); time.sleep(0.01)
def wait(cond, sec=8):
    t = time.time()
    while not cond() and time.time() - t < sec: app.processEvents(); time.sleep(0.01)
    return cond()
def check(name, ok, extra=""):
    results.append(bool(ok)); print(("PASS  " if ok else "FAIL  ") + name + (f"   [{extra}]" if extra else ""))
def js(view, code):
    out = []; view.page().runJavaScript(code, out.append); wait(lambda: out, 5); return out[0] if out else None
def loaded(view): return wait(lambda: view.url().toString().startswith("http") and not view.page().isLoading(), 10)
T = w.themes
IC = w.iconset
def app_qss(): return app.styleSheet()
def theme_named(n): return next((t for t in T.ordered() if t.name == n), None)
# ---------- 1. one theme list: your 7 art themes + 19 palettes + the classic look
ids = [t.id for t in T.ordered()]
check("27 themes: classic look + 7 art themes + 19 palette themes", len(ids) >= 27 and {TH.SYSTEM_ID, "crimson-eclipse", "kitsune-moon", "retro95", "nord", "min-white", "retro-green"} <= set(ids), str(len(ids)))
w.rebuild_theme_menu(); acts = w.theme_menu.actions()
check("Themes menu: sections for Retro / Minimal / Colourful / Art themes and the themes inside", all(any(a.isSeparator() and a.text() == s for a in acts) for s in ("Retro", "Minimal", "Colourful", "Art themes")) and any(a.text() == "Retro Windows 95" for a in acts))
check("   ...Icons submenu, Install, Dark web pages and Create-your-own are all there", all(any(a.text() == t or (a.menu() and a.menu().title() == t) for a in acts) for t in ("Icons", "Install theme or icon file…", "Dark web pages", "Create your own theme…")))
for t in T.ordered(): T.select(t.id); app.processEvents()
check("every one of the themes applies without errors", True)
T.select(TH.SYSTEM_ID); pump(0.2); check("Classic look keeps the original text symbols (no pictures)", w.icon_actions["back"].icon().isNull() and w.icon_actions["history"].icon().isNull() and w.mic_act.icon().isNull())
T.select("retro95"); pump(0.3)
check("a palette theme paints the app in its colours and gives EVERY button an icon", T.current().colors["accent"] in app_qss() and all(not a.icon().isNull() for a in w.icon_actions.values()) and not w.mic_act.icon().isNull(), str([k for k, a in w.icon_actions.items() if a.icon().isNull()]))
check("   ...its bevel style sheet is part of the result", "outset" in app_qss())
T.select("crimson-eclipse"); pump(0.3)
check("an art theme: its own pictures for the classic buttons, drawn icons for the rest (history, mic, cooling ...)", IC.resolve("back")[0] == "theme" and IC.resolve("history")[0] == "style" and not w.icon_actions["history"].icon().isNull() and not w.mic_act.icon().isNull())
IC.set_icon_style("glyph"); pump(0.2)
check("Icons > 'Text symbols': drawn icons go away, the theme's own pictures stay", w.icon_actions["history"].icon().isNull() and not w.icon_actions["back"].icon().isNull())
IC.set_icon_style("bold"); pump(0.2); check("   ...and 'Bold' draws them again", not w.icon_actions["history"].icon().isNull() and IC.resolve("history") == ("style", "bold"))
IC.set_icon_style("theme")
# ---------- 2. your own icon files, detected by name
T.select(TH.SYSTEM_ID); pump(0.2)
img = QImage(16, 16, QImage.Format.Format_ARGB32); img.fill(QColor("red")); img.save(os.path.join(IC.dir, "Refresh-24.png"))
check("a dropped 'Refresh-24.png' is detected as the reload icon by the folder watcher", wait(lambda: "reload" in IC.user_icons, 8))
check("   ...and the toolbar button uses it even with the classic look", wait(lambda: not w.icon_actions["reload"].icon().isNull(), 4))
os.remove(os.path.join(IC.dir, "Refresh-24.png"))
check("deleting the file brings the normal (text) icon back", wait(lambda: w.icon_actions["reload"].icon().isNull(), 8))
# ---------- 3. installing: the engine's own folder watcher, and every kind of dropped file
json.dump({"name": "Dropped Theme", "mode": "dark", "colors": {"accent": "#ff00aa"}}, open(os.path.join(T.user_dir(), "dropped.json"), "w"))
check("a theme .json dropped into the themes folder shows up on its own", wait(lambda: theme_named("Dropped Theme") is not None, 10))
T.select(theme_named("Dropped Theme").id); pump(0.3); check("   ...and its colours are applied", "#ff00aa" in app_qss())
src = os.path.join(tmp, "src"); os.makedirs(src, exist_ok=True)
q = os.path.join(src, "from_menu.qss"); open(q, "w").write("/* name: Menu Theme */ /* base: dark */\nQStatusBar{color:#abcdef}")
w.install_files([q]); pump(0.3)
check("install_files(): a bare .qss becomes a theme, is selected, and its rules are in the style sheet", T.current().name == "Menu Theme" and "#abcdef" in app_qss(), T.current().name)
zp = os.path.join(src, "old_format.sbtheme")
with zipfile.ZipFile(zp, "w") as z:
    z.writestr("Old/theme.json", json.dumps({"name": "Old Format", "base": "dark", "font": "Segoe UI", "colors": {"bg": "#101820", "field": "#223344", "accent": "#ff7a59"}, "qss": "QStatusBar { color: #123456; }", "icon_style": "thin"}))
w.install_files([zp]); pump(0.3)
check("a theme in the EARLIER file format (bg / field / base / inline qss) installs and works", T.current().name == "Old Format" and "#101820" in app_qss() and "#123456" in app_qss() and T.current().icon_style == "thin", T.current().name)
iz = os.path.join(src, "icons.zip")
with zipfile.ZipFile(iz, "w") as z:
    z.writestr("back.png", b"x"); z.writestr("mic.png", b"x"); z.writestr("readme.txt", "hi")
w.install_files([iz]); pump(0.5)
check("an icon-only zip installs its pictures as custom icons (detected by name)", {"back", "mic"} <= set(IC.user_icons), str(IC.user_icons))
for f in os.listdir(IC.dir):
    if f != "README.txt": os.remove(os.path.join(IC.dir, f))
IC.refresh(); T.select("crimson-eclipse"); pump(0.2)
check("incognito look comes from a window style sheet, so it works with every theme", all('QMainWindow[incognito="true"]' in IC.window_sheet() for _ in (0,)) and IC.window_sheet().count("{") == IC.window_sheet().count("}"))

# ---------- 4. incognito window (shares the one theme engine; has its own look and no visited-sites start page)
main_hist_before = len(w.history.data); sess_file = os.path.join(tmp, "SimpleBrowser", "session.json")
iw = w.new_incognito(SITE); app.processEvents()
check("incognito window opens (and is another window)", iw.incognito and iw is not w and iw in B.Browser.windows)
check("it uses its own off-the-record web profile", iw.profile.isOffTheRecord() and iw.profile is not w.profile and not w.profile.isOffTheRecord())
check("it is marked incognito for the theme + title", iw.property("incognito") is True and "Incognito" in iw.windowTitle())
check("incognito toolbar icons exist, the window has the purple incognito sheet, and it shares the app-wide theme engine", any(not a.icon().isNull() for a in iw.icon_actions.values()) and 'QMainWindow[incognito="true"]' in iw.styleSheet() and iw.themes is w.themes and iw.iconset is w.iconset)
check("incognito new tabs use the plain home page (the themed start page lists visited sites)", iw.new_tab_url().toString() == B.HOME_URL)
loaded(iw.current_view()); pump(0.5)
check("page loads in incognito", iw.current_view().title() == "Cookie page", iw.current_view().title())
check("incognito page can use cookies + localStorage itself", "sb=1" in str(js(iw.current_view(), "document.cookie")) and js(iw.current_view(), "localStorage.getItem('x')") == "secret")
check("incognito wrote NO history", iw.history.data == [] and len(w.history.data) == main_hist_before)
# isolation: what incognito stored must be invisible to the normal window and to a second incognito window
w.add_tab(QUrl(READ)); v = w.current_view(); loaded(v); pump(0.4)
check("normal window cannot see the incognito cookie or localStorage", v.title() == "C=|L=none", v.title())
iw.current_view().setUrl(QUrl(READ)); pump(1.0); wait(lambda: iw.current_view().title().startswith("C="), 5)
check("...while incognito itself still has them for the session", iw.current_view().title() == "C=sb=1|L=secret", iw.current_view().title())
iw2 = w.new_incognito(READ); loaded(iw2.current_view()); pump(0.4); wait(lambda: iw2.current_view().title().startswith("C="), 5)
check("a second incognito window starts clean (separate profile)", iw2.current_view().title() == "C=|L=none", iw2.current_view().title())
check("incognito never saves a session or a downloads list", not iw.session.persist and not iw.downloads.store.persist)
check("bookmarks made in incognito are the shared, saved ones", iw.bookmarks is w.bookmarks)
iw.close(); iw2.close(); pump(0.5)
check("closing incognito windows removes them", iw not in B.Browser.windows and iw2 not in B.Browser.windows)
check("the main window's history was untouched by incognito", all("secret" not in str(x) for x in w.history.data))

# ---------- 5. history page grouped by day
now = time.time()
w.history.data[:] = [{"t": "Old", "u": "https://a.example/", "ts": now - 3 * 86400}, {"t": "Yesterday site", "u": "https://b.example/", "ts": now - 86400},
                     {"t": "New", "u": "https://c.example/", "ts": now}]
w.show_history(); pump(0.3)
page = w.pages["history"]; items = [page.list.item(i) for i in range(page.list.count())]
heads = [i.text() for i in items if i.data(Qt.ItemDataRole.UserRole) is None]
check("history page has day headings: Today, Yesterday, a date", heads[:2] == ["Today", "Yesterday"] and len(heads) == 3, str(heads))
check("   ...headings can't be selected, entries can", all(not (i.flags() & Qt.ItemFlag.ItemIsSelectable) for i in items if i.data(Qt.ItemDataRole.UserRole) is None))
page.list.selectAll(); page.delete_selected()
check("   ...deleting everything selected removes only the real entries", w.history.data == [])

print(); print(f"{sum(results)}/{len(results)} passed"); print("ICONSET PASSED" if all(results) else "ICONSET FAILED")
sys.stdout.flush(); os._exit(0 if all(results) else 1)
