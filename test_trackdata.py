"""Tracker data, per-site rules and secure-DNS flags - everything that needs no window.
(The same per-site decisions are also run through the real page script in Node.)"""
import http.server, json, os, shutil, subprocess, sys, tempfile, threading
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import anondata as A, trackdata as T
from types import SimpleNamespace as NS
results = []
def check(name, ok, extra=""):
    results.append(bool(ok)); print(("PASS  " if ok else "FAIL  ") + name + (f"   [{extra}]" if extra else ""))

# -------------------------------------------------------------------- registrable domains
R = T.registrable
check("registrable: normal, nested and two-level suffixes", R("www.example.com") == "example.com" and R("a.b.cdn.example.co.uk") == "example.co.uk" and R("example.com") == "example.com")
check("registrable: IPs, IPv6, single words unchanged", R("127.0.0.1") == "127.0.0.1" and R("[::1]") == "::1" and R("localhost") == "localhost")
check("third party: same site is first-party, different site is third-party", not T.is_third_party("www.shop.com", "cdn.shop.com") and T.is_third_party("shop.com", "doubleclick.net") and not T.is_third_party("a.example.co.uk", "b.example.co.uk"))

# -------------------------------------------------------------------- parsing
hosts = "# comment\n127.0.0.1 localhost\n0.0.0.0 ads.example.com\n0.0.0.0 t1.example.org t2.example.org # two on a line\n::1 ip6-localhost\n\n"
check("hosts format (skips localhost, handles several names + comments)", T.parse_list(hosts) == {"ads.example.com", "t1.example.org", "t2.example.org"})
abp = "[Adblock Plus 2.0]\n! comment\n||tracker.net^\n||pixel.io^$third-party\n||cdn.com/ads/^\n@@||ok.com^\n##.banner\n||x.com^$script,domain=a.com\n"
check("Adblock format: only pure domain rules are taken", T.parse_list(abp) == {"tracker.net", "pixel.io"}, str(T.parse_list(abp)))
check("plain domain list; junk lines ignored", T.parse_list("a-b.example.com\nnot a domain\n12.34.56.78\nUPPER.Example.NET\n") == {"a-b.example.com", "upper.example.net"})
check("normalize_domain accepts URLs and www.", T.normalize_domain("https://WWW.Ads.Example.com/x?y") == "ads.example.com" and T.normalize_domain("nonsense") is None and T.normalize_domain("1.2.3.4") is None)

# -------------------------------------------------------------------- tracker categories
L = T.TrackerList()
check("ads blocked, subdomains too, innocent hosts not", L.match("ad.doubleclick.net") == "ads" and L.match("doubleclick.net") == "ads" and L.match("example.com") is None and L.match("notdoubleclick.net") is None)
check("analytics on by default, social OFF by default", L.match("www.googletagmanager.com") == "analytics" and L.match("connect.facebook.net") is None)
check("classify() ignores the switches (for display)", L.classify("connect.facebook.net") == "social")
L.set_enabled({"social": True, "ads": False}); check("switching categories", L.match("connect.facebook.net") == "social" and L.match("doubleclick.net") is None)
L.set_custom({"mine.example.org"}); check("your own domains are a category", L.match("x.mine.example.org") == "custom")
check("TrackerList.ADS is exactly the original built-in list size", len(T.ADS) == 31 and L.counts()["ads"] == 31)

