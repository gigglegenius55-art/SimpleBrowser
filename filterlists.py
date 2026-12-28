"""Filter lists for Simple Browser - no Qt in this file (testable anywhere).

The catalog of ready-made lists (like Brave's 'Content filtering' page), your own lists (a web address), a box for your own rules,
downloading with the same proxy safety as the other downloads (never around a SOCKS5/Tor proxy), and building the engine."""
import hashlib
import json
import os
import re
import time

import adfilter
import trackdata

ADG = "https://filters.adtidy.org/extension/ublock/filters/%d.txt"
EL = "https://easylist.to/easylist/"
ELD = "https://easylist-downloads.adblockplus.org/"
# id, group, name, provider, url
CATALOG = [
    ("easylist", "Ads and trackers", "EasyList", "The main ad-blocking list", EL + "easylist.txt"),
    ("easyprivacy", "Ads and trackers", "EasyPrivacy", "Trackers and analytics", EL + "easyprivacy.txt"),
    ("ublock-filters", "Ads and trackers", "uBlock Origin filters", "uBlock Origin - ads and popups",
     "https://ublockorigin.github.io/uAssets/filters/filters.txt"),
    ("ublock-privacy", "Ads and trackers", "uBlock Origin privacy", "uBlock Origin - trackers",
     "https://ublockorigin.github.io/uAssets/filters/privacy.txt"),
    ("ublock-badware", "Ads and trackers", "uBlock Origin badware risks", "Malicious and risky sites",
     "https://ublockorigin.github.io/uAssets/filters/badware.txt"),
    ("adguard-base", "Ads and trackers", "AdGuard Base", "AdGuard - English ads", ADG % 2),
    ("adguard-tracking", "Ads and trackers", "AdGuard Tracking Protection", "AdGuard - trackers", ADG % 3),
    ("adguard-urltracking", "Tracking URLs", "Tracking URL blocker", "AdGuard URL Tracking Protection Filters", ADG % 17),
    ("adguard-popups", "Pop-ups and annoyances", "Pop-up blocker", "AdGuard Popups", ADG % 19),
    ("adguard-annoyances", "Pop-ups and annoyances", "Annoyances blocker", "AdGuard Annoyances", ADG % 14),
    ("adguard-cookies", "Pop-ups and annoyances", "Cookie notices blocker", "AdGuard Cookie Notices", ADG % 18),
    ("adguard-social", "Pop-ups and annoyances", "Social media widgets blocker", "AdGuard Social Media", ADG % 4),
    ("fanboy-annoyance", "Pop-ups and annoyances", "Fanboy's Annoyances", "EasyList Fanboy Annoyances", EL + "fanboy-annoyance.txt"),
    ("fanboy-social", "Pop-ups and annoyances", "Fanboy's Social", "EasyList Fanboy Social", EL + "fanboy-social.txt"),
    ("porn", "Adult content", "Porn blocker", "Blocklist Project - Anti-Porn", "https://blocklistproject.github.io/Lists/porn.txt"),
    ("reg-ar", "Regional", "Arabic website ad blocker", "Liste AR", ELD + "Liste_AR.txt"),
    ("reg-bg", "Regional", "Bulgarian website ad blocker", "Bulgarian Adblock list", "https://stanev.org/abp/adblock_bg.txt"),
    ("reg-zh", "Regional", "Chinese website ad blocker", "EasyList China", ELD + "easylistchina.txt"),
    ("reg-cs", "Regional", "Czech and Slovak website ad blocker", "EasyList Czech and Slovak", ELD + "easylistczechslovak.txt"),
    ("reg-nl", "Regional", "Dutch website ad blocker", "AdGuard Dutch", ADG % 8),
    ("reg-fr", "Regional", "French website ad blocker", "AdGuard Francais", ADG % 16),
    ("reg-de", "Regional", "German website ad blocker", "EasyList Germany", ELD + "easylistgermany.txt"),
    ("reg-el", "Regional", "Greek website ad blocker", "Greek AdBlock Filter", "https://www.void.gr/kargig/void-gr-filters.txt"),
    ("reg-he", "Regional", "Hebrew website ad blocker", "EasyList Hebrew",
     "https://raw.githubusercontent.com/easylist/EasyListHebrew/master/EasyListHebrew.txt"),
    ("reg-hi", "Regional", "Hindi website ad blocker", "IndianList", ELD + "indianlist.txt"),
    ("reg-hu", "Regional", "Hungarian website ad blocker", "Hufilter", "https://cdn.jsdelivr.net/gh/hufilter/hufilter@gh-pages/hufilter-ublock.txt"),
    ("reg-is", "Regional", "Icelandic website ad blocker", "Icelandic ABP List", "https://adblock.gardar.net/is.abp.txt"),
    ("reg-it", "Regional", "Italian website ad blocker", "EasyList Italy", ELD + "easylistitaly.txt"),
    ("reg-ja", "Regional", "Japanese website ad blocker", "AdGuard Japanese", ADG % 7),
    ("reg-mk", "Regional", "Macedonian website ad blocker", "Macedonian adBlock Filters",
     "https://raw.githubusercontent.com/DeepSpaceHarbor/Macedonian-adBlock-Filters/master/Filters"),
    ("reg-fa", "Regional", "Persian website ad blocker", "PersianBlocker",
     "https://raw.githubusercontent.com/MasterKia/PersianBlocker/main/PersianBlocker.txt"),
    ("reg-pl", "Regional", "Polish website ad blocker", "Oficjalne Polskie Filtry do AdBlocka",
     "https://raw.githubusercontent.com/MajkiIT/polish-ads-filter/master/polish-adblock-filters/adblock.txt"),
    ("reg-es", "Regional", "Spanish website ad blocker", "EasyList Spanish", ELD + "easylistspanish.txt"),
    ("reg-espt", "Regional", "Spanish and Portuguese website ad blocker", "AdGuard Spanish/Portuguese", ADG % 9),
    ("reg-ro", "Regional", "Romanian website ad blocker", "Romanian Ad (ROad) Block List Light",
     "https://raw.githubusercontent.com/tcptomato/ROad-Block/master/road-block-filters-light.txt"),
    ("reg-ru", "Regional", "Russian website ad blocker", "AdGuard Russian", ADG % 1),
    ("reg-ru2", "Regional", "Russian website ad blocker (RU AdList)", "RU AdList", ELD + "advblock.txt"),
    ("reg-sl", "Regional", "Slovenian website ad blocker", "Slovenian List",
     "https://raw.githubusercontent.com/betterwebleon/slovenian-list/master/filters.txt"),
    ("reg-sv", "Regional", "Swedish website ad blocker", "Frellwit's Swedish Filter",
     "https://raw.githubusercontent.com/lassekongo83/Frellwits-filter-lists/master/Frellwits-Swedish-Filter.txt"),
    ("reg-th", "Regional", "Thai website ad blocker", "EasyList Thailand",
     "https://raw.githubusercontent.com/easylist-thailand/easylist-thailand/master/easylist-thailand.txt"),
    ("reg-tr", "Regional", "Turkish website ad blocker", "AdGuard Turkish", ADG % 13),
    ("reg-vi", "Regional", "Vietnamese website ad blocker", "ABPVN", "https://abpvn.com/android/abpvn.txt"),
]
BY_ID = {c[0]: c for c in CATALOG}
RECOMMENDED = ["easylist", "easyprivacy", "ublock-filters", "ublock-privacy", "adguard-base", "adguard-tracking",
               "adguard-urltracking", "adguard-popups", "adguard-annoyances", "fanboy-annoyance"]
