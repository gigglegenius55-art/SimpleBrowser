"""Media viewer: pictures, video and audio in a tab, no other program needed.

Pictures: zoom (Ctrl+wheel, + / -), fit, 100 %, rotate, flip, copy, slideshow, previous / next in the folder.
Video and audio (Qt's own player, so H.264 / MP3 / AAC work): play / pause, seek, +/- 10 s, volume, mute,
speed 0.25x - 3x, loop, previous / next in the folder, full screen.
"""
import os
import re

from PyQt6.QtCore import QEvent, Qt, QTimer, QUrl, pyqtSignal
from PyQt6.QtGui import QDesktopServices, QImage, QImageReader, QMovie, QPixmap, QTransform
from PyQt6.QtMultimedia import QAudioOutput, QMediaPlayer
from PyQt6.QtMultimediaWidgets import QVideoWidget
from PyQt6.QtWidgets import (
    QApplication, QCheckBox, QComboBox, QFileDialog, QHBoxLayout, QLabel, QPushButton, QScrollArea, QSlider,
    QStackedWidget, QVBoxLayout, QWidget,
)

_IMG = {".png", ".jpg", ".jpeg", ".jfif", ".bmp", ".gif", ".webp", ".tif", ".tiff", ".ico", ".svg", ".tga", ".icns"}
IMAGE_EXTS = {e for e in _IMG if e[1:].encode() in {bytes(f).lower() for f in QImageReader.supportedImageFormats()}}
VIDEO_EXTS = {".mp4", ".m4v", ".mkv", ".webm", ".avi", ".mov", ".wmv", ".flv", ".mpg", ".mpeg", ".3gp", ".ts", ".ogv"}
AUDIO_EXTS = {".mp3", ".wav", ".flac", ".ogg", ".oga", ".opus", ".m4a", ".aac", ".wma"}
SPEEDS = [0.25, 0.5, 0.75, 1.0, 1.25, 1.5, 2.0, 3.0]


def kind_of(path):
    ext = os.path.splitext(path)[1].lower()
    if ext in IMAGE_EXTS:
        return "image"
    if ext in VIDEO_EXTS:
        return "video"
    if ext in AUDIO_EXTS:
        return "audio"
    return None


def is_media(path):
    return kind_of(path) is not None


def dialog_filter():
    pics = " ".join("*" + e for e in sorted(IMAGE_EXTS))
    av = " ".join("*" + e for e in sorted(VIDEO_EXTS | AUDIO_EXTS))
    return f"Pictures, video and audio ({pics} {av});;Pictures ({pics});;Video and audio ({av});;All files (*)"


def _natural(s):
    return [int(t) if t.isdigit() else t.lower() for t in re.split(r"(\d+)", s)]


def siblings(path):
    """The other files of the same group (pictures, or video + audio) in the folder, in natural order."""
    group = "image" if kind_of(path) == "image" else "av"
    folder = os.path.dirname(path) or "."
    try:
        names = [n for n in os.listdir(folder) if (kind_of(n) == "image") == (group == "image") and kind_of(n)]
    except OSError:
        names = [os.path.basename(path)]
    names.sort(key=_natural)
    out = [os.path.join(folder, n) for n in names]
    return out or [path]


