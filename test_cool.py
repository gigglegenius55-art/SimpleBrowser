"""Cooling in the REAL browser with SIMULATED temperatures. Windows' power settings are replaced by a fake, so this test can
never change your real power plan. Checks what the browser really does at each level and that everything is put back."""
import json, os, sys, tempfile, time
tmp = tempfile.mkdtemp(); os.environ["APPDATA"] = tmp
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import PyQt6.QtCore as _C
class _TempSettings(_C.QSettings):
    def __init__(self, *a):
        if len(a) == 2 and all(isinstance(x, str) for x in a): super().__init__(os.path.join(tmp, "test-settings.ini"), _C.QSettings.Format.IniFormat)
        else: super().__init__(*a)
_C.QSettings = _TempSettings
import browser as B
import cooldata as CD, fastdl
from PyQt6.QtCore import QUrl
from PyQt6.QtWebEngineCore import QWebEnginePage, QWebEngineSettings
from PyQt6.QtWidgets import QApplication, QMessageBox
app = QApplication(sys.argv)
QMessageBox.question = staticmethod(lambda *a, **k: QMessageBox.StandardButton.Yes)
w = B.Browser(); w.show(); m = w.cooling
m.set_monitoring(False)                                   # no real sensor thread in this test
m.sample.disconnect(m.on_sample)                          # ...and a late real reading can never disturb the simulation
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
    out = []; view.page().runJavaScript(code, out.append); wait(lambda: out, 5); return out[0] if out else "<none>"

# ------------------------------------------------ a fake Windows power system (the real one is never touched)
state = {"SYSCOOLPOL": [0, 0], "PROCTHROTTLEMAX": [100, 100]}; calls = []; refuse = {"on": False}
def runner(argv, timeout=15):
    calls.append(list(argv))
    if argv[0] == "powercfg":
        if argv[1] == "/query": a, d = state[argv[-1]]; return 0, f"Current AC Power Setting Index: 0x{a:08x}\nCurrent DC Power Setting Index: 0x{d:08x}"
        if refuse["on"] and argv[1].startswith("/set"): return 1, "Access is denied."
        if argv[1] == "/setacvalueindex": state[argv[-2]][0] = int(argv[-1])
        if argv[1] == "/setdcvalueindex": state[argv[-2]][1] = int(argv[-1])
        return 0, ""
    return 0, "ok"
m.windows, m.run = True, runner
hot = lambda t, **k: dict({"hot": t, "cpu_temp": t, "gpu_temp": None, "load": 50.0, "fans": [], "gpu_fan_pct": None, "ac": True, "battery": 90, "vendor": "LENOVO", "model": "x"}, **k)
def feed(t, n=2, **k):
    for _ in range(n): m.feed(hot(t, **k))
def saved_file(): return os.path.exists(m.saved_file)
fastdl.set_limit(0)
bg1 = w.add_tab(QUrl("data:text/html,<title>bg1</title>one")); bg2 = w.add_tab(QUrl("data:text/html,<title>bg2</title>two")); pump(1.0)
cur = w.add_tab(QUrl("data:text/html,<title>cur</title><div style='animation:a 1s infinite'>x</div>")); pump(1.0)
w.toggle_sleep(False); pump(0.3)                          # normal tab sleeping OFF, so only cooling can put tabs to sleep

