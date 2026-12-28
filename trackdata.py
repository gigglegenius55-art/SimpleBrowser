"""Tracker data for Simple Browser - no Qt in this file (so it can be tested anywhere).

* registrable()   which 'site' a host belongs to (example.co.uk, not www.example.co.uk)
* parse_list()    reads hosts files, Adblock-style '||domain^' lines and plain domain lists
* TrackerList     the categories (ads / analytics / social / your lists) and the matching
* ListStore       your own lists on disk (files you drop in, lists downloaded from a web address, single domains)
* fetch_text()    downloads a list - and refuses to do it in a way that could bypass your proxy
* ConnectionMonitor  which third parties each page talked to, and who tracks you across sites
"""
import functools
import hashlib
import json
import os
import re
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

TWO_LEVEL = {"co.uk", "org.uk", "ac.uk", "gov.uk", "me.uk", "com.au", "net.au", "org.au", "edu.au", "co.nz", "co.jp",
             "ne.jp", "or.jp", "co.in", "net.in", "org.in", "com.br", "com.cn", "com.mx", "co.za", "com.tr", "com.sg",
             "com.hk", "co.kr", "com.ar", "co.id", "com.my", "com.ph", "com.vn", "com.tw", "co.il", "com.pk", "com.ng"}


_IPV4_RE = re.compile(r"\d+(\.\d+){3}")


@functools.lru_cache(maxsize=4096)
def registrable(host):
    """'cdn.tracker.example.co.uk' -> 'example.co.uk'. IP addresses and single-word hosts come back unchanged."""
    h = (host or "").lower().strip().strip(".").strip("[]")
    if not h or ":" in h or (h[0].isdigit() and _IPV4_RE.fullmatch(h)):
        return h
    parts = h.split(".")
    if len(parts) <= 2:
        return h
    if ".".join(parts[-2:]) in TWO_LEVEL:
        return ".".join(parts[-3:])
    return ".".join(parts[-2:])


def is_third_party(page_host, request_host):
    if not page_host:
        return False
    if page_host == request_host:
        return False
    return registrable(page_host) != registrable(request_host)


# ------------------------------------------------------------------ built-in categories
ADS = {
    "doubleclick.net", "googlesyndication.com", "googleadservices.com",
    "google-analytics.com", "googletagservices.com", "adservice.google.com",
    "2mdn.net", "adnxs.com", "taboola.com", "outbrain.com", "criteo.com",
    "criteo.net", "scorecardresearch.com", "quantserve.com", "hotjar.com",
    "amazon-adsystem.com", "adsrvr.org", "rubiconproject.com", "pubmatic.com",
    "openx.net", "moatads.com", "advertising.com", "yieldmo.com",
    "casalemedia.com", "smartadserver.com", "adform.net", "bidswitch.net",
    "media.net", "popads.net", "propellerads.com", "exoclick.com",
}
ANALYTICS = {
    "googletagmanager.com", "analytics.google.com", "stats.g.doubleclick.net", "segment.io", "segment.com",
    "mixpanel.com", "amplitude.com", "heapanalytics.com", "fullstory.com", "mouseflow.com", "crazyegg.com",
    "chartbeat.com", "chartbeat.net", "nr-data.net", "clarity.ms", "statcounter.com", "optimizely.com",
    "hotjar.io", "luckyorange.com", "inspectlet.com", "omtrdc.net", "demdex.net", "bluekai.com", "krxd.net",
}
SOCIAL = {
    "connect.facebook.net", "facebook.net", "platform.twitter.com", "ads-twitter.com", "analytics.twitter.com",
    "platform.linkedin.com", "px.ads.linkedin.com", "snap.licdn.com", "ct.pinterest.com", "analytics.tiktok.com",
    "sc-static.net", "tr.snapchat.com", "addthis.com", "sharethis.com", "disqus.com",
}
CATEGORY_LABELS = {"ads": "Advertising", "analytics": "Analytics", "social": "Social media",
                   "custom": "Your lists", "unknown": "Other third party"}
CATEGORY_TIPS = {
    "ads": "Ad networks and ad-tech (this is the original 'Block ads and trackers' list).",
    "analytics": "Services that measure and profile visitors.",
    "social": "Social-media widgets and pixels. Blocking these can break 'Log in with ...' buttons and embedded posts.",
    "custom": "Domains from lists you added or typed in.",
}
DEFAULT_ON = {"ads": True, "analytics": True, "social": False, "custom": True}
CATS = ["ads", "analytics", "social", "custom"]


class TrackerList:
    """Decides whether a host is a tracker. Data is replaced as a whole (never edited in place), because the
    request interceptor reads it on the network thread while the UI changes it."""

    def __init__(self):
        self.sets = {"ads": set(ADS), "analytics": set(ANALYTICS), "social": set(SOCIAL), "custom": set()}
        self.on = dict(DEFAULT_ON)

    def set_custom(self, domains):
        self.sets = dict(self.sets, custom=set(domains))

    def set_enabled(self, on):
        self.on = dict(DEFAULT_ON, **{k: bool(v) for k, v in on.items() if k in DEFAULT_ON})

    def _walk(self, host, only_enabled):
        parts = (host or "").lower().strip(".").split(".")
        sets, on = self.sets, self.on
        for i in range(max(len(parts) - 1, 1)):
            s = ".".join(parts[i:])
            for cat in CATS:
                if s in sets[cat] and (on[cat] or not only_enabled):
                    return cat
        return None

    def match(self, host):
        """The category that BLOCKS this host right now, or None."""
        return self._walk(host, True)

    def classify(self, host):
        """The category this host belongs to, whether or not that category is switched on (for display)."""
        return self._walk(host, False)

    def counts(self):
        return {c: len(self.sets[c]) for c in CATS}