# -------------------------------------------------------------------- list store + real download
tmp = tempfile.mkdtemp(); st = T.ListStore(os.path.join(tmp, "lists"))
open(os.path.join(st.dir, "dropped.txt"), "w").write("0.0.0.0 dropped.example.com\n")
open(os.path.join(st.dir, "_ignored.txt"), "w").write("0.0.0.0 nope.example.com\n")
check("files dropped in the folder are read; _files ignored", st.load_all()[0] == {"dropped.example.com"})
check("add/remove a single domain", st.add_domain("https://Hand.Example.com/x") == "hand.example.com" and st.my_domains() == ["hand.example.com"] and st.add_domain("junk") is None and (st.remove_domain("hand.example.com") or st.my_domains() == []))
class H(http.server.BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def do_GET(self):
        body = b"! list\n||dl1.example.net^\n||dl2.example.net^\n" if self.path == "/ok.txt" else b"<html>nothing</html>"
        self.send_response(200); self.send_header("Content-Length", str(len(body))); self.end_headers(); self.wfile.write(body)
srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H); threading.Thread(target=srv.serve_forever, daemon=True).start()
base = f"http://127.0.0.1:{srv.server_address[1]}"
st.add_source(base + "/ok.txt", "Test list")
n = st.update_source(base + "/ok.txt")
check("downloading a list works (direct), is saved and counted", n == 2 and st.sources()[0]["count"] == 2 and {"dl1.example.net", "dl2.example.net"} <= st.load_all()[0])
st.add_source(base + "/bad.txt")
try: st.update_source(base + "/bad.txt"); bad_ok = False
except ValueError: bad_ok = True
check("a page that is not a list is rejected and changes nothing", bad_ok and not os.path.exists(os.path.join(st.dir, st.sources()[1]["file"])))
try: st.add_source("ftp://x/y"); ftp_ok = False
except ValueError: ftp_ok = True
check("only http(s) addresses accepted", ftp_ok)
st.remove_source(base + "/ok.txt"); check("removing a source deletes its file", "dl1.example.net" not in st.load_all()[0])
M = lambda **k: NS(**dict(dict(mode="off", active=False, scheme="http", host="", port=0), **k))
check("downloads follow the proxy rules: direct / HTTP proxy / system", T.update_mode(M()) == ("direct", None) and T.update_mode(M(mode="manual", active=True, host="h", port=8080)) == ("url", "http://h:8080") and T.update_mode(M(mode="system"))[0] == "system")
check("SAFETY: with a SOCKS5/Tor proxy list downloads are refused (never sent around the proxy)", T.update_mode(M(mode="manual", active=True, scheme="socks5", host="127.0.0.1", port=9050)) == ("blocked", None))
try: T.fetch_text(base + "/ok.txt", "blocked"); refused = False
except PermissionError: refused = True
check("   ...and fetch_text enforces it", refused)

# -------------------------------------------------------------------- monitor
Mn = T.ConnectionMonitor()
Mn.record("www.news.com", "cdn.news.com", None, False)                  # first party: ignored
Mn.record("www.news.com", "ad.doubleclick.net", "ads", True); Mn.record("www.news.com", "stats.doubleclick.net", "ads", True)
Mn.record("www.news.com", "fonts.gstatic.com", None, False)
Mn.record("shop.com", "ad.doubleclick.net", "ads", True); Mn.record("blog.org", "ad.doubleclick.net", "ads", False)
fp = Mn.for_page("news.com")
check("monitor: first-party ignored; third parties grouped by site with counts", set(fp) == {"doubleclick.net", "gstatic.com"} and fp["doubleclick.net"]["n"] == 2 and fp["doubleclick.net"]["blocked"] == 2 and len(fp["doubleclick.net"]["hosts"]) == 2)
ac = Mn.across_sites()
check("tracker relationship: doubleclick saw you on 3 sites", ac[0][0] == "doubleclick.net" and ac[0][1] == {"news.com", "shop.com", "blog.org"} and ac[0][2] == "ads")
check("across_sites(only_known) hides uncategorised third parties", [x[0] for x in Mn.across_sites(True)] == ["doubleclick.net"])

# -------------------------------------------------------------------- per-site rules (Python)
rules = {"bank.com": {"mode": "off"}, "shop.com": {"mode": "custom", "f": {"canvas": False, "trackers": True, "require_proxy": False}}, "bad": "junk"}
state = {k: True for k in A.KEYS}
e = A.effective("www.bank.com", rules, state, True)
check("rule 'off': everything off on that site (and on its subdomains) except the kill switch", not any(v for k, v in e.items() if k != "require_proxy") and e["require_proxy"] is True and not any(A.effective("login.bank.com", rules, state, True)[k] for k in ("canvas", "webrtc")))
e = A.effective("shop.com", rules, state, True)
check("rule 'custom': only the listed features change; the kill switch cannot be overridden", e["canvas"] is False and e["webgl"] is True and e["require_proxy"] is True)
check("no rule -> global state; master OFF -> everything off", A.effective("other.com", rules, state, True) == state and not any(A.effective("shop.com", rules, state, False).values()))
check("invalid rules are ignored; most specific rule wins", A.find_rule("x.com", rules) is None and A.find_rule("bad", rules) is None and A.find_rule("a.shop.com", dict(rules, **{"a.shop.com": {"mode": "off"}}))["mode"] == "off")
check("tracker override: only when the site rule says so", A.tracker_override("shop.com", rules) is True and A.tracker_override("bank.com", rules) is None and A.tracker_override("zzz.com", rules) is None)
check("script is built when only a site rule turns something on", A.build_script({}, "n", 1, sites={"x.com": {"mode": "custom", "f": {"canvas": True}}}).startswith("(") or "canvas" in A.build_script({}, "n", 1, sites={"x.com": {"mode": "custom", "f": {"canvas": True}}}))
check("   ...and not otherwise", A.build_script({}, "n", 1, sites={"x.com": {"mode": "off"}}).startswith("/*"))

