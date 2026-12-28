"""Anonymous Mode for Simple Browser - the Qt side (policy used by the request interceptor, and the dashboard).

What it does: it hides what your BROWSER reveals about itself (fingerprint), stops cross-site tracking, and
closes the common IP leaks (WebRTC). What it cannot do: hide your IP address by itself - that needs a VPN or
proxy (VPN / Proxy menu). The dashboard says so, always.
"""
import json
import random
import secrets

from PyQt6.QtCore import QUrl, Qt
from PyQt6.QtWebEngineCore import QWebEngineUrlRequestInfo
from PyQt6.QtWidgets import (QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFrame, QHBoxLayout, QLabel, QLineEdit,
                             QListWidget, QListWidgetItem, QPushButton, QScrollArea, QVBoxLayout, QWidget)

import anondata as ad
import trackdata

NET_KEYS = ["third_party_cookies", "tracking_params", "https_only", "dnt", "ua_string", "require_proxy"]
MAIN_FRAME = QWebEngineUrlRequestInfo.ResourceType.ResourceTypeMainFrame
API_NAMES = {"canvas": "canvas", "webgl": "WebGL / GPU", "audio": "audio", "hardware": "hardware info",
             "screen": "screen size", "language": "language", "timezone": "time zone", "ua": "client hints",
             "network": "connection info", "battery": "battery", "webgpu": "WebGPU", "fonts": "font list",
             "media": "microphone / camera list", "webrtc": "WebRTC"}


