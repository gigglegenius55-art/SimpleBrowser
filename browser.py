"""
Simple Browser - Brave Search default, bookmarks, history, session restore,
reopen closed tab and a full downloads manager.

Install:  pip install PyQt6 PyQt6-WebEngine
Run:      python browser.py
"""
import json
import os
import secrets
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import uuid
from datetime import datetime, timedelta
from urllib.parse import quote_plus

import engines
import fastdl
from locationprivacy.manager import MODE_LABELS, MODES, LocationPrivacyManager
from locationprivacy.ui import LocationController, LocationPage

import netproxy
import popupguard
import sessiondata
import themedata
import anondata
import trackdata
import voicedata
import voicejs

# Chromium performance flags (must be set before Qt starts)
PROXY = netproxy.ProxyConfig.load()        # VPN / proxy settings are read before the web engine starts
_early_settings = __import__("PyQt6.QtCore", fromlist=["QSettings"]).QSettings("SimpleBrowser", "SimpleBrowser")
import gateway as _gateway
GATEWAY = None                                  # the country gateway: ONE local SOCKS5 address the browser always uses (see gateway.py)
if _early_settings.value("gateway/enabled", False, type=bool):
    GATEWAY = _gateway.Gateway()
    try:
        _gw_port = int(_early_settings.value("gateway/port", 0) or 0)
    except (TypeError, ValueError):
        _gw_port = 0
    GATEWAY.start(_gw_port)                     # same port every time when it is free
    _early_settings.setValue("gateway/port", GATEWAY.port)
    PROXY = netproxy.ProxyConfig(mode="manual", scheme="socks5", host="127.0.0.1", port=GATEWAY.port)
_doh_features, _doh_flags = anondata.doh_flags(_early_settings, PROXY.active)      # secure DNS (opt-in)
DOH_ACTIVE = bool(_doh_features)
_net_flags = [
    "--disable-quic",
] if PROXY.active else [
    "--enable-quic",
    "--quic-version=h3",
]
_speculative_features = [] if PROXY.active else [
    "SpeculativePreconnect",
    "Prerender2",
    "NavigationPredictor",
    "LightweightNoStatePrefetch",
]
os.environ["QTWEBENGINE_CHROMIUM_FLAGS"] = " ".join(filter(None, [os.environ.get("QTWEBENGINE_CHROMIUM_FLAGS", "")] + [
    "--enable-gpu-rasterization",
    "--ignore-gpu-blocklist",
    "--enable-zero-copy",
    "--enable-native-gpu-memory-buffers",
    "--num-raster-threads=4",
    "--v8-cache-options=code",
    "--js-flags=--max-old-space-size=256",
    "--renderer-process-limit=3",
    "--default-tile-width=512",
    "--default-tile-height=512",
    "--enable-gpu-memory-buffer-video-frames",
    "--disable-background-networking",
    "--autoplay-policy=no-user-gesture-required",
    "--use-gl=angle",
    "--enable-proprietary-codecs",
] + _net_flags + [
    "--enable-features=" + ",".join([
        "ParallelDownloading",
        "BackForwardCache",
        "PaintHolding",
        "AsyncSpellChecking",
        "CompositeAfterPaint",
        "ScrollUnification",
        "MediaEngagementBypassAutoplayPolicies",
        "UnifiedAutoplay",
        "NetworkServiceInProcess2",
        "CacheInlineScriptCode",
        "V8OptimizeJavascript",
    ] + _speculative_features + _doh_features),
] + PROXY.chromium_flags() + _doh_flags
  + anondata.chromium_flags(_early_settings, PROXY.active)))

import anonmode                                  # (after the flags above: it loads the web engine)
import inspector
import cool
import contentfilter
import adfilter
import privdata
import guarddata
import filterlists
import reader
import tzspoof
import countries
import ytblock
import sessions
import voice
import devtools
import extensions
if _early_settings.value("devtools/remote_debugging", False, type=bool):
    _dbg_port = max(1024, min(65535, int(_early_settings.value("devtools/remote_port", 9222) or 9222)))
    os.environ["QTWEBENGINE_REMOTE_DEBUGGING"] = str(_dbg_port)

# ── suppress harmless Chromium DevTools connection-reset noise ────────────────
import sys as _sys, threading as _threading
def _quiet_excepthook(exc_type, exc_val, tb):
    """Filter out WinError 10054 (connection forcibly reset) which Chromium's
    internal DevTools HTTP server triggers on every tab close on Windows.
    Everything else goes to the normal handler."""
    if exc_type is ConnectionResetError:
        return
    _orig_excepthook(exc_type, exc_val, tb)
_orig_excepthook = _sys.excepthook
_sys.excepthook = _quiet_excepthook

def _quiet_thread_excepthook(args):
    if args.exc_type is ConnectionResetError or args.exc_type is BrokenPipeError:
        return
    _orig_thread_excepthook(args)
_orig_thread_excepthook = _threading.excepthook
_threading.excepthook = _quiet_thread_excepthook
# ─────────────────────────────────────────────────────────────────────────────

import featuresui
import mediactl
import mediaviewer
import startpage
import themes
import themesui
import iconset
from PyQt6.QtCore import (
    QFileInfo, QObject, QProcess, QRectF, QSettings, QSize, QStandardPaths, Qt, QTimer, QUrl,
    pyqtSignal,
)
from PyQt6.QtGui import (
    QAction, QActionGroup, QBrush, QColor, QDesktopServices, QIcon, QKeySequence, QLinearGradient,
    QCursor, QPainter, QPainterPath, QPixmap, QShortcut,
)
from PyQt6.QtWebEngineCore import (
    QWebEngineDownloadRequest, QWebEnginePage, QWebEngineProfile, QWebEngineScript, QWebEngineSettings,
    QWebEngineUrlRequestInterceptor,
)
try:                                   # Qt 6.8+ permission API
    from PyQt6.QtWebEngineCore import QWebEnginePermission
except ImportError:
    QWebEnginePermission = None
from PyQt6.QtWebEngineWidgets import QWebEngineView
from PyQt6.QtWidgets import (
    QApplication, QFileDialog, QFileIconProvider, QFrame, QHBoxLayout, QInputDialog,
    QLabel, QLineEdit, QListWidget, QListWidgetItem, QMainWindow, QMenu, QMessageBox,
    QPushButton, QScrollArea, QTabWidget, QToolBar, QToolButton, QVBoxLayout, QWidget,
)

HOME_URL = "https://search.brave.com"
SEARCH_URL = "https://search.brave.com/search?q="
SEARCH_SUFFIX = ""          # text after the query (only used by custom search URLs)
EYE_ON, EYE_OFF = "\U0001F441", "\U0001FAE5"      # visible / invisible
PRIVATE_TITLE = "\u25CF Private Tab"
DATA_DIR = os.path.join(os.environ.get("APPDATA") or os.path.expanduser("~"), "SimpleBrowser")
os.makedirs(DATA_DIR, exist_ok=True)
HERE = os.path.dirname(os.path.abspath(__file__))
COOLING = None
SHIELDS = None            # ShieldsManager (one for the whole app)
ROUTER = None             # countries.CountryRouter (only when the country gateway is on)
VOICE = None              # voice manager (one for the whole app)
SESSIONS = None           # anonymous-session manager (one for the whole app)


# ----------------------------------------------------------------- helpers
def set_engine(search, suffix, home):
    """Switch the search engine used by the address bar and the Home button."""
    global SEARCH_URL, SEARCH_SUFFIX, HOME_URL
    SEARCH_URL, SEARCH_SUFFIX, HOME_URL = search, suffix, home


def to_url(text: str) -> QUrl:
    """Turn address-bar text into a URL, or a search for the chosen engine."""
    text = text.strip()
    if not text:
        return QUrl(HOME_URL)
    if "://" in text:
        return QUrl(text)
    if " " not in text and ("." in text or text.startswith("localhost")):
        return QUrl("https://" + text)
    return QUrl(SEARCH_URL + quote_plus(text) + SEARCH_SUFFIX)


def fmt_size(n):
    n = float(max(n, 0))
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024 or unit == "GB":
            return f"{n:.0f} {unit}" if unit == "B" else f"{n:.1f} {unit}"
        n /= 1024


def fmt_dur(s):
    s = int(s)
    if s < 60:
        return f"{s}s"
    if s < 3600:
        return f"{s // 60}m {s % 60:02d}s"
    return f"{s // 3600}h {(s % 3600) // 60:02d}m"


def open_folder(path, folder):
    """Open Explorer with the file selected (falls back to just the folder)."""
    if os.name == "nt" and os.path.exists(path):
        subprocess.Popen(["explorer", "/select,", os.path.normpath(path)])
    else:
        QDesktopServices.openUrl(QUrl.fromLocalFile(folder))


class Store:
    """Tiny JSON file with debounced saving."""

    def __init__(self, name, default, persist=True):
        self.persist = persist          # False = lives in memory only (incognito)
        self.path = os.path.join(DATA_DIR, name)
        self.data = default
        try:
            if persist:
                with open(self.path, encoding="utf-8") as f:
                    self.data = json.load(f)
        except Exception:
            pass
        self.timer = QTimer()
        self.timer.setSingleShot(True)
        self.timer.timeout.connect(self.save)

    def touch(self):
        self.timer.start(1500)

    def save(self):
        if not self.persist:
            return
        try:
            tmp = self.path + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(self.data, f, ensure_ascii=False)
            os.replace(tmp, self.path)
        except OSError:
            pass


# ---------------------------------------------------------------- ad block
BLOCKED = trackdata.ADS                   # the original built-in advertising list (more categories live in trackdata)


class AdBlocker(QWebEngineUrlRequestInterceptor):
    def __init__(self):
        super().__init__()
        self.enabled = True
        self.anon = None                 # the window's Anonymous Mode policy (set by Browser)
        self.trackers = None             # trackdata.TrackerList: ads / analytics / social / your lists
        self.monitor = None              # trackdata.ConnectionMonitor: which third parties each page contacted
        self.shields = None              # contentfilter.ShieldsManager: filter lists, redirects, DNT (set by Browser)

    def interceptRequest(self, info):
        try:
            url = info.requestUrl()
            scheme = url.scheme().lower()
            if scheme not in ("http", "https", "ws", "wss"):
                return
            host = url.host().lower()
            if not host or host.endswith(".sb.invalid"):
                return
            fp = info.firstPartyUrl().host().lower()          # the page the request belongs to
            a = self.anon
            over = a.tracker_override(fp) if (a is not None and fp) else None
            active = self.enabled if over is None else over   # a site can allow / force tracker blocking
            sh = self.shields
            if sh is not None and sh.intercept(info, fp, active):
                return                                        # blocked / redirected by the filter lists
            tl = self.trackers
            if tl is not None:
                cat = tl.match(host) if active else None
                if self.monitor is not None and fp and fp != host:
                    self.monitor.record(fp, host, cat or tl.classify(host), bool(cat))
                if cat:
                    info.block(True)
                    return
        except Exception:
            pass
        if self.anon is not None:
            self.anon.intercept(info)


# --------------------------------------------------------------- downloads
class Entry:
    """One download (live or loaded from history)."""

    def __init__(self):
        self.item = None
        self.name = ""
        self.folder = ""
        self.url = ""
        self.mime = ""
        self.total = 0
        self.received = 0
        self.started = datetime.now()
        self.finished = None
        self.state = "active"       # active | paused | done | cancelled | failed
        self.reason = ""
        self.speed = 0.0            # bytes / second (smoothed)
        self.last_bytes = 0
        self.last_t = time.monotonic()
        self.dirty = True
        self.seg = None          # fastdl.SegDownload (multi-connection)
        self.tmp = ""
        self.sidecar = ""
        self.conns = 0

    @property
    def path(self):
        return os.path.join(self.folder, self.name)

    @property
    def active(self):
        return self.state in ("active", "paused")

    def eta(self):
        if self.state == "active" and self.total > 0 and self.speed > 1:
            return max(0.0, (self.total - self.received) / self.speed)
        return None

    def to_dict(self):
        return {
            "name": self.name, "folder": self.folder, "url": self.url,
            "mime": self.mime, "total": self.total, "received": self.received,
            "started": self.started.isoformat(),
            "finished": self.finished.isoformat() if self.finished else None,
            "state": ("paused" if self.tmp else "cancelled") if self.active else self.state,
            "reason": self.reason, "tmp": self.tmp, "sidecar": self.sidecar,
            "conns": self.conns,
        }

    @staticmethod
    def from_dict(d):
        e = Entry()
        e.name, e.folder, e.url = d["name"], d["folder"], d["url"]
        e.mime, e.total, e.received = d.get("mime", ""), d.get("total", 0), d.get("received", 0)
        e.started = datetime.fromisoformat(d["started"])
        e.finished = datetime.fromisoformat(d["finished"]) if d.get("finished") else None
        e.state, e.reason = d.get("state", "done"), d.get("reason", "")
        e.tmp, e.sidecar, e.conns = d.get("tmp", ""), d.get("sidecar", ""), d.get("conns", 0)
        if e.state == "paused" and not (e.tmp and os.path.exists(e.tmp) and os.path.exists(e.sidecar)):
            e.state = "cancelled"
        return e


class DownloadManager(QObject):
    changed = pyqtSignal()

    def __init__(self, persist=True):
        super().__init__()
        self.store = Store("downloads.json", [], persist)
        self.entries = []
        for d in self.store.data:
            try:
                self.entries.append(Entry.from_dict(d))
            except Exception:
                pass
        self.make_headers = None      # set by Browser (adds cookies)
        self.view_cb = None           # set by Browser: open a finished file in the media viewer
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.tick)
        self.timer.start(500)

    def add(self, item, folder, name):
        e = Entry()
        e.item, e.folder, e.name = item, folder, name
        e.url = item.url().toString()
        e.mime = item.mimeType()
        e.total = max(0, item.totalBytes())
        item.stateChanged.connect(lambda state, e=e: self.on_state(e, state))
        self.entries.insert(0, e)
        self.changed.emit()
        return e

    def on_state(self, e, state):
        S = QWebEngineDownloadRequest.DownloadState
        item = e.item
        if state == S.DownloadCompleted:
            e.state = "done"
            if item is not None:
                e.received = item.receivedBytes()
                e.total = item.totalBytes() if item.totalBytes() > 0 else e.received
            e.finished = datetime.now()
            e.speed, e.item = 0.0, None
        elif state == S.DownloadCancelled:
            e.state, e.speed, e.item = "cancelled", 0.0, None
        elif state == S.DownloadInterrupted:
            e.state = "failed"
            e.reason = item.interruptReasonString() if item is not None else ""
            e.speed, e.item = 0.0, None
        e.dirty = True
        self.save()
        self.changed.emit()

    def add_seg(self, dl, folder, name, url, mime, conns):
        e = Entry()
        e.seg, e.folder, e.name, e.url, e.mime = dl, folder, name, url, mime
        e.total, e.tmp, e.sidecar, e.conns = dl.total, dl.tmp, dl.sidecar, conns
        self.entries.insert(0, e)
        dl.start()
        self.save()
        self.changed.emit()
        return e

    @staticmethod
    def update_speed(e, recv, now):
        dt = now - e.last_t
        if dt > 0:
            inst = (recv - e.last_bytes) / dt
            e.speed = inst if e.speed == 0 else 0.7 * e.speed + 0.3 * inst
        e.last_bytes, e.last_t, e.received = recv, now, recv

    def tick(self):
        any_live = False
        now = time.monotonic()
        for e in self.entries:
            if e.seg is not None and e.state == "active":      # multi-connection download
                dl = e.seg
                if dl.state == "done":
                    e.state, e.finished, e.speed = "done", datetime.now(), 0.0
                    e.received = e.total = dl.total
                    e.seg, e.tmp = None, ""
                    self.save()
                elif dl.state == "failed":
                    e.state, e.reason, e.speed = "paused", dl.error or "connection lost", 0.0
                    self.save()
                else:
                    self.update_speed(e, dl.received(), now)
                    # also pull the engine-side speed (more accurate: measured in the hot loop)
                    if dl.speed() > 0:
                        e.speed = 0.5 * e.speed + 0.5 * dl.speed()
                    e.total = dl.total
                    e.conns = len([t for t in dl.threads if t.is_alive()])
                    e.segs_done = sum(1 for seg in dl.segs if seg[2] > seg[1])
                    e.segs_total = len(dl.segs)
                    dl.save_sidecar()
                e.dirty = True
                any_live = True
                continue
            if e.item is None:
                continue
            try:                                                # normal browser download
                item = e.item
                if item.isPaused():
                    e.state, e.speed = "paused", 0.0
                elif e.state == "paused":
                    e.state = "active"
                recv = item.receivedBytes()
                if e.state == "active":
                    self.update_speed(e, recv, now)
                else:
                    e.last_bytes, e.last_t, e.received = recv, now, recv
                e.total = max(item.totalBytes(), 0)
                e.dirty = True
                any_live = True
            except RuntimeError:
                e.item, e.state = None, "failed"
        if any_live:
            self.changed.emit()

    def toggle_pause(self, e):
        if e.state == "paused":
            self.resume(e)
        elif e.active:
            self.pause(e)

    def pause(self, e):
        if e.seg is not None:
            e.seg.pause()
            e.state, e.speed = "paused", 0.0
        elif e.item is not None:
            try:
                e.item.pause()
            except RuntimeError:
                pass
        e.dirty = True
        self.changed.emit()

    def resume(self, e):
        if e.tmp:
            try:
                if e.seg is None:                # loaded from a previous session
                    meta = fastdl.read_sidecar(e.sidecar)
                    headers = self.make_headers(meta["url"], meta.get("static", {}))
                    e.seg = fastdl.SegDownload.from_sidecar(e.sidecar, e.tmp, e.path, headers)
                else:                            # refresh cookies
                    e.seg.headers = self.make_headers(e.seg.url, {
                        k: v for k, v in e.seg.headers.items() if k.lower() not in ("cookie", "range")})
            except Exception as ex:
                e.state, e.reason = "failed", f"cannot resume: {ex}"
                e.dirty = True
                self.changed.emit()
                return
            e.state, e.reason, e.speed = "active", "", 0.0
            e.last_t, e.last_bytes = time.monotonic(), e.seg.received()
            e.seg.start()
        elif e.item is not None:
            try:
                e.item.resume()
            except RuntimeError:
                pass
        e.dirty = True
        self.save()
        self.changed.emit()

    def cancel(self, e):
        if e.seg is not None:
            e.seg.cancel()
            e.seg = None
        elif e.tmp:
            for p in (e.tmp, e.sidecar):
                try:
                    os.remove(p)
                except OSError:
                    pass
        elif e.item is not None:
            try:
                e.item.cancel()                  # state is updated by stateChanged
            except RuntimeError:
                pass
            return
        e.state, e.speed, e.tmp = "cancelled", 0.0, ""
        e.dirty = True
        self.save()
        self.changed.emit()

    def remove(self, e):
        if e.active:
            self.cancel(e)
        if e in self.entries:
            self.entries.remove(e)
        self.save()
        self.changed.emit()

    def clear_finished(self):
        self.entries = [e for e in self.entries if e.active]
        self.save()
        self.changed.emit()

    def shutdown(self):
        for e in self.entries:
            if e.seg is not None and e.state in ("active", "paused"):
                e.seg.pause()                    # saves progress so it can resume next launch
        self.save()
        self.store.save()

    def save(self):
        self.store.data = [e.to_dict() for e in self.entries[:200]]
        self.store.touch()


RAINBOW = [(0.0, "#ff3b30"), (0.17, "#ff9500"), (0.33, "#ffd60a"), (0.5, "#34c759"),
           (0.67, "#32ade6"), (0.83, "#5e5ce6"), (1.0, "#bf5af2")]


