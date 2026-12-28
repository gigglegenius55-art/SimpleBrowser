"""Content filtering ('Shields') for Simple Browser - the Qt side.

  ShieldsManager  applies the filter engine to every request, hides ad boxes inside pages, blocks pages that send you somewhere
                  you did not ask to go (forced redirects), blocks pop-ups nobody clicked for, skips click-tracker pages,
                  turns AMP pages into the real page, and keeps the filter lists up to date.
  GestureTracker  remembers when you last clicked / pressed a key in each tab (that is what 'you asked for it' means)
  ContentPage     the Content filtering settings page (filter lists like Brave's, your own lists and rules, privacy switches)
"""
import json
import threading
import time
from urllib.parse import urlsplit

from PyQt6.QtCore import QEvent, QObject, Qt, QTimer, QUrl, pyqtSignal
from PyQt6.QtWebEngineCore import QWebEngineScript, QWebEngineUrlRequestInfo
from PyQt6.QtWebEngineWidgets import QWebEngineView
from PyQt6.QtWidgets import (QApplication, QCheckBox, QComboBox, QHBoxLayout, QLabel, QLineEdit, QListWidget, QListWidgetItem,
                             QMessageBox, QPlainTextEdit, QPushButton, QScrollArea, QVBoxLayout, QWidget)

import adfilter
import anondata
import filterlists
import guarddata
import privdata
import trackdata

MAIN_FRAME = QWebEngineUrlRequestInfo.ResourceType.ResourceTypeMainFrame
DEFAULTS = {"mode": "standard", "cosmetic": True, "redirects": True, "popups": "standard", "debounce": True, "deamp": True,
            "dnt": True, "auto_update": True}
BOOLS = ("cosmetic", "redirects", "debounce", "deamp", "dnt", "auto_update")


class GestureTracker(QObject):
    """App-wide: every click / key press / touch inside a tab stamps that tab with the time."""
    TYPES = {QEvent.Type.MouseButtonPress, QEvent.Type.MouseButtonDblClick, QEvent.Type.KeyPress, QEvent.Type.TouchBegin}

    def eventFilter(self, obj, ev):
        if ev.type() in self.TYPES:
            w = obj
            for _ in range(10):
                if isinstance(w, QWebEngineView):
                    w.last_gesture = time.time()
                    break
                w = w.parent() if isinstance(w, QObject) else None
                if w is None:
                    break
        return False


