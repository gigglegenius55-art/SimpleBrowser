SIMPLE BROWSER - THEMES
=======================
Drop a theme into this folder and it appears in the Themes menu by itself.

A theme can be:
  - a single file          my-theme.json
  - a folder               my-theme\  (theme.json + wallpaper.jpg + logo.svg + icons\back.svg ... + style.qss)
  - a zip file             my-theme.zip  (or .sbtheme)  with the same inside

Start from the folder  _template  : copy it, rename it, edit theme.json (every setting is explained inside).
Pictures: jpg/png/svg. Your own wallpaper: put the picture in your theme folder and name it in theme.json.
Themes hold only colours, pictures and a style sheet - they cannot run programs.

You can keep themes in either place:
  1. the "themes" folder next to SimpleBrowser.exe
  2. %APPDATA%\SimpleBrowser\themes      (Themes menu > Open themes folder)


ALSO ACCEPTED (added when the browser's two theme systems were merged)
----------------------------------------------------------------------
* A bare  .qss  file: drop it in (or Themes > Install theme or icon file...). It becomes a theme named from a first-line comment
  such as  /* name: My Theme */  and  /* base: light */  (or dark). Your style sheet is added on top of the base colours.
* The earlier file format still works: colour names  bg  and  field  (= window / input), "base": "dark" (= "mode"),
  "font": "Segoe UI" as plain text, and a style sheet written straight into theme.json:  "qss": "QToolBar { ... }".
* Extra optional keys in theme.json:
    "group":      "Retro"        which section of the Themes menu it appears in
    "icon_style": "line"         line | bold | thin | retro | glyph  - how the buttons your theme has no picture for are drawn
    "icon_color": "#ff7a59"      colour of those drawn icons (default: the text colour)
* Pictures for more buttons: besides back, forward, reload, home, star, star_on, downloads, new_tab a theme may also give
  history, incognito, anon, mic, mic_off, thermo, popup, vpn, eye_on, eye_off, location, search, private_tab, close.
  If theme.json lists no "icons" at all, pictures sitting in the theme folder (or its icons subfolder) with a recognisable
  name (back.svg, refresh.png, mic.png ...) are picked up automatically.
* A  .zip  that contains only pictures (no theme.json) is used as a set of custom icons instead of a theme.
* Your OWN icon files, for every theme: put them in  %APPDATA%\SimpleBrowser\icons  - named back.png, refresh.svg, mic.png ...
  They are recognised by name and win over the theme's pictures. (Themes > Icons > Use my custom icon files turns that off.)