class RainbowBar(QWidget):
    def __init__(self):
        super().__init__()
        self.setFixedHeight(14)
        self.value, self.indeterminate, self.faded = 0.0, False, False
        self.ranges = None

    def set_state(self, value, indeterminate=False, faded=False, ranges=None):
        self.value, self.indeterminate, self.faded, self.ranges = value, indeterminate, faded, ranges
        self.update()

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(Qt.PenStyle.NoPen)
        w, h = float(self.width()), float(self.height())
        p.setBrush(QColor(128, 128, 128, 55))
        p.drawRoundedRect(QRectF(0, 0, w, h), h / 2, h / 2)
        if self.ranges:
            spans = [(a, b) for a, b in self.ranges if b > a]
        else:
            frac = 1.0 if self.indeterminate else max(0.0, min(1.0, self.value))
            spans = [(0.0, frac)] if frac > 0 else []
        if spans:
            grad = QLinearGradient(0, 0, w, 0)
            for pos, col in RAINBOW:
                grad.setColorAt(pos, QColor(col))
            p.setOpacity(0.35 if (self.faded or self.indeterminate) else 1.0)
            p.setBrush(QBrush(grad))
            if self.ranges:      # one growing stripe per connection
                clip = QPainterPath()
                clip.addRoundedRect(QRectF(0, 0, w, h), h / 2, h / 2)
                p.setClipPath(clip)
                for a, b in spans:
                    p.drawRect(QRectF(a * w, 0, max((b - a) * w, 1.0), h))
            else:
                p.drawRoundedRect(QRectF(0, 0, max(spans[0][1] * w, h), h), h / 2, h / 2)
        p.end()

class DownloadCard(QFrame):
    def __init__(self, e, mgr):
        super().__init__()
        self.e, self.mgr = e, mgr
        self._icon_state = None
        self.setObjectName("card")
        self.setStyleSheet("QFrame#card{border:1px solid rgba(128,128,128,90);border-radius:10px;}"
                           "QLabel#sub{color:gray;}")
        row = QHBoxLayout(self)
        self.icon = QLabel()
        self.icon.setFixedSize(48, 48)
        self.icon.setAlignment(Qt.AlignmentFlag.AlignCenter)
        row.addWidget(self.icon, 0, Qt.AlignmentFlag.AlignTop)

        col = QVBoxLayout()
        row.addLayout(col, 1)
        self.title = QLabel()
        self.title.setStyleSheet("font-size:14px;font-weight:600;")
        self.title.setWordWrap(True)
        self.desc = QLabel()
        self.desc.setObjectName("sub")
        self.desc.setWordWrap(True)
        self.bar = RainbowBar()
        self.status = QLabel()
        self.times = QLabel()
        self.times.setObjectName("sub")
        for w in (self.title, self.desc, self.bar, self.status, self.times):
            col.addWidget(w)

        btns = QHBoxLayout()
        self.b_pause = QPushButton("Pause")
        self.b_cancel = QPushButton("Cancel")
        self.b_open = QPushButton("Open file")
        self.b_view = QPushButton("View")
        self.b_view.setToolTip("Open in the built-in media viewer")
        self.b_folder = QPushButton("Open folder")
        self.b_remove = QPushButton("Remove")
        self.b_pause.clicked.connect(self.on_pause)
        self.b_cancel.clicked.connect(self.on_cancel)
        self.b_open.clicked.connect(lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(self.e.path)))
        self.b_view.clicked.connect(lambda: self.mgr.view_cb and self.mgr.view_cb(self.e.path))
        self.b_folder.clicked.connect(lambda: open_folder(self.e.path, self.e.folder))
        self.b_remove.clicked.connect(lambda: self.mgr.remove(self.e))
        for b in (self.b_pause, self.b_cancel, self.b_open, self.b_view, self.b_folder, self.b_remove):
            btns.addWidget(b)
        btns.addStretch(1)
        col.addLayout(btns)
        self.update_view()

    def on_pause(self):
        self.mgr.toggle_pause(self.e)

    def on_cancel(self):
        self.mgr.cancel(self.e)

    def update_view(self):
        e = self.e
        self.title.setText(e.name)
        parts = [QUrl(e.url).host() or "unknown source"]
        if e.mime:
            parts.append(e.mime)
        if e.total > 0:
            parts.append(fmt_size(e.total))
        if e.conns > 1:
            parts.append(f"{e.conns} connections")
        self.desc.setText("From " + "  ·  ".join(parts))

        if self._icon_state != e.state:
            self._icon_state = e.state
            pm = QFileIconProvider().icon(QFileInfo(e.path)).pixmap(40, 40)
            if pm.isNull():
                self.icon.setText("📄")
            else:
                self.icon.setPixmap(pm)

        pct = (e.received / e.total) if e.total > 0 else 0.0
        started = e.started.strftime("%d %b %Y, %H:%M:%S")
        times = f"Started: {started}"
        if e.active:
            ranges = None
            if e.seg is not None and e.total > 0:
                ranges = [(s[0] / e.total, min(s[2], s[1] + 1) / e.total) for s in e.seg.segs]
            self.bar.set_state(pct, indeterminate=e.total <= 0, ranges=ranges)
            head = (f"{pct * 100:.0f}%  ·  {fmt_size(e.received)} of {fmt_size(e.total)}"
                    if e.total > 0 else f"{fmt_size(e.received)} downloaded")
            if e.state == "paused":
                text = head + "  ·  Paused" + (f"  ·  {e.reason}" if e.reason else "")
            else:
                live_c = getattr(e, "conns", 0)
                segs_d = getattr(e, "segs_done", 0)
                segs_t = getattr(e, "segs_total", 1)
                spd_mb = e.speed / 1048576
                spd_mbps = e.speed * 8 / 1e6
                eta_s = e.eta()
                eta_str = (f"  ·  ETA {fmt_dur(eta_s)}" if eta_s and eta_s < 86400 else "")
                conn_str = f"  ·  {live_c} live / {segs_t} segments" if segs_t > 1 else ""
                text = f"{head}  ·  {spd_mbps:.1f} Mbps ({spd_mb:.2f} MB/s){eta_str}{conn_str}"
                eta = e.eta()
                if eta is not None:
                    text += f"  ·  {fmt_dur(eta)} left"
                    times += f"  ·  Est. finish: {(datetime.now() + timedelta(seconds=eta)):%H:%M:%S}"
            self.status.setText(text)
        elif e.state == "done":
            self.bar.set_state(1.0)
            dur = max(0.5, (e.finished - e.started).total_seconds()) if e.finished else 0.5
            avg = e.total * 8 / 1e6 / dur
            missing = "" if os.path.exists(e.path) else "  ·  (file moved or deleted)"
            self.status.setText(f"Completed  ·  {fmt_size(e.total)}  ·  avg {avg:.1f} Mbps{missing}")
            if e.finished:
                times += f"  ·  Finished: {e.finished:%H:%M:%S}  ·  took {fmt_dur(dur)}"
        else:
            self.bar.set_state(pct, faded=True)
            if e.state == "cancelled":
                self.status.setText(f"Cancelled  ·  {fmt_size(e.received)} downloaded")
            else:
                self.status.setText(f"Failed  ·  {e.reason or 'interrupted'}")
        self.times.setText(times)

        self.b_pause.setVisible(e.active)
        self.b_pause.setText("Resume" if e.state == "paused" else "Pause")
        self.b_cancel.setVisible(e.active)
        self.b_open.setVisible(e.state == "done" and os.path.exists(e.path))
        self.b_view.setVisible(e.state == "done" and os.path.exists(e.path) and mediaviewer.is_media(e.path))
        self.b_remove.setVisible(not e.active)


class DownloadsPage(QWidget):
    def __init__(self, mgr, browser):
        super().__init__()
        self.mgr, self.browser = mgr, browser
        self.cards, self.order = {}, []
        lay = QVBoxLayout(self)

        top = QHBoxLayout()
        head = QLabel("Downloads")
        head.setStyleSheet("font-size:22px;font-weight:600;")
        top.addWidget(head)
        top.addStretch(1)
        b_change = QPushButton("Change folder…")
        b_open = QPushButton("Open folder")
        b_clear = QPushButton("Clear finished")
        b_change.clicked.connect(browser.change_download_dir)
        b_open.clicked.connect(lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(browser.download_dir())))
        b_clear.clicked.connect(mgr.clear_finished)
        for b in (b_change, b_open, b_clear):
            top.addWidget(b)
        lay.addLayout(top)

        self.folder_lbl = QLabel()
        self.folder_lbl.setStyleSheet("color:gray;")
        lay.addWidget(self.folder_lbl)

        self.empty = QLabel("No downloads yet.")
        self.empty.setStyleSheet("color:gray;padding:20px;")
        lay.addWidget(self.empty)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        inner = QWidget()
        self.vbox = QVBoxLayout(inner)
        scroll.setWidget(inner)
        lay.addWidget(scroll, 1)

        mgr.changed.connect(self.sync)
        self.refresh()

    def refresh(self):
        self.folder_lbl.setText(f"Saving to: {self.browser.download_dir()}"
                                + ("   (asking each time)" if self.browser.ask_save() else ""))
        self.sync()

    def sync(self):
        entries = self.mgr.entries
        if entries != self.order:
            for e in list(self.cards):
                if e not in entries:
                    self.cards.pop(e).deleteLater()
            for e in entries:
                if e not in self.cards:
                    self.cards[e] = DownloadCard(e, self.mgr)
            while self.vbox.count():
                w = self.vbox.takeAt(0).widget()
                if w:
                    w.setParent(None)
            for e in entries:
                self.vbox.addWidget(self.cards[e])
                self.cards[e].show()
            self.vbox.addStretch(1)
            self.order = list(entries)
            self.empty.setVisible(not entries)
        for e in entries:
            if e.dirty or e.active:
                self.cards[e].update_view()
                e.dirty = False


# ------------------------------------------------- history / bookmark list
class ListPage(QWidget):
    def __init__(self, browser, kind):
        super().__init__()
        self.b, self.kind = browser, kind
        self.store = browser.history if kind == "history" else browser.bookmarks
        lay = QVBoxLayout(self)
        head = QLabel("History" if kind == "history" else "Bookmarks")
        head.setStyleSheet("font-size:22px;font-weight:600;")
        lay.addWidget(head)
        self.search = QLineEdit()
        self.search.setPlaceholderText("Search " + ("history" if kind == "history" else "bookmarks") + "…")
        self.search.setClearButtonEnabled(True)
        self.search.textChanged.connect(self.refresh)
        lay.addWidget(self.search)
        self.list = QListWidget()
        self.list.setSelectionMode(QListWidget.SelectionMode.ExtendedSelection)
        self.list.itemDoubleClicked.connect(self.open_item)
        lay.addWidget(self.list, 1)
        sc = QShortcut(QKeySequence("Delete"), self.list)
        sc.setContext(Qt.ShortcutContext.WidgetShortcut)
        sc.activated.connect(self.delete_selected)

        row = QHBoxLayout()
        self.count = QLabel()
        self.count.setStyleSheet("color:gray;")
        row.addWidget(self.count)
        row.addStretch(1)
        b_open = QPushButton("Open in new tab")
        b_del = QPushButton("Delete selected")
        b_clear = QPushButton("Clear all")
        b_open.clicked.connect(lambda: [self.open_item(i) for i in self.list.selectedItems()])
        b_del.clicked.connect(self.delete_selected)
        b_clear.clicked.connect(self.clear_all)
        for b in (b_open, b_del, b_clear):
            row.addWidget(b)
        lay.addLayout(row)
        self.refresh()

    def refresh(self, *_):
        q = self.search.text().strip().lower()
        data = self.store.data
        order = range(len(data) - 1, -1, -1) if self.kind == "history" else range(len(data))
        self.list.clear()
        shown, last_day, today = 0, None, datetime.now().date()
        for i in order:
            d = data[i]
            if q and q not in (d.get("t", "") + " " + d["u"]).lower():
                continue
            extra = ""
            if "ts" in d:
                when = datetime.fromtimestamp(d["ts"])
                if self.kind == "history":                      # a heading for every day
                    if when.date() != last_day:
                        last_day = when.date()
                        label = ("Today" if last_day == today else "Yesterday" if last_day == today - timedelta(days=1)
                                 else when.strftime("%A, %d %B %Y"))
                        head = QListWidgetItem(label, self.list)
                        f = head.font()
                        f.setBold(True)
                        head.setFont(f)
                        head.setFlags(Qt.ItemFlag.NoItemFlags)
                    extra = "   ·   " + when.strftime("%H:%M")
                else:
                    extra = "   ·   " + when.strftime("%d %b %Y %H:%M")
            item = QListWidgetItem(f"{d.get('t') or d['u']}\n{d['u']}{extra}", self.list)
            item.setData(Qt.ItemDataRole.UserRole, i)
            shown += 1
            if shown >= 500:
                break
        self.count.setText(f"{shown} shown" + ("  (latest 500)" if shown >= 500 else ""))

    def open_item(self, item):
        i = item.data(Qt.ItemDataRole.UserRole)
        if i is not None:
            self.b.add_tab(QUrl(self.store.data[i]["u"]))

    def after_change(self):
        self.store.touch()
        if self.kind == "bookmarks":
            self.b.rebuild_bm_bar()
            self.b.refresh_star()
        self.refresh()

    def delete_selected(self):
        idx = sorted({it.data(Qt.ItemDataRole.UserRole) for it in self.list.selectedItems()
                      if it.data(Qt.ItemDataRole.UserRole) is not None}, reverse=True)
        for i in idx:
            del self.store.data[i]
        self.after_change()

    def clear_all(self):
        if QMessageBox.question(self, "Clear all", f"Delete all {self.kind}?") == QMessageBox.StandardButton.Yes:
            self.store.data.clear()
            self.after_change()


# ----------------------------------------------------------------- browser
class LocPage(QWebEnginePage):
    """Web page that (1) receives Location Privacy messages from its injected script and
    (2) answers the engine's own geolocation permission requests through the Location Privacy rules."""

    def __init__(self, profile, view):
        super().__init__(profile, view)
        self.view_ref = view
        if hasattr(self, "permissionRequested"):          # Qt 6.8+
            self.permissionRequested.connect(self.on_permission)
        else:
            self.featurePermissionRequested.connect(self.on_feature)
        self.proxyAuthenticationRequired.connect(lambda _u, auth, host: view.browser.proxy_auth(auth, host))

    def javaScriptConsoleMessage(self, level, message, line, source):
        v = self.view_ref
        if v.browser.location.handle_page_message(v.loc_key, self.url().host(), message):
            return                                        # ours: never shown in any console
        if v.browser.popups.handle_message(v, message):
            return                                        # the pop-up guard's report
        if v.browser.anon.handle_message(v, message):
            return                                        # the anonymous-mode monitor's report
        if v.browser.voice.handle_message(v, message):
            return                                        # the voice changer's report
        super().javaScriptConsoleMessage(level, message, line, source)

    def acceptNavigationRequest(self, url, nav_type, is_main_frame):
        # a local picture / video / audio file opens in the media viewer instead of the web engine
        b = self.view_ref.browser
        if is_main_frame and url.isLocalFile() and b.is_media_path(url.toLocalFile()):
            QTimer.singleShot(0, lambda p=url.toLocalFile(): b.open_media(p))
            return False
        if is_main_frame and url.isLocalFile() and url.toLocalFile().lower().endswith((".qss", ".sbtheme", ".theme.json")):
            QTimer.singleShot(0, lambda p=url.toLocalFile(): b.install_files([p]))
            return False
        # A page opened from a file may not go straight to a local address (localhost / 127.0.0.1) - the engine blocks it.
        # So the browser itself makes the jump from the start screen: allowed for any address, local ones included.
        # (setUrl() and the address bar are "typed" navigations and always go through.)
        if is_main_frame and url.scheme() in ("http", "https") and nav_type != QWebEnginePage.NavigationType.NavigationTypeTyped \
                and b.is_start_page(self.url()):
            QTimer.singleShot(0, lambda u=url: self.setUrl(u))
            return False
        if is_main_frame and url.scheme() in ("http", "https") and not url.host().endswith(".sb.invalid"):
            v = self.view_ref
            tok = getattr(v, "sb_security_token", None)
            proceed = privdata.parse_proceed(url.toString(), tok) if tok else None
            if proceed:                                           # "I understand the risk - continue" on the warning page
                v.sb_security_token = None
                v.security_ok = QUrl(proceed).host().lower()
                QTimer.singleShot(0, lambda pu=proceed, vv=v: vv.setUrl(QUrl(pu)))
                return False
            sh = getattr(b, "shields", None)
            if sh is not None:
                active = b.blocker.enabled or sh.s.get("mode") not in ("off", None)
                if not sh.on_navigation(v, url, nav_type, active):
                    return False                                  # forced redirect / pop-up: blocked
            reason = None
            if getattr(v, "security_ok", None) != url.host().lower():
                reason = privdata.security_reason(url.host(), b.shields_bad_domains(), warn_idn=True)
            if reason is not None:
                import secrets as _sec
                v.sb_security_token = _sec.token_hex(12)
                html = privdata.interstitial_html(url.toString(), reason[0], reason[1], v.sb_security_token)
                QTimer.singleShot(0, lambda h=html, vv=v: vv.setHtml(h, QUrl(f"https://{privdata.SECURITY_HOST}/")))
                return False
            b.update_tz_script(v, url.host())                     # the clock follows the mock location for this site
        return super().acceptNavigationRequest(url, nav_type, is_main_frame)

    def on_permission(self, perm):                        # Qt 6.8+
        if QWebEnginePermission is None:
            return
        P = QWebEnginePermission.PermissionType
        kinds = {P.MediaAudioCapture: ["mic"], P.MediaVideoCapture: ["cam"], P.MediaAudioVideoCapture: ["mic", "cam"]}
        t = perm.permissionType()

        def answer(ok):
            try:
                perm.grant() if ok else perm.deny()
            except RuntimeError:                           # tab closed while the prompt was open
                pass
        if t in kinds:                                     # microphone / camera: the voice settings decide
            self.view_ref.browser.voice_permission(perm.origin().host(), kinds[t], answer)
            return
        if t != P.Geolocation:
            return
        self.view_ref.browser.location.native_request(self.view_ref.loc_key, perm.origin().host(), answer)

    def on_feature(self, origin, feature):                # Qt < 6.8
        F = QWebEnginePage.Feature
        P = QWebEnginePage.PermissionPolicy

        def answer(ok):
            try:
                self.setFeaturePermission(origin, feature, P.PermissionGrantedByUser if ok else P.PermissionDeniedByUser)
            except RuntimeError:
                pass
        kinds = {F.MediaAudioCapture: ["mic"], F.MediaVideoCapture: ["cam"], F.MediaAudioVideoCapture: ["mic", "cam"]}
        if feature in kinds:
            self.view_ref.browser.voice_permission(origin.host(), kinds[feature], answer)
            return
        if feature != F.Geolocation:
            return
        self.view_ref.browser.location.native_request(self.view_ref.loc_key, origin.host(), answer)


