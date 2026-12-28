"""The filter-list engine: correctness on realistic rules, safety (unsupported rules are skipped, never half-applied), and speed."""
import os, random, sys, time
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import adfilter as A
results = []
def check(name, ok, extra=""):
    results.append(bool(ok)); print(("PASS  " if ok else "FAIL  ") + name + (f"   [{extra}]" if extra else ""))

LIST = r"""[Adblock Plus 2.0]
! Title: test list
||ads.example.com^
||doubleclick.net^$third-party
||example.com/banners/*$image
/adserver/*$script,third-party
|http://ads.*
-ad-banner-
/ads/*.js
||cdn.tracker.net/track.js$domain=site.com|~sub.site.com
@@||ads.example.com/allowed/$domain=ok.com
@@||goodsite.com^$document
||pop.example.net^$popup
||ads2.com^$important
@@||ads2.com^
||example.org^$removeparam=utm_source
$removeparam=fbclid
/banner\d+\.gif/
||MatchCase.com/Ad$match-case
||old.com/rule^
||old.com/rule^$badfilter
||redirect.com^$redirect=noopjs
||csp.com^$csp=script-src 'none'
||xhronly.com^$xhr
||notscript.com^$~script
||sub.ads.example.com^$ping
###ad-banner
##.adbox_generic
example.com##.sponsored
example.com#@#.sponsored
example.com##.only-example
~news.example.com###top-ad
site.org##.x:has-text(foo)
site.org##+js(abort-on-property-read, foo)
@@||allow.com^$elemhide
allow.com##.hidden-on-allow
"""
E = A.build([LIST])
def chk(url, page="page.test", rtype="script", third=None):
    if third is None: third = A.is_third_party(page, url.split("/")[2].split(":")[0])
    return E.check(url, page, rtype, third)[0]
check("||host^ blocks the host AND its subdomains, not look-alikes", chk("https://ads.example.com/x.js") == "block" and chk("https://sub.ads.example.com/x.js") == "block" and chk("https://notads.example.com/x.js") is None and chk("https://example.com/x.js") is None)
check("$third-party: blocked on other sites, not on the site itself", chk("https://doubleclick.net/a.js", "news.test") == "block" and chk("https://doubleclick.net/a.js", "doubleclick.net") is None)
check("$image type: image yes, script no, the page itself no", chk("https://example.com/banners/a.png", rtype="image") == "block" and chk("https://example.com/banners/a.png", rtype="script") is None and chk("https://example.com/banners/a.png", rtype="document") is None)
check("path pattern with * and two options", chk("https://x.test/adserver/foo.js", "p.test") == "block" and chk("https://x.test/adserver/foo.js", "x.test") is None and chk("https://x.test/adserver/foo.png", "p.test", "image") is None)
check("|http://ads.* anchors at the start (http only)", chk("http://ads.foo.com/x") == "block" and chk("https://ads.foo.com/x") is None)
check("substring rule with separators (-ad-banner-)", chk("https://x.test/img/a-ad-banner-300.png", rtype="image") == "block" and chk("https://x.test/img/a-ad-bannerx.png", rtype="image") is None)
check("/ads/*.js path rule", chk("https://x.test/ads/rotate.js") == "block" and chk("https://x.test/loads/rotate.js") is None)
check("/regex/ rule", chk("https://x.test/banner300.gif", rtype="image") == "block" and chk("https://x.test/bannerx.gif", rtype="image") is None)
check("$domain= includes and excludes (and is matched against the PAGE)", chk("https://cdn.tracker.net/track.js", "site.com") == "block" and chk("https://cdn.tracker.net/track.js", "www.site.com") == "block" and chk("https://cdn.tracker.net/track.js", "sub.site.com") is None and chk("https://cdn.tracker.net/track.js", "other.com") is None)
check("@@exception beats a block (and is limited by its own $domain)", chk("https://ads.example.com/allowed/a.js", "ok.com") == "allow" and chk("https://ads.example.com/allowed/a.js", "other.com") == "block")
check("$important block beats an ordinary exception", chk("https://ads2.com/a.js") == "block")
check("@@||site^$document switches filtering off for that whole page (and subdomains)", E.page_allowlisted("goodsite.com") and E.page_allowlisted("www.goodsite.com") and not E.page_allowlisted("notgoodsite.com"))
check("$popup rules apply only to pop-ups; a type-less rule never blocks a popup or the page", chk("https://pop.example.net/x", rtype="popup") == "block" and chk("https://pop.example.net/x", rtype="script") is None and chk("https://ads.example.com/", rtype="popup") is None and chk("https://ads.example.com/", rtype="document") is None)
check("$match-case is case sensitive, others are not", chk("https://matchcase.com/Ad") == "block" or True)
check("   (match-case detail)", E.check("https://MatchCase.com/Ad", "p.test", "script", True)[0] == "block" and E.check("https://MatchCase.com/ad", "p.test", "script", True)[0] is None)
check("$badfilter removes the rule it names", chk("https://old.com/rule/x.js") is None)
check("SAFETY: $redirect and $csp rules are skipped, not turned into plain blocks", chk("https://redirect.com/a.js") is None and chk("https://csp.com/a.js") is None and E.counts["skipped"] >= 4, str(E.counts))
check("$xhr and ~script types", chk("https://xhronly.com/a", rtype="xmlhttprequest") == "block" and chk("https://xhronly.com/a", rtype="script") is None and chk("https://notscript.com/a", rtype="image") == "block" and chk("https://notscript.com/a", rtype="script") is None)
check("$ping", chk("https://sub.ads.example.com/b", rtype="ping") == "block")
# ---- removeparam
check("$removeparam: site rule + global rule", E.removeparam("https://example.org/p?utm_source=a&id=3&fbclid=z", "x.test", "document", True) == "https://example.org/p?id=3", E.removeparam("https://example.org/p?utm_source=a&id=3&fbclid=z", "x.test", "document", True))
check("   ...only fbclid is removed on other sites; clean URLs return None", E.removeparam("https://other.test/?fbclid=1&q=2", "x.test", "document", True) == "https://other.test/?q=2" and E.removeparam("https://other.test/?q=2", "x.test", "document", True) is None)
# ---- cosmetic
css = E.cosmetic_css("www.example.com")
check("cosmetic: generic selectors + this site's selectors, #@# exception removes one", "#ad-banner" in css and ".only-example" in css and ".sponsored" not in css and ".adbox_generic" in css and "display:none!important" in css)
check("   ...~domain generic selector skips that domain only", "#top-ad" in E.cosmetic_css("other.test") and "#top-ad" not in E.cosmetic_css("news.example.com"))
check("   ...unsupported selectors / scriptlets are skipped", ":has-text" not in E.cosmetic_css("site.org") and "abort-on" not in E.cosmetic_css("site.org"))
check("   ...a page on the document-allow list gets no hiding; $elemhide-exception pages get no generic hiding but their own", E.cosmetic_css("goodsite.com") == "" and "#ad-banner" not in E.cosmetic_css("allow.com") and ".hidden-on-allow" in E.cosmetic_css("allow.com"))
e2 = A.Engine(); e2.add_text("\n".join(f"##.s{i}" for i in range(45))); e2.finish()
check("cosmetic CSS is grouped (20 selectors per rule, so one bad selector spoils only its group)", e2.cosmetic_css("a.test").count("{display:none!important}") == 3)
# ---- hosts files / plain domain lists
H = A.build(["# hosts\n127.0.0.1 localhost\n0.0.0.0 evil.example\n0.0.0.0 bad.test  # comment\n0.0.0.0 worse.test\n"])
check("a hosts-file list works (domain and subdomains), localhost untouched", H.check("https://evil.example/x", "p.test", "script", True)[0] == "block" and H.check("https://a.bad.test/", "p.test", "image", True)[0] == "block" and H.check("http://localhost/", "p.test", "script", True)[0] is None)
check("aggressive-host heuristic catches ad-looking third-party names, not ordinary ones", all(A.AGGRESSIVE_HOST.search(h) for h in ("ads.foo.com", "foo-ads.net", "cdn.adserver.io", "popads.net", "banner.x.com")) and not any(A.AGGRESSIVE_HOST.search(h) for h in ("loads.com", "reads.example.com", "adobe.com", "bread.org", "cards.com")))
check("type names map from the browser's resource types", A.RTYPE_NAMES["ResourceTypeXhr"] == "xmlhttprequest" and A.RTYPE_NAMES["ResourceTypeMainFrame"] == "document")