STALE_DAYS = 3

# works before any list is downloaded: the commonest ad containers and ad-script paths
BUILTIN = """! Simple Browser built-in rules (always on with filtering)
##.adsbygoogle
##ins.adsbygoogle
##[id^="google_ads_iframe"]
##[id^="div-gpt-ad"]
##.ad-banner
##.advertisement
##iframe[src*="doubleclick.net"]
##iframe[src*="googlesyndication.com"]
/adsbygoogle.js
/pagead/js/adsbygoogle
||popads.net^
||popcash.net^
||propellerads.com^
||adsterra.com^
||clickadu.com^
||exoclick.com^
||juicyads.com^
||trafficjunky.com^
||onclkds.com^
||onclickads.net^
||adcash.com^
||hilltopads.net^
"""

import adhosts                                   # the big curated ad-network list (works offline)
BUILTIN = BUILTIN + adhosts.rules_text()



def list_id_for(url):
    return "c_" + hashlib.md5(url.encode()).hexdigest()[:10]


class FilterLists:
    def __init__(self, folder, prefs):
        self.dir, self.prefs = folder, prefs
        os.makedirs(folder, exist_ok=True)
        self.meta_file = os.path.join(folder, "meta.json")
        self.mine_file = os.path.join(folder, "my_filters.txt")

    # ------------------------------------------------------------------------------ settings
    def _json(self, key, default):
        try:
            v = json.loads(str(self.prefs.value("filters/" + key, "") or "null"))
            return v if isinstance(v, type(default)) else default
        except ValueError:
            return default

    def enabled(self):
        return [i for i in self._json("enabled", []) if i in BY_ID or i.startswith("c_")]

    def set_enabled(self, list_id, on):
        cur = [i for i in self.enabled() if i != list_id] + ([list_id] if on else [])
        self.prefs.setValue("filters/enabled", json.dumps(cur))

    def set_many(self, ids):
        self.prefs.setValue("filters/enabled", json.dumps(sorted(set(self.enabled()) | set(ids))))

    def custom(self):
        return [c for c in self._json("custom", []) if isinstance(c, dict) and "url" in c]

    def add_custom(self, url, name=""):
        url = (url or "").strip()
        if not re.match(r"^https?://[^\s/]+\.[^\s/]+", url):
            raise ValueError("A list address must start with http:// or https://")
        cur = [c for c in self.custom() if c["url"] != url] + [{"url": url, "name": name or url.split("//", 1)[1].split("/")[0]}]
        self.prefs.setValue("filters/custom", json.dumps(cur))
        self.set_enabled(list_id_for(url), True)
        return list_id_for(url)

    def remove_custom(self, url):
        self.prefs.setValue("filters/custom", json.dumps([c for c in self.custom() if c["url"] != url]))
        self.set_enabled(list_id_for(url), False)
        try:
            os.remove(self.path_for(list_id_for(url)))
        except OSError:
            pass

    def meta(self):
        try:
            with open(self.meta_file, encoding="utf-8") as f:
                m = json.load(f)
            return m if isinstance(m, dict) else {}
        except (OSError, ValueError):
            return {}

    def _save_meta(self, m):
        with open(self.meta_file, "w", encoding="utf-8") as f:
            json.dump(m, f)

    def path_for(self, list_id):
        return os.path.join(self.dir, list_id + ".txt")

    def url_for(self, list_id):
        if list_id in BY_ID:
            return BY_ID[list_id][4]
        return next((c["url"] for c in self.custom() if list_id_for(c["url"]) == list_id), "")

    def entries(self):
        """Everything the page shows: [{'id','group','name','provider','url','enabled','updated','count','error'}]"""
        en, meta, out = set(self.enabled()), self.meta(), []
        for i, g, n, p, u in CATALOG:
            m = meta.get(i, {})
            out.append({"id": i, "group": g, "name": n, "provider": p, "url": u, "enabled": i in en, "custom": False,
                        "updated": m.get("updated", 0), "count": m.get("count", 0), "error": m.get("error", "")})
        for c in self.custom():
            i, m = list_id_for(c["url"]), meta.get(list_id_for(c["url"]), {})
            out.append({"id": i, "group": "Your lists", "name": c["name"], "provider": c["url"], "url": c["url"], "enabled": i in en,
                        "custom": True, "updated": m.get("updated", 0), "count": m.get("count", 0), "error": m.get("error", "")})
        return out

    # ------------------------------------------------------------------------------- my own rules
    def my_filters(self):
        try:
            with open(self.mine_file, encoding="utf-8") as f:
                return f.read(2_000_000)
        except OSError:
            return ""

    def set_my_filters(self, text):
        with open(self.mine_file, "w", encoding="utf-8") as f:
            f.write(text)

    # ------------------------------------------------------------------------------ downloading
    def stale(self, max_days=STALE_DAYS, now=None):
        now = time.time() if now is None else now
        meta = self.meta()
        return [i for i in self.enabled() if not os.path.exists(self.path_for(i)) or now - meta.get(i, {}).get("updated", 0) > max_days * 86400]

    def update(self, ids=None, mode="direct", proxy_url=None, progress=None, urls=None):
        """Download lists (blocking - call from a thread). -> {id: ('ok', rule count) | ('error', text)}.
        From a thread pass `urls` ({id: address}, worked out on the main thread): settings are not read here then."""
        ids = list(ids) if ids is not None else self.enabled()
        urls = urls if urls is not None else {i: self.url_for(i) for i in ids}
        meta, report = self.meta(), {}
        for i in ids:
            url = urls.get(i, "")
            try:
                if not url:
                    raise ValueError("unknown list")
                text = trackdata.fetch_text(url, mode, proxy_url, 45, 48 * 1024 * 1024)
                head = text[:3000].lower()
                if re.match(r"\s*(<!doctype|<html|<\?xml|<head|<body)", head) or "</html>" in head or "<body" in head:
                    raise ValueError("that address did not contain a filter list (it returned a web page)")
                probe = adfilter.build([text])
                n = sum(probe.counts[k] for k in ("network", "exceptions", "cosmetic"))
                if n < 1:
                    raise ValueError("that address did not contain a filter list")
                tmp = self.path_for(i) + ".tmp"
                with open(tmp, "w", encoding="utf-8") as f:
                    f.write(text)
                os.replace(tmp, self.path_for(i))
                meta[i] = {"updated": time.time(), "count": n, "error": ""}
                report[i] = ("ok", n)
            except Exception as e:
                meta.setdefault(i, {})["error"] = str(e)[:160]
                report[i] = ("error", str(e)[:160])
            self._save_meta(meta)
            if progress:
                progress(i, report[i])
        return report

    # --------------------------------------------------------------------------------- engine
    def build_engine(self, enabled=None, mine=None):
        """The engine from the built-in rules, every enabled list that has been downloaded, and your own rules.
        From a thread pass `enabled` and `mine` (read on the main thread)."""
        texts = [BUILTIN]
        for i in (enabled if enabled is not None else self.enabled()):
            try:
                with open(self.path_for(i), encoding="utf-8", errors="replace") as f:
                    texts.append(f.read(64 * 1024 * 1024))
            except OSError:
                pass
        texts.append(mine if mine is not None else self.my_filters())
        return adfilter.build(texts)
