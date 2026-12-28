"""Pop-up and new-page-ad blocker.

Ads open new tabs and windows in a few well-known ways: window.open() from a click on empty space ("click
anywhere" pop-unders), a hidden full-page link laid over the page, a link created and "clicked" by a script,
a hidden form submitted to a new window. This guard runs inside every page and frame before the page's own scripts:
a new window or tab is allowed only when it follows a REAL click or key press on a link or button, and it goes to
the same site, the very link you clicked, or a sign-in / payment provider. Everything else is blocked and listed
so you can open it yourself with one click, or allow a site for good.
"""
import json
import secrets

PREFIX = "\u2060PG\u2060"           # invisible marker: never shown in a console, hard for a page to guess with the secret
MODES = ("off", "standard", "strict")

# Sign-in and payment windows that sites legitimately open (host and subdomains).
TRUSTED = [
    "accounts.google.com", "login.microsoftonline.com", "login.live.com", "appleid.apple.com", "facebook.com",
    "github.com", "discord.com", "auth0.com", "okta.com", "paypal.com", "stripe.com", "pay.google.com",
    "twitter.com", "x.com", "linkedin.com", "amazon.com", "steampowered.com", "twitch.tv", "zoom.us",
    "dropbox.com", "slack.com", "atlassian.com", "salesforce.com", "yahoo.com", "id.me", "login.gov",
]

_SCRIPT = r"""
(function () {
  'use strict';
  var NONCE = '__NONCE__', PREFIX = '__PREFIX__', EVT = '__pg_' + NONCE;
  var cfg = { mode: '__MODE__', allow: __ALLOW__ };
  var TRUST = __TRUST__;
  var dbg = console.debug.bind(console), jstr = JSON.stringify, jparse = JSON.parse;
  var addL = EventTarget.prototype.addEventListener;
  var realOpen = window.open, realClick = HTMLAnchorElement.prototype.click,
      realDispatch = EventTarget.prototype.dispatchEvent, realSubmit = HTMLFormElement.prototype.submit;
  var last = null;
  var SLD = { co: 1, com: 1, org: 1, net: 1, gov: 1, edu: 1, ac: 1 };
  var BLANK = /^_?(blank|new)$/i;

  function send(o) { try { dbg(PREFIX + NONCE + ':' + jstr(o)); } catch (e) {} }
  function hostIn(list, h) {
    for (var i = 0; i < list.length; i++) { var s = list[i]; if (h === s || h.slice(-(s.length + 1)) === '.' + s) return true; }
    return false;
  }
  function off() { return cfg.mode === 'off' || hostIn(cfg.allow, location.hostname); }
  function site(h) {
    var p = h.split('.'); if (p.length <= 2) return h;
    var n = (p[p.length - 2].length <= 3 && SLD[p[p.length - 2]]) ? 3 : 2;
    return p.slice(-n).join('.');
  }
  function sameSite(h) { return h !== '' && site(h) === site(location.hostname); }
  function overlayLike(a) {
    try {
      var r = a.getBoundingClientRect(), cs = getComputedStyle(a);
      var big = r.width * r.height >= 0.5 * innerWidth * innerHeight;
      var hidden = parseFloat(cs.opacity) < 0.05 || (!(a.textContent || '').trim() && !a.querySelector('img,svg,video,canvas'));
      return big && hidden;
    } catch (e) { return false; }
  }
  function interactive(path) {
    for (var i = 0; i < path.length && i < 12; i++) {
      var n = path[i]; if (!n || n.nodeType !== 1) continue;
      var t = n.tagName;
      if (t === 'A' && n.href) return { k: 'a', href: n.href, el: n };
      if (t === 'BUTTON' || t === 'SUMMARY' || t === 'LABEL' || t === 'SELECT' || t === 'OPTION') return { k: 'b' };
      if (t === 'INPUT' && /^(button|submit|image|reset|checkbox|radio)$/i.test(n.type || '')) return { k: 'b' };
      var r = n.getAttribute && n.getAttribute('role');
      if (r && /^(button|link|menuitem|tab|option)$/.test(r)) return { k: 'b' };
    }
    return null;
  }
  function block(url, how) {
    send({ t: 'blocked', url: String(url == null ? '' : url).slice(0, 600), how: how, host: location.hostname });
  }
  function decide(raw) {
    if (off()) return true;
    var u; try { u = new URL(raw, location.href); } catch (e) { return false; }
    var g = (last && Date.now() - last.t < 1500) ? last.it : null;
    if (!g) return false;                                    // no real click / key press on a link or button just before
    var h = u.hostname;
    if (h && hostIn(__TRUST__, h)) return true;              // sign-in and payment windows
    if (cfg.mode === 'strict') return false;
    if (g.k === 'a') {                                       // you clicked a link: its own destination, or the same site
      try { if (new URL(g.href).hostname === h) return true; } catch (e) {}
      return sameSite(h);
    }
    return sameSite(h);                                      // a button: only this site's own windows
  }
  function note(e) {
    if (!e.isTrusted) return;
    var it = interactive(e.composedPath ? e.composedPath() : []);
    if (it && it.k === 'a' && !off() && overlayLike(it.el) && (BLANK.test(it.el.target || '') || !sameSite(it.el.hostname))) {
      if (e.type === 'click' || e.type === 'auxclick') {     // an invisible link laid over the whole page
        e.preventDefault(); e.stopImmediatePropagation();
        block(it.el.href, 'invisible full-page link');
      }
      it = null;
    }
    last = { t: Date.now(), it: it };
  }
  ['pointerdown', 'mousedown', 'mouseup', 'click', 'auxclick', 'touchend', 'keydown', 'submit'].forEach(function (t) {
    addL.call(window, t, note, true);
  });

  Object.defineProperty(window, 'open', { configurable: true, writable: true, value: function open(url) {
    var raw = url == null ? 'about:blank' : String(url);
    if (decide(raw)) return realOpen.apply(window, arguments);
    block(raw, 'window.open'); return null;
  } });
  HTMLAnchorElement.prototype.click = function click() {
    if (BLANK.test(this.target || '') && !this.hasAttribute('download') && !decide(this.href)) { block(this.href, 'script-made link'); return; }
    return realClick.apply(this, arguments);
  };
  EventTarget.prototype.dispatchEvent = function dispatchEvent(ev) {
    try {
      if (ev && ev.type === 'click' && !ev.isTrusted && this instanceof HTMLAnchorElement && BLANK.test(this.target || '') &&
          !this.hasAttribute('download') && !decide(this.href)) { block(this.href, 'script-made link'); return true; }
    } catch (e) {}
    return realDispatch.apply(this, arguments);
  };
  HTMLFormElement.prototype.submit = function submit() {
    if (BLANK.test(this.target || '') && !decide(this.action)) { block(this.action, 'script-made form'); return; }
    return realSubmit.apply(this, arguments);
  };
  addL.call(window, EVT, function (ev) {
    try { var m = jparse(ev.detail); if (m && m.mode) cfg = { mode: m.mode, allow: m.allow || [] }; } catch (e) {}
  }, false);
})();
"""


