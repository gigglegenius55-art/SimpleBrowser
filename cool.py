"""Cooling for Simple Browser (the Qt side). Read cooldata.py first for what this can and cannot do:
the browser cannot set fan speeds by itself. It reduces its own work, asks Windows to prefer fans over throttling, and can
call a fan tool YOU configure - and it tells you what your PC reports, never pretending a fan changed when it cannot tell."""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time

from PyQt6.QtCore import QObject, Qt, QTimer, pyqtSignal
from PyQt6.QtWidgets import (QCheckBox, QHBoxLayout, QLabel, QLineEdit, QListWidget, QMessageBox, QProgressBar, QPushButton,
                             QSpinBox, QVBoxLayout, QWidget)

import cooldata as cd
import voicedata

WINDOWS = sys.platform == "win32"
MB = 1_000_000


# ----------------------------------------------------------------------------- reading the machine
def system_times():
    """(idle, kernel, user) from Windows, or None."""
    if not WINDOWS:
        return None
    try:
        import ctypes
        from ctypes import wintypes

        class FT(ctypes.Structure):
            _fields_ = [("lo", wintypes.DWORD), ("hi", wintypes.DWORD)]
        i, k, u = FT(), FT(), FT()
        if not ctypes.windll.kernel32.GetSystemTimes(ctypes.byref(i), ctypes.byref(k), ctypes.byref(u)):
            return None
        return tuple((f.hi << 32) | f.lo for f in (i, k, u))
    except Exception:
        return None


def power_status():
    if not WINDOWS:
        return {}
    try:
        import ctypes
        from ctypes import wintypes

        class SPS(ctypes.Structure):
            _fields_ = [("ac", wintypes.BYTE), ("flag", wintypes.BYTE), ("pct", wintypes.BYTE), ("sys", wintypes.BYTE),
                        ("life", wintypes.DWORD), ("full", wintypes.DWORD)]
        s = SPS()
        if not ctypes.windll.kernel32.GetSystemPowerStatus(ctypes.byref(s)):
            return {}
        return {"ac": s.ac == 1 if s.ac in (0, 1) else None, "battery": s.pct if s.pct <= 100 else None}
    except Exception:
        return {}


def run_command(argv, timeout=15):
    """Run a program (never through a shell). Returns (exit code, text)."""
    try:
        r = subprocess.run(argv, capture_output=True, timeout=timeout, creationflags=voicedata.no_window())
        return r.returncode, (r.stdout + r.stderr).decode("utf-8", "replace").strip()
    except FileNotFoundError:
        return 127, "program not found: " + str(argv[0])
    except subprocess.TimeoutExpired:
        return 124, "timed out"
    except Exception as e:
        return 1, str(e)


class SensorThread(threading.Thread):
    def __init__(self, manager):
        super().__init__(daemon=True)
        self.m, self.stop_flag, self.prev_times = manager, threading.Event(), None
        self.nvidia = shutil.which("nvidia-smi")

    def read_once(self):
        sens = cd.parse_sensors("")
        if WINDOWS or shutil.which("powershell") or shutil.which("pwsh"):
            work = tempfile.mkdtemp(prefix="sb_cool_")
            try:
                ps = os.path.join(work, "s.ps1")
                with open(ps, "w", encoding="utf-8-sig") as f:
                    f.write(cd.PS_SENSORS)
                r = subprocess.run([voicedata.powershell_exe(), "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-File", ps],
                                   capture_output=True, timeout=20, creationflags=voicedata.no_window())
                sens = cd.parse_sensors(r.stdout.decode("utf-8", "replace"))
            except Exception:
                pass
            finally:
                shutil.rmtree(work, ignore_errors=True)
        gpu = cd.parse_nvidia("")
        if self.nvidia:
            rc, out = run_command([self.nvidia] + cd.NVIDIA_ARGS, 8)
            if rc == 0:
                gpu = cd.parse_nvidia(out)
        times = system_times()
        load = cd.cpu_load_from_times(self.prev_times, times)
        self.prev_times = times
        return cd.make_snapshot(sens, gpu, load, power_status())

    def run(self):
        self.prev_times = system_times()
        while not self.stop_flag.wait(1.0 if self.prev_times is None else 0.5):       # first reading soon after start
            try:
                self.m.sample.emit(self.read_once())
            except Exception:
                pass
            if self.stop_flag.wait(4.0 if self.m.level > 0 else 8.0):
                break


