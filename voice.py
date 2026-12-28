"""Voice features for Simple Browser (the Qt side).

  * a voice changer for web calls: the website gets a processed microphone stream (see voicejs.py)
  * microphone / camera permission control, instant mute, per-site profiles, microphone routing
  * text-to-speech: Windows voices (offline) or Piper neural voices, long text, play / pause / stop / volume, WAV / MP3 export,
    and "speak into the call" (the generated speech joins the call through the same virtual microphone)
  * voice models: search / download (checksum verified) / licence for Piper voices
The voice changer is a sound effect (pitch, brightness, robot, echo), NOT AI voice conversion and never copies a real person.
"""
import base64
import json
import os
import secrets
import shutil
import tempfile
import threading

from PyQt6.QtCore import QObject, Qt, QTimer, QUrl, pyqtSignal
from PyQt6.QtGui import QDesktopServices
from PyQt6.QtMultimedia import QAudioOutput, QMediaDevices, QMediaPlayer
from PyQt6.QtWidgets import (QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFileDialog, QHBoxLayout, QLabel, QLineEdit,
                             QMessageBox, QPlainTextEdit, QPushButton, QSlider, QTabWidget, QTextBrowser, QTextEdit,
                             QVBoxLayout, QWidget)

import camerajs
import trackdata
import voicedata as vd
import voicejs
from inspector import ROLE, buttons, fill, make_table, selected_keys


def _json(prefs, key, default):
    try:
        v = json.loads(str(prefs.value(key, "")) or "null")
        return v if isinstance(v, type(default)) else default
    except ValueError:
        return default


