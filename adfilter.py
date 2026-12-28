"""
adfilter - filter engine for Simple Browser.
Uses Rust engine (adfilter_rs) when compiled, falls back to pure Python silently.
To build Rust engine: cd rust_adfilter && build.bat
"""
import re, sys
import trackdata
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

try:
    import adfilter_rs as _rs
    _RUST = True
except ImportError:
    _rs = None
    _RUST = False

TYPES = {"script","image","stylesheet","subdocument","xmlhttprequest","media",
         "font","object","ping","websocket","other","document","popup"}
TYPE_ALIAS = {"css":"stylesheet","frame":"subdocument","xhr":"xmlhttprequest",
              "doc":"document","beacon":"ping","object-subrequest":"object"}
KNOWN_OPTIONS = TYPES | set(TYPE_ALIAS) | {
    "third-party","3p","1p","first-party","important","match-case","domain","all",
    "badfilter","elemhide","generichide","specifichide","removeparam","queryprune"}
UNSUPPORTED = {"redirect","redirect-rule","csp","rewrite","replace","empty","mp4",
               "inline-script","inline-font","permissions","header","cname",
               "denyallow","method","to","from","referrerpolicy","network"}
NOT_SUP_COS = re.compile(
    r":(has-text|-abp-[\w-]+|contains|xpath|matches-css(?:-before|-after)?|"
    r"matches-attr|matches-path|min-text-length|upward|nth-ancestor|remove|"
    r"style|watch-attr)\(")
AGGRESSIVE_HOST = AGG = re.compile(
    r"(^|[.-])(ads?|adserv\w*|adsystem|adtech|adnetwork|banners?|popads?|"
    r"popunder|popcash|propeller\w*|clickadu|exoclick|juicyads|trafficjunky|"
    r"doubleclick|adnxs|adform|admaven)([.-]|\d|$)")
RTYPE_NAMES = {
    "ResourceTypeMainFrame":"document","ResourceTypeSubFrame":"subdocument",
    "ResourceTypeStylesheet":"stylesheet","ResourceTypeScript":"script",
    "ResourceTypeImage":"image","ResourceTypeFontResource":"font",
    "ResourceTypeSubResource":"other","ResourceTypeObject":"object",
    "ResourceTypeMedia":"media","ResourceTypeWorker":"other",
    "ResourceTypeSharedWorker":"other","ResourceTypePrefetch":"other",
    "ResourceTypeFavicon":"image","ResourceTypeXhr":"xmlhttprequest",
    "ResourceTypePing":"ping","ResourceTypeServiceWorker":"other",
    "ResourceTypeCspReport":"ping","ResourceTypePluginResource":"object",
    "ResourceTypeUnknown":"other"}
RTYPE = RTYPE_NAMES
_TOK = re.compile(r"[a-z0-9]{3,}")

def is_third_party(page_host, host):
    if _RUST: return _rs.is_third_party(page_host or "", host or "")
    return bool(page_host) and trackdata.registrable(page_host) != trackdata.registrable(host or "")

class _RustEngine:
    def __init__(self): self._e = _rs.Engine()
    def add_text(self, t): self._e.add_text(t or "")
    def finish(self): self._e.finish(); return self
    @property
    def counts(self): return self._e.counts
    def page_allowlisted(self, h): return self._e.page_allowlisted(h or "")
    def check(self, url, ph, rt, tp): return self._e.check(url or "", ph or "", rt or "other", bool(tp))
    def removeparam(self, url, ph, rt, tp): return self._e.removeparam(url or "", ph or "", rt or "other", bool(tp))
    def cosmetic_css(self, h, generic=True): return self._e.cosmetic_css(h or "", bool(generic))
    def check_batch(self, reqs): return self._e.check_batch(list(reqs))

def _split_opts(body):
    i = body.rfind("$")
    if i < 0: return body, ""
    first = body[i+1:].split(",")[0].split("=")[0].lstrip("~").lower()
    if first in KNOWN_OPTIONS or first in UNSUPPORTED: return body[:i], body[i+1:]
    return body, ""

def _to_rx(pat, mc=False):
    flags = 0 if mc else re.I
    if len(pat)>2 and pat[0]=="/" and pat[-1]=="/":
        try: return re.compile(pat[1:-1], flags)
        except: return None
    pre,p = "",pat
    if p.startswith("||"): pre,p = r"^[a-z][a-z0-9+.\-]*://(?:[^/?#]*\.)?",p[2:]
    elif p.startswith("|"): pre,p = "^",p[1:]
    suf = ""
    if p.endswith("|"): suf,p = "$",p[:-1]
    out = []
    for c in p:
        out.append(".*" if c=="*" else r"(?:[^\w\-.%]|$)" if c=="^" else re.escape(c))
    try: return re.compile(pre+"".join(out)+suf, flags)
    except: return None

