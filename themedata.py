"""Icon + palette data for Simple Browser - no Qt in this file, so it can be tested anywhere.

The theme ENGINE (colours, style sheets, wallpaper start page, theme files) is themes.py. This file only holds:
* ROLES / SVG / ICON_STYLES / svg_for()  - the built-in icon sets, drawn as SVG in any colour (for every toolbar button)
* detect_role()  - looks at a picture's file name and works out which button it is for
* BUILTIN        - the palettes of the extra built-in themes (make_palette_themes.py turns them into theme folders)
* incognito_qss() - the purple look of incognito windows
"""
import os
import re

# ------------------------------------------------------------------ icon roles
# role -> (text symbol used by the "Text symbols" icon style, label)
ROLES = {
    "back": ("\u25C0", "Back"),
    "forward": ("\u25B6", "Forward"),
    "reload": ("\u27F3", "Reload"),
    "home": ("\u2302", "Home"),
    "star": ("\u2606", "Bookmark"),
    "star_on": ("\u2605", "Bookmarked"),
    "download": ("\u2B07", "Downloads"),
    "new_tab": ("\uFF0B", "New tab"),
    "eye_on": ("\U0001F441", "Visible"),
    "eye_off": ("\U0001FAE5", "Invisible"),
    "popup": ("\U0001F6D1", "Pop-up blocked"),
    "vpn": ("\U0001F6E1", "VPN"),
    "incognito": ("\U0001F576", "Incognito"),
    "history": ("\U0001F552", "History"),
    "location": ("\U0001F4CD", "Location"),
    "search": ("\U0001F50D", "Search"),
    "private_tab": ("\u25CF", "Private tab"),
    "close": ("\u2715", "Close tab"),
    "anon": ("\U0001F575", "Anonymous mode"),
    "mic": ("\U0001F3A4", "Microphone"),
    "mic_off": ("\U0001F507", "Microphone muted"),
    "thermo": ("\U0001F321", "Cooling"),
}