class ShieldsManager(QObject):
    engine_changed = pyqtSignal()
    status = pyqtSignal(str)
    shield_event = pyqtSignal(object, str, str, str)          # view, 'redirect' | 'popup', address, reason
    close_view = pyqtSignal(object)                    # a blocked pop-up tab to close
    settings_changed = pyqtSignal()
    progress = pyqtSignal(str, str, str)
    done = pyqtSignal(dict)
    built = pyqtSignal(object)

    def __init__(self, prefs, data_dir):
        super().__init__()
        import os
        self.prefs = prefs
        self.dir = data_dir
        self.lists = filterlists.FilterLists(os.path.join(data_dir, "filterlists"), prefs)
        self.engine = adfilter.build([filterlists.BUILTIN])          # works at once; the full engine replaces it when built
        self.counts, self.s, self.redirect_allow, self.debounce_rules = {}, dict(DEFAULTS), [], []
        self.net_provider = lambda: ("direct", None, "")             # the browser says how downloads may travel
        self.updating = False
        if not prefs.value("shields/initialized", False, type=bool):  # first run: the standard set of lists, downloaded soon
            self.lists.set_many(filterlists.RECOMMENDED)
            prefs.setValue("shields/initialized", True)
        try:
            with open(os.path.join(data_dir, "debounce.json"), encoding="utf-8") as f:
                self.debounce_rules = privdata.parse_user_rules(f.read())
        except OSError:
            pass
        self.refresh_settings()
        self.built.connect(self._on_built)
        self.done.connect(self._on_done)
        self.gestures = GestureTracker(self)
        QApplication.instance().installEventFilter(self.gestures)
        QTimer.singleShot(300, self.rebuild)
        QTimer.singleShot(25000, self.auto_tick)
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.auto_tick)
        self.timer.start(6 * 3600 * 1000)

    # ------------------------------------------------------------------------------ settings
    def refresh_settings(self):
        p, s = self.prefs, {}
        mode = str(p.value("shields/mode", DEFAULTS["mode"]))
        s["mode"] = mode if mode in ("off", "standard", "aggressive") else "standard"
        pop = str(p.value("shields/popups", DEFAULTS["popups"]))
        s["popups"] = pop if pop in ("off", "standard", "strict") else "standard"
        for k in BOOLS:
            s[k] = p.value("shields/" + k, DEFAULTS[k], type=bool)
        try:
            ra = json.loads(str(p.value("shields/redirect_allow", "[]")) or "[]")
            self.redirect_allow = [h for h in ra if isinstance(h, str)] if isinstance(ra, list) else []
        except ValueError:
            self.redirect_allow = []
        self.s = s                                                     # replaced as a whole: the network thread reads it

    def set(self, key, value):
        self.prefs.setValue("shields/" + key, value)
        self.refresh_settings()
        self.settings_changed.emit()

    def allow_redirects_for(self, host):
        h = anondata.site_key(host)
        if h and h not in self.redirect_allow:
            self.prefs.setValue("shields/redirect_allow", json.dumps(self.redirect_allow + [h]))
            self.refresh_settings()
            self.settings_changed.emit()

    # ------------------------------------------------------------------------- the engine
    def rebuild(self):
        enabled, mine, lists = self.lists.enabled(), self.lists.my_filters(), self.lists

        def work():
            try:
                eng = lists.build_engine(enabled, mine)
            except Exception:
                eng = None
            self.built.emit(eng)
        threading.Thread(target=work, daemon=True).start()

    def _on_built(self, eng):
        if eng is not None:
            self.engine = eng
            self.engine_changed.emit()

    def update_async(self, ids=None):
        mode, purl, why = self.net_provider()
        if mode is None:
            self.status.emit(why)
            return
        ids = list(ids) if ids is not None else self.lists.enabled()
        if not ids:
            self.status.emit("No filter lists are switched on.")
            return
        urls, lists = {i: self.lists.url_for(i) for i in ids}, self.lists
        self.updating = True
        self.status.emit(f"Downloading {len(ids)} filter list(s)...")

        def work():
            rep = lists.update(ids, mode, purl, lambda i, r: self.progress.emit(i, r[0], str(r[1])), urls)
            self.done.emit(rep)
        threading.Thread(target=work, daemon=True).start()

    def _on_done(self, rep):
        self.updating = False
        ok = sum(1 for v in rep.values() if v[0] == "ok")
        bad = [f"{k}: {v[1]}" for k, v in rep.items() if v[0] != "ok"]
        self.prefs.setValue("shields/last_update", time.time())
        self.status.emit(f"{ok} list(s) updated" + (f", {len(bad)} failed - {bad[0]}" if bad else "") + ".")
        self.rebuild()

    def auto_tick(self):
        if self.s["auto_update"] and self.s["mode"] != "off" and not self.updating:
            stale = self.lists.stale()
            if stale:
                self.update_async(stale)

    # ---------------------------------------------------------- the network side (any thread)
    def hit(self, page):
        self.counts[page] = self.counts.get(page, 0) + 1

    def count(self, host):
        return self.counts.get((host or "").lower(), 0)

    def intercept(self, info, page_host, active):
        """Called for every request by the ad blocker. True = handled (blocked or redirected)."""
        try:
            url = info.requestUrl()
            scheme = url.scheme().lower()
            if scheme not in ("http", "https", "ws", "wss"):
                return False
            host = url.host().lower()
            if not host or host.endswith(".sb.invalid"):
                return False
            s = self.s
            main = info.resourceType() == MAIN_FRAME
            u = None
            if main:
                self.counts[host] = 0                                  # a new page: start counting again
                if active and s["mode"] != "off":
                    u = url.toString(QUrl.ComponentFormattingOption.FullyEncoded)
                    target = (privdata.deamp_url(u) if s["deamp"] else None) or \
                             (privdata.debounce_chain(u, self.debounce_rules) if s["debounce"] else None)
                    if not target:
                        target = self.engine.removeparam(u, host, "document", False)
                    if target and target != u:
                        info.redirect(QUrl(target))
                        return True
            if s["dnt"] and not anondata.is_local(host):
                info.setHttpHeader(b"DNT", b"1")
                info.setHttpHeader(b"Sec-GPC", b"1")
            if not active or s["mode"] == "off":
                return False
            page = page_host or host
            eng = self.engine
            if eng.page_allowlisted(page):
                return False
            if u is None:
                u = url.toString(QUrl.ComponentFormattingOption.FullyEncoded)
            rtype = adfilter.RTYPE_NAMES.get(info.resourceType().name, "other")
            third = adfilter.is_third_party(page, host)
            decision, _rule = eng.check(u, page, rtype, third)
            if decision == "block" or (s["mode"] == "aggressive" and third and not main and adfilter.AGGRESSIVE_HOST.search(host)):
                self.hit(page)
                info.block(True)
                return True
        except Exception:
            pass
        return False

    # ----------------------------------------------------------------- the page side (UI thread)
    def on_navigation(self, view, url, nav_type, active=True):
        """Main-frame navigation of a tab. False = block it."""
        s = self.s
        if url.scheme() not in ("http", "https"):
            return True
        u = url.toString()
        info = getattr(view, "opener_info", None)
        if info is not None and not info["done"]:                      # the first address a pop-up tab tries to open
            info["done"] = True
            opener = info["view"]
            oh, th = opener.url().host().lower(), url.host().lower()
            same = trackdata.registrable(oh) == trackdata.registrable(th)
            rule = False
            if s["mode"] != "off" and active:
                rule = self.engine.check(u, oh, "popup", not same)[0] == "block"
            decision, why = guarddata.popup_decision(info["age"], same, rule, s["popups"])
            if decision == "block":
                self.popup_blocked(opener, view, u, why)
                return False
        elif s["redirects"]:
            if u in view.redirect_once:
                view.redirect_once.discard(u)
            else:
                decision, why = guarddata.redirect_decision(view.url().toString(), u, nav_type.name, view.gesture_age(),
                                                            self.redirect_allow, True)
                if decision == "block":
                    view.redirects_blocked.append(u)
                    self.shield_event.emit(view, "redirect", u, why)
                    return False
        self.update_cosmetic(view, url.host(), active)
        return True

    def allow_new_window(self, view):
        """A page asks for a new tab / window. False = refuse it (nobody clicked)."""
        if self.s["popups"] == "off":
            return True
        decision, why = guarddata.popup_decision(view.gesture_age(), True, False, self.s["popups"])
        if decision == "block":
            self.popup_blocked(view, None, "", why)
            return False
        return True

    def popup_blocked(self, opener, child, url, why):
        opener.popups_blocked.append(url or why)
        self.shield_event.emit(opener, "popup", url, why)
        if child is not None:
            QTimer.singleShot(0, lambda: self.close_view.emit(child))

    def update_cosmetic(self, view, host, active=True):
        """Give the tab the style sheet that hides this site's ad boxes (replaced for every new page)."""
        scripts = view.page().scripts()
        old = getattr(view, "cosmetic_script", None)
        if old is not None:
            scripts.remove(old)
            view.cosmetic_script = None
        if not (self.s["cosmetic"] and self.s["mode"] != "off" and active):
            return
        css = self.engine.cosmetic_css((host or "").lower())
        if not css:
            return
        sc = QWebEngineScript()
        sc.setName("Cosmetic")
        sc.setSourceCode("(function(){var css=" + json.dumps(css) + ";function add(){var s=document.createElement('style');"
                         "s.setAttribute('data-sb-cosmetic','');s.textContent=css;(document.head||document.documentElement).appendChild(s);}"
                         "if(document.documentElement){add();}else{new MutationObserver(function(m,o){if(document.documentElement)"
                         "{o.disconnect();add();}}).observe(document,{childList:true});}})();")
        sc.setInjectionPoint(QWebEngineScript.InjectionPoint.DocumentCreation)
        sc.setWorldId(QWebEngineScript.ScriptWorldId.ApplicationWorld)
        sc.setRunsOnSubFrames(True)
        scripts.insert(sc)
        view.cosmetic_script = sc

    def summary(self, view):
        """(ads/trackers blocked, redirects blocked, pop-ups blocked) for the page in this tab."""
        return self.count(view.url().host()), len(view.redirects_blocked), len(view.popups_blocked)


