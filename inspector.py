"""Tracking and data inspector page (Qt): what the page you were just on talked to, who follows you across sites,
which cookies and site data are stored, your blocklists, and secure DNS."""
import time

from PyQt6.QtCore import Qt, QTimer, QUrl
from PyQt6.QtGui import QDesktopServices
from PyQt6.QtWebEngineCore import QWebEngineScript
from PyQt6.QtWidgets import (QAbstractItemView, QCheckBox, QComboBox, QHBoxLayout, QHeaderView, QInputDialog, QLabel,
                             QLineEdit, QListWidget, QListWidgetItem, QMessageBox, QPushButton, QTableWidget,
                             QTableWidgetItem, QTabWidget, QVBoxLayout, QWidget)

import anondata as ad
import anonmode
import trackdata as td

APP_WORLD = QWebEngineScript.ScriptWorldId.ApplicationWorld.value      # plain int for runJavaScript
ROLE = Qt.ItemDataRole.UserRole


def make_table(headers):
    t = QTableWidget(0, len(headers))
    t.setHorizontalHeaderLabels(headers)
    t.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
    t.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
    t.verticalHeader().setVisible(False)
    t.horizontalHeader().setStretchLastSection(True)
    t.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
    return t


def fill(table, rows, keys=None):
    """rows: list of lists of strings. keys: optional per-row value kept for the buttons."""
    table.setRowCount(len(rows))
    for r, row in enumerate(rows):
        for c, text in enumerate(row):
            it = QTableWidgetItem(str(text))
            if keys is not None:
                it.setData(ROLE, keys[r])
            table.setItem(r, c, it)


def buttons(layout, spec):
    row = QHBoxLayout()
    for text, fn in spec:
        b = QPushButton(text)
        b.clicked.connect(lambda _=False, f=fn: f())
        row.addWidget(b)
    row.addStretch(1)
    layout.addLayout(row)


def selected_keys(table):
    return [table.item(i.row(), 0).data(ROLE) for i in table.selectionModel().selectedRows()
            if table.item(i.row(), 0) is not None]