class AnonPolicy:
    """Settings + the decisions made for every request. interceptRequest() runs on the network thread, so the
    decision data (self.net) is only ever replaced as a whole, never edited in place."""

    def __init__(self, prefs, proxy_active=False):
        self.prefs, self.proxy_active = prefs, proxy_active
        self.seed = random.getrandbits(32)             # new fingerprint noise every launch / incognito window
        self.log = {}                                  # host -> set(api names) that tried to fingerprint us
        self.on_event = None                           # callback(view, host, apis)
        self.enabled, self.level, self.state, self.net = False, "standard", {}, {}
        self.sites, self._net_cache = {}, {}
        self.webrtc_mode, self.referrer_mode = "relay", "same-origin"
        self.refresh()

    # ---------------------------------------------------------------- settings
    def _read(self, key, level):
        pk = "anon/f/" + key
        if self.prefs.contains(pk):
            return bool(self.prefs.value(pk, False, type=bool))
        return ad.default_for(key, level)

    def refresh(self):
        enabled = bool(self.prefs.value("anon/enabled", False, type=bool))
        level = str(self.prefs.value("anon/level", "standard"))
        level = level if level in ("standard", "strict") else "standard"
        state = {k: self._read(k, level) for k in ad.KEYS}
        self.net = {k: bool(enabled and state[k]) for k in NET_KEYS}
        self.state, self.level, self.enabled = state, level, enabled
        self.sites = self._load_sites()
        self._net_cache = {}
        self.webrtc_mode = "off" if level == "strict" else "relay"
        self.referrer_mode = "none" if level == "strict" else "same-origin"

    # ---------------------------------------------------------------- per-site rules
    def _load_sites(self):
        try:
            d = json.loads(str(self.prefs.value("anon/sites", "{}")))
            return {ad.site_key(h): r for h, r in d.items() if ad.valid_rule(r)} if isinstance(d, dict) else {}
        except ValueError:
            return {}

    def _save_sites(self, rules):
        self.prefs.setValue("anon/sites", json.dumps(rules))
        self.refresh()

    def set_rule(self, host, rule):
        rules = dict(self.sites)
        rules[ad.site_key(host)] = rule
        self._save_sites(rules)

    def remove_rule(self, host):
        rules = dict(self.sites)
        rules.pop(ad.site_key(host), None)
        self._save_sites(rules)

    def net_for(self, host):
        """The network protections in force while a page of this site is the top-level page."""
        if not self.sites:
            return self.net
        c = self._net_cache.get(host)
        if c is None:
            eff = ad.effective(host, self.sites, self.state, self.enabled)
            c = {k: bool(eff.get(k)) for k in NET_KEYS}
            if len(self._net_cache) > 500:
                self._net_cache = {}
            self._net_cache[host] = c
        return c

    def tracker_override(self, host):
        return ad.tracker_override(host, self.sites) if self.sites and host else None

    def set_enabled(self, on):
        self.prefs.setValue("anon/enabled", bool(on))
        self.refresh()

    def set_level(self, level):
        self.prefs.setValue("anon/level", level)
        for k in ad.KEYS:                              # a level change means 'use that level's defaults'
            self.prefs.remove("anon/f/" + k)
        self.refresh()

    def set_feature(self, key, on):
        self.prefs.setValue("anon/f/" + key, bool(on))
        self.refresh()

    def reset_features(self):
        for k in ad.KEYS:
            self.prefs.remove("anon/f/" + k)
        self.refresh()

    def on(self, key):
        return self.enabled and bool(self.state.get(key))

    def active_count(self):
        return sum(1 for k in ad.KEYS if self.on(k))

    def js_on(self):
        return {k: self.on(k) for k in ad.JS_KEYS}

    # ---------------------------------------------------------------- page side
    def new_nonce(self):
        return secrets.token_hex(8)

    def script(self, nonce):
        return ad.build_script(self.js_on(), nonce, self.seed, self.webrtc_mode, self.referrer_mode,
                               self.sites if self.enabled else {})

    def selftest_html(self):
        return ad.selftest_html(self.js_on(), self.webrtc_mode)

    def handle_message(self, view, message):
        """The page script reports which protected APIs a page touched. True = the message was ours."""
        prefix = "SBANON:" + getattr(view, "anon_key", "-") + ":"
        if not message.startswith(prefix):
            return False
        try:
            apis = {a for a in json.loads(message[len(prefix):]) if isinstance(a, str)}
        except ValueError:
            return True
        host = view.url().host() or "(local page)"
        new = apis - view.anon_hits
        view.anon_hits |= apis
        self.log.setdefault(host, set()).update(apis)
        if new and self.on_event:
            self.on_event(view, host, new)
        return True

    # ---------------------------------------------------------------- network side
    def intercept(self, info):
        """Called for every request (network thread). Keep it quick; never raise."""
        try:
            if not self.enabled:
                return
            url = info.requestUrl()
            net = self.net_for(info.firstPartyUrl().host().lower() or url.host().lower())
            local = ad.is_local(url.host())
            if net.get("require_proxy") and not self.proxy_active and not local:
                info.block(True)
                return
            if local:
                return
            if net.get("https_only") and url.scheme() == "http":
                u = QUrl(url)
                u.setScheme("https")
                if u.port() == 80:
                    u.setPort(-1)
                info.redirect(u)
                return
            if net.get("tracking_params") and info.resourceType() == MAIN_FRAME and url.hasQuery():
                raw = url.query(QUrl.ComponentFormattingOption.FullyEncoded)
                cleaned, changed = ad.strip_tracking(raw)
                if changed:
                    if cleaned:
                        u = QUrl(url)
                        u.setQuery(cleaned, QUrl.ParsingMode.TolerantMode)
                    else:
                        u = url.adjusted(QUrl.UrlFormattingOption.RemoveQuery)
                    info.redirect(u)
                    return
            if net.get("dnt"):
                info.setHttpHeader(b"DNT", b"1")
                info.setHttpHeader(b"Sec-GPC", b"1")
        except Exception:
            pass

    def cookie_allowed(self, request):
        """Cookie filter: False = this cookie is refused (third-party)."""
        try:
            if self.enabled and request.thirdParty and \
                    self.net_for(request.firstPartyUrl.host().lower()).get("third_party_cookies"):
                return False
        except Exception:
            pass
        return True

    def user_agent(self, base):
        return ad.generic_ua(base) if self.net.get("ua_string") else base

    def accept_language(self, base):
        return "en-US,en;q=0.9" if self.net.get("ua_string") else base


