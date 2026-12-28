"""Icons for every button of Simple Browser, on top of the theme engine (themes.py).

themes.py owns colours, style sheets, wallpaper and theme files. This module owns the PICTURES on the toolbar:
  1. your own files in %APPDATA%\\SimpleBrowser\\icons (recognised by their NAME: back.png, refresh.svg, mic.png ...)
  2. the pictures the current theme ships (the 8 classic buttons)
  3. icons drawn on the spot in the theme's text colour (Line / Bold / Thin / Retro styles) - so EVERY button always has one
  4. the original text symbols (the 'Classic' look)
It also installs dropped files (theme .json / .zip / .sbtheme / .qss, or icon pictures) and gives incognito windows their purple look.
"""
import hashlib
import json
import os
import re
import shutil
import zipfile

from PyQt6.QtCore import QByteArray, QFileSystemWatcher, QObject, Qt, QTimer, pyqtSignal
from PyQt6.QtGui import QIcon, QImage, QPainter, QPixmap
from PyQt6.QtSvg import QSvgRenderer

import themedata as td
import themes as th

KEYMAP = {"download": "downloads"}                 # the engine calls this picture 'downloads'
THEME_FILES = (".json", ".zip", ".sbtheme", ".qss")
MAX_BYTES = 30 * 1024 * 1024
STYLE_LABELS = [("theme", "Follow the theme")] + [(k, v[0]) for k, v in td.ICON_STYLES.items()] + [(td.GLYPH, "Text symbols (original look)")]

README_ICONS = """SIMPLE BROWSER - CUSTOM ICONS
=============================
Drop picture files in THIS folder and they replace the browser's icons straight away.
The browser works out which button a file is for from its NAME, so just name them like this:

  back  forward  reload  home  star  star_on  download  new_tab  eye_on  eye_off  popup  vpn
  incognito  anon  mic  mic_off  thermo  history  location  search  private_tab  close

Friendly names work too: refresh.png, arrow_left.svg, bookmark.png, bookmark_filled.png, plus.svg, eye-slash.png,
microphone.png, thermometer.svg ...  Sizes in the name (24, 24x24, @2x) are ignored.
PNG, SVG, ICO, JPG and WEBP files work. In an SVG, the word currentColor is replaced by the theme colour.
If two files are for the same button the newest one wins. Delete a file to get the normal icon back.
You can also drop a .zip full of pictures onto the browser window, or use Themes > Install theme or icon file...
A theme can bring its own icons too: put them in an  icons  folder inside the theme (see the themes folder README).
"""