class WebView(QWebEngineView):
    def __init__(self, browser):
        super().__init__()
        self.browser = browser
        self.pending_url = None   # restored tabs load lazily when first shown
        # Location Privacy: a secret per tab, baked into the page script (pages cannot read it)
        self.loc_key = secrets.token_hex(16)
        page = LocPage(browser.profile, self)
        self.setPage(page)
        script = QWebEngineScript()
        script.setName("LocationPrivacy")
        script.setSourceCode(browser.location.page_script(self.loc_key))
        script.setInjectionPoint(QWebEngineScript.InjectionPoint.DocumentCreation)
        # MUST be the page's own world: in Qt's default isolated world the page never sees the replaced
        # navigator.geolocation and silently keeps using the native one
        script.setWorldId(QWebEngineScript.ScriptWorldId.MainWorld)
        script.setRunsOnSubFrames(False)       # cross-origin iframes use the native path, which is denied unless Real
        page.scripts().insert(script)
        loc, key = browser.location, self.loc_key
        loc.register_page(key, lambda js, p=page: p.runJavaScript(js))
        page.loadStarted.connect(lambda: loc.page_navigated(key, page.requestedUrl().host()))
        self.destroyed.connect(lambda _=None: loc.page_closed(key))
        # pop-up / new-page-ad guard: the page's own world, every frame, before the page's scripts
        self.pg_key = browser.popups.new_nonce()
        self.pg_blocked = []
        self.audible = False
        self.pg_script = browser.make_guard_script(self)
        page.scripts().insert(self.pg_script)
        self.anon_key = browser.anon.new_nonce()                # anonymous mode: page script + what pages tried to read
        self.anon_hits = set()
        self.anon_script = browser.make_anon_script(self)
        page.scripts().insert(self.anon_script)
        self.voice_key = browser.voice.new_nonce()                # voice changer: page script + what the page did with the mic
        self.voice_status = {"gum": 0, "open": 0, "graph": False, "kind": "", "last": {}}
        self.last_gesture   = 0.0
        self.redirects_blocked, self.popups_blocked, self.redirect_once = [], [], set()
        self.opener_info, self.sb_security_token, self.cosmetic_script = None, None, None
        self._last_hover = ""
        self._preconnect_timer = QTimer(self)
        self._preconnect_timer.setSingleShot(True)
        self._preconnect_timer.timeout.connect(self._do_preconnect)
        self.voice_script = browser.make_voice_script(self)
        page.scripts().insert(self.voice_script)
        page.linkHovered.connect(self._on_link_hovered)
        if browser.shields.s.get("mode") not in ("off", None):          # YouTube ads: strip the ad data, skip what plays, hide the rest
            yt = QWebEngineScript()
            yt.setName("sb-yt"); yt.setSourceCode(ytblock.SCRIPT)
            yt.setInjectionPoint(QWebEngineScript.InjectionPoint.DocumentCreation)
            yt.setWorldId(QWebEngineScript.ScriptWorldId.MainWorld)
            yt.setRunsOnSubFrames(True)
            page.scripts().insert(yt)
        page.settings().setAttribute(QWebEngineSettings.WebAttribute.JavascriptCanOpenWindows, browser.popups.mode == "off")
        browser.apply_dark_web(page)
        # media controls bar: isolated world (the page cannot see or change it), every frame
        ms = QWebEngineScript()
        ms.setName("MediaControls")
        ms.setSourceCode(mediactl.SCRIPT)
        ms.setInjectionPoint(QWebEngineScript.InjectionPoint.DocumentReady)
        ms.setWorldId(QWebEngineScript.ScriptWorldId.ApplicationWorld)
        ms.setRunsOnSubFrames(True)
        page.scripts().insert(ms)

    def gesture_age(self):
        return time.time() - self.last_gesture if self.last_gesture else None

    def _on_link_hovered(self, url):
        if self.browser.proxy.active:
            return
        if url and url != self._last_hover and url.startswith(("http://", "https://")):
            self._last_hover = url
            self._preconnect_timer.start(120)

    def _do_preconnect(self):
        if self.browser.proxy.active:
            return
        url = self._last_hover
        if not url:
            return
        try:
            from urllib.parse import urlsplit as _us
            sp = _us(url)
            host, origin = (sp.hostname or "").lower(), f"{sp.scheme}://{sp.netloc}"
            if not host or host == self.url().host().lower() or host.endswith(".sb.invalid"):
                return
            tl = getattr(self.browser, "trackers", None)
            if tl is not None and tl.match(host):
                return
            o_json = json.dumps(origin)
            js = ("(function(){var o=" + o_json + ",o2=o+'/';"
                  "var ex=document.head&&document.head.querySelectorAll('link[rel=preconnect]');"
                  "if(ex){for(var i=0;i<ex.length;i++){if(ex[i].href===o||ex[i].href===o2)return;}}"
                  "var l=document.createElement('link');l.rel='preconnect';l.href=o;"
                  "document.head&&document.head.appendChild(l);})()")
            self.page().runJavaScript(js)
        except Exception:
            pass

    def createWindow(self, _type):
        sh = getattr(self.browser, "shields", None)
        if sh is not None and not sh.allow_new_window(self):
            return None                                           # nobody clicked: no pop-up
        new = self.browser.add_tab(None)
        new.opener_info = {"view": self, "age": self.gesture_age(), "done": False}
        return new


_MAIN_PROFILE = None


def main_profile():
    """The normal profile. It is named explicitly because newer Qt versions make QWebEngineProfile.defaultProfile()
    OFF-THE-RECORD (nothing saved: no logins, no cookies). The name "Default" keeps the same storage folder that the
    old default profile used, so data that is already there is kept. One shared instance for all normal windows."""
    global _MAIN_PROFILE
    if _MAIN_PROFILE is None:
        _MAIN_PROFILE = QWebEngineProfile("Default")
    return _MAIN_PROFILE


def torctl_find():
    import torctl
    return torctl.find_tor()