# =============================================================================== dashboard
class AnonPage(QWidget):
    def __init__(self, browser):
        super().__init__()
        self.b = browser
        self.p = browser.anon
        self.boxes = {}
        lay = QVBoxLayout(self)
        head = QLabel("Anonymous mode and privacy")
        head.setStyleSheet("font-size:22px;font-weight:600;")
        lay.addWidget(head)
        self.status = QLabel()
        self.status.setWordWrap(True)
        lay.addWidget(self.status)
        row = QHBoxLayout()
        self.master = QCheckBox("Anonymous mode ON")
        self.master.setStyleSheet("font-weight:600;")
        self.master.toggled.connect(self.on_master)
        row.addWidget(self.master)
        row.addSpacing(16)
        row.addWidget(QLabel("Level:"))
        self.level = QComboBox()
        self.level.addItem("Standard - balanced, most sites keep working", "standard")
        self.level.addItem("Strict - maximum protection, some sites/calls may break", "strict")
        self.level.currentIndexChanged.connect(self.on_level)
        row.addWidget(self.level)
        row.addStretch(1)
        lay.addLayout(row)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        inner = QWidget()
        il = QVBoxLayout(inner)
        group = None
        for key, grp, label, tip, _s, _t in ad.FEATURES:
            if grp != group:
                group = grp
                h = QLabel(grp)
                h.setStyleSheet("font-weight:600;margin-top:10px;")
                il.addWidget(h)
            cb = QCheckBox(label)
            cb.setToolTip(tip)
            cb.toggled.connect(lambda on, k=key: self.on_feature(k, on))
            il.addWidget(cb)
            sub = QLabel(tip)
            sub.setObjectName("sub")
            sub.setWordWrap(True)
            sub.setStyleSheet("color:palette(mid);margin-left:22px;margin-bottom:2px;")
            il.addWidget(sub)
            self.boxes[key] = cb
        il.addStretch(1)
        scroll.setWidget(inner)
        lay.addWidget(scroll, 1)

        lay.addWidget(QLabel("Sites with their own privacy rules:"))
        self.rules = QListWidget()
        self.rules.setMaximumHeight(90)
        self.rules.itemDoubleClicked.connect(lambda _i: self.edit_rule())
        lay.addWidget(self.rules)
        rr = QHBoxLayout()
        for text, fn in (("Add / edit site…", self.edit_rule), ("Remove rule", self.remove_rule)):
            btn = QPushButton(text)
            btn.clicked.connect(lambda _=False, f=fn: f())
            rr.addWidget(btn)
        rr.addStretch(1)
        lay.addLayout(rr)
        lay.addWidget(QLabel("Pages that tried to read protected information (this session):"))
        self.mon = QListWidget()
        self.mon.setMaximumHeight(110)
        lay.addWidget(self.mon)

        btns = QHBoxLayout()
        for text, fn in (("Run self-test", self.b.run_privacy_selftest),
                         ("Reset to level defaults", self.on_reset),
                         ("Reload all pages", lambda: self.b.reload_web_tabs()),
                         ("Emergency wipe…", lambda: self.b.emergency_wipe())):
            btn = QPushButton(text)
            btn.clicked.connect(lambda _=False, f=fn: f())
            btns.addWidget(btn)
        btns.addStretch(1)
        lay.addLayout(btns)
        self.refresh()

    # ------------------------------------------------------------------ events
    def on_master(self, on):
        self.p.set_enabled(on)
        self.b.anon_changed("all")

    def on_level(self, _i):
        lv = self.level.currentData()
        if lv and lv != self.p.level:
            self.p.set_level(lv)
            self.b.anon_changed("all")

    def on_feature(self, key, on):
        self.p.set_feature(key, on)
        self.b.anon_changed("current")

    def on_reset(self):
        self.p.reset_features()
        self.b.anon_changed("all")

    def edit_rule(self):
        it = self.rules.currentItem()
        host = it.data(Qt.ItemDataRole.UserRole) if it else None
        v = self.b.inspect_view()
        SitePrivacyDialog(self.b, host or (v.url().host() if v else "")).exec()
        self.refresh()

    def remove_rule(self):
        it = self.rules.currentItem()
        if it and it.data(Qt.ItemDataRole.UserRole):
            self.p.remove_rule(it.data(Qt.ItemDataRole.UserRole))
            self.b.anon_changed("current")

    # ----------------------------------------------------------------- display
    def refresh(self):
        p = self.p
        for w in [self.master, self.level] + list(self.boxes.values()):
            w.blockSignals(True)
        self.master.setChecked(p.enabled)
        self.level.setCurrentIndex(1 if p.level == "strict" else 0)
        for k, cb in self.boxes.items():
            cb.setChecked(p.state.get(k, False))
        for w in [self.master, self.level] + list(self.boxes.values()):
            w.blockSignals(False)
        if p.enabled:
            msg = f"<b style='color:#0a7d2c'>ACTIVE</b> - {p.active_count()} of {len(ad.KEYS)} protections on ({p.level})."
        else:
            msg = "<b style='color:#c0262d'>OFF</b> - nothing below is active. Switch Anonymous mode ON."
        if p.proxy_active:
            msg += "<br>VPN / proxy is configured, so sites see the proxy's address, not yours."
        else:
            msg += ("<br><b>Your IP address is still visible to every site.</b> Anonymous mode hides what your browser "
                    "reveals about itself and blocks cross-site tracking, but only a VPN or proxy (VPN / Proxy menu; for "
                    "Tor use SOCKS5 127.0.0.1:9050) hides your address.")
        self.status.setText(msg)
        self.rules.clear()
        for host, r in sorted(self.p.sites.items()):
            f = r.get("f", {})
            desc = "Anonymous mode OFF" if r["mode"] == "off" else f"custom ({len(f)} change(s))"
            if r["mode"] == "off" and "trackers" in f:
                desc += f", trackers {'blocked' if f['trackers'] else 'allowed'}"
            it = QListWidgetItem(f"{host}  -  {desc}")
            it.setData(Qt.ItemDataRole.UserRole, host)
            self.rules.addItem(it)
        self.refresh_monitor()

    def refresh_monitor(self):
        self.mon.clear()
        for host, apis in sorted(self.p.log.items()):
            self.mon.addItem(f"{host}  -  " + ", ".join(sorted(API_NAMES.get(a, a) for a in apis)))
        if not self.p.log:
            self.mon.addItem("(nothing yet)")


