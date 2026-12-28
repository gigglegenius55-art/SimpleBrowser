"""Privacy and security settings logic for Simple Browser - no Qt in this file, so it is testable anywhere.

  deamp_url()      turns an AMP viewer / AMP cache address into the publisher's real page
  debounce_url()   skips 'click tracker' redirect pages (l.facebook.com/l.php?u=..., google.com/url?q=...) and goes straight to the target
  prune_history()  local history retention (keep 1 week ... 1 year, or forever)
  range_cutoff()   the time ranges of 'Delete browsing data'
  webrtc_flag()    the WebRTC IP handling policy choices
  security_reason()  'dangerous site' lists + look-alike (IDN / punycode) address warning, and the warning page
"""
import html
import json
import re
import unicodedata
from urllib.parse import parse_qsl, quote, unquote, urlsplit

import trackdata

# ------------------------------------------------------------------------------------------- AMP
AMP_JS = """(function () {
  try {
    var h = document.documentElement;
    if (!(h.hasAttribute('amp') || h.hasAttribute('\\u26a1'))) return null;
    var l = document.querySelector('link[rel~="canonical"]');
    if (!l) return null;
    var u = new URL(l.href, location.href);
    if ((u.protocol !== 'https:' && u.protocol !== 'http:') || u.href === location.href) return null;
    return u.href;
  } catch (e) { return null; }
})()"""


def _clean_target(url):
    """A usable http(s) address with a real-looking host, or None."""
    try:
        p = urlsplit(url)
    except ValueError:
        return None
    host = (p.hostname or "")
    if p.scheme not in ("http", "https") or "." not in host or any(c in url for c in " \t\r\n\x00<>\"'"):
        return None
    return url


def deamp_url(url):
    """https://www.google.com/amp/s/example.com/a?x=1  ->  https://example.com/a?x=1   (also the *.cdn.ampproject.org cache)."""
    try:
        p = urlsplit(url)
    except ValueError:
        return None
    host, path = (p.hostname or "").lower(), p.path
    rest, scheme = None, "http"
    if re.fullmatch(r"(www\.)?google\.[a-z.]{2,6}", host) and path.startswith("/amp/"):
        rest = path[len("/amp/"):]
        if rest.startswith("s/"):
            rest, scheme = rest[2:], "https"
    elif host.endswith(".cdn.ampproject.org"):
        m = re.match(r"^/(?:c|v|i|wp)/(s/)?(.+)$", path)
        if m:
            rest, scheme = m.group(2), ("https" if m.group(1) else "http")
    if not rest:
        return None
    return _clean_target(f"{scheme}://{rest}" + (f"?{p.query}" if p.query else ""))


def valid_canonical(current, canonical):
    """A page that says 'I am AMP, the real page is X': only follow X when it is on the SAME site (otherwise anyone could
    use this to send you somewhere else)."""
    try:
        a, b = urlsplit(current), urlsplit(canonical)
    except ValueError:
        return False
    return bool(_clean_target(canonical)) and trackdata.registrable(a.hostname or "") == trackdata.registrable(b.hostname or "") \
        and canonical != current


# --------------------------------------------------------------------------- redirect (click tracker) pages
# (host regex, path prefix, parameters that hold the real address)
DEBOUNCE = [
    (r"(www\.)?google\.[a-z.]{2,6}", "/url", ("url", "q")),
    (r"l\.facebook\.com|lm\.facebook\.com|l\.messenger\.com", "/l.php", ("u",)),
    (r"l\.instagram\.com", "/", ("u",)),
    (r"(www\.|m\.)?youtube\.com", "/redirect", ("q",)),
    (r"out\.reddit\.com", "/", ("url",)),
    (r"slack-redir\.net", "/link", ("url",)),
    (r"steamcommunity\.com", "/linkfilter/", ("u", "url")),
    (r"exit\.sc", "/", ("url",)),
    (r"disq\.us", "/url", ("url",)),
    (r"(www\.)?linkedin\.com", "/safety/go", ("url",)),
    (r"(www\.)?vk\.com", "/away.php", ("to",)),
    (r"(www\.)?duckduckgo\.com", "/l/", ("uddg",)),
    (r"t\.umblr\.com", "/redirect", ("z",)),
]