class VoiceManager(QObject):
    voices_ready = pyqtSignal(list)
    chunk_ready = pyqtSignal(int, str)
    synth_done = pyqtSignal(int, bool, str)
    state = pyqtSignal(str)                    # "idle|text", "synthesizing|text", "playing|text", "paused|text"
    changed = pyqtSignal()                     # a voice setting changed
    activity = pyqtSignal()                    # a page opened / closed the microphone
    catalog_ready = pyqtSignal(list, str)
    download_progress = pyqtSignal(str, int, int)
    download_done = pyqtSignal(bool, str)

    def __init__(self, prefs, data_dir):
        super().__init__()
        self.prefs = prefs
        self.dir = os.path.join(data_dir, "voices")
        self.models_dir = os.path.join(self.dir, "models")
        os.makedirs(self.models_dir, exist_ok=True)
        self.tmp = tempfile.mkdtemp(prefix="sb_voice_")
        self.proxy = None                      # the browser's ProxyConfig (set by the browser)
        self.muted = False
        self.sapi, self.catalog = [], []
        self.job, self.chunks, self.queue = 0, [], []
        self.complete, self.paused, self._busy, self.synth_finished = False, False, False, True
        self.silent_local, self.send_after = False, None
        self.player = QMediaPlayer(self)
        self.aout = QAudioOutput(self)
        self.player.setAudioOutput(self.aout)
        self.player.mediaStatusChanged.connect(self._media_status)
        self.chunk_ready.connect(self._on_chunk)
        self.synth_done.connect(self._on_done)

    # ------------------------------------------------------------------------------ settings
    @property
    def mic_allowed(self):
        return self.prefs.value("voice/mic", True, type=bool)

    @property
    def cam_allowed(self):
        return self.prefs.value("voice/cam", True, type=bool)

    @property
    def default_profile(self):
        return _json(self.prefs, "voice/default", {})

    @property
    def sites(self):
        return _json(self.prefs, "voice/sites", {})

    @property
    def perms(self):
        return _json(self.prefs, "voice/perms", {})

    def set_mic(self, on):
        self.prefs.setValue("voice/mic", bool(on))
        self.changed.emit()

    def set_cam(self, on):
        self.prefs.setValue("voice/cam", bool(on))
        self.changed.emit()

    def set_muted(self, on):
        self.muted = bool(on)
        self.changed.emit()

    def set_default(self, profile):
        self.prefs.setValue("voice/default", json.dumps(profile))
        self.changed.emit()

    def set_site(self, host, profile):
        s = self.sites
        s[vd.anondata.site_key(host)] = profile
        self.prefs.setValue("voice/sites", json.dumps(s))
        self.changed.emit()

    def remove_site(self, host):
        s = self.sites
        s.pop(vd.anondata.site_key(host), None)
        self.prefs.setValue("voice/sites", json.dumps(s))
        self.changed.emit()

    @property
    def camera_config(self):
        return camerajs.clean_camera_config(_json(self.prefs, "voice/camera", {}))

    def set_camera(self, cfg):
        clean = camerajs.clean_camera_config(cfg)
        self.prefs.setValue("voice/camera", json.dumps(clean))
        self.changed.emit()

    def new_nonce(self):
        return secrets.token_hex(8)

    def script(self, nonce):
        cfg = vd.js_config(nonce, self.mic_allowed, self.cam_allowed, self.muted, self.default_profile, self.sites)
        return voicejs.build_script(cfg) + "\n" + camerajs.build_camera_script(self.camera_config, nonce=nonce)

    # -------------------------------------------------------------------------- permissions
    def _merged(self, window_perms):
        perms = {h: dict(v) for h, v in self.perms.items()}
        for h, v in (window_perms or {}).items():
            perms.setdefault(h, {}).update(v)
        return perms

    def decide(self, host, kind, window_perms=None):
        if host == voicejs.TEST_HOST:                                  # the built-in microphone test page
            return "allow" if (self.mic_allowed if kind == "mic" else self.cam_allowed) else "deny"
        return vd.decide_media(self._merged(window_perms), host, kind, self.mic_allowed, self.cam_allowed)

    def remember(self, host, kinds, decision, window_perms=None):
        """Remember an 'always' answer: on disk for normal windows, only for the window itself in incognito."""
        if window_perms is not None:
            for k in kinds:
                window_perms.setdefault(vd.anondata.site_key(host), {})[k] = decision
            return
        perms = self.perms
        for k in kinds:
            perms = vd.remember(perms, host, k, decision)
        self.prefs.setValue("voice/perms", json.dumps(perms))
        self.changed.emit()

    def forget(self, host, kind=None):
        self.prefs.setValue("voice/perms", json.dumps(vd.forget(self.perms, host, kind)))
        self.changed.emit()

    # --------------------------------------------------------------------- page messages
    def handle_message(self, view, message):
        prefix = "SBVOICE:" + getattr(view, "voice_key", "-") + ":"
        if not message.startswith(prefix):
            return False
        try:
            ev = json.loads(message[len(prefix):])
        except ValueError:
            return True
        st = view.voice_status
        if ev.get("ev") == "mic-open":
            st["gum"] += 1
            st["open"] += 1
            st["graph"] = bool(ev.get("graph"))
            st["kind"] = ev.get("kind", "")
        elif ev.get("ev") == "mic-closed":
            st["open"] = max(0, st["open"] - 1)
        elif ev.get("ev") in ("routed", "device-missing", "blocked", "speak-done", "speak-error"):
            st["last"] = ev
        self.activity.emit()
        return True

    @staticmethod
    def call_api(view, expr, callback=None):
        """Run `expr` (it can use `a`, the page's control interface) in a tab; no-op when the page has none."""
        js = f"(function(){{var a = window['__sbv_{view.voice_key}']; return a ? ({expr}) : null;}})()"
        if callback:
            view.page().runJavaScript(js, callback)
        else:
            view.page().runJavaScript(js)

    # -------------------------------------------------------------------------------- TTS
    def refresh_voices(self):
        def work():
            try:
                self.voices_ready.emit(vd.list_sapi_voices())
            except Exception:
                self.voices_ready.emit([])
        threading.Thread(target=work, daemon=True).start()

    def piper_exe(self):
        p = str(self.prefs.value("voice/piper_exe", ""))
        return p if p and os.path.isfile(p) else vd.find_piper([self.dir])

    def models(self):
        return vd.scan_models(self.models_dir)

    def gender_tag(self, key):
        return str(self.prefs.value("voice/gender/" + key, ""))

    def set_gender_tag(self, key, tag):
        self.prefs.setValue("voice/gender/" + key, tag)

    def speak(self, text, o, silent_local=False, send_to=None):
        if getattr(self, "cooling_pause", False):
            self.state.emit("idle|Speech is paused while the PC is too hot (cooling level 2 or higher). "
                            "You can change this on the Cooling page.")
            return
        chunks = vd.chunk_text(text)
        if not chunks:
            self.state.emit("idle|Type something to say.")
            return
        self.stop(quiet=True)
        self.job += 1
        job = self.job
        self.chunks, self.queue, self.complete = [], [], False
        self.synth_finished, self.paused, self.silent_local, self.send_after = False, False, silent_local, send_to
        self.state.emit(f"synthesizing|Preparing {len(chunks)} part(s)...")
        threading.Thread(target=self._worker, args=(job, chunks, dict(o)), daemon=True).start()

    def _worker(self, job, chunks, o):
        try:
            for i, c in enumerate(chunks):
                if job != self.job:
                    return
                raw, out = os.path.join(self.tmp, f"j{job}_{i}_raw.wav"), os.path.join(self.tmp, f"j{job}_{i}.wav")
                if o["engine"] == "piper":
                    vd.run_piper(o["exe"], o["model"], c, raw, o["speed"], o.get("speaker"))
                else:
                    vd.sapi_synthesize(c, raw, o["voice"], o["lang"], o["speed"], o["pitch"], 100)
                nch, rate, a = vd.read_wav(raw)
                vd.write_wav(out, nch, rate, vd.apply_effects(a, rate, nch, o.get("robot", 0), o.get("echo", 0),
                                                              1.0, o.get("clarity", False)))
                os.remove(raw)
                self.chunk_ready.emit(job, out)
            self.synth_done.emit(job, True, "")
        except Exception as e:
            self.synth_done.emit(job, False, str(e))

    def _on_chunk(self, job, path):
        if job != self.job:
            return
        self.chunks.append(path)
        if self.silent_local:
            return
        self.queue.append(path)
        if not self._busy and not self.paused:
            self._play_next()

    def _on_done(self, job, ok, msg):
        if job != self.job:
            return
        self.synth_finished, self.complete = True, ok
        if not ok:
            self.state.emit("idle|Could not make the speech: " + msg)
            return
        if not self._busy and not self.queue:
            self.state.emit("idle|Finished." if not self.silent_local else "idle|Speech ready.")
        if self.send_after is not None:
            view, self.send_after = self.send_after, None
            self.send_to_view(view)

    def _play_next(self):
        if not self.queue:
            self._busy = False
            return
        self._busy = True
        self.player.setSource(QUrl.fromLocalFile(self.queue.pop(0)))
        self.player.play()
        self.state.emit("playing|Speaking...")

    def _media_status(self, st):
        if st == QMediaPlayer.MediaStatus.EndOfMedia:
            self._busy = False
            if self.queue and not self.paused:
                self._play_next()
            elif self.synth_finished and not self.queue:
                self.state.emit("idle|Finished.")
            elif not self.synth_finished:
                self.state.emit("synthesizing|Preparing the next part...")

    def pause_resume(self):
        if self.player.playbackState() == QMediaPlayer.PlaybackState.PlayingState:
            self.player.pause()
            self.paused = True
            self.state.emit("paused|Paused.")
        elif self.paused:
            self.paused = False
            if self._busy:
                self.player.play()
                self.state.emit("playing|Speaking...")
            else:
                self._play_next()

    def stop(self, quiet=False):
        self.job += 1
        self.queue, self.paused, self._busy, self.synth_finished = [], False, False, True
        self.send_after = None
        self.player.stop()
        for v in getattr(self, "send_views", []):
            self.call_api(v, "a.stopSpeak()")
        if not quiet:
            self.state.emit("idle|Stopped.")

    def set_volume(self, percent):
        self.aout.setVolume(max(0, min(100, percent)) / 100.0)

    def full_wav(self):
        if not (self.chunks and self.complete):
            raise RuntimeError("There is no finished speech yet - press Speak and wait until it is ready.")
        out = os.path.join(self.tmp, f"full_{self.job}.wav")
        return out if os.path.exists(out) else vd.concat_wavs(self.chunks, out)

    def export(self, path):
        wav = self.full_wav()
        if path.lower().endswith(".mp3"):
            vd.export_mp3(vd.find_ffmpeg([self.dir]), wav, path)
        else:
            shutil.copyfile(wav, path)
        return path

    def send_to_view(self, view, monitor=False):
        """Play the generated speech into a call running in that tab (it joins the call as if you spoke)."""
        if not (self.chunks and self.complete):
            self.send_after = view
            self.state.emit("synthesizing|The speech will be sent as soon as it is ready.")
            return
        with open(self.full_wav(), "rb") as f:
            b64 = base64.b64encode(f.read()).decode("ascii")
        key = view.voice_key
        view.page().runJavaScript(
            f"(function(){{var a = window['__sbv_{key}']; if (!a) {{ console.debug('SBVOICE:{key}:' + JSON.stringify({{ev:'speak-error', msg:'no-api'}})); return; }}"
            f"a.speak('{b64}', {{monitor: {'true' if monitor else 'false'}}}).catch(function(e){{ console.debug('SBVOICE:{key}:' + "
            f"JSON.stringify({{ev:'speak-error', msg:String(e && e.message || e)}})); }}); }})()")
        self.state.emit("playing|Sent into the call.")

    # ----------------------------------------------------------------------------- models
    def _net_mode(self):
        return trackdata.update_mode(self.proxy)

    def fetch_catalog(self):
        mode, purl = self._net_mode()

        def work():
            try:
                text = trackdata.fetch_text(vd.CATALOG_URL, mode, purl, 30)
                ent = vd.parse_catalog(text)
                self.catalog_ready.emit(ent, "" if ent else "The list was empty or in an unknown format.")
            except PermissionError as e:
                self.catalog_ready.emit([], str(e))
            except Exception as e:
                self.catalog_ready.emit([], f"Could not download the voice list: {e}")
        threading.Thread(target=work, daemon=True).start()

    def download(self, entry):
        mode, purl = self._net_mode()

        def work():
            try:
                vd.download_model(entry, self.models_dir, vd.FILES_BASE, mode, purl,
                                  lambda n, g, t: self.download_progress.emit(n, g, t))
                self.download_done.emit(True, f"{entry['key']} installed.")
            except Exception as e:
                self.download_done.emit(False, f"Download failed: {e}")
        threading.Thread(target=work, daemon=True).start()

    def cleanup(self):
        shutil.rmtree(self.tmp, ignore_errors=True)