# ============================================================================ per-site dialog
class SitePrivacyDialog(QDialog):
    """Privacy settings for one site: follow the global settings, switch Anonymous mode off there, or choose per feature."""

    def __init__(self, browser, host):
        super().__init__(browser)
        self.b, self.p = browser, browser.anon
        self.setWindowTitle("Privacy for a site")
        self.resize(560, 640)
        lay = QVBoxLayout(self)
        top = QHBoxLayout()
        top.addWidget(QLabel("Site (also covers its subdomains):"))
        self.host = QLineEdit(trackdata.registrable(ad.site_key(host)))
        self.host.editingFinished.connect(self.load)
        top.addWidget(self.host, 1)
        lay.addLayout(top)
        self.mode = QComboBox()
        self.mode.addItem("Follow the global settings", None)
        self.mode.addItem("Anonymous mode OFF on this site (it may work better)", "off")
        self.mode.addItem("Custom for this site", "custom")
        self.mode.currentIndexChanged.connect(self.enable_rows)
        lay.addWidget(self.mode)
        self.note = QLabel()
        self.note.setWordWrap(True)
        lay.addWidget(self.note)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        inner = QWidget()
        il = QVBoxLayout(inner)
        self.rows = {}
        for key, label in [("trackers", "Ad and tracker blocking")] + [(k, l) for k, _g, l, _t, _s, _x in ad.FEATURES
                                                                       if k not in ad.GLOBAL_ONLY]:
            row = QHBoxLayout()
            row.addWidget(QLabel(label), 1)
            cb = QComboBox()
            cb.addItem("Global setting", None)
            cb.addItem("ON", True)
            cb.addItem("OFF", False)
            row.addWidget(cb)
            il.addLayout(row)
            self.rows[key] = cb
        il.addStretch(1)
        scroll.setWidget(inner)
        lay.addWidget(scroll, 1)
        bb = QDialogButtonBox(QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel)
        bb.accepted.connect(self.save)
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)
        self.load()

    def key(self):
        return ad.site_key(self.host.text())

    def load(self):
        r = self.p.sites.get(self.key())
        self.mode.setCurrentIndex({None: 0, "off": 1, "custom": 2}[r["mode"] if r else None])
        for k, cb in self.rows.items():
            v = (r or {}).get("f", {}).get(k)
            cb.setCurrentIndex({None: 0, True: 1, False: 2}[v])
        self.enable_rows()

    def enable_rows(self, *_):
        mode = self.mode.currentData()
        for k, cb in self.rows.items():
            cb.setEnabled(k == "trackers" or mode == "custom")
        self.note.setText("Anonymous mode is OFF globally, so the per-feature choices have no effect until it is switched on."
                          if not self.p.enabled else
                          "The kill switch (block browsing without a VPN) can never be changed for a single site.")

    def save(self):
        host, mode = self.key(), self.mode.currentData()
        f = {k: cb.currentData() for k, cb in self.rows.items() if cb.currentData() is not None
             and (k == "trackers" or mode == "custom")}
        if not host:
            return
        if mode is None and not f:
            self.p.remove_rule(host)
        else:
            self.p.set_rule(host, {"mode": mode or "custom", "f": f})
        self.b.anon_changed("current")
        self.accept()
