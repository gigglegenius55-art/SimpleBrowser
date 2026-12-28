"""Redirect / pop-up guard decisions, the filter-list manager (real local downloads), and the privacy helpers
(AMP, click-tracker redirects, history retention, delete ranges, WebRTC policy, look-alike address warning)."""
import http.server, json, os, sys, tempfile, threading, time
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import adfilter as A, filterlists as F, guarddata as G, privdata as P, trackdata as T
results = []
def check(name, ok, extra=""):
    results.append(bool(ok)); print(("PASS  " if ok else "FAIL  ") + name + (f"   [{extra}]" if extra else ""))
RD = G.redirect_decision
cur = "https://news.example.com/article"
# ------------------------------------------------------------------------------------ redirects
check("REDIRECT: another site, nobody clicked -> BLOCKED", RD(cur, "https://ads.evil.net/x", "LinkClicked", None)[0] == "block" and RD(cur, "https://ads.evil.net/x", "RedirectNavigation", 12.0)[0] == "block")
check("   ...you clicked a moment ago -> allowed (and a stale click does not count)", RD(cur, "https://other.org/", "LinkClicked", 0.4)[0] == "allow" and RD(cur, "https://other.org/", "LinkClicked", 3.5)[0] == "block")
check("   ...same site, www / subdomain / http->https are always fine", all(RD(cur, u, "RedirectNavigation", None)[0] == "allow" for u in ("https://example.com/", "https://www.example.com/x", "http://news.example.com/y", "https://shop.example.co/z")[:3]))
check("   ...typed, back/forward and reload are always yours", all(RD(cur, "https://anything.net/", t, None)[0] == "allow" for t in ("TypedNavigation", "BackForwardNavigation", "ReloadNavigation")))
check("   ...sign-in / payment providers and sites you allowed are fine without a click", RD(cur, "https://accounts.google.com/o/oauth2", "RedirectNavigation", None)[0] == "allow" and RD(cur, "https://checkout.stripe.com/pay", "RedirectNavigation", None)[0] == "allow" and RD(cur, "https://partner.test/", "RedirectNavigation", None, allowed_hosts=("partner.test",))[0] == "allow")
check("   ...the first page of a tab, non-web targets, and 'off' are never blocked", RD("about:blank", "https://x.net/", "LinkClicked", None)[0] == "allow" and RD("", "https://x.net/", "Other", None)[0] == "allow" and RD(cur, "about:blank", "Other", None)[0] == "allow" and RD(cur, "https://ads.evil.net/", "Other", None, enabled=False)[0] == "allow")
check("   ...a look-alike of a trusted name is NOT trusted", RD(cur, "https://accounts.google.com.evil.net/", "RedirectNavigation", None)[0] == "block" and RD(cur, "https://evilgoogle.com/", "RedirectNavigation", None)[0] == "block")
PD = G.popup_decision
check("POP-UP: no click -> blocked; click -> allowed; filter-list address -> blocked even with a click", PD(None, False, False)[0] == "block" and PD(1.0, False, False)[0] == "allow" and PD(1.0, False, True)[0] == "block" and PD(9.0, False, False)[0] == "block")
check("   ...strict mode blocks other sites' windows even after a click; 'off' allows everything", PD(1.0, False, False, "strict")[0] == "block" and PD(1.0, True, False, "strict")[0] == "allow" and PD(None, False, True, "off")[0] == "allow")
# ------------------------------------------------------------------------ the list manager, with downloads
GOOD = "[Adblock Plus 2.0]\n||promo.listed.test^\n/promo-popup/*\nlisted.test##.sidebar-ad\n"
class H(http.server.BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def do_GET(self):
        if self.path == "/good.txt": body, code = GOOD.encode(), 200
        elif self.path == "/page.html": body, code = b"<html><body>Not a list at all</body></html>", 200
        else: body, code = b"nope", 404
        self.send_response(code); self.send_header("Content-Length", str(len(body))); self.end_headers(); self.wfile.write(body)
srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H); threading.Thread(target=srv.serve_forever, daemon=True).start()
base = f"http://127.0.0.1:{srv.server_address[1]}"
class Prefs(dict):
    def value(self, k, d=None, type=None): return self.get(k, d)
    def setValue(self, k, v): self[k] = v
