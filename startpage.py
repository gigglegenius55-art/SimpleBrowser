"""The themed start screen shown for new tabs: wallpaper, clock, search box and your favourite sites."""
import html
import json
import os


def render(theme, wallpaper_uri, engine_name, search_prefix, search_suffix, sites):
    c = theme.colors
    s = theme.start or {}
    title = s.get("title") or "Simple Browser"
    subtitle = s.get("subtitle") or ""
    greeting = s.get("greeting") or ""
    esc = html.escape
    dim = max(0.0, min(0.9, theme.wallpaper_dim))
    bg = (f"linear-gradient(rgba(0,0,0,{dim}),rgba(0,0,0,{dim})), url('{wallpaper_uri}') center/cover no-repeat fixed"
          if wallpaper_uri else f"radial-gradient(circle at 70% 20%, {c['surface']}, {c['window']} 70%)")
    tiles = "".join(
        f'<a class="tile" href="{esc(site["u"], quote=True)}" title="{esc(site["u"], quote=True)}">'
        f'<span class="ico">{esc((site["t"] or site["u"]).strip()[:1].upper() or "?")}</span>'
        f'<span class="lbl">{esc((site["t"] or site["u"]).strip()[:22])}</span></a>' for site in sites[:8])
    return f"""<!doctype html><html><head><meta charset="utf-8"><title>New Tab</title>
<meta name="viewport" content="width=device-width,initial-scale=1"><style>
:root{{--accent:{c['accent']};--accent-text:{c['accent_text']};--text:{c['text']};--muted:{c['muted']};
--surface:{c['surface']};--border:{c['border']};--window:{c['window']}}}
*{{box-sizing:border-box}} html,body{{height:100%;margin:0}}
body{{background:{bg};color:var(--text);font-family:"Segoe UI",system-ui,sans-serif;display:flex;align-items:center;justify-content:center}}
.wrap{{width:min(760px,92vw);text-align:center;padding:2vh 0}}
h1{{font-size:15px;letter-spacing:.35em;text-transform:uppercase;color:var(--accent);margin:0 0 6px;font-weight:600;
text-shadow:0 0 18px color-mix(in srgb,var(--accent) 60%,transparent)}}
.sub{{color:var(--muted);margin:0 0 4px;min-height:1.2em}}
#clock{{font-size:clamp(54px,11vw,112px);font-weight:200;letter-spacing:.02em;line-height:1.05;text-shadow:0 4px 30px rgba(0,0,0,.55)}}
#date{{color:var(--muted);margin:2px 0 26px;font-size:16px}}
form{{display:flex;border-radius:999px;background:color-mix(in srgb,var(--surface) 78%,transparent);backdrop-filter:blur(10px);
border:1px solid var(--border);padding:6px 6px 6px 22px;transition:.15s;box-shadow:0 10px 40px rgba(0,0,0,.35)}}
form:focus-within{{border-color:var(--accent);box-shadow:0 0 0 3px color-mix(in srgb,var(--accent) 35%,transparent),0 10px 40px rgba(0,0,0,.35)}}
input{{flex:1;background:transparent;border:0;outline:0;color:var(--text);font-size:18px;min-width:0}}
input::placeholder{{color:var(--muted)}}
button{{border:0;border-radius:999px;background:var(--accent);color:var(--accent-text);font-size:15px;padding:10px 26px;cursor:pointer}}
button:hover{{filter:brightness(1.12)}}
.tiles{{display:flex;flex-wrap:wrap;gap:14px;justify-content:center;margin-top:34px;min-height:80px}}
.tile{{width:96px;text-decoration:none;color:var(--text);border-radius:14px;padding:12px 6px;transition:.15s;
background:color-mix(in srgb,var(--surface) 55%,transparent);border:1px solid transparent;backdrop-filter:blur(6px)}}
.tile:hover{{border-color:var(--accent);transform:translateY(-3px)}}
.ico{{display:flex;width:44px;height:44px;margin:0 auto 8px;border-radius:50%;align-items:center;justify-content:center;
background:var(--accent);color:var(--accent-text);font-weight:600;font-size:18px}}
.lbl{{display:block;font-size:12px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}}
.foot{{position:fixed;bottom:10px;left:0;right:0;text-align:center;color:var(--muted);font-size:12px;opacity:.75}}
</style></head><body><div class="wrap">
<h1>{esc(title)}</h1><p class="sub">{esc(subtitle)}</p>
<div id="clock"{'' if s.get('show_clock', True) else ' hidden'}></div><div id="date"{'' if s.get('show_clock', True) else ' hidden'}></div>
<form id="f" autocomplete="off"><input id="q" placeholder="Search with {esc(engine_name)} or type an address" autofocus><button>Search</button></form>
<div class="tiles">{tiles}</div></div>
<div class="foot">Theme: {esc(theme.name)} &nbsp;·&nbsp; Themes menu to change or add your own</div>
<script>
var PRE={json.dumps(search_prefix)},SUF={json.dumps(search_suffix)},GREET={json.dumps(greeting)};
function tick(){{var d=new Date(),p=function(n){{return(n<10?'0':'')+n}};
document.getElementById('clock').textContent=p(d.getHours())+':'+p(d.getMinutes());
var h=d.getHours(),g=GREET||(h<5?'Still up?':h<12?'Good morning':h<18?'Good afternoon':'Good evening');
document.getElementById('date').textContent=g+' — '+d.toLocaleDateString(undefined,{{weekday:'long',day:'numeric',month:'long'}});}}
tick();setInterval(tick,10000);
document.getElementById('f').addEventListener('submit',function(e){{e.preventDefault();
var q=document.getElementById('q').value.trim();if(!q)return;
var url=/^[a-z][a-z0-9+.-]*:\\/\\//i.test(q)?q:(!/\\s/.test(q)&&/\\./.test(q))?'https://'+q:PRE+encodeURIComponent(q)+SUF;
location.href=url;}});
</script></body></html>"""


def write(path, text):
    folder = os.path.dirname(path)
    if folder:
        os.makedirs(folder, exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        f.write(text)
    os.replace(tmp, path)
