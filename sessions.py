"""Anonymous sessions for Simple Browser (the Qt side).

Every incognito window is an isolated 'session': its own off-the-record profile (own cookies, localStorage,
IndexedDB, cache, service workers - nothing shared with any other window and nothing written to disk).
This module adds: a time limit, an inactivity timeout, a 60-second warning, 'extend', 'end now',
'end ALL sessions', a cleanup report with a check that the profile was really destroyed, and the Sessions page.
"""
import time

from PyQt6 import sip
from PyQt6.QtCore import QEvent, QObject, QTimer, Qt, pyqtSignal
from PyQt6.QtWidgets import (QCheckBox, QHBoxLayout, QLabel, QListWidget, QListWidgetItem, QPushButton, QSpinBox,
                             QVBoxLayout, QWidget)

import sessiondata as sd

ACTIVITY = {QEvent.Type.MouseButtonPress, QEvent.Type.KeyPress, QEvent.Type.Wheel, QEvent.Type.MouseMove,
            QEvent.Type.TouchBegin}
EXTEND_MIN = 15


class SessionManager(QObject):
    changed = pyqtSignal()                # sessions opened / closed / ticked, or a report was added / confirmed

    def __init__(self, prefs):
        super().__init__()
        self.prefs = prefs
        self.wins, self.reports, self.counter = [], [], 0
        self.timer = QTimer(self)
        self.timer.timeout.connect(lambda: self.tick())
        self.timer.start(1000)
        from PyQt6.QtWidgets import QApplication
        QApplication.instance().installEventFilter(self)        # sees every click / key / scroll, in every window

    # ------------------------------------------------------------------ settings
    def _int(self, key, default=0):
        try:
            return max(0, int(self.prefs.value("sessions/" + key, default)))
        except (TypeError, ValueError):
            return default

    @property
    def expire_min(self):
        return self._int("expire_min")

    @property
    def idle_min(self):
        return self._int("idle_min")

    @property
    def temp_downloads(self):
        return self.prefs.value("sessions/temp_downloads", False, type=bool)

    @property
    def clear_on_exit(self):
        return self.prefs.value("sessions/clear_on_exit", False, type=bool)

    def set_value(self, key, value):
        self.prefs.setValue("sessions/" + key, value)
        self.changed.emit()

    # ------------------------------------------------------------------ registry
    def register(self, win):
        self.counter += 1
        now = time.time()
        ident = {"name": f"Session {self.counter}", "started": now, "last_active": now, "extra": 0,
                 "warned": False, "pages": 0}
        self.wins.append(win)
        self.changed.emit()
        return ident

    def forget(self, win):
        if win in self.wins:
            self.wins.remove(win)

    def eventFilter(self, obj, ev):
        if ev.type() in ACTIVITY and isinstance(obj, QWidget):
            ident = getattr(obj.window(), "identity", None)
            if ident is not None:
                ident["last_active"] = time.time()
        return False

    # ------------------------------------------------------------------ the clock
    def state_of(self, win, now):
        i = win.identity
        return sd.session_state(now, i["started"], i["last_active"], self.expire_min, self.idle_min, i["extra"])

    def tick(self, now=None):
        now = time.time() if now is None else now
        for win in list(self.wins):
            state, reason, left = self.state_of(win, now)
            i = win.identity
            win.update_session_label(state, reason, left, now - i["last_active"])
            if state == "expired":
                self.end(win, f"{reason} reached")
            elif state == "warn" and not i["warned"]:
                i["warned"] = True
                win.statusBar().showMessage(f"{i['name']} ends in {left} s ({reason}). "
                                            f"Privacy > Extend this session keeps it open.", 15000)
                win.alert_session()
            elif state == "ok":
                i["warned"] = False
        if self.wins:
            self.changed.emit()

    def extend(self, win, minutes=EXTEND_MIN):
        i = win.identity
        i["extra"] += minutes * 60
        i["last_active"] = time.time()
        i["warned"] = False
        win.statusBar().showMessage(f"{i['name']} extended by {minutes} minutes", 5000)
        self.tick()

    def end(self, win, reason):
        win.end_reason = reason
        win.close()                                   # closeEvent -> finish_session() -> add_report()

    def end_all(self, reason="ended by you"):
        n = len(self.wins)
        for win in list(self.wins):
            self.end(win, reason)
        return n

    # ------------------------------------------------------------------ cleanup reports
    def add_report(self, rep, profile):
        self.reports.insert(0, rep)
        del self.reports[50:]
        QTimer.singleShot(7000, lambda: self._verify(rep, profile))
        self.changed.emit()

    def _verify(self, rep, profile):
        try:
            rep["destroyed"] = bool(sip.isdeleted(profile))
        except Exception:
            rep["destroyed"] = False
        self.changed.emit()