# ------------------------------------------------------------------------------------ the manager
class CoolingManager(QObject):
    level_changed = pyqtSignal(int, int)          # new level, old level
    sample = pyqtSignal(dict)                     # a sensor reading (sent from the sensor thread)
    refreshed = pyqtSignal()                      # anything the page shows changed
    log_signal = pyqtSignal(str)

    def __init__(self, prefs, data_dir, voice=None, fastdl=None, runner=None, windows=None):
        super().__init__()
        self.prefs, self.voice, self.fastdl = prefs, voice, fastdl
        self.dir = os.path.join(data_dir, "cooling")
        os.makedirs(self.dir, exist_ok=True)
        self.saved_file = os.path.join(self.dir, "restore.json")
        self.run = runner or run_command
        self.windows = WINDOWS if windows is None else windows
        self.controller = cd.CoolingController()
        self.controller.set_thresholds(self.get_int("t1", 75), self.get_int("t2", 85), self.get_int("t3", 92))
        self.auto_level, self.manual, self.level = 0, None, 0
        self.snap, self.seen_temp, self.seen_fan, self.log = {}, False, False, []
        self.prev_limit, self.pending_verify, self.thread = None, None, None
        self.sample.connect(self.on_sample)
        self.log_signal.connect(self._log)
        self.recover()

    # ------------------------------------------------------------------------------ settings
    def get_bool(self, key, default):
        return self.prefs.value("cooling/" + key, default, type=bool)

    def get_int(self, key, default):
        try:
            return int(self.prefs.value("cooling/" + key, default))
        except (TypeError, ValueError):
            return default

    def set_pref(self, key, value):
        self.prefs.setValue("cooling/" + key, value)
        self.refreshed.emit()

    @property
    def auto_enabled(self):
        return self.get_bool("auto", True)

    def set_thresholds(self, t1, t2, t3):
        self.controller.set_thresholds(t1, t2, t3)
        for k in ("t1", "t2", "t3"):
            self.prefs.setValue("cooling/" + k, self.controller.cfg[k])
        self.refreshed.emit()

    @property
    def monitoring(self):
        return self.get_bool("monitor", True)

    def set_monitoring(self, on):
        self.prefs.setValue("cooling/monitor", bool(on))
        if on:
            self.start()
        else:
            if self.thread:
                self.thread.stop_flag.set()
                self.thread = None
            self.auto_level = 0
            self.controller.level = 0
            self.recompute()
        self.refreshed.emit()

    def hook(self, level):
        return str(self.prefs.value(f"cooling/hook/{level}", ""))

    def hook_count(self):
        return sum(1 for i in range(4) if self.hook(i).strip())

    # ------------------------------------------------------------------------------ lifecycle
    def start(self):
        if self.thread is None:
            self.thread = SensorThread(self)
            self.thread.start()

    def shutdown(self):
        if self.thread:
            self.thread.stop_flag.set()
        if self.level > 0:                                            # leave the PC as we found it
            self.level = 0
            self.apply_power(0)
            self.restore_downloads()
            self.run_hook(0, wait=True)
        self._cooling_pause(False)

    # ------------------------------------------------------------------------------ the loop
    def feed(self, snap):
        """Process one sensor reading (also used by tests)."""
        self.on_sample(snap)

    def on_sample(self, snap):
        self.snap = snap
        self.seen_temp = self.seen_temp or snap.get("hot") is not None
        self.seen_fan = self.seen_fan or bool(snap.get("fans")) or snap.get("gpu_fan_pct") is not None
        if self.auto_enabled:
            self.auto_level = self.controller.update(snap.get("hot"), snap.get("load"))
        self.recompute()
        self.check_verify(snap)
        self.refreshed.emit()

    def set_manual(self, level):
        self.manual = level or None
        self.recompute()
        self.refreshed.emit()

    def set_auto(self, on):
        self.prefs.setValue("cooling/auto", bool(on))
        if not on:
            self.auto_level = 0
            self.controller.level = 0
        self.recompute()
        self.refreshed.emit()

    def recompute(self):
        new = cd.effective_level(self.auto_level, self.auto_enabled, self.manual)
        if new == self.level:
            return
        old, self.level = self.level, new
        why = "manual" if self.manual and new == self.manual and new >= self.auto_level else "automatic"
        hot = self.snap.get("hot")
        self._log(f"Cooling level {old} -> {new}: {cd.LEVELS[new][0]} ({why}"
                  + (f", hottest sensor {hot:.0f} C" if hot is not None else "") + ")")
        self.apply_level(new, old)
        self.level_changed.emit(new, old)

    # ------------------------------------------------------------------------------ the actions
    def apply_level(self, new, old):
        self.apply_downloads(new)
        self._cooling_pause(new >= 2 and self.get_bool("stop_speech", True))
        if new >= 2 and old < 2 and self.voice is not None and self.get_bool("stop_speech", True):
            self.voice.stop(quiet=True)
        self.apply_power(new)
        self.run_hook(new)

    def _cooling_pause(self, on):
        if self.voice is not None:
            self.voice.cooling_pause = bool(on)

    def apply_downloads(self, level):
        if self.fastdl is None:
            return
        if level >= 2 and self.get_bool("limit_downloads", True):
            if self.prev_limit is None:
                self.prev_limit = self.fastdl.get_limit()
            cur, target = self.prev_limit, (3 * MB if level == 2 else 1 * MB)
            self.fastdl.set_limit(target if cur <= 0 else min(cur, target))
        else:
            self.restore_downloads()

    def restore_downloads(self):
        if self.prev_limit is not None and self.fastdl is not None:
            self.fastdl.set_limit(self.prev_limit)
        self.prev_limit = None

    # -- Windows power settings (with an exact, crash-safe restore)
    def _load_saved(self):
        try:
            with open(self.saved_file, encoding="utf-8") as f:
                d = json.load(f)
            return {k: list(v) for k, v in d.items() if k in cd.SETTINGS and isinstance(v, list) and len(v) == 2}
        except (OSError, ValueError, TypeError):
            return {}

    def _save_saved(self, d):
        if d:
            with open(self.saved_file, "w", encoding="utf-8") as f:
                json.dump(d, f)
        elif os.path.exists(self.saved_file):
            os.remove(self.saved_file)

    def _query(self, setting):
        rc, out = self.run(cd.powercfg_query_cmd(setting), 15)
        return cd.parse_powercfg_query(out) if rc == 0 else None

    def _set(self, setting, ac, dc):
        cmds = cd.powercfg_set_cmds(setting, ac, dc)
        for c in cmds[:2]:
            rc, out = self.run(c, 15)
            if rc != 0:
                return False, out or f"exit code {rc}"
        return True, ""

    def apply_power(self, level):
        if not self.windows:
            return
        want = cd.power_plan_for(level, self.get_int("cap", 80), self.get_bool("use_policy", True), self.get_bool("allow_cap", False))
        saved = self._load_saved()
        touched = False
        for setting in [s for s in saved if s not in want]:              # no longer wanted: put the original back
            ok, err = self._set(setting, *saved[setting])
            self._log(f"Windows {setting}: restored to your original value" if ok else f"Windows {setting}: could not restore ({err})")
            if ok:
                del saved[setting]
                touched = True
        for setting, val in want.items():
            if setting in saved:
                continue
            cur = self._query(setting)
            if cur is None:
                self._log(f"Windows {setting}: not supported on this PC - skipped")
                continue
            saved[setting] = list(cur)
            self._save_saved(saved)                                      # remember the original BEFORE changing anything
            ok, err = self._set(setting, val, val)
            now = self._query(setting) if ok else None
            if ok and now == (val, val):
                self._log(f"Windows {setting}: requested {val} - confirmed applied")
                touched = True
            else:
                self._log(f"Windows {setting}: NOT applied ({err or 'Windows did not accept it - it may need administrator rights or be locked by your organization'})")
                self._set(setting, *cur)
                saved.pop(setting, None)
        if touched:
            self.run(cd.powercfg_set_cmds("syscoolpol", 0, 0)[2], 15)     # activate the scheme so the values take effect
        self._save_saved(saved)

    def recover(self):
        """The browser was closed or crashed while a setting was changed: put the original values back now."""
        saved = self._load_saved()
        if not saved or not self.windows:
            if not saved and os.path.exists(self.saved_file):
                os.remove(self.saved_file)
            return
        for setting, (ac, dc) in saved.items():
            ok, _e = self._set(setting, ac, dc)
            self._log(f"Windows {setting}: restored to your original value after an unexpected stop" if ok else
                      f"Windows {setting}: could not restore automatically")
        self.run(cd.powercfg_set_cmds("syscoolpol", 0, 0)[2], 15)
        self._save_saved({})

    # -- user-configured fan command
    def run_hook(self, level, wait=False, test=False):
        argv, err = cd.parse_hook(self.hook(level))
        if err:
            self._log(f"Fan command for {cd.LEVELS[level][0]}: {err}")
            return
        if not argv:
            return
        if not test and not self.get_bool("hooks_on", True):
            return
        argv = cd.render_hook(argv, level, self.snap.get("hot"))
        before = self._fan_reading()

        def work():
            rc, out = self.run(argv, 20)
            self.log_signal.emit(f"Fan command for {cd.LEVELS[level][0]}: exit code {rc}" + (f" - {out[:200]}" if out else ""))
            if rc == 0:
                self.pending_verify = (level, before, 0)
        if wait:
            work()
        else:
            threading.Thread(target=work, daemon=True).start()

    def _fan_reading(self):
        s = self.snap
        if s.get("fans"):
            return ("rpm", max(r for _n, r in s["fans"]))
        if s.get("gpu_fan_pct") is not None:
            return ("gpu%", s["gpu_fan_pct"])
        return None

    def check_verify(self, snap):
        """A fan command was sent: a few readings later, say honestly whether the fan speed visibly changed."""
        if not self.pending_verify:
            return
        level, before, n = self.pending_verify
        if n < 2:
            self.pending_verify = (level, before, n + 1)
            return
        self.pending_verify = None
        after = self._fan_reading()
        if before is None or after is None or before[0] != after[0]:
            self._log("Fan speed: this PC does not report a fan speed, so I cannot confirm whether the fan command had any effect.")
        elif after[1] > before[1]:
            self._log(f"Fan speed: rose from {before[1]:.0f} to {after[1]:.0f} {before[0]} - the fan command appears to work.")
        else:
            self._log(f"Fan speed: did NOT change ({before[1]:.0f} -> {after[1]:.0f} {before[0]}) - the fan command may not have worked.")

    def _log(self, msg):
        self.log.append(f"{cd.stamp(time.time())}  {msg}")
        del self.log[:-200]
        self.refreshed.emit()

    def capabilities(self):
        return cd.capabilities(self.seen_temp, self.snap.get("gpu_temp") is not None, self.seen_fan, self.windows,
                               bool(shutil.which("nvidia-smi")), self.hook_count())