# ------------------------------------------------------------------------------ parsing
_NOT_HOSTS = {"localhost", "localhost.localdomain", "local", "broadcasthost", "ip6-localhost", "ip6-loopback",
              "ip6-localnet", "ip6-mcastprefix", "ip6-allnodes", "ip6-allrouters", "ip6-allhosts", "0.0.0.0"}
_DOMAIN = re.compile(r"(?=.{4,253}$)([a-z0-9_-]{1,63}\.)+[a-z0-9-]{2,63}")
_HOSTS_IPS = {"0.0.0.0", "127.0.0.1", "::1", "::", "255.255.255.255"}
MAX_DOMAINS = 400000


def _valid(d):
    return bool(_DOMAIN.fullmatch(d)) and not re.fullmatch(r"[\d.]+", d) and d not in _NOT_HOSTS


def parse_list(text):
    """Domains from a hosts file ('0.0.0.0 ads.example.com'), Adblock rules ('||ads.example.com^') or plain lines.
    Rules that need more than a domain (paths, options other than third-party, wildcards) are skipped."""
    out = set()
    for line in (text or "").splitlines():
        line = line.strip().lower()
        if not line or line[0] in "!#[;":
            continue
        if line.startswith("||"):
            m = re.fullmatch(r"\|\|([a-z0-9._-]+)\^(\$(third-party|3p|all|document))?", line)
            if m and _valid(m.group(1)):
                out.add(m.group(1))
            continue
        if line.startswith(("@@", "##", "#@#")) or "$" in line or "/" in line or "*" in line:
            continue
        parts = line.split("#")[0].split()
        if not parts:
            continue
        cands = parts[1:] if parts[0] in _HOSTS_IPS else (parts[:1] if len(parts) == 1 else [])
        for c in cands:
            c = c.strip(".")
            if _valid(c):
                out.add(c)
        if len(out) >= MAX_DOMAINS:
            break
    return out


def normalize_domain(text):
    """What the user typed ('https://Ads.Example.com/path') -> 'ads.example.com', or None."""
    t = (text or "").strip().lower()
    if "://" in t:
        t = urllib.parse.urlsplit(t).hostname or ""
    t = t.split("/")[0].strip(".")
    if t.startswith("www."):
        t = t[4:]
    return t if _valid(t) else None


# ------------------------------------------------------------------------------- storage
class ListStore:
    """Your lists on disk: every *.txt / *.hosts / *.list file in the folder is read (drop files in there),
    lists downloaded from a web address are kept as url_<id>.txt, and single domains live in my_domains.txt."""
    EXT = (".txt", ".hosts", ".list")

    def __init__(self, folder):
        self.dir = folder
        os.makedirs(folder, exist_ok=True)
        self.src_file = os.path.join(folder, "sources.json")
        self.mine = os.path.join(folder, "my_domains.txt")

    @staticmethod
    def _read(path):
        with open(path, encoding="utf-8", errors="replace") as f:
            return f.read(32 * 1024 * 1024)

    def sources(self):
        try:
            return json.loads(self._read(self.src_file))
        except Exception:
            return []

    def _save_sources(self, s):
        with open(self.src_file, "w", encoding="utf-8") as f:
            json.dump(s, f, indent=1)

    def load_all(self):
        """-> (set of all domains, [(file name, domain count)])"""
        allset, info = set(), []
        for n in sorted(os.listdir(self.dir)):
            if n.lower().endswith(self.EXT) and not n.startswith("_"):
                try:
                    d = parse_list(self._read(os.path.join(self.dir, n)))
                except OSError:
                    continue
                allset |= d
                info.append((n, len(d)))
        return allset, info

    def my_domains(self):
        try:
            return sorted(parse_list(self._read(self.mine)))
        except OSError:
            return []

    def add_domain(self, text):
        d = normalize_domain(text)
        if not d:
            return None
        cur = set(self.my_domains())
        cur.add(d)
        with open(self.mine, "w", encoding="utf-8") as f:
            f.write("# domains you blocked by hand\n" + "\n".join(sorted(cur)) + "\n")
        return d

    def remove_domain(self, d):
        cur = set(self.my_domains())
        cur.discard(d)
        with open(self.mine, "w", encoding="utf-8") as f:
            f.write("# domains you blocked by hand\n" + "\n".join(sorted(cur)) + "\n")

    def add_source(self, url, name=""):
        url = (url or "").strip()
        if urllib.parse.urlsplit(url).scheme not in ("http", "https"):
            raise ValueError("A list address must start with http:// or https://")
        s = [x for x in self.sources() if x["url"] != url]
        s.append({"url": url, "name": name or urllib.parse.urlsplit(url).hostname or url,
                  "file": "url_" + hashlib.md5(url.encode()).hexdigest()[:10] + ".txt", "updated": 0, "count": 0})
        self._save_sources(s)

    def remove_source(self, url):
        s = self.sources()
        for x in s:
            if x["url"] == url:
                try:
                    os.remove(os.path.join(self.dir, x["file"]))
                except OSError:
                    pass
        self._save_sources([x for x in s if x["url"] != url])

    def update_source(self, url, mode="direct", proxy_url=None, timeout=20):
        """Download one list. Returns the number of domains. Raises on any problem (nothing is changed then)."""
        s = self.sources()
        x = next((y for y in s if y["url"] == url), None)
        if x is None:
            raise KeyError(url)
        text = fetch_text(url, mode, proxy_url, timeout)
        doms = parse_list(text)
        if not doms:
            raise ValueError("no domains found in that list")
        tmp = os.path.join(self.dir, x["file"] + ".tmp")
        with open(tmp, "w", encoding="utf-8") as f:
            f.write("\n".join(sorted(doms)) + "\n")
        os.replace(tmp, os.path.join(self.dir, x["file"]))
        x["updated"], x["count"] = time.time(), len(doms)
        self._save_sources(s)
        return len(doms)