# ================================================================================ dialogs
class SiteVoiceDialog(QDialog):
    def __init__(self, browser, host):
        super().__init__(browser)
        self.b, self.v = browser, browser.voice
        self.setWindowTitle("Voice settings for a site")
        lay = QVBoxLayout(self)
        row = QHBoxLayout()
        row.addWidget(QLabel("Site (covers its subdomains):"))
        self.host = QLineEdit(trackdata.registrable(vd.anondata.site_key(host)))
        self.host.editingFinished.connect(self.load)
        row.addWidget(self.host, 1)
        lay.addLayout(row)
        self.on = QCheckBox("Use the voice changer on this site")
        lay.addWidget(self.on)
        self.preset = QComboBox()
        for k, label, group, _p in vd.PRESETS:
            self.preset.addItem(f"{group}: {label}", k)
        lay.addWidget(self.preset)
        row = QHBoxLayout()
        row.addWidget(QLabel("Use the microphone whose name contains:"))
        self.device = QLineEdit()
        self.device.setPlaceholderText("(leave empty for the site's own choice)")
        row.addWidget(self.device, 1)
        lay.addLayout(row)
        self.mic, self.cam = QComboBox(), QComboBox()
        for cb, what in ((self.mic, "Microphone"), (self.cam, "Camera")):
            cb.addItem(f"{what}: ask me", None)
            cb.addItem(f"{what}: always allow", "allow")
            cb.addItem(f"{what}: always block", "deny")
            lay.addWidget(cb)
        bb = QDialogButtonBox(QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel)
        bb.accepted.connect(self.save)
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)
        self.load()

    def key(self):
        return vd.anondata.site_key(self.host.text())

    def load(self):
        p = self.v.sites.get(self.key(), {})
        self.on.setChecked(bool(p.get("on")))
        self.preset.setCurrentIndex(max(0, self.preset.findData(p.get("preset", "natural"))))
        self.device.setText(p.get("device", ""))
        perms = self.v.perms.get(self.key(), {})
        self.mic.setCurrentIndex(max(0, self.mic.findData(perms.get("mic"))))
        self.cam.setCurrentIndex(max(0, self.cam.findData(perms.get("cam"))))

    def save(self):
        host = self.key()
        if not host:
            return
        old = self.v.sites.get(host, {})
        self.v.set_site(host, {"on": self.on.isChecked(), "preset": self.preset.currentData(),
                               "device": self.device.text().strip(), "custom": old.get("custom", {})})
        for kind, cb in (("mic", self.mic), ("cam", self.cam)):
            if cb.currentData() is None:
                self.v.forget(host, kind)
            else:
                self.v.remember(host, [kind], cb.currentData())
        self.b.voice_scripts_changed()
        self.accept()


