"""jsbridge - the script injected into every page, and the tiny message protocol it speaks.

Why a script and not the OS location service: in Simulated mode the browser never asks the
operating system for a position at all, so there is nothing real to leak. The script replaces
navigator.geolocation (getCurrentPosition / watchPosition / clearWatch) in the page.

Page -> browser: console.debug("<PREFIX><nonce>:<json>")   (nonce = secret per tab, baked into the
                  script source, which a web page cannot read)
Browser -> page: a CustomEvent whose name contains the same nonce.
Messages without the right nonce are ignored, so a website cannot change the simulated location,
approve its own request, or read the browser-side settings. They only ever travel one tab.
"""
import json

PREFIX = "\u2063LP\u2063"       # invisible separators + LP: easy to filter, never shown to the user

_SCRIPT = r"""
(function () {
  'use strict';
  var NONCE = '__NONCE__', PREFIX = '__PREFIX__', EVT = '__lp_' + NONCE;
  var nav = window.navigator, realGeo;
  try { realGeo = nav.geolocation; } catch (e) { return; }
  if (!realGeo) return;
  var realGet = realGeo.getCurrentPosition.bind(realGeo);
  var realWatch = realGeo.watchPosition.bind(realGeo);
  var realClear = realGeo.clearWatch.bind(realGeo);
  var dbg = console.debug.bind(console);
  var setT = window.setTimeout.bind(window);
  var addL = EventTarget.prototype.addEventListener;
  var jstr = JSON.stringify, jparse = JSON.parse;
  var pending = Object.create(null), watchers = Object.create(null);
  var nextReq = 1, nextWatch = 1;

  function send(o) { try { dbg(PREFIX + NONCE + ':' + jstr(o)); } catch (e) {} }
  function makePosition(p) {
    var coords = {
      latitude: p.latitude, longitude: p.longitude, accuracy: p.accuracy,
      altitude: null, altitudeAccuracy: null,
      heading: p.heading == null ? null : p.heading, speed: p.speed == null ? null : p.speed
    };
    Object.defineProperty(coords, 'toJSON', { value: function () {
      return { latitude: this.latitude, longitude: this.longitude, accuracy: this.accuracy,
               altitude: null, altitudeAccuracy: null, heading: this.heading, speed: this.speed }; } });
    var pos = { coords: coords, timestamp: p.timestamp };
    Object.defineProperty(pos, 'toJSON', { value: function () {
      return { coords: this.coords.toJSON(), timestamp: this.timestamp }; } });
    return pos;
  }
  function denied() {
    return { code: 1, message: 'User denied Geolocation', PERMISSION_DENIED: 1, POSITION_UNAVAILABLE: 2, TIMEOUT: 3 };
  }
  function call(fn, arg) {
    if (typeof fn !== 'function') return;
    try { fn(arg); } catch (e) { setT(function () { throw e; }, 0); }
  }
  function check(name, ok, err) {
    if (typeof ok !== 'function')
      throw new TypeError("Failed to execute '" + name + "' on 'Geolocation': The callback provided as parameter 1 is not a function.");
    if (err != null && typeof err !== 'function')
      throw new TypeError("Failed to execute '" + name + "' on 'Geolocation': The callback provided as parameter 2 is not a function.");
  }

  function Geolocation() {}
  Geolocation.prototype.getCurrentPosition = function getCurrentPosition(ok, err, opts) {
    check('getCurrentPosition', ok, err);
    var id = nextReq++;
    pending[id] = { kind: 'cur', ok: ok, err: err, opts: opts };
    send({ t: 'req', id: id, kind: 'cur' });
  };
  Geolocation.prototype.watchPosition = function watchPosition(ok, err, opts) {
    check('watchPosition', ok, err);
    var wid = nextWatch++, id = nextReq++;
    watchers[wid] = { ok: ok, err: err, opts: opts, state: 'pending', realId: null };
    pending[id] = { kind: 'watch', wid: wid };
    send({ t: 'req', id: id, kind: 'watch', wid: wid });
    return wid;
  };
  Geolocation.prototype.clearWatch = function clearWatch(wid) {
    var w = watchers[wid];
    if (!w) return;
    if (w.realId !== null) { try { realClear(w.realId); } catch (e) {} }
    delete watchers[wid];
    send({ t: 'clear', wid: wid });
  };
  var fake = new Geolocation();

  function onDecision(m) {
    var r = pending[m.id];
    if (!r) return;
    delete pending[m.id];
    if (r.kind === 'cur') {
      if (m.mode === 'sim' && m.pos) { var pos = makePosition(m.pos); setT(function () { call(r.ok, pos); }, 0); }
      else if (m.mode === 'real') { realGet(r.ok, r.err, r.opts); }
      else { setT(function () { call(r.err, denied()); }, 0); }
      return;
    }
    var w = watchers[r.wid];
    if (!w) return;
    if (m.mode === 'sim' && m.pos) {
      w.state = 'sim';
      var p = makePosition(m.pos);
      setT(function () { if (watchers[r.wid] === w) call(w.ok, p); }, 0);
    } else if (m.mode === 'real') {
      w.state = 'real';
      w.realId = realWatch(w.ok, w.err, w.opts);
    } else {
      delete watchers[r.wid];
      setT(function () { call(w.err, denied()); }, 0);
    }
  }
  function onPosition(m) {
    var ids = m.wids || Object.keys(watchers);
    ids.forEach(function (wid) {
      var w = watchers[wid];
      if (w && w.state === 'sim') { var p = makePosition(m.pos); setT(function () { if (watchers[wid] === w) call(w.ok, p); }, 0); }
    });
  }
  function onRevoke(m) {
    (m.wids || []).forEach(function (wid) {
      var w = watchers[wid];
      if (!w) return;
      if (w.realId !== null) { try { realClear(w.realId); } catch (e) {} }
      delete watchers[wid];
      setT(function () { call(w.err, denied()); }, 0);
    });
  }
  addL.call(window, EVT, function (ev) {
    var m;
    try { m = jparse(ev.detail); } catch (e) { return; }
    if (!m) return;
    if (m.t === 'dec') onDecision(m); else if (m.t === 'pos') onPosition(m); else if (m.t === 'revoke') onRevoke(m);
  }, false);

  Object.defineProperty(Navigator.prototype, 'geolocation', {
    configurable: true, enumerable: true, get: function () { return fake; }
  });
})();
"""


def build_page_script(nonce):
    return _SCRIPT.replace("__NONCE__", nonce).replace("__PREFIX__", PREFIX)


def parse_message(raw, nonce):
    """Return the decoded dict if `raw` is a valid message for this tab, else None."""
    head = PREFIX + nonce + ":"
    if not isinstance(raw, str) or not raw.startswith(head):
        return None
    try:
        m = json.loads(raw[len(head):])
    except ValueError:
        return None
    return m if isinstance(m, dict) and m.get("t") in ("req", "clear") else None


def event_js(nonce, payload):
    """JavaScript the browser runs in the page to deliver one message."""
    detail = json.dumps(json.dumps(payload))          # a JS string literal holding the JSON
    return ("(function(){try{EventTarget.prototype.dispatchEvent.call(window,"
            "new CustomEvent('__lp_" + nonce + "',{detail:" + detail + "}));}catch(e){}})();")