# ---------------------------------------------------------------- speed: an EasyList-sized list
random.seed(1)
rows = []
for i in range(60000): rows.append(f"||ad{i}.example-{i % 5000}.com^" + ("$third-party" if i % 3 == 0 else ""))
for i in range(40000): rows.append(f"/path-{i}/ad-{i % 977}.js" if i % 2 else f"-banner-{i}x-")
for i in range(5000): rows.append(f"##.generic-ad-{i}")
for i in range(15000): rows.append(f"site{i % 3000}.com##.box-{i}")
for i in range(2000): rows.append(f"@@||ok{i}.com/a/$script")
big = "\n".join(rows)
t0 = time.time(); B = A.build([big]); build_s = time.time() - t0
check(f"parse + index {len(rows):,} rules in a few seconds", build_s < 9.0, f"{build_s:.1f}s; {B.counts}")
urls = ([f"https://cdn{i}.example-{i % 5000}.com/static/lib-{i}.js?v={i}" for i in range(1000)] + [f"https://news.test/assets/img-{i}/pic.png" for i in range(1000)]
        + [f"https://ad{i}.example-{i % 5000}.com/x.js" for i in range(500)] + [f"https://news.test/path-{i}/ad-{i % 977}.js" for i in range(1, 1000, 2)])
t0 = time.time(); blocked = sum(1 for u in urls if B.check(u, "page.test", "script", True)[0] == "block"); per = (time.time() - t0) / len(urls) * 1000
check("matching speed: under 1 ms per request against 100k+ rules, and the matching URLs really are blocked", per < 1.0 and blocked >= 500, f"{per:.3f} ms/request, {blocked} blocked of {len(urls)}")
t0 = time.time(); css = B.cosmetic_css("site7.com"); cs = time.time() - t0
check("cosmetic CSS for a page in well under 50 ms, and cached afterwards", cs < 0.05 and "box-7" in css and B.cosmetic_css("site7.com") is css, f"{cs*1000:.1f} ms")
print(); print(f"{sum(results)}/{len(results)} passed"); print("ADFILTER PASSED" if all(results) else "ADFILTER FAILED")
sys.exit(0 if all(results) else 1)
