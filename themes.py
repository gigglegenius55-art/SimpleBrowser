"""Themes for Simple Browser - colours, fonts, icons, a wallpaper start screen and your own extra styling.

A theme is just files; nothing has to be programmed:
  * a single   my-theme.json                      (colours and a few settings)
  * a folder   my-theme/theme.json + pictures      (wallpaper.jpg, icons/back.svg, logo.svg, style.qss ...)
  * a .zip     my-theme.zip   containing the same  (also accepted as .sbtheme)
Drop it into a themes folder (Themes menu -> Open themes folder) and it appears in the Themes menu by itself.
Nothing in a theme can run code: it holds colours, pictures and a Qt style sheet only.
"""
import base64
import hashlib
import json
import os
import re
import shutil
import sys
import zipfile
from dataclasses import dataclass, field

from PyQt6 import QtSvg                                   # noqa: F401  (makes sure SVG support is packaged)
from PyQt6.QtCore import QBuffer, QByteArray, QFileSystemWatcher, QIODevice, QObject, QSize, Qt, QTimer, QUrl, pyqtSignal
from PyQt6.QtGui import QColor, QDesktopServices, QIcon, QImage, QImageReader, QPainter, QPalette, QPixmap
from PyQt6.QtSvg import QSvgRenderer
from PyQt6.QtWidgets import QApplication

DEFAULT_THEME = "crimson-eclipse"
SYSTEM_ID = "system"
ICON_KEYS = ("back", "forward", "reload", "home", "star", "star_on", "downloads", "new_tab")
# further toolbar buttons a theme may also give pictures for (they are used by iconset.py; a theme only needs the 8 above)
EXTRA_ICON_KEYS = ("history", "incognito", "anon", "mic", "mic_off", "thermo", "popup", "vpn", "eye_on", "eye_off",
                   "location", "search", "private_tab", "close")
ALL_ICON_KEYS = ICON_KEYS + EXTRA_ICON_KEYS
ICON_ALIASES = {"download": "downloads"}                  # the other spelling of the same button
ICON_STYLES = ("line", "bold", "thin", "retro", "glyph")
COLOR_ALIASES = {"bg": "window", "field": "input"}        # the short names the earlier theme format used
IMG_EXTS = (".svg", ".png", ".jpg", ".jpeg", ".webp", ".ico", ".bmp", ".gif")
THEME_EXTS = (".json", ".zip", ".sbtheme")
MAX_QSS = 200_000
MAX_IMAGE_BYTES = 30 * 1024 * 1024
MAX_ZIP_BYTES = 80 * 1024 * 1024
MAX_ZIP_FILES = 400

BASE = {
    "dark": {"window": "#1e1f24", "surface": "#26282e", "input": "#2d3037", "text": "#e8e8ec", "muted": "#9a9ca6",
             "accent": "#5b8def", "accent_text": "#ffffff", "border": "#3a3d46", "link": "#7aa7ff",
             "toolbar": "#22242a", "tab_active": "#33363e", "tab_inactive": "#25272d", "selection": "#3b5fa8",
             "danger": "#e05561"},
    "light": {"window": "#f4f5f7", "surface": "#ffffff", "input": "#ffffff", "text": "#202124", "muted": "#6b6f76",
              "accent": "#2f6fed", "accent_text": "#ffffff", "border": "#d4d7dd", "link": "#1a5ae0",
              "toolbar": "#eceef1", "tab_active": "#ffffff", "tab_inactive": "#e3e5e9", "selection": "#bcd2fb",
              "danger": "#d93a49"},
}
COLOR_KEYS = tuple(BASE["dark"])