# ========================================================================================== page
class CoolingPage(QWidget):
    def __init__(self, browser):
        super().__init__()
        self.b, self.m = browser, browser.cooling
        lay = QVBoxLayout(self)
        head = QLabel("Cooling")
        head.setStyleSheet("font-size:22px;font-weight:600;")
        lay.addWidget(head)
        note = QLabel("<b>What this can and cannot do:</b> a browser cannot set your fan speed by itself, and Windows has no universal "
                      "way to do it. When your PC runs hot, this reduces the browser's own work, asks Windows to spin the fans "
                      "<i>before</i> throttling the CPU, and can run a fan tool that <i>you</i> configure. Whether the fans really speed "
                      "up depends on your hardware - this page shows what your PC reports and never pretends.")
        note.setWordWrap(True)
        note.setTextFormat(Qt.TextFormat.RichText)
        lay.addWidget(note)
        self.level_lbl = QLabel()
        self.level_lbl.setStyleSheet("font-size:18px;font-weight:600;")
        lay.addWidget(self.level_lbl)
        self.bars = {}
        for key, label, hi in (("cpu", "CPU temperature", 110), ("gpu", "GPU temperature", 110), ("load", "CPU load", 100)):
            row = QHBoxLayout()
            name = QLabel(label)
            name.setMinimumWidth(130)
            row.addWidget(name)
            pb = QProgressBar()
            pb.setRange(0, hi)
            row.addWidget(pb, 1)
            val = QLabel("-")
            val.setMinimumWidth(190)
            row.addWidget(val)
            lay.addLayout(row)
            self.bars[key] = (pb, val)
        self.misc = QLabel()
        self.misc.setWordWrap(True)
        lay.addWidget(self.misc)
        row = QHBoxLayout()
        self.cb_auto = QCheckBox("Automatic cooling")
        self.cb_auto.toggled.connect(lambda on: self.m.set_auto(on))
        row.addWidget(self.cb_auto)
        self.btn_max = QPushButton("MAX COOLING")
        self.btn_max.setCheckable(True)
        self.btn_max.toggled.connect(lambda on: self.m.set_manual(3 if on else None))
        row.addWidget(self.btn_max)
        row.addStretch(1)
        lay.addLayout(row)
        row = QHBoxLayout()
        row.addWidget(QLabel("Start Level 1 / 2 / 3 at (°C):"))
        self.t = []
        for key in ("t1", "t2", "t3"):
            sp = QSpinBox()
            sp.setRange(40, 110)
            sp.editingFinished.connect(self.save_thresholds)
            row.addWidget(sp)
            self.t.append(sp)
        row.addStretch(1)
        lay.addLayout(row)
        self.opts = {}
        for key, text in (("limit_downloads", "Slow downloads (3 MB/s at Level 2, 1 MB/s at Level 3)"),
                          ("stop_speech", "Pause text-to-speech while hot (Level 2+)"),
                          ("pause_anim", "Pause page animations (Level 2+)"),
                          ("gpu_off", "Turn off GPU canvas / WebGL for new pages (Level 3)"),
                          ("use_policy", "Ask Windows for Active cooling - fans before throttling (Level 2+; Windows only)"),
                          ("allow_cap", "At Level 3 also cap the CPU speed (lower speed = less heat, slower PC)"),
                          ("hooks_on", "Run my fan commands (below) when the level changes")):
            cb = QCheckBox(text)
            cb.toggled.connect(lambda on, k=key: self.m.set_pref(k, bool(on)))
            lay.addWidget(cb)
            self.opts[key] = cb
        lay.addWidget(QLabel("Fan commands - one program with arguments; {level} and {temp} are filled in. Examples (check your tool's "
                             "own documentation): NBFC:  nbfc set --speed 80   |   a vendor utility's command-line switch."))
        self.hooks = []
        for lv in range(4):
            row = QHBoxLayout()
            lab = QLabel(["Back to normal", "Level 1", "Level 2", "Level 3"][lv])
            lab.setMinimumWidth(110)
            row.addWidget(lab)
            ed = QLineEdit()
            ed.setPlaceholderText("(no command)")
            ed.editingFinished.connect(lambda lv=lv: self.save_hook(lv))
            row.addWidget(ed, 1)
            b = QPushButton("Test")
            b.clicked.connect(lambda _=False, lv=lv: self.test_hook(lv))
            row.addWidget(b)
            lay.addLayout(row)
            self.hooks.append(ed)
        lay.addWidget(QLabel("What this PC reports:"))
        self.caps = QLabel()
        self.caps.setWordWrap(True)
        lay.addWidget(self.caps)
        lay.addWidget(QLabel("Log:"))
        self.logw = QListWidget()
        lay.addWidget(self.logw, 1)
        self._loading = False
        self.m.refreshed.connect(self.refresh)
        self.load()
        self.refresh()

    def load(self):
        self._loading = True
        m = self.m
        self.cb_auto.setChecked(m.auto_enabled)
        for sp, k in zip(self.t, ("t1", "t2", "t3")):
            sp.setValue(m.controller.cfg[k])
        for k, cb in self.opts.items():
            cb.setChecked(m.get_bool(k, k not in ("allow_cap",)))
        for lv, ed in enumerate(self.hooks):
            ed.setText(m.hook(lv))
        self._loading = False

    def save_thresholds(self):
        if not self._loading:
            self.m.set_thresholds(*[sp.value() for sp in self.t])
            self.load()

    def save_hook(self, lv):
        if self._loading:
            return
        text = self.hooks[lv].text().strip()
        if text == self.m.hook(lv):
            return
        argv, err = cd.parse_hook(text)
        if err:
            QMessageBox.warning(self, "Fan command", err)
            return
        if text and QMessageBox.question(
                self, "Fan command", "This program will be started automatically by the browser whenever the cooling level changes:\n\n"
                f"{text}\n\nOnly continue if you trust it. (Websites can never set or change this.)") != QMessageBox.StandardButton.Yes:
            self.hooks[lv].setText(self.m.hook(lv))
            return
        self.m.set_pref(f"hook/{lv}", text)

    def test_hook(self, lv):
        self.m.run_hook(lv, test=True)

    def refresh(self):
        m, s = self.m, self.m.snap
        name = cd.LEVELS[m.level][0]
        self.level_lbl.setText(f"Level {m.level}: {name} - {cd.LEVELS[m.level][1]}")
        for key, v, unit in (("cpu", s.get("cpu_temp"), " °C"), ("gpu", s.get("gpu_temp"), " °C"), ("load", s.get("load"), " %")):
            pb, lab = self.bars[key]
            pb.setValue(int(v) if v is not None else 0)
            lab.setText(f"{v:.0f}{unit}" if v is not None else "not reported")
        fans = ", ".join(f"{n}: {r} RPM" for n, r in s.get("fans", [])) or "not reported"
        gf = f"; GPU fan {s['gpu_fan_pct']:.0f}%" if s.get("gpu_fan_pct") is not None else ""
        pw = "" if s.get("ac") is None else f"; power: {'plugged in' if s['ac'] else 'battery'}" + (f" ({s['battery']}%)" if s.get("battery") is not None else "")
        self.misc.setText(f"Fans: {fans}{gf}{pw}<br>{cd.vendor_tip(s.get('vendor'), s.get('model'))}" if s else "Waiting for the first reading...")
        self.misc.setTextFormat(Qt.TextFormat.RichText)
        self.btn_max.blockSignals(True)
        self.btn_max.setChecked(m.manual == 3)
        self.btn_max.blockSignals(False)
        self.caps.setText("<br>".join(f"<b>{k}:</b> {v}" for k, v in m.capabilities()))
        self.caps.setTextFormat(Qt.TextFormat.RichText)
        if [self.logw.item(i).text() for i in range(self.logw.count())] != m.log[::-1]:
            self.logw.clear()
            self.logw.addItems(m.log[::-1])