# ==================================================================================== page
HELP = """
<h3>How the voice changer works</h3>
<p>When a website asks for your microphone, this browser gives it a <b>processed copy</b>: your real microphone goes through
the voice changer first. So <b>Discord, Google Meet, Microsoft Teams and other calls that run in a browser tab hear the changed
voice - with no driver to install</b>. Turn it on for all sites (Microphone and camera tab) or per site (Websites tab).</p>
<p><b>Important:</b> calls take the microphone once, when they start. After changing a setting for a site, reload the page or leave
and rejoin the call. Sliders you move while a call is running apply immediately.</p>
<h3>What it is, and what it is not</h3>
<p>It is a <b>sound effect</b> (pitch, brightness, robot, echo). "Male to female" and "female to male" shift pitch and tone; they sound
like a changed voice, not like a different person. It is <b>not AI voice conversion</b>, does not clone anyone, and does not use
downloadable conversion models. Expect about 40-90 ms of delay.</p>
<h3>Hear yourself first</h3>
<p>Use <b>Test microphone</b> (Microphone and camera tab) before joining a call. Use headphones, or you will get feedback.</p>
<h3>Speaking text into a call</h3>
<p>On the Speak tab, choose a tab that has an active call and press <b>Speak into the call</b>. The generated speech joins the call
through the same virtual microphone. That needs the voice changer to be switched on for that site (choose <i>Natural</i> to use
your own voice plus generated speech).</p>
<h3>Desktop apps (Discord app, Zoom, games)</h3>
<p>Desktop programs cannot see this browser's virtual microphone. To use generated speech there, install a free virtual audio
cable such as <b>VB-CABLE</b> (a third-party driver - I cannot bundle or install drivers for you). Then on the Speak tab choose
<b>CABLE Input</b> as the output device, and in the desktop app choose <b>CABLE Output</b> as the microphone.</p>
<h3>Voices</h3>
<p>Windows voices work offline and come from Settings > Time &amp; language > Speech (you can add more languages and accents there).
For more natural voices, the Voice models tab can use free <b>Piper</b> neural voices (you install the small Piper program once). Each
voice has a licence in its model card - read it before using a voice commercially.</p>
"""