class Browser(QMainWindow):
    probed = pyqtSignal(object)   # result of the background range-support check
    ip_checked = pyqtSignal(bool, str)   # result of the VPN 'check my address' test
    windows = []                         # every open window (keeps them alive)
    lists_updated = pyqtSignal(str)      # a blocklist download finished (sent from a background thread)
    trackers_loaded = pyqtSignal(object, object)  # (custom_domains, list_info) loaded off the UI thread at startup

    def __init__(self, incognito=False, parent_browser=None, start_url=None):
        super().__init__()
        global SESSIONS, VOICE, COOLING, SHIELDS, ROUTER
        self.incognito = bool(incognito)
        self.parent_browser = parent_browser
        Browser.windows.append(self)
        self.setWindowTitle("Simple Browser")
        self.resize(1200, 800)
        self.setAcceptDrops(True)         # drop a theme / icon file on the window to install it
        self.prefs = QSettings("SimpleBrowser", "SimpleBrowser")
        if SESSIONS is None:
            SESSIONS = sessions.SessionManager(self.prefs)
        self.sessions = SESSIONS
        if VOICE is None:
            VOICE = voice.VoiceManager(self.prefs, DATA_DIR)
            VOICE.proxy = PROXY
        self.voice, self.window_perms = VOICE, {}                # incognito windows keep 'always' answers only for themselves
        self.voice.changed.connect(self.push_voice_state)
        if COOLING is None:
            COOLING = cool.CoolingManager(self.prefs, DATA_DIR, voice=VOICE, fastdl=fastdl)
        self.cooling = COOLING
        self.cooling_level, self.cool_anim = COOLING.level, False
        self.cooling.level_changed.connect(self.on_cooling_level)
        self.cooling.refreshed.connect(self.update_cool_ui)
        if SHIELDS is None:
            SHIELDS = contentfilter.ShieldsManager(self.prefs, DATA_DIR)
            def _shields_net():
                if GATEWAY is not None:
                    if GATEWAY.upstream.get("kind") == "direct":
                        return "direct", None, ""
                    return None, None, "Filter lists are only downloaded on the Direct route (a download now would use or bypass your country route)."
                mode, purl = trackdata.update_mode(PROXY)
                if mode == "blocked":                                   # a SOCKS5 / Tor proxy: never go around it
                    return None, None, ("Filter lists are not downloaded while a SOCKS5 / Tor proxy is active "
                                        "(the download would bypass it).")
                return mode, purl, ""
            SHIELDS.net_provider = _shields_net
        self.shields = SHIELDS
        self.shields.shield_event.connect(self.on_shields_event)
        self.shields.close_view.connect(
            lambda v: self.tabs.indexOf(v) >= 0 and self.close_tab(self.tabs.indexOf(v)))
        self.shields.settings_changed.connect(self.update_shields_menu)
        self._dl_mirrors = {}
        if GATEWAY is not None:
            if ROUTER is None:
                ROUTER = countries.CountryRouter(GATEWAY, DATA_DIR, tor_path=str(self.prefs.value("gateway/tor_path", "") or ""),
                                                 kill_switch=self.prefs.value("gateway/kill_switch", True, type=bool))
                self.restore_route(ROUTER)
            self.router = ROUTER
            self.conn_lbl = QLabel()
            self.statusBar().addPermanentWidget(self.conn_lbl)
            self.conn_timer = QTimer(self)
            self.conn_timer.timeout.connect(self.refresh_conn_label)
            self.conn_timer.start(1000)
            self.refresh_conn_label()
        else:
            self.router = None
        _app = QApplication.instance()
        if _app is not None and not hasattr(_app, "_sb_gestures"):
            _app._sb_gestures = contentfilter.GestureTracker(_app)
            _app.installEventFilter(_app._sb_gestures)           # stamps a tab when you really click / type in it
        self.identity, self.end_reason, self.session_tmp, self.session_ended = None, None, None, False
        self.last_view, self.doh_active = None, DOH_ACTIVE
        self.cookie_objs = {}                                   # real cookie objects, for the cookie inspector
        if incognito:
            self.identity = self.sessions.register(self)        # name, start time, last activity, time extensions
        if self.incognito:
            self.setProperty("incognito", True)                 # the theme paints incognito windows purple
            self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
            self.profile = QWebEngineProfile()                  # no storage name = off the record: nothing on disk
        else:
            self.profile = main_profile()                       # the normal, saved profile (shared by every normal window)
        self._ready = False               # set at the end of __init__: until then a theme change does not touch the icons
        self.private_ui = self.prefs.value("private_ui", False, type=bool)   # the eye switch
        self.private_icon = self.make_private_icon()
        self.engine_key, self.engine_name = "brave", "Brave Search"
        self.load_engine()
        if self.incognito and parent_browser is not None:       # share the one location engine (it has one prompter)
            self.location, self.loc_ctl = parent_browser.location, parent_browser.loc_ctl
        else:
            self.location = LocationPrivacyManager(os.path.join(DATA_DIR, "location"))
            self.loc_ctl = LocationController(self, self.location, lambda: self.private_ui)
        self.loc_ctl.changed.connect(self.on_loc_changed)
        self.proxy, self.proxy_password = PROXY, ""
        self.popups = popupguard.PopupGuard(self.prefs, self.popups_changed)
        self.popups.on_blocked = self.on_popup_blocked
        self.anon = anonmode.AnonPolicy(self.prefs, PROXY.active)   # Anonymous Mode (own fingerprint noise per window)
        self.anon.on_event = self.on_anon_event
        _root = getattr(sys, "_MEIPASS", HERE)
        if self.incognito and parent_browser is not None:     # one theme engine and one icon set for the whole app
            self.themes, self.iconset = parent_browser.themes, parent_browser.iconset
        else:
            bundled = [os.path.join(_root, "themes"), os.path.join(_root, "themes_palettes")]
            user_dirs = [os.path.join(DATA_DIR, "themes")]
            if getattr(sys, "frozen", False):                  # drop themes next to the .exe as well
                user_dirs.append(os.path.join(os.path.dirname(sys.executable), "themes"))
            self.themes = themes.ThemeManager(bundled, user_dirs, os.path.join(DATA_DIR, "theme_cache"), self.prefs, self)
            self.iconset = iconset.IconSet(self.themes, DATA_DIR, self.prefs, self)
        if self.incognito and parent_browser is not None:
            self.bookmarks = parent_browser.bookmarks           # bookmarks you add on purpose are kept
        else:
            self.bookmarks = Store("bookmarks.json", [])
        keep = not self.incognito                               # incognito: history, session, downloads list stay in memory
        self.history = Store("history.json", [], keep)
        self.session = Store("session.json", {}, keep)
        self.downloads = DownloadManager(keep)
        self.closed = []          # recently closed tabs: (url, title)
        self.pages = {}           # singleton internal pages
        self.skip_session_save = self.incognito
        self.session_timer = QTimer(self)
        self.session_timer.setSingleShot(True)
        self.session_timer.timeout.connect(self.save_session)

        self.tabs = QTabWidget()
        self.tabs.setDocumentMode(True)
        self.tabs.setTabsClosable(True)
        self.tabs.setMovable(True)
        self.tabs.tabCloseRequested.connect(self.close_tab)
        self.tabs.currentChanged.connect(self.on_tab_changed)
        self.setCentralWidget(self.tabs)

        # Navigation toolbar (icons come from the theme / your icon files - see apply_icons)
        bar = QToolBar("Navigation")
        bar.setObjectName("nav")
        bar.setMovable(False)
        bar.setIconSize(QSize(18, 18))
        bar.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonIconOnly)
        self.addToolBar(bar)
        self.nav_bar = bar
        self.icon_actions = {}                   # name -> action; themes can put icons on these
        for key, text, tip, fn in (("back", "◀", "Back", lambda v: v.back()), ("forward", "▶", "Forward", lambda v: v.forward()),
                                   ("reload", "⟳", "Reload (F5)", lambda v: v.reload()),
                                   ("home", "⌂", "Home page", lambda v: v.setUrl(QUrl(HOME_URL)))):
            a = QAction(text, self)
            a.setToolTip(tip)
            self.icon_actions[key] = a
            a.triggered.connect(lambda _=False, fn=fn: self.with_view(fn))
            bar.addAction(a)
        self.engine_btn = QToolButton()
        self.engine_btn.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        self.engine_btn.setToolTip("Search engine")
        bar.addWidget(self.engine_btn)
        self.url_bar = QLineEdit()
        self.url_bar.returnPressed.connect(self.navigate)
        self._warmup_text = ""
        self._warmup_timer = QTimer(self)
        self._warmup_timer.setSingleShot(True)
        self._warmup_timer.timeout.connect(lambda: self._warmup_bar(self._warmup_text))
        self.url_bar.textEdited.connect(self._schedule_warmup)
        self._find_bar = QLineEdit()
        self._find_bar.setPlaceholderText("Find in page…")
        self._find_bar.setMaximumWidth(260)
        self._find_bar.setVisible(False)
        self._find_bar.textChanged.connect(self._find_text)
        self._find_bar.returnPressed.connect(
            lambda: self._find_text(self._find_bar.text()))
        bar.addWidget(self._find_bar)
        self._find_close = QToolButton()
        self._find_close.setText("✕")
        self._find_close.setVisible(False)
        self._find_close.clicked.connect(self.hide_find)
        bar.addWidget(self._find_close)
        bar.addWidget(self.url_bar)
        self.loc_btn = QToolButton()
        self.loc_btn.clicked.connect(self.show_location_popup)
        bar.addWidget(self.loc_btn)
        self.popup_act = QAction("🛑", self)
        self.popup_act.setToolTip("Pop-ups or new-page ads were blocked on this page - click to see them")
        self.popup_act.setVisible(False)
        self.popup_act.triggered.connect(self.show_popup_menu)
        bar.addAction(self.popup_act)
        self.icon_actions["popup"] = self.popup_act
        self.vpn_act = QAction("🛡 VPN", self)
        self.vpn_act.setVisible(False)
        self.vpn_act.triggered.connect(self.proxy_dialog)
        bar.addAction(self.vpn_act)
        self.eye_act = QAction(EYE_ON, self)
        self.eye_act.triggered.connect(lambda: self.private_act.toggle())
        bar.addAction(self.eye_act)
        self.star_act = QAction("☆", self)
        self.icon_actions["star"] = self.star_act
        self.star_act.setToolTip("Bookmark this page (Ctrl+D)")
        self.star_act.triggered.connect(self.toggle_bookmark)
        bar.addAction(self.star_act)
        hist_act = QAction("🕒", self)
        hist_act.setToolTip("Browsing history (Ctrl+H)")
        hist_act.triggered.connect(self.show_history)
        bar.addAction(hist_act)
        self.icon_actions["history"] = hist_act
        read_act = QAction("📖", self)
        read_act.setToolTip("Reader mode: strip ads and show just the article (F9)")
        read_act.setShortcut(QKeySequence("Ctrl+Shift+R"))
        read_act.triggered.connect(self.toggle_reader)
        bar.addAction(read_act)
        dl_act = QAction("⬇", self)
        dl_act.setToolTip("Downloads (Ctrl+J)")
        dl_act.triggered.connect(self.show_downloads)
        bar.addAction(dl_act)
        self.icon_actions["download"] = dl_act
        self.cool_act = QAction("🌡", self)
        self.cool_act.setVisible(False)
        self.cool_act.triggered.connect(self.show_cooling)
        bar.addAction(self.cool_act)
        self.icon_actions["thermo"] = self.cool_act
        self.mic_act = QAction("🎤", self)
        self.mic_act.triggered.connect(lambda: self.voice.set_muted(not self.voice.muted))
        bar.addAction(self.mic_act)
        self.anon_tb = QAction("🕵", self)
        self.anon_tb.setToolTip("Anonymous mode is ON - click for the privacy dashboard")
        self.anon_tb.setVisible(self.anon.enabled)
        self.anon_tb.triggered.connect(self.show_anon)
        bar.addAction(self.anon_tb)
        self.icon_actions["anon"] = self.anon_tb
        incog_act = QAction("🕶", self)
        incog_act.setToolTip("You are in an incognito window - click for another (Ctrl+Shift+N)" if self.incognito
                             else "New incognito window (Ctrl+Shift+N)")
        incog_act.triggered.connect(lambda: self.new_incognito())
        bar.addAction(incog_act)
        self.icon_actions["incognito"] = incog_act
        new_act = QAction("＋", self)
        new_act.setToolTip("New tab (Ctrl+T)")
        new_act.triggered.connect(lambda: self.add_tab(self.new_tab_url()))
        bar.addAction(new_act)
        self.icon_actions["new_tab"] = new_act
        for act in (self.popup_act, self.vpn_act):               # these two keep a text label (count / "VPN") beside the icon
            w = bar.widgetForAction(act)
            if w is not None:
                w.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)

        # Bookmarks bar
        self.addToolBarBreak()
        self.bm_bar = QToolBar("Bookmarks")
        self.bm_bar.setMovable(False)
        self.bm_bar.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.bm_bar.customContextMenuRequested.connect(self.bm_context_menu)
        self.addToolBar(self.bm_bar)
        self.bm_bar.setVisible(self.prefs.value("show_bm_bar", True, type=bool))
        self.rebuild_bm_bar()

        QShortcut(QKeySequence("Ctrl+F"), self, activated=self.show_find)
        QShortcut(QKeySequence("Ctrl+T"), self, activated=lambda: self.add_tab(self.new_tab_url()))
        QShortcut(QKeySequence("Ctrl+W"), self, activated=lambda: self.close_tab(self.tabs.currentIndex()))
        QShortcut(QKeySequence("Ctrl+L"), self, activated=lambda: (self.url_bar.setFocus(), self.url_bar.selectAll()))
        QShortcut(QKeySequence("F5"), self, activated=lambda: self.with_view(lambda v: v.reload()))

        # Profile (incognito windows have their own, off-the-record one)
        profile = self.profile
        profile.downloadRequested.connect(self.on_download)
        if hasattr(profile, "setPersistentPermissionsPolicy"):      # Qt 6.8+: never remember a native grant,
            profile.setPersistentPermissionsPolicy(                   # so every request reaches Location Privacy
                QWebEngineProfile.PersistentPermissionsPolicy.AskEveryTime)
        if not self.incognito:
            profile.setHttpCacheMaximumSize(512 * 1024 * 1024)
        # DNS prefetch - catches links in page before you hover (off when proxy/gateway/Tor is active to avoid leaks)
        _dns = getattr(QWebEngineSettings.WebAttribute, "DnsPrefetchEnabled", None)
        if _dns is not None:
            profile.settings().setAttribute(_dns, not PROXY.active)
        # Disable hyperlink auditing pings (waste bandwidth, privacy risk)
        _ha = getattr(QWebEngineSettings.WebAttribute, "HyperlinkAuditingEnabled", None)
        if _ha is not None:
            profile.settings().setAttribute(_ha, False)
        # Allow autoplay with sound - without this videos play silently
        pa = getattr(QWebEngineSettings.WebAttribute, "PlaybackRequiresUserGesture", None)
        if pa is not None:
            profile.settings().setAttribute(pa, False)
        # Allow full screen video
        fs = getattr(QWebEngineSettings.WebAttribute, "FullScreenSupportEnabled", None)
        if fs is not None:
            profile.settings().setAttribute(fs, True)
        # Allow screen capture (used by some video conferencing sites)
        sc = getattr(QWebEngineSettings.WebAttribute, "ScreenCaptureEnabled", None)
        if sc is not None:
            profile.settings().setAttribute(sc, True)
        self.blocker = AdBlocker()
        self.blocker.shields = self.shields
        self.blocker.enabled = self.prefs.value("block_ads", True, type=bool)
        self.lists = trackdata.ListStore(os.path.join(DATA_DIR, "blocklists"))
        self.trackers_loaded.connect(self._on_trackers_loaded)
        if self.incognito and parent_browser is not None:        # incognito shares the (read-only) lists, has its own monitor
            self.trackers, self.list_info = parent_browser.trackers, parent_browser.list_info
        else:
            self.trackers, self.list_info = trackdata.TrackerList(), []
            self.apply_tracker_settings()
            self._reload_lists_async()
        self.monitor = trackdata.ConnectionMonitor()
        self.blocker.trackers, self.blocker.monitor = self.trackers, self.monitor
        self.lists_updated.connect(self.on_lists_updated)
        self.sleep_enabled = self.prefs.value("sleep_tabs", True, type=bool)
        self.blocker.anon = self.anon
        profile.setUrlRequestInterceptor(self.blocker)
        # Full screen requests from video players (e.g. YouTube)
        try:
            profile.settings().setAttribute(
                QWebEngineSettings.WebAttribute.FullScreenSupportEnabled, True)
        except AttributeError:
            pass
        self._base_ua, self._base_lang = profile.httpUserAgent(), profile.httpAcceptLanguage()
        profile.cookieStore().setCookieFilter(self.anon.cookie_allowed)    # third-party cookie blocking
        self.apply_anon_profile()

        # cookie jar so fast downloads can reuse your logged-in sessions
        self.cookies = {}
        self.force_native, self.targets = set(), {}
        cstore = profile.cookieStore()
        cstore.cookieAdded.connect(self.on_cookie_added)
        cstore.cookieRemoved.connect(self.on_cookie_removed)
        cstore.loadAllCookies()
        self.downloads.make_headers = self.make_headers
        self.probed.connect(self.on_probed)

        self.ext_store = extensions.ExtensionStore(os.path.join(DATA_DIR, "extensions"))
        self.reload_extensions()
        self.build_menus()
        self.build_feature_menus()

        # Restore last session (or open the home page)
        saved = self.session.data if isinstance(self.session.data, dict) else {}
        tabs = saved.get("tabs") or []
        if self.incognito:                                       # incognito never restores anything
            self.add_tab(QUrl(start_url) if start_url else QUrl(HOME_URL))
            self.session_lbl = QLabel()
            self.statusBar().addPermanentWidget(self.session_lbl)
            self.update_session_label("ok", "", None, 0)
            self.statusBar().showMessage(f"{self.identity['name']}: history, cookies and cache are not saved when you close it", 10000)
        elif tabs and self.prefs.value("restore_session", True, type=bool) and not self.fresh_start_enabled():
            self.tabs.blockSignals(True)
            for t in tabs:
                self.add_tab(None, pending=QUrl(t["u"]), title=t.get("t"), activate=False)
            self.tabs.blockSignals(False)
            self.tabs.setCurrentIndex(min(saved.get("current", 0), self.tabs.count() - 1))
            self.on_tab_changed()
        else:
            self.add_tab(self.new_tab_url())
        if not self.incognito and self.cooling.monitoring:
            QTimer.singleShot(1500, self.cooling.start)          # defer sensor thread until after first paint
        if (not self.incognito and self.prefs.value("trackers/auto_update", False, type=bool)
                and time.time() - float(self.prefs.value("trackers/last_update", 0) or 0) > 86400):
            QTimer.singleShot(8000, lambda: self.update_lists_async())      # opt-in, at most once a day
        self._ready = True                                       # from now on a theme change also re-applies the icons
        self.apply_icons()                                       # icons + eye + tab labels
        self.iconset.changed.connect(self.apply_icons)
        self.iconset.message.connect(self.on_theme_message)

    # ---- search engine
    def load_engine(self):
        key = self.prefs.value("engine", engines.DEFAULT_KEY, type=str)
        if not self.set_engine_by_key(key):
            self.set_engine_by_key(engines.DEFAULT_KEY)

    def set_engine_by_key(self, key):
        """Activate an engine; False if it can't be used (e.g. no instance address yet)."""
        if key == "custom":
            c = engines.custom(self.prefs.value("custom_template", "", type=str))
            if not c:
                return False
            prefix, suffix = c
            home = prefix.split("?")[0].split("#")[0]
            home = home.split("/", 3)
            home = "/".join(home[:3])
            set_engine(prefix, suffix, home)
            self.engine_key, self.engine_name = "custom", "Custom"
        else:
            e = engines.get(key)
            r = engines.resolve(e, self.prefs.value("instance_" + e.key, "", type=str))
            if not r:
                return False
            set_engine(r[0], "", r[1])
            self.engine_key, self.engine_name = e.key, e.name
        return True

    def pick_engine(self, key):
        old = self.engine_key
        if key == "custom":
            text, ok = QInputDialog.getText(
                self, "Custom search engine",
                "Search URL (use %s where the search words go):",
                text=self.prefs.value("custom_template", "https://example.com/search?q=%s", type=str))
            if not ok or not engines.custom(text):
                return self.sync_engine_menu()
            self.prefs.setValue("custom_template", text.strip())
        elif engines.get(key).self_hosted:
            e = engines.get(key)
            text, ok = QInputDialog.getText(
                self, e.name + " instance",
                "Address of your " + e.name + " instance (e.g. http://localhost:8080):",
                text=self.prefs.value("instance_" + key, "", type=str))
            if not ok or not text.strip():
                return self.sync_engine_menu()
            self.prefs.setValue("instance_" + key, text.strip())
        if not self.set_engine_by_key(key):
            self.set_engine_by_key(old)
            return self.sync_engine_menu()
        self.prefs.setValue("engine", self.engine_key)
        self.sync_engine_menu()
        self.apply_privacy()
        self.statusBar().showMessage("Search engine: " + self.engine_name, 3000)

    def build_engine_menu(self, mb):
        self.engine_menu = mb.addMenu("Search engine")
        self.engine_group = QActionGroup(self)
        self.engine_group.setExclusive(True)
        self.engine_actions = {}
        subs = {}
        for g in engines.GROUPS:
            subs[g] = self.engine_menu.addMenu(g)
        for e in engines.ENGINES:
            a = QAction(e.name + ("…" if e.self_hosted else ""), self, checkable=True)
            a.triggered.connect(lambda _=False, k=e.key: self.pick_engine(k))
            self.engine_group.addAction(a)
            subs[e.group].addAction(a)
            self.engine_actions[e.key] = a
        self.engine_menu.addSeparator()
        a = QAction("Custom search URL…", self, checkable=True)
        a.triggered.connect(lambda _=False: self.pick_engine("custom"))
        self.engine_group.addAction(a)
        self.engine_menu.addAction(a)
        self.engine_actions["custom"] = a
        self.engine_btn.setMenu(self.engine_menu)
        self.sync_engine_menu()

    def sync_engine_menu(self):
        a = self.engine_actions.get(self.engine_key)
        if a:
            a.setChecked(True)

    # ---- location privacy
    def build_location_menu(self, mb):
        m = mb.addMenu("Location")
        self.action(m, "Location Privacy settings\u2026", self.show_location_settings, "Ctrl+Shift+L")
        sub = m.addMenu("Mode")
        group = QActionGroup(self)
        group.setExclusive(True)
        self.loc_mode_actions = {}
        for k in MODES:
            a = QAction(MODE_LABELS[k], self, checkable=True)
            a.triggered.connect(lambda _=False, k=k: self.location.set_mode(k))
            group.addAction(a)
            sub.addAction(a)
            self.loc_mode_actions[k] = a
        m.addSeparator()
        self.action(m, "Delete all location data\u2026", self.delete_location_data)

    def current_host(self):
        v = self.current_view()
        return v.url().host() if v else ""

    def refresh_location_ui(self):
        if not hasattr(self, "loc_btn"):
            return
        text, tip = self.loc_ctl.indicator(self.current_host())
        self.loc_btn.setText(text)
        self.loc_btn.setToolTip(tip)
        for k, a in self.loc_mode_actions.items():
            a.setChecked(self.location.mode == k)

    def show_location_popup(self):
        self.loc_ctl.popup(self.loc_btn, self.current_host(), self.show_location_settings)

    def show_location_settings(self):
        self.open_page("location", "Location Privacy", lambda: LocationPage(self.loc_ctl))

    def delete_location_data(self):
        if QMessageBox.question(self, "Delete all location data",
                                "Delete every location profile, website rule and location setting from this computer?",
                                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                                QMessageBox.StandardButton.No) == QMessageBox.StandardButton.Yes:
            self.location.delete_all_data()
            self.statusBar().showMessage("Location data deleted", 4000)

    # ---- eye: privacy of the address bar and the tabs
    @staticmethod
    def make_private_icon():
        pm = QPixmap(16, 16)
        pm.fill(Qt.GlobalColor.transparent)
        p = QPainter(pm)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor("#6b6b6b"))
        p.drawRoundedRect(3, 3, 10, 10, 2, 2)
        p.end()
        return QIcon(pm)

    def set_private(self, on):
        self.private_ui = bool(on)
        self.prefs.setValue("private_ui", self.private_ui)
        self.apply_privacy()

    def apply_privacy(self):
        on = self.private_ui
        self.url_bar.setEchoMode(QLineEdit.EchoMode.Password if on else QLineEdit.EchoMode.Normal)
        self.url_bar.setPlaceholderText(
            "Private" if on else f"Search with {self.engine_name} or enter address")
        self.engine_btn.setText("\U0001F50D" if on else f"{self.engine_name} \u2014 Search \u25BE")
        self.set_icon(self.eye_act, "eye_off" if on else "eye_on")
        self.eye_act.setToolTip("Invisible: address bar and tabs are hidden (Ctrl+Shift+E)" if on
                                else "Visible: click to hide address bar and tabs (Ctrl+Shift+E)")
        if self.private_act.isChecked() != on:
            self.private_act.blockSignals(True)
            self.private_act.setChecked(on)
            self.private_act.blockSignals(False)
        for i in range(self.tabs.count()):
            self.set_tab_label(self.tabs.widget(i))
        self.refresh_window_title()
        self.refresh_location_ui()
        page = self.pages.get("location")
        if page is not None:
            page.refresh()

    def set_tab_label(self, w, title=None, icon=None):
        """Single place that writes a tab's text/icon; hides them in Invisible mode."""
        if title is not None:
            w.real_title = title
        if icon is not None:
            w.real_icon = icon
        i = self.tabs.indexOf(w)
        if i < 0:
            return
        if self.private_ui:
            self.tabs.setTabText(i, PRIVATE_TITLE)
            self.tabs.setTabIcon(i, self.private_icon)
            self.tabs.setTabToolTip(i, "")
        else:
            title = getattr(w, "real_title", "") or "New Tab"
            if isinstance(w, WebView) and getattr(w, "audible", False):
                title = "🔊 " + title                      # a tab that is making sound
            self.tabs.setTabText(i, title[:25])
            self.tabs.setTabIcon(i, getattr(w, "real_icon", None) or QIcon())

    def tab_title(self, i):
        """The real tab title, even while the tab shows 'Private Tab'."""
        return getattr(self.tabs.widget(i), "real_title", "") or self.tabs.tabText(i)

    def refresh_window_title(self):
        view = self.current_view() if hasattr(self, "tabs") else None
        app = "Simple Browser" + (f" - Incognito ({self.identity['name']})" if self.incognito else "")
        if self.private_ui or not view:
            self.setWindowTitle(app)
        else:
            self.setWindowTitle((view.title() or "Simple Browser") + " - " + app)

    def on_loc_changed(self, _ev=""):
        self.refresh_location_ui()

    # ---- anonymous mode
    def make_anon_script(self, view):
        sc = QWebEngineScript()
        sc.setName("AnonMode")
        sc.setSourceCode(self.anon.script(view.anon_key))
        sc.setInjectionPoint(QWebEngineScript.InjectionPoint.DocumentCreation)
        sc.setWorldId(QWebEngineScript.ScriptWorldId.MainWorld)
        sc.setRunsOnSubFrames(True)
        return sc

    def apply_anon_profile(self):
        """Engine-level parts: generic user-agent / language headers (cookie filter + interceptor read the policy live)."""
        pr = self.profile
        pr.setHttpUserAgent(self.anon.user_agent(self._base_ua))
        pr.setHttpAcceptLanguage(self.anon.accept_language(self._base_lang))

    def web_views(self):
        return [self.tabs.widget(i) for i in range(self.tabs.count()) if isinstance(self.tabs.widget(i), WebView)]

    def anon_changed(self, reload="all"):
        """Settings changed: refresh the policy, re-inject the page script, reload pages ('all' | 'current' | 'none')."""
        self.anon.refresh()
        self.apply_anon_profile()
        self.anon_tb.setVisible(self.anon.enabled)
        for v in self.web_views():
            scripts = v.page().scripts()
            scripts.remove(v.anon_script)
            v.anon_script = self.make_anon_script(v)
            scripts.insert(v.anon_script)
            v.anon_hits = set()
        todo = self.web_views() if reload == "all" else ([self.current_view()] if reload == "current" else [])
        for v in todo:
            if isinstance(v, WebView) and v.url().scheme() in ("http", "https"):
                v.reload()
        page = self.pages.get("anon")
        if page is not None:
            page.refresh()
        self.sync_anon_menu()
        self.statusBar().showMessage("Anonymous mode " + ("ON (" + self.anon.level + ")" if self.anon.enabled else "OFF")
                                     + ("" if reload == "none" else " - pages reloaded to apply"), 6000)

    def reload_web_tabs(self):
        for v in self.web_views():
            if v.url().scheme() in ("http", "https"):
                v.reload()

    def on_anon_event(self, view, host, apis):
        page = self.pages.get("anon")
        if page is not None:
            page.refresh_monitor()
        if view is self.current_view():
            names = ", ".join(sorted(anonmode.API_NAMES.get(a, a) for a in apis))
            self.statusBar().showMessage(f"{host} tried to read: {names} (protected)", 6000)

    def show_anon(self):
        self.open_page("anon", "Privacy", lambda: anonmode.AnonPage(self))
        self.pages["anon"].refresh()

    def toggle_anon(self, on):
        self.anon.set_enabled(on)
        self.anon_changed("all")

    def sync_anon_menu(self):
        if hasattr(self, "anon_toggle"):
            self.anon_toggle.blockSignals(True)
            self.anon_toggle.setChecked(self.anon.enabled)
            self.anon_toggle.blockSignals(False)
            for lv, a in self.anon_level_acts.items():
                a.blockSignals(True)
                a.setChecked(self.anon.level == lv)
                a.blockSignals(False)

    def build_view_menu(self, mb):
        m = mb.addMenu("View")
        self.action(m, "Zoom in",         self.zoom_in,         "Ctrl++")
        self.action(m, "Zoom out",        self.zoom_out,        "Ctrl+-")
        self.action(m, "Reset zoom",      self.zoom_reset,      "Ctrl+0")
        m.addSeparator()
        self.action(m, "Larger text",     lambda: self.text_size(1),  "Ctrl+Shift++")
        self.action(m, "Smaller text",    lambda: self.text_size(-1), "Ctrl+Shift+-")
        self.action(m, "Reset text size", lambda: self.text_size(0),  "Ctrl+Shift+0")
        m.addSeparator()
        sub = m.addMenu("Scroll speed")
        sg = QActionGroup(self); sg.setExclusive(True)
        cur = int(self.prefs.value("scroll_lines", 3))
        for lines, label in ((1,"Slow"),(2,"Slower"),(3,"Normal"),(5,"Fast"),(8,"Faster"),(12,"Very fast")):
            a = self.action(sub, f"{label}  ({lines} lines)",
                            lambda _=False, n=lines: (self.prefs.setValue("scroll_lines", n),
                                                       self._apply_scroll()),
                            checkable=True, checked=(lines == cur))
            sg.addAction(a)
        m.addSeparator()
        self.action(m, "Full screen",      self.toggle_fullscreen, "F11")
        self.action(m, "Reader mode",      self.toggle_reader,     "Ctrl+Shift+R")
        self.action(m, "View page source", self.view_source,       "Ctrl+U")
        self.action(m, "Open DevTools",    self.open_devtools,     "F12")

    def build_privacy_menu(self, mb):
        m = mb.addMenu("Privacy")
        self.anon_toggle = self.action(m, "Anonymous mode", self.toggle_anon, "Ctrl+Shift+A", True, self.anon.enabled)
        sub = m.addMenu("Level")
        grp = QActionGroup(self)
        grp.setExclusive(True)
        self.anon_level_acts = {}
        for lv, label in (("standard", "Standard (balanced)"), ("strict", "Strict (maximum, may break sites)")):
            a = QAction(label, self, checkable=True)
            a.setChecked(self.anon.level == lv)
            a.triggered.connect(lambda _=False, l=lv: (self.anon.set_level(l), self.anon_changed("all")))
            grp.addAction(a)
            sub.addAction(a)
            self.anon_level_acts[lv] = a
        m.addSeparator()
        self.action(m, "Privacy dashboard…", self.show_anon)
        self.action(m, "Privacy for this site…", self.site_privacy, "Ctrl+Shift+P")
        self.action(m, "Tracking and data inspector…", self.show_inspector)
        m.addSeparator()
        self.action(m, "Content filtering (Shields)…", self.show_shields)
        self.action(m, "Run privacy self-test", self.run_privacy_selftest)
        m.addSeparator()
        self.action(m, "Anonymous sessions…", self.show_sessions)
        self.action(m, f"Extend this session (+{sessions.EXTEND_MIN} min)", self.extend_session)
        self.action(m, "End this session now", self.end_this_session)
        self.action(m, "End ALL anonymous sessions", self.end_all_sessions, "Ctrl+Shift+K")
        m.addSeparator()
        self.fresh_start_act = self.action(
            m, "Fresh start (clear history, bookmarks & tabs on close)",
            self.toggle_fresh_start, None, True, self.fresh_start_enabled(),
        )
        self.action(m, "Emergency wipe…", self.emergency_wipe, "Ctrl+Shift+Del")

    def fresh_start_enabled(self):
        return self.prefs.value("privacy/fresh_start", True, type=bool)

    def toggle_fresh_start(self, on):
        self.prefs.setValue("privacy/fresh_start", bool(on))
        self.statusBar().showMessage(
            "Fresh start ON: closing the browser clears history, bookmarks, cookies, cache & tabs."
            if on else "Fresh start OFF: history, bookmarks & open tabs will be kept.",
            5000,
        )

    # ---- cooling
    # ── zoom ──────────────────────────────────────────────────────────────────
    ZOOM_LEVELS = [0.25,0.33,0.5,0.67,0.75,0.8,0.9,1.0,1.1,1.25,1.5,1.75,2.0,2.5,3.0,4.0,5.0]

    def zoom_in(self):
        v = self.current_view()
        if not v: return
        cur = v.zoomFactor()
        nxt = next((z for z in self.ZOOM_LEVELS if z > cur + 0.01), self.ZOOM_LEVELS[-1])
        v.setZoomFactor(nxt)
        self.statusBar().showMessage(f"Zoom: {int(nxt*100)}%  (Ctrl+0 to reset)", 2500)

    def zoom_out(self):
        v = self.current_view()
        if not v: return
        cur = v.zoomFactor()
        nxt = next((z for z in reversed(self.ZOOM_LEVELS) if z < cur - 0.01), self.ZOOM_LEVELS[0])
        v.setZoomFactor(nxt)
        self.statusBar().showMessage(f"Zoom: {int(nxt*100)}%  (Ctrl+0 to reset)", 2500)

    def zoom_reset(self):
        v = self.current_view()
        if not v: return
        v.setZoomFactor(1.0)
        self.statusBar().showMessage("Zoom: 100%", 2000)

    def text_size(self, direction):
        v = self.current_view()
        if not v: return
        cur = getattr(v, "_text_size", 1.0)
        if direction == 0:   nxt = 1.0
        elif direction > 0:  nxt = min(3.0, round(cur + 0.1, 2))
        else:                nxt = max(0.3, round(cur - 0.1, 2))
        v._text_size = nxt
        v.page().runJavaScript(f"document.documentElement.style.fontSize='{int(nxt*100)}%'")
        self.statusBar().showMessage(f"Text size: {int(nxt*100)}%  (Ctrl+Shift+0 to reset)", 2500)

    def _apply_scroll(self, view=None):
        v = view or self.current_view()
        if not v: return
        lines = int(self.prefs.value("scroll_lines", 3))
        px = lines * 40
        js = (f"(function(){{if(window.__sbScroll)return;window.__sbScroll=true;"
              f"window.addEventListener('wheel',function(e){{"
              f"if(e.ctrlKey)return;e.preventDefault();"
              f"window.scrollBy({{top:e.deltaY>0?{px}:-{px},behavior:'smooth'}});"
              f"}},{{passive:false,capture:true}});}})();")
        v.page().runJavaScript(js)

    def toggle_fullscreen(self):
        if self.isFullScreen(): self.showNormal()
        else: self.showFullScreen()

    def show_find(self):
        self._find_bar.setVisible(True)
        self._find_close.setVisible(True)
        self._find_bar.setFocus()
        self._find_bar.selectAll()

    def hide_find(self):
        self._find_bar.setVisible(False)
        self._find_close.setVisible(False)
        v = self.current_view()
        if v: v.findText("")

    def _find_text(self, text):
        v = self.current_view()
        if v: v.findText(text)

    def add_mirror(self, url, mirror_url):
        """Queue a mirror URL for multi-source download."""
        self._dl_mirrors.setdefault(url, []).append(mirror_url)

    def _start_multi_download(self, item, mirrors):
        import fastdl as _fdl, os
        name = item.suggestedFileName() or "download"
        dl_dir = self.prefs.value("download_dir",
            QStandardPaths.writableLocation(
                QStandardPaths.StandardLocation.DownloadLocation))
        path = os.path.join(dl_dir, name)
        tmp = path + ".tmp"; sidecar = tmp + ".json"
        hdrs = {"User-Agent": self.current_view().page().profile().httpUserAgent()}
        urls = [item.url().toString()] + mirrors
        item.cancel()
        import threading
        threading.Thread(target=lambda: _fdl.start_multi(urls, tmp, path, hdrs, sidecar),
                         daemon=True).start()
        self.statusBar().showMessage(
            f"Multi-source download: {name} ({len(urls)} mirrors)", 5000)

    def _on_amp_canon(self, view, canonical):
        if not canonical or not isinstance(canonical, str): return
        current = view.url().toString()
        clean = privdata.deamp_url(current)
        target = privdata.valid_canonical(current, canonical) or clean
        if target and target != current:
            view.setUrl(QUrl(target))

    def view_source(self):
        v = self.current_view()
        if not v: return
        self.add_tab("view-source:" + v.url().toString())

    def devtools_config(self):
        return devtools.clean_devtools_config({
            "enabled": self.prefs.value("devtools/enabled", True, type=bool),
            "mode": self.prefs.value("devtools/mode", "tab"),
            "remote_debugging": self.prefs.value("devtools/remote_debugging", False, type=bool),
            "remote_port": self.prefs.value("devtools/remote_port", 9222, type=int),
            "js_enabled": self.prefs.value("devtools/js_enabled", True, type=bool),
        })

    def save_devtools_config(self, cfg):
        c = devtools.clean_devtools_config(cfg)
        self.prefs.setValue("devtools/enabled", c["enabled"])
        self.prefs.setValue("devtools/mode", c["mode"])
        self.prefs.setValue("devtools/remote_debugging", c["remote_debugging"])
        self.prefs.setValue("devtools/remote_port", c["remote_port"])
        self.prefs.setValue("devtools/js_enabled", c["js_enabled"])
        try:
            self.profile.settings().setAttribute(
                QWebEngineSettings.WebAttribute.JavascriptEnabled, c["js_enabled"])
        except Exception:
            pass
        self.statusBar().showMessage(
            "Developer Tools settings saved" + (" (restart to apply remote debugging port)" if c["remote_debugging"] else ""),
            5000,
        )

    def open_devtools_settings(self):
        devtools.make_settings_dialog(self).exec()

    def open_extensions(self):
        extensions.make_manager_dialog(self).exec()

    def reload_extensions(self):
        """Rebuild QWebEngineScript entries on this profile for all enabled extensions."""
        scripts = self.profile.scripts()
        for existing in list(scripts.toList()):
            if existing.name().startswith("sb_ext_"):
                scripts.remove(existing)
        for ext in self.ext_store.enabled_extensions():
            code = extensions.build_injection_script(ext)
            if not code:
                continue
            sc = QWebEngineScript()
            sc.setName("sb_ext_" + ext["id"])
            sc.setSourceCode(code)
            run_at = (ext.get("scripts") or [{}])[0].get("run_at", "document_idle")
            if run_at == "document_start":
                sc.setInjectionPoint(QWebEngineScript.InjectionPoint.DocumentCreation)
            elif run_at == "document_end":
                sc.setInjectionPoint(QWebEngineScript.InjectionPoint.DocumentReady)
            else:
                sc.setInjectionPoint(QWebEngineScript.InjectionPoint.Deferred)
            sc.setWorldId(QWebEngineScript.ScriptWorldId.ApplicationWorld)
            sc.setRunsOnSubFrames(False)
            scripts.insert(sc)

    def hard_reload(self):
        v = self.current_view()
        if v:
            v.page().triggerAction(QWebEnginePage.WebAction.ReloadAndBypassCache)

    def open_devtools(self):
        cfg = self.devtools_config()
        if not cfg["enabled"]:
            self.statusBar().showMessage("Developer Tools are disabled in Developer Tools settings.", 4000)
            return
        v = self.current_view()
        if not v:
            return
        mode = cfg["mode"]
        if mode == "window":
            from PyQt6.QtWidgets import QMainWindow as _QMW
            win = _QMW(self)
            win.setWindowTitle("Developer Tools — " + (v.title() or v.url().host() or "Page"))
            win.resize(1000, 680)
            dv = QWebEngineView(win)
            win.setCentralWidget(dv)
            v.page().setDevToolsPage(dv.page())
            win.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
            win.show()
            return
        if mode in ("bottom", "right"):
            from PyQt6.QtWidgets import QDockWidget as _QDock
            area = Qt.DockWidgetArea.BottomDockWidgetArea if mode == "bottom" else Qt.DockWidgetArea.RightDockWidgetArea
            dock = getattr(self, "_devtools_dock", None)
            if dock is not None:
                try:
                    dock.close()
                except RuntimeError:
                    pass
            dock = _QDock("Developer Tools", self)
            dv = QWebEngineView(dock)
            dock.setWidget(dv)
            dock.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
            v.page().setDevToolsPage(dv.page())
            self.addDockWidget(area, dock)
            self._devtools_dock = dock
            return
        dv = self.add_tab(None, title="DevTools")
        v.page().setDevToolsPage(dv.page())

    def build_developer_menu(self, mb):
        m = mb.addMenu("Developer")
        self.action(m, "Open DevTools", self.open_devtools, "Ctrl+Shift+I")
        self.action(m, "Developer Tools settings…", self.open_devtools_settings)
        m.addSeparator()
        self.action(m, "Extensions manager…", self.open_extensions, "Ctrl+Shift+X")
        self.action(m, "Reload extensions", self.reload_extensions)
        m.addSeparator()
        self.action(m, "Hard reload (ignore cache)", self.hard_reload, "Ctrl+F5")
        self.action(m, "View page source", self.view_source)

    def wheelEvent(self, event):
        if event.modifiers() & Qt.KeyboardModifier.ControlModifier:
            if event.angleDelta().y() > 0: self.zoom_in()
            else: self.zoom_out()
            event.accept()
        else:
            super().wheelEvent(event)

    # ── time zone that matches the mock location ─────────────────────────────
    # ── Connection menu: countries (Tor / my servers), kill switch, exit check ──────────────────────────────
    def restore_route(self, router):
        r = str(self.prefs.value("gateway/route", "direct") or "direct").split(":")
        if r[0] == "tor":
            cc = r[1] if len(r) > 1 and r[1] else None
            router.use_tor(cc)
            if cc:
                self.apply_route_location(cc)
        elif r[0] == "server" and len(r) > 2 and router.use_server(r[1], int(r[2] or 0)):
            self.apply_route_location(r[1])
        else:
            router.use_direct()

    def select_route(self, kind, cc="", idx=0):
        """Switch country NOW (new connections only). kind: direct | tor | server"""
        r = self.router
        if kind == "direct":
            r.use_direct(); key = "direct"
        elif kind == "tor":
            r.use_tor(cc or None); key = f"tor:{(cc or '').lower()}"
        else:
            if not r.use_server(cc, idx):
                self.statusBar().showMessage(r.error, 6000); return False
            key = f"server:{cc.upper()}:{idx}"
        self.prefs.setValue("gateway/route", key)
        self.apply_route_location(cc if kind in ("tor", "server") else "")
        self.refresh_conn_label()
        return True

    def apply_route_location(self, cc):
        """Make the mock location (and so the clock) agree with the country you are connected through."""
        if not self.prefs.value("gateway/match_location", True, type=bool):
            return
        place = tzspoof.default_place(cc) if cc else None
        for win in list(Browser.windows):
            L = getattr(win, "location", None)
            if L is None:
                continue
            if place:
                if getattr(win, "_loc_before_route", None) is None:
                    win._loc_before_route = L.mode
                L.set_mode("simulated")
                L.apply_location(place[1], place[2], 50, cc.upper(), "", place[0])
            elif getattr(win, "_loc_before_route", None) is not None:
                L.set_mode(win._loc_before_route); win._loc_before_route = None

    def refresh_conn_label(self):
        if getattr(self, "router", None) is None:
            return
        st = self.router.status()
        bad = st["error"] or (st["blocked"] and not st["busy"])
        self.conn_lbl.setText("  " + ("⛔ " if bad else "🌐 " if st["kind"] != "direct" else "") + st["text"] + "  ")
        self.conn_lbl.setStyleSheet("color:#d33;font-weight:600" if bad else "color:#2a8a3c;font-weight:600" if st["kind"] != "direct" and not st["busy"] else "")

    def build_connection_menu(self, mb):
        m = mb.addMenu("Connection")
        m.aboutToShow.connect(lambda: self._fill_connection_menu(m))

    def _country_name(self, cc):
        try:
            c = self.location.db.get_country(cc.upper())
            return f"{cc.upper()}  {c.name}" if c else cc.upper()
        except Exception:
            return cc.upper()

    def _fill_connection_menu(self, m):
        m.clear()
        if GATEWAY is None:
            self.action(m, "Turn on the country gateway (restart needed)...", self.toggle_gateway)
            m.addSeparator()
            a = m.addAction("Lets you switch country with one click (Tor, or your own servers) with a kill switch.")
            a.setEnabled(False)
            return
        r = self.router
        st = m.addAction(r.status()["text"]); st.setEnabled(False)
        m.addSeparator()
        d = self.action(m, "Direct (no VPN)", lambda: self.select_route("direct"), checkable=True, checked=(r.route["kind"] == "direct"))
        tor = m.addMenu("Tor  (free, slower)")
        self.action(tor, "Any exit", lambda: self.select_route("tor"), checkable=True, checked=(r.route["kind"] == "tor" and not r.route["cc"]))
        tor.addSeparator()
        ex = r.exit_countries()
        for cc in sorted(ex, key=lambda c: self._country_name(c)):
            n = f"  ({ex[cc]} exits)" if ex[cc] else ""
            self.action(tor, self._country_name(cc) + n, lambda _=False, c=cc: self.select_route("tor", c),
                        checkable=True, checked=(r.route["kind"] == "tor" and r.route["cc"] == cc))
        mine = m.addMenu("My servers")
        if not r.servers:
            mine.addAction("none yet: use 'Edit my country servers...'").setEnabled(False)
        for cc in sorted(r.servers, key=lambda c: self._country_name(c)):
            for i, sv in enumerate(r.servers[cc]):
                self.action(mine, f"{self._country_name(cc)}  -  {sv['label']}", lambda _=False, c=cc, k=i: self.select_route("server", c, k),
                            checkable=True, checked=(r.route["kind"] == "server" and r.route["cc"] == cc and r.route["label"] == sv["label"]))
        m.addSeparator()
        self.action(m, "Kill switch: block everything if the route fails", self.set_kill_switch, checkable=True, checked=r.kill_switch)
        self.action(m, "Match mock location and clock to the country", self.set_match_location, checkable=True,
                    checked=self.prefs.value("gateway/match_location", True, type=bool))
        self.action(m, "Check my exit address...", self.check_exit_address)
        self.action(m, "Edit my country servers...", self.edit_country_servers)
        self.action(m, "Tor program...", self.choose_tor)
        m.addSeparator()
        self.action(m, "Turn the country gateway off (restart needed)", self.toggle_gateway)

    def toggle_gateway(self, *_):
        on = GATEWAY is None
        self.prefs.setValue("gateway/enabled", on)
        QMessageBox.information(self, "Country gateway", ("The country gateway is ON from the next start." if on else
                                "The country gateway is OFF from the next start.") + "\nRestart Simple Browser to apply it.")

    def set_kill_switch(self, on):
        self.router.kill_switch = bool(on); self.prefs.setValue("gateway/kill_switch", bool(on))

    def set_match_location(self, on):
        self.prefs.setValue("gateway/match_location", bool(on))

    def edit_country_servers(self):
        text, ok = QInputDialog.getMultiLineText(self, "My country servers",
            "One server per line:  <country code>  <address>  [name]\nExamples:  DE socks5://user:password@host:1080 Frankfurt   |   US http://host:8080",
            self.router.servers_text())
        if ok:
            errs = self.router.save_servers(text)
            QMessageBox.warning(self, "My country servers", "Not saved:\n" + "\n".join(errs)) if errs else self.statusBar().showMessage("Servers saved.", 4000)

    def choose_tor(self):
        from PyQt6.QtWidgets import QFileDialog
        cur = self.router.tor_path or torctl_find()
        path, _ = QFileDialog.getOpenFileName(self, "Choose tor.exe (inside Tor Browser or the Tor Expert Bundle)", cur or "", "tor (tor.exe tor);;All files (*)")
        if path:
            self.router.tor_path = path; self.prefs.setValue("gateway/tor_path", path)

    def check_exit_address(self):
        self.statusBar().showMessage("Checking the address websites see...", 15000)
        def job():
            try:
                got = self.router.check_exit(); self._exit_result = (True, got)
            except Exception as e:
                self._exit_result = (False, str(e))
        import threading as _th
        t = _th.Thread(target=job, daemon=True); t.start()
        def show():
            if t.is_alive():
                QTimer.singleShot(300, show); return
            ok, got = self._exit_result
            if ok:
                want = self.router.route["cc"]
                note = "" if not want else ("\n\nMatches the country you chose." if got["loc"] == want else f"\n\nNOTE: you chose {want} but the exit is in {got['loc']}.")
                QMessageBox.information(self, "Your exit address", f"Websites see: {got['ip']}\nCountry: {got['loc']}{note}")
            else:
                QMessageBox.warning(self, "Your exit address", "Could not check: " + got)
            self.statusBar().clearMessage()
        show()

    def tz_for_host(self, host):
        """IANA time zone that goes with the mock location for this site, or None (real location / blocked / off)."""
        try:
            L = self.location
            if not L.enabled or not self.prefs.value("location/match_timezone", True, type=bool):
                return None
            rule = L.sites.get(host)
            if rule:
                if rule.get("mode") != "simulated":
                    return None
                loc = rule.get("profile") if isinstance(rule.get("profile"), dict) else None
            elif L.mode == "simulated":
                loc = None
            else:
                return None
            loc = loc if (loc and "latitude" in loc and "longitude" in loc) else (L.current or {})
            if "latitude" not in loc:
                return None
            return tzspoof.zone_for(loc.get("country"), float(loc["latitude"]), float(loc["longitude"]))
        except Exception:
            return None

    def update_tz_script(self, view, host):
        old = getattr(view, "tz_script", None)
        if old is not None:
            view.page().scripts().remove(old)
            view.tz_script = None
        code = tzspoof.script(self.tz_for_host(host))
        if not code:
            return
        sc = QWebEngineScript()
        sc.setName("sb-tz"); sc.setSourceCode(code)
        sc.setInjectionPoint(QWebEngineScript.InjectionPoint.DocumentCreation)
        sc.setWorldId(QWebEngineScript.ScriptWorldId.MainWorld)
        sc.setRunsOnSubFrames(True)
        view.page().scripts().insert(sc)
        view.tz_script = sc

    def _schedule_warmup(self, text):
        if self.proxy.active:
            return
        self._warmup_text = text
        self._warmup_timer.start(180)

    def _warmup_bar(self, text):
        """DNS+TCP warmup while the user types a URL — fires preconnect in the current tab."""
        if self.proxy.active:
            return
        try:
            from urllib.parse import urlsplit as _us
            t = text.strip()
            if not t or len(t) < 6 or " " in t or "." not in t:
                return
            if not t.startswith(("http://", "https://")):
                t = "https://" + t
            sp = _us(t)
            host = (sp.hostname or "").lower()
            if not host or len(host) < 4 or host.endswith(".sb.invalid"):
                return
            tl = getattr(self, "trackers", None)
            if tl is not None and tl.match(host):
                return
            origin = f"{sp.scheme}://{sp.netloc}"
            v = self.current_view()
            if not v:
                return
            o_json = json.dumps(origin)
            js = ("(function(){var o=" + o_json + ",o2=o+'/';"
                  "var ex=document.head&&document.head.querySelectorAll('link[rel=preconnect]');"
                  "if(ex){for(var i=0;i<ex.length;i++){if(ex[i].href===o||ex[i].href===o2)return;}}"
                  "var l=document.createElement('link');l.rel='preconnect';l.href=o;"
                  "document.head&&document.head.appendChild(l);})()")
            v.page().runJavaScript(js)
        except Exception:
            pass

    # ── reader mode ──────────────────────────────────────────────────────────
    READER_HOST = "reader.sb.invalid"

    def toggle_reader(self):
        v = self.current_view()
        if not v or v.url().scheme() not in ("http", "https", "file"):
            return
        if v.url().host() == self.READER_HOST:
            v.back()
            return
        v.page().runJavaScript(reader.READER_JS,
            lambda r, _v=v, _u=v.url().toString(): self._show_reader(_v, r, _u))

    def _show_reader(self, view, result, original_url):
        if isinstance(result, dict) and result.get("wordCount", 0) > 50:
            mins = max(1, result["wordCount"] // 200)
            h = reader.reader_page_html(
                result.get("title", "") or view.title(),
                result.get("byline", ""), result.get("content", ""), original_url)
            view.setHtml(h, QUrl(f"https://{self.READER_HOST}/"))
            self.statusBar().showMessage(
                f"Reader mode  ·  ~{mins} min read  ·  Press F9 or ✕ to exit", 6000)
        else:
            view.page().toHtml(
                lambda html, u=original_url: self._show_reader_python(view, html, u))

    def _show_reader_python(self, view, html, original_url):
        title, byline, content = reader.extract_article(html, original_url)
        if not content:
            self.statusBar().showMessage("Reader mode: no article found on this page.", 5000)
            return
        view.setHtml(reader.reader_page_html(title, byline, content, original_url),
                     QUrl(f"https://{self.READER_HOST}/"))
        self.statusBar().showMessage("Reader mode  ·  Press F9 or ✕ to exit", 5000)

    # ── shields ───────────────────────────────────────────────────────────────
    def shields_bad_domains(self):
        return getattr(self, "_bad_domains", set())

    def on_shields_event(self, view, kind, url, reason):
        msg = (f"Blocked redirect to {url[:70]}" if kind == "redirect"
               else f"Pop-up blocked: {url[:70] or reason}")
        self.statusBar().showMessage(msg, 7000)

    def show_shields(self):
        self.open_page("shields", "Content filtering",
                       lambda: contentfilter.ContentPage(self))
        self.pages["shields"].refresh()

    def update_shields_menu(self, *_):
        pass

    def set_shields_mode(self, mode):
        """Off / Standard / Aggressive, from the Content filtering page."""
        if mode not in ("off", "standard", "aggressive"):
            return
        self.shields.set("mode", mode)
        self.shields.rebuild()
        self.statusBar().showMessage(f"Shields: {mode}", 3000)

    def prune_history(self):
        try:
            days = int(self.prefs.value("privacy/retention_days", 0))
        except (TypeError, ValueError):
            days = 0
        if days > 0:
            self.history.data, n = privdata.prune_history(
                self.history.data, time.time(), days)
            if n:
                self.history.save()
                self.statusBar().showMessage(
                    f"History: removed {n} old entry/entries.", 4000)

    def apply_recall(self):
        """Exclude this window from Windows screenshot/Recall capture."""
        try:
            import ctypes
            on = self.prefs.value("privacy/recall", False, type=bool)
            ctypes.windll.dwmapi.DwmSetWindowAttribute(
                int(self.winId()), 35,
                ctypes.byref(ctypes.c_int(1 if on else 0)), 4)
        except Exception:
            pass

    # ── cooling ───────────────────────────────────────────────────────────────
    def on_cooling_level(self, new, old):
        """The cooling level changed: do this window's share (sleep tabs, pause animations, lighter graphics)."""
        m = self.cooling
        self.cooling_level = new
        self.cool_anim = new >= 2 and m.get_bool("pause_anim", True)
        cur = self.current_view()
        for v in self.web_views():
            self.apply_cool_css(v, self.cool_anim)
            if new >= 1 and v is not cur:
                self.freeze(v)
        self.apply_cool_gpu(new >= 3 and m.get_bool("gpu_off", True))
        self.update_cool_ui()
        if new > old:
            self.statusBar().showMessage(f"The PC is running hot - {cool.cd.LEVELS[new][0]} is on. {cool.cd.LEVELS[new][1]}", 12000)
        elif new == 0:
            self.statusBar().showMessage("Cooling is back to normal.", 6000)

    def apply_cool_css(self, view, on):
        js = ("(function(on){var id='__sb_cool_css',e=document.getElementById(id);if(on){if(!e){e=document.createElement('style');"
              "e.id=id;e.textContent='*,*::before,*::after{animation-play-state:paused!important;transition:none!important;"
              "scroll-behavior:auto!important}';(document.head||document.documentElement).appendChild(e);}}else if(e){e.remove();}})("
              + ("true" if on else "false") + ")")
        try:
            view.page().runJavaScript(js)
        except RuntimeError:
            pass

    def apply_cool_gpu(self, off):
        st, W = self.profile.settings(), QWebEngineSettings.WebAttribute
        for name in ("WebGLEnabled", "Accelerated2dCanvasEnabled"):
            a = getattr(W, name, None)
            if a is not None:
                st.setAttribute(a, not off)

    def update_cool_ui(self, *_):
        m = self.cooling
        self.cool_act.setVisible(m.level > 0)
        hot = m.snap.get("hot")
        self.cool_act.setToolTip(f"Cooling level {m.level}: {cool.cd.LEVELS[m.level][0]}"
                                 + (f" - hottest sensor {hot:.0f} °C" if hot is not None else "") + " - click for details")
        if hasattr(self, "cool_max_act"):
            for a, val in ((self.cool_max_act, m.manual == 3), (self.cool_auto_act, m.auto_enabled), (self.cool_mon_act, m.monitoring)):
                a.blockSignals(True)
                a.setChecked(val)
                a.blockSignals(False)

    def build_cooling_menu(self, mb):
        m = mb.addMenu("Cooling")
        self.action(m, "Cooling settings…", self.show_cooling)
        self.cool_max_act = self.action(m, "MAX COOLING now", lambda on: self.cooling.set_manual(3 if on else None), "Ctrl+Alt+F",
                                        True, self.cooling.manual == 3)
        self.cool_auto_act = self.action(m, "Automatic cooling", lambda on: self.cooling.set_auto(on), None, True, self.cooling.auto_enabled)
        self.cool_mon_act = self.action(m, "Temperature monitoring", lambda on: self.cooling.set_monitoring(on), None, True,
                                        self.cooling.monitoring)

    def show_cooling(self):
        self.open_page("cooling", "Cooling", lambda: cool.CoolingPage(self))
        self.pages["cooling"].refresh()

    # ---- voice: microphone, camera, voice changer, speech
    def make_voice_script(self, view):
        sc = QWebEngineScript()
        sc.setName("VoiceChanger")
        sc.setSourceCode(self.voice.script(view.voice_key))
        sc.setInjectionPoint(QWebEngineScript.InjectionPoint.DocumentCreation)
        sc.setWorldId(QWebEngineScript.ScriptWorldId.MainWorld)
        sc.setRunsOnSubFrames(True)
        return sc

    def voice_scripts_changed(self, live=True):
        """A voice profile changed: new pages get the new script AND pages that are already open get the new
        profile at once (on/off, tone values, microphone choice)."""
        for v in self.web_views():
            scripts = v.page().scripts()
            scripts.remove(v.voice_script)
            v.voice_script = self.make_voice_script(v)
            scripts.insert(v.voice_script)
        self.push_voice_state()
        self.push_voice_live()

    def push_voice_state(self, *_):
        """Mic allowed / camera allowed / mute, pushed into every open page (instant)."""
        m, c, mu = self.voice.mic_allowed, self.voice.cam_allowed, self.voice.muted
        for v in self.web_views():
            self.voice.call_api(v, f"(a.allow({str(m).lower()}, {str(c).lower()}), a.mute({str(mu).lower()}))")
        self.update_mic_ui()

    def push_voice_live(self):
        for v in self.web_views():
            prof = voicedata.find_site(v.url().host(), self.voice.sites) or self.voice.default_profile
            on = bool(prof.get("on"))
            expr = (f"(a.profile({str(on).lower()}, {json.dumps(voicedata.params_for(prof))}, "
                    f"{json.dumps(str(prof.get('device') or ''))}), a.status())")
            self.voice.call_api(v, expr, lambda st, _on=on: self._voice_live_done(st, _on))

    def _voice_live_done(self, st, on):
        """A call that opened its microphone BEFORE the changer was switched on keeps the plain microphone."""
        if on and isinstance(st, dict) and st.get("plain", 0) > 0 and st.get("calls", 0) == 0:
            self.statusBar().showMessage(
                "Voice changer is ON, but a call that is already running keeps your normal voice - "
                "leave and rejoin the call (or switch your mic off and on inside it).", 12000)

    def update_mic_ui(self):
        off = self.voice.muted or not self.voice.mic_allowed
        self.set_icon(self.mic_act, "mic_off" if off else "mic")
        self.mic_act.setToolTip("Microphone is " + ("OFF for websites" if not self.voice.mic_allowed else "MUTED" if self.voice.muted
                                                    else "live") + " - click to " + ("unmute" if off else "mute") + " (Ctrl+Alt+M)")
        if hasattr(self, "voice_mute_act"):
            for a, val in ((self.voice_mute_act, self.voice.muted), (self.voice_mic_act, self.voice.mic_allowed),
                           (self.voice_cam_act, self.voice.cam_allowed)):
                a.blockSignals(True)
                a.setChecked(val)
                a.blockSignals(False)

    def voice_permission(self, host, kinds, answer):
        """A page asked for the microphone and / or camera."""
        wp = self.window_perms if self.incognito else None
        decisions = [self.voice.decide(host, k, wp) for k in kinds]
        if "deny" in decisions:
            answer(False)
            return
        if all(d == "allow" for d in decisions):
            answer(True)
            return
        what = " and ".join({"mic": "microphone", "cam": "camera"}[k] for k in kinds)
        box = QMessageBox(QMessageBox.Icon.Question, "Permission request", f"{host or 'This page'} wants to use your {what}.", parent=self)
        box.setInformativeText("Allow it only if you trust this site." + (
            "\n\nThis is an incognito window: 'Always' is forgotten when it closes." if self.incognito else ""))
        once = box.addButton("Allow this time", QMessageBox.ButtonRole.AcceptRole)
        always = box.addButton("Always allow this site", QMessageBox.ButtonRole.AcceptRole)
        no = box.addButton("Block", QMessageBox.ButtonRole.RejectRole)
        never = box.addButton("Always block this site", QMessageBox.ButtonRole.RejectRole)
        box.setDefaultButton(no)
        box.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)

        def done(btn):
            if btn in (always, never):
                self.voice.remember(host, kinds, "allow" if btn is always else "deny", wp)
            answer(btn in (once, always))
        box.buttonClicked.connect(done)
        box.show()

    def build_voice_menu(self, mb):
        m = mb.addMenu("Voice")
        self.action(m, "Voice settings…", self.show_voice)
        self.voice_mute_act = self.action(m, "Mute microphone", lambda on: self.voice.set_muted(on), "Ctrl+Alt+M", True, self.voice.muted)
        self.voice_mic_act = self.action(m, "Allow websites to use the microphone", lambda on: self.voice.set_mic(on), None, True,
                                         self.voice.mic_allowed)
        self.voice_cam_act = self.action(m, "Allow websites to use the camera", lambda on: self.voice.set_cam(on), None, True,
                                         self.voice.cam_allowed)
        m.addSeparator()
        self.action(m, "Test microphone…", self.open_voice_test)

    def show_voice(self):
        self.open_page("voice", "Voice", lambda: voice.VoicePage(self))
        self.pages["voice"].refresh()

    def open_voice_test(self):
        v = self.add_tab(None, title="Mic test")
        v.setHtml(voicejs.TEST_PAGE, QUrl(f"https://{voicejs.TEST_HOST}/"))
        return v

    # ---- tracking inspector, blocklists, per-site privacy
    def remember_view(self, index):
        w = self.tabs.widget(index)
        if isinstance(w, WebView):
            self.last_view = w                                   # the page the inspector should look at

    def inspect_view(self):
        v = self.last_view
        try:
            if v is not None and self.tabs.indexOf(v) >= 0:
                return v
        except RuntimeError:
            pass
        return self.current_view()

    def proxy_label(self):
        return "through your VPN / proxy (" + PROXY.label() + ")" if PROXY.active else "direct connection (your real IP address is visible)"

    def show_inspector(self):
        self.open_page("inspect", "Tracking", lambda: inspector.InspectPage(self))
        self.pages["inspect"].refresh()

    def site_privacy(self):
        v = self.inspect_view()
        host = v.url().host() if v else ""
        anonmode.SitePrivacyDialog(self, host).exec()

    def apply_tracker_settings(self):
        self.trackers.set_enabled({c: self.prefs.value("trackers/" + c, trackdata.DEFAULT_ON[c], type=bool)
                                   for c in trackdata.CATS})

    def reload_lists(self):
        custom, self.list_info = self.lists.load_all()
        self.trackers.set_custom(custom)
        self.apply_tracker_settings()

    def _reload_lists_async(self):
        lists = self.lists

        def work():
            try:
                custom, info = lists.load_all()
                self.trackers_loaded.emit(custom, info)
            except Exception:
                pass
        threading.Thread(target=work, daemon=True).start()

    def _on_trackers_loaded(self, custom, info):
        self.list_info = info
        self.trackers.set_custom(custom)
        self.apply_tracker_settings()

    def update_lists_async(self, force=False):
        """Download every web blocklist in a background thread. Never used when it could bypass a proxy / kill switch."""
        srcs = self.lists.sources()
        if GATEWAY is not None:
            if GATEWAY.upstream.get("kind") == "direct":
                mode, purl = "direct", None
            else:
                self.lists_updated.emit("List downloads are switched off while a VPN / Tor route or kill switch is active "
                                        "(they would use or bypass your route).")
                return
        else:
            mode, purl = trackdata.update_mode(PROXY)
        if not srcs:
            self.lists_updated.emit("No web lists added yet.")
            return
        if mode == "blocked":
            self.lists_updated.emit("List downloads are switched off while a SOCKS5 / HTTPS proxy is set (they would bypass "
                                    "it). Put list files into the lists folder by hand instead.")
            return
        if self.anon.enabled and self.anon.net.get("require_proxy") and not PROXY.active:
            self.lists_updated.emit("List download skipped: the kill switch is on and no proxy is configured.")
            return
        lists = self.lists

        def work():
            ok, fail = 0, []
            for s in srcs:
                try:
                    lists.update_source(s["url"], mode, purl)
                    ok += 1
                except Exception as e:                           # one bad list must not stop the others
                    fail.append(f"{s['name']}: {e}")
            self.lists_updated.emit(f"{ok} list(s) updated." + ("  Problems: " + "; ".join(fail) if fail else ""))
        threading.Thread(target=work, daemon=True).start()

    def on_lists_updated(self, msg):
        self.reload_lists()
        self.prefs.setValue("trackers/last_update", time.time())
        self.statusBar().showMessage(msg, 8000)

    # ---- anonymous sessions
    def update_session_label(self, state, reason, left, idle):
        parts = [f"🕶 {self.identity['name']}"]
        parts.append(f"{sessiondata.fmt_dur(left)} left ({reason})" if left is not None else "no time limit")
        parts.append(f"idle {sessiondata.fmt_dur(idle)}")
        self.session_lbl.setText("   ·   ".join(parts))
        self.session_lbl.setStyleSheet("color:#c0262d;font-weight:600;" if state == "warn" else "")

    def alert_session(self):
        QApplication.alert(self, 0)                              # flashes the taskbar button

    def show_sessions(self):
        self.open_page("sessions", "Sessions", lambda: sessions.SessionsPage(self))

    def extend_session(self):
        if self.incognito:
            self.sessions.extend(self)
        else:
            self.statusBar().showMessage("Only anonymous (incognito) sessions have a timer", 4000)

    def end_this_session(self):
        if self.incognito:
            self.sessions.end(self, "ended by you")
        else:
            self.statusBar().showMessage("This is your normal window - use End ALL anonymous sessions or close it", 4000)

    def end_all_sessions(self):
        n = self.sessions.end_all("ended by you")
        self.statusBar().showMessage(f"{n} anonymous session(s) ended" if n else "No anonymous sessions are open", 5000)

    def erase_temp_downloads(self):
        """Overwrite, then delete, this session's temporary download folder. Returns (erased, could_not_erase)."""
        d, erased, left = self.session_tmp, 0, 0
        if not d:
            return 0, 0
        for root, _dirs, files in os.walk(d):
            for f in files:
                p = os.path.join(root, f)
                try:
                    size = os.path.getsize(p)
                    if size <= 50 * 1024 * 1024:                  # big files are just deleted (overwriting would take long)
                        with open(p, "r+b") as fh:
                            for _ in range(0, size, 1 << 20):
                                fh.write(b"\0" * min(1 << 20, size))
                            fh.flush()
                            os.fsync(fh.fileno())
                    os.remove(p)
                    erased += 1
                except OSError:
                    left += 1
        shutil.rmtree(d, ignore_errors=True)
        return erased, left

    def finish_session(self):
        """Everything that happens when an anonymous session ends, however it ends."""
        if self.session_ended:
            return
        self.session_ended = True
        self.sessions.forget(self)
        self.downloads.shutdown()
        if self in Browser.windows:
            Browser.windows.remove(self)
        prof = self.profile
        try:
            prof.cookieStore().deleteAllCookies()
            prof.clearHttpCache()
        except Exception:
            pass
        erased, left = self.erase_temp_downloads()
        i = self.identity
        rep = sessiondata.make_report(i["name"], i["started"], time.time(), self.end_reason or "closed by you",
                                      i["pages"], len(self.cookies), erased, left, prof.isOffTheRecord())
        QTimer.singleShot(4000, prof.deleteLater)                # only after its pages are gone
        self.sessions.add_report(rep, prof)                      # ...and 7 s later the manager checks it really went

    def run_privacy_selftest(self):
        """Opens a page that checks, in this very engine, that every protection that is switched on really works."""
        v = self.add_tab(None, title="Self-test")
        v.setHtml(self.anon.selftest_html(), QUrl("https://selftest.sb.invalid/"))
        return v

    def emergency_wipe(self, confirm=True):
        if confirm and QMessageBox.question(
                self, "Emergency wipe",
                "Delete cookies, cache, browsing history, the saved session and visited-link memory, close all "
                "incognito windows and blank every open page?\n\n(Website storage of normal windows cannot be cleared "
                "from here - use incognito windows for storage that never persists.)") != QMessageBox.StandardButton.Yes:
            return False
        self.sessions.end_all("emergency wipe")
        self._wipe_until = time.time() + 4.0                     # pages that finish loading now must not write history
        pr = self.profile
        try:
            pr.cookieStore().deleteAllCookies()
            pr.clearHttpCache()
            pr.clearAllVisitedLinks()
        except Exception:
            pass
        self.cookies.clear()
        self.cookie_objs.clear()
        self.monitor.clear()
        self.history.data[:] = []
        self.history.save()
        self.session.data = {}
        self.session.save()
        for v in self.web_views():
            v.setUrl(QUrl("about:blank"))
        page = self.pages.get("history")
        if page is not None and self.tabs.indexOf(page) >= 0:
            page.refresh()
        self.statusBar().showMessage("Emergency wipe done", 8000)
        return True

    # ---- icons (the theme engine is themes.py; the pictures come from iconset.py)
    def set_icon(self, act, role, text=None):
        """Give a toolbar button its picture; with 'text symbols' (no picture) it shows the symbol instead."""
        act.setIcon(self.iconset.icon(role, light=self.incognito))
        act.setText(text if text is not None else self.iconset.glyph(role))

    def apply_icons(self, *_):
        if self.incognito:
            self.setStyleSheet(self.iconset.window_sheet())     # the purple look, on top of whatever theme is active
        for role, act in self.icon_actions.items():
            if role != "star":                                   # the star changes with the page (see refresh_star)
                self.set_icon(act, role)
        self.set_icon(self.vpn_act, "vpn")
        self.vpn_act.setText("🛡 VPN" if self.vpn_act.icon().isNull() else "VPN")
        self.refresh_popup_btn()
        ic = self.iconset.icon("private_tab", light=self.incognito)
        self.private_icon = ic if not ic.isNull() else self.make_private_icon()
        self.refresh_star()
        self.update_mic_ui()
        self.apply_privacy()

    def on_theme_message(self, msg):
        self.statusBar().showMessage(msg, 8000)

    def install_files(self, paths=None):
        """Install theme / icon files (from the menu, a drag-and-drop, or a theme file opened in a tab)."""
        if paths is None:
            paths, _ = QFileDialog.getOpenFileNames(
                self, "Install theme or icon file", "",
                "Theme and icon files (*.qss *.json *.zip *.sbtheme *.png *.svg *.ico *.jpg *.jpeg *.webp);;All files (*)")
        if not paths:
            return
        ok, bad = self.iconset.install(paths)
        if ok:
            self.statusBar().showMessage("  ·  ".join(ok), 9000)
        if bad:
            QMessageBox.warning(self, "Themes and icons", "\n".join(bad))

    def dragEnterEvent(self, e):
        if e.mimeData().hasUrls() and any(u.isLocalFile() and iconset.IconSet.is_installable(u.toLocalFile())
                                          for u in e.mimeData().urls()):
            e.acceptProposedAction()

    def dropEvent(self, e):
        paths = [u.toLocalFile() for u in e.mimeData().urls()
                 if u.isLocalFile() and iconset.IconSet.is_installable(u.toLocalFile())]
        if paths:
            e.acceptProposedAction()
            self.install_files(paths)

    # ---- incognito
    def new_incognito(self, url=None):
        w = Browser(incognito=True, parent_browser=self.parent_browser or self, start_url=url)
        w.show()
        return w

    def incognito_this_page(self):
        v = self.current_view()
        u = v.url().toString() if v else ""
        self.new_incognito(u if u and u != "about:blank" else None)

    # ---- menus
    def action(self, menu, text, slot, shortcut=None, checkable=False, checked=False):
        a = QAction(text, self)
        if shortcut:
            a.setShortcut(QKeySequence(shortcut))
        if checkable:
            a.setCheckable(True)
            a.setChecked(checked)
            a.toggled.connect(slot)
        else:
            a.triggered.connect(lambda _=False: slot())
        menu.addAction(a)
        return a

    def build_menus(self):
        mb = self.menuBar()
        m = mb.addMenu("Bookmarks")
        self.action(m, "Bookmark this page", self.toggle_bookmark, "Ctrl+D")
        self.action(m, "Show all bookmarks", self.show_bookmarks, "Ctrl+Shift+O")
        self.action(m, "Show bookmarks bar", self.toggle_bm_bar, "Ctrl+Shift+B",
                    True, not self.bm_bar.isHidden())

        m = mb.addMenu("History")
        self.action(m, "Show history", self.show_history, "Ctrl+H")
        self.action(m, "Reopen closed tab", self.reopen_closed, "Ctrl+Shift+T")
        m.addSeparator()
        self.action(m, "Clear browsing history…", self.clear_history)

        m = mb.addMenu("Downloads")
        self.action(m, "Show downloads", self.show_downloads, "Ctrl+J")
        self.action(m, "Change download folder…", self.change_download_dir)
        self.action(m, "Fast downloads (multiple connections)",
                    lambda on: self.prefs.setValue("fast_downloads", on), None,
                    True, self.fast_enabled())
        sub = m.addMenu("Connections per download")
        group = QActionGroup(self)
        group.setExclusive(True)
        for n in (0, 1, 2, 4, 8, 16):
            a = QAction("Auto (by file size)" if n == 0 else str(n), self, checkable=True)
            a.setChecked(n == self.connections())
            a.triggered.connect(lambda _=False, n=n: self.prefs.setValue("connections", n))
            group.addAction(a)
            sub.addAction(a)
        lim_menu = m.addMenu("Download speed limit")
        lim_group = QActionGroup(self)
        lim_group.setExclusive(True)
        self.lim_actions = {}
        fastdl.set_limit(self.speed_limit() * 1_000_000)
        for mbs in (0, 1, 2, 5, 10, 20, 50):
            a = QAction("Unlimited" if mbs == 0 else f"{mbs} MB/s", self, checkable=True)
            a.setChecked(mbs == self.speed_limit())
            a.triggered.connect(lambda _=False, mbs=mbs: self.set_speed_limit(mbs))
            lim_group.addAction(a)
            lim_menu.addAction(a)
            self.lim_actions[mbs] = a
        self.lim_actions["custom"] = custom = QAction("Custom…", self, checkable=True)
        custom.triggered.connect(lambda _=False: self.custom_speed_limit())
        lim_group.addAction(custom)
        lim_menu.addAction(custom)
        self.refresh_speed_menu()
        self.action(m, "Ask where to save each file",
                    lambda on: self.prefs.setValue("ask_save", on), None,
                    True, self.ask_save())

        self.build_engine_menu(mb)
        self.build_location_menu(mb)

        m = mb.addMenu("Options")
        self.action(m, "New incognito window", self.new_incognito, "Ctrl+Shift+N")
        self.action(m, "Open this page in an incognito window", self.incognito_this_page)
        m.addSeparator()
        self.private_act = self.action(
            m, "Invisible mode: hide address bar and tab names", self.set_private,
            "Ctrl+Shift+E", True, self.private_ui)
        self.action(m, "Block ads and trackers", self.toggle_ads, None, True, self.blocker.enabled)
        self.action(m, "Sleep background tabs (saves CPU/RAM)", self.toggle_sleep, None, True, self.sleep_enabled)
        self.action(m, "Restore tabs on startup",
                    lambda on: self.prefs.setValue("restore_session", on), None,
                    True, self.prefs.value("restore_session", True, type=bool))
        m.addSeparator()
        self.action(m, "Clear cache and cookies", self.clear_data)

    # ---- tabs
    def current_view(self):
        w = self.tabs.currentWidget()
        return w if isinstance(w, WebView) else None

    def with_view(self, fn):
        v = self.current_view()
        if v:
            fn(v)

    def tab_url(self, view):
        return view.pending_url or view.url()

    def _on_fullscreen(self, req, view):
        """Video players (YouTube, Netflix ...) ask to go fullscreen: accept it."""
        req.accept()
        if req.toggleOn():
            view.setParent(None)
            view.showFullScreen()
            view._fs_exit = QShortcut(QKeySequence("Escape"), view)
            view._fs_exit.activated.connect(lambda: self._exit_fullscreen(view))
        else:
            self._exit_fullscreen(view)

    def _exit_fullscreen(self, view):
        idx = getattr(view, "_fs_tab_idx", None)
        view.showNormal()
        self.tabs.insertTab(idx if idx is not None else self.tabs.count(), view, view.real_title or "")
        self.tabs.setCurrentWidget(view)
        if hasattr(view, "_fs_exit"):
            view._fs_exit.deleteLater()
            del view._fs_exit

    def add_tab(self, url=None, pending=None, title=None, activate=True):
        view = WebView(self)
        view.real_title = title or "New Tab"
        idx = self.tabs.addTab(view, "")
        self.set_tab_label(view)
        if activate:
            self.tabs.setCurrentIndex(idx)
        view.titleChanged.connect(lambda t, v=view: self.set_tab_label(v, title=t or "New Tab"))
        view.iconChanged.connect(lambda ic, v=view: self.set_tab_label(v, icon=ic))
        view.urlChanged.connect(lambda u, v=view: self.on_url_changed(u, v))
        view.loadFinished.connect(lambda ok, v=view: self.on_load_finished(ok, v))
        view.page().loadStarted.connect(lambda v=view: self.popup_reset(v))
        view.page().recentlyAudibleChanged.connect(lambda a, v=view: self.on_audible(v, a))
        view.page().fullScreenRequested.connect(
            lambda req, v=view: (setattr(v, "_fs_tab_idx", self.tabs.indexOf(v)), self._on_fullscreen(req, v)))
        if pending is not None:
            view.pending_url = pending
        elif url is not None:
            view.setUrl(url)
        self.session_timer.start(2000)
        return view

    def open_page(self, key, title, factory):
        w = self.pages.get(key)
        if w is not None and self.tabs.indexOf(w) >= 0:
            self.tabs.setCurrentWidget(w)
            return
        w = factory()
        self.pages[key] = w
        w.real_title = title
        idx = self.tabs.addTab(w, title)
        self.set_tab_label(w)
        self.tabs.setCurrentIndex(idx)

    # ---- download speed limit: any value you like
    def refresh_speed_menu(self):
        cur = self.speed_limit()
        presets = [k for k in self.lim_actions if k != "custom"]
        is_custom = cur not in presets
        for k, a in self.lim_actions.items():
            a.setChecked((k == "custom") if is_custom else (k == cur))
        self.lim_actions["custom"].setText(f"Custom… ({cur:g} MB/s)" if is_custom else "Custom…")

    def custom_speed_limit(self):
        v, ok = QInputDialog.getDouble(self, "Download speed limit", "Highest speed in MB per second\n(0 = no limit):",
                                       self.speed_limit(), 0.0, 100000.0, 2)
        if ok:
            self.set_speed_limit(round(v, 2))
        self.refresh_speed_menu()

    # ---- pop-up / new-page-ad blocker
    def make_guard_script(self, view):
        s = QWebEngineScript()
        s.setName("PopupGuard")
        s.setSourceCode(self.popups.script(view.pg_key))
        s.setInjectionPoint(QWebEngineScript.InjectionPoint.DocumentCreation)
        s.setWorldId(QWebEngineScript.ScriptWorldId.MainWorld)
        s.setRunsOnSubFrames(True)
        return s

    def popups_changed(self):
        for i in range(self.tabs.count()):
            v = self.tabs.widget(i)
            if isinstance(v, WebView):
                scripts = v.page().scripts()
                scripts.remove(v.pg_script)
                v.pg_script = self.make_guard_script(v)
                scripts.insert(v.pg_script)
                v.page().settings().setAttribute(QWebEngineSettings.WebAttribute.JavascriptCanOpenWindows,
                                                 self.popups.mode == "off")
                v.page().runJavaScript(self.popups.update_js(v.pg_key))
        self.refresh_popup_btn()

    def on_popup_blocked(self, view, item):
        if view is self.current_view():
            self.refresh_popup_btn()
            self.statusBar().showMessage(f"Blocked a pop-up from {item['host'] or 'this page'} - click 🛑 to see it", 5000)

    def popup_reset(self, view):
        view.pg_blocked.clear()
        if view is self.current_view():
            self.refresh_popup_btn()

    def refresh_popup_btn(self, *_):
        v = self.current_view()
        n = len(v.pg_blocked) if v else 0
        self.popup_act.setVisible(n > 0)
        if n:
            self.popup_act.setText(f"🛑 {n}" if self.popup_act.icon().isNull() else str(n))

    def show_popup_menu(self):
        v = self.current_view()
        if not v:
            return
        host = v.url().host()
        menu = QMenu(self)
        menu.addAction(f"Blocked on this page ({len(v.pg_blocked)}) - click one to open it anyway").setEnabled(False)
        for b in v.pg_blocked[-8:]:
            menu.addAction(f"{b['url'][:70]}   [{b['how']}]").triggered.connect(
                lambda _=False, u=b["url"]: self.add_tab(QUrl(u)))
        menu.addSeparator()
        if host:
            menu.addAction(f"Always allow pop-ups from {host}").triggered.connect(lambda: self.popups.allow_site(host))
        menu.addAction("Allowed sites…").triggered.connect(self.manage_popup_sites)
        menu.exec(QCursor.pos())

    def manage_popup_sites(self):
        featuresui.AllowedSitesDialog(self.popups, self).exec()

    # ---- VPN / proxy
    def proxy_dialog(self):
        dlg = featuresui.ProxyDialog(self.proxy, self)
        if dlg.exec():
            new = dlg.config()
            changed = new != self.proxy
            new.save(self.prefs)
            self.prefs.sync()
            if changed and QMessageBox.question(
                    self, "Restart needed",
                    "The VPN / proxy change applies after the browser restarts.\nYour tabs will come back. Restart now?") \
                    == QMessageBox.StandardButton.Yes:
                self.restart_app()

    def restart_app(self):
        self.save_session()
        args = sys.argv[1:] if getattr(sys, "frozen", False) else sys.argv
        QProcess.startDetached(sys.executable, args)
        self.close()

    def apply_download_proxy(self):
        mode, url = self.proxy.urllib_mode(self.proxy_password)
        fastdl.set_proxy(mode, url)

    def proxy_auth(self, authenticator, proxy_host):
        _Edit = QLineEdit
        if not self.proxy.user:
            return
        if not self.proxy_password:
            pw, ok = QInputDialog.getText(self, "Proxy password", f"Password for {self.proxy.user} on {proxy_host}:",
                                          _Edit.EchoMode.Password)
            if not ok:
                return
            self.proxy_password = pw
            self.apply_download_proxy()
        authenticator.setUser(self.proxy.user)
        authenticator.setPassword(self.proxy_password)

    def quick_check_ip(self):
        self.statusBar().showMessage("Checking which address the internet sees…", 8000)
        cfg, pw = self.proxy, self.proxy_password
        threading.Thread(target=lambda: self.ip_checked.emit(*netproxy.check_ip(cfg, pw)), daemon=True).start()

    def show_ip_result(self, ok, text):
        QMessageBox.information(self, "Your address", f"The internet sees you as:\n\n{text}\n\nConnection: {self.proxy.label()}"
                                if ok else f"Could not check: {text}\n\nConnection: {self.proxy.label()}")

    # ---- media controls
    def media_cmd(self, cmd, arg=None):
        v = self.current_view()
        if not v:
            return

        def done(res):
            try:
                d = json.loads(res) if res else {}
            except ValueError:
                d = {}
            if not d.get("has"):
                self.statusBar().showMessage("No video or audio found on this page", 3000)
                return
            t = lambda sec: f"{int(sec) // 60}:{int(sec) % 60:02d}"
            self.statusBar().showMessage(
                ("Paused" if d["paused"] else "Playing") + f"  ·  {d['rate']:g}x  ·  {t(d['time'])} / {t(d['duration'])}"
                + ("  ·  muted" if d["muted"] else "") + ("  ·  loop" if d["loop"] else ""), 3500)
        v.page().runJavaScript(mediactl.js(cmd, arg), QWebEngineScript.ScriptWorldId.ApplicationWorld.value, done)

    def toggle_tab_mute(self):
        v = self.current_view()
        if v:
            p = v.page()
            p.setAudioMuted(not p.isAudioMuted())
            self.statusBar().showMessage("This tab is muted" if p.isAudioMuted() else "Sound on for this tab", 2500)

    def pause_all_media(self):
        for i in range(self.tabs.count()):
            v = self.tabs.widget(i)
            if isinstance(v, WebView):
                v.page().runJavaScript(mediactl.js_all("pause"), QWebEngineScript.ScriptWorldId.ApplicationWorld.value)

    def on_audible(self, view, audible):
        view.audible = bool(audible)
        self.set_tab_label(view)

    def refresh_now_playing(self):
        m = self.now_menu
        m.clear()
        found = False
        for i in range(self.tabs.count()):
            v = self.tabs.widget(i)
            if isinstance(v, WebView) and (v.audible or v.page().isAudioMuted()):
                found = True
                name = PRIVATE_TITLE if self.private_ui else (self.tab_title(i) or v.url().host())
                m.addAction(("🔇 " if v.page().isAudioMuted() else "🔊 ") + name[:50]).triggered.connect(
                    lambda _=False, w=v: self.tabs.setCurrentWidget(w))
        if not found:
            m.addAction("Nothing is playing").setEnabled(False)
        m.addSeparator()
        m.addAction("Pause media in all tabs").triggered.connect(self.pause_all_media)

    # ---- media viewer
    def is_media_path(self, path):
        return mediaviewer.is_media(path)

    def open_media(self, path=None):
        if not path:
            path, _ = QFileDialog.getOpenFileName(self, "Open picture, video or audio", "", mediaviewer.dialog_filter())
            if not path:
                return
        if not mediaviewer.is_media(path):
            self.add_tab(QUrl.fromLocalFile(path))
            return
        self.open_page("media", "Media Viewer", self.new_viewer)
        viewer = self.pages.get("media")
        if viewer is not None and viewer.open_path(path):
            self.tabs.setCurrentWidget(viewer)

    def new_viewer(self):
        w = mediaviewer.MediaViewer(self)
        w.titleChanged.connect(lambda t, w=w: self.set_tab_label(w, title=t))
        return w

    # ---- the new menus
    def build_feature_menus(self):
        mb = self.menuBar()
        m = mb.addMenu("Media")
        self.action(m, "Open picture, video or audio…", self.open_media, "Ctrl+O")
        m.addSeparator()
        self.action(m, "Play / pause", lambda: self.media_cmd("toggle"), "F8")
        self.action(m, "Back 10 seconds", lambda: self.media_cmd("seek", -10), "F7")
        self.action(m, "Forward 10 seconds", lambda: self.media_cmd("seek", 10), "F9")  # F9 = forward, Ctrl+Shift+R = reader
        self.action(m, "Slower", lambda: self.media_cmd("speed", "slower"), "Shift+F7")
        self.action(m, "Normal speed", lambda: self.media_cmd("speed", 1), "Shift+F8")
        self.action(m, "Faster", lambda: self.media_cmd("speed", "faster"), "Shift+F9")
        self.action(m, "Loop on / off", lambda: self.media_cmd("loop"))
        self.action(m, "Mute the video / audio", lambda: self.media_cmd("mute"))
        self.action(m, "Mute this tab", self.toggle_tab_mute, "Ctrl+Shift+M")
        m.addSeparator()
        self.now_menu = m.addMenu("Now playing")
        self.now_menu.aboutToShow.connect(self.refresh_now_playing)

        m = mb.addMenu("Pop-ups")
        group = QActionGroup(self)
        group.setExclusive(True)
        for mode, label in (("off", "Off - allow all pop-ups"),
                            ("standard", "Standard - block ad pop-ups, keep sign-in and site windows"),
                            ("strict", "Strict - only sign-in and payment windows")):
            a = QAction(label, self, checkable=True)
            a.setChecked(self.popups.mode == mode)
            a.triggered.connect(lambda _=False, mode=mode: self.popups.set_mode(mode))
            group.addAction(a)
            m.addAction(a)
        m.addSeparator()
        self.action(m, "Allowed sites…", self.manage_popup_sites)

        m = mb.addMenu("VPN / Proxy")
        status = m.addAction("Connection: " + self.proxy.label())
        status.setEnabled(False)
        self.action(m, "Settings…", self.proxy_dialog)
        self.action(m, "Check my address…", self.quick_check_ip)
        self.ip_checked.connect(self.show_ip_result)
        self.vpn_act.setVisible(self.proxy.active)
        self.vpn_act.setToolTip("Browser traffic goes through " + self.proxy.label() + " - click for settings")
        self.apply_download_proxy()
        self.downloads.view_cb = self.open_media
        self.tabs.currentChanged.connect(self.refresh_popup_btn)
        self.tabs.currentChanged.connect(self.remember_view)
        self.build_view_menu(mb)
        self.build_connection_menu(mb)
        self.build_privacy_menu(mb)
        self.build_voice_menu(mb)
        self.build_cooling_menu(mb)
        self.build_developer_menu(mb)
        self.theme_menu = self.menuBar().addMenu("Themes")
        self.rebuild_theme_menu()
        self.themes.listChanged.connect(lambda: QTimer.singleShot(0, self.rebuild_theme_menu))     # never while a menu item is running
        self.themes.changed.connect(self.on_theme_changed)
        if not self.incognito:                                   # the shared engine is already applied by the main window
            self.themes.apply(QApplication.instance())

    # ---- themes
    def start_page_path(self):
        return os.path.join(DATA_DIR, "startpage.html")

    def is_start_page(self, url):
        return url.isLocalFile() and os.path.normcase(os.path.abspath(url.toLocalFile())) == \
            os.path.normcase(os.path.abspath(self.start_page_path()))

    def start_sites(self):
        """Tiles for the start screen: empty when Fresh Start is on, else bookmarks + most visited."""
        if self.fresh_start_enabled():
            return []
        sites, seen = [], set()
        for b in self.bookmarks.data[:8]:
            sites.append({"t": b.get("t") or b["u"], "u": b["u"]})
            seen.add(b["u"])
        counts, titles = {}, {}
        for h in self.history.data[-800:]:
            counts[h["u"]] = counts.get(h["u"], 0) + 1
            titles[h["u"]] = h.get("t") or h["u"]
        for u, _n in sorted(counts.items(), key=lambda kv: -kv[1]):
            if len(sites) >= 8:
                break
            if u not in seen:
                sites.append({"t": titles[u], "u": u})
        return sites

    def write_start_page(self):
        t = self.themes.current()
        startpage.write(self.start_page_path(), startpage.render(
            t, self.themes.wallpaper_uri(t), self.engine_name, SEARCH_URL, SEARCH_SUFFIX, self.start_sites()))

    def new_tab_url(self):
        if self.incognito:                                       # the themed page lists your visited sites - not in incognito
            return QUrl(HOME_URL)
        if self.themes.start_page_enabled():
            try:
                self.write_start_page()
                return QUrl.fromLocalFile(self.start_page_path())
            except OSError:
                pass
        return QUrl(HOME_URL)

    def apply_star_icon(self):
        self.set_icon(self.star_act, "star_on" if getattr(self, "star_on", False) else "star")

    def apply_dark_web(self, page):
        attr = getattr(QWebEngineSettings.WebAttribute, "ForceDarkMode", None)
        if attr is not None:
            page.settings().setAttribute(attr, self.themes.dark_web_enabled())

    def on_theme_changed(self):
        if self._ready:                                          # (while the window is being built the icons are applied once, at the end)
            self.apply_icons()
        self.nav_bar.setIconSize(QSize(20, 20))
        self.setWindowIcon(self.themes.logo_icon() or QIcon())
        starts = []
        for i in range(self.tabs.count()):
            v = self.tabs.widget(i)
            if isinstance(v, WebView):
                self.apply_dark_web(v.page())
                if self.is_start_page(v.url()):
                    starts.append(v)
        if starts and self.themes.start_page_enabled():
            try:
                self.write_start_page()
                for v in starts:
                    v.reload()
            except OSError:
                pass

    def rebuild_theme_menu(self):
        m = self.theme_menu
        m.clear()
        group = QActionGroup(m)
        group.setExclusive(True)
        sections = {}                                             # menu section -> themes, so 27+ themes stay easy to find
        for t in self.themes.ordered():
            sec = "" if t.id == themes.SYSTEM_ID else ("Your themes" if not t.builtin else (t.group or "Art themes"))
            sections.setdefault(sec, []).append(t)
        order = ["", "Your themes", "Art themes", "Standard", "Minimal", "Retro", "Colourful"]
        for sec in order + sorted(k for k in sections if k not in order):
            if sec in sections and sec:
                m.addSection(sec)
            for t in sections.get(sec, []):
                a = QAction(t.name + ("" if t.builtin else "   (yours)"), m, checkable=True)
                a.setChecked(t.id == self.themes.current_id)
                a.triggered.connect(lambda _=False, tid=t.id: self.themes.select(tid))
                group.addAction(a)
                m.addAction(a)
        m.addSeparator()
        sub = m.addMenu("Dark web pages")
        g2 = QActionGroup(sub)
        g2.setExclusive(True)
        cur = str(self.prefs.value("dark_web_mode", "theme"))
        for mode, label in (("theme", "Follow the theme"), ("on", "Always dark"), ("off", "Never")):
            a = QAction(label, sub, checkable=True)
            a.setChecked(cur == mode)
            a.triggered.connect(lambda _=False, mode=mode: self.set_dark_web_mode(mode))
            g2.addAction(a)
            sub.addAction(a)
        self.action(m, "Themed start screen for new tabs", lambda on: self.prefs.setValue("start_page", on), None,
                    True, self.themes.start_page_enabled())
        isub = m.addMenu("Icons")                                 # icon style, and your own icon files (see iconset.py)
        ig = QActionGroup(isub)
        ig.setExclusive(True)
        cur_style = self.iconset.style_pref()
        known = dict(iconset.STYLE_LABELS)
        for key, label in iconset.STYLE_LABELS:
            a = QAction(label, isub, checkable=True)
            a.setChecked(key == cur_style or (key == "theme" and cur_style not in known))
            a.triggered.connect(lambda _=False, k=key: self.iconset.set_icon_style(k))
            ig.addAction(a)
            isub.addAction(a)
        isub.addSeparator()
        ca = QAction("Use my custom icon files", isub, checkable=True)
        ca.setChecked(self.iconset.use_custom())
        ca.toggled.connect(self.iconset.set_use_custom)
        isub.addAction(ca)
        self.action(isub, "Open my icons folder", lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(self.iconset.dir)))
        self.action(m, "Install theme or icon file…", self.install_files)
        m.addSeparator()
        self.action(m, "Create your own theme…", self.theme_editor)
        self.action(m, "Export this theme…", self.export_theme)
        self.action(m, "Delete this theme", self.delete_theme)
        self.action(m, "Open themes folder", self.themes.open_folder)
        self.action(m, "Reload themes", self.reload_themes)
        self.action(m, "How to add a theme…", self.theme_help)
        if self.themes.problems:
            self.action(m, f"Theme problems ({len(self.themes.problems)})…", self.theme_help)

    def set_dark_web_mode(self, mode):
        self.prefs.setValue("dark_web_mode", mode)
        self.on_theme_changed()

    def theme_editor(self):
        themesui.ThemeEditor(self.themes, self).exec()

    def theme_help(self):
        themesui.HelpDialog(self.themes, self).exec()

    def reload_themes(self):
        self.themes.reload()
        self.themes.apply(QApplication.instance())
        self.statusBar().showMessage(f"{len(self.themes.themes) - 1} themes loaded", 3000)

    def export_theme(self):
        t = self.themes.current()
        path, _ = QFileDialog.getSaveFileName(self, "Export this theme", t.id + ".zip", "Theme (*.zip)")
        if path:
            try:
                self.themes.export_theme(t.id, path)
                self.statusBar().showMessage("Theme saved - drop that file into any other Simple Browser themes folder", 6000)
            except (OSError, ValueError) as ex:
                QMessageBox.information(self, "Export theme", str(ex))

    def delete_theme(self):
        t = self.themes.current()
        if t.builtin:
            QMessageBox.information(self, "Delete theme", "Built-in themes can't be deleted. Only themes you added can.")
        elif QMessageBox.question(self, "Delete theme", f'Delete the theme "{t.name}"?') == QMessageBox.StandardButton.Yes:
            self.themes.delete_theme(t.id)
            self.themes.apply(QApplication.instance())

    def show_history(self):
        self.open_page("history", "History", lambda: ListPage(self, "history"))

    def show_bookmarks(self):
        self.open_page("bookmarks", "Bookmarks", lambda: ListPage(self, "bookmarks"))

    def show_downloads(self):
        self.open_page("downloads", "Downloads", lambda: DownloadsPage(self.downloads, self))

    def close_tab(self, index):
        w = self.tabs.widget(index)
        if isinstance(w, WebView):
            u = self.tab_url(w).toString()
            if u and u != "about:blank":
                self.closed.append((u, self.tab_title(index)))
                del self.closed[:-25]
        if self.tabs.count() <= 1:
            self.session.data = {}      # closing the last tab = clean exit
            self.session.save()
            self.skip_session_save = True
            self.close()
            return
        for k, p in list(self.pages.items()):
            if p is w:
                del self.pages[k]
        self.tabs.removeTab(index)
        w.deleteLater()
        self.session_timer.start(2000)

    def reopen_closed(self):
        if not self.closed:
            self.statusBar().showMessage("No recently closed tabs", 3000)
            return
        u, _ = self.closed.pop()
        self.add_tab(QUrl(u))

    def navigate(self):
        url = to_url(self.url_bar.text())
        v = self.current_view()
        if v:
            v.setUrl(url)
        else:
            self.add_tab(url)

    def open_url(self, u):
        v = self.current_view()
        if v:
            v.setUrl(QUrl(u))
        else:
            self.add_tab(QUrl(u))

    def on_url_changed(self, url, view):
        if view is self.current_view():
            self.url_bar.setText("" if self.is_start_page(url) else url.toString())
            self.url_bar.setCursorPosition(0)
            self.refresh_star()
            self.refresh_location_ui()

    def on_load_finished(self, ok, view):
        self.session_timer.start(2000)
        if self.cool_anim and ok:
            self.apply_cool_css(view, True)
        if ok and view.url().scheme() in ("http", "https") and not view.url().host().endswith(".sb.invalid"):
            self._apply_scroll(view)
            view.page().runJavaScript(privdata.AMP_JS, lambda c, v=view: self._on_amp_canon(v, c))
        if self.incognito:                                       # incognito never records history
            if ok and view.url().scheme() in ("http", "https"):
                self.identity["pages"] += 1                      # only a number, for the cleanup report
            if view is self.current_view():
                self.refresh_star()
            return
        url = view.url()
        if not ok or url.scheme() not in ("http", "https") or url.host().endswith(".sb.invalid"):
            return                                               # (.sb.invalid = the browser's own pages)
        if time.time() < getattr(self, "_wipe_until", 0):        # a late load event right after a wipe
            return
        u, now, data = url.toString(), time.time(), self.history.data
        if data and data[-1]["u"] == u and now - data[-1]["ts"] < 10:
            data[-1]["t"] = view.title() or data[-1]["t"]
        else:
            data.append({"t": view.title(), "u": u, "ts": now})
            del data[:-5000]
        self.history.touch()
        if view is self.current_view():
            self.refresh_star()

    def on_tab_changed(self, _=None):
        view = self.current_view()
        for i in range(self.tabs.count()):
            w = self.tabs.widget(i)
            if not isinstance(w, WebView):
                continue
            if w is view:
                w.page().setLifecycleState(QWebEnginePage.LifecycleState.Active)
            else:
                self.sleep_later(w)
        if view and self.cool_anim:
            self.apply_cool_css(view, True)
        if view:
            if view.pending_url:
                u, view.pending_url = view.pending_url, None
                view.setUrl(u)
            self.url_bar.setText("" if self.is_start_page(view.url()) else view.url().toString())
            self.refresh_window_title()
        else:
            self.url_bar.clear()
            w = self.tabs.currentWidget()
            if hasattr(w, "refresh"):
                w.refresh()
        self.refresh_star()
        self.refresh_location_ui()
        self.session_timer.start(2000)

    # ---- bookmarks
    def is_bookmarked(self, u):
        return any(b["u"] == u for b in self.bookmarks.data)

    def refresh_star(self):
        v = self.current_view()
        on = bool(v) and self.is_bookmarked(v.url().toString())
        self.star_on = bool(on)
        self.apply_star_icon()

    def toggle_bookmark(self):
        v = self.current_view()
        if not v or not v.url().toString() or v.url().toString() == "about:blank" or self.is_start_page(v.url()):
            return
        u = v.url().toString()
        if self.is_bookmarked(u):
            self.bookmarks.data[:] = [b for b in self.bookmarks.data if b["u"] != u]
            self.statusBar().showMessage("Bookmark removed", 2500)
        else:
            self.bookmarks.data.append({"t": v.title() or u, "u": u})
            self.statusBar().showMessage("Bookmarked", 2500)
        self.bookmarks.touch()
        self.rebuild_bm_bar()
        self.refresh_star()
        p = self.pages.get("bookmarks")
        if p is not None and self.tabs.indexOf(p) >= 0:
            p.refresh()

    def rebuild_bm_bar(self):
        self.bm_bar.clear()
        if not self.bookmarks.data:
            a = self.bm_bar.addAction("Click ☆ to bookmark a page - bookmarks appear here")
            a.setEnabled(False)
            return
        for b in self.bookmarks.data:
            title = b.get("t") or b["u"]
            a = self.bm_bar.addAction(title if len(title) <= 22 else title[:21] + "…")
            a.setData(b["u"])
            a.setToolTip(b["u"])
            a.triggered.connect(lambda _=False, u=b["u"]: self.open_url(u))

    def bm_context_menu(self, pos):
        a = self.bm_bar.actionAt(pos)
        if a is None or not a.data():
            return
        menu = QMenu(self)
        new_tab = menu.addAction("Open in new tab")
        remove = menu.addAction("Remove bookmark")
        chosen = menu.exec(self.bm_bar.mapToGlobal(pos))
        if chosen is new_tab:
            self.add_tab(QUrl(a.data()))
        elif chosen is remove:
            self.bookmarks.data[:] = [b for b in self.bookmarks.data if b["u"] != a.data()]
            self.bookmarks.touch()
            self.rebuild_bm_bar()
            self.refresh_star()

    def toggle_bm_bar(self, on):
        self.bm_bar.setVisible(on)
        self.prefs.setValue("show_bm_bar", on)

    # ---- history / data
    def clear_history(self):
        if QMessageBox.question(self, "Clear history", "Delete all browsing history?") \
                == QMessageBox.StandardButton.Yes:
            self.history.data.clear()
            self.history.save()
            p = self.pages.get("history")
            if p is not None and self.tabs.indexOf(p) >= 0:
                p.refresh()

    def clear_data(self):
        profile = self.profile
        profile.clearHttpCache()
        profile.cookieStore().deleteAllCookies()
        self.statusBar().showMessage("Cache and cookies cleared", 4000)

    # ---- options
    def toggle_ads(self, on):
        self.blocker.enabled = on
        self.prefs.setValue("block_ads", on)
        self.statusBar().showMessage("Ad blocker " + ("on" if on else "off") + " - reload the page to apply", 4000)

    def toggle_sleep(self, on):
        self.sleep_enabled = on
        self.prefs.setValue("sleep_tabs", on)
        if not on:
            for i in range(self.tabs.count()):
                w = self.tabs.widget(i)
                if isinstance(w, WebView):
                    w.page().setLifecycleState(QWebEnginePage.LifecycleState.Active)

    # ---- background tab sleeping: frozen after 1s, discarded after 30 min (20s at cooling level 3)
    def sleep_later(self, view):
        if (self.sleep_enabled or self.cooling_level >= 1) and not view.pending_url:
            import weakref
            ref = weakref.ref(view)
            QTimer.singleShot(1000, lambda r=ref: (v := r()) and self.freeze(v))

    def freeze(self, view):
        try:
            page = view.page()
            if view is self.current_view() or page.recentlyAudible() or view.voice_status["open"] > 0:
                return                                           # never freeze a tab that is playing sound or in a call
            if page.lifecycleState() == QWebEnginePage.LifecycleState.Active:
                page.setLifecycleState(QWebEnginePage.LifecycleState.Frozen)
            idle_ms = 20_000 if self.cooling_level >= 3 else 30 * 60 * 1000
            import weakref
            ref = weakref.ref(view)
            QTimer.singleShot(idle_ms, lambda r=ref: (v := r()) and self.discard(v))
        except RuntimeError:
            pass

    def discard(self, view):
        try:
            page = view.page()
            if view is self.current_view() and not page.recentlyAudible():
                return
            if view is not self.current_view() and not page.recentlyAudible() and view.voice_status["open"] == 0 \
                    and page.lifecycleState() == QWebEnginePage.LifecycleState.Frozen:
                page.setLifecycleState(QWebEnginePage.LifecycleState.Discarded)
        except RuntimeError:
            pass

    # ---- downloads
    def download_dir(self):
        if self.incognito and self.sessions.temp_downloads:      # a folder that is erased when the session ends
            if not self.session_tmp:
                self.session_tmp = tempfile.mkdtemp(prefix="sb_session_")
            return self.session_tmp
        default = QStandardPaths.writableLocation(QStandardPaths.StandardLocation.DownloadLocation)
        return str(self.prefs.value("download_dir", default))

    def ask_save(self):
        return self.prefs.value("ask_save", False, type=bool)

    def change_download_dir(self):
        d = QFileDialog.getExistingDirectory(self, "Choose download folder", self.download_dir())
        if d:
            self.prefs.setValue("download_dir", os.path.normpath(d))
            self.statusBar().showMessage(f"Downloads will be saved to {os.path.normpath(d)}", 5000)
            p = self.pages.get("downloads")
            if p is not None and self.tabs.indexOf(p) >= 0:
                p.refresh()

    def fast_enabled(self):
        return self.prefs.value("fast_downloads", True, type=bool) and self.proxy.fast_downloads_ok()

    def connections(self):
        return int(self.prefs.value("connections", 0))        # 0 = automatic, chosen from the file size

    def speed_limit(self):
        return float(self.prefs.value("speed_limit_mbs", 0))   # MB/s for fast downloads, 0 = unlimited

    def set_speed_limit(self, mbs):
        self.prefs.setValue("speed_limit_mbs", mbs)
        fastdl.set_limit(mbs * 1_000_000)
        self.statusBar().showMessage("Download speed limit: " + ("none" if not mbs else f"{mbs:g} MB/s"), 4000)

    # cookie jar
    def on_cookie_added(self, c):
        key = (c.domain(), c.path(), bytes(c.name()))
        self.cookies[key] = (bytes(c.value()), c.isSecure())
        self.cookie_objs[key] = type(c)(c)                       # a copy we can inspect / delete later

    def on_cookie_removed(self, c):
        key = (c.domain(), c.path(), bytes(c.name()))
        self.cookies.pop(key, None)
        self.cookie_objs.pop(key, None)

    def delete_cookies(self, keys):
        store = self.profile.cookieStore()
        for k in keys:
            c = self.cookie_objs.get(k)
            if c is not None:
                store.deleteCookie(c)

    def make_headers(self, url, static=None):
        u = QUrl(url)
        host, path, https = u.host().lower(), u.path() or "/", u.scheme() == "https"
        pairs = []
        for (dom, p, name), (val, secure) in list(self.cookies.items()):
            d = dom.lstrip(".").lower()
            if (host == d or host.endswith("." + d)) and path.startswith(p or "/") and (https or not secure):
                pairs.append(name.decode("latin-1") + "=" + val.decode("latin-1"))
        h = {"User-Agent": self.profile.httpUserAgent(), "Accept": "*/*"}
        h.update(static or {})
        h["Accept-Encoding"] = "identity"
        if pairs:
            h["Cookie"] = "; ".join(pairs)
        return h

    # downloads
    def choose_target(self, item):
        folder = self.download_dir()
        name = item.downloadFileName() or "download"
        if self.ask_save():
            path, _ = QFileDialog.getSaveFileName(self, "Save download as", os.path.join(folder, name))
            return os.path.split(path) if path else None
        os.makedirs(folder, exist_ok=True)
        base, ext = os.path.splitext(name)
        n, cand = 1, name
        while os.path.exists(os.path.join(folder, cand)) or os.path.exists(os.path.join(folder, cand + ".part")):
            cand, n = f"{base} ({n}){ext}", n + 1
        return folder, cand

    def on_download(self, item):
        mirrors = self._dl_mirrors.pop(item.url().toString(), [])
        if mirrors:
            self._start_multi_download(item, mirrors)
            return
        url = item.url()
        key = url.toString()
        native = (key in self.force_native or not self.fast_enabled()
                  or url.scheme() not in ("http", "https") or item.isSavePageDownload())
        if native:
            self.force_native.discard(key)
            self.native_download(item, self.targets.pop(key, None))
            return
        target = self.choose_target(item)
        if target is None:
            item.cancel()
            return
        folder, name = target
        page = item.page()
        referer = page.url().toString() if page is not None else ""
        headers = self.make_headers(key, {"Referer": referer} if referer else {})
        mime = item.mimeType()
        item.cancel()          # we download it ourselves (or fall back to the normal way below)
        self.statusBar().showMessage(f"Preparing download: {name} …", 4000)

        def work():
            r = fastdl.probe(key, headers)
            self.probed.emit({"r": r, "url": key, "folder": folder, "name": name,
                              "mime": mime, "headers": headers, "page": page})
        threading.Thread(target=work, daemon=True).start()

    def on_probed(self, d):
        r = d["r"]
        if r is None or r[1] < 1_000_000:      # no range support / tiny file -> normal download
            self.start_native(d)
            return
        final_url, total = r
        folder, name = d["folder"], d["name"]
        conns = self.connections() or fastdl.auto_conns(total)
        sidecar = os.path.join(DATA_DIR, "partial", uuid.uuid4().hex + ".json")
        try:
            os.makedirs(os.path.dirname(sidecar), exist_ok=True)
            os.makedirs(folder, exist_ok=True)
            dl = fastdl.SegDownload.create(final_url, os.path.join(folder, name + ".part"),
                                           os.path.join(folder, name), total, d["headers"],
                                           sidecar, conns)
        except OSError as ex:
            self.statusBar().showMessage(f"Can't start download: {ex}", 6000)
            return
        self.downloads.add_seg(dl, folder, name, d["url"], d["mime"], len(dl.segs))
        self.statusBar().showMessage(
            f"Download started ({len(dl.segs)} connections): {name}   (Ctrl+J to view)", 6000)

    def start_native(self, d):
        self.force_native.add(d["url"])
        self.targets[d["url"]] = (d["folder"], d["name"])
        for page in (d.get("page"), self.current_view().page() if self.current_view() else None):
            try:
                if page is not None:
                    page.download(QUrl(d["url"]))
                    return
            except RuntimeError:
                continue
        self.statusBar().showMessage("Couldn't start download", 5000)

    def native_download(self, item, target=None):
        target = target or self.choose_target(item)
        if target is None:
            item.cancel()
            return
        folder, name = target
        item.setDownloadDirectory(folder)
        item.setDownloadFileName(name)
        item.accept()
        self.downloads.add(item, folder, name)
        self.statusBar().showMessage(f"Download started: {name}   (Ctrl+J to view)", 6000)

    # ---- session
    def save_session(self):
        tabs, cur = [], 0
        for i in range(self.tabs.count()):
            w = self.tabs.widget(i)
            if isinstance(w, WebView):
                u = self.tab_url(w).toString()
                if u and u != "about:blank":
                    tabs.append({"u": u, "t": self.tab_title(i)})
                    if w is self.tabs.currentWidget():
                        cur = len(tabs) - 1
        self.session.data = {"tabs": tabs, "current": cur}
        self.session.save()

    def closeEvent(self, event):
        if self.incognito:                                       # wipe: nothing was ever written to disk
            self.finish_session()
            event.accept()
            return
        self.cooling.shutdown()                                  # puts Windows power settings and the download limit back
        if ROUTER is not None and len([w for w in Browser.windows if w is not self]) == 0:
            ROUTER.shutdown()                                    # stops the Tor program we started
        self.voice.stop(quiet=True)
        self.voice.cleanup()                                     # temporary speech files
        self.sessions.end_all("browser closed")                  # closing the main window ends every anonymous session
        fresh = self.fresh_start_enabled()
        if fresh or self.sessions.clear_on_exit:                 # clear cookies / cache (+ visited links in Fresh Start)
            try:
                self.profile.cookieStore().deleteAllCookies()
                self.profile.clearHttpCache()
                if fresh:
                    self.profile.clearAllVisitedLinks()
            except Exception:
                pass
            t0 = time.time()
            while time.time() - t0 < 0.4:                        # let the engine finish the deletion before we quit
                QApplication.processEvents()
                time.sleep(0.01)
        if self in Browser.windows:
            Browser.windows.remove(self)
        if fresh:
            self.cookies.clear()
            if hasattr(self, "cookie_objs"):
                self.cookie_objs.clear()
            self.monitor.clear()
            self.history.data[:] = []
            self.bookmarks.data[:] = []
            self.session.data = {}
            if hasattr(self, "closed"):
                self.closed.clear()
            self.session.save()
        elif not self.skip_session_save:
            self.save_session()
        self.bookmarks.save()
        self.history.save()
        self.downloads.shutdown()
        self.location.shutdown()
        event.accept()


if __name__ == "__main__":
    app = QApplication(sys.argv)
    win = Browser()
    win.show()
    sys.exit(app.exec())
