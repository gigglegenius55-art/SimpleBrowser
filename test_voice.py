"""Voice in the REAL engine, with Chromium's fake microphone: permission flow, the voice chain really carries audio,
instant mute, microphone switch, speech injected into a call, per-site settings, text-to-speech queue (fake Piper),
export, model download (local server), the Voice page."""
import hashlib, http.server, json, math, os, sys, tempfile, threading, time
tmp = tempfile.mkdtemp(); os.environ["APPDATA"] = tmp
os.environ["QTWEBENGINE_CHROMIUM_FLAGS"] = "--use-fake-device-for-media-stream --use-fake-ui-for-media-stream"
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import PyQt6.QtCore as _C
class _TempSettings(_C.QSettings):
    def __init__(self, *a):
        if len(a) == 2 and all(isinstance(x, str) for x in a): super().__init__(os.path.join(tmp, "test-settings.ini"), _C.QSettings.Format.IniFormat)
        else: super().__init__(*a)
_C.QSettings = _TempSettings
import browser as B
import voicedata as VD, voicejs as VJ
from PyQt6.QtCore import QUrl
from PyQt6.QtWidgets import QApplication, QMessageBox
app = QApplication(sys.argv)
QMessageBox.question = staticmethod(lambda *a, **k: QMessageBox.StandardButton.Yes)
w = B.Browser(); w.show(); V = w.voice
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
def api(view, expr):
    out = []; V.call_api(view, expr, out.append); wait(lambda: out, 5); return out[0] if out else None
def mic_test(start=True):
    v = w.open_voice_test(); wait(lambda: v.title() == "Microphone test", 8); pump(0.3)
    if start: js(v, "document.getElementById('go').click(); 1")
    return v
def level(v, secs=1.2):
    js(v, "window.__sbLevel = 0; 1"); pump(secs); return js(v, "window.__sbLevel || 0") or 0

# ------------------------------------------------------------------- defaults, toolbar
check("defaults: microphone + camera allowed, not muted, changer off; toolbar mic button exists", V.mic_allowed and V.cam_allowed and not V.muted and not V.default_profile.get("on") and w.mic_act is not None)

# ------------------------------------------------------------------- permission flow
ans = []
V.remember("ok.test", ["mic"], "allow"); V.remember("no.test", ["mic"], "deny")
w.voice_permission("ok.test", ["mic"], ans.append); w.voice_permission("no.test", ["mic"], ans.append)
check("remembered 'allow' grants, remembered 'block' denies - without asking", ans == [True, False], str(ans))
V.set_mic(False); ans.clear(); w.voice_permission("ok.test", ["mic"], ans.append); V.set_mic(True)
check("global microphone switch OFF denies even a remembered 'allow'", ans == [False])
ans.clear(); w.voice_permission("ask.test", ["mic", "cam"], ans.append); pump(0.2)
boxes = w.findChildren(QMessageBox)
check("an unknown site gets a question naming the microphone and camera", boxes and "microphone and camera" in boxes[-1].text() and "ask.test" in boxes[-1].text(), boxes[-1].text() if boxes else "")
next(b for b in boxes[-1].buttons() if b.text() == "Always allow this site").click(); pump(0.2)
check("'Always allow this site' answers yes and is remembered on disk for both", ans == [True] and V.perms.get("ask.test") == {"mic": "allow", "cam": "allow"}, str(V.perms.get("ask.test")))
iw = w.new_incognito(); pump(0.4); ans.clear(); iw.voice_permission("inc.test", ["mic"], ans.append); pump(0.2)
next(b for b in iw.findChildren(QMessageBox)[-1].buttons() if b.text() == "Always allow this site").click(); pump(0.2)
check("incognito: 'always' is kept only inside that window, never saved", ans == [True] and "inc.test" in iw.window_perms and "inc.test" not in V.perms)
iw.close(); pump(0.3)

