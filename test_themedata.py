"""Icon + palette data (no window needed): icon-file name detection, every drawn icon is valid SVG in every style, the palettes are
valid, the incognito look is well formed, and every generated theme folder (themes_palettes/) matches the theme engine's format."""
import json, os, re, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import themedata as td
HERE = os.path.dirname(os.path.abspath(__file__))
results = []
def check(name, ok, extra=""):
    results.append(bool(ok)); print(("PASS  " if ok else "FAIL  ") + name + (f"   [{extra}]" if extra else ""))

cases = {"back.svg": "back", "Refresh-24.png": "reload", "arrow_left.svg": "back", "ic_home_24dp.png": "home", "bookmark.png": "star",
         "bookmark_filled.png": "star_on", "star-on.svg": "star_on", "eye.png": "eye_on", "eye_off.png": "eye_off", "eye-slash.png": "eye_off",
         "newtab.png": "new_tab", "plus.svg": "new_tab", "download@2x.png": "download", "incognito.svg": "incognito", "private_tab.png": "private_tab",
         "close.svg": "close", "x.svg": "close", "history.ico": "history", "vpn-shield.png": "vpn", "popup_blocked.png": "popup", "gps.png": "location",
         "magnifier.svg": "search", "random_thing.png": None, "forward_arrow.png": "forward", "mic.png": "mic", "microphone.svg": "mic",
         "mic_off.png": "mic_off", "mic-muted.svg": "mic_off", "microphone_slash.png": "mic_off", "thermometer.png": "thermo", "fan.svg": "thermo",
         "cooling.png": "thermo", "anonymous.png": "anon"}
bad = {f: (td.detect_role(f), w) for f, w in cases.items() if td.detect_role(f) != w}
check(f"icon file names are recognised ({len(cases)} examples)", not bad, str(bad))
check("22 button roles, each with a text symbol, a label and a drawing", len(td.ROLES) == 22 and set(td.ROLES) == set(td.SVG))
import xml.dom.minidom as md
n = 0
for role in td.ROLES:
    for st in td.ICON_STYLES:
        md.parseString(td.svg_for(role, "#336699", st)); n += 1
check(f"every icon is valid SVG in every style ({n} combinations)", n == 22 * len(td.ICON_STYLES))
check("star_on is filled, star is not", 'fill="#112233"' in td.svg_for("star_on", "#112233") and 'fill="#112233"' not in td.svg_for("star", "#112233").split(">", 1)[1])
check("colour helpers", td.mix("#000000", "#ffffff", .5) == "#808080" and td.is_dark("#101010") and not td.is_dark("#f0f0f0") and td.valid_colour("#abc") and not td.valid_colour("red"))
check("incognito look: purple rules, braces balanced, close picture optional", td.incognito_qss().count("{") == td.incognito_qss().count("}") and 'QMainWindow[incognito="true"] QToolBar' in td.incognito_qss() and "close-button" in td.incognito_qss("C:/x y/c.png") and "close-button" not in td.incognito_qss())
check("every palette has valid colours", all(td.valid_colour(v) for t in td.BUILTIN.values() for v in t["colors"].values()))

# ---- the generated theme folders match the theme engine's format
base = os.path.join(HERE, "themes_palettes")
folders = sorted(d for d in os.listdir(base) if os.path.isdir(os.path.join(base, d))) if os.path.isdir(base) else []
expect = sorted(k for k in td.BUILTIN if k not in ("system", "light", "dark"))
check(f"themes_palettes/ has a folder for each of the {len(expect)} extra themes", folders == expect, str(set(expect) ^ set(folders)))
KEYS = {"window", "surface", "input", "text", "muted", "accent", "accent_text", "border", "link", "toolbar", "tab_active", "tab_inactive", "selection", "danger"}
try:
    import themes as TH                                    # needs PyQt6 (present on your PC); skipped where it is not installed
    KEYS = set(TH.COLOR_KEYS)
    engine = True
except Exception:
    engine = False
probs = []
for d in folders:
    data = json.load(open(os.path.join(base, d, "theme.json"), encoding="utf-8"))
    if set(data["colors"]) != KEYS: probs.append(f"{d}: colour keys {set(data['colors']) ^ KEYS}")
    if not all(re.fullmatch(r"#[0-9a-f]{6}", v) for v in data["colors"].values()): probs.append(f"{d}: bad colour")
    if data.get("mode") not in ("dark", "light") or data.get("icon_style") not in ("line", "bold", "thin", "retro") or not data.get("group"): probs.append(f"{d}: mode/icon_style/group")
    if data["mode"] != ("dark" if td.is_dark(data["colors"]["window"]) else "light"): probs.append(f"{d}: mode does not match the window colour")
    if data.get("qss") and not os.path.isfile(os.path.join(base, d, data["qss"])): probs.append(f"{d}: style sheet file missing")
    if data.get("qss"):
        q = open(os.path.join(base, d, data["qss"]), encoding="utf-8").read()
        if q.count("{") != q.count("}"): probs.append(f"{d}: unbalanced braces in style.qss")
check("every generated theme.json is complete and consistent" + (" (against the live engine's key list)" if engine else ""), not probs, "; ".join(probs[:3]))
groups = {json.load(open(os.path.join(base, d, "theme.json"), encoding="utf-8"))["group"] for d in folders}
check("themes are grouped Standard / Minimal / Retro / Colourful", groups == {"Standard", "Minimal", "Retro", "Colourful"}, str(groups))
check("bevel / flat / thick-border themes carry a style.qss", all(os.path.isfile(os.path.join(base, k, "style.qss")) for k in ("retro95", "min_white", "min_black", "min_paper", "high_contrast", "retro_gameboy")))
print(); print(f"{sum(results)}/{len(results)} passed"); print("THEMEDATA PASSED" if all(results) else "THEMEDATA FAILED")
sys.exit(0 if all(results) else 1)