def _hkey(pat):
    m = re.match(r"\|\|([a-z0-9][a-z0-9.\-]*[a-z0-9])(?:[\^/:?|]|$)", pat.lower())
    return m.group(1) if m else None

_PURE_HOST_RE = re.compile(r"^\|\|([a-z0-9][a-z0-9.\-]*[a-z0-9])\^$", re.I)


def _tokens(pat):
    """Return all safe anchor tokens (not adjacent to '*') in a lowercased pattern."""
    p = pat.lower()
    anc = p.startswith("|")
    p = p.lstrip("|")
    out = []
    for m in _TOK.finditer(p):
        a, b = m.start(), m.end()
        l = (a > 0 and p[a - 1] != "*") or (a == 0 and anc)
        r = (b < len(p) and p[b] != "*") or b == len(p)
        if l and r:
            tok = m.group()
            if tok not in ("http", "https", "www"):
                out.append(tok)
    return out


def _tok(pat):
    toks = _tokens(pat)
    return max(toks, key=len) if toks else None


class _Rule:
    __slots__ = ("pat", "rx", "types", "ntypes", "third", "inc", "exc", "imp", "exc_flag", "mc", "rp", "key",
                 "_built", "host_only", "lit")

    def __init__(self):
        self.pat = self.rx = self.types = self.third = self.rp = self.lit = None
        self.ntypes = set()
        self.inc = self.exc = ()
        self.imp = self.exc_flag = self.mc = self._built = self.host_only = False
        self.key = ""

    def matches(self, url, ph_low, rt, tp):
        if self.types is not None:
            if rt not in self.types:
                return False
        elif rt in ("document", "popup") and not self.exc_flag and self.rp is None:
            return False
        if self.ntypes and rt in self.ntypes:
            return False
        if self.third is not None and self.third != tp:
            return False
        if self.exc and any(ph_low == d or ph_low.endswith("." + d) for d in self.exc):
            return False
        if self.inc and not any(ph_low == d or ph_low.endswith("." + d) for d in self.inc):
            return False
        if self.host_only:
            return True
        if self.lit is not None:
            return self.lit in url
        if not self._built:
            self.rx = _to_rx(self.pat, self.mc)
            self._built = True
        return bool(self.rx and self.rx.search(url))


def _parse(line):
    ef = line.startswith("@@")
    body = line[2:] if ef else line
    pat, opts = _split_opts(body)
    r = _Rule()
    r.exc_flag, r.pat = ef, pat
    types = set()
    bad = False
    if opts:
        for o in opts.split(","):
            o = o.strip()
            if not o:
                continue
            neg = o.startswith("~")
            raw = o.lstrip("~")
            val = None
            if "=" in raw:
                raw, val = raw.split("=", 1)
            name = TYPE_ALIAS.get(raw.lower(), raw.lower())
            if name in UNSUPPORTED:
                return None
            if name not in KNOWN_OPTIONS and name not in TYPES:
                return None
            if name in ("third-party", "3p"):
                r.third = not neg
            elif name in ("1p", "first-party"):
                r.third = False
            elif name == "important":
                r.imp = True
            elif name == "match-case":
                r.mc = True
            elif name == "badfilter":
                bad = True
            elif name == "domain":
                inc, exc = [], []
                for d in (val or "").lower().split("|"):
                    (exc if d.startswith("~") else inc).append(d.lstrip("~"))
                r.inc = tuple(x for x in inc if x)
                r.exc = tuple(x for x in exc if x)
            elif name == "all":
                types |= TYPES
            elif name in ("removeparam", "queryprune"):
                if not val:
                    return None
                r.rp = val
            elif name in ("elemhide", "generichide", "specifichide"):
                types.add("elemhide")
            elif name in TYPES:
                (r.ntypes if neg else types).add(name)
        r.key = pat + "$" + ",".join(sorted(o.strip() for o in opts.split(",") if o.strip() and "badfilter" not in o.lower()))
    else:
        r.key = pat + "$"
    r.types = types or None
    if bad:
        r.key = "BAD:" + r.key
    elif _PURE_HOST_RE.match(pat):
        if not r.mc:
            r.host_only = True
    elif not (len(pat) > 2 and pat[0] == "/" and pat[-1] == "/") and "*" not in pat and "^" not in pat and "|" not in pat:
        r.lit = pat if r.mc else pat.lower()
    return r


