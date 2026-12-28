"""Generates the built-in themes' artwork (wallpapers, icons, logos, theme.json). Everything is drawn by code and
original - no characters or artwork from any show. Run:  python make_theme_art.py   (rewrites the themes/ folder)"""
import json
import math
import os
import random
import sys

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PyQt6.QtCore import QPointF, QRectF, Qt
from PyQt6.QtGui import (QBrush, QColor, QGuiApplication, QImage, QLinearGradient, QPainter, QPainterPath, QPen,
                         QPolygonF, QRadialGradient)

W, H = 1920, 1080
HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, "themes")


def col(c, a=255):
    q = QColor(c)
    q.setAlpha(a)
    return q


def glow(p, cx, cy, r, color, alpha=120):
    g = QRadialGradient(cx, cy, r)
    g.setColorAt(0, col(color, alpha))
    g.setColorAt(1, col(color, 0))
    p.setBrush(QBrush(g))
    p.setPen(Qt.PenStyle.NoPen)
    p.drawEllipse(QPointF(cx, cy), r, r)


def vgrad(p, stops, y0=0, y1=H):
    g = QLinearGradient(0, y0, 0, y1)
    for pos, c in stops:
        g.setColorAt(pos, col(c))
    p.fillRect(QRectF(0, 0, W, H), QBrush(g))


def vignette(p, strength=190):
    g = QRadialGradient(W / 2, H / 2, math.hypot(W, H) / 2)
    g.setColorAt(0.55, col("#000000", 0))
    g.setColorAt(1, col("#000000", strength))
    p.fillRect(QRectF(0, 0, W, H), QBrush(g))


def ring(p, cx, cy, r, color, width, alpha):
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.setPen(QPen(col(color, alpha), width))
    p.drawEllipse(QPointF(cx, cy), r, r)


def petal(p, x, y, a, w, h, color, alpha):
    p.save()
    p.translate(x, y)
    p.rotate(a)
    p.setBrush(col(color, alpha))
    p.setPen(Qt.PenStyle.NoPen)
    p.drawEllipse(QPointF(0, 0), w, h)
    p.restore()


def flower(p, x, y, size, color, alpha):
    for k in range(5):
        p.save()
        p.translate(x, y)
        p.rotate(k * 72)
        p.setBrush(col(color, alpha))
        p.setPen(Qt.PenStyle.NoPen)
        p.drawEllipse(QPointF(0, -size * 0.55), size * 0.42, size * 0.58)
        p.restore()
    p.setBrush(col("#ffe27a", min(255, alpha + 30)))
    p.drawEllipse(QPointF(x, y), size * 0.14, size * 0.14)


def torii(p, x, base_y, h, color):
    w = h * 0.95
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(col(color))
    pw = h * 0.07
    p.drawRect(QRectF(x - w / 2 + w * 0.08, base_y - h, pw, h))
    p.drawRect(QRectF(x + w / 2 - w * 0.08 - pw, base_y - h, pw, h))
    p.drawRect(QRectF(x - w / 2 + w * 0.02, base_y - h * 0.72, w * 0.96, pw * 0.8))
    top = QPainterPath()
    top.moveTo(x - w * 0.66, base_y - h * 1.0)
    top.quadTo(x, base_y - h * 0.88, x + w * 0.66, base_y - h * 1.0)
    top.lineTo(x + w * 0.58, base_y - h * 1.07)
    top.quadTo(x, base_y - h * 0.97, x - w * 0.58, base_y - h * 1.07)
    top.closeSubpath()
    p.drawPath(top)