class IconSet(QObject):
    changed = pyqtSignal()           # an icon file or the icon style changed -> windows re-apply their icons
    message = pyqtSignal(str)

    def __init__(self, themes, data_dir, prefs, parent=None):
        super().__init__(parent)
        self.tm, self.prefs = themes, prefs
        self.dir = os.path.join(data_dir, "icons")
        self.cache = os.path.join(data_dir, "cache_icons")
        for d in (self.dir, self.cache):
            os.makedirs(d, exist_ok=True)
        readme = os.path.join(self.dir, "README.txt")
        if not os.path.exists(readme):
            try:
                with open(readme, "w", encoding="utf-8") as f:
                    f.write(README_ICONS)
            except OSError:
                pass
        self.user_icons, self._icons = self.scan_icons(self.dir), {}
        themes.changed.connect(self._theme_changed)
        themes.icon_pack_handler = self.take_icon_pack            # icon-only zips found in the themes folder
        self.watcher = QFileSystemWatcher(self)
        self.watcher.directoryChanged.connect(self._poke)
        self.watcher.fileChanged.connect(self._poke)
        self.timer = QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.timeout.connect(self.refresh)
        self._watch()

    # ----------------------------------------------------------------------------- scanning
    @staticmethod
    def scan_icons(folder):
        """role -> file, for every picture whose name says which button it is (the newest file wins)."""
        found = []
        try:
            for n in os.listdir(folder):
                p = os.path.join(folder, n)
                if os.path.isfile(p) and os.path.splitext(n)[1].lower() in td.IMAGE_EXT:
                    role = td.detect_role(n)
                    if role:
                        found.append((os.path.getmtime(p), p, role))
        except OSError:
            return {}
        return {role: p for _m, p, role in sorted(found)}

    def _watch(self):
        try:
            old = self.watcher.files() + self.watcher.directories()
            if old:
                self.watcher.removePaths(old)
            self.watcher.addPaths([self.dir] + [os.path.join(self.dir, n) for n in os.listdir(self.dir)][:200])
        except Exception:
            pass

    def _poke(self, *_):
        self.timer.start(600)

    def refresh(self):
        old = set(self.user_icons)
        self.user_icons = self.scan_icons(self.dir)
        self._icons.clear()
        self._watch()
        if old != set(self.user_icons):
            self.message.emit("Custom icons: " + (", ".join(sorted(self.user_icons)) or "none"))
        self.changed.emit()

    def _theme_changed(self, *_):
        self._icons.clear()

    # ----------------------------------------------------------------------------- settings
    def use_custom(self):
        return self.prefs.value("custom_icons", True, type=bool)

    def set_use_custom(self, on):
        self.prefs.setValue("custom_icons", bool(on))
        self._icons.clear()
        self.changed.emit()

    def style_pref(self):
        return str(self.prefs.value("icon_style", "theme"))

    def set_icon_style(self, style):
        self.prefs.setValue("icon_style", style)
        self._icons.clear()
        self.changed.emit()

    def style(self):
        pref, t = self.style_pref(), self.tm.current()
        if pref in td.ICON_STYLES or pref == td.GLYPH:
            return pref
        return t.icon_style or (td.GLYPH if t.id == th.SYSTEM_ID else "line")

    def colour(self, light=False):
        t = self.tm.current()
        if light:
            return td.INCOG_FG
        return t.icon_color or t.colors.get("text", "#000000")

    def glyph(self, role):
        return td.ROLES[role][0]

    # ------------------------------------------------------------------------------ icons
    def resolve(self, role):
        """Where this icon comes from: ('user', path) | ('theme', path) | ('style', name) | ('glyph', None)."""
        if self.use_custom() and role in self.user_icons:
            return "user", self.user_icons[role]
        tp = self.tm.current().icons.get(KEYMAP.get(role, role)) or self.tm.current().icons.get(role)
        if tp and os.path.isfile(tp):
            return "theme", tp
        style = self.style()
        return ("glyph", None) if style == td.GLYPH else ("style", style)

    def _render(self, svg, size=64):
        r = QSvgRenderer(QByteArray(svg.encode("utf-8")))
        if not r.isValid():
            return None
        img = QImage(size, size, QImage.Format.Format_ARGB32_Premultiplied)
        img.fill(Qt.GlobalColor.transparent)
        p = QPainter(img)
        r.render(p)
        p.end()
        return img

    def icon(self, role, light=False):
        """The icon for a toolbar button. A null QIcon means 'use the text symbol instead'."""
        k = (role, light)
        if k in self._icons:
            return self._icons[k]
        ic = QIcon()
        try:
            kind, what = self.resolve(role)
            if kind == "user":
                if what.lower().endswith(".svg"):
                    with open(what, encoding="utf-8", errors="replace") as f:
                        img = self._render(f.read().replace("currentColor", self.colour(light)))
                    ic = QIcon(QPixmap.fromImage(img)) if img is not None else QIcon()
                else:
                    ic = QIcon(what)
            elif kind == "theme":
                ic = th.icon_from_file(what)
            elif kind == "style":
                img = self._render(td.svg_for(role, self.colour(light), what) or "")
                if img is not None:
                    ic = QIcon(QPixmap.fromImage(img))
        except Exception:
            ic = QIcon()
        self._icons[k] = ic
        return ic

    def close_png(self, light=False):
        """The tab close-button picture as a PNG file (style sheets can only point at files)."""
        try:
            style = self.style()
            style = "line" if style == td.GLYPH else style
            colour = td.INCOG_FG if light else self.colour(False)
            out = os.path.join(self.cache, hashlib.md5(f"{style}|{colour}".encode()).hexdigest()[:12] + "_close.png")
            if not os.path.exists(out):
                img = self._render(td.svg_for("close", colour, style))
                if img is None:
                    return ""
                img.scaled(28, 28, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation).save(out, "PNG")
            return out.replace("\\", "/")
        except Exception:
            return ""

    def window_sheet(self):
        """The purple look of incognito windows - set on those windows only, whatever theme is active."""
        return td.incognito_qss(self.close_png(True))

    # ------------------------------------------------------------------------ installing files
    @staticmethod
    def is_installable(path):
        low = path.lower()
        return os.path.isfile(path) and (low.endswith(THEME_FILES) or os.path.splitext(low)[1] in td.IMAGE_EXT)

    @staticmethod
    def _zip_kind(path):
        with zipfile.ZipFile(path) as z:
            names = [i.filename.replace("\\", "/") for i in z.infolist() if not i.is_dir()]
        if any(n.rsplit("/", 1)[-1].lower() == "theme.json" for n in names):
            return "theme"
        if any(os.path.splitext(n)[1].lower() in td.IMAGE_EXT and td.detect_role(n.rsplit("/", 1)[-1]) for n in names):
            return "icons"
        raise ValueError("nothing usable inside (no theme.json and no icon pictures)")

    def _extract_icons(self, zpath):
        n = 0
        with zipfile.ZipFile(zpath) as z:
            for i in z.infolist():
                parts = [x for x in i.filename.replace("\\", "/").split("/") if x not in ("", ".")]
                if i.is_dir() or not parts or ".." in parts or ":" in parts[0] or i.file_size > MAX_BYTES:
                    continue
                base = parts[-1]
                if os.path.splitext(base)[1].lower() in td.IMAGE_EXT and td.detect_role(base):
                    with open(os.path.join(self.dir, base), "wb") as f:
                        f.write(z.read(i))
                    n += 1
        return n

    def take_icon_pack(self, folder):
        """Called by the theme engine for a zip with no theme.json: use its pictures as custom icons. True if it did."""
        n = 0
        for root, _d, files in os.walk(folder):
            for name in files:
                if os.path.splitext(name)[1].lower() in td.IMAGE_EXT and td.detect_role(name):
                    try:
                        shutil.copy2(os.path.join(root, name), os.path.join(self.dir, name))
                        n += 1
                    except OSError:
                        pass
        return n > 0

    def _qss_theme(self, src, name):
        """A bare .qss file becomes a small theme folder: your style sheet on top of the engine's dark / light base."""
        text = open(src, encoding="utf-8", errors="replace").read(th.MAX_QSS)
        m = re.search(r"/\*\s*name\s*:\s*(.+?)\s*\*/", text, re.I)
        b = re.search(r"/\*\s*base\s*:\s*(dark|light)\s*\*/", text, re.I)
        folder = os.path.join(self.tm.user_dir(), th.slug(os.path.splitext(name)[0]))
        os.makedirs(folder, exist_ok=True)
        with open(os.path.join(folder, "style.qss"), "w", encoding="utf-8") as f:
            f.write(text)
        with open(os.path.join(folder, "theme.json"), "w", encoding="utf-8") as f:
            json.dump({"name": m.group(1) if m else os.path.splitext(name)[0], "mode": b.group(1).lower() if b else "dark",
                       "qss": "style.qss"}, f, indent=2)

    def install(self, paths):
        """Install dropped / chosen files. Returns (what worked, what went wrong) as lists of text."""
        ok, bad, icons, selected = [], [], 0, None
        before = {t.id for t in self.tm.ordered()}
        for p in paths:
            name = os.path.basename(p)
            ext = os.path.splitext(name)[1].lower()
            try:
                if os.path.getsize(p) > MAX_BYTES:
                    raise ValueError("file is too big")
                if ext in (".zip", ".sbtheme"):
                    if self._zip_kind(p) == "theme":
                        shutil.copy2(p, os.path.join(self.tm.user_dir(), name))
                        ok.append(f"Installed theme {name}")
                    else:
                        icons += self._extract_icons(p)
                elif ext == ".json":
                    with open(p, encoding="utf-8-sig") as f:
                        if not isinstance(json.load(f), dict):
                            raise ValueError("not a theme file")
                    shutil.copy2(p, os.path.join(self.tm.user_dir(), name))
                    ok.append(f"Installed theme {name}")
                elif ext == ".qss":
                    self._qss_theme(p, name)
                    ok.append(f"Installed style sheet {name} as a theme")
                elif ext in td.IMAGE_EXT:
                    if not td.detect_role(name):
                        bad.append(f"{name}: can't tell which button this icon is for - rename it like back.png, reload.svg, "
                                   "star.png, mic.png, download.png ...")
                        continue
                    shutil.copy2(p, os.path.join(self.dir, name))
                    os.utime(os.path.join(self.dir, name))                 # the newest file wins
                    icons += 1
                else:
                    bad.append(f"{name}: not a theme or icon file")
            except Exception as e:
                bad.append(f"{name}: {e}")
        if icons:
            ok.append(f"{icons} custom icon(s) added")
            self.refresh()
        self.tm.reload()
        new = [t for t in self.tm.ordered() if t.id not in before]
        if new:
            self.tm.select(new[0].id)
            ok.append("Theme switched to " + new[0].name)
        elif any(x.startswith("Installed") for x in ok):
            ok.append("(the theme file replaced an existing one - choose it in the Themes menu)")
        return ok, bad