def parse_user_rules(text):
    """Your own rules: [{"host": "go.example.com", "path": "/out", "params": ["target"]}, ...]  -> rule tuples."""
    try:
        data = json.loads(text or "[]")
    except ValueError:
        return []
    out = []
    for r in data if isinstance(data, list) else []:
        if isinstance(r, dict) and isinstance(r.get("host"), str) and isinstance(r.get("params"), list) and r["params"]:
            out.append((re.escape(r["host"].lower()), str(r.get("path", "/")) or "/", tuple(str(x) for x in r["params"])))
    return out


def debounce_url(url, extra=()):
    """One step: the target address if this is a known click-tracker redirect page, else None."""
    try:
        p = urlsplit(url)
    except ValueError:
        return None
    host = (p.hostname or "").lower()
    for host_re, prefix, params in list(DEBOUNCE) + list(extra):
        if re.fullmatch(host_re, host) and p.path.startswith(prefix):
            q = dict(parse_qsl(p.query, keep_blank_values=False))
            for name in params:
                val = q.get(name)
                if not val:
                    continue
                target = _clean_target(unquote(val) if val.startswith(("http%3A", "https%3A")) else val)
                if target and (urlsplit(target).hostname or "").lower() != host:
                    return target
    return None


def debounce_chain(url, extra=(), limit=3):
    """Follow up to `limit` redirect pages in a row ('click.example -> l.facebook.com -> target')."""
    last = None
    for _ in range(limit):
        nxt = debounce_url(url, extra)
        if not nxt:
            break
        url, last = nxt, nxt
    return last


# ------------------------------------------------------------------------------ history retention
RETENTION = [("Forever", 0), ("1 week", 7), ("1 month", 30), ("3 months", 90), ("6 months", 180), ("1 year", 365)]


def prune_history(entries, now, days):
    """-> (entries to keep, how many were removed). days = 0 keeps everything."""
    if not days or days <= 0:
        return entries, 0
    cutoff = now - days * 86400
    kept = [e for e in entries if not isinstance(e, dict) or e.get("ts", now) >= cutoff]
    return kept, len(entries) - len(kept)


# ----------------------------------------------------------------------------- delete browsing data
RANGES = [("hour", "Last hour", 3600), ("day", "Last 24 hours", 86400), ("week", "Last 7 days", 7 * 86400),
          ("month", "Last 4 weeks", 28 * 86400), ("all", "All time", 0)]


def range_cutoff(key, now):
    """Delete things newer than this moment; 0 = everything."""
    for k, _label, secs in RANGES:
        if k == key:
            return 0 if not secs else now - secs
    return 0


def drop_since(entries, cutoff):
    """History-style list: remove entries newer than `cutoff` (0 = all). -> (kept, removed count)."""
    if not cutoff:
        return [], len(entries)
    kept = [e for e in entries if not isinstance(e, dict) or e.get("ts", 0) < cutoff]
    return kept, len(entries) - len(kept)


SITE_DATA_DIRS = ("Local Storage", "IndexedDB", "Session Storage", "Service Worker", "File System", "databases", "blob_storage")


def site_data_targets(storage_path):
    """Which folders of the engine's storage hold website data. Only ever inside a 'QtWebEngine' profile folder."""
    norm = (storage_path or "").replace("\\", "/")
    if "QtWebEngine" not in norm.split("/") or len(norm.split("/")) < 3:
        return []
    return [f"{norm.rstrip('/')}/{d}" for d in SITE_DATA_DIRS]


# --------------------------------------------------------------------------------------- WebRTC
WEBRTC_POLICIES = [("default", "Default"),
                   ("default_public_and_private_interfaces", "Default public and private interfaces"),
                   ("default_public_interface_only", "Default public interface only"),
                   ("disable_non_proxied_udp", "Disable non-proxied UDP")]


def webrtc_flag(policy):
    return [f"--force-webrtc-ip-handling-policy={policy}"] if policy in dict(WEBRTC_POLICIES) and policy != "default" else []