def draw_crimson(p, rnd):
    vgrad(p, [(0, "#06020a"), (0.6, "#1a050c"), (1, "#2c0710")])
    cx, cy = 1260, 440
    glow(p, cx, cy, 760, "#a3122a", 150)
    for i in range(26):                                   # ripples spreading from the eclipse
        ring(p, cx, cy, 190 + i * 36, "#d4213d", 1.4, max(8, 120 - i * 4))
    for r, w, a in ((168, 3, 230), (182, 1.6, 160), (205, 1, 110)):
        ring(p, cx, cy, r, "#e9b44c", w, a)               # golden corona
    glow(p, cx, cy, 260, "#e9b44c", 70)
    p.setBrush(col("#030103"))
    p.setPen(QPen(col("#e9b44c", 220), 5))
    p.drawEllipse(QPointF(cx, cy), 150, 150)
    for k in range(8):                                    # faint rings inside the dark disc
        ring(p, cx, cy, 20 + k * 17, "#8a1d2f", 1.2, 90 - k * 8)
    for i in range(14):                                   # blinds of light on the left
        x = 70 + i * 54
        g = QLinearGradient(x, 0, x + 30, 0)
        g.setColorAt(0, col("#ff4d5e", 0))
        g.setColorAt(0.5, col("#ff4d5e", 26))
        g.setColorAt(1, col("#ff4d5e", 0))
        p.fillRect(QRectF(x, 0, 30, H), QBrush(g))
    for _ in range(170):                                  # drifting ash and red petals
        petal(p, rnd.uniform(0, W), rnd.uniform(0, H), rnd.uniform(0, 180), rnd.uniform(2, 7), rnd.uniform(1, 3.5),
              rnd.choice(["#ff4d5e", "#ff9aa5", "#e9b44c", "#ffffff"]), rnd.randint(40, 170))
    vignette(p, 215)


def draw_neon(p, rnd):
    vgrad(p, [(0, "#06031a"), (0.45, "#2a0a52"), (0.72, "#b3126b"), (1, "#1a0630")])
    sx, sy, sr = W * 0.5, H * 0.60, 250
    g = QLinearGradient(0, sy - sr, 0, sy + sr)
    g.setColorAt(0, col("#ffe96b"))
    g.setColorAt(0.55, col("#ff5aa5"))
    g.setColorAt(1, col("#a31be0"))
    glow(p, sx, sy, sr * 1.8, "#ff2e88", 110)
    p.setBrush(QBrush(g))
    p.setPen(Qt.PenStyle.NoPen)
    p.drawEllipse(QPointF(sx, sy), sr, sr)
    for i in range(9):                                    # the slits of the sun
        y = sy + 20 + i * 24
        p.fillRect(QRectF(sx - sr, y, sr * 2, 4 + i * 2.2), col("#2a0a52" if i < 5 else "#7a0f6a"))
    layers = [(0.78, "#150826", 70, 160, 0.0), (0.84, "#0d051a", 60, 230, 0.4), (0.92, "#070210", 80, 300, 1.0)]
    for base, color, wmin, hmax, lit in layers:
        x = -20
        p.setBrush(col(color))
        while x < W + 40:
            bw, bh = rnd.randint(wmin, wmin + 90), rnd.randint(60, hmax)
            by = H * base - bh + 120
            p.setPen(Qt.PenStyle.NoPen)
            p.drawRect(QRectF(x, by, bw, H - by))
            if lit:
                for wy in range(int(by) + 14, int(H * base + 90), 24):
                    for wx in range(int(x) + 8, int(x + bw) - 10, 18):
                        if rnd.random() < 0.28 * lit:
                            p.setBrush(col(rnd.choice(["#35f2ff", "#ffe96b", "#ff6bd1"]), rnd.randint(110, 230)))
                            p.drawRect(QRectF(wx, wy, 7, 10))
                p.setBrush(col(color))
            x += bw + rnd.randint(2, 14)
    for (nx, ny, nw, nh, c) in ((300, 560, 120, 38, "#35f2ff"), (1480, 520, 150, 44, "#ff2e88"), (1700, 640, 90, 30, "#ffe96b")):
        glow(p, nx + nw / 2, ny + nh / 2, 150, c, 130)
        p.setPen(QPen(col(c), 4))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawRoundedRect(QRectF(nx, ny, nw, nh), 6, 6)
    p.setPen(QPen(col("#bfe9ff", 60), 1.2))
    for _ in range(260):                                  # rain
        x, y = rnd.uniform(0, W), rnd.uniform(0, H)
        p.drawLine(QPointF(x, y), QPointF(x - 9, y + 34))
    g2 = QLinearGradient(0, H * 0.9, 0, H)
    g2.setColorAt(0, col("#ff2e88", 0))
    g2.setColorAt(1, col("#ff2e88", 70))
    p.fillRect(QRectF(0, H * 0.9, W, H * 0.1), QBrush(g2))
    vignette(p, 150)