def build_script(nonce, mode="standard", allow=()):
    return (_SCRIPT.replace("__NONCE__", nonce).replace("__PREFIX__", PREFIX).replace("__MODE__", mode)
            .replace("__ALLOW__", json.dumps(sorted(allow))).replace("__TRUST__", json.dumps(TRUSTED)))


def update_js(nonce, mode, allow):
    """JavaScript that tells an already-loaded page the new settings."""
    detail = json.dumps(json.dumps({"mode": mode, "allow": sorted(allow)}))
    return ("(function(){try{EventTarget.prototype.dispatchEvent.call(window,new CustomEvent('__pg_" + nonce +
            "',{detail:" + detail + "}));}catch(e){}})();")


def parse_message(raw, nonce):
    head = PREFIX + nonce + ":"
    if not isinstance(raw, str) or not raw.startswith(head):
        return None
    try:
        m = json.loads(raw[len(head):])
    except ValueError:
        return None
    return m if isinstance(m, dict) and m.get("t") == "blocked" else None


class PopupGuard:
    """Settings (mode, allowed sites) and the per-page lists of what was blocked."""

    def __init__(self, prefs, on_change=None):
        self.prefs, self.on_change = prefs, on_change
        m = str(prefs.value("popup_mode", "standard"))
        self.mode = m if m in MODES else "standard"
        try:
            self.allow = set(json.loads(str(prefs.value("popup_allow", "[]"))))
        except ValueError:
            self.allow = set()
        self.total_blocked = 0

    def _save(self):
        self.prefs.setValue("popup_mode", self.mode)
        self.prefs.setValue("popup_allow", json.dumps(sorted(self.allow)))
        if self.on_change:
            self.on_change()

    def set_mode(self, mode):
        if mode in MODES and mode != self.mode:
            self.mode = mode
            self._save()

    def allow_site(self, host):
        host = (host or "").strip().lower()
        if host:
            self.allow.add(host)
            self._save()

    def forget_site(self, host):
        if host in self.allow:
            self.allow.discard(host)
            self._save()

    def new_nonce(self):
        return secrets.token_hex(8)

    def script(self, nonce):
        return build_script(nonce, self.mode, self.allow)

    def update_js(self, nonce):
        return update_js(nonce, self.mode, self.allow)

    def handle_message(self, view, raw):
        """True if `raw` was one of ours (so it must not reach any console)."""
        if not isinstance(raw, str) or not raw.startswith(PREFIX):
            return False
        m = parse_message(raw, getattr(view, "pg_key", ""))
        if m:
            item = {"url": str(m.get("url", "")), "how": str(m.get("how", "")), "host": str(m.get("host", ""))}
            if item["url"] and not any(b["url"] == item["url"] for b in view.pg_blocked):
                view.pg_blocked.append(item)
                del view.pg_blocked[:-40]
            self.total_blocked += 1
            if self.on_blocked:
                self.on_blocked(view, item)
        return True

    on_blocked = None
