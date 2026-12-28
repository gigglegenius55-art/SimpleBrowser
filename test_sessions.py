"""Anonymous sessions in the REAL engine: timers, warning, extend, expiry, inactivity, reports + destruction check,
temporary downloads, isolation between sessions, the Sessions page."""
import os, sys, tempfile, threading, time
tmp = tempfile.mkdtemp(); os.environ["APPDATA"] = tmp
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import PyQt6.QtCore as _C
class _TempSettings(_C.QSettings):
    def __init__(self, *a):
        if len(a) == 2 and all(isinstance(x, str) for x in a): super().__init__(os.path.join(tmp, "test-settings.ini"), _C.QSettings.Format.IniFormat)
        else: super().__init__(*a)
_C.QSettings = _TempSettings
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
class H(BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def do_GET(self):
        if self.path.startswith("/read"):
            body = b"<!doctype html><title>x</title><script>document.title='C='+document.cookie+'|L='+(localStorage.getItem('x')||'none')</script>"; ck = None
        else:
            body = b"<!doctype html><title>set</title><script>localStorage.setItem('x','secretA')</script>ok"; ck = "sb=1; Path=/"
        self.send_response(200); self.send_header("Content-Type", "text/html")
        if ck: self.send_header("Set-Cookie", ck)
        self.send_header("Content-Length", str(len(body))); self.end_headers(); self.wfile.write(body)
srv = ThreadingHTTPServer(("127.0.0.1", 0), H); threading.Thread(target=srv.serve_forever, daemon=True).start()
SET = f"http://127.0.0.1:{srv.server_address[1]}/set"; READ = SET.replace("/set", "/read")
import browser as B
from PyQt6.QtCore import Qt, QUrl
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication
app = QApplication(sys.argv)
w = B.Browser(); w.show()
S = w.sessions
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
def title_of(win, url):
    v = win.current_view(); v.setUrl(QUrl(url)); wait(lambda: v.url().toString().startswith(url[:22]) and not v.page().isLoading(), 10); pump(0.3)
    wait(lambda: v.title().startswith(("C=", "set")), 5); return v.title()

# ---------------------------------------------------------------- naming, label, no limits by default
check("limits are OFF by default", S.expire_min == 0 and S.idle_min == 0)
a = w.new_incognito(SET); pump(0.4)
check("a session is registered, named, and titled", a in S.wins and a.identity["name"] == "Session 1" and "Session 1" in a.windowTitle())
check("status bar shows the session label ('no time limit')", "Session 1" in a.session_lbl.text() and "no time limit" in a.session_lbl.text(), a.session_lbl.text())
S.tick(); check("without limits it never ends by itself, however long it runs", S.state_of(a, time.time() + 10 ** 7)[0] == "ok")

# ---------------------------------------------------------------- time limit: warning, extend, expiry
S.set_value("expire_min", 30)
S.tick(); check("label now shows the countdown", "left (time limit)" in a.session_lbl.text(), a.session_lbl.text())
t_warn = a.identity["started"] + 30 * 60 - 30
S.tick(now=t_warn)
check("60-second warning: message + red label, once", a.identity["warned"] and "ends in" in a.statusBar().currentMessage() and "c0262d" in a.session_lbl.styleSheet())
S.extend(a)
check("Extend +15 min puts it back to normal", a.identity["extra"] == 900 and S.state_of(a, t_warn)[0] == "ok" and not a.identity["warned"])
check("   ...an extended session survives the original deadline", S.state_of(a, a.identity["started"] + 30 * 60 + 10)[0] == "ok")
S.tick(now=a.identity["started"] + 30 * 60 + 901); pump(0.5)
check("time limit reached: the session ends by itself", a not in S.wins and a not in B.Browser.windows)
rep = S.reports[0]
check("a cleanup report is recorded (reason, off-the-record)", rep["reason"] == "time limit reached" and rep["off_record"] is True and rep["name"] == "Session 1", str(rep))
check("PROFILE DESTRUCTION is verified by the manager (a few seconds later)", wait(lambda: rep["destroyed"] is not None, 16) and rep["destroyed"] is True, str(rep["destroyed"]))
S.set_value("expire_min", 0)

# ---------------------------------------------------------------- inactivity
S.set_value("idle_min", 5)
b = w.new_incognito(SET); pump(0.3)
b.identity["last_active"] -= 200
QTest.keyClick(b, Qt.Key.Key_A); pump(0.2)
check("a key press / click resets the inactivity clock", time.time() - b.identity["last_active"] < 3)
b.identity["last_active"] -= 400; S.tick(); pump(0.5)
check("5 minutes without activity: the session ends by itself", b not in S.wins and S.reports[0]["reason"] == "inactivity reached", S.reports[0]["reason"])
S.set_value("idle_min", 0)

# ---------------------------------------------------------------- isolation between two sessions
c, d = w.new_incognito(None), w.new_incognito(None)
title_of(c, SET); tc = title_of(c, READ); td = title_of(d, READ)
check("two sessions are fully isolated (cookies + localStorage not shared)", tc == "C=sb=1|L=secretA" and td == "C=|L=none", f"{tc!r} vs {td!r}")
check("sessions get different numbers", c.identity["name"] != d.identity["name"])
n = S.end_all(); pump(0.6)
check("End ALL ends every session and reports each one", n == 2 and not S.wins and [r["reason"] for r in S.reports[:2]] == ["ended by you"] * 2)

# ---------------------------------------------------------------- manual close + temporary downloads
S.set_value("temp_downloads", True)
e = w.new_incognito(SET); pump(0.3)
folder = e.download_dir(); open(os.path.join(folder, "secret.bin"), "wb").write(os.urandom(3000))
check("temporary downloads go to a private temp folder", os.path.isdir(folder) and "sb_session_" in folder and e.download_dir() == folder)
e.close(); pump(0.6)
check("closing the window by hand also erases the folder and reports it", not os.path.exists(folder) and S.reports[0]["files_erased"] == 1 and S.reports[0]["files_left"] == 0 and S.reports[0]["reason"] == "closed by you", str(S.reports[0]))
S.set_value("temp_downloads", False)
f = w.new_incognito(SET)
check("with the option off, sessions use your normal download folder", f.download_dir() == w.download_dir() and "sb_session_" not in f.download_dir())
f.close(); pump(0.4)

# ---------------------------------------------------------------- Sessions page
g = w.new_incognito(SET); pump(0.3)
w.show_sessions(); pg = w.pages["sessions"]; pump(0.3)
check("Sessions page lists the open session and the finished reports", pg.lst.count() == 1 and "Session" in pg.lst.item(0).text() and pg.rep.count() >= 1)
pg.sp_idle.setValue(7); pump(0.1)
check("changing a setting on the page changes the live policy", S.idle_min == 7); pg.sp_idle.setValue(0)
pg.lst.setCurrentRow(0); pg.end_one(); pump(0.8)
check("'End selected' ends it and the list updates", not S.wins and pg.lst.count() == 0)
h = w.new_incognito(SET); pump(0.3); w.emergency_wipe(confirm=False); pump(0.8)
check("Emergency wipe ends sessions through the manager (with a report)", not S.wins and S.reports[0]["reason"] == "emergency wipe")
w.extend_session(); w.end_this_session()
check("timer commands on a normal window are harmless", w.statusBar().currentMessage() != "")
check("'clear cookies on exit' setting persists", (S.set_value("clear_on_exit", True), w.prefs.value("sessions/clear_on_exit", False, type=bool))[1])

print(); print(f"{sum(results)}/{len(results)} passed"); print("SESSIONS PASSED" if all(results) else "SESSIONS FAILED")
sys.stdout.flush(); os._exit(0 if all(results) else 1)