class VoicePage(QWidget):
    def __init__(self, browser):
        super().__init__()
        self.b, self.v = browser, browser.voice
        self.entries = []
        lay = QVBoxLayout(self)
        head = QLabel("Voice")
        head.setStyleSheet("font-size:22px;font-weight:600;")
        lay.addWidget(head)
        self.tabs = QTabWidget()
        lay.addWidget(self.tabs, 1)
        self.build_speak()
        self.build_mic()
        self.build_sites()
        self.build_models()
        help_ = QTextBrowser()
        help_.setHtml(HELP)
        help_.setOpenExternalLinks(True)
        self.tabs.addTab(help_, "Help")
        self.v.state.connect(self.on_state)
        self.v.voices_ready.connect(self.on_voices)
        self.v.activity.connect(self.refresh_tabs_table)
        self.v.catalog_ready.connect(self.on_catalog)
        self.v.download_progress.connect(self.on_progress)
        self.v.download_done.connect(self.on_download_done)
        self.tabs.currentChanged.connect(lambda _i: self.refresh())
        self.v.refresh_voices()
        self.refresh()

    def refresh(self):
        i = self.tabs.currentIndex()
        if i == 0:
            self.refresh_speak()
        elif i == 1:
            self.refresh_mic()
        elif i == 2:
            self.refresh_sites()
            self.refresh_tabs_table()
        elif i == 3:
            self.refresh_models()

    # ================================================================ 1. speak
    def build_speak(self):
        w = QWidget()
        lay = QVBoxLayout(w)
        self.text = QPlainTextEdit()
        self.text.setPlaceholderText("Type or paste the text to speak. Long text is fine - it is read in parts.")
        lay.addWidget(self.text, 1)
        row = QHBoxLayout()
        self.engine = QComboBox()
        self.engine.addItem("Windows voices (offline)", "sapi")
        self.engine.addItem("Neural voices (Piper, offline)", "piper")
        self.gender = QComboBox()
        for label, k in (("All voices", ""), ("Male voices", "male"), ("Female voices", "female")):
            self.gender.addItem(label, k)
        self.lang = QComboBox()
        for c in (self.engine, self.gender, self.lang):
            row.addWidget(c)
            c.currentIndexChanged.connect(lambda _i: self.fill_voices())
        lay.addLayout(row)
        self.voice = QComboBox()
        lay.addWidget(self.voice)
        self.speed, self.pitch, self.volume = [self._slider(lay, *a) for a in (
            ("Speed", 50, 200, 100, "%"), ("Pitch", -12, 12, 0, " st"), ("Volume", 0, 100, 100, "%"))]
        self.volume.valueChanged.connect(self.v.set_volume)
        row = QHBoxLayout()
        row.addWidget(QLabel("Voice style:"))
        self.style = QComboBox()
        self.style.addItem("None", "")
        for k, label, group, _p in vd.PRESETS:
            if k != "natural":
                self.style.addItem(f"{group}: {label}", k)
        row.addWidget(self.style, 1)
        row.addWidget(QLabel("Output:"))
        self.out_dev = QComboBox()
        self.out_dev.currentIndexChanged.connect(self.on_out_dev)
        row.addWidget(self.out_dev, 1)
        lay.addLayout(row)
        buttons(lay, (("Speak", self.speak), ("Pause / Resume", self.v.pause_resume), ("Stop", self.v.stop),
                      ("Save WAV…", lambda: self.save("wav")), ("Save MP3…", lambda: self.save("mp3"))))
        row = QHBoxLayout()
        row.addWidget(QLabel("Call in tab:"))
        self.call_tab = QComboBox()
        row.addWidget(self.call_tab, 1)
        self.hear_too = QCheckBox("also play on my speakers")
        row.addWidget(self.hear_too)
        b = QPushButton("Speak into the call")
        b.clicked.connect(self.speak_into_call)
        row.addWidget(b)
        lay.addLayout(row)
        self.status = QLabel("Ready.")
        self.status.setWordWrap(True)
        lay.addWidget(self.status)
        self.tabs.addTab(w, "Speak")

    def _slider(self, lay, label, lo, hi, val, unit):
        row = QHBoxLayout()
        name = QLabel(label)
        name.setMinimumWidth(60)
        row.addWidget(name)
        s = QSlider(Qt.Orientation.Horizontal)
        s.setRange(lo, hi)
        s.setValue(val)
        row.addWidget(s, 1)
        num = QLabel(f"{val}{unit}")
        num.setMinimumWidth(60)
        row.addWidget(num)
        s.valueChanged.connect(lambda v: num.setText(f"{v}{unit}"))
        lay.addLayout(row)
        return s

    def refresh_speak(self):
        cur = self.out_dev.currentData()
        self.out_dev.blockSignals(True)
        self.out_dev.clear()
        self.out_dev.addItem("Default speakers", None)
        for d in QMediaDevices.audioOutputs():
            self.out_dev.addItem(d.description(), bytes(d.id()))
        self.out_dev.setCurrentIndex(max(0, self.out_dev.findData(cur)))
        self.out_dev.blockSignals(False)
        self.call_tab.clear()
        for view in self.b.web_views():
            if view.voice_status["open"] > 0:
                self.call_tab.addItem(f"{view.title()[:40] or view.url().host()} ({view.url().host()})", view)
        if not self.call_tab.count():
            self.call_tab.addItem("(no tab has an active call with the voice changer on)", None)
        self.fill_voices()

    def on_out_dev(self, _i):
        data = self.out_dev.currentData()
        for d in QMediaDevices.audioOutputs():
            if data is None and d == QMediaDevices.defaultAudioOutput() or (data is not None and bytes(d.id()) == data):
                self.v.aout.setDevice(d)
                return

    def on_voices(self, voices):
        self.v.sapi = voices
        self.fill_voices()

    def fill_voices(self):
        eng, g = self.engine.currentData(), self.gender.currentData()
        items = []                              # (label, data, language)
        if eng == "sapi":
            for x in self.v.sapi:
                if not g or x["gender"] == g:
                    items.append((f"{x['name']}  -  {x['language']}, {x['gender']}", ("sapi", x), x["language"]))
        else:
            for m in self.v.models():
                tag = self.v.gender_tag(m["key"])
                if not g or tag == g:
                    items.append((f"{m['key']}  -  {m['language'] or m['lang']}" + (f", {tag}" if tag else ""), ("piper", m), m["language"] or m["lang"]))
        langs = sorted({i[2] for i in items if i[2]})
        keep = self.lang.currentData()
        self.lang.blockSignals(True)
        self.lang.clear()
        self.lang.addItem("All languages / accents", "")
        for L in langs:
            self.lang.addItem(L, L)
        self.lang.setCurrentIndex(max(0, self.lang.findData(keep)))
        self.lang.blockSignals(False)
        want = self.lang.currentData()
        self.voice.clear()
        for label, data, lang in items:
            if not want or lang == want:
                self.voice.addItem(label, data)
        if not self.voice.count():
            self.voice.addItem("(no voices found - see the Voice models tab / Windows speech settings)" if eng == "piper"
                               else "(no Windows voices found yet)", None)

    def options(self):
        sel = self.voice.currentData()
        if not sel:
            raise RuntimeError("No voice is selected.")
        kind, x = sel
        pitch = float(self.pitch.value())
        o = {"engine": kind, "speed": self.speed.value() / 100.0, "pitch": pitch, "robot": 0, "echo": 0, "clarity": False}
        st = self.style.currentData()
        if st:
            p = vd.params_for({"preset": st})
            o.update(pitch=max(-12, min(12, pitch + p["pitch"])), robot=p["robot"], echo=p["echo"], clarity=p["clarity"])
        if kind == "sapi":
            o.update(voice=x["name"], lang=x["culture"] or "en-US")
        else:
            exe = self.v.piper_exe()
            if not exe:
                raise RuntimeError("Piper is not installed yet - see the Voice models tab.")
            o.update(exe=exe, model=x["path"])
        return o

    def speak(self, silent=False, send_to=None):
        try:
            self.v.speak(self.text.toPlainText(), self.options(), silent, send_to)
        except RuntimeError as e:
            self.status.setText(str(e))

    def speak_into_call(self):
        view = self.call_tab.currentData()
        if view is None:
            self.status.setText("Join a call in another tab first (with the voice changer on for that site), then come back.")
            return
        self.v.send_views = [view]
        self.speak(silent=not self.hear_too.isChecked(), send_to=view)

    def on_state(self, text):
        self.status.setText(text.split("|", 1)[-1])

    def save(self, fmt):
        path, _ = QFileDialog.getSaveFileName(self, "Save speech", f"speech.{fmt}", f"{fmt.upper()} audio (*.{fmt})")
        if not path:
            return
        try:
            self.v.export(path)
            self.status.setText(f"Saved {path}")
        except Exception as e:
            self.status.setText(str(e))

    # ======================================================== 2. microphone and camera
    def build_mic(self):
        w = QWidget()
        lay = QVBoxLayout(w)
        row = QHBoxLayout()
        self.cb_mic = QCheckBox("Allow websites to use the microphone")
        self.cb_cam = QCheckBox("Allow websites to use the camera")
        self.cb_mic.toggled.connect(lambda on: self.v.set_mic(on))
        self.cb_cam.toggled.connect(lambda on: self.v.set_cam(on))
        row.addWidget(self.cb_mic)
        row.addWidget(self.cb_cam)
        lay.addLayout(row)
        self.btn_mute = QPushButton("Mute microphone")
        self.btn_mute.setCheckable(True)
        self.btn_mute.toggled.connect(lambda on: self.v.set_muted(on))
        lay.addWidget(self.btn_mute)
        lay.addWidget(QLabel("Voice changer for ALL websites (a site can have its own - Websites tab):"))
        self.cb_on = QCheckBox("Voice changer ON")
        self.cb_on.toggled.connect(self.save_default)
        lay.addWidget(self.cb_on)
        self.d_preset = QComboBox()
        for k, label, group, _p in vd.PRESETS:
            self.d_preset.addItem(f"{group}: {label}", k)
        self.d_preset.currentIndexChanged.connect(self.on_preset)
        lay.addWidget(self.d_preset)
        self.sl = {}
        for key, label, lo, hi, scale, unit in (("pitch", "Pitch", -24, 24, 1, " st"), ("bright", "Tone (dark - bright)", -100, 100, 100, ""),
                                                 ("robot", "Robot", 0, 100, 100, ""), ("echo", "Echo", 0, 100, 100, ""),
                                                 ("gain", "Loudness", 0, 300, 100, "")):
            s = self._slider(lay, label, lo, hi, 0, unit)
            s.valueChanged.connect(lambda _v, k=key: self.save_default_params())
            self.sl[key] = (s, scale)
        self.cb_clarity = QCheckBox("Clarity (noise gate + limiter)")
        self.cb_clarity.toggled.connect(lambda _on: self.save_default_params())
        lay.addWidget(self.cb_clarity)
        row = QHBoxLayout()
        row.addWidget(QLabel("Use the microphone whose name contains:"))
        self.d_device = QLineEdit()
        self.d_device.setPlaceholderText("(empty = each site's own choice)")
        self.d_device.editingFinished.connect(self.save_default)
        row.addWidget(self.d_device, 1)
        lay.addLayout(row)
        self.devices_hint = QLabel()
        self.devices_hint.setWordWrap(True)
        self.devices_hint.setStyleSheet("color:palette(mid);")
        lay.addWidget(self.devices_hint)
        lay.addStretch(1)
        buttons(lay, (("Test microphone…", self.b.open_voice_test),))
        self._loading = False
        self._push = QTimer(self)
        self._push.setSingleShot(True)
        self._push.timeout.connect(self.b.push_voice_live)
        self.tabs.addTab(w, "Microphone and camera")

    def refresh_mic(self):
        self._loading = True
        p = self.v.default_profile
        for cb, val in ((self.cb_mic, self.v.mic_allowed), (self.cb_cam, self.v.cam_allowed), (self.cb_on, bool(p.get("on")))):
            cb.blockSignals(True)
            cb.setChecked(val)
            cb.blockSignals(False)
        self.btn_mute.blockSignals(True)
        self.btn_mute.setChecked(self.v.muted)
        self.btn_mute.blockSignals(False)
        self.d_preset.blockSignals(True)
        self.d_preset.setCurrentIndex(max(0, self.d_preset.findData(p.get("preset", "natural"))))
        self.d_preset.blockSignals(False)
        params = vd.params_for(p)
        for k, (s, scale) in self.sl.items():
            s.blockSignals(True)
            s.setValue(int(round(params[k] * scale)))
            s.blockSignals(False)
            s.valueChanged.emit(s.value())
        self.cb_clarity.blockSignals(True)
        self.cb_clarity.setChecked(params["clarity"])
        self.cb_clarity.blockSignals(False)
        self.d_device.setText(p.get("device", ""))
        names = [d.description() for d in QMediaDevices.audioInputs()]
        self.devices_hint.setText("Detected microphones: " + (", ".join(names) if names else "none"))
        self._loading = False

    def on_preset(self, _i):
        if self._loading:
            return
        p = dict(self.v.default_profile)
        p["preset"], p["custom"] = self.d_preset.currentData(), {}
        self.v.set_default(p)
        self.refresh_mic()
        self.b.voice_scripts_changed(live=True)

    def save_default(self, *_):
        if self._loading:
            return
        p = dict(self.v.default_profile)
        p.update(on=self.cb_on.isChecked(), device=self.d_device.text().strip(), preset=self.d_preset.currentData())
        self.v.set_default(p)
        self.b.voice_scripts_changed()

    def save_default_params(self):
        if self._loading:
            return
        p = dict(self.v.default_profile)
        p["preset"] = self.d_preset.currentData()
        p["custom"] = {k: s.value() / scale for k, (s, scale) in self.sl.items()}
        p["custom"]["clarity"] = self.cb_clarity.isChecked()
        self.v.set_default(p)
        self._push.start(150)                   # apply to running calls straight away, without hammering the pages

    # ================================================================== 3. websites
    def build_sites(self):
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.addWidget(QLabel("Sites with their own voice settings or remembered microphone / camera answers:"))
        self.site_tbl = make_table(["Site", "Voice changer", "Microphone", "Camera"])
        lay.addWidget(self.site_tbl, 1)
        buttons(lay, (("Add / edit site…", self.edit_site), ("Remove voice settings", self.remove_site),
                      ("Forget permissions", self.forget_perms)))
        lay.addWidget(QLabel("Open tabs (live status):"))
        self.tab_tbl = make_table(["Tab", "Sound", "Microphone", "Voice changer", "Route"])
        lay.addWidget(self.tab_tbl, 1)
        buttons(lay, (("Refresh", self.refresh_tabs_table), ("Mute / unmute selected tab's sound", self.mute_tab),
                      ("Check this tab's compatibility", self.check_tab)))
        self.compat = QTextEdit()
        self.compat.setReadOnly(True)
        self.compat.setMaximumHeight(150)
        lay.addWidget(self.compat)
        self.tabs.addTab(w, "Websites")

    def refresh_sites(self):
        hosts = sorted(set(self.v.sites) | set(self.v.perms))
        rows, keys = [], []
        for h in hosts:
            p, pm = self.v.sites.get(h), self.v.perms.get(h, {})
            lab = {"allow": "always allow", "deny": "always block"}
            rows.append([h, (vd.PRESET_BY_KEY.get(p.get("preset"), ("?",))[0] if p and p.get("on") else "off"),
                         lab.get(pm.get("mic"), "ask"), lab.get(pm.get("cam"), "ask")])
            keys.append(h)
        fill(self.site_tbl, rows, keys)

    def edit_site(self):
        sel = selected_keys(self.site_tbl)
        v = self.b.inspect_view()
        SiteVoiceDialog(self.b, sel[0] if sel else (v.url().host() if v else "")).exec()
        self.refresh_sites()

    def remove_site(self):
        for h in selected_keys(self.site_tbl):
            self.v.remove_site(h)
        self.b.voice_scripts_changed()
        self.refresh_sites()

    def forget_perms(self):
        for h in selected_keys(self.site_tbl):
            self.v.forget(h)
        self.refresh_sites()

    def refresh_tabs_table(self):
        views = self.b.web_views()
        rows = []
        for view in views:
            st = view.voice_status
            host = view.url().host()
            prof = vd.find_site(host, self.v.sites) or self.v.default_profile
            rows.append([f"{view.title()[:50] or host}", "🔊 playing" + (" (muted)" if view.page().isAudioMuted() else "")
                         if view.page().recentlyAudible() else ("muted" if view.page().isAudioMuted() else "-"),
                         f"in use ({st['open']})" if st["open"] else "-",
                         ("on - " + vd.PRESET_BY_KEY.get(prof.get("preset"), ("?",))[0]) if prof.get("on") else "off",
                         st["last"].get("to", "") if st["last"].get("ev") == "routed" else ""])
        fill(self.tab_tbl, rows, views)

    def _selected_view(self):
        sel = selected_keys(self.tab_tbl)
        return sel[0] if sel else self.b.inspect_view()

    def mute_tab(self):
        view = self._selected_view()
        if view:
            view.page().setAudioMuted(not view.page().isAudioMuted())
            self.refresh_tabs_table()

    def check_tab(self):
        view = self._selected_view()
        if not view:
            self.compat.setPlainText("Open a web page in a tab first.")
            return
        host = view.url().host()
        prof = vd.find_site(host, self.v.sites) or self.v.default_profile
        st = view.voice_status
        facts = {"web": view.url().scheme() in ("http", "https"), "secure": view.url().scheme() == "https" or host in ("localhost", "127.0.0.1"),
                 "mic_global": self.v.mic_allowed, "perm": self.v.decide(host, "mic"), "changer": bool(prof.get("on")),
                 "preset_label": vd.PRESET_BY_KEY.get(prof.get("preset"), ("?",))[0], "gum": st["gum"], "calls": st["open"],
                 "kind": st["kind"], "device": prof.get("device", ""), "audible": view.page().recentlyAudible()}
        sym = {"ok": "[OK]  ", "warn": "[!]   ", "bad": "[X]   ", "info": "-     "}
        self.compat.setPlainText("\n".join(sym[l] + t for l, t in vd.compat_report(facts)))

    # ================================================================ 4. voice models
    def build_models(self):
        w = QWidget()
        lay = QVBoxLayout(w)
        self.piper_lbl = QLabel()
        self.piper_lbl.setWordWrap(True)
        lay.addWidget(self.piper_lbl)
        buttons(lay, (("Piper download page", lambda: QDesktopServices.openUrl(QUrl(vd.PIPER_RELEASES))),
                      ("Choose piper program…", self.choose_piper),
                      ("Open voices folder", lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(self.v.dir)))))
        lay.addWidget(QLabel("Installed voices:"))
        self.inst_tbl = make_table(["Voice", "Language", "Quality", "Speakers", "Tag"])
        self.inst_tbl.setMaximumHeight(130)
        lay.addWidget(self.inst_tbl)
        buttons(lay, (("Show licence", self.show_license), ("Tag as male", lambda: self.tag("male")),
                      ("Tag as female", lambda: self.tag("female")), ("Delete selected", self.delete_model)))
        lay.addWidget(QLabel("Find more voices (free, open-source Piper voices):"))
        row = QHBoxLayout()
        self.q = QLineEdit()
        self.q.setPlaceholderText("search: language, country, name ...")
        self.q.textChanged.connect(lambda _t: self.fill_catalog())
        row.addWidget(self.q, 1)
        self.q_quality = QComboBox()
        for label, k in (("Any quality", ""), ("High", "high"), ("Medium", "medium"), ("Low", "low"), ("Very low", "x_low")):
            self.q_quality.addItem(label, k)
        self.q_quality.currentIndexChanged.connect(lambda _i: self.fill_catalog())
        row.addWidget(self.q_quality)
        lay.addLayout(row)
        self.cat_tbl = make_table(["Voice", "Language", "Country", "Quality", "Speakers", "Size"])
        lay.addWidget(self.cat_tbl, 1)
        buttons(lay, (("Get voice list", self.get_catalog), ("Download selected", self.download_selected)))
        self.model_status = QLabel()
        self.model_status.setWordWrap(True)
        lay.addWidget(self.model_status)
        self.license = QTextEdit()
        self.license.setReadOnly(True)
        self.license.setPlaceholderText("A voice's licence / model card is shown here (it is downloaded together with the voice).")
        self.license.setMaximumHeight(130)
        lay.addWidget(self.license)
        self.tabs.addTab(w, "Voice models")

    def refresh_models(self):
        exe = self.v.piper_exe()
        self.piper_lbl.setText(("Piper found: " + exe) if exe else
                               "Piper (the free neural text-to-speech program) is not installed. Download it from the Piper page, "
                               "unpack it into the voices folder (or choose piper.exe), then download voices below. "
                               "Windows' own voices need nothing and work already.")
        ms = self.v.models()
        fill(self.inst_tbl, [[m["key"], m["language"] or m["lang"], m["quality"], m["speakers"], self.v.gender_tag(m["key"]) or "-"]
                             for m in ms], [m["key"] for m in ms])

    def choose_piper(self):
        p, _ = QFileDialog.getOpenFileName(self, "Choose the piper program", "", "Programs (*.exe);;All files (*)")
        if p:
            self.v.prefs.setValue("voice/piper_exe", p)
            self.refresh_models()

    def show_license(self):
        sel = selected_keys(self.inst_tbl)
        if sel:
            self.license.setPlainText(vd.read_license(self.v.models_dir, sel[0]) or "No model card was saved with this voice. "
                                      "Look up the voice on the Piper voices page before using it commercially.")

    def tag(self, t):
        for k in selected_keys(self.inst_tbl):
            self.v.set_gender_tag(k, t)
        self.refresh_models()

    def delete_model(self):
        for k in selected_keys(self.inst_tbl):
            vd.remove_model(self.v.models_dir, k)
        self.refresh_models()

    def get_catalog(self):
        self.model_status.setText("Downloading the voice list...")
        self.v.fetch_catalog()

    def on_catalog(self, entries, err):
        self.entries = entries
        self.model_status.setText(err or f"{len(entries)} voices available.")
        self.fill_catalog()

    def fill_catalog(self):
        res = vd.search_catalog(self.entries, self.q.text(), "", self.q_quality.currentData())[:400]
        fill(self.cat_tbl, [[e["key"], e["language"], e["country"], e["quality"], e["speakers"], vd.human_size(e["size"])] for e in res],
             [e["key"] for e in res])

    def download_selected(self):
        sel = selected_keys(self.cat_tbl)
        entry = next((e for e in self.entries if sel and e["key"] == sel[0]), None)
        if entry is None:
            self.model_status.setText("Select a voice in the list first.")
            return
        if QMessageBox.question(self, "Download voice", f"Download {entry['key']} ({vd.human_size(entry['size'])})?\n\n"
                                "It is a free open-source voice; its model card (licence) is saved with it.") != QMessageBox.StandardButton.Yes:
            return
        self.model_status.setText("Downloading...")
        self.v.download(entry)

    def on_progress(self, name, got, total):
        self.model_status.setText(f"Downloading {name}: {vd.human_size(got)}" + (f" of {vd.human_size(total)}" if total else ""))

    def on_download_done(self, ok, msg):
        self.model_status.setText(msg)
        self.refresh_models()
        self.fill_voices()