# inner SVG (24x24 grid). @C = the icon colour.
SVG = {
    "back": '<line x1="19" y1="12" x2="5" y2="12"/><polyline points="12 19 5 12 12 5"/>',
    "forward": '<line x1="5" y1="12" x2="19" y2="12"/><polyline points="12 5 19 12 12 19"/>',
    "reload": '<polyline points="23 4 23 10 17 10"/><path d="M20.49 15a9 9 0 1 1-2.12-9.36L23 10"/>',
    "home": '<path d="M3 9l9-7 9 7v11a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z"/><polyline points="9 22 9 12 15 12 15 22"/>',
    "star": '<polygon points="12 2 15.09 8.26 22 9.27 17 14.14 18.18 21.02 12 17.77 5.82 21.02 7 14.14 2 9.27 8.91 8.26 12 2"/>',
    "star_on": '<polygon fill="@C" points="12 2 15.09 8.26 22 9.27 17 14.14 18.18 21.02 12 17.77 5.82 21.02 7 14.14 2 9.27 8.91 8.26 12 2"/>',
    "download": '<path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4"/><polyline points="7 10 12 15 17 10"/><line x1="12" y1="15" x2="12" y2="3"/>',
    "new_tab": '<line x1="12" y1="5" x2="12" y2="19"/><line x1="5" y1="12" x2="19" y2="12"/>',
    "eye_on": '<path d="M1 12s4-8 11-8 11 8 11 8-4 8-11 8-11-8-11-8z"/><circle cx="12" cy="12" r="3"/>',
    "eye_off": '<path d="M17.94 17.94A10.07 10.07 0 0 1 12 20c-7 0-11-8-11-8a18.45 18.45 0 0 1 5.06-5.94M9.9 4.24A9.12 9.12 0 0 1 12 4c7 0 11 8 11 8a18.5 18.5 0 0 1-2.16 3.19m-6.72-1.07a3 3 0 1 1-4.24-4.24"/><line x1="1" y1="1" x2="23" y2="23"/>',
    "popup": '<polygon points="7.86 2 16.14 2 22 7.86 22 16.14 16.14 22 7.86 22 2 16.14 2 7.86 7.86 2"/><line x1="15" y1="9" x2="9" y2="15"/><line x1="9" y1="9" x2="15" y2="15"/>',
    "vpn": '<path d="M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10z"/>',
    "incognito": '<path d="M3 11h18"/><path d="M5 11l2-7h10l2 7"/><circle cx="8" cy="17" r="3"/><circle cx="16" cy="17" r="3"/><path d="M11 17h2"/>',
    "history": '<circle cx="12" cy="12" r="10"/><polyline points="12 6 12 12 16 14"/>',
    "location": '<path d="M21 10c0 7-9 13-9 13s-9-6-9-13a9 9 0 0 1 18 0z"/><circle cx="12" cy="10" r="3"/>',
    "search": '<circle cx="11" cy="11" r="8"/><line x1="21" y1="21" x2="16.65" y2="16.65"/>',
    "private_tab": '<rect x="5" y="5" width="14" height="14" rx="3" fill="@C"/>',
    "anon": '<path d="M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10z"/><polyline points="9 12 11 14 15 10"/>',
    "mic": '<path d="M12 1a3 3 0 0 0-3 3v8a3 3 0 0 0 6 0V4a3 3 0 0 0-3-3z"/><path d="M19 10v2a7 7 0 0 1-14 0v-2"/><line x1="12" y1="19" x2="12" y2="23"/><line x1="8" y1="23" x2="16" y2="23"/>',
    "mic_off": '<line x1="1" y1="1" x2="23" y2="23"/><path d="M9 9v3a3 3 0 0 0 5.12 2.12M15 9.34V4a3 3 0 0 0-5.94-.6"/><path d="M17 16.95A7 7 0 0 1 5 12v-2m14 0v2a7 7 0 0 1-.11 1.23"/><line x1="12" y1="19" x2="12" y2="23"/><line x1="8" y1="23" x2="16" y2="23"/>',
    "thermo": '<path d="M14 14.76V3.5a2.5 2.5 0 0 0-5 0v11.26a4.5 4.5 0 1 0 5 0z"/>',
    "close": '<line x1="18" y1="6" x2="6" y2="18"/><line x1="6" y1="6" x2="18" y2="18"/>',
}

# icon styles: (stroke width, line cap, line join, crisp edges)
ICON_STYLES = {
    "line": ("Line", 2.0, "round", "round", False),
    "bold": ("Bold", 3.0, "round", "round", False),
    "thin": ("Thin line", 1.3, "round", "round", False),
    "retro": ("Retro / pixel", 3.0, "square", "miter", True),
}
GLYPH = "glyph"          # the text-symbol look the browser always had


def svg_for(role, color, style="line"):
    inner = SVG.get(role)
    if inner is None:
        return None
    _label, width, cap, join, crisp = ICON_STYLES.get(style, ICON_STYLES["line"])
    shape = ' shape-rendering="crispEdges"' if crisp else ""
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" width="64" height="64" fill="none" '
            f'stroke="{color}" stroke-width="{width}" stroke-linecap="{cap}" stroke-linejoin="{join}"{shape}>'
            f'{inner.replace("@C", color)}</svg>')


# ------------------------------------------------- which button is this file for?
NOISE = {"icon", "icons", "ic", "btn", "button", "svg", "png", "ico", "img", "image", "small", "large",
         "glyph", "symbol", "outline", "regular", "light", "dark", "px", "toolbar", "browser", "sb"}