# ------------------------------------------------------------------- Level 0 -> 1
check("starts at Normal: nothing visible, nothing changed", m.level == 0 and not w.cool_act.isVisible() and not state["SYSCOOLPOL"][0] and not saved_file())
feed(80, 1); check("one hot reading is not enough", m.level == 0)
feed(80, 1)
check("(before Level 1 the background tabs are awake - so the next check proves cooling did it)", bg1.page().lifecycleState() == QWebEnginePage.LifecycleState.Active)
check("LEVEL 1: toolbar thermometer appears; background tabs are put to sleep", m.level == 1 and w.cool_act.isVisible() and bg1.page().lifecycleState() == QWebEnginePage.LifecycleState.Frozen and bg2.page().lifecycleState() == QWebEnginePage.LifecycleState.Frozen)
check("   ...the tab you are looking at stays awake; nothing heavier happened yet", cur.page().lifecycleState() == QWebEnginePage.LifecycleState.Active and fastdl.get_limit() == 0 and state["SYSCOOLPOL"] == [0, 0] and not w.cool_anim)
check("   ...status bar and tooltip say what is happening", "running hot" in w.statusBar().currentMessage() and "Level 1" in w.cool_act.toolTip() and "80" in w.cool_act.toolTip(), w.cool_act.toolTip())
# a tab in a call is never frozen
call = w.add_tab(QUrl("data:text/html,<title>call</title>c")); pump(0.8); call.voice_status["open"] = 1; w.setFocus(); w.tabs.setCurrentWidget(cur); pump(0.3)
w.freeze(call); check("a tab with an active microphone call is never frozen (it would drop the call)", call.page().lifecycleState() == QWebEnginePage.LifecycleState.Active)
call.voice_status["open"] = 0

# ------------------------------------------------------------------- Level 2
m.set_pref("hook/2", f'"{sys.executable}" --fan {{level}} --temp {{temp}}'); calls.clear()
feed(88, 1, fans=[("CPU fan", 2000)]); feed(88, 1, fans=[("CPU fan", 2000)])
check("LEVEL 2: Windows asked for Active cooling, original value saved to disk first, change confirmed", m.level == 2 and state["SYSCOOLPOL"] == [1, 1] and saved_file() and json.load(open(m.saved_file)) == {"syscoolpol": [0, 0]} and any("confirmed applied" in l for l in m.log), str(state))
check("   ...downloads slowed to 3 MB/s", fastdl.get_limit() == 3_000_000)
check("   ...page animations paused in the current tab", w.cool_anim and wait(lambda: js(cur, "document.getElementById('__sb_cool_css') !== null") is True, 5))
check("   ...text-to-speech is held back with a clear message", w.voice.cooling_pause is True)
msgs = []; w.voice.state.connect(msgs.append); w.voice.speak("hello", {"engine": "sapi", "voice": "x", "lang": "en-US", "speed": 1.0, "pitch": 0})
check("   ...and a speak request explains why nothing happens", any("too hot" in x for x in msgs), str(msgs))
check("   ...your fan command was run with the level and temperature filled in", wait(lambda: any(c[-4:] == ["--fan", "2", "--temp", "88"] for c in calls), 5), str([c for c in calls if c[0] != "powercfg"]))
check("   ...a new page loaded now gets the animation pause too", (lambda v: (pump(1.0), js(v, "document.getElementById('__sb_cool_css') !== null")))(w.add_tab(QUrl("data:text/html,<title>n</title>new")))[1] is True)
# honest fan verification: rpm rose -> says so
for _ in range(4): m.feed(hot(88, fans=[("CPU fan", 3400)]))
check("fan command verification: reported RPM rose -> the log says it appears to work", any("rose from 2000 to 3400" in l for l in m.log), str([l for l in m.log if "Fan speed" in l]))