# ======================================================================================== the page
class ContentPage(QWidget):
    def __init__(self, browser):
        super().__init__()
        self.b, self.m = browser, browser.shields
        self._loading = False
        outer = QVBoxLayout(self)
        head = QLabel("Content filtering")
        head.setStyleSheet("font-size:22px;font-weight:600;")
        outer.addWidget(head)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        inner = QWidget()
        lay = QVBoxLayout(inner)
        scroll.setWidget(inner)
        outer.addWidget(scroll, 1)

        def label(text, bold=False, wrap=True):
            l = QLabel(text)
            l.setWordWrap(wrap)
            if bold:
                l.setStyleSheet("font-weight:600;margin-top:10px;")
            lay.addWidget(l)
            return l

        label("Ads, redirects and pop-ups", True)
        row = QHBoxLayout()
        row.addWidget(QLabel("Block ads and trackers:"))
        self.mode = QComboBox()
        for k, t in (("off", "Off"), ("standard", "Standard - your filter lists"), ("aggressive", "Aggressive - also third-party ad-looking addresses")):
            self.mode.addItem(t, k)
        self.mode.currentIndexChanged.connect(self.on_mode)
        row.addWidget(self.mode, 1)
        lay.addLayout(row)
        self.cb = {}
        for key, text in (("cosmetic", "Hide ad boxes inside pages (element hiding)"),
                          ("redirects", "Block redirects: a page may not send you to another site unless you clicked"),
                          ("debounce", "Skip tracking redirect pages (links from Google, Facebook, YouTube ... go straight to the site)"),
                          ("deamp", "Auto-redirect AMP pages to the publisher's real page")):
            cb = QCheckBox(text)
            cb.toggled.connect(lambda on, k=key: None if self._loading else self.m.set(k, bool(on)))
            lay.addWidget(cb)
            self.cb[key] = cb
        row = QHBoxLayout()
        row.addWidget(QLabel("Block pop-ups and new windows:"))
        self.pop = QComboBox()
        for k, t in (("off", "Off"), ("standard", "Standard - only when you clicked"), ("strict", "Strict - never other sites' windows")):
            self.pop.addItem(t, k)
        self.pop.currentIndexChanged.connect(lambda _i: None if self._loading else self.m.set("popups", self.pop.currentData()))
        row.addWidget(self.pop, 1)
        lay.addLayout(row)
        self.stats = label("")

        label("Filter lists", True)
        self.auto = QCheckBox("Download and update the lists I switched on automatically (contacts the list's website; never used with a SOCKS5 / Tor proxy)")
        self.auto.toggled.connect(lambda on: None if self._loading else self.m.set("auto_update", bool(on)))
        lay.addWidget(self.auto)
        self.lst = QListWidget()
        self.lst.setMinimumHeight(330)
        self.lst.itemChanged.connect(self.on_item)
        lay.addWidget(self.lst)
        row = QHBoxLayout()
        for text, fn in (("Update lists", lambda: self.m.update_async()), ("Switch on the recommended set", self.recommended),
                         ("Remove selected custom list", self.remove_custom)):
            b = QPushButton(text)
            b.clicked.connect(lambda _=False, f=fn: f())
            row.addWidget(b)
        row.addStretch(1)
        lay.addLayout(row)
        self.status = label("")

        label("Add custom filter lists", True)
        label("Only add lists from people you trust. Adding one downloads it from its web address, which tells that site your IP address.")
        row = QHBoxLayout()
        self.url = QLineEdit()
        self.url.setPlaceholderText("Enter filter list URL")
        self.url.returnPressed.connect(self.add_custom)
        row.addWidget(self.url, 1)
        b = QPushButton("Add")
        b.clicked.connect(lambda: self.add_custom())
        row.addWidget(b)
        lay.addLayout(row)

        label("My filters", True)
        label("Your own rules, one per line: ||ads.example.com^   or   example.com##.banner   (lines starting with ! are comments).")
        self.mine = QPlainTextEdit()
        self.mine.setMaximumHeight(110)
        lay.addWidget(self.mine)
        b = QPushButton("Save my filters")
        b.clicked.connect(self.save_mine)
        lay.addWidget(b, alignment=Qt.AlignmentFlag.AlignLeft)

        label("Privacy", True)
        self.pv = {}
        for key, text in (("dnt", "Send a 'Do Not Track' request (and Global Privacy Control) with your browsing traffic. Sites decide whether to respect it."),):
            cb = QCheckBox(text)
            cb.toggled.connect(lambda on, k=key: None if self._loading else self.m.set(k, bool(on)))
            lay.addWidget(cb)
            self.cb[key] = cb
        row = QHBoxLayout()
        row.addWidget(QLabel("WebRTC IP handling policy (applies after a restart):"))
        self.rtc = QComboBox()
        for k, t in privdata.WEBRTC_POLICIES:
            self.rtc.addItem(t, k)
        self.rtc.currentIndexChanged.connect(lambda _i: None if self._loading else (
            self.m.prefs.setValue("privacy/webrtc_policy", self.rtc.currentData()),
            self.status.setText("WebRTC policy saved - restart the browser to apply it.")))
        row.addWidget(self.rtc, 1)
        lay.addLayout(row)
        row = QHBoxLayout()
        row.addWidget(QLabel("Local history retention (how long your browsing history is kept):"))
        self.ret = QComboBox()
        for t, d in privdata.RETENTION:
            self.ret.addItem(t, d)
        self.ret.currentIndexChanged.connect(self.on_retention)
        row.addWidget(self.ret, 1)
        lay.addLayout(row)
        self.recall = QCheckBox("Block Microsoft Recall: keep this browser's windows out of Windows screenshots and screen recordings "
                                "(they look black to screen recorders and screen sharing too; needs Windows 10 2004 or newer)")
        self.recall.toggled.connect(lambda on: None if self._loading else (self.m.prefs.setValue("privacy/recall", bool(on)), self.b.apply_recall()))
        lay.addWidget(self.recall)
        label("Use Google services for push messaging: not applicable - this browser's engine has no Google push messaging, so nothing is sent.")
        lay.addStretch(1)

        self.m.status.connect(self.status.setText)
        self.m.progress.connect(lambda i, r, t: self.refresh_lists())
        self.m.done.connect(lambda _r: self.refresh_lists())
        self.m.engine_changed.connect(self.refresh_stats)
        self.refresh()

    # ------------------------------------------------------------------------------ display
    def refresh(self):
        self._loading = True
        s = self.m.s
        self.mode.setCurrentIndex(max(0, self.mode.findData(s["mode"])))
        self.pop.setCurrentIndex(max(0, self.pop.findData(s["popups"])))
        for k, cb in self.cb.items():
            cb.setChecked(s[k])
        self.auto.setChecked(s["auto_update"])
        self.rtc.setCurrentIndex(max(0, self.rtc.findData(str(self.m.prefs.value("privacy/webrtc_policy", "default")))))
        try:
            days = int(self.m.prefs.value("privacy/retention_days", 0))
        except (TypeError, ValueError):
            days = 0
        self.ret.setCurrentIndex(max(0, self.ret.findData(days)))
        self.recall.setChecked(self.m.prefs.value("privacy/recall", False, type=bool))
        self.mine.setPlainText(self.m.lists.my_filters())
        self._loading = False
        self.refresh_lists()
        self.refresh_stats()

    def refresh_stats(self):
        c = self.m.engine.counts
        self.stats.setText(f"Filtering engine: {c['network']:,} blocking rules, {c['exceptions']:,} exceptions, {c['cosmetic']:,} "
                           f"page-hiding rules loaded ({c['skipped']:,} lines use features this browser does not support and are ignored).")

    def refresh_lists(self):
        self._loading = True
        cur = self.lst.currentItem().data(Qt.ItemDataRole.UserRole) if self.lst.currentItem() else None
        self.lst.clear()
        group = None
        for e in self.m.lists.entries():
            if e["group"] != group:
                group = e["group"]
                h = QListWidgetItem(group)
                f = h.font()
                f.setBold(True)
                h.setFont(f)
                h.setFlags(Qt.ItemFlag.NoItemFlags)
                self.lst.addItem(h)
            state = ("  -  WARNING: " + e["error"]) if e["error"] else (
                f"  -  {e['count']:,} rules, updated {time.strftime('%Y-%m-%d', time.localtime(e['updated']))}" if e["updated"] else
                ("  -  not downloaded yet" if e["enabled"] else ""))
            it = QListWidgetItem(f"{e['name']}   ({e['provider']}){state}")
            it.setFlags(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable | Qt.ItemFlag.ItemIsUserCheckable)
            it.setCheckState(Qt.CheckState.Checked if e["enabled"] else Qt.CheckState.Unchecked)
            it.setData(Qt.ItemDataRole.UserRole, e["id"])
            it.setData(Qt.ItemDataRole.UserRole + 1, e["custom"])
            self.lst.addItem(it)
            if e["id"] == cur:
                self.lst.setCurrentItem(it)
        self._loading = False

    # ------------------------------------------------------------------------------- actions
    def on_mode(self, _i):
        if not self._loading:
            self.b.set_shields_mode(self.mode.currentData())

    def on_item(self, item):
        if self._loading:
            return
        lid, on = item.data(Qt.ItemDataRole.UserRole), item.checkState() == Qt.CheckState.Checked
        if lid is None:
            return
        self.m.lists.set_enabled(lid, on)
        if on and not __import__("os").path.exists(self.m.lists.path_for(lid)):
            self.m.update_async([lid])
        else:
            self.m.rebuild()
        self.refresh_lists()

    def recommended(self):
        self.m.lists.set_many(filterlists.RECOMMENDED)
        self.refresh_lists()
        self.m.update_async(filterlists.RECOMMENDED)

    def add_custom(self):
        try:
            lid = self.m.lists.add_custom(self.url.text())
        except ValueError as e:
            self.status.setText(str(e))
            return
        self.url.clear()
        self.refresh_lists()
        self.m.update_async([lid])

    def remove_custom(self):
        it = self.lst.currentItem()
        if it is not None and it.data(Qt.ItemDataRole.UserRole + 1):
            e = next((x for x in self.m.lists.entries() if x["id"] == it.data(Qt.ItemDataRole.UserRole)), None)
            if e:
                self.m.lists.remove_custom(e["url"])
                self.m.rebuild()
                self.refresh_lists()

    def save_mine(self):
        self.m.lists.set_my_filters(self.mine.toPlainText())
        self.m.rebuild()
        self.status.setText("Your filters were saved.")

    def on_retention(self, _i):
        if self._loading:
            return
        days = self.ret.currentData()
        if days and QMessageBox.question(self, "History retention", f"Delete browsing history older than {self.ret.currentText()} now, "
                                         "and keep doing so?") != QMessageBox.StandardButton.Yes:
            self.refresh()
            return
        self.m.prefs.setValue("privacy/retention_days", int(days))
        self.b.prune_history()