ALIASES = {
    "private_tab": "private_tab", "privatetab": "private_tab", "tab_private": "private_tab",
    "new_tab": "new_tab", "newtab": "new_tab", "tab_new": "new_tab", "add_tab": "new_tab",
    "star_on": "star_on", "star_filled": "star_on", "bookmark_on": "star_on", "bookmarked": "star_on",
    "bookmark_filled": "star_on", "favorite_on": "star_on", "favourite_on": "star_on",
    "eye_on": "eye_on", "eye_off": "eye_off", "invisible": "eye_off", "hidden": "eye_off", "visible": "eye_on",
    "go_back": "back", "go_forward": "forward", "arrow_left": "back", "arrow_right": "forward",
    "chevron_left": "back", "chevron_right": "forward", "close_tab": "close",
    "incognito_window": "incognito", "private_window": "incognito", "private_mode": "incognito",
    "pop_up": "popup", "pop_ups": "popup",
}
# a single word in the file name is enough; first match wins
TOKEN_ROLES = [
    ("incognito", "incognito"), ("spy", "incognito"), ("mask", "incognito"), ("private", "incognito"),
    ("back", "back"), ("previous", "back"), ("prev", "back"), ("left", "back"),
    ("forward", "forward"), ("next", "forward"), ("right", "forward"),
    ("reload", "reload"), ("refresh", "reload"), ("rotate", "reload"), ("sync", "reload"),
    ("home", "home"), ("house", "home"),
    ("star", "star"), ("bookmark", "star"), ("bookmarks", "star"), ("favorite", "star"), ("favourite", "star"),
    ("fav", "star"),
    ("download", "download"), ("downloads", "download"),
    ("newtab", "new_tab"), ("plus", "new_tab"), ("add", "new_tab"), ("new", "new_tab"),
    ("eye", "eye"),
    ("popup", "popup"), ("popups", "popup"), ("blocked", "popup"),
    ("thermo", "thermo"), ("thermometer", "thermo"), ("temperature", "thermo"), ("cooling", "thermo"), ("fan", "thermo"),
    ("microphone", "mic"), ("mic", "mic"), ("anonymous", "anon"), ("anon", "anon"), ("stealth", "anon"),
    ("vpn", "vpn"), ("shield", "vpn"), ("proxy", "vpn"),
    ("history", "history"), ("clock", "history"), ("recent", "history"),
    ("location", "location"), ("pin", "location"), ("map", "location"), ("gps", "location"),
    ("marker", "location"),
    ("search", "search"), ("magnifier", "search"), ("find", "search"), ("lens", "search"),
    ("close", "close"), ("cross", "close"), ("cancel", "close"), ("x", "close"),
]
IMAGE_EXT = {".png", ".svg", ".ico", ".jpg", ".jpeg", ".webp", ".bmp"}


def detect_role(filename):
    """'Refresh-24.png' -> 'reload', 'arrow_left.svg' -> 'back'; None when it can't tell."""
    stem = os.path.splitext(os.path.basename(filename))[0].lower()
    toks = [t for t in re.split(r"[^a-z0-9]+", stem) if t and not t.isdigit()]
    toks = [t for t in toks if t not in NOISE and not re.fullmatch(r"\d+x\d+", t)]
    if not toks:
        return None
    if "_".join(toks) in ALIASES:
        return ALIASES["_".join(toks)]
    if stem in ALIASES:
        return ALIASES[stem]
    if "_".join(toks) in ROLES:
        return "_".join(toks)
    tset = set(toks)
    on = bool(tset & {"on", "filled", "fill", "active", "solid", "checked", "full"})
    off = bool(tset & {"off", "mute", "muted", "hidden", "hide", "invisible", "closed", "slash", "disabled"})
    for word, role in TOKEN_ROLES:
        if word in tset:
            if role == "star":
                return "star_on" if on else "star"
            if role == "eye":
                return "eye_off" if off else "eye_on"
            if role == "mic":
                return "mic_off" if off else "mic"
            if role == "close" and "tab" not in tset and word == "x" and len(toks) > 1:
                continue                       # a stray 'x' inside a longer name is not the close button
            return role
    return None


# --------------------------------------------------------------------- colours
def _rgb(h):
    h = h.lstrip("#")
    if len(h) == 3:
        h = "".join(ch * 2 for ch in h)
    return int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)


def mix(a, b, t):
    """Blend colour a toward b by t (0..1); returns '#rrggbb'."""
    ra, ga, ba = _rgb(a)
    rb, gb, bb = _rgb(b)
    return "#%02x%02x%02x" % (round(ra + (rb - ra) * t), round(ga + (gb - ga) * t), round(ba + (bb - ba) * t))


