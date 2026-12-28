"""Developer tool: writes the extra built-in themes (themes_palettes/<id>/theme.json, plus style.qss where a theme needs
extra styling such as the Windows-95 bevel) from the palettes in themedata.py. Run:  python make_palette_themes.py
The generated folders are what the browser ships; you can also copy one into your themes folder and edit it by hand."""
import json
import os
import shutil

import themedata as td

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, "themes_palettes")
SKIP = {"system", "light", "dark"}          # plain light / dark / system look already exist as 'classic-light', 'midnight-dark', 'system'
FIRST_FONT = lambda s: [f.strip() for f in s.split(",")][0]


def colours(t):
    c = t["colors"]
    dark = td.is_dark(c["bg"])
    flat = bool(t.get("flat"))
    return {"window": c["bg"], "surface": c["surface"], "input": c["field"], "text": c["text"], "muted": c["muted"],
            "accent": c["accent"], "accent_text": c["accent_text"], "border": c["border"],
            "link": td.mix(c["accent"], "#ffffff", 0.25) if dark else c["accent"],
            "toolbar": c["surface"], "tab_active": c["surface"] if t.get("bevel") else c["field"], "tab_inactive": c["bg"],
            "selection": td.mix(c["accent"], c["bg"], 0.45), "danger": "#e05561" if dark else "#d93a49"}


def extra_qss(key, t):
    c, bw = t["colors"], t.get("bw", 1)
    if t.get("bevel"):                                     # Windows 95: raised buttons, sunken fields
        light, dark = td.mix(c["surface"], "#ffffff", 0.55), td.mix(c["field"], "#000000", 0.35)
        return f"""/* {t['name']}: 3D bevels */
QPushButton {{ border: 2px outset {light}; border-radius: 0; }}
QPushButton:pressed {{ border: 2px inset {dark}; }}
QToolButton {{ border: 2px solid transparent; border-radius: 0; }}
QToolButton:hover {{ border: 2px outset {light}; background: @surface; }}
QToolButton:pressed, QToolButton:checked {{ border: 2px inset {dark}; background: @surface; color: @text; }}
QLineEdit, QComboBox, QSpinBox, QDoubleSpinBox, QTextEdit, QPlainTextEdit {{ border: 2px inset {dark}; border-radius: 0; }}
QTabBar::tab {{ border: 2px outset {light}; border-bottom: none; border-radius: 0; }}
QMenu {{ border: 2px outset {light}; }}
"""
    if t.get("flat"):                                      # minimal: no boxes, only a quiet line
        return f"""/* {t['name']}: flat, no boxes */
QPushButton, QLineEdit, QComboBox, QSpinBox, QDoubleSpinBox, QTextEdit, QPlainTextEdit {{ border: 0; border-bottom: 1px solid @border; border-radius: 0; }}
QToolButton, QToolButton:hover {{ border-color: transparent; }}
QTabBar::tab {{ border: 0; }}
QListWidget, QTreeWidget, QTableWidget, QAbstractScrollArea {{ border: 0; }}
"""
    if bw >= 2:                                            # chunky borders (high contrast, Game Boy)
        return f"""/* {t['name']}: thick borders */
QPushButton, QLineEdit, QComboBox, QSpinBox, QDoubleSpinBox, QTextEdit, QPlainTextEdit, QListWidget {{ border: 2px solid @border; }}
QMenu {{ border: 2px solid @border; }}
"""
    return ""


def main():
    if os.path.isdir(OUT):
        shutil.rmtree(OUT)
    os.makedirs(OUT)
    made = []
    for key, t in td.BUILTIN.items():
        if key in SKIP:
            continue
        folder = os.path.join(OUT, key)
        os.makedirs(folder)
        data = {"name": t["name"], "author": "Simple Browser", "group": t["group"],
                "mode": "dark" if td.is_dark(t["colors"]["bg"]) else "light", "colors": colours(t),
                "font": {"family": FIRST_FONT(t.get("font", "")), "size": int(t.get("font_size", 0))},
                "radius": int(t.get("radius", 6)), "icon_style": t.get("icon_style", "line"), "dark_web": "off",
                "start_page": {"title": "Simple Browser", "subtitle": t["name"]}}
        q = extra_qss(key, t)
        if q:
            with open(os.path.join(folder, "style.qss"), "w", encoding="utf-8") as f:
                f.write(q)
            data["qss"] = "style.qss"
        with open(os.path.join(folder, "theme.json"), "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2, ensure_ascii=False)
        made.append(key)
    print(f"wrote {len(made)} themes to {OUT}: {', '.join(made)}")


if __name__ == "__main__":
    main()