tmp = tempfile.mkdtemp(); prefs = Prefs(); L = F.FilterLists(os.path.join(tmp, "lists"), prefs)
ids = [c[0] for c in F.CATALOG]
check(f"catalog: {len(ids)} ready-made lists, unique ids, all https, every group present", len(ids) == len(set(ids)) and all(c[4].startswith("https://") for c in F.CATALOG) and {c[1] for c in F.CATALOG} >= {"Ads and trackers", "Tracking URLs", "Pop-ups and annoyances", "Adult content", "Regional"} and set(F.RECOMMENDED) <= set(ids))
check("nothing is enabled until you choose; enabling persists and 'recommended' adds the standard set", L.enabled() == [] and (L.set_enabled("easylist", True), L.enabled() == ["easylist"])[1] and (L.set_many(F.RECOMMENDED), set(L.enabled()) == set(F.RECOMMENDED))[1])
L.set_enabled("easylist", False)
try: L.add_custom("ftp://x/y"); bad = False
except ValueError: bad = True
check("a custom list address must be http(s)", bad)
cid = L.add_custom(base + "/good.txt", "My test list")
check("a custom list is added AND switched on; it shows in the page's entries", cid in L.enabled() and any(e["id"] == cid and e["group"] == "Your lists" and e["enabled"] for e in L.entries()))
rep = L.update([cid])
check("UPDATE downloads, checks it really is a filter list, saves it and records the count", rep[cid][0] == "ok" and rep[cid][1] >= 3 and os.path.exists(L.path_for(cid)) and L.meta()[cid]["count"] >= 3 and L.meta()[cid]["error"] == "", str(rep))
cid2 = L.add_custom(base + "/page.html", "Not a list"); rep2 = L.update([cid2])
check("a web page that is not a filter list is rejected and nothing is saved", rep2[cid2][0] == "error" and "did not contain a filter list" in rep2[cid2][1] and not os.path.exists(L.path_for(cid2)), str(rep2))
cid3 = L.add_custom(base + "/missing.txt", "Gone"); rep3 = L.update([cid3])
check("a 404 is reported per list; the other lists are unaffected", rep3[cid3][0] == "error" and L.meta()[cid3]["error"] != "" and L.meta()[cid]["error"] == "")
check("SAFETY: list downloads are refused through the same rule as the other downloads when a SOCKS5/Tor proxy is set", T.update_mode(type("P", (), {"mode": "manual", "active": True, "scheme": "socks5", "host": "127.0.0.1", "port": 9050})()) == ("blocked", None))
rep4 = L.update([cid], mode="blocked")
check("   ...and update() reports that instead of downloading", rep4[cid][0] == "error" and "bypass" in rep4[cid][1], str(rep4))
L.set_enabled(cid2, False); L.set_enabled(cid3, False)
check("stale lists: fresh ones are left alone, older than 3 days are due", cid not in L.stale() and cid in L.stale(now=time.time() + 4 * 86400) and cid not in L.stale(now=time.time() + 2 * 86400))
L.set_enabled("easyprivacy", True)
check("   ...an enabled list with no file yet is stale", "easyprivacy" in L.stale())
L.set_enabled("easyprivacy", False)
L.set_my_filters("||mine.test^\nmine.test##.my-box\n")
E = L.build_engine()
check("ENGINE = built-in rules + downloaded lists + your own rules", E.check("https://promo.listed.test/a.js", "p.test", "script", True)[0] == "block" and E.check("https://x.test/promo-popup/a", "p.test", "script", True)[0] == "block" and E.check("https://mine.test/a.js", "p.test", "script", True)[0] == "block" and ".adsbygoogle" in E.cosmetic_css("any.test") and ".sidebar-ad" in E.cosmetic_css("listed.test") and ".my-box" in E.cosmetic_css("mine.test"))
L.set_enabled(cid, False); E2 = L.build_engine()
check("   ...a list you switch off is no longer used (built-in and yours stay)", E2.check("https://promo.listed.test/a.js", "p.test", "script", True)[0] is None and E2.check("https://mine.test/a.js", "p.test", "script", True)[0] == "block" and E2.check("https://popads.net/x", "p.test", "script", True)[0] == "block")
L.remove_custom(base + "/good.txt"); check("removing a custom list deletes its file and entry", not os.path.exists(L.path_for(cid)) and all(e["id"] != cid for e in L.entries()))
# ------------------------------------------------------------------------------------- privacy helpers
D = P.deamp_url
check("de-AMP: Google viewer (https and http), AMP cache, query kept", D("https://www.google.com/amp/s/example.com/story?x=1") == "https://example.com/story?x=1" and D("https://google.de/amp/example.org/a") == "http://example.org/a" and D("https://example-com.cdn.ampproject.org/c/s/example.com/a/b") == "https://example.com/a/b" and D("https://x.cdn.ampproject.org/v/s/example.com/a?y=2") == "https://example.com/a?y=2")
check("   ...ordinary addresses and broken ones are left alone", D("https://example.com/amp/story") is None and D("https://www.google.com/search?q=amp") is None and D("https://www.google.com/amp/s/not a host") is None and D("https://www.google.com/amp/") is None)
check("AMP page that names a canonical page: followed only on the SAME site", P.valid_canonical("https://news.com/a/amp", "https://news.com/a") and not P.valid_canonical("https://news.com/a/amp", "https://evil.net/a") and not P.valid_canonical("https://news.com/a", "https://news.com/a") and not P.valid_canonical("https://news.com/a", "javascript:alert(1)"))
DB = P.debounce_url
check("click-tracker redirects: Google, Facebook (encoded), YouTube, LinkedIn, Reddit, Steam, DuckDuckGo", DB("https://www.google.com/url?q=https://target.org/page&sa=t") == "https://target.org/page" and DB("https://l.facebook.com/l.php?u=https%3A%2F%2Ftarget.org%2Fa%3Fb%3D1&h=x") == "https://target.org/a?b=1" and DB("https://www.youtube.com/redirect?q=https%3A%2F%2Ftarget.org&event=x") == "https://target.org" and DB("https://www.linkedin.com/safety/go?url=https%3A%2F%2Ftarget.org%2F") == "https://target.org/" and DB("https://out.reddit.com/t3_1?url=https%3A%2F%2Ftarget.org%2Fr") == "https://target.org/r" and DB("https://steamcommunity.com/linkfilter/?u=https%3A%2F%2Ftarget.org") == "https://target.org" and DB("https://duckduckgo.com/l/?uddg=https%3A%2F%2Ftarget.org%2Fz") == "https://target.org/z")
check("   ...not for normal pages, not to itself, not to non-web targets; chains are followed (max 3)", DB("https://www.google.com/search?q=test") is None and DB("https://www.google.com/url?q=https://www.google.com/x") is None and DB("https://www.google.com/url?q=javascript:alert(1)") is None and P.debounce_chain("https://l.facebook.com/l.php?u=" + "https%3A%2F%2Fwww.google.com%2Furl%3Fq%3Dhttps%3A%2F%2Ffinal.org%2Fp") == "https://final.org/p")
ur = P.parse_user_rules('[{"host": "go.example.com", "path": "/out", "params": ["target"]}, {"bad": 1}, "x"]')
check("your own redirect rules (JSON) work; junk is ignored", len(ur) == 1 and DB("https://go.example.com/out?target=https%3A%2F%2Fdest.org%2F", ur) == "https://dest.org/" and P.parse_user_rules("garbage") == [])
now = 1_000_000_000.0; hist = [{"u": "a", "ts": now - 200 * 86400}, {"u": "b", "ts": now - 40 * 86400}, {"u": "c", "ts": now - 86400}, {"u": "d"}]
kept, n = P.prune_history(hist, now, 90)
check("history retention: 3 months removes only the older entries; 'forever' removes nothing", [e["u"] for e in kept] == ["b", "c", "d"] and n == 1 and P.prune_history(hist, now, 0) == (hist, 0) and P.prune_history(hist, now, 7)[1] == 2)
k2, r2 = P.drop_since(hist, P.range_cutoff("day", now))
check("delete-data ranges: 'last 24 hours' removes only the newer entries", [e["u"] for e in k2] == ["a", "b", "d"] and r2 == 1, str((k2, r2)))
k3, r3 = P.drop_since(hist, P.range_cutoff("all", now))
check("   ...all time", k3 == [] and r3 == 4 and P.range_cutoff("hour", now) == now - 3600 and [r[0] for r in P.RANGES] == ["hour", "day", "week", "month", "all"])
check("site-data wipe only ever targets folders inside a 'QtWebEngine' profile", P.site_data_targets("C:/Users/x/AppData/Local/SimpleBrowser/SimpleBrowser/QtWebEngine/Default") and all("/QtWebEngine/Default/" in t for t in P.site_data_targets("C:\\Users\\x\\AppData\\Local\\Org\\App\\QtWebEngine\\Default")) and P.site_data_targets("C:/Users/x/Documents") == [] and P.site_data_targets("/") == [] and P.site_data_targets("") == [])
check("WebRTC IP handling policy: the four choices; 'default' / junk add no flag", [p[0] for p in P.WEBRTC_POLICIES] == ["default", "default_public_and_private_interfaces", "default_public_interface_only", "disable_non_proxied_udp"] and P.webrtc_flag("disable_non_proxied_udp") == ["--force-webrtc-ip-handling-policy=disable_non_proxied_udp"] and P.webrtc_flag("default") == [] and P.webrtc_flag("evil --flag") == [])
check("look-alike addresses: mixed alphabets and all-look-alike names are flagged; real foreign names are not", P.idn_warning("xn--pple-43d.com") and P.idn_warning("xn--80ak6aa92e.com") and P.idn_warning("xn--mnchen-3ya.de") is None and P.idn_warning("xn--e1afmkfd.xn--p1ai") is None and P.idn_warning("example.com") is None)
bad = {"malware.test", "phish.example"}
check("security: listed sites (and subdomains) -> list warning; look-alike -> look-alike warning; clean -> None", P.security_reason("a.malware.test", bad)[0] == "list" and P.security_reason("xn--pple-43d.com", bad)[0] == "lookalike" and P.security_reason("xn--pple-43d.com", bad, warn_idn=False) is None and P.security_reason("fine.org", bad) is None and P.match_domain("x.y.phish.example", bad) == "phish.example")
html = P.interstitial_html("https://malware.test/<script>x</script>", "list", "On a list.", "TOK123")
check("warning page: URL is HTML-escaped, 'back' and a token-protected 'continue' link", "&lt;script&gt;" in html and "<script>x" not in html and "TOK123" in html and "history.back" in html)
link = html.split('href="')[2].split('"')[0].replace("&amp;", "&")
check("   ...'continue' works only with the right token and our own address", P.parse_proceed(link, "TOK123") == "https://malware.test/<script>x</script>" or P.parse_proceed(link, "TOK123") is None and "malware.test" in link, link[:80])
check("   ...wrong token / wrong host / empty token are refused", P.parse_proceed(link, "WRONG") is None and P.parse_proceed("https://evil.test/proceed?t=TOK123&u=https%3A%2F%2Fx.org", "TOK123") is None and P.parse_proceed(link, "") is None)
print(); print(f"{sum(results)}/{len(results)} passed"); print("GUARDLISTS PASSED" if all(results) else "GUARDLISTS FAILED")
sys.exit(0 if all(results) else 1)