def is_dark(h):
    r, g, b = _rgb(h)
    return (0.299 * r + 0.587 * g + 0.114 * b) < 128


def valid_colour(s):
    return isinstance(s, str) and re.fullmatch(r"#([0-9a-fA-F]{3}|[0-9a-fA-F]{6})", s.strip()) is not None


# ------------------------------------------------------------------ the themes
def T(name, group, bg, surface, field, text, muted, accent, accent_text, border, **kw):
    d = dict(name=name, group=group, colors=dict(bg=bg, surface=surface, field=field, text=text, muted=muted,
                                                accent=accent, accent_text=accent_text, border=border))
    d.update(kw)
    return d


SANS = "Segoe UI, Roboto, Helvetica, Arial, sans-serif"
MONO = "Consolas, Cascadia Mono, Courier New, monospace"
RETRO = "MS Sans Serif, Tahoma, Segoe UI, Arial, sans-serif"

BUILTIN = {
    "system": dict(name="System default (original look)", group="Standard", system=True, icon_style=GLYPH,
                   colors=dict(bg="#f0f0f0", surface="#f0f0f0", field="#ffffff", text="#000000", muted="#666666",
                               accent="#0078d4", accent_text="#ffffff", border="#aaaaaa")),
    "light": T("Clean Light", "Standard", "#f4f5f7", "#ffffff", "#ffffff", "#1f2328", "#6b7280", "#2563eb", "#ffffff",
               "#d9dce1", font=SANS, radius=8, icon_style="line"),
    "dark": T("Clean Dark", "Standard", "#17191c", "#202327", "#2a2e33", "#e6e8eb", "#9aa1ab", "#4c8dff", "#ffffff",
              "#33383f", font=SANS, radius=8, icon_style="line"),
    "midnight": T("Midnight OLED", "Standard", "#000000", "#0a0a0c", "#131316", "#ececf1", "#8a8a96", "#8b5cf6",
                  "#ffffff", "#24242b", font=SANS, radius=10, icon_style="line"),
    "high_contrast": T("High Contrast", "Standard", "#000000", "#000000", "#000000", "#ffffff", "#e0e0e0", "#ffd400",
                       "#000000", "#ffffff", font=SANS, radius=2, bw=2, icon_style="bold"),

    "min_white": T("Minimal White", "Minimal", "#ffffff", "#ffffff", "#f6f6f6", "#111111", "#8a8a8a", "#111111",
                   "#ffffff", "#eeeeee", font=SANS, radius=0, bw=0, flat=True, icon_style="thin"),
    "min_black": T("Minimal Black", "Minimal", "#0c0c0c", "#0c0c0c", "#161616", "#f2f2f2", "#7d7d7d", "#f2f2f2",
                   "#0c0c0c", "#1f1f1f", font=SANS, radius=0, bw=0, flat=True, icon_style="thin"),
    "min_paper": T("Minimal Paper", "Minimal", "#faf8f3", "#faf8f3", "#f1eee6", "#2b2b2b", "#948f84", "#b5532a",
                   "#ffffff", "#e8e3d6", font="Georgia, Segoe UI, serif", radius=2, bw=0, flat=True,
                   icon_style="thin"),

    "retro95": T("Retro Windows 95", "Retro", "#c0c0c0", "#c0c0c0", "#ffffff", "#000000", "#555555", "#000080",
                 "#ffffff", "#c0c0c0", font=RETRO, font_size=9, radius=0, bw=2, bevel=True, icon_style="retro"),
    "retro_green": T("Retro Terminal Green", "Retro", "#000000", "#031203", "#000000", "#33ff33", "#1f9e1f",
                     "#33ff33", "#000000", "#1f9e1f", font=MONO, font_size=10, radius=0, bw=1, icon_style="retro"),
    "retro_amber": T("Retro Terminal Amber", "Retro", "#140c00", "#1d1100", "#140c00", "#ffb000", "#a36f00",
                     "#ffb000", "#140c00", "#7a5400", font=MONO, font_size=10, radius=0, bw=1, icon_style="retro"),
    "retro_gameboy": T("Retro Game Boy", "Retro", "#9bbc0f", "#8bac0f", "#9bbc0f", "#0f380f", "#306230", "#0f380f",
                       "#9bbc0f", "#306230", font=MONO, font_size=10, radius=0, bw=2, icon_style="retro"),
    "retro_synth": T("Retro Synthwave", "Retro", "#1a0b2e", "#241046", "#2b1450", "#f5e9ff", "#a58bd0", "#ff3cac",
                     "#1a0b2e", "#4b2a85", font="Trebuchet MS, Segoe UI, sans-serif", radius=4, bw=1,
                     icon_style="retro"),

    "nord": T("Nord", "Colourful", "#2e3440", "#3b4252", "#434c5e", "#eceff4", "#a3adbf", "#88c0d0", "#2e3440",
              "#4c566a", font=SANS, radius=6, icon_style="line"),
    "dracula": T("Dracula", "Colourful", "#282a36", "#313445", "#383b4e", "#f8f8f2", "#a0a4c0", "#bd93f9", "#282a36",
                 "#44475a", font=SANS, radius=6, icon_style="line"),
    "solar_light": T("Solarized Light", "Colourful", "#fdf6e3", "#eee8d5", "#fdf6e3", "#586e75", "#93a1a1", "#268bd2",
                     "#fdf6e3", "#d9d2bc", font=SANS, radius=5, icon_style="line"),
    "solar_dark": T("Solarized Dark", "Colourful", "#002b36", "#073642", "#073642", "#93a1a1", "#657b83", "#2aa198",
                    "#002b36", "#0f4a58", font=SANS, radius=5, icon_style="line"),
    "gruvbox": T("Gruvbox", "Colourful", "#282828", "#3c3836", "#32302f", "#ebdbb2", "#a89984", "#fabd2f", "#282828",
                 "#504945", font=SANS, radius=4, icon_style="bold"),
    "forest": T("Forest", "Colourful", "#14201a", "#1b2b22", "#20332a", "#dcebe0", "#8fae9a", "#4ade80", "#0b140f",
                "#2c4538", font=SANS, radius=8, icon_style="line"),
    "ocean": T("Ocean", "Colourful", "#0b1d2e", "#10293f", "#143450", "#e1f0ff", "#7fa6c8", "#38bdf8", "#04131f",
               "#1d4466", font=SANS, radius=8, icon_style="line"),
    "rose": T("Rose", "Colourful", "#fff1f4", "#ffffff", "#fff8fa", "#4a1d2b", "#a7677a", "#e11d63", "#ffffff",
              "#f6cdd8", font=SANS, radius=12, icon_style="bold"),
    "sepia": T("Sepia Book", "Colourful", "#f1e7d0", "#e8dcc0", "#f7efdc", "#4b3b27", "#8d7a5c", "#8b5a2b", "#fff8ea",
               "#d3c3a0", font="Georgia, Segoe UI, serif", radius=4, icon_style="thin"),

    # --- Modern developer & aesthetic themes ---
    "catppuccin_mocha": T("Catppuccin Mocha", "Colourful", "#1e1e2e", "#24273a", "#313244", "#cdd6f4", "#a6adc8",
                          "#cba6f7", "#1e1e2e", "#45475a", font=SANS, radius=8, icon_style="line"),
    "catppuccin_latte": T("Catppuccin Latte", "Colourful", "#eff1f5", "#e6e9ef", "#ffffff", "#4c4f69", "#6c6f85",
                          "#8839ef", "#ffffff", "#ccd0da", font=SANS, radius=8, icon_style="line"),
    "tokyo_night": T("Tokyo Night", "Colourful", "#1a1b26", "#24283b", "#1f2335", "#c0caf5", "#7aa2f7",
                     "#7aa2f7", "#1a1b26", "#3b4261", font=SANS, radius=7, icon_style="line"),
    "tokyo_storm": T("Tokyo Night Storm", "Colourful", "#24283b", "#292e42", "#1f2335", "#c0caf5", "#8994b8",
                     "#7dcfff", "#1a1b26", "#3b4261", font=SANS, radius=7, icon_style="line"),
    "one_dark_pro": T("One Dark Pro", "Standard", "#21252b", "#282c34", "#1b1d23", "#abb2bf", "#7f848e",
                      "#61afef", "#1b1d23", "#3e4451", font=SANS, radius=6, icon_style="line"),
    "github_dark": T("GitHub Dark", "Standard", "#0d1117", "#161b22", "#010409", "#e6edf3", "#8b949e",
                     "#2f81f7", "#ffffff", "#30363d", font=SANS, radius=6, icon_style="line"),
    "kanagawa": T("Kanagawa Wave", "Colourful", "#1f1f28", "#2a2a37", "#16161d", "#dcd7ba", "#9a957c",
                  "#7e9cd8", "#1f1f28", "#363646", font=SANS, radius=6, icon_style="line"),
    "ayu_mirage": T("Ayu Mirage", "Colourful", "#1f2430", "#242936", "#191e2a", "#cbccc6", "#707a8c",
                    "#ffcc66", "#1f2430", "#333b4d", font=SANS, radius=6, icon_style="line"),
    "everforest": T("Everforest Dark", "Colourful", "#2b3339", "#323c41", "#232a2e", "#d3c6aa", "#859289",
                    "#a7c080", "#232a2e", "#445055", font=SANS, radius=6, icon_style="line"),
    "cyberpunk": T("Cyberpunk Neon", "Retro", "#0b0c10", "#14161f", "#1a1d29", "#f8f9fa", "#8892b0",
                   "#ffe600", "#0b0c10", "#00e5ff", font=MONO, font_size=10, radius=2, bw=1, icon_style="retro"),
    "crimson_noir": T("Crimson Noir", "Minimal", "#0d0d10", "#141418", "#1c1c22", "#f4f4f6", "#8c8c99",
                      "#e11d48", "#ffffff", "#27272e", font=SANS, radius=4, bw=0, flat=True, icon_style="thin"),
    "monokai_pro": T("Monokai Pro", "Colourful", "#2d2a2e", "#363338", "#221f22", "#fcfcfa", "#939293",
                     "#ffd866", "#221f22", "#4a464c", font=SANS, radius=6, icon_style="bold"),
}


