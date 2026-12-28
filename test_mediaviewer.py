import math, os, struct, sys, tempfile, time, wave
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from PyQt6.QtGui import QImage, QColor
from PyQt6.QtWidgets import QApplication
app = QApplication(sys.argv)
import mediaviewer as M

d = tempfile.mkdtemp()
for i, (w, h) in enumerate([(400, 200), (300, 300), (50, 80)], 1):      # three pictures, natural order matters: img2 < img10
    im = QImage(w, h, QImage.Format.Format_RGB32); im.fill(QColor(30 * i, 90, 200)); im.save(os.path.join(d, f"img{i}.png"))
QImage(10, 10, QImage.Format.Format_RGB32).save(os.path.join(d, "img10.png"))
with wave.open(os.path.join(d, "tone.wav"), "w") as f:                  # 3 s of sound
    f.setnchannels(1); f.setsampwidth(2); f.setframerate(22050)
    f.writeframes(b"".join(struct.pack("<h", int(8000 * math.sin(2 * math.pi * 440 * n / 22050))) for n in range(22050 * 3)))
open(os.path.join(d, "notes.txt"), "w").write("x")

def pump(sec):
    t = time.time()
    while time.time() - t < sec: app.processEvents(); time.sleep(0.01)

assert M.kind_of("a.PNG") == "image" and M.kind_of("a.mkv") == "video" and M.kind_of("a.mp3") == "audio" and M.kind_of("a.txt") is None
v = M.MediaViewer(); v.resize(900, 600); v.show(); pump(0.3)
titles = []; v.titleChanged.connect(titles.append)

assert v.open_path(os.path.join(d, "img1.png")); pump(0.2)
names = [os.path.basename(p) for p in v.files]
print("folder order:", names); assert names == ["img1.png", "img2.png", "img3.png", "img10.png"], names     # natural sort, no txt / wav
assert v.kind == "image" and v.image.width() == 400 and v.fit
print("fit zoom for 400x200 in 900x600 window:", round(v.zoom, 2)); assert v.zoom == 1.0                      # small picture: never upscaled
v.set_zoom(2.0); assert v.label.pixmap().width() == 800 and not v.fit
v.rotate(90); assert (v.label.pixmap().width(), v.label.pixmap().height()) == (400, 800), "rotate"
v.fit_window(); assert v.fit and v.label.pixmap().height() <= 600, "fit"
v.step(1); assert os.path.basename(v.current_path()) == "img2.png" and titles[-1] == "img2.png"
v.step(-1); v.step(-1); assert os.path.basename(v.current_path()) == "img10.png", "wraps around"
v.flip_h(); assert v.flip
print("pictures: open, natural order, zoom, rotate, fit, next/prev, wrap-around, flip OK")

assert v.open_path(os.path.join(d, "tone.wav")); pump(1.5)
print("audio: kind =", v.kind, "| duration =", v.player.duration(), "ms | status =", v.player.mediaStatus().name, "| error =", v.player.errorString() or "none")
assert v.kind == "audio" and v.player.duration() > 2500, "audio did not load"
v.speed.setCurrentIndex(M.SPEEDS.index(2.0)); assert abs(v.player.playbackRate() - 2.0) < 1e-6
v.toggle_mute(); assert v.aout.isMuted(); v.toggle_mute()
v.seek_by(1000); pump(0.3); print("audio: speed 2x, mute, seek OK (position", v.player.position(), "ms)")
assert not v.open_path(os.path.join(d, "notes.txt"))
v.stop(); print("MEDIAVIEWER ALL OK"); os._exit(0)