@dataclass
class Theme:
    id: str
    name: str
    author: str = ""
    mode: str = "dark"
    colors: dict = field(default_factory=dict)       # every key of COLOR_KEYS, always complete
    font_family: str = ""
    font_size: int = 0
    radius: int = 8
    folder: str = ""
    wallpaper: str = ""                              # absolute path inside the theme folder, or ""
    wallpaper_dim: float = 0.35                      # how much the start-screen picture is darkened (0-0.9)
    icons: dict = field(default_factory=dict)        # key -> absolute path
    logo: str = ""
    qss_path: str = ""
    start: dict = field(default_factory=dict)        # title / subtitle / greeting / show_clock
    dark_web: str = "off"                            # off | on : darken web pages with this theme
    builtin: bool = False
    source: str = ""                                 # where it was loaded from (for the "problems" list)
    group: str = ""                                  # menu section for built-in themes ("Retro", "Minimal" ...)
    icon_style: str = ""                             # line | bold | thin | retro | glyph (for buttons the theme has no picture for)
    icon_color: str = ""                             # colour of those drawn icons ("" = the text colour)
    qss_text: str = ""                               # extra style sheet written straight into theme.json

    def derived(self):
        """Colours that follow from the main ones, so a theme only has to give a few."""
        c = self.colors
        mix = lambda a, b, t: _mix(c[a], c[b], t)
        return {"hover": mix("surface", "accent", 0.22), "surface2": mix("surface", "border", 0.45)}


def _mix(a, b, t):
    ca, cb = QColor(a), QColor(b)
    return QColor(round(ca.red() + (cb.red() - ca.red()) * t), round(ca.green() + (cb.green() - ca.green()) * t),
                  round(ca.blue() + (cb.blue() - ca.blue()) * t)).name()


def slug(text):
    return re.sub(r"[^a-z0-9]+", "-", str(text or "").lower()).strip("-")[:48] or "theme"


def _inside(folder, rel):
    """Absolute path of `rel` if it is a real file inside `folder` (no ../ tricks, no links out), else ''."""
    if not rel or not isinstance(rel, str):
        return ""
    base = os.path.realpath(folder)
    path = os.path.realpath(os.path.join(base, rel))
    if os.path.commonpath([base, path]) != base or not os.path.isfile(path):
        return ""
    return path