INCOG_BG, INCOG_BG2, INCOG_FG, INCOG_ACC = "#2d2640", "#221c33", "#f1ecff", "#a78bfa"

def incognito_close(close_png_light=""):
    if not close_png_light:
        return ""
    return (f'QMainWindow[incognito="true"] QTabBar::close-button {{ image: url("{close_png_light}"); }}\n'
            f'QMainWindow[incognito="true"] QTabBar::close-button:hover '
            f'{{ background: {mix(INCOG_BG, INCOG_ACC, 0.35)}; }}\n')


def incognito_qss(close_png_light=""):
    """The purple look of incognito windows - applied with every theme, including the system look."""
    return f"""
QMainWindow[incognito="true"] QMenuBar, QMainWindow[incognito="true"] QToolBar,
QMainWindow[incognito="true"] QTabBar {{ background-color: {INCOG_BG}; }}
QMainWindow[incognito="true"] QMenuBar::item, QMainWindow[incognito="true"] QToolButton {{ color: {INCOG_FG}; }}
QMainWindow[incognito="true"] QMenuBar::item:selected, QMainWindow[incognito="true"] QToolButton:hover
    {{ background-color: {mix(INCOG_BG, INCOG_ACC, 0.35)}; }}
QMainWindow[incognito="true"] QTabBar::tab {{ background-color: {INCOG_BG2}; color: #b9aedb; }}
QMainWindow[incognito="true"] QTabBar::tab:selected {{ background-color: {INCOG_BG}; color: #ffffff;
    border-bottom: 2px solid {INCOG_ACC}; }}
QMainWindow[incognito="true"] QStatusBar {{ background-color: {INCOG_BG2}; color: #b9aedb; }}
""" + incognito_close(close_png_light)