# -------------------------------------------------------------------- secure DNS flags
class P(dict):
    def value(self, k, d=None, type=None): return self.get(k, d)
check("DoH off by default -> no flags", A.doh_flags(P()) == ([], []))
feats, flags = A.doh_flags(P({"dns/provider": "cloudflare"}))
check("DoH flags: feature tied to a trial, automatic fallback, URL-encoded template", feats == ["DnsOverHttps<SbDohTrial"] and "--force-fieldtrials=SbDohTrial/Enabled" in flags and any("Fallback/true/Templates/https%3A%2F%2Fcloudflare-dns.com%2Fdns-query" in f for f in flags), str(flags))
check("DoH: custom needs https://; with a proxy it is not used", A.doh_flags(P({"dns/provider": "custom", "dns/custom": "http://x"})) == ([], []) and A.doh_flags(P({"dns/provider": "custom", "dns/custom": "https://dns.example/q"}))[0] and A.doh_flags(P({"dns/provider": "google"}), True) == ([], []))

# -------------------------------------------------------------------- the same decisions in the REAL page script (Node)
if shutil.which("node"):
    ALL = {k: True for k in A.JS_KEYS}
    S = {"bank.com": {"mode": "off"}, "shop.com": {"mode": "custom", "f": {"canvas": False, "hardware": False}}}
    cases = [{"script": A.build_script(ALL, "N", 1234, sites=S), "host": h}
             for h in ("www.bank.com", "login.bank.com", "shop.com", "m.shop.com", "other.org", "notbank.com")]
    cases.append({"script": A.build_script({"canvas": False, **{k: False for k in A.JS_KEYS}}, "N", 1234, sites={"x.org": {"mode": "custom", "f": {"canvas": True}}}), "host": "x.org"})
    p = subprocess.run(["node", os.path.join(os.path.dirname(os.path.abspath(__file__)), "anon_js_harness.js")], input=json.dumps(cases), capture_output=True, text=True, timeout=60)
    bank, bank2, shop, shop2, other, notbank, xorg = json.loads(p.stdout)
    check("JS: 'off' rule = real values on that site AND its subdomains", bank["cores"] == 16 and bank2["cores"] == 16 and bank["canvasDiff"] == 0 and bank["rtc"] == "all" and bank["battery"] == "ok")
    check("JS: 'custom' rule switches only what it lists (canvas + hardware off, rest still protected)", shop["cores"] == 16 and shop["canvasDiff"] == 0 and shop["w"] == 1920 and shop["rtc"] == "relay" and shop2["cores"] == 16)
    check("JS: other sites stay fully protected; look-alike host is not matched", other["cores"] == 4 and other["canvasDiff"] > 0 and notbank["cores"] == 4)
    check("JS: a site rule can switch a feature ON that is off globally", xorg["canvasDiff"] > 0 and xorg["cores"] == 16)
    # parity: Python's decision == what the script did
    py = lambda h, k: A.effective(h, S, {k2: True for k2 in A.KEYS}, True)[k]
    check("PARITY: Python effective() and the page script agree on every test host (hardware, canvas, webrtc)",
          all((py(h, "hardware") == (c["cores"] == 4)) and (py(h, "canvas") == (c["canvasDiff"] > 0)) and (py(h, "webrtc") == (c["rtc"] == "relay"))
              for h, c in zip(("www.bank.com", "login.bank.com", "shop.com", "m.shop.com", "other.org", "notbank.com"), (bank, bank2, shop, shop2, other, notbank))))
else:
    print("SKIP  node not installed - page-script checks skipped")
print(); print(f"{sum(results)}/{len(results)} passed"); print("TRACKDATA PASSED" if all(results) else "TRACKDATA FAILED")
sys.exit(0 if all(results) else 1)