# ------------------------------------------------------------------- the real microphone, changer OFF
v = mic_test()
check("microphone test page gets the (fake) microphone without a prompt, and the bar moves", wait(lambda: v.title() == "mictest: running", 10) and level(v) > 0.001, v.title())
check("page messages are received: one microphone in use, no voice chain", v.voice_status["open"] == 1 and v.voice_status["graph"] is False, str(v.voice_status))
V.set_muted(True); pump(0.4)
check("INSTANT MUTE: the open call goes silent", level(v) < 0.0005)
V.set_muted(False); pump(0.4)
check("   ...and unmute brings it back", level(v) > 0.001)
check("toolbar button follows the mute state", "live" in w.mic_act.toolTip())
V.set_muted(True); check("   (muted tooltip)", "MUTED" in w.mic_act.toolTip()); V.set_muted(False)

# ------------------------------------------------------------------- the voice chain: audio really flows through it
V.set_default({"on": True, "preset": "robot", "custom": {}}); w.voice_scripts_changed(); pump(0.3)
v2 = mic_test()
check("changer ON: the page receives the PROCESSED stream", wait(lambda: "Destination" in (js(v2, "document.getElementById('info').textContent") or ""), 10), js(v2, "document.getElementById('info').textContent"))
check("   ...and audio really flows through the chain (the bar moves)", level(v2, 1.5) > 0.001)
st = api(v2, "a.status()") or {}
check("   ...control interface reports a running chain", st.get("calls") == 1 and st.get("changer") is True and st.get("kind") in ("worklet", "script"), str(st))
check("   ...and the browser saw it open", wait(lambda: v2.voice_status["graph"] is True and v2.voice_status["open"] == 1, 4), str(v2.voice_status))
V.set_muted(True); pump(0.5); check("mute silences the processed stream too", level(v2) < 0.0005)
# speech joins the call although the microphone is muted
wav = os.path.join(tmp, "say.wav"); VD.write_wav(wav, 1, 22050, [int(9000 * math.sin(i / 6.0)) for i in range(22050 * 2)])
V.chunks, V.complete = [wav], True
js(v2, "window.__sbLevel = 0; 1"); V.send_to_view(v2); wait(lambda: v2.voice_status["last"].get("ev") == "speak-done", 12)
check("SPEAK INTO THE CALL: generated speech is heard in the call even while the microphone is muted", (js(v2, "window.__sbLevel || 0") or 0) > 0.01 and v2.voice_status["last"].get("ev") == "speak-done", str(v2.voice_status["last"]))
V.set_muted(False)
V.set_default({"on": False, "preset": "natural", "custom": {}}); w.voice_scripts_changed()

# ------------------------------------------------------------------- microphone switch OFF refuses the request
V.set_mic(False); w.voice_scripts_changed(); v3 = mic_test(); wait(lambda: v3.title().startswith("mictest:"), 8)
check("microphone switch OFF: pages are refused (NotAllowedError)", v3.title() == "mictest: NotAllowedError", v3.title())
V.set_mic(True); w.voice_scripts_changed()

# ------------------------------------------------------------------- per-site settings
d = B.voice.SiteVoiceDialog(w, "www.meet.test"); d.on.setChecked(True); d.preset.setCurrentIndex(d.preset.findData("m2f")); d.device.setText("USB"); d.mic.setCurrentIndex(1); d.save()
site = V.sites.get("meet.test", {})
check("site dialog saves profile + remembered microphone answer", site.get("on") and site["preset"] == "m2f" and site["device"] == "USB" and V.perms["meet.test"]["mic"] == "allow", str(site))
check("   ...the page script for new tabs contains it", '"meet.test"' in V.script("n") and '"device": "USB"' in V.script("n"))
pg = (w.show_voice(), w.pages["voice"])[1]; pg.tabs.setCurrentIndex(2); pg.refresh()
check("Websites tab lists the site", any("meet.test" in pg.site_tbl.item(r, 0).text() for r in range(pg.site_tbl.rowCount())))
pg.site_tbl.selectRow([pg.site_tbl.item(r, 0).text() for r in range(pg.site_tbl.rowCount())].index("meet.test")); pg.remove_site(); pg.forget_perms()
check("   ...removing the voice settings and permissions works", "meet.test" not in V.sites and "meet.test" not in V.perms)
pg.tab_tbl.selectRow(0); pg.check_tab()
check("compatibility checker produces a report for a tab", "Voice changer" in pg.compat.toPlainText() and ("secure" in pg.compat.toPlainText().lower() or "microphone" in pg.compat.toPlainText().lower()), pg.compat.toPlainText()[:120])
pg.tab_tbl.selectRow(0); pg.mute_tab(); muted_now = pg.tab_tbl.rowCount() and w.web_views()[0].page().isAudioMuted(); pg.tab_tbl.selectRow(0); pg.mute_tab()
check("tab sound can be muted and unmuted from the page", muted_now and not w.web_views()[0].page().isAudioMuted())