def make_opener(mode="direct", proxy_url=None):
    """A urllib opener that travels the way update_mode() allows. 'blocked' never gets here."""
    if mode == "blocked":
        raise PermissionError("not allowed while a SOCKS5 / HTTPS proxy is set - it would bypass your proxy")
    if mode == "url":
        handler = urllib.request.ProxyHandler({"http": proxy_url, "https": proxy_url})
    elif mode == "system":
        handler = urllib.request.ProxyHandler()
    else:
        handler = urllib.request.ProxyHandler({})
    return urllib.request.build_opener(handler)


def fetch_text(url, mode="direct", proxy_url=None, timeout=20, max_bytes=16 * 1024 * 1024):
    """mode: 'direct' | 'url' (HTTP proxy at proxy_url) | 'system' (Windows settings). Never 'blocked'."""
    if urllib.parse.urlsplit(url).scheme not in ("http", "https"):
        raise ValueError("only http:// and https:// addresses")
    if mode == "blocked":
        raise PermissionError("not allowed while a SOCKS5 / HTTPS proxy is set - it would bypass your proxy")
    opener = make_opener(mode, proxy_url)
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"})
    with opener.open(req, timeout=timeout) as r:
        data = r.read(max_bytes + 1)
    if len(data) > max_bytes:
        raise ValueError("list is too big")
    return data.decode("utf-8", errors="replace")


def update_mode(proxy):
    """How list downloads must travel, given the browser's proxy settings (a ProxyConfig). A SOCKS5 / HTTPS proxy
    cannot be used by urllib - so downloads are refused, never silently sent around the proxy."""
    if proxy is None or proxy.mode == "off":
        return "direct", None
    if proxy.mode == "system" or not proxy.active:
        return "system", None
    if proxy.scheme == "http":
        return "url", f"http://{proxy.host}:{proxy.port}"
    return "blocked", None


# ---------------------------------------------------------------------------------- monitor
class ConnectionMonitor:
    """page site -> third-party site -> counters. Written from the network thread, read from the UI (lock)."""
    MAX_PAGES, MAX_THIRD = 150, 400

    def __init__(self):
        self.lock = threading.Lock()
        self.data = {}

    def record(self, page_host, req_host, category, blocked):
        if not page_host or not is_third_party(page_host, req_host):
            return
        page, tp = registrable(page_host), registrable(req_host)
        with self.lock:
            site = self.data.get(page)
            if site is None:
                if len(self.data) >= self.MAX_PAGES:
                    self.data.pop(next(iter(self.data)))
                site = self.data[page] = {}
            e = site.get(tp)
            if e is None:
                if len(site) >= self.MAX_THIRD:
                    return
                e = site[tp] = {"hosts": set(), "n": 0, "blocked": 0, "cat": category}
            e["n"] += 1
            e["blocked"] += 1 if blocked else 0
            e["hosts"].add((req_host or "").lower())
            if category and not e["cat"]:
                e["cat"] = category

    def for_page(self, page_host):
        with self.lock:
            return {k: dict(v, hosts=set(v["hosts"])) for k, v in self.data.get(registrable(page_host), {}).items()}

    def across_sites(self, only_known=False):
        """third party -> (set of pages it appeared on, category). Sorted by how many sites it saw you on."""
        seen = {}
        with self.lock:
            for page, tps in self.data.items():
                for tp, e in tps.items():
                    s = seen.setdefault(tp, [set(), e["cat"]])
                    s[0].add(page)
                    s[1] = s[1] or e["cat"]
        out = [(tp, v[0], v[1]) for tp, v in seen.items() if (v[1] or not only_known)]
        return sorted(out, key=lambda x: (-len(x[1]), x[0]))

    def clear(self):
        with self.lock:
            self.data.clear()