# ------------------------------------------------------------------- Level 3 (manual MAX COOLING) with the CPU cap off, then on
m.set_manual(3)
check("MAX COOLING: Level 3; GPU canvas / WebGL turned off for new pages; downloads 1 MB/s", m.level == 3 and fastdl.get_limit() == 1_000_000 and w.profile.settings().testAttribute(QWebEngineSettings.WebAttribute.WebGLEnabled) is False)
check("   ...the CPU speed cap is NOT applied unless you allowed it", state["PROCTHROTTLEMAX"] == [100, 100])
m.set_pref("allow_cap", True); m.apply_power(3)
check("   ...with the cap allowed: 80% maximum processor state (confirmed)", state["PROCTHROTTLEMAX"] == [80, 80] and json.load(open(m.saved_file))["procmax"] == [100, 100])
check("manual level survives automatic readings that are cooler", (feed(60, 10), m.level)[1] == 3)
m.set_manual(None)
# ------------------------------------------------------------------- back to normal: everything restored
feed(60, 40)
check("cooled down: Level 0 again, one step at a time", m.level == 0 and not w.cool_act.isVisible())
check("EVERYTHING IS PUT BACK: power settings, saved-file, download limit, WebGL, speech, animations", state == {"SYSCOOLPOL": [0, 0], "PROCTHROTTLEMAX": [100, 100]} and not saved_file() and fastdl.get_limit() == 0 and w.profile.settings().testAttribute(QWebEngineSettings.WebAttribute.WebGLEnabled) is True and w.voice.cooling_pause is False and not w.cool_anim)
check("   ...and the animation pause is removed from the page", wait(lambda: js(cur, "document.getElementById('__sb_cool_css') === null") is True, 5))
check("   ...the 'back to normal' fan command is not run (none configured), the log tells the whole story", any("-> 0" in l for l in m.log) and any("-> 3" in l for l in m.log))
m.set_pref("allow_cap", False)

# ------------------------------------------------------------------- Windows refuses -> honest, and nothing is left changed
refuse["on"] = True; feed(90, 2)
check("when Windows refuses the change: the log says NOT applied, nothing is left modified, no leftover file", any("NOT applied" in l for l in m.log) and state["SYSCOOLPOL"] == [0, 0] and not saved_file(), str([l for l in m.log if "Windows" in l][-1:]))
refuse["on"] = False; feed(60, 40)

# ------------------------------------------------------------------- crash recovery
state["SYSCOOLPOL"] = [1, 1]; json.dump({"syscoolpol": [0, 1]}, open(m.saved_file, "w")); m.recover()
check("after a crash while hot: the next start restores the user's original value (AC 0, DC 1)", state["SYSCOOLPOL"] == [0, 1] and not saved_file() and any("unexpected stop" in l for l in m.log))
state["SYSCOOLPOL"] = [0, 0]

# ------------------------------------------------------------------- no fan data: honest
m.set_pref("hook/3", f'"{sys.executable}" --max'); m.set_manual(3); pump(0.6); [m.feed(hot(70)) for _ in range(5)]
check("no fan reading on this PC: the log says it cannot confirm the effect (it does not pretend)", any("does not report a fan speed" in l for l in m.log))
m.set_manual(None); feed(60, 40)

# ------------------------------------------------------------------- automatic switched off; page; menu
m.set_auto(False); feed(99, 3)
check("automatic cooling OFF: even 99 C changes nothing (manual only)", m.level == 0)
m.set_auto(True)
m.seen_temp = m.seen_fan = False                          # pretend this PC reports nothing
w.show_cooling(); pg = w.pages["cooling"]; pump(0.3)
check("Cooling page: shows the level, what the PC reports, honest capability list", "Level 0" in pg.level_lbl.text() and "NOT reported" in pg.caps.text() and "Fan speed" in pg.caps.text())
pg.btn_max.setChecked(True); pump(0.2)
check("   ...MAX COOLING button works and the menu item follows", m.level == 3 and w.cool_max_act.isChecked())
pg.btn_max.setChecked(False); feed(60, 40)
pg.t[0].setValue(60); pg.save_thresholds(); check("   ...thresholds can be changed and are kept in order", m.controller.cfg["t1"] == 60 and m.controller.cfg["t2"] > 60)
pg.hooks[1].setText("fan.exe --on"); pg.save_hook(1); check("   ...a fan command can be saved (after a confirmation)", m.hook(1) == "fan.exe --on")
check("temperature monitoring switch persists", (m.set_monitoring(False), not m.monitoring and not w.prefs.value("cooling/monitor", True, type=bool))[1])
print(); print(f"{sum(results)}/{len(results)} passed"); print("COOL PASSED" if all(results) else "COOL FAILED")
fastdl.set_limit(0); sys.stdout.flush(); os._exit(0 if all(results) else 1)