def draw_sakura(p, rnd):
    vgrad(p, [(0, "#ffc9de"), (0.5, "#ffe3da"), (1, "#fff7ee")])
    glow(p, W * 0.72, H * 0.28, 420, "#fff6c9", 230)
    p.setBrush(col("#fff3c4", 230))
    p.setPen(Qt.PenStyle.NoPen)
    p.drawEllipse(QPointF(W * 0.72, H * 0.28), 120, 120)
    for k, (c, base, amp) in enumerate((("#f2b2cb", 0.70, 90), ("#e59bbd", 0.78, 110), ("#c97ba3", 0.86, 80))):
        path = QPainterPath()
        path.moveTo(0, H)
        x = 0
        while x <= W + 20:
            path.lineTo(x, H * base - amp * abs(math.sin(x / (230 + k * 90) + k * 1.7)) - 20 * math.sin(x / 70))
            x += 20
        path.lineTo(W, H)
        path.closeSubpath()
        p.setBrush(col(c, 200))
        p.drawPath(path)
    torii(p, W * 0.80, H * 0.86, 330, "#7a2e45")
    br = QPainterPath()                                   # a blossoming branch from the top left
    br.moveTo(-40, 120)
    br.cubicTo(300, 60, 520, 250, 820, 190)
    p.setPen(QPen(col("#6b3a3a"), 11, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.drawPath(br)
    for t in [i / 38 for i in range(38)]:
        pt = br.pointAtPercent(t)
        for _ in range(3):
            flower(p, pt.x() + rnd.uniform(-46, 46), pt.y() + rnd.uniform(-46, 60), rnd.uniform(14, 26),
                   rnd.choice(["#ffb7d1", "#ff9ec2", "#ffd3e3", "#ffffff"]), rnd.randint(190, 245))
    for _ in range(130):
        petal(p, rnd.uniform(0, W), rnd.uniform(0, H), rnd.uniform(0, 180), rnd.uniform(5, 9), rnd.uniform(3, 5),
              rnd.choice(["#ffb7d1", "#ffd3e3", "#ffffff"]), rnd.randint(140, 230))
    g = QLinearGradient(0, H * 0.82, 0, H)
    g.setColorAt(0, col("#ffffff", 0))
    g.setColorAt(1, col("#ffffff", 150))
    p.fillRect(QRectF(0, H * 0.82, W, H * 0.18), QBrush(g))


def draw_kitsune(p, rnd):
    vgrad(p, [(0, "#040a1a"), (0.55, "#0b2a3d"), (1, "#16463f")])
    for _ in range(260):
        s = rnd.uniform(0.6, 2.2)
        p.setBrush(col("#ffffff", rnd.randint(70, 230)))
        p.setPen(Qt.PenStyle.NoPen)
        p.drawEllipse(QPointF(rnd.uniform(0, W), rnd.uniform(0, H * 0.7)), s, s)
    mx, my = W * 0.30, H * 0.30
    glow(p, mx, my, 520, "#ffe9a8", 120)
    glow(p, mx, my, 260, "#fff3c9", 150)
    p.setBrush(col("#fff1c4"))
    p.setPen(Qt.PenStyle.NoPen)
    p.drawEllipse(QPointF(mx, my), 150, 150)
    for (dx, dy, r) in ((-50, -30, 34), (40, 50, 24), (-10, 70, 18), (60, -60, 14)):
        p.setBrush(col("#e6d398", 150))
        p.drawEllipse(QPointF(mx + dx, my + dy), r, r)
    for y, a in ((0.66, 55), (0.74, 70), (0.82, 85)):     # mist
        g = QLinearGradient(0, H * y, 0, H * (y + 0.08))
        g.setColorAt(0, col("#bfe6e0", 0))
        g.setColorAt(0.5, col("#bfe6e0", a))
        g.setColorAt(1, col("#bfe6e0", 0))
        p.fillRect(QRectF(0, H * y, W, H * 0.08), QBrush(g))
    torii(p, W * 0.28, H * 0.93, 300, "#030a12")
    for side in (0, 1):                                   # pine trees
        for _ in range(9):
            tx = rnd.uniform(0, 380) if side == 0 else W - rnd.uniform(0, 380)
            th = rnd.uniform(240, 520)
            p.setBrush(col("#02060d"))
            for lvl in range(6):
                lw = th * (0.34 - lvl * 0.04)
                ly = H - th + lvl * th * 0.15
                p.drawPolygon(QPolygonF([QPointF(tx, ly - 30), QPointF(tx - lw, ly + th * 0.2), QPointF(tx + lw, ly + th * 0.2)]))
            p.drawRect(QRectF(tx - 6, H - th * 0.2, 12, th * 0.2))
    for _ in range(22):                                   # floating lanterns
        lx, ly = rnd.uniform(W * 0.35, W * 0.98), rnd.uniform(H * 0.25, H * 0.8)
        glow(p, lx, ly, rnd.uniform(34, 62), "#ffb347", 120)
        p.setBrush(col("#ffd08a"))
        p.drawRoundedRect(QRectF(lx - 6, ly - 8, 12, 16), 3, 3)
    vignette(p, 170)


def draw_thunder(p, rnd):
    vgrad(p, [(0, "#08020f"), (0.5, "#1d0640"), (1, "#3a0d78")])
    glow(p, W * 0.5, H * 0.52, 900, "#7a2cff", 90)
    horizon = H * 0.58
    p.setPen(QPen(col("#c58bff", 110), 1.6))
    for i in range(-30, 31):                              # perspective grid floor
        p.drawLine(QPointF(W / 2 + i * 22, horizon), QPointF(W / 2 + i * 220, H))
    for k in range(1, 16):
        y = horizon + (H - horizon) * (k / 15) ** 2
        p.drawLine(QPointF(0, y), QPointF(W, y))
    glow(p, W / 2, horizon, 640, "#35f2ff", 60)
    for _ in range(190):
        s = rnd.uniform(0.6, 2)
        p.setBrush(col("#ffffff", rnd.randint(60, 200)))
        p.setPen(Qt.PenStyle.NoPen)
        p.drawEllipse(QPointF(rnd.uniform(0, W), rnd.uniform(0, horizon)), s, s)
    for bx in (W * 0.28, W * 0.66, W * 0.86):             # lightning
        pts, x, y = [QPointF(bx, 0)], bx, 0.0
        while y < horizon:
            y += rnd.uniform(40, 90)
            x += rnd.uniform(-70, 70)
            pts.append(QPointF(x, y))
        for width, color, alpha in ((22, "#7a2cff", 36), (11, "#c58bff", 80), (4, "#ffffff", 235)):
            p.setPen(QPen(col(color, alpha), width, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawPolyline(QPolygonF(pts))
        glow(p, pts[-1].x(), pts[-1].y(), 220, "#35f2ff", 120)
    for i in range(7):
        ring(p, W * 0.66, H * 0.30, 60 + i * 34, "#35f2ff", 1.4, 90 - i * 10)
    vignette(p, 190)


# ---------------------------------------------------------------- icons
ICONS = {
    "back": ["M15 5l-7 7 7 7"],
    "forward": ["M9 5l7 7-7 7"],
    "reload": ["M19 12a7 7 0 1 1-2.1-5", "M19 4.5v4h-4"],
    "home": ["M4 11.5L12 4l8 7.5", "M6.5 10.5V20h11v-9.5", "M10 20v-5h4v5"],
    "star": ["M12 3.6l2.6 5.6 6.1.7-4.5 4.2 1.2 6L12 17l-5.4 3.1 1.2-6L3.3 9.9l6.1-.7z"],
    "star_on": ["M12 3.6l2.6 5.6 6.1.7-4.5 4.2 1.2 6L12 17l-5.4 3.1 1.2-6L3.3 9.9l6.1-.7z"],
    "downloads": ["M12 4v10", "M7.5 10.5L12 15l4.5-4.5", "M5 19.5h14"],
    "new_tab": ["M12 5v14", "M5 12h14"],
}


def svg_icon(key, st):
    d = ICONS[key]
    cap, join, w = st.get("cap", "round"), st.get("join", "round"), st.get("width", 1.8)
    out = ['<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" width="24" height="24" fill="none">']
    if st.get("shadow"):
        for path in d:
            out.append(f'<path d="{path}" transform="translate(0.9 0.9)" stroke="{st["shadow"]}" stroke-opacity="0.85" '
                       f'stroke-width="{w}" stroke-linecap="{cap}" stroke-linejoin="{join}"/>')
    if st.get("glow"):
        for path in d:
            out.append(f'<path d="{path}" stroke="{st["glow"]}" stroke-opacity="0.28" stroke-width="{w + 3.2}" '
                       f'stroke-linecap="{cap}" stroke-linejoin="{join}"/>')
    fill = st["color"] if key == "star_on" else "none"
    for path in d:
        out.append(f'<path d="{path}" stroke="{st["color"]}" fill="{fill}" stroke-width="{w}" '
                   f'stroke-linecap="{cap}" stroke-linejoin="{join}"/>')
    out.append("</svg>")
    return "\n".join(out)


def svg_logo(c1, c2):
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64"><circle cx="32" cy="32" r="28" fill="none" '
            f'stroke="{c1}" stroke-width="4"/><circle cx="32" cy="32" r="17" fill="none" stroke="{c2}" stroke-width="2.5"/>'
            f'<circle cx="32" cy="32" r="8" fill="{c1}"/><path d="M32 4v8M32 52v8M4 32h8M52 32h8" stroke="{c2}" stroke-width="3" '
            f'stroke-linecap="round"/></svg>')


THEMES = {
    "crimson-eclipse": dict(
        draw=draw_crimson, name="Crimson Eclipse", mode="dark", logo=("#d4213d", "#e9b44c"),
        colors={"window": "#0d0407", "surface": "#1a0a0f", "input": "#230d14", "text": "#f3e8e6", "muted": "#b08f93",
                "accent": "#d4213d", "accent_text": "#ffffff", "border": "#3d1620", "link": "#ff6b81", "toolbar": "#12060a",
                "tab_active": "#2a0c14", "tab_inactive": "#170709", "selection": "#8a1d2f", "danger": "#ff4d5e"},
        start={"title": "Crimson Eclipse", "subtitle": "Quiet. Focused. In control.", "show_clock": True},
        icon=dict(color="#ff5a6e", width=1.7, cap="butt", join="miter", glow="#e9b44c"), dim=0.30),
    "neon-tokyo": dict(
        draw=draw_neon, name="Neon Tokyo", mode="dark", logo=("#ff2e88", "#35f2ff"),
        colors={"window": "#070412", "surface": "#120b24", "input": "#190f33", "text": "#e9eaff", "muted": "#8f8bb8",
                "accent": "#ff2e88", "accent_text": "#ffffff", "border": "#2e1b57", "link": "#35f2ff", "toolbar": "#0b0618",
                "tab_active": "#1d1040", "tab_inactive": "#0f0824", "selection": "#7a1a57", "danger": "#ff5470"},
        start={"title": "Neon Tokyo", "subtitle": "Rain on the city lights", "show_clock": True},
        icon=dict(color="#35f2ff", width=1.8, shadow="#ff2e88"), dim=0.22),
    "sakura-dawn": dict(
        draw=draw_sakura, name="Sakura Dawn", mode="light", logo=("#e0527f", "#c9a24a"),
        colors={"window": "#fff4f7", "surface": "#ffffff", "input": "#ffffff", "text": "#4a2c3a", "muted": "#9b7385",
                "accent": "#e0527f", "accent_text": "#ffffff", "border": "#f1c9d6", "link": "#c0305f", "toolbar": "#ffe8ef",
                "tab_active": "#ffffff", "tab_inactive": "#ffd9e5", "selection": "#f7bfd1", "danger": "#d93a49"},
        start={"title": "Sakura Dawn", "subtitle": "A soft start to the day", "show_clock": True},
        icon=dict(color="#d4467a", width=1.9, glow="#ff9ec2"), dim=0.0),
    "kitsune-moon": dict(
        draw=draw_kitsune, name="Kitsune Moon", mode="dark", logo=("#f2b84b", "#7fd1c7"),
        colors={"window": "#07101c", "surface": "#0e1b2c", "input": "#122338", "text": "#eaf2f7", "muted": "#8aa3b4",
                "accent": "#f2b84b", "accent_text": "#1a1205", "border": "#1f3850", "link": "#ffd47a", "toolbar": "#0a1624",
                "tab_active": "#16293f", "tab_inactive": "#0c1827", "selection": "#7a5c1e", "danger": "#ff6b6b"},
        start={"title": "Kitsune Moon", "subtitle": "Lanterns and quiet roads", "show_clock": True},
        icon=dict(color="#f6c75f", width=1.8, glow="#f6c75f"), dim=0.18),
    "thunder-violet": dict(
        draw=draw_thunder, name="Thunder Violet", mode="dark", logo=("#9b5cff", "#35f2ff"),
        colors={"window": "#0b0415", "surface": "#170a2b", "input": "#1e0e38", "text": "#efe9ff", "muted": "#a592cf",
                "accent": "#9b5cff", "accent_text": "#ffffff", "border": "#35185f", "link": "#c9a4ff", "toolbar": "#0f0620",
                "tab_active": "#26104a", "tab_inactive": "#14082a", "selection": "#5a2fa8", "danger": "#ff5c8a"},
        start={"title": "Thunder Violet", "subtitle": "Charged and ready", "show_clock": True},
        icon=dict(color="#c9a4ff", width=1.8, shadow="#35f2ff"), dim=0.20),
}


def main(only=None):
    app = QGuiApplication.instance() or QGuiApplication(sys.argv)
    for tid, t in THEMES.items():
        if only and tid not in only:
            continue
        folder = os.path.join(OUT, tid)
        os.makedirs(os.path.join(folder, "icons"), exist_ok=True)
        img = QImage(W, H, QImage.Format.Format_RGB32)
        p = QPainter(img)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        t["draw"](p, random.Random(11))
        p.end()
        img.save(os.path.join(folder, "wallpaper.jpg"), "JPEG", 86)
        for key in ICONS:
            with open(os.path.join(folder, "icons", key + ".svg"), "w", encoding="utf-8") as f:
                f.write(svg_icon(key, t["icon"]))
        with open(os.path.join(folder, "logo.svg"), "w", encoding="utf-8") as f:
            f.write(svg_logo(*t["logo"]))
        data = {"name": t["name"], "author": "Simple Browser (original artwork)", "mode": t["mode"], "colors": t["colors"],
                "radius": 8, "wallpaper": "wallpaper.jpg", "wallpaper_dim": t["dim"], "logo": "logo.svg",
                "icons": {k: f"icons/{k}.svg" for k in ICONS}, "start_page": t["start"], "dark_web": "off"}
        with open(os.path.join(folder, "theme.json"), "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2, ensure_ascii=False)
        print("made", tid)
    # two plain themes without pictures
    for tid, name, mode, dw, extra in (("midnight-dark", "Midnight Dark", "dark", "on", {}), ("classic-light", "Classic Light", "light", "off", {})):
        folder = os.path.join(OUT, tid)
        os.makedirs(folder, exist_ok=True)
        with open(os.path.join(folder, "theme.json"), "w", encoding="utf-8") as f:
            json.dump({"name": name, "author": "Simple Browser", "mode": mode, "radius": 8, "dark_web": dw,
                       "start_page": {"title": name, "subtitle": "", "show_clock": True}, **extra}, f, indent=2)
        print("made", tid)


if __name__ == "__main__":
    main(sys.argv[1:] or None)