def parse_theme(data, folder, source, builtin=False, theme_id=None):
    """Build a Theme from decoded JSON. Returns (Theme | None, [problems])."""
    problems = []
    if not isinstance(data, dict):
        return None, ["theme.json must contain an object { ... }"]
    name = str(data.get("name") or theme_id or os.path.basename(folder) or "Theme")[:60]
    wanted = data.get("mode") if data.get("mode") is not None else (data.get("base") if data.get("base") in ("dark", "light") else None)
    mode = wanted if wanted in ("dark", "light") else "dark"
    if wanted not in (None, "dark", "light"):
        problems.append('"mode" must be "dark" or "light" - using dark')
    colors = dict(BASE[mode])
    for k, v in (data.get("colors") or {}).items():
        k = COLOR_ALIASES.get(k, k)
        if k not in COLOR_KEYS:
            problems.append(f'unknown colour "{k}" ignored')
        elif isinstance(v, str) and QColor.isValidColorName(v):
            colors[k] = QColor(v).name()
        else:
            problems.append(f'colour "{k}": "{v}" is not a colour like #ff3355 - ignored')
    t = Theme(theme_id or slug(name), name, str(data.get("author", ""))[:60], mode, colors, folder=folder,
              builtin=builtin, source=source)
    font = data.get("font") or {}
    if isinstance(font, str):                                      # "font": "Segoe UI" is enough
        font = {"family": font, "size": data.get("font_size", 0)}
    t.font_family = str(font.get("family", ""))[:60]
    try:
        t.font_size = max(0, min(30, int(font.get("size", 0))))
        t.radius = max(0, min(24, int(data.get("radius", 8))))
        t.wallpaper_dim = max(0.0, min(0.9, float(data.get("wallpaper_dim", 0.35))))
    except (TypeError, ValueError):
        problems.append("font size, radius and wallpaper_dim must be numbers")
    for attr, key in (("wallpaper", "wallpaper"), ("logo", "logo")):
        rel = data.get(key)
        if rel:
            p = _inside(folder, rel)
            if p and p.lower().endswith(IMG_EXTS) and os.path.getsize(p) <= MAX_IMAGE_BYTES:
                setattr(t, attr, p)
            else:
                problems.append(f'"{key}": file "{rel}" not found in the theme folder (or not a picture)')
    for k, rel in (data.get("icons") or {}).items():
        k = ICON_ALIASES.get(k, k)
        if k not in ALL_ICON_KEYS:
            problems.append(f'unknown icon "{k}" ignored (allowed: {", ".join(ALL_ICON_KEYS)})')
            continue
        p = _inside(folder, rel)
        if p and p.lower().endswith(IMG_EXTS):
            t.icons[k] = p
        else:
            problems.append(f'icon "{k}": file "{rel}" not found')
    if not data.get("icons"):                                      # none listed: pick up pictures with recognisable names
        import themedata
        for sub in (folder, os.path.join(folder, "icons")):
            try:
                names = sorted(os.listdir(sub))
            except OSError:
                continue
            for n in names:
                if os.path.splitext(n)[1].lower() not in themedata.IMAGE_EXT:
                    continue
                role = themedata.detect_role(n)
                key = ICON_ALIASES.get(role, role)
                p = _inside(folder, os.path.relpath(os.path.join(sub, n), folder))
                if key in ALL_ICON_KEYS and key not in t.icons and p:
                    t.icons[key] = p
    if data.get("qss"):
        if "{" in str(data["qss"]):                                # style sheet text written directly into the json
            t.qss_text = str(data["qss"])[:MAX_QSS]
        else:
            p = _inside(folder, data["qss"])
            if p and os.path.getsize(p) <= MAX_QSS:
                t.qss_path = p
            else:
                problems.append(f'"qss": file "{data["qss"]}" not found or too big')
    t.group = str(data.get("group", ""))[:30]
    if str(data.get("icon_style", "")).lower() in ICON_STYLES:
        t.icon_style = str(data["icon_style"]).lower()
    ic = data.get("icon_color")
    if isinstance(ic, str) and QColor.isValidColorName(ic):
        t.icon_color = QColor(ic).name()
    s = data.get("start_page") or {}
    t.start = {k: str(s.get(k, ""))[:120] for k in ("title", "subtitle", "greeting")}
    t.start["show_clock"] = bool(s.get("show_clock", True))
    t.dark_web = "on" if str(data.get("dark_web", "off")).lower() in ("on", "true", "1", "dark") else "off"
    return t, problems


def load_json_file(path, builtin=False):
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError) as ex:
        return None, [f"cannot read {os.path.basename(path)}: {ex}"]
    return parse_theme(data, os.path.dirname(path), path, builtin, slug(os.path.splitext(os.path.basename(path))[0]))


def load_folder(folder, builtin=False):
    return load_json_file_in(folder, os.path.join(folder, "theme.json"), builtin)


def load_json_file_in(folder, path, builtin):
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError) as ex:
        return None, [f"{os.path.basename(folder)}: cannot read theme.json: {ex}"]
    return parse_theme(data, folder, folder, builtin, slug(os.path.basename(folder)))


def safe_extract(zip_path, dest):
    """Unpack a theme zip without letting it write outside `dest`. Returns the folder that holds theme.json."""
    with zipfile.ZipFile(zip_path) as z:
        infos = z.infolist()
        if len(infos) > MAX_ZIP_FILES or sum(i.file_size for i in infos) > MAX_ZIP_BYTES:
            raise ValueError("this zip is too big to be a theme")
        os.makedirs(dest, exist_ok=True)
        base = os.path.realpath(dest)
        for i in infos:
            target = os.path.realpath(os.path.join(base, i.filename))
            if os.path.commonpath([base, target]) != base:
                raise ValueError("the zip tries to write outside its folder")
            if i.is_dir():
                os.makedirs(target, exist_ok=True)
            else:
                os.makedirs(os.path.dirname(target), exist_ok=True)
                with z.open(i) as src, open(target, "wb") as out:
                    shutil.copyfileobj(src, out)
    for root, _dirs, files in os.walk(dest):
        if "theme.json" in files:
            return root
    raise ValueError("no theme.json inside the zip")