# ------------------------------------------------------------------- text to speech (fake Piper), long text, stop, export
fake_py = os.path.join(tmp, "fakepiper.py")
open(fake_py, "w").write("""import sys, wave, struct
a = sys.argv[1:]; text = sys.stdin.buffer.read().decode('utf-8'); out = a[a.index('--output_file') + 1]
w = wave.open(out, 'wb'); w.setnchannels(1); w.setsampwidth(2); w.setframerate(22050)
w.writeframes(b''.join(struct.pack('<h', int(8000 * __import__('math').sin(i / 7.0))) for i in range(int(22050 * 0.2)))); w.close()
""")
exe = os.path.join(tmp, "piper.bat" if sys.platform == "win32" else "piper")
if sys.platform == "win32": open(exe, "w").write(f'@"{sys.executable}" "{fake_py}" %*\r\n')
else: open(exe, "w").write(f"#!/bin/sh\nexec {sys.executable} {fake_py} \"$@\"\n"); os.chmod(exe, 0o755)
opts = {"engine": "piper", "exe": exe, "model": "m.onnx", "speed": 1.0, "pitch": 0, "robot": 0, "echo": 0, "clarity": False}
states = []; V.state.connect(states.append)
V.speak("Hello there. " * 120, opts, silent_local=True)
check("long text is synthesised in parts and finishes", wait(lambda: V.complete, 30) and len(V.chunks) >= 4, f"{len(V.chunks)} parts")
out = os.path.join(tmp, "speech.wav"); V.export(out)
check("export joins the parts into one WAV of the right length", VD.wav_seconds(out) > 0.2 * len(V.chunks), VD.wav_seconds(out))
if VD.find_ffmpeg():
    try: V.export(os.path.join(tmp, "speech.mp3")); check("MP3 export (ffmpeg found)", os.path.getsize(os.path.join(tmp, "speech.mp3")) > 1000)
    except RuntimeError as e: check("MP3 export (ffmpeg without MP3 encoder: message shown)", "ffmpeg" in str(e) or "libmp3lame" in str(e))
V.speak("Hello there. " * 200, opts, silent_local=True); pump(0.15); V.stop(); pump(1.0); n_after = len(V.chunks)
check("Stop cancels the job: no more parts arrive afterwards, no crash", wait(lambda: len(V.chunks) == n_after, 3) and not V.complete)
try: V.export(os.path.join(tmp, "x.wav")); refused = False
except RuntimeError: refused = True
check("export is refused when there is no finished speech (clear message)", refused)
V.speak("   ", opts); check("empty text says so instead of failing", any("Type something" in s for s in states))
V.speak("FAIL", dict(opts, exe=os.path.join(tmp, "nonexistent")), silent_local=True); wait(lambda: any("Could not make" in s for s in states), 10)
check("a broken speech engine produces a readable error", any("Could not make" in s for s in states))