def _clock(ms):
    s = max(0, int(ms // 1000))
    return f"{s // 3600}:{s % 3600 // 60:02d}:{s % 60:02d}" if s >= 3600 else f"{s // 60}:{s % 60:02d}"


def _size(n):
    for u in ("B", "KB", "MB", "GB"):
        if n < 1024 or u == "GB":
            return f"{n:.0f} {u}" if u == "B" else f"{n:.1f} {u}"
        n /= 1024


class MediaViewer(QWidget):
    titleChanged = pyqtSignal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setAcceptDrops(True)
        self.files, self.index, self.kind = [], -1, None
        self.image, self.movie, self.angle, self.flip, self.fit, self.zoom = None, None, 0, False, True, 1.0
        self.seeking = False

        lay = QVBoxLayout(self)
        top = QHBoxLayout()
        self.b_open = self._btn("Open…", self.ask_open)
        self.b_prev = self._btn("◀ Previous", lambda: self.step(-1))
        self.b_next = self._btn("Next ▶", lambda: self.step(1))
        self.img_tools = [self._btn(t, f, tip) for t, f, tip in (
            ("－", lambda: self.set_zoom(self.zoom / 1.25), "Zoom out"), ("＋", lambda: self.set_zoom(self.zoom * 1.25), "Zoom in"),
            ("Fit", self.fit_window, "Fit to window"), ("100%", lambda: self.set_zoom(1.0), "Actual size"),
            ("⟲", lambda: self.rotate(-90), "Rotate left"), ("⟳", lambda: self.rotate(90), "Rotate right"),
            ("⇋", self.flip_h, "Flip"), ("Copy", self.copy_image, "Copy picture"))]
        self.b_slide = self._btn("Slideshow", self.toggle_slideshow, "Next picture every 3 seconds")
        self.b_slide.setCheckable(True)
        self.b_folder = self._btn("Show in folder", self.show_in_folder)
        self.b_full = self._btn("Full screen", self.toggle_fullscreen, "F")
        for b in [self.b_open, self.b_prev, self.b_next] + self.img_tools + [self.b_slide, self.b_folder, self.b_full]:
            top.addWidget(b)
        top.addStretch(1)
        lay.addLayout(top)

        self.stack = QStackedWidget()
        self.scroll = QScrollArea()
        self.scroll.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.scroll.setWidgetResizable(False)
        self.label = QLabel("Open a picture, video or audio file, or drop one here.")
        self.label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.scroll.setWidget(self.label)
        self.scroll.viewport().installEventFilter(self)
        self.stack.addWidget(self.scroll)

        self.av = QWidget()
        avl = QVBoxLayout(self.av)
        avl.setContentsMargins(0, 0, 0, 0)
        self.video = QVideoWidget()
        self.video.setMinimumHeight(240)
        avl.addWidget(self.video, 1)
        self.note = QLabel()
        self.note.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.note.setStyleSheet("font-size:22px;color:gray;padding:12px;")
        avl.addWidget(self.note)
        row = QHBoxLayout()
        self.b_back = self._btn("⏪ 10", lambda: self.seek_by(-10000), "Back 10 seconds")
        self.b_play = self._btn("▶", self.toggle_play, "Play / pause (Space)")
        self.b_fwd = self._btn("10 ⏩", lambda: self.seek_by(10000), "Forward 10 seconds")
        self.pos = QSlider(Qt.Orientation.Horizontal)
        self.pos.setRange(0, 0)
        self.pos.sliderPressed.connect(lambda: setattr(self, "seeking", True))
        self.pos.sliderReleased.connect(self._seek_released)
        self.clock = QLabel("0:00 / 0:00")
        self.b_mute = self._btn("🔊", self.toggle_mute, "Mute (M)")
        self.vol = QSlider(Qt.Orientation.Horizontal)
        self.vol.setRange(0, 100)
        self.vol.setValue(80)
        self.vol.setMaximumWidth(110)
        self.vol.valueChanged.connect(lambda v: self.aout.setVolume(v / 100))
        self.speed = QComboBox()
        for s in SPEEDS:
            self.speed.addItem(f"{s:g}x", s)
        self.speed.setCurrentIndex(SPEEDS.index(1.0))
        self.speed.currentIndexChanged.connect(lambda i: self.player.setPlaybackRate(SPEEDS[i]))
        self.loop = QCheckBox("Loop")
        for w in (self.b_back, self.b_play, self.b_fwd, self.pos, self.clock, self.b_mute, self.vol, self.speed, self.loop):
            row.addWidget(w, 1 if w is self.pos else 0)
        avl.addLayout(row)
        self.stack.addWidget(self.av)
        lay.addWidget(self.stack, 1)
        self.info = QLabel()
        self.info.setStyleSheet("color:gray;")
        lay.addWidget(self.info)

        self.player = QMediaPlayer(self)
        self.aout = QAudioOutput(self)
        self.aout.setVolume(0.8)
        self.player.setAudioOutput(self.aout)
        self.player.setVideoOutput(self.video)
        self.player.positionChanged.connect(self._on_pos)
        self.player.durationChanged.connect(self._on_dur)
        self.player.playbackStateChanged.connect(self._on_state)
        self.player.mediaStatusChanged.connect(self._on_status)
        self.player.errorOccurred.connect(lambda _e, msg: self.info.setText("Can't play this file: " + (msg or "unsupported format")))
        self.slideshow = QTimer(self)
        self.slideshow.setInterval(3000)
        self.slideshow.timeout.connect(lambda: self.step(1, wrap=True))
        self._tools(None)

    # ---- small helpers
    def _btn(self, text, fn, tip=""):
        b = QPushButton(text)
        b.setToolTip(tip)
        b.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        b.clicked.connect(lambda _=False: fn())
        return b

    def _tools(self, kind):
        for b in self.img_tools + [self.b_slide]:
            b.setVisible(kind == "image")
        self.b_prev.setEnabled(len(self.files) > 1)
        self.b_next.setEnabled(len(self.files) > 1)

    # ---- opening
    def ask_open(self):
        path, _ = QFileDialog.getOpenFileName(self, "Open picture, video or audio", self.files[self.index] if self.files else "",
                                              dialog_filter())
        if path:
            self.open_path(path)

    def open_path(self, path):
        path = os.path.abspath(path)
        if not is_media(path) or not os.path.exists(path):
            self.info.setText("That file can't be shown here.")
            return False
        self.files = siblings(path)
        self.index = self.files.index(path) if path in self.files else 0
        self.show_current()
        return True

    def step(self, d, wrap=True):
        if len(self.files) > 1:
            self.index = (self.index + d) % len(self.files) if wrap else max(0, min(len(self.files) - 1, self.index + d))
            self.show_current()

    def current_path(self):
        return self.files[self.index] if 0 <= self.index < len(self.files) else ""

    def show_current(self):
        path = self.current_path()
        if not path:
            return
        self.player.stop()
        if self.movie:
            self.movie.stop()
            self.movie = None
        self.kind = kind_of(path)
        self.titleChanged.emit(os.path.basename(path))
        self._tools(self.kind)
        size = _size(os.path.getsize(path)) if os.path.exists(path) else ""
        pos = f"{self.index + 1} of {len(self.files)}"
        if self.kind == "image":
            self.slideshow.start() if self.b_slide.isChecked() else None
            self.stack.setCurrentIndex(0)
            self.angle, self.flip, self.fit = 0, False, True
            self.image = None
            if path.lower().endswith(".gif"):
                mv = QMovie(path)
                if mv.isValid() and mv.frameCount() != 1:
                    self.movie = mv
                    self.label.setMovie(mv)
                    mv.start()
                    self.info.setText(f"{os.path.basename(path)}    {pos}    {size}    animated")
                    return
            r = QImageReader(path)
            r.setAutoTransform(True)
            img = r.read()
            if img.isNull():
                self.label.setText("Can't open this picture: " + r.errorString())
                self.info.setText(os.path.basename(path))
                return
            self.image = img
            self.render()
            self.info.setText(f"{os.path.basename(path)}    {pos}    {img.width()}×{img.height()}    {size}")
        else:
            self.slideshow.stop()
            self.stack.setCurrentIndex(1)
            self.video.setVisible(self.kind == "video")
            self.note.setText(("♪  " + os.path.basename(path)) if self.kind == "audio" else "")
            self.note.setVisible(self.kind == "audio")
            self.player.setSource(QUrl.fromLocalFile(path))
            self.player.setPlaybackRate(SPEEDS[self.speed.currentIndex()])
            self.player.play()
            self.info.setText(f"{os.path.basename(path)}    {pos}    {size}")

    # ---- pictures
    def render(self):
        if self.image is None:
            return
        t = QTransform()
        if self.flip:
            t.scale(-1, 1)
        t.rotate(self.angle)
        img = self.image.transformed(t, Qt.TransformationMode.SmoothTransformation)
        if self.fit:
            vw, vh = max(50, self.scroll.viewport().width() - 4), max(50, self.scroll.viewport().height() - 4)
            self.zoom = min(1.0, vw / img.width(), vh / img.height())
        w, h = max(1, round(img.width() * self.zoom)), max(1, round(img.height() * self.zoom))
        pm = QPixmap.fromImage(img.scaled(w, h, Qt.AspectRatioMode.IgnoreAspectRatio, Qt.TransformationMode.SmoothTransformation))
        self.label.setPixmap(pm)
        self.label.resize(pm.size())

    def set_zoom(self, z):
        self.fit = False
        self.zoom = max(0.05, min(16.0, z))
        self.render()

    def fit_window(self):
        self.fit = True
        self.render()

    def rotate(self, deg):
        self.angle = (self.angle + deg) % 360
        self.render()

    def flip_h(self):
        self.flip = not self.flip
        self.render()

    def copy_image(self):
        if self.image is not None:
            QApplication.clipboard().setImage(self.image)
            self.info.setText("Picture copied to the clipboard.")

    def toggle_slideshow(self):
        if self.b_slide.isChecked() and self.kind == "image":
            self.slideshow.start()
        else:
            self.slideshow.stop()
            self.b_slide.setChecked(False)

    def resizeEvent(self, e):
        super().resizeEvent(e)
        if self.kind == "image" and self.fit:
            self.render()

    def eventFilter(self, obj, ev):
        if obj is self.scroll.viewport() and ev.type() == QEvent.Type.Wheel and ev.modifiers() & Qt.KeyboardModifier.ControlModifier:
            self.set_zoom(self.zoom * (1.1 if ev.angleDelta().y() > 0 else 1 / 1.1))
            return True
        return super().eventFilter(obj, ev)

    # ---- video / audio
    def toggle_play(self):
        if self.player.playbackState() == QMediaPlayer.PlaybackState.PlayingState:
            self.player.pause()
        else:
            self.player.play()

    def seek_by(self, ms):
        self.player.setPosition(max(0, min(self.player.duration() or 0, self.player.position() + ms)))

    def toggle_mute(self):
        self.aout.setMuted(not self.aout.isMuted())
        self.b_mute.setText("🔇" if self.aout.isMuted() else "🔊")

    def _seek_released(self):
        self.seeking = False
        self.player.setPosition(self.pos.value())

    def _on_pos(self, ms):
        if not self.seeking:
            self.pos.setValue(ms)
        self.clock.setText(f"{_clock(ms)} / {_clock(self.player.duration())}")

    def _on_dur(self, ms):
        self.pos.setRange(0, ms)

    def _on_state(self, st):
        self.b_play.setText("⏸" if st == QMediaPlayer.PlaybackState.PlayingState else "▶")

    def _on_status(self, st):
        if st == QMediaPlayer.MediaStatus.EndOfMedia:
            if self.loop.isChecked():
                self.player.setPosition(0)
                self.player.play()
            elif len(self.files) > 1 and self.index < len(self.files) - 1:
                self.step(1, wrap=False)

    # ---- misc
    def show_in_folder(self):
        p = self.current_path()
        if p:
            if os.name == "nt":
                import subprocess
                subprocess.Popen(["explorer", "/select,", os.path.normpath(p)])
            else:
                QDesktopServices.openUrl(QUrl.fromLocalFile(os.path.dirname(p)))

    def toggle_fullscreen(self):
        w = self.window()
        w.showNormal() if w.isFullScreen() else w.showFullScreen()

    def stop(self):
        self.slideshow.stop()
        self.player.stop()

    def keyPressEvent(self, e):
        k, av = e.key(), self.kind in ("video", "audio")
        if k == Qt.Key.Key_Left:
            self.seek_by(-5000) if av and e.modifiers() & Qt.KeyboardModifier.ShiftModifier else self.step(-1)
        elif k == Qt.Key.Key_Right:
            self.seek_by(5000) if av and e.modifiers() & Qt.KeyboardModifier.ShiftModifier else self.step(1)
        elif k == Qt.Key.Key_Space:
            self.toggle_play() if av else self.b_slide.click()
        elif k == Qt.Key.Key_F:
            self.toggle_fullscreen()
        elif k == Qt.Key.Key_Escape and self.window().isFullScreen():
            self.window().showNormal()
        elif k in (Qt.Key.Key_Plus, Qt.Key.Key_Equal):
            self.set_zoom(self.zoom * 1.25)
        elif k == Qt.Key.Key_Minus:
            self.set_zoom(self.zoom / 1.25)
        elif k == Qt.Key.Key_0:
            self.fit_window()
        elif k == Qt.Key.Key_1:
            self.set_zoom(1.0)
        elif k == Qt.Key.Key_R:
            self.rotate(90)
        elif k == Qt.Key.Key_M:
            self.toggle_mute()
        else:
            super().keyPressEvent(e)

    def dragEnterEvent(self, e):
        if e.mimeData().hasUrls():
            e.acceptProposedAction()

    def dropEvent(self, e):
        for u in e.mimeData().urls():
            if u.isLocalFile() and self.open_path(u.toLocalFile()):
                break

    def refresh(self):
        pass
