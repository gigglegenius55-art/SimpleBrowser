"""Reading mode for Simple Browser - strips a page to just its article text."""
import re
from html import escape as _he
from html.parser import HTMLParser
from urllib.parse import urlsplit

READER_JS = r"""
(function(){
  try{
    function score(el){
      var t=(el.className+' '+el.id).toLowerCase();
      if(/comment|sidebar|footer|header|nav|menu|advert|promo|social|share|related|widget|cookie|popup/.test(t))return -30;
      var s=/article|post|content|entry|body|main|story/.test(t)?20:0;
      s+=Math.min(el.innerText.length/80,30);
      s+=el.querySelectorAll('p').length*3;
      s-=el.querySelectorAll('a').length;
      return s;
    }
    var cands=Array.from(document.querySelectorAll('article,main,[role=main],[role=article],div,section'));
    if(!cands.length)return null;
    cands.sort(function(a,b){return score(b)-score(a);});
    var best=cands[0];
    var STRIP='script,style,noscript,nav,header,footer,aside,form,button,[class*=ad],[id*=ad],'
      +'[class*=promo],[class*=social],[class*=share],[class*=comment],[class*=sidebar],'
      +'[class*=newsletter],[class*=popup],[class*=widget],[class*=banner],[class*=subscribe],'
      +'[class*=related],[aria-hidden=true],[role=complementary],[role=navigation],[role=banner]';
    var clone=best.cloneNode(true);
    clone.querySelectorAll(STRIP).forEach(function(n){n.remove();});
    clone.querySelectorAll('img[src]').forEach(function(i){try{i.src=new URL(i.getAttribute('src'),location.href).href;}catch(e){}});
    clone.querySelectorAll('a[href]').forEach(function(a){try{a.href=new URL(a.getAttribute('href'),location.href).href;}catch(e){}});
    var byline='';
    var bEl=document.querySelector('[class*=author],[class*=byline],[rel=author],[itemprop=author]');
    if(bEl)byline=bEl.innerText.trim().slice(0,120);
    var wc=(clone.innerText.match(/\S+/g)||[]).length;
    return{title:document.title,byline:byline,content:clone.innerHTML,wordCount:wc};
  }catch(e){return null;}
})()
"""

_STRIP_TAGS = re.compile(r"<(?:script|style|noscript|nav|header|footer|aside|form)[^>]*>.*?</(?:script|style|noscript|nav|header|footer|aside|form)>", re.I | re.S)
_TAG = re.compile(r"<[^>]+>")
_SPACES = re.compile(r"\s+")
_GOOD = re.compile(r"article|post-body|entry-content|post-content|story|article-body|main-content", re.I)
_BAD = re.compile(r"comment|sidebar|nav|menu|footer|header|advert|promo|share|related|widget|cookie|popup", re.I)

def _text(html): return _SPACES.sub(" ", _TAG.sub(" ", html)).strip()

def extract_article(html, url=""):
    if not html: return None, None, None
    try:
        cleaned = _STRIP_TAGS.sub("", html)
        title_m = re.search(r"<title[^>]*>(.*?)</title>", cleaned, re.I | re.S)
        title = _text(title_m.group(1)) if title_m else ""
        blocks = []
        for m in re.finditer(r"<(div|article|section|main)[^>]*>", cleaned, re.I):
            attrs = {k.lower(): v for k, v in re.findall(r'(\w+)=["\']([^"\']*)["\']', m.group(0))}
            cls = attrs.get("class", "") + " " + attrs.get("id", "")
            sc = (25 if _GOOD.search(cls) else 0) + (-30 if _BAD.search(cls) else 0)
            end = cleaned.find("</" + m.group(1).lower() + ">", m.end())
            fragment = cleaned[m.end():end if end > 0 else len(cleaned)]
            words = len(_text(fragment).split())
            if words > 50: blocks.append((sc + words // 8, fragment))
        if not blocks: return title or None, None, None
        blocks.sort(key=lambda x: x[0], reverse=True)
        content = blocks[0][1]
        byline_m = re.search(r'(?:author|byline)[^>]*>([^<]{5,100})<', content, re.I)
        byline = byline_m.group(1).strip() if byline_m else ""
        return title or None, byline or None, content
    except Exception: return None, None, None

_CSS = """
:root{--bg:#faf8f3;--text:#2b2523;--link:#6d4c41;--muted:#8d7a6c;font-family:Georgia,'Palatino Linotype',serif}
@media(prefers-color-scheme:dark){:root{--bg:#1a1714;--text:#e8e0d5;--link:#c8a882;--muted:#9e8e7c}}
body{background:var(--bg);color:var(--text);font-size:1.18rem;line-height:1.8;margin:0;padding:40px 20px 80px;word-break:break-word}
#sb-reader{max-width:680px;margin:0 auto}
h1,h2,h3,h4{line-height:1.3;margin:1.4em 0 .5em}p{margin:.9em 0}
img{max-width:100%;height:auto;border-radius:6px;margin:1em 0}a{color:var(--link)}
blockquote{border-left:3px solid var(--muted);margin:1em 0;padding:.5em 1em;color:var(--muted)}
code,pre{font-family:Consolas,monospace;font-size:.88em;background:#0001;padding:.1em .35em;border-radius:4px}
pre{padding:1em;overflow-x:auto;display:block}
#sb-meta{font-size:.88rem;color:var(--muted);margin-bottom:2em;padding-bottom:1em;border-bottom:1px solid #0002}
#sb-toolbar{position:fixed;bottom:20px;right:20px;display:flex;gap:8px}
.sb-btn{background:var(--bg);color:var(--text);border:1px solid #0003;border-radius:8px;padding:7px 14px;cursor:pointer;font-size:.85rem;box-shadow:0 2px 8px #0002}
"""
_SIZES = ["0.95rem","1.05rem","1.18rem","1.32rem","1.5rem"]
_SIZE_LABELS = ["Smallest","Smaller","Normal","Larger","Largest"]

def reader_page_html(title, byline, content_html, url="", dark=False):
    t = _he(re.sub(r"<[^>]+>","",title or "Article") or "Article")
    by = f'<div id="sb-meta">{"By " + re.sub(chr(60)+"[^>]+>","",byline) if byline else ""}'
    if url: by += f' &nbsp;·&nbsp; <a href="{_he(url)}" style="color:inherit">Original article ↗</a>'
    by += "</div>"
    opts = "".join(f'<option value="{f}"{" selected" if i==2 else ""}>{_SIZE_LABELS[i]}</option>' for i,f in enumerate(_SIZES))
    return f"""<!doctype html><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>{t} – Reader</title><style>{_CSS}</style><body>
<div id="sb-reader"><h1>{t}</h1>{by}<div id="sb-content">{content_html or "<p>No article found on this page.</p>"}</div></div>
<div id="sb-toolbar">
  <select class="sb-btn" onchange="document.body.style.fontSize=this.value">{opts}</select>
  <button class="sb-btn" onclick="history.back()">✕ Exit reader</button>
</div></body>"""