# ------------------------------------------------------------------------------------- security
SECURITY_HOST = "security.sb.invalid"
SUGGESTED_LISTS = [("URLhaus malware hosts (abuse.ch)", "https://urlhaus.abuse.ch/downloads/hostfile/"),
                   ("Phishing Army (phishing sites)", "https://phishing.army/download/phishing_army_blocklist.txt")]
_CONFUSABLE = set("аеорсухіѕјԁԛԝӏοναρτυχ")            # Cyrillic / Greek letters that look like Latin ones


def _script(ch):
    try:
        return unicodedata.name(ch).split(" ")[0]
    except ValueError:
        return "?"


def idn_warning(host):
    """Explain why an address might imitate another site, or None. Only for internationalised (xn--) host names."""
    host = (host or "").lower()
    if "xn--" not in host:
        return None
    try:
        decoded = host.encode("ascii").decode("idna")
    except (UnicodeError, ValueError):
        return "this address is written in a way that cannot be decoded - it may be trying to hide its real name"
    for label in decoded.split("."):
        letters = [c for c in label if c.isalpha()]
        scripts = {_script(c) for c in letters}
        if "LATIN" in scripts and len(scripts) > 1:
            return f"the name '{decoded}' mixes different alphabets - a common trick to imitate a well-known site"
        if letters and "LATIN" not in scripts and all(c in _CONFUSABLE for c in letters):
            return f"the name '{decoded}' is written with letters that look just like Latin letters - it may imitate another site"
    return None


def match_domain(host, domains):
    """Is this host (or a parent domain) in the set?"""
    parts = (host or "").lower().strip(".").split(".")
    for i in range(max(len(parts) - 1, 1)):
        if ".".join(parts[i:]) in domains:
            return ".".join(parts[i:])
    return None


def security_reason(host, bad_domains, warn_idn=True):
    """-> ('list', text) | ('lookalike', text) | None"""
    hit = match_domain(host, bad_domains)
    if hit:
        return "list", f"{hit} is on a list of malware / phishing sites you use."
    if warn_idn:
        w = idn_warning(host)
        if w:
            return "lookalike", w[0].upper() + w[1:] + "."
    return None


def interstitial_html(url, kind, detail, token):
    """The warning page. 'Proceed' goes through the browser's own address (checked with the token)."""
    shown = html.escape(url[:200])
    proceed = f"https://{SECURITY_HOST}/proceed?t={quote(token)}&u={quote(url, safe='')}"
    title = "Deceptive-looking address" if kind == "lookalike" else "Dangerous site warning"
    return f"""<!doctype html><meta charset="utf-8"><title>{html.escape(title)}</title>
<style>
 body{{font:16px system-ui,Segoe UI,sans-serif;background:#7a1020;color:#fff;margin:0;display:flex;min-height:100vh;align-items:center;justify-content:center}}
 .box{{max-width:640px;padding:28px}} h1{{font-size:28px;margin:0 0 12px}} p{{line-height:1.5}}
 .url{{background:#0004;padding:8px 10px;border-radius:6px;word-break:break-all;font-family:Consolas,monospace;font-size:14px}}
 a.btn{{display:inline-block;margin:14px 10px 0 0;padding:10px 18px;border-radius:6px;background:#fff;color:#7a1020;font-weight:600;text-decoration:none}}
 a.dim{{background:transparent;color:#ffd7dc;border:1px solid #ffd7dc88;font-weight:400}}
</style><div class="box"><h1>{html.escape(title)}</h1>
<p>Simple Browser stopped this page before it loaded:</p><p class="url">{shown}</p><p>{html.escape(detail)}</p>
<a class="btn" href="javascript:history.length>1?history.back():location.replace('about:blank')">Back to safety</a>
<a class="btn dim" href="{html.escape(proceed)}">I understand the risk - continue anyway</a></div>"""


def parse_proceed(url, token):
    """The address carried by a valid 'continue anyway' link, or None (wrong token / not our link)."""
    try:
        p = urlsplit(url)
        if p.hostname != SECURITY_HOST or p.path != "/proceed":
            return None
        q = dict(parse_qsl(p.query))
    except ValueError:
        return None
    return _clean_target(q.get("u", "")) if q.get("t") == token and token else None