def _looks_like_domain_list(lines):
    sample = [l.strip() for l in lines if l.strip() and l.strip()[0] not in "!#["][:60]
    if len(sample) < 3:
        return False
    h = sum(1 for l in sample if re.match(r"^(0\.0\.0\.0|127\.0\.0\.1|::1)\s+\S+", l) or re.fullmatch(r"[a-z0-9][a-z0-9.\-]*\.[a-z]{2,}", l.lower()))
    return h / len(sample) >= 0.6


def _extract_host(url):
    """Fast host extractor for http(s)/ws(s) URLs; falls back to urlsplit."""
    i = url.find("://")
    if i >= 0:
        s = i + 3
        e = len(url)
        for ch in ("/", "?", "#"):
            j = url.find(ch, s)
            if 0 <= j < e:
                e = j
        auth = url[s:e]
        at = auth.rfind("@")
        if at >= 0:
            auth = auth[at + 1:]
        if auth.startswith("["):
            end = auth.find("]")
            if end >= 0:
                return auth[1:end].lower()
        colon = auth.rfind(":")
        if colon >= 0:
            auth = auth[:colon]
        return auth.lower()
    try:
        return (urlsplit(url).hostname or "").lower()
    except Exception:
        return ""


class Engine:
    def __init__(self):
        self.hi, self.ti, self.fb = {}, {}, []
        self.da, self.rp_rules = set(), []
        self.generic, self.generic_exc, self.domain_sel = [], [], {}
        self.domain_exc, self.neg_sel, self.hide_off = {}, {}, set()
        self.counts = {"network": 0, "exceptions": 0, "cosmetic": 0, "skipped": 0}
        self._css = {}
        self._bad = set()
        self._pend = []

    def add_text(self, text):
        lines = (text or "").splitlines()
        if _looks_like_domain_list(lines):
            for d in sorted(trackdata.parse_list(text)):
                r = _Rule()
                r.pat = "||" + d + "^"
                r.key = r.pat + "$"
                r.host_only = True
                self._pend.append(r)
            return
        for raw in lines:
            line = raw.strip()
            if not line or line[0] in "![":
                continue
            if "##" in line or "#@#" in line:
                self._cos(line)
            elif line.startswith("#"):
                continue
            else:
                r = _parse(line)
                if r:
                    self._pend.append(r)
                else:
                    self.counts["skipped"] += 1

    def finish(self):
        bad = self._bad
        for r in self._pend:
            if r.key.startswith("BAD:"):
                bad.add(r.key[4:])
        # Pass 1: handle special rules & host-anchored rules; collect token-indexed candidates
        tok_items = []
        tok_freq = {}
        for r in self._pend:
            if r.key.startswith("BAD:") or r.key in bad:
                continue
            if r.rp is not None:
                self.rp_rules.append(r)
                continue
            if r.types and "elemhide" in r.types:
                if r.exc_flag:
                    h = _hkey(r.pat)
                    if h:
                        self.hide_off.add(h)
                continue
            if r.exc_flag and r.types and "document" in r.types:
                h = _hkey(r.pat)
                if h:
                    self.da.add(h)
                continue
            self.counts["exceptions" if r.exc_flag else "network"] += 1
            h = _hkey(r.pat)
            if h:
                self.hi.setdefault(h, []).append(r)
                continue
            is_rx = len(r.pat) > 2 and r.pat[0] == "/" and r.pat[-1] == "/"
            if is_rx:
                self.fb.append(r)
                continue
            toks = _tokens(r.pat)
            if not toks:
                self.fb.append(r)
                continue
            uniq = set(toks)
            for t in uniq:
                tok_freq[t] = tok_freq.get(t, 0) + 1
            tok_items.append((r, uniq))
        # Pass 2: pick the LEAST frequent token per rule (dramatically shrinks hot buckets!)
        ti = self.ti
        for r, uniq in tok_items:
            best = min(uniq, key=lambda t: (tok_freq[t], -len(t)))
            ti.setdefault(best, []).append(r)
        self._pend = []
        self._css.clear()
        return self

    def _cos(self, line):
        m = re.match(r"^([^#]*)(##|#@#)(.+)$", line)
        if not m:
            self.counts["skipped"] += 1
            return
        doms, sep, sel = m.group(1), m.group(2), m.group(3).strip()
        if sel.startswith("+js(") or NOT_SUP_COS.search(sel) or "{" in sel or not sel:
            self.counts["skipped"] += 1
            return
        inc, exc = [], []
        for d in doms.split(","):
            d = d.strip().lower()
            if d:
                (exc if d.startswith("~") else inc).append(d.lstrip("~"))
        if sep == "#@#":
            if inc:
                for d in inc:
                    self.domain_exc.setdefault(d, set()).add(sel)
            else:
                self.generic_exc.append(sel)
            return
        self.counts["cosmetic"] += 1
        if inc:
            for d in inc:
                self.domain_sel.setdefault(d, []).append(sel)
        else:
            self.generic.append(sel)
            for d in exc:
                self.neg_sel.setdefault(d, set()).add(sel)

    def page_allowlisted(self, ph):
        da = self.da
        if not da:
            return False
        h = (ph or "").lower()
        p = h.split(".")
        for i in range(len(p)):
            if ".".join(p[i:]) in da:
                return True
        return False

    def _cands(self, ulow, host):
        out = []
        hi = self.hi
        if hi and host:
            idx = 0
            while True:
                l = hi.get(host[idx:])
                if l:
                    out.extend(l)
                dot = host.find(".", idx)
                if dot < 0:
                    break
                idx = dot + 1
        ti = self.ti
        if ti:
            seen = set()
            for t in _TOK.findall(ulow):
                if t in seen:
                    continue
                seen.add(t)
                l = ti.get(t)
                if l:
                    out.extend(l)
        if self.fb:
            out.extend(self.fb)
        return out

    def check(self, url, ph, rt, tp):
        ulow = url.lower()
        host = _extract_host(ulow)
        ph_low = (ph or "").lower()
        blk = exc = None
        for r in self._cands(ulow, host):
            if blk is not None and not r.exc_flag and not r.imp:
                continue
            if exc is not None and not r.imp:
                continue
            if r.matches(url if r.mc else ulow, ph_low, rt, tp):
                if r.exc_flag:
                    exc = r
                elif r.imp:
                    return "block", r
                else:
                    blk = r
        if exc:
            return "allow", exc
        if blk:
            return "block", blk
        return None, None

    def removeparam(self, url, ph, rt, tp):
        if not self.rp_rules: return None
        try: sp=urlsplit(url)
        except: return None
        if not sp.query: return None
        ulow=url.lower(); ph_low=(ph or "").lower(); pairs=parse_qsl(sp.query,keep_blank_values=True); changed=False
        for r in self.rp_rules:
            if r.exc_flag or not r.matches(url if r.mc else ulow,ph_low,rt,tp): continue
            spec=r.rp
            if spec.startswith("/") and spec.rstrip("i").endswith("/"):
                try: rx=re.compile(spec[1:spec.rfind("/")],re.I if spec.endswith("i") else 0)
                except: continue
                test=lambda k,v,rx=rx:bool(rx.search(f"{k}={v}"))
            else: test=lambda k,v,s=spec:k==s
            new=[(k,v) for k,v in pairs if not test(k,v)]
            if len(new)!=len(pairs): pairs,changed=new,True
        if not changed: return None
        return urlunsplit((sp.scheme,sp.netloc,sp.path,urlencode(pairs),sp.fragment))

    def cosmetic_css(self, host, generic=True):
        h=(host or "").lower(); key=(h,generic)
        if key in self._css: return self._css[key]
        p=h.split(".")
        sfx=[".".join(p[i:]) for i in range(len(p))]
        if any(s in self.da for s in sfx): self._css[key]=""; return ""
        off=set(self.generic_exc); hg=generic and not any(s in self.hide_off for s in sfx)
        for s in sfx:
            off|=self.domain_exc.get(s,set())
            if hg: off|=self.neg_sel.get(s,set())
        sels=[]
        if hg: sels+=[s for s in self.generic if s not in off]
        for s in sfx: sels+=[x for x in self.domain_sel.get(s,()) if x not in off]
        seen=set(); uniq=[]
        for s in sels:
            if s not in seen: seen.add(s); uniq.append(s)
        css="".join(",".join(uniq[i:i+20])+"{display:none!important}\n" for i in range(0,len(uniq),20))
        if len(self._css)>300: self._css.clear()
        self._css[key]=css; return css

    def check_batch(self, reqs):
        return [self.check(u,p,r,t)[0] for u,p,r,t in reqs]

def build(texts):
    if _RUST:
        e=_RustEngine()
        for t in texts: e.add_text(t)
        return e.finish()
    e=Engine()
    for t in texts: e.add_text(t)
    return e.finish()