# ------------------------------------------------------------------- Voice page: tabs, sliders -> profile
pg = (w.show_voice(), w.pages["voice"])[1]
check("Voice page has the five tabs", pg.tabs.count() == 5 and [pg.tabs.tabText(i) for i in range(5)] == ["Speak", "Microphone and camera", "Websites", "Voice models", "Help"])
pg.tabs.setCurrentIndex(1); pg.refresh(); pg.d_preset.setCurrentIndex(pg.d_preset.findData("m2f")); pump(0.2)
check("choosing 'Male to female' loads its settings into the sliders", V.default_profile["preset"] == "m2f" and pg.sl["pitch"][0].value() in (4, 5) and pg.cb_clarity.isChecked(), str(V.default_profile))
pg.sl["pitch"][0].setValue(7); pump(0.4)
check("moving a slider saves a custom value live", V.default_profile["custom"]["pitch"] == 7 and VD.params_for(V.default_profile)["pitch"] == 7)
pg.cb_on.setChecked(True); check("'Voice changer ON' saves", V.default_profile["on"] is True)
V.set_default({"on": False, "preset": "natural", "custom": {}})

# ------------------------------------------------------------------- model catalog + download (local server, then installed + usable)
files = {"en/en_US/t/medium/en_US-t-medium.onnx": os.urandom(30000), "en/en_US/t/medium/en_US-t-medium.onnx.json": json.dumps({"audio": {"sample_rate": 22050}, "num_speakers": 1}).encode(), "en/en_US/t/medium/MODEL_CARD": b"License: CC0 for tests\n"}
md5 = lambda b: hashlib.md5(b).hexdigest()
cat = {"en_US-t-medium": {"key": "en_US-t-medium", "name": "t", "language": {"code": "en_US", "family": "en", "name_english": "English", "country_english": "US"}, "quality": "medium", "num_speakers": 1,
                          "files": {p: {"size_bytes": len(b), "md5_digest": md5(b)} for p, b in files.items()}}}
class H(http.server.BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def do_GET(self):
        p = self.path.lstrip("/"); body = json.dumps(cat).encode() if p == "voices.json" else files.get(p)
        if body is None: self.send_response(404); self.end_headers(); return
        self.send_response(200); self.send_header("Content-Length", str(len(body))); self.end_headers(); self.wfile.write(body)
srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H); threading.Thread(target=srv.serve_forever, daemon=True).start()
base = f"http://127.0.0.1:{srv.server_address[1]}"; VD.CATALOG_URL = base + "/voices.json"; VD.FILES_BASE = base
os.environ["NO_PROXY"] = "127.0.0.1"
pg.tabs.setCurrentIndex(3); pg.refresh(); pg.get_catalog()
check("voice list downloads and shows", wait(lambda: pg.cat_tbl.rowCount() == 1, 10) and pg.cat_tbl.item(0, 0).text() == "en_US-t-medium", pg.model_status.text())
pg.cat_tbl.selectRow(0); pg.download_selected()
check("selected voice downloads (checksum verified) and is installed", wait(lambda: any(m["key"] == "en_US-t-medium" for m in V.models()), 15), pg.model_status.text())
pg.refresh_models(); pg.inst_tbl.selectRow(0); pg.show_license()
check("its licence (model card) is shown", "License: CC0" in pg.license.toPlainText())
pg.tag("female"); check("a voice can be tagged female (for the Female voices filter)", V.gender_tag("en_US-t-medium") == "female")
pg.tabs.setCurrentIndex(0); pg.engine.setCurrentIndex(1); pg.gender.setCurrentIndex(2); pump(0.2)
check("Speak tab: Neural engine + Female filter lists the tagged voice", pg.voice.count() == 1 and "en_US-t-medium" in pg.voice.itemText(0), pg.voice.itemText(0))
pg.refresh_models(); pg.inst_tbl.selectRow(0); pg.delete_model()
check("a voice can be deleted", not V.models())
print(); print(f"{sum(results)}/{len(results)} passed"); print("VOICE PASSED" if all(results) else "VOICE FAILED")
sys.stdout.flush(); os._exit(0 if all(results) else 1)