class InspectPage(QWidget):
    def __init__(self, browser):
        super().__init__()
        self.b = browser
        lay = QVBoxLayout(self)
        head = QLabel("Tracking and data")
        head.setStyleSheet("font-size:22px;font-weight:600;")
        lay.addWidget(head)
        self.tabs = QTabWidget()
        lay.addWidget(self.tabs, 1)
        self.build_site()
        self.build_trackers()
        self.build_cookies()
        self.build_data()
        self.build_lists()
        self.build_dns()
        self.tabs.currentChanged.connect(lambda _i: self.refresh())
        self.refresh()

    def refresh(self):
        [self.refresh_site, self.refresh_trackers, self.refresh_cookies, self.refresh_data,
         self.refresh_lists, self.refresh_dns][self.tabs.currentIndex()]()

    # ============================================================ 1. this site
    def build_site(self):
        w = QWidget()
        lay = QVBoxLayout(w)
        self.site_head = QLabel()
        self.site_head.setWordWrap(True)
        self.site_head.setTextFormat(Qt.TextFormat.RichText)
        lay.addWidget(self.site_head)
        self.site_tbl = make_table(["Third party", "Addresses contacted", "Type", "Requests", "Blocked"])
        lay.addWidget(self.site_tbl, 1)
        buttons(lay, (("Refresh", self.refresh_site), ("Block selected", lambda: self.block_selected(self.site_tbl)),
                      ("Privacy rules for this site…", self.site_rules)))
        self.tabs.addTab(w, "This site")

    def refresh_site(self):
        v = self.b.inspect_view()
        if not v or v.url().scheme() not in ("http", "https"):
            self.site_head.setText("Open a web page in another tab, then come back here and press <b>Refresh</b>.")
            fill(self.site_tbl, [])
            return
        host, p = v.url().host(), self.b.anon
        https = v.url().scheme() == "https"
        eff = ad.effective(host, p.sites, p.state, p.enabled)
        rule = ad.find_rule(host, p.sites)
        data = self.b.monitor.for_page(host)
        total, blocked = sum(e["n"] for e in data.values()), sum(e["blocked"] for e in data.values())
        if not p.enabled:
            anon = "Anonymous mode is OFF"
        else:
            anon = f"{sum(1 for k in ad.KEYS if eff[k])} of {len(ad.KEYS)} protections active here" + \
                   (" (this site has its own rule)" if rule else "")
        self.site_head.setText(
            f"<b>{host}</b><br>Connection: " +
            ("<span style='color:#0a7d2c'><b>encrypted (HTTPS)</b></span>" if https else
             "<span style='color:#c0262d'><b>NOT encrypted (HTTP)</b> - anyone on the network can read it</span>") +
            f"<br>Route: {self.b.proxy_label()}<br>Privacy: {anon}<br>"
            f"Third-party requests this page made: <b>{total}</b> to <b>{len(data)}</b> companies, "
            f"<b>{blocked}</b> blocked.")
        rows = sorted(data.items(), key=lambda kv: (-kv[1]["blocked"], -kv[1]["n"], kv[0]))
        fill(self.site_tbl, [[tp, ", ".join(sorted(e["hosts"]))[:120], td.CATEGORY_LABELS.get(e["cat"] or "unknown"),
                              e["n"], "yes" if e["blocked"] else "no"] for tp, e in rows], [tp for tp, _ in rows])

    def site_rules(self):
        v = self.b.inspect_view()
        if v:
            anonmode.SitePrivacyDialog(self.b, v.url().host()).exec()
            self.refresh_site()

    def block_selected(self, table):
        added = []
        for tp in selected_keys(table):
            if tp and self.b.lists.add_domain(tp):
                added.append(tp)
        if added:
            self.b.reload_lists()
            self.b.statusBar().showMessage("Now blocking: " + ", ".join(added) + " - reload pages to apply", 6000)
            self.refresh()

    # ============================================================ 2. trackers across sites
    def build_trackers(self):
        w = QWidget()
        lay = QVBoxLayout(w)
        self.trk_head = QLabel()
        self.trk_head.setWordWrap(True)
        lay.addWidget(self.trk_head)
        self.trk_tbl = make_table(["Third party", "Type", "Seen on", "Sites"])
        lay.addWidget(self.trk_tbl, 1)
        buttons(lay, (("Refresh", self.refresh_trackers), ("Block selected", lambda: self.block_selected(self.trk_tbl)),
                      ("Forget this data", self.clear_monitor)))
        self.tabs.addTab(w, "Trackers across sites")

    def refresh_trackers(self):
        rel = [r for r in self.b.monitor.across_sites() if r[2] or len(r[1]) >= 2]
        follow = [r for r in rel if len(r[1]) >= 2]
        self.trk_head.setText(
            f"This window has seen <b>{len(follow)}</b> third parties that appeared on <b>2 or more</b> of the sites you visited "
            "- the ones that can connect your visits together. (Kept in memory only; gone when the window closes.)")
        fill(self.trk_tbl, [[tp, td.CATEGORY_LABELS.get(cat or "unknown"), f"{len(pages)} site(s)",
                             ", ".join(sorted(pages))[:140]] for tp, pages, cat in rel[:300]], [r[0] for r in rel[:300]])

    def clear_monitor(self):
        self.b.monitor.clear()
        self.refresh()

    # ============================================================ 3. cookies
    def build_cookies(self):
        w = QWidget()
        lay = QVBoxLayout(w)
        row = QHBoxLayout()
        self.ck_site = QCheckBox("Only the site in my other tab")
        self.ck_site.toggled.connect(lambda _on: self.refresh_cookies())
        self.ck_find = QLineEdit()
        self.ck_find.setPlaceholderText("search domain or name")
        self.ck_find.textChanged.connect(lambda _t: self.refresh_cookies())
        row.addWidget(self.ck_site)
        row.addWidget(self.ck_find, 1)
        lay.addLayout(row)
        self.ck_info = QLabel()
        lay.addWidget(self.ck_info)
        self.ck_tbl = make_table(["Domain", "Name", "Path", "Secure", "HttpOnly", "Lifetime", "Size"])
        self.ck_tbl.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        lay.addWidget(self.ck_tbl, 1)
        buttons(lay, (("Refresh", self.refresh_cookies), ("Delete selected", self.delete_selected_cookies),
                      ("Delete all shown", self.delete_shown_cookies), ("Delete ALL cookies", self.delete_all_cookies)))
        self.tabs.addTab(w, "Cookies")

    def _cookie_rows(self):
        v = self.b.inspect_view()
        host = v.url().host().lower() if (v and self.ck_site.isChecked()) else None
        q = self.ck_find.text().strip().lower()
        rows = []
        for key, c in list(self.b.cookie_objs.items()):
            dom, path, name = key
            d = dom.lstrip(".").lower()
            nm = name.decode("latin-1")
            if host is not None and not (host == d or host.endswith("." + d)):
                continue
            if q and q not in d and q not in nm.lower():
                continue
            life = "session" if c.isSessionCookie() else c.expirationDate().toString("yyyy-MM-dd")
            rows.append((key, [dom, nm, path, "yes" if c.isSecure() else "no", "yes" if c.isHttpOnly() else "no",
                               life, f"{len(bytes(c.value()))} B"]))
        return sorted(rows, key=lambda r: (r[1][0], r[1][1]))

    def refresh_cookies(self):
        rows = self._cookie_rows()
        self.ck_info.setText(f"{len(rows)} cookie(s) shown, {len(self.b.cookie_objs)} in this window's profile "
                             "(values are never displayed).")
        fill(self.ck_tbl, [r[1] for r in rows], [r[0] for r in rows])

    def delete_selected_cookies(self):
        self.b.delete_cookies(selected_keys(self.ck_tbl))
        QTimer.singleShot(400, self.refresh_cookies)

    def delete_shown_cookies(self):
        self.b.delete_cookies([r[0] for r in self._cookie_rows()])
        QTimer.singleShot(400, self.refresh_cookies)

    def delete_all_cookies(self):
        if QMessageBox.question(self, "Delete all cookies", "Delete every cookie? You will be signed out of all sites."
                                ) == QMessageBox.StandardButton.Yes:
            self.b.delete_cookies(list(self.b.cookie_objs))
            QTimer.singleShot(400, self.refresh_cookies)

    # ============================================================ 4. site data
    def build_data(self):
        w = QWidget()
        lay = QVBoxLayout(w)
        self.data_head = QLabel()
        self.data_head.setWordWrap(True)
        self.data_head.setTextFormat(Qt.TextFormat.RichText)
        lay.addWidget(self.data_head)
        lay.addStretch(1)
        buttons(lay, (("Refresh", self.refresh_data), ("Clear this site's data…", self.clear_site_data)))
        self.tabs.addTab(w, "Site data")

    def _run(self, view, code, key, done, tries=40):
        """Run an async snippet in the isolated world and poll for the result it stores (promises are not awaited)."""
        page = view.page()
        page.runJavaScript(f"window.{key} = undefined; {code}", APP_WORLD)

        def poll(n=tries):
            def got(v):
                if v is not None:
                    done(v)
                elif n > 0:
                    QTimer.singleShot(100, lambda: poll(n - 1))
                else:
                    done(None)
            page.runJavaScript(f"window.{key}", APP_WORLD, got)
        QTimer.singleShot(100, poll)

    def refresh_data(self):
        v = self.b.inspect_view()
        if not v or v.url().scheme() not in ("http", "https"):
            self.data_head.setText("Open a web page in another tab, then press <b>Refresh</b>.")
            return
        host = v.url().host()
        self.data_head.setText(f"<b>{host}</b><br>Reading stored data...")
        code = """(async () => { const o = {};
          try { o.local = localStorage.length; let b = 0; for (let i = 0; i < localStorage.length; i++) { const k = localStorage.key(i); b += k.length + (localStorage.getItem(k) || '').length; } o.localBytes = b; } catch (e) { o.local = -1; }
          try { o.session = sessionStorage.length; } catch (e) { o.session = -1; }
          try { o.idb = indexedDB.databases ? (await indexedDB.databases()).map(d => d.name) : []; } catch (e) { o.idb = []; }
          try { o.caches = (await caches.keys()).length; } catch (e) { o.caches = 0; }
          try { o.sw = (await navigator.serviceWorker.getRegistrations()).length; } catch (e) { o.sw = 0; }
          window.__sbSiteData = o; })()"""

        def done(o):
            ck = sum(1 for (dom, _p, _n) in self.b.cookie_objs
                     if host.lower() == dom.lstrip(".").lower() or host.lower().endswith("." + dom.lstrip(".").lower()))
            if not o:
                self.data_head.setText(f"<b>{host}</b><br>Could not read this page's storage.")
                return
            self.data_head.setText(
                f"<b>{host}</b><br>Cookies: <b>{ck}</b><br>localStorage: <b>{o.get('local', 0)}</b> item(s), "
                f"about {o.get('localBytes', 0)} characters<br>sessionStorage: <b>{o.get('session', 0)}</b> item(s)<br>"
                f"IndexedDB databases: <b>{len(o.get('idb', []))}</b> {', '.join(map(str, o.get('idb', [])))[:100]}<br>"
                f"Cache storage: <b>{o.get('caches', 0)}</b><br>Service workers: <b>{o.get('sw', 0)}</b>")
        self._run(v, code, "__sbSiteData", done)

    def clear_site_data(self):
        v = self.b.inspect_view()
        if not v or v.url().scheme() not in ("http", "https"):
            return
        host = v.url().host()
        if QMessageBox.question(self, "Clear site data", f"Delete cookies, localStorage, sessionStorage, IndexedDB, caches "
                                f"and service workers of {host}?\n\nYou will be signed out of this site."
                                ) != QMessageBox.StandardButton.Yes:
            return
        code = """(async () => { try { localStorage.clear(); } catch (e) {} try { sessionStorage.clear(); } catch (e) {}
          try { if (indexedDB.databases) for (const d of await indexedDB.databases()) indexedDB.deleteDatabase(d.name); } catch (e) {}
          try { for (const k of await caches.keys()) await caches.delete(k); } catch (e) {}
          try { for (const r of await navigator.serviceWorker.getRegistrations()) await r.unregister(); } catch (e) {}
          window.__sbCleared = true; })()"""
        h = host.lower()
        self.b.delete_cookies([k for k in list(self.b.cookie_objs)
                               if h == k[0].lstrip(".").lower() or h.endswith("." + k[0].lstrip(".").lower())])
        self._run(v, code, "__sbCleared", lambda _r: (self.refresh_data(), self.b.statusBar().showMessage(
            f"Site data of {host} cleared", 5000)))

    # ============================================================ 5. blocklists
    def build_lists(self):
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.addWidget(QLabel("What to block:"))
        self.cat_boxes = {}
        for cat in td.CATS:
            cb = QCheckBox()
            cb.setToolTip(td.CATEGORY_TIPS[cat])
            cb.toggled.connect(lambda on, c=cat: self.set_category(c, on))
            lay.addWidget(cb)
            tip = QLabel(td.CATEGORY_TIPS[cat])
            tip.setWordWrap(True)
            tip.setStyleSheet("color:palette(mid);margin-left:22px;")
            lay.addWidget(tip)
            self.cat_boxes[cat] = cb
        note = QLabel("The master switch is Options > Block ads and trackers. Per-site exceptions: Privacy > Privacy for this site.")
        note.setWordWrap(True)
        lay.addWidget(note)
        lay.addWidget(QLabel("Your lists (drop *.txt / *.hosts files into the lists folder, or add a web address):"))
        self.src_list = QListWidget()
        self.src_list.setMaximumHeight(110)
        lay.addWidget(self.src_list)
        buttons(lay, (("Add list from web address…", self.add_source), ("Update web lists now", self.update_now),
                      ("Remove selected web list", self.remove_source), ("Open lists folder",
                       lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(self.b.lists.dir))), ("Reload", self.reload)))
        self.auto = QCheckBox("Update web lists automatically once a day (contacts the list's website; never used with a SOCKS5/Tor proxy)")
        self.auto.toggled.connect(lambda on: self.b.prefs.setValue("trackers/auto_update", bool(on)))
        lay.addWidget(self.auto)
        self.list_status = QLabel()
        self.list_status.setWordWrap(True)
        lay.addWidget(self.list_status)
        row = QHBoxLayout()
        self.dom_edit = QLineEdit()
        self.dom_edit.setPlaceholderText("block a domain, e.g. ads.example.com")
        self.dom_edit.returnPressed.connect(self.add_domain)
        row.addWidget(self.dom_edit, 1)
        b = QPushButton("Block this domain")
        b.clicked.connect(lambda: self.add_domain())
        row.addWidget(b)
        lay.addLayout(row)
        self.my_list = QListWidget()
        self.my_list.setMaximumHeight(90)
        lay.addWidget(self.my_list)
        buttons(lay, (("Unblock selected domain", self.remove_domain),))
        self.tabs.addTab(w, "Blocklists")
        self.b.lists_updated.connect(self.on_lists_updated)

    def refresh_lists(self):
        counts = self.b.trackers.counts()
        for cat, cb in self.cat_boxes.items():
            cb.blockSignals(True)
            cb.setText(f"{td.CATEGORY_LABELS[cat]}  ({counts[cat]} domains)")
            cb.setChecked(self.b.trackers.on[cat])
            cb.blockSignals(False)
        self.auto.blockSignals(True)
        self.auto.setChecked(self.b.prefs.value("trackers/auto_update", False, type=bool))
        self.auto.blockSignals(False)
        self.src_list.clear()
        web = {s["file"]: s for s in self.b.lists.sources()}
        for name, n in self.b.list_info:
            s = web.get(name)
            if name == "my_domains.txt":
                continue
            text = f"{s['name']}  -  {s['url']}  -  {n} domains  -  " + \
                   (time.strftime("updated %Y-%m-%d %H:%M", time.localtime(s["updated"])) if s["updated"] else "never updated") \
                if s else f"{name}  -  {n} domains  (file)"
            it = QListWidgetItem(text)
            it.setData(ROLE, s["url"] if s else None)
            self.src_list.addItem(it)
        for s in self.b.lists.sources():                         # added but not downloaded yet
            if not any(s["file"] == n for n, _c in self.b.list_info):
                it = QListWidgetItem(f"{s['name']}  -  {s['url']}  -  not downloaded yet")
                it.setData(ROLE, s["url"])
                self.src_list.addItem(it)
        self.my_list.clear()
        self.my_list.addItems(self.b.lists.my_domains())

    def set_category(self, cat, on):
        self.b.prefs.setValue("trackers/" + cat, bool(on))
        self.b.apply_tracker_settings()
        self.refresh_lists()

    def add_source(self):
        url, ok = QInputDialog.getText(self, "Add a blocklist", "Web address of a hosts file / domain list / Adblock list:")
        if ok and url.strip():
            try:
                self.b.lists.add_source(url.strip())
            except ValueError as e:
                QMessageBox.warning(self, "Blocklist", str(e))
                return
            self.update_now()

    def update_now(self):
        self.list_status.setText("Downloading lists...")
        self.b.update_lists_async(force=True)

    def on_lists_updated(self, msg):
        self.list_status.setText(msg)
        if self.tabs.currentIndex() == 4:
            self.refresh_lists()

    def remove_source(self):
        it = self.src_list.currentItem()
        url = it.data(ROLE) if it else None
        if url:
            self.b.lists.remove_source(url)
            self.reload()

    def reload(self):
        self.b.reload_lists()
        self.refresh_lists()

    def add_domain(self):
        d = self.b.lists.add_domain(self.dom_edit.text())
        if d is None:
            self.list_status.setText("That is not a valid domain name.")
            return
        self.dom_edit.clear()
        self.reload()
        self.list_status.setText(f"Blocking {d} - reload pages to apply.")

    def remove_domain(self):
        it = self.my_list.currentItem()
        if it:
            self.b.lists.remove_domain(it.text())
            self.reload()

    # ============================================================ 6. secure DNS
    def build_dns(self):
        w = QWidget()
        lay = QVBoxLayout(w)
        info = QLabel("Secure DNS (DNS-over-HTTPS) encrypts the lookups that turn website names into addresses, so your network "
                      "cannot read or tamper with them. <b>Experimental.</b> It is applied when the browser starts, in "
                      "'automatic' mode: if the secure resolver cannot be reached, normal DNS is used so you never go offline. "
                      "It does <b>not</b> hide which sites you visit from the resolver you pick, and with a VPN / proxy set it is "
                      "not used (the proxy resolves names itself - with Tor, nothing leaks).")
        info.setWordWrap(True)
        info.setTextFormat(Qt.TextFormat.RichText)
        lay.addWidget(info)
        self.dns_combo = QComboBox()
        self.dns_combo.addItem("Off (use the system's DNS)", "off")
        for k, (label, _u) in ad.DOH_PROVIDERS.items():
            self.dns_combo.addItem(label, k)
        lay.addWidget(self.dns_combo)
        self.dns_custom = QLineEdit()
        self.dns_custom.setPlaceholderText("https://your-resolver.example/dns-query")
        lay.addWidget(self.dns_custom)
        self.dns_status = QLabel()
        self.dns_status.setWordWrap(True)
        lay.addWidget(self.dns_status)
        lay.addStretch(1)
        buttons(lay, (("Save (applies after restart)", self.save_dns),
                      ("Verify with Cloudflare's checker (opens a tab)", lambda: self.b.add_tab(QUrl("https://1.1.1.1/help")))))
        self.tabs.addTab(w, "Secure DNS")

    def refresh_dns(self):
        prov = str(self.b.prefs.value("dns/provider", "off"))
        self.dns_combo.setCurrentIndex(max(0, self.dns_combo.findData(prov)))
        self.dns_custom.setText(str(self.b.prefs.value("dns/custom", "")))
        self.dns_status.setText(
            "Currently saved: " + (ad.doh_template(self.b.prefs) or "off") +
            ("  -  active this run: " + ("yes" if self.b.doh_active else "no (restart needed, or a proxy is set)")))

    def save_dns(self):
        self.b.prefs.setValue("dns/provider", self.dns_combo.currentData())
        self.b.prefs.setValue("dns/custom", self.dns_custom.text().strip())
        if self.dns_combo.currentData() == "custom" and not self.dns_custom.text().strip().startswith("https://"):
            QMessageBox.warning(self, "Secure DNS", "A custom resolver address must start with https://")
        self.refresh_dns()
        self.b.statusBar().showMessage("Secure DNS saved - restart the browser to apply, then use Verify", 8000)