# ===================================================================== the Sessions page
class SessionsPage(QWidget):
    def __init__(self, browser):
        super().__init__()
        self.b = browser
        self.m = browser.sessions
        lay = QVBoxLayout(self)
        head = QLabel("Anonymous sessions")
        head.setStyleSheet("font-size:22px;font-weight:600;")
        lay.addWidget(head)
        info = QLabel("Every incognito window is its own isolated session: separate cookies, storage, cache and logins, "
                      "nothing shared with your normal windows or other sessions, nothing written to disk. "
                      "Below you can make sessions end by themselves.")
        info.setWordWrap(True)
        lay.addWidget(info)

        def spin_row(text, key, suffix):
            row = QHBoxLayout()
            row.addWidget(QLabel(text))
            sp = QSpinBox()
            sp.setRange(0, 1440)
            sp.setSuffix(suffix)
            sp.setSpecialValueText("never")
            sp.setValue(self.m._int(key))
            sp.valueChanged.connect(lambda v, k=key: self.m.set_value(k, v))
            row.addWidget(sp)
            row.addStretch(1)
            lay.addLayout(row)
            return sp
        self.sp_expire = spin_row("End every session automatically after:", "expire_min", " min")
        self.sp_idle = spin_row("End a session after no activity for:", "idle_min", " min")
        self.cb_tmp = QCheckBox("Keep downloads from sessions in a temporary folder that is erased when the session ends")
        self.cb_tmp.setChecked(self.m.temp_downloads)
        self.cb_tmp.toggled.connect(lambda on: self.m.set_value("temp_downloads", bool(on)))
        lay.addWidget(self.cb_tmp)
        self.cb_exit = QCheckBox("Clear cookies and cache of normal windows when the browser closes")
        self.cb_exit.setChecked(self.m.clear_on_exit)
        self.cb_exit.toggled.connect(lambda on: self.m.set_value("clear_on_exit", bool(on)))
        lay.addWidget(self.cb_exit)

        lay.addWidget(QLabel("Open sessions:"))
        self.lst = QListWidget()
        self.lst.setMaximumHeight(150)
        lay.addWidget(self.lst)
        row = QHBoxLayout()
        for text, fn in (("New anonymous session", lambda: self.b.new_incognito()),
                         ("Go to", self.go_to), (f"Extend +{EXTEND_MIN} min", self.extend), ("End selected", self.end_one),
                         ("End ALL sessions", lambda: self.m.end_all("ended by you"))):
            btn = QPushButton(text)
            btn.clicked.connect(lambda _=False, f=fn: f())
            row.addWidget(btn)
        row.addStretch(1)
        lay.addLayout(row)

        lay.addWidget(QLabel("Cleanup reports (kept in memory only, never saved; they contain no web addresses):"))
        self.rep = QListWidget()
        lay.addWidget(self.rep, 1)
        self.items = {}
        self.m.changed.connect(self.refresh)
        self.refresh()

    def selected(self):
        it = self.lst.currentItem()
        name = it.data(Qt.ItemDataRole.UserRole) if it else None
        for w in self.m.wins:
            if w.identity["name"] == name:
                return w
        return None

    def go_to(self):
        w = self.selected()
        if w:
            w.raise_()
            w.activateWindow()

    def extend(self):
        w = self.selected()
        if w:
            self.m.extend(w)

    def end_one(self):
        w = self.selected()
        if w:
            self.m.end(w, "ended by you")

    def refresh(self):
        now = time.time()
        live = {w.identity["name"]: w for w in self.m.wins}
        for name in [n for n in self.items if n not in live]:           # sessions that are gone
            self.lst.takeItem(self.lst.row(self.items.pop(name)))
        for name, w in live.items():
            i = w.identity
            state, reason, left = self.m.state_of(w, now)
            text = f"{name}   open {sd.fmt_dur(now - i['started'])}   idle {sd.fmt_dur(now - i['last_active'])}   " + \
                   (f"ends in {sd.fmt_dur(left)} ({reason})" if left is not None else "no time limit")
            if name not in self.items:
                it = QListWidgetItem(self.lst)
                it.setData(Qt.ItemDataRole.UserRole, name)
                self.items[name] = it
            self.items[name].setText(text)
        texts = [sd.report_text(r) for r in self.m.reports] or ["(no sessions have ended yet)"]
        if [self.rep.item(k).text() for k in range(self.rep.count())] != texts:
            self.rep.clear()
            for t in texts:
                self.rep.addItem(t)