def icon_from_file(path, sizes=(16, 20, 24, 32, 48)):
    """A QIcon from svg/png/...; SVG is drawn ourselves so it never depends on a Qt plug-in being present."""
    if path.lower().endswith(".svg"):
        r = QSvgRenderer(path)
        if not r.isValid():
            return QIcon()
        ic = QIcon()
        for s in sizes:
            pm = QPixmap(s, s)
            pm.fill(Qt.GlobalColor.transparent)
            p = QPainter(pm)
            p.setRenderHint(QPainter.RenderHint.Antialiasing)
            r.render(p)
            p.end()
            ic.addPixmap(pm)
        return ic
    return QIcon(path)


class ThemeManager(QObject):
    changed = pyqtSignal()          # the active theme (or its settings) changed
    listChanged = pyqtSignal()      # themes were added / removed / reloaded

    def __init__(self, bundled_dirs, user_dirs, cache_dir, prefs, parent=None):
        super().__init__(parent)
        self.bundled_dirs, self.user_dirs, self.cache_dir, self.prefs = list(bundled_dirs), list(user_dirs), cache_dir, prefs
        self.themes, self.problems = {}, []
        self.current_id = str(prefs.value("theme", DEFAULT_THEME))
        self._orig = None
        self._icons = {}
        self.icon_pack_handler = None            # set by iconset.py: takes an unpacked folder of pictures, returns True if it used them
        self._wall_cache = {}
        self._reload_timer = QTimer(self)
        self._reload_timer.setSingleShot(True)
        self._reload_timer.timeout.connect(self._auto_reload)
        for d in self.user_dirs:
            try:
                os.makedirs(d, exist_ok=True)
            except OSError:
                pass                                            # e.g. a read-only install folder: that place is just skipped
        self._seed_user_dir()
        self.watcher = QFileSystemWatcher([d for d in self.user_dirs if os.path.isdir(d)], self)
        self.watcher.directoryChanged.connect(lambda _p: self._reload_timer.start(700))
        self.reload()

    def _seed_user_dir(self):
        """Put the example folder and the how-to into your themes folder, so it is easy to find and copy."""
        dest = self.user_dirs[0] if self.user_dirs else ""
        for src_root in self.bundled_dirs:
            try:
                for name in ("THEMES_README.txt", "_template"):
                    src, dst = os.path.join(src_root, name), os.path.join(dest, name)
                    if os.path.exists(src) and dest and not os.path.exists(dst):
                        shutil.copytree(src, dst) if os.path.isdir(src) else shutil.copyfile(src, dst)
            except OSError:
                pass

    # ---- loading
    def reload(self):
        self.themes, self.problems = {}, []
        sys_theme = Theme(SYSTEM_ID, "Classic (system look)", mode="light", colors=dict(BASE["light"]), builtin=True,
                          start={"title": "Simple Browser", "subtitle": "", "greeting": "", "show_clock": True})
        self.themes[SYSTEM_ID] = sys_theme
        for dirs, builtin in ((self.bundled_dirs, True), (self.user_dirs, False)):    # your own override the built-in ones
            for d in dirs:
                self._scan(d, builtin)
        if self.current_id not in self.themes:
            # an earlier version stored keys such as "retro_green" or "u:sunset.json": same theme, different spelling
            alt = slug(re.sub(r"^u:|\.(json|qss|zip|sbtheme)$", "", self.current_id))
            self.current_id = alt if alt in self.themes else (DEFAULT_THEME if DEFAULT_THEME in self.themes else SYSTEM_ID)
        self._icons.clear()
        self.listChanged.emit()

    def _scan(self, root, builtin):
        if not os.path.isdir(root):
            return
        for name in sorted(os.listdir(root), key=str.lower):
            path = os.path.join(root, name)
            if name.startswith(("_", ".")):
                continue
            theme, probs = None, []
            try:
                if os.path.isdir(path) and os.path.isfile(os.path.join(path, "theme.json")):
                    theme, probs = load_folder(path, builtin)
                elif os.path.isfile(path) and name.lower().endswith(".json"):
                    theme, probs = load_json_file(path, builtin)
                elif os.path.isfile(path) and name.lower().endswith((".zip", ".sbtheme")):
                    key = hashlib.sha1((path + str(os.path.getmtime(path))).encode()).hexdigest()[:12]
                    dest = os.path.join(self.cache_dir, key)
                    try:
                        folder = dest if os.path.isdir(dest) and os.path.isfile(os.path.join(dest, "theme.json")) else safe_extract(path, dest)
                    except ValueError as ex:
                        if "no theme.json" in str(ex) and self.icon_pack_handler and self.icon_pack_handler(dest):
                            continue                                       # it was a pack of icons, not a theme
                        raise
                    theme, probs = load_folder(folder, builtin)
                    if theme:
                        theme.id, theme.source = slug(os.path.splitext(name)[0]), path
            except Exception as ex:                                     # a bad theme must never stop the browser
                probs = [f"{name}: {ex}"]
            self.problems += [f"{name}: {p}" for p in probs]
            if theme:
                self.themes[theme.id] = theme

    def _auto_reload(self):
        self.reload()
        self.apply(QApplication.instance())

    # ---- access
    def current(self):
        return self.themes.get(self.current_id) or self.themes[SYSTEM_ID]

    def ordered(self):
        items = [t for t in self.themes.values() if t.id != SYSTEM_ID]
        items.sort(key=lambda t: (t.builtin, t.name.lower()))             # your own first, then built-in
        return [self.themes[SYSTEM_ID]] + items

    def dark_web_enabled(self):
        mode = str(self.prefs.value("dark_web_mode", "theme"))
        return True if mode == "on" else False if mode == "off" else self.current().dark_web == "on"

    def start_page_enabled(self):
        return self.prefs.value("start_page", True, type=bool)

    def icon(self, key):
        t = self.current()
        if key not in t.icons:
            return None
        k = (t.id, key)
        if k not in self._icons:
            self._icons[k] = icon_from_file(t.icons[key])
        return self._icons[k] if not self._icons[k].isNull() else None

    def logo_icon(self):
        t = self.current()
        return icon_from_file(t.logo) if t.logo else None

    # ---- applying
    def select(self, theme_id, app=None):
        if theme_id in self.themes:
            self.current_id = theme_id
            self.prefs.setValue("theme", theme_id)
            self.apply(app or QApplication.instance())

    def apply(self, app):
        if app is None:
            return
        if self._orig is None:
            self._orig = (app.style().objectName(), QPalette(app.palette()), app.styleSheet())
        t = self.current()
        if t.id == SYSTEM_ID:
            app.setStyleSheet(self._orig[2])
            app.setStyle(self._orig[0])
            app.setPalette(self._orig[1])
        else:
            app.setStyle("Fusion")
            app.setPalette(make_palette(t))
            app.setStyleSheet(build_qss(t, os.path.join(self.cache_dir, "assets")))
        self._icons.clear()
        self.changed.emit()

    # ---- live preview (used by the theme maker; nothing is saved)
    def preview(self, theme):
        self._before_preview = getattr(self, "_before_preview", None) or self.current_id
        theme.id = "__preview__"
        self.themes["__preview__"] = theme
        self.current_id = "__preview__"
        self.apply(QApplication.instance())

    def end_preview(self):
        before = getattr(self, "_before_preview", None)
        self._before_preview = None
        self.themes.pop("__preview__", None)
        if before:
            self.current_id = before if before in self.themes else SYSTEM_ID
        self.apply(QApplication.instance())

    # ---- start screen wallpaper (a data URI, so the start page is one self-contained file)
    def wallpaper_uri(self, theme=None, max_width=1920, quality=82):
        t = theme or self.current()
        if not t.wallpaper:
            return ""
        key = (t.wallpaper, os.path.getmtime(t.wallpaper), max_width)
        if key not in self._wall_cache:
            r = QImageReader(t.wallpaper)
            r.setAutoTransform(True)
            img = r.read()
            if img.isNull():
                return ""
            if img.width() > max_width:
                img = img.scaledToWidth(max_width, Qt.TransformationMode.SmoothTransformation)
            buf, fmt = QBuffer(), ("PNG" if img.hasAlphaChannel() else "JPEG")
            buf.open(QIODevice.OpenModeFlag.WriteOnly)
            img.save(buf, fmt, quality)
            mime = "image/png" if fmt == "PNG" else "image/jpeg"
            self._wall_cache[key] = f"data:{mime};base64," + base64.b64encode(bytes(buf.data())).decode("ascii")
        return self._wall_cache[key]

    # ---- your own themes
    def user_dir(self):
        return self.user_dirs[0]

    def open_folder(self):
        QDesktopServices.openUrl(QUrl.fromLocalFile(self.user_dir()))

    def save_theme(self, spec, wallpaper_src="", icons_src=""):
        """Write a custom theme into the user themes folder and load it. Returns its id."""
        name = str(spec.get("name") or "My theme").strip()[:60] or "My theme"
        tid, n = slug(name), 2
        existing = {t.id for t in self.themes.values() if not t.builtin}
        base = tid
        while tid in self.themes and tid not in existing:
            tid, n = f"{base}-{n}", n + 1
        folder = os.path.join(self.user_dir(), tid)
        os.makedirs(folder, exist_ok=True)
        data = {"name": name, "author": spec.get("author", ""), "mode": spec.get("mode", "dark"),
                "colors": {k: v for k, v in (spec.get("colors") or {}).items() if k in COLOR_KEYS},
                "radius": int(spec.get("radius", 8)), "dark_web": spec.get("dark_web", "off"),
                "start_page": spec.get("start_page", {}), "wallpaper_dim": float(spec.get("wallpaper_dim", 0.35))}
        if wallpaper_src and os.path.isfile(wallpaper_src):
            img = QImageReader(wallpaper_src)
            img.setAutoTransform(True)
            im = img.read()
            if not im.isNull():
                if im.width() > 2560:
                    im = im.scaledToWidth(2560, Qt.TransformationMode.SmoothTransformation)
                im.save(os.path.join(folder, "wallpaper.jpg"), "JPEG", 88)
                data["wallpaper"] = "wallpaper.jpg"
        if icons_src and os.path.isdir(icons_src):
            os.makedirs(os.path.join(folder, "icons"), exist_ok=True)
            data["icons"] = {}
            for f in os.listdir(icons_src):
                stem, ext = os.path.splitext(f)
                if stem in ICON_KEYS and ext.lower() in IMG_EXTS:
                    shutil.copyfile(os.path.join(icons_src, f), os.path.join(folder, "icons", stem + ext.lower()))
                    data["icons"][stem] = f"icons/{stem}{ext.lower()}"
        with open(os.path.join(folder, "theme.json"), "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2, ensure_ascii=False)
        self.reload()
        return tid

    def export_theme(self, theme_id, zip_path):
        t = self.themes.get(theme_id)
        if not t or theme_id == SYSTEM_ID:
            raise ValueError("this theme has nothing to export")
        with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as z:
            if t.source.lower().endswith(".json") and os.path.isfile(t.source):          # a single-file theme
                z.write(t.source, "theme.json")
            elif t.folder and os.path.isdir(t.folder):
                for root, _d, files in os.walk(t.folder):
                    for f in files:
                        full = os.path.join(root, f)
                        z.write(full, os.path.relpath(full, t.folder))
            else:
                raise ValueError("this theme has no files to export")

    def _in_user_dirs(self, path):
        real = os.path.realpath(path)
        for d in self.user_dirs:
            base = os.path.realpath(d)
            if real != base and os.path.commonpath([base, real]) == base:
                return True
        return False

    def delete_theme(self, theme_id):
        """Remove one of YOUR themes (folder, file or zip). Built-in themes cannot be deleted."""
        t = self.themes.get(theme_id)
        if not t or t.builtin or not t.source or not self._in_user_dirs(t.source):
            return False
        if os.path.isdir(t.source):
            shutil.rmtree(t.source, ignore_errors=True)
        else:
            try:
                os.remove(t.source)
            except OSError:
                return False
        self.reload()
        return True


def make_palette(t):
    c = {k: QColor(v) for k, v in t.colors.items()}
    d = {k: QColor(v) for k, v in t.derived().items()}
    p = QPalette()
    R = QPalette.ColorRole
    for role, col in ((R.Window, c["window"]), (R.WindowText, c["text"]), (R.Base, c["input"]), (R.AlternateBase, c["surface"]),
                      (R.Text, c["text"]), (R.Button, d["surface2"]), (R.ButtonText, c["text"]), (R.BrightText, c["accent_text"]),
                      (R.Highlight, c["accent"]), (R.HighlightedText, c["accent_text"]), (R.ToolTipBase, c["surface"]),
                      (R.ToolTipText, c["text"]), (R.Link, c["link"]), (R.LinkVisited, c["link"]),
                      (R.PlaceholderText, c["muted"]), (R.Light, d["hover"]), (R.Midlight, c["border"]),
                      (R.Mid, c["border"]), (R.Dark, c["window"]), (R.Shadow, QColor("#000000"))):
        p.setColor(role, col)
    for role in (R.Text, R.ButtonText, R.WindowText):
        p.setColor(QPalette.ColorGroup.Disabled, role, c["muted"])
    return p


_QSS = """
QMainWindow, QDialog { background: @window; }
QWidget { color: @text; @font }
QToolBar { background: @toolbar; border: none; spacing: 4px; padding: 3px; }
QToolBar QLabel { color: @muted; }
QToolButton { background: transparent; border: 1px solid transparent; border-radius: @radius; padding: 4px 8px; color: @text; }
QToolButton:hover { background: @hover; border-color: @border; }
QToolButton:pressed, QToolButton:checked { background: @accent; color: @accent_text; }
QToolButton::menu-indicator { image: none; }
QMenuBar { background: @toolbar; color: @text; }
QMenuBar::item { background: transparent; padding: 4px 10px; border-radius: @radius; }
QMenuBar::item:selected { background: @accent; color: @accent_text; }
QMenu { background: @surface; border: 1px solid @border; padding: 4px; }
QMenu::item { padding: 5px 26px 5px 22px; border-radius: 4px; color: @text; }
QMenu::item:selected { background: @accent; color: @accent_text; }
QMenu::item:disabled { color: @muted; }
QMenu::separator { height: 1px; background: @border; margin: 4px 8px; }
QLineEdit, QSpinBox, QDoubleSpinBox, QComboBox, QPlainTextEdit, QTextEdit {
  background: @input; border: 1px solid @border; border-radius: @radius; padding: 4px 8px; selection-background-color: @selection; color: @text; }
QLineEdit:focus, QComboBox:focus, QSpinBox:focus, QPlainTextEdit:focus { border: 1px solid @accent; }
QComboBox QAbstractItemView { background: @surface; selection-background-color: @accent; selection-color: @accent_text; border: 1px solid @border; }
QPushButton { background: @surface2; border: 1px solid @border; border-radius: @radius; padding: 5px 12px; color: @text; }
QPushButton:hover { border-color: @accent; }
QPushButton:pressed, QPushButton:checked { background: @accent; color: @accent_text; }
QPushButton:disabled { color: @muted; }
QTabWidget::pane { border: none; }
QTabBar { background: @toolbar; }
QTabBar::tab { background: @tab_inactive; color: @muted; padding: 6px 14px; margin-right: 2px; min-width: 90px; max-width: 230px;
  border-top-left-radius: @radius; border-top-right-radius: @radius; }
QTabBar::tab:selected { background: @tab_active; color: @text; border-bottom: 2px solid @accent; }
QTabBar::tab:hover:!selected { background: @hover; color: @text; }
QStatusBar { background: @toolbar; color: @muted; }
QStatusBar::item { border: none; }
QListWidget, QTreeWidget, QTableWidget, QAbstractScrollArea { background: @surface; border: 1px solid @border; border-radius: @radius; }
QListWidget::item { padding: 6px; border-radius: 4px; }
QListWidget::item:selected { background: @accent; color: @accent_text; }
QScrollArea { background: transparent; border: none; }
QScrollBar:vertical { background: transparent; width: 12px; margin: 0; }
QScrollBar:horizontal { background: transparent; height: 12px; margin: 0; }
QScrollBar::handle:vertical { background: @border; border-radius: 5px; min-height: 30px; margin: 2px; }
QScrollBar::handle:horizontal { background: @border; border-radius: 5px; min-width: 30px; margin: 2px; }
QScrollBar::handle:hover { background: @accent; }
QScrollBar::add-line, QScrollBar::sub-line { height: 0; width: 0; }
QScrollBar::add-page, QScrollBar::sub-page { background: transparent; }
QSlider::groove:horizontal { height: 4px; background: @border; border-radius: 2px; }
QSlider::sub-page:horizontal { background: @accent; border-radius: 2px; }
QSlider::handle:horizontal { background: @accent; width: 14px; margin: -6px 0; border-radius: 7px; }
QCheckBox, QRadioButton { spacing: 6px; }
QToolTip { background: @surface; color: @text; border: 1px solid @accent; padding: 4px; }
QLabel { background: transparent; }
"""


_QSS_CLOSE = """
QTabBar::close-button { image: url("@close"); subcontrol-position: right; margin: 2px; border-radius: 4px; }
QTabBar::close-button:hover { image: url("@close_hover"); background: @accent; }
"""


def _write_close_icons(t, folder):
    """Tab close buttons in the theme's colours (the default ones look wrong on custom colours)."""
    os.makedirs(folder, exist_ok=True)
    out = {}
    for name, color in (("close", t.colors["muted"]), ("close_hover", t.colors["accent_text"])):
        path = os.path.join(folder, f"{t.id}-{name}.svg".replace("__", "_"))
        with open(path, "w", encoding="utf-8") as f:
            f.write(f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 14 14" width="14" height="14">'
                    f'<path d="M3.5 3.5l7 7M10.5 3.5l-7 7" stroke="{color}" stroke-width="1.7" stroke-linecap="round" fill="none"/></svg>')
        out[name] = path.replace("\\", "/")
    return out


def build_qss(t, asset_dir=None):
    c = dict(t.colors)
    c.update(t.derived())
    c["radius"] = f"{t.radius}px"
    font = ""
    if t.font_family:
        font += f'font-family: "{t.font_family}"; '
    if t.font_size:
        font += f"font-size: {t.font_size}pt;"
    c["font"] = font

    def sub(text):
        return re.sub(r"@([a-z_0-9]+)", lambda m: str(c.get(m.group(1), m.group(0))), text)
    out = sub(_QSS)
    if asset_dir:
        try:
            c.update(_write_close_icons(t, asset_dir))
            out += sub(_QSS_CLOSE)
        except OSError:
            pass                                               # keep the default close buttons
    if t.qss_path:
        try:
            with open(t.qss_path, encoding="utf-8") as f:
                out += "\n/* theme's own style sheet */\n" + sub(f.read(MAX_QSS))
        except OSError:
            pass
    if t.qss_text:
        out += "\n/* style sheet written in theme.json */\n" + sub(t.qss_text)
    return out
