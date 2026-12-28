"""Theme system tests: engine (no window needed) and the browser with a real Chromium start screen."""
import json, os, shutil, sys, tempfile, threading, time, zipfile
tmp = tempfile.mkdtemp(); os.environ["APPDATA"] = tmp
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import PyQt6.QtCore as _C                           # tests use their own temporary settings file, never your real settings
class _TempSettings(_C.QSettings):
    def __init__(self, *a):
        if len(a) == 2 and all(isinstance(x, str) for x in a): super().__init__(os.path.join(tmp, "test-settings.ini"), _C.QSettings.Format.IniFormat)
        else: super().__init__(*a)
_C.QSettings = _TempSettings
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
HERE = os.path.dirname(os.path.abspath(__file__))
res = []
def check(name, ok, extra=""): res.append(bool(ok)); print(("PASS  " if ok else "FAIL  ") + name + (f"   [{extra}]" if extra else ""))

class H(BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def do_GET(self):
        body = f"<!doctype html><title>SERVER {self.path}</title>ok".encode()
        self.send_response(200); self.send_header("Content-Type", "text/html"); self.send_header("Content-Length", str(len(body))); self.end_headers(); self.wfile.write(body)
srv = ThreadingHTTPServer(("127.0.0.1", 0), H); PORT = srv.server_address[1]; threading.Thread(target=srv.serve_forever, daemon=True).start()

import browser as B                              # (the web engine must be imported before the application object exists)
import themes, startpage, themesui
from PyQt6.QtCore import QUrl
from PyQt6.QtWidgets import QApplication
app = QApplication(sys.argv)
def pump(sec):
    t = time.time()
    while time.time() - t < sec: app.processEvents(); time.sleep(0.01)
def wait(cond, sec=10):
    t = time.time()
    while not cond() and time.time() - t < sec: app.processEvents(); time.sleep(0.01)
    return cond()

prefs = _C.QSettings("SimpleBrowser", "SimpleBrowser")
bundled, user = os.path.join(HERE, "themes"), os.path.join(tmp, "user_themes")
m = themes.ThemeManager([bundled], [user], os.path.join(tmp, "cache"), prefs)
m.apply = lambda app=None: None            # this helper only tests loading; it must never restyle the application

# ---------------- 1. the built-in themes
names = [t.name for t in m.ordered()]
check("8 themes load (system look + 2 plain + 5 anime-style)", len(names) == 8 and "Crimson Eclipse" in names and "Neon Tokyo" in names, ", ".join(names))
check("built-in themes have no problems", m.problems == [], str(m.problems[:2]))
art = [t for t in m.themes.values() if t.wallpaper]
check("5 themes have wallpaper, logo and all 8 icons", len(art) == 5 and all(t.logo and set(t.icons) == set(themes.ICON_KEYS) for t in art))
check("every colour of every theme is complete and valid", all(set(t.colors) == set(themes.COLOR_KEYS) and all(themes.QColor.isValidColorName(v) for v in t.colors.values()) for t in m.themes.values()))
check("SVG icons turn into real icons", all(not themes.icon_from_file(p).isNull() for t in art for p in t.icons.values()))

# ---------------- 2. dropping in themes
os.makedirs(user, exist_ok=True)
json.dump({"name": "Tiny", "mode": "light", "colors": {"accent": "#00aa88"}}, open(os.path.join(user, "tiny.json"), "w"))
os.makedirs(os.path.join(user, "folderTheme")); shutil.copy(os.path.join(bundled, "neon-tokyo", "wallpaper.jpg"), os.path.join(user, "folderTheme", "bg.jpg"))
json.dump({"name": "Folder Theme", "colors": {"accent": "#abcdef"}, "wallpaper": "bg.jpg", "start_page": {"title": "Hello <b>"}}, open(os.path.join(user, "folderTheme", "theme.json"), "w"))
with zipfile.ZipFile(os.path.join(user, "zipped.zip"), "w") as z:
    z.writestr("inner/theme.json", json.dumps({"name": "Zipped One", "colors": {"accent": "#ff0000"}}))
open(os.path.join(user, "broken.json"), "w").write("{ this is not json")
json.dump({"name": "Bad Colours", "colors": {"accent": "banana", "nope": "#fff"}, "icons": {"back": "../../../etc/passwd", "zzz": "x.svg"}, "wallpaper": "../../secret.jpg"}, open(os.path.join(user, "bad.json"), "w"))
with zipfile.ZipFile(os.path.join(user, "evil.zip"), "w") as z:
    z.writestr("../escaped.txt", "x"); z.writestr("theme.json", "{}")
json.dump({"name": "My Crimson", "colors": {"accent": "#123456"}}, open(os.path.join(user, "crimson-eclipse.json"), "w"))
m.reload()
check("a dropped .json file appears", "tiny" in m.themes and m.themes["tiny"].colors["accent"] == "#00aa88")
check("a dropped folder appears with its wallpaper", "foldertheme" in m.themes and m.themes["foldertheme"].wallpaper.endswith("bg.jpg"))
check("a dropped .zip appears", "zipped" in m.themes and m.themes["zipped"].name == "Zipped One")
check("colours the theme leaves out come from its light/dark base", m.themes["tiny"].colors["window"] == themes.BASE["light"]["window"])
check("your theme with the same name overrides a built-in one", m.themes["crimson-eclipse"].colors["accent"] == "#123456" and not m.themes["crimson-eclipse"].builtin)
check("a broken file is reported, not fatal", any("broken.json" in p for p in m.problems))
bad = m.themes.get("bad")
check("bad colours / unknown names are ignored and reported", bad is not None and bad.colors["accent"] == themes.BASE["dark"]["accent"] and any("banana" in p for p in m.problems))
check("files outside the theme folder cannot be used (../ tricks)", bad is not None and not bad.wallpaper and not bad.icons)
check("a zip that tries to write outside its folder is refused", not os.path.exists(os.path.join(tmp, "escaped.txt")) and not os.path.exists(os.path.join(user, "escaped.txt")) and any("evil" in p for p in m.problems))
os.remove(os.path.join(user, "crimson-eclipse.json")); m.reload()
check("removing the override brings back the built-in theme", m.themes["crimson-eclipse"].builtin)

# ---------------- 3. styling
t = m.themes["crimson-eclipse"]; qss = themes.build_qss(t)
check("style sheet uses the theme's colours", t.colors["accent"] in qss and "@" not in qss, "unreplaced @ tokens" if "@" in qss else "")
os.makedirs(os.path.join(user, "styled")); open(os.path.join(user, "styled", "style.qss"), "w").write("QPushButton { border-radius: 99px; background: @accent; }")
json.dump({"name": "Styled", "colors": {"accent": "#778899"}, "qss": "style.qss"}, open(os.path.join(user, "styled", "theme.json"), "w")); m.reload()
check("your own style sheet is added, with @colours filled in", "border-radius: 99px; background: #778899;" in themes.build_qss(m.themes["styled"]))
check("palette follows the theme", themes.make_palette(t).color(themes.QPalette.ColorRole.Highlight).name() == t.colors["accent"])
uri = m.wallpaper_uri(t)
check("wallpaper becomes one self-contained picture for the start screen", uri.startswith("data:image/jpeg;base64,") and 50_000 < len(uri) < 2_500_000, f"{len(uri)//1024} KB")

# ---------------- 4. start screen html
sites = [{"t": "<script>alert(1)</script>", "u": "http://x.test/?a=1&b=\"2\""}, {"t": "Normal", "u": "https://ok.test"}]
htm = startpage.render(m.themes["foldertheme"], uri, "My <Engine>", "https://s.test/?q=", "&x=1", sites)
check("start screen escapes site names and settings", "<script>alert(1)</script>" not in htm and "Hello &lt;b&gt;" in htm and "My &lt;Engine&gt;" in htm)

# ---------------- 5. making / sharing / deleting your own
wall = os.path.join(tmp, "mine.png"); from PyQt6.QtGui import QImage, QColor; im = QImage(300, 200, QImage.Format.Format_RGB32); im.fill(QColor("#336699")); im.save(wall)
tid = m.save_theme({"name": "Made Here", "mode": "dark", "colors": {"accent": "#ff8800"}}, wall)
check("a theme made with the maker is saved and loads", tid in m.themes and m.themes[tid].wallpaper.endswith("wallpaper.jpg") and not m.themes[tid].builtin)
zp = os.path.join(tmp, "share.zip"); m.export_theme(tid, zp)
with zipfile.ZipFile(zp) as z: check("export makes a zip you can send to a friend", "theme.json" in z.namelist() and "wallpaper.jpg" in z.namelist())
m.export_theme("tiny", os.path.join(tmp, "tiny_export.zip"))
with zipfile.ZipFile(os.path.join(tmp, "tiny_export.zip")) as z: check("a single-file theme exports only itself", z.namelist() == ["theme.json"])
check("a built-in theme cannot be deleted", m.delete_theme("neon-tokyo") is False and os.path.isdir(os.path.join(bundled, "neon-tokyo")))
check("your own theme can be deleted (folder, file, zip)", m.delete_theme(tid) and m.delete_theme("tiny") and m.delete_theme("zipped") and tid not in m.themes and not os.path.exists(os.path.join(user, "tiny.json")) and not os.path.exists(os.path.join(user, "zipped.zip")))

# ---------------- 6. watching the folder: drop a file while the browser runs
seen = []; m.listChanged.connect(lambda: seen.append(1))
json.dump({"name": "Dropped Live", "colors": {"accent": "#c0ffee"}}, open(os.path.join(user, "live.json"), "w"))
check("a theme dropped into the folder appears by itself", wait(lambda: "live" in m.themes, 6) and seen)

m.watcher.directoryChanged.disconnect(); m._reload_timer.stop()      # this helper manager must not keep re-applying its own theme
# ---------------- 7. in the browser, with real Chromium
os.environ["QTWEBENGINE_CHROMIUM_FLAGS"] = os.environ.get("QTWEBENGINE_CHROMIUM_FLAGS", "")
import browser as B
w = B.Browser(); w.show(); pump(1.5)
B.set_engine(f"http://127.0.0.1:{PORT}/search?q=", "", f"http://127.0.0.1:{PORT}/"); w.engine_name = "Local Test Engine"
w.themes.select("neon-tokyo"); pump(0.3)
check("selecting a theme restyles the whole window", w.themes.current_id == "neon-tokyo" and "#ff2e88" in app.styleSheet().lower())
check("tab close buttons are drawn in the theme's colours", "neon-tokyo-close.svg" in app.styleSheet() and os.path.isfile(os.path.join(tmp, "SimpleBrowser", "theme_cache", "assets", "neon-tokyo-close.svg")))
check("toolbar buttons get the theme's icons", all(not w.icon_actions[k].icon().isNull() for k in ("back", "forward", "reload", "home", "star", "downloads", "new_tab")))
w.themes.select("system"); pump(0.2)
check("'Classic (system look)' takes the styling and icons off again", app.styleSheet() == "" and w.icon_actions["back"].icon().isNull(), f"sheet={app.styleSheet()[:50]!r} icon_null={w.icon_actions['back'].icon().isNull()}")
w.themes.select("crimson-eclipse"); pump(0.3)

w.add_tab(w.new_tab_url()); v = w.current_view()
wait(lambda: v.title() == "New Tab", 15); pump(0.6)
js = lambda code: (lambda out: (v.page().runJavaScript(code, out.append), wait(lambda: out, 5), out[0] if out else None)[-1])([])
check("new tabs open the themed start screen", v.title() == "New Tab" and w.is_start_page(v.url()))
check("   ...which shows the wallpaper", "data:image/jpeg" in str(js("getComputedStyle(document.body).backgroundImage")))
check("   ...the theme's accent colour", str(js("getComputedStyle(document.documentElement).getPropertyValue('--accent')")).strip().lower() == "#d4213d")
check("   ...a working clock", __import__("re").fullmatch(r"\d\d:\d\d", str(js("document.getElementById('clock').textContent"))) is not None)
check("the address bar stays empty on the start screen", w.url_bar.text() == "")
n = len(w.bookmarks.data); w.toggle_bookmark(); check("the start screen can't be bookmarked by accident", len(w.bookmarks.data) == n)
js("document.getElementById('q').value='hello world'; document.getElementById('f').dispatchEvent(new Event('submit',{cancelable:true}))")
check("searching on the start screen uses your search engine", wait(lambda: v.title().startswith("SERVER /search?q=hello%20world"), 8), v.title())
v.setUrl(w.new_tab_url()); wait(lambda: v.title() == "New Tab", 10); pump(0.5)
js(f"document.getElementById('q').value='http://127.0.0.1:{PORT}/typed'; document.getElementById('f').dispatchEvent(new Event('submit',{{cancelable:true}}))")
check("typing an address on the start screen goes to it", wait(lambda: v.title() == "SERVER /typed", 8), f"title={v.title()!r} url={v.url().toString()[:60]}")
v.setUrl(w.new_tab_url()); wait(lambda: v.title() == "New Tab", 10)
w.themes.select("kitsune-moon"); pump(0.5); wait(lambda: v.title() == "New Tab", 10); pump(0.8)
check("switching theme redraws an open start screen", str(js("getComputedStyle(document.documentElement).getPropertyValue('--accent')")).strip().lower() == "#f2b84b")
w.prefs.setValue("start_page", False); check("start screen can be turned off (new tabs open the search home)", w.new_tab_url().toString().startswith(f"http://127.0.0.1:{PORT}")); w.prefs.setValue("start_page", True)

DK = getattr(B.QWebEngineSettings.WebAttribute, "ForceDarkMode", None)
if DK is not None:
    w.prefs.setValue("dark_web_mode", "on"); w.on_theme_changed(); on = v.page().settings().testAttribute(DK)
    w.prefs.setValue("dark_web_mode", "off"); w.on_theme_changed(); off = v.page().settings().testAttribute(DK)
    w.prefs.setValue("dark_web_mode", "theme"); w.themes.select("midnight-dark"); pump(0.3); follow_on = v.page().settings().testAttribute(DK)
    w.themes.select("sakura-dawn"); pump(0.3); follow_off = v.page().settings().testAttribute(DK)
    check("dark web pages: always / never / follow the theme", on and not off and follow_on and not follow_off)
else: check("dark web pages (this Qt has no ForceDarkMode)", True)

menu_names = [a.text() for a in w.theme_menu.actions() if a.isCheckable() and a.actionGroup()]
check("Themes menu lists every theme and marks the current one", len(menu_names) >= 8 and sum(a.isChecked() for a in w.theme_menu.actions() if a.actionGroup() and a.actionGroup().parent() is w.theme_menu) == 1)
# the theme maker
ed = themesui.ThemeEditor(w.themes, w); ed.name.setText("Editor Made"); ed.colors["accent"] = "#00ff99"; ed._paint_buttons(); ed.preview()
check("theme maker previews colours live", "#00ff99" in app.styleSheet().lower())
ed.reject(); check("cancelling the maker restores the theme", w.themes.current_id == "sakura-dawn" and "#00ff99" not in app.styleSheet().lower())
ed = themesui.ThemeEditor(w.themes, w); ed.name.setText("Editor Made"); ed.colors["accent"] = "#00ff99"; ed.save()
check("saving the maker creates and selects your theme", w.themes.current_id == "editor-made" and not w.themes.current().builtin and w.themes.current().colors["accent"] == "#00ff99")
check("accent text colour is chosen to stay readable", w.themes.current().colors["accent_text"] in ("#111111", "#ffffff"))
w.themes.select("crimson-eclipse"); pump(0.3)
shot = w.grab(); shot.save("/tmp/theme_crimson.png")
w.themes.select("sakura-dawn"); pump(0.3); w.grab().save("/tmp/theme_sakura.png")
print(); print(f"{sum(res)}/{len(res)} passed"); print("THEMES PASSED" if all(res) else "THEMES FAILED"); sys.stdout.flush(); os._exit(0 if all(res) else 1)
