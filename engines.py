"""Search engines for the address bar.

browser.py builds a search as  PREFIX + url-encoded words + SUFFIX  and opens HOME for the home button.
Self-hosted engines (SearXNG, Whoogle...) need the address of your own instance first.
"""
from dataclasses import dataclass
from urllib.parse import urlsplit

GROUPS = ["Private", "Mainstream", "Reference", "Self-hosted"]
DEFAULT_KEY = "brave"


@dataclass(frozen=True)
class Engine:
    key: str
    name: str
    group: str
    search: str                 # prefix; the search words are appended
    home: str
    self_hosted: bool = False


ENGINES = [
    Engine("brave", "Brave Search", "Private", "https://search.brave.com/search?q=", "https://search.brave.com"),
    Engine("duckduckgo", "DuckDuckGo", "Private", "https://duckduckgo.com/?q=", "https://duckduckgo.com"),
    Engine("startpage", "Startpage", "Private", "https://www.startpage.com/do/search?q=", "https://www.startpage.com"),
    Engine("qwant", "Qwant", "Private", "https://www.qwant.com/?q=", "https://www.qwant.com"),
    Engine("mojeek", "Mojeek", "Private", "https://www.mojeek.com/search?q=", "https://www.mojeek.com"),
    Engine("ecosia", "Ecosia", "Private", "https://www.ecosia.org/search?q=", "https://www.ecosia.org"),
    Engine("google", "Google", "Mainstream", "https://www.google.com/search?q=", "https://www.google.com"),
    Engine("bing", "Bing", "Mainstream", "https://www.bing.com/search?q=", "https://www.bing.com"),
    Engine("yahoo", "Yahoo", "Mainstream", "https://search.yahoo.com/search?p=", "https://search.yahoo.com"),
    Engine("yandex", "Yandex", "Mainstream", "https://yandex.com/search/?text=", "https://yandex.com"),
    Engine("wikipedia", "Wikipedia", "Reference", "https://en.wikipedia.org/w/index.php?search=", "https://en.wikipedia.org"),
    Engine("youtube", "YouTube", "Reference", "https://www.youtube.com/results?search_query=", "https://www.youtube.com"),
    Engine("github", "GitHub", "Reference", "https://github.com/search?q=", "https://github.com"),
    Engine("searxng", "SearXNG (your instance)", "Self-hosted", "/search?q=", "", True),
    Engine("whoogle", "Whoogle (your instance)", "Self-hosted", "/search?q=", "", True),
]
_BY_KEY = {e.key: e for e in ENGINES}


def get(key):
    """The engine with this key (Brave Search if the key is unknown)."""
    return _BY_KEY.get(key) or _BY_KEY[DEFAULT_KEY]


def _instance(text):
    """Normalise the address of a self-hosted instance, or None if it is not usable."""
    t = (text or "").strip().rstrip("/")
    if not t:
        return None
    if "://" not in t:
        t = "http://" + t
    p = urlsplit(t)
    if p.scheme not in ("http", "https") or not p.hostname:
        return None
    return t


def resolve(engine, instance_text=""):
    """-> (search prefix, home page), or None when a self-hosted engine has no usable address yet."""
    if not engine.self_hosted:
        return engine.search, engine.home
    base = _instance(instance_text)
    return (base + engine.search, base) if base else None


def custom(template):
    """'https://example.com/search?q=%s' -> (prefix, suffix); None if it is not a usable template."""
    t = (template or "").strip()
    if t.count("%s") != 1:
        return None
    p = urlsplit(t.replace("%s", "x"))
    if p.scheme not in ("http", "https") or not p.hostname:
        return None
    prefix, suffix = t.split("%s")
    return prefix, suffix
