"""Anonymous Mode - the parts that need no Qt (so they can be tested anywhere, including with Node).

* FEATURES       - every protection: key, group, label, tooltip, default in Standard / Strict
* build_script() - the JavaScript injected into every page (fingerprint protection + monitor)
* selftest_html()- a page that checks, inside the real engine, that each active protection works
* strip_tracking(), is_local(), generic_ua() - small helpers used by the request interceptor
"""
import json
import re

# key, group, label, tooltip, standard default, strict default
FEATURES = [
    ("canvas", "Fingerprinting", "Canvas fingerprint protection",
     "Adds invisible noise to canvas pixels so the canvas 'fingerprint' differs every session.", True, True),
    ("webgl", "Fingerprinting", "WebGL / GPU information masking",
     "Reports a generic graphics card instead of yours.", True, True),
    ("audio", "Fingerprinting", "Audio fingerprint protection",
     "Adds inaudible noise to audio buffers read by scripts.", True, True),
    ("hardware", "Fingerprinting", "Hardware masking (CPU cores, memory, touch, platform)",
     "Every visitor looks like a 4-core, 8 GB, non-touch Windows PC.", True, True),
    ("screen", "Fingerprinting", "Screen size masking (reports 1920x1080)",
     "Hides your real monitor size from scripts.", True, True),
    ("language", "Fingerprinting", "Language masking (reports en-US)",
     "Hides your language list.", True, True),
    ("timezone", "Fingerprinting", "Time zone masking (reports UTC)",
     "Hides your time zone from date / Intl functions. Date.toString() may still show local time.", True, True),
    ("ua", "Fingerprinting", "Client hints and connection info hidden",
     "Hides navigator.userAgentData and navigator.connection.", True, True),
    ("battery", "Fingerprinting", "Battery information blocked", "Sites cannot read battery level.", True, True),
    ("webgpu", "Fingerprinting", "WebGPU hidden", "Hides the WebGPU API.", True, True),
    ("fonts", "Fingerprinting", "Local font list blocked", "Blocks the font-enumeration API.", True, True),
    ("media", "Fingerprinting", "Media device list hidden (mic / camera names)",
     "Sites see no devices when listing them. May stop some call sites from offering a microphone choice.",
     False, True),
    ("webrtc", "Network", "WebRTC IP leak protection",
     "Stops WebRTC from revealing your real IP. Standard = relay-only (calls still work through TURN servers), "
     "Strict = WebRTC off.", True, True),
    ("referrer", "Network", "Referrer control",
     "Standard: other sites get no referrer. Strict: no referrer at all.", True, True),
    ("third_party_cookies", "Network", "Block third-party cookies",
     "Stops cross-site tracking cookies. May break some 'sign in with ...' pop-ups.", True, True),
    ("tracking_params", "Network", "Strip tracking parameters (utm_, fbclid, gclid ...)",
     "Removes tracking tags from links you open.", True, True),
    ("https_only", "Network", "HTTPS-only (upgrade http:// to https://)",
     "Sites that do not support HTTPS will fail to load.", False, True),
    ("dnt", "Network", "Send Do-Not-Track and Global Privacy Control",
     "Adds the DNT and Sec-GPC headers. Sites may ignore them.", True, True),
    ("ua_string", "Network", "Generic user-agent and language headers",
     "Sends a plain Windows / Chrome identity and en-US language.", True, True),
    ("require_proxy", "Network", "Kill switch: block all browsing unless a VPN / proxy is set",
     "Nothing loads unless you configured a proxy in the VPN / Proxy menu.", False, False),
]
KEYS = [f[0] for f in FEATURES]
JS_KEYS = ["canvas", "webgl", "audio", "hardware", "screen", "language", "timezone", "ua", "battery", "webgpu",
           "fonts", "media", "webrtc", "referrer"]

# the values every protected browser reports
FAKE = dict(cores=4, memory=8, platform="Win32", width=1920, height=1080, avail_h=1040,
            vendor="Google Inc. (Intel)",
            renderer="ANGLE (Intel, Intel(R) UHD Graphics Direct3D11 vs_5_0 ps_5_0, D3D11)")


def default_for(key, level):
    for k, _g, _l, _t, std, strict in FEATURES:
        if k == key:
            return strict if level == "strict" else std
    return False


JS_TEMPLATE = r"""
(function () {
  'use strict';
  var CFG = __CFG__;
  try {
    if (window.__sbAnonDone) return;
    Object.defineProperty(window, '__sbAnonDone', { value: true });
  } catch (e) {}
  // per-site rules: the top-level site decides (same logic as anondata.effective() on the network side)
  function topHost() {
    try { return window.top.location.hostname; } catch (e) {}
    try { var a = location.ancestorOrigins; if (a && a.length) return new URL(a[a.length - 1]).hostname; } catch (e) {}
    return location.hostname;
  }
  var RULE = null;
  t(function () {
    var h = String(topHost() || '').toLowerCase().replace(/^www\./, ''), p = h.split('.');
    for (var i = 0; i < Math.max(p.length - 1, 1) && !RULE; i++) {
      var k = p.slice(i).join('.');
      if (Object.prototype.hasOwnProperty.call(CFG.sites, k)) RULE = CFG.sites[k];
    }
  });
  function on(k) {
    var base = !!CFG.on[k];
    if (!RULE) return base;
    if (RULE.mode === 'off') return false;
    if (RULE.f && Object.prototype.hasOwnProperty.call(RULE.f, k)) return !!RULE.f[k];
    return base;
  }
  function t(fn) { try { fn(); } catch (e) {} }

  // ---- make our replacements look like built-in functions
  var origToString = Function.prototype.toString, masked = new WeakMap();
  function mask(fn, name) {
    try { masked.set(fn, 'function ' + (name || fn.name || '') + '() { [native code] }'); } catch (e) {}
    return fn;
  }
  var newToString = function toString() { return masked.has(this) ? masked.get(this) : origToString.call(this); };
  masked.set(newToString, 'function toString() { [native code] }');
  t(function () { Object.defineProperty(Function.prototype, 'toString', { value: newToString, writable: true, configurable: true }); });

  // ---- monitor: which protected APIs did this page touch? (reported to the browser, not to the page)
  var hits = {}, timer = null, _setTimeout = window.setTimeout, _log = console.debug.bind(console);
  function report(api) {
    if (hits[api]) return;
    hits[api] = 1;
    if (timer) return;
    timer = _setTimeout(function () {
      timer = null;
      t(function () { _log('SBANON:' + CFG.nonce + ':' + JSON.stringify(Object.keys(hits))); });
    }, 400);
  }

  // ---- helpers
  var seed = CFG.seed >>> 0;
  function noiseAt(i) {
    var x = (seed ^ Math.imul(i + 1, 2654435761)) >>> 0;
    x ^= x << 13; x >>>= 0; x ^= x >>> 17; x ^= x << 5; x >>>= 0;
    return x;
  }
  function getter(obj, prop, value, api) {
    t(function () {
      var g = function () { if (api) report(api); return value; };
      mask(g, 'get ' + prop);
      Object.defineProperty(obj, prop, { get: g, set: undefined, configurable: true, enumerable: true });
    });
  }
  function patch(obj, name, make) {
    t(function () {
      if (!obj) return;
      var d = Object.getOwnPropertyDescriptor(obj, name), orig = obj[name];
      if (typeof orig !== 'function') return;
      var rep = mask(make(orig), name);
      Object.defineProperty(obj, name, { value: rep, writable: true, configurable: true, enumerable: d ? d.enumerable : false });
    });
  }
  var N = (typeof Navigator !== 'undefined' && Navigator.prototype) || navigator;

  // ---- hardware / identity
  if (on('hardware')) {
    getter(N, 'hardwareConcurrency', CFG.fake.cores, 'hardware');
    getter(N, 'deviceMemory', CFG.fake.memory, 'hardware');
    getter(N, 'maxTouchPoints', 0, 'hardware');
    getter(N, 'platform', CFG.fake.platform, 'hardware');
  }
  if (on('language')) {
    var LANGS = Object.freeze(['en-US', 'en']);
    getter(N, 'languages', LANGS, 'language');
    getter(N, 'language', 'en-US', 'language');
  }
  if (on('ua')) {
    getter(N, 'userAgentData', undefined, 'ua');
    getter(N, 'connection', undefined, 'network');
  }
  if (on('webgpu')) getter(N, 'gpu', undefined, 'webgpu');
  if (on('battery')) {
    patch(N, 'getBattery', function () {
      return function getBattery() {
        report('battery');
        return Promise.reject(new DOMException('Battery status is not available', 'NotAllowedError'));
      };
    });
  }
  if (on('media') && typeof MediaDevices !== 'undefined') {
    patch(MediaDevices.prototype, 'enumerateDevices', function () {
      return function enumerateDevices() { report('media'); return Promise.resolve([]); };
    });
  }
  if (on('fonts')) {
    t(function () {
      if (typeof window.queryLocalFonts === 'function') {
        Object.defineProperty(window, 'queryLocalFonts', {
          value: mask(function queryLocalFonts() { report('fonts'); return Promise.resolve([]); }, 'queryLocalFonts'),
          writable: true, configurable: true });
      }
    });
  }

  // ---- screen
  if (on('screen') && typeof Screen !== 'undefined') {
    var S = Screen.prototype;
    getter(S, 'width', CFG.fake.width, 'screen');
    getter(S, 'height', CFG.fake.height, 'screen');
    getter(S, 'availWidth', CFG.fake.width, 'screen');
    getter(S, 'availHeight', CFG.fake.avail_h, 'screen');
    getter(S, 'availLeft', 0, 'screen');
    getter(S, 'availTop', 0, 'screen');
    getter(S, 'colorDepth', 24, 'screen');
    getter(S, 'pixelDepth', 24, 'screen');
  }

  // ---- time zone: UTC everywhere the page can ask
  if (on('timezone')) {
    t(function () {
      patch(Date.prototype, 'getTimezoneOffset', function () {
        return function getTimezoneOffset() { report('timezone'); return 0; };
      });
      var OrigDTF = Intl.DateTimeFormat;
      var DTF = function DateTimeFormat(l, o) {
        report('timezone');
        o = (o && typeof o === 'object') ? Object.assign({}, o) : {};
        if (!o.timeZone) o.timeZone = 'UTC';
        return new OrigDTF(l, o);
      };
      DTF.prototype = OrigDTF.prototype;
      DTF.supportedLocalesOf = OrigDTF.supportedLocalesOf;
      mask(DTF, 'DateTimeFormat');
      Object.defineProperty(Intl, 'DateTimeFormat', { value: DTF, writable: true, configurable: true });
      ['toLocaleString', 'toLocaleDateString', 'toLocaleTimeString'].forEach(function (m) {
        patch(Date.prototype, m, function (o) {
          return function (l, opt) {
            report('timezone');
            opt = (opt && typeof opt === 'object') ? Object.assign({}, opt) : {};
            if (!opt.timeZone) opt.timeZone = 'UTC';
            return o.call(this, l, opt);
          };
        });
      });
    });
  }

  // ---- canvas
  if (on('canvas') && typeof HTMLCanvasElement !== 'undefined') {
    var origGID = (typeof CanvasRenderingContext2D !== 'undefined') ? CanvasRenderingContext2D.prototype.getImageData : null;
    var perturb = function (d) {
      for (var i = 0; i < d.length; i += 4) {
        var h = noiseAt(i >> 2);
        if ((h & 15) === 0 && d[i + 3] !== 0) d[i + ((h >>> 4) % 3)] ^= 1;
      }
    };
    var noisyCopy = function (src) {
      var c = document.createElement('canvas');
      c.width = src.width; c.height = src.height;
      var x = c.getContext('2d');
      x.drawImage(src, 0, 0);
      var id = origGID.call(x, 0, 0, c.width, c.height);
      perturb(id.data);
      x.putImageData(id, 0, 0);
      return c;
    };
    var small = function (c) { return c.width > 0 && c.height > 0 && c.width * c.height <= 4000000; };
    if (origGID) {
      patch(CanvasRenderingContext2D.prototype, 'getImageData', function (o) {
        return function getImageData() {
          var img = o.apply(this, arguments);
          t(function () { if (img && img.data && img.data.length <= 16000000) { perturb(img.data); report('canvas'); } });
          return img;
        };
      });
    }
    ['toDataURL', 'toBlob'].forEach(function (m) {
      patch(HTMLCanvasElement.prototype, m, function (o) {
        return function () {
          report('canvas');
          var c = this;
          try { if (origGID && small(this)) c = noisyCopy(this); } catch (e) { c = this; }
          return o.apply(c, arguments);
        };
      });
    });
  }

  // ---- WebGL: generic graphics card
  if (on('webgl')) {
    ['WebGLRenderingContext', 'WebGL2RenderingContext'].forEach(function (n) {
      if (typeof window[n] === 'undefined') return;
      patch(window[n].prototype, 'getParameter', function (o) {
        return function getParameter(p) {
          if (p === 37445) { report('webgl'); return CFG.fake.vendor; }
          if (p === 37446) { report('webgl'); return CFG.fake.renderer; }
          return o.apply(this, arguments);
        };
      });
    });
  }

  // ---- audio
  if (on('audio')) {
    var seen = new WeakSet();
    var nz = function (i) { return (noiseAt(i) / 4294967296 - 0.5) * 1e-7; };
    if (typeof AudioBuffer !== 'undefined') {
      patch(AudioBuffer.prototype, 'getChannelData', function (o) {
        return function getChannelData() {
          var a = o.apply(this, arguments);
          t(function () {
            if (!seen.has(a)) { seen.add(a); report('audio'); for (var i = 0; i < a.length; i += 100) a[i] += nz(i); }
          });
          return a;
        };
      });
      patch(AudioBuffer.prototype, 'copyFromChannel', function (o) {
        return function copyFromChannel(dest) {
          var r = o.apply(this, arguments);
          t(function () { report('audio'); for (var i = 0; i < dest.length; i += 100) dest[i] += nz(i); });
          return r;
        };
      });
    }
    if (typeof AnalyserNode !== 'undefined') {
      patch(AnalyserNode.prototype, 'getFloatFrequencyData', function (o) {
        return function getFloatFrequencyData(arr) {
          var r = o.apply(this, arguments);
          t(function () { report('audio'); for (var i = 0; i < arr.length; i += 7) arr[i] += nz(i) * 100; });
          return r;
        };
      });
    }
  }

  // ---- WebRTC: relay-only (or off) so the real IP never leaves
  if (on('webrtc')) {
    ['RTCPeerConnection', 'webkitRTCPeerConnection'].forEach(function (n) {
      t(function () {
        var O = window[n];
        if (typeof O !== 'function') return;
        if (CFG.webrtc === 'off') {
          report('webrtc');
          Object.defineProperty(window, n, { value: undefined, writable: true, configurable: true });
          return;
        }
        var force = function (cfg) { cfg = (cfg && typeof cfg === 'object') ? Object.assign({}, cfg) : {}; cfg.iceTransportPolicy = 'relay'; return cfg; };
        var P = function RTCPeerConnection(cfg, c) {
          report('webrtc');
          return Reflect.construct(O, [force(cfg), c], new.target || P);
        };
        P.prototype = O.prototype;
        if (O.generateCertificate) P.generateCertificate = O.generateCertificate;
        mask(P, n);
        Object.defineProperty(window, n, { value: P, writable: true, configurable: true });
        patch(O.prototype, 'setConfiguration', function (o) {
          return function setConfiguration(cfg) { return o.call(this, force(cfg)); };
        });
      });
    });
  }

  // ---- referrer policy
  if (on('referrer')) {
    t(function () {
      var meta = document.createElement('meta');
      meta.name = 'referrer';
      meta.content = CFG.referrer === 'none' ? 'no-referrer' : 'same-origin';
      var add = function () {
        if (document.head) { document.head.insertBefore(meta, document.head.firstChild); return true; }
        return false;
      };
      if (!add()) {
        var mo = new MutationObserver(function () { if (add()) mo.disconnect(); });
        mo.observe(document, { childList: true, subtree: true });
      }
    });
  }
})();
"""


def build_script(on, nonce, seed, webrtc="relay", referrer="same-origin", sites=None):
    """The page script. 'on' = {feature key: bool}; 'sites' = per-site rules. With nothing on it is a comment."""
    on = {k: bool(on.get(k)) for k in JS_KEYS}
    sites = {h: r for h, r in (sites or {}).items() if valid_rule(r)}
    site_on = any(v for r in sites.values() for k, v in (r.get("f") or {}).items() if k in JS_KEYS)
    if not any(on.values()) and not site_on:
        return "/* anonymous mode off */"
    cfg = {"on": on, "nonce": nonce, "seed": int(seed) & 0xFFFFFFFF, "webrtc": webrtc, "referrer": referrer,
           "fake": FAKE, "sites": sites}
    return JS_TEMPLATE.replace("__CFG__", json.dumps(cfg))


# --------------------------------------------------------------------- self test page
SELFTEST_TEMPLATE = r"""<!doctype html><meta charset="utf-8"><title>Privacy self-test</title>
<style>
 body{font:15px system-ui,Segoe UI,sans-serif;margin:28px auto;max-width:760px;padding:0 16px;color:#222;background:#fff}
 h1{font-size:22px;margin:0 0 4px} p.sub{color:#666;margin:0 0 18px}
 table{border-collapse:collapse;width:100%} td{padding:7px 10px;border-bottom:1px solid #8883;vertical-align:top}
 .p{color:#0a7d2c;font-weight:700} .f{color:#c0262d;font-weight:700} .n{color:#888;font-weight:700}
 #sum{margin:14px 0;font-size:17px;font-weight:600}
 @media (prefers-color-scheme: dark){body{background:#17191c;color:#e6e8eb}}
</style>
<h1>Privacy self-test</h1>
<p class="sub">Runs inside this tab and checks that each protection you switched on is really working.</p>
<div id="sum">Running...</div><table id="t"></table>
<script>
var EXPECT = __EXPECT__, FAKE = __FAKE__, R = [];
function add(name, pass, detail) { R.push({name: name, pass: pass, detail: String(detail === undefined ? '' : detail)}); }
function nm(k){ return EXPECT[k]; }
async function run() {
  var T = function (name, fn) { return Promise.resolve().then(fn).then(function (r) { add(name, r[0], r[1]); },
                                    function (e) { add(name, false, 'error: ' + e); }); };
  var jobs = [];
  if (nm('hardware')) {
    jobs.push(T('CPU cores report ' + FAKE.cores, function () { return [navigator.hardwareConcurrency === FAKE.cores, navigator.hardwareConcurrency]; }));
    jobs.push(T('Device memory reports ' + FAKE.memory + ' GB', function () {
      if (navigator.deviceMemory === undefined) return [null, 'not available on this page'];
      return [navigator.deviceMemory === FAKE.memory, navigator.deviceMemory]; }));
    jobs.push(T('Touch points report 0', function () { return [navigator.maxTouchPoints === 0, navigator.maxTouchPoints]; }));
    jobs.push(T('Platform reports ' + FAKE.platform, function () { return [navigator.platform === FAKE.platform, navigator.platform]; }));
  }
  if (nm('language')) jobs.push(T('Language reports en-US', function () {
    return [navigator.language === 'en-US' && navigator.languages.join() === 'en-US,en', navigator.languages.join()]; }));
  if (nm('screen')) jobs.push(T('Screen reports ' + FAKE.width + 'x' + FAKE.height, function () {
    return [screen.width === FAKE.width && screen.height === FAKE.height, screen.width + 'x' + screen.height]; }));
  if (nm('timezone')) jobs.push(T('Time zone reports UTC', function () {
    var z = new Intl.DateTimeFormat().resolvedOptions().timeZone;
    return [new Date().getTimezoneOffset() === 0 && z === 'UTC', z + ', offset ' + new Date().getTimezoneOffset()]; }));
  if (nm('ua')) jobs.push(T('Client hints hidden', function () { return [navigator.userAgentData === undefined, typeof navigator.userAgentData]; }));
  if (nm('webgpu')) jobs.push(T('WebGPU hidden', function () { return [navigator.gpu === undefined, typeof navigator.gpu]; }));
  if (nm('canvas')) jobs.push(T('Canvas pixels carry protective noise', function () {
    var c = document.createElement('canvas'); c.width = 64; c.height = 64;
    var x = c.getContext('2d'); x.fillStyle = 'rgb(100,150,200)'; x.fillRect(0, 0, 64, 64);
    var d = x.getImageData(0, 0, 64, 64).data, diff = 0;
    for (var i = 0; i < d.length; i += 4) if (d[i] !== 100 || d[i + 1] !== 150 || d[i + 2] !== 200) diff++;
    return [diff > 0, diff + ' of 4096 pixels altered (a solid colour should read back identical without protection)']; }));
  if (nm('webgl')) jobs.push(T('WebGL reports a generic graphics card', function () {
    var g = document.createElement('canvas').getContext('webgl'); if (!g) return [null, 'WebGL not available'];
    var e = g.getExtension('WEBGL_debug_renderer_info'); if (!e) return [null, 'extension not offered'];
    var r = g.getParameter(e.UNMASKED_RENDERER_WEBGL); return [r === FAKE.renderer, r]; }));
  if (nm('audio')) jobs.push(T('Audio output carries protective noise', function () {
    var oc = new OfflineAudioContext(1, 4410, 44100);
    return oc.startRendering().then(function (b) {
      var a = b.getChannelData(0), nz = 0; for (var i = 0; i < a.length; i++) if (a[i] !== 0) nz++;
      return [nz > 0, nz + ' of ' + a.length + ' samples of pure silence were altered']; }); }));
  if (nm('battery')) jobs.push(T('Battery information blocked', function () {
    if (!navigator.getBattery) return [true, 'not offered at all'];
    return navigator.getBattery().then(function () { return [false, 'battery readable']; }, function () { return [true, 'rejected']; }); }));
  if (nm('media')) jobs.push(T('Media device list hidden', function () {
    return navigator.mediaDevices.enumerateDevices().then(function (l) { return [l.length === 0, l.length + ' devices listed']; }); }));
  if (nm('webrtc')) jobs.push(T('WebRTC cannot leak your address', function () {
    if (EXPECT.webrtc_mode === 'off') return [typeof RTCPeerConnection === 'undefined', 'RTCPeerConnection is ' + typeof RTCPeerConnection];
    var p = new RTCPeerConnection(); var pol = p.getConfiguration().iceTransportPolicy; p.close();
    return [pol === 'relay', 'ICE policy: ' + pol]; }));
  await Promise.all(jobs);
  var ok = R.filter(function (r) { return r.pass === true; }).length, bad = R.filter(function (r) { return r.pass === false; }).length;
  var tb = document.getElementById('t');
  R.forEach(function (r) {
    var tr = document.createElement('tr'), c = r.pass === true ? 'p' : r.pass === false ? 'f' : 'n';
    var a = document.createElement('td'), b = document.createElement('td'), d = document.createElement('td');
    a.className = c; a.textContent = r.pass === true ? 'PASS' : r.pass === false ? 'FAIL' : 'n/a';
    b.textContent = r.name; d.textContent = r.detail; d.style.color = '#888';
    tr.appendChild(a); tr.appendChild(b); tr.appendChild(d); tb.appendChild(tr);
  });
  document.getElementById('sum').textContent = R.length ? (bad ? bad + ' protection(s) NOT working - ' : 'All protections working - ') +
    ok + ' passed' : 'Anonymous mode is off, or no protections are switched on - nothing to test.';
  window.__sbResults = R;
  document.title = 'selftest done: ' + ok + ' passed, ' + bad + ' failed';
}
run();
</script>"""


def selftest_html(on, webrtc="relay"):
    expect = {k: bool(on.get(k)) for k in JS_KEYS}
    expect["webrtc_mode"] = webrtc
    return SELFTEST_TEMPLATE.replace("__EXPECT__", json.dumps(expect)).replace("__FAKE__", json.dumps(FAKE))


# ------------------------------------------------------------------------ small helpers
TRACK = re.compile(r"^(utm_[a-z0-9_]+|fbclid|gclid|dclid|gbraid|wbraid|msclkid|yclid|mc_eid|mc_cid|igshid|_hsenc|"
                   r"_hsmi|vero_id|twclid|ttclid|li_fat_id|ref_src|ref_url|oly_anon_id|oly_enc_id|_openstat)$", re.I)


def strip_tracking(query):
    """'a=1&utm_source=x&fbclid=y' -> ('a=1', True). Works on the raw, still-encoded query string."""
    if not query:
        return query, False
    parts = query.split("&")
    kept = [p for p in parts if not TRACK.match(p.split("=", 1)[0])]
    return "&".join(kept), len(kept) != len(parts)


_LOCAL_IPV4 = re.compile(r"(\d+)\.(\d+)\.(\d+)\.(\d+)")
_LOCAL_SUFFIXES = (".localhost", ".local", ".internal", ".lan", ".invalid")


def is_local(host):
    """Loopback / private-network / .local hosts - never touched by HTTPS-only or the kill switch."""
    h = (host or "").lower().strip("[]")
    if not h or h in ("localhost", "::1") or h.endswith(_LOCAL_SUFFIXES):
        return True
    if h[0].isdigit():
        m = _LOCAL_IPV4.fullmatch(h)
        if m:
            a, b = int(m.group(1)), int(m.group(2))
            return a in (10, 127) or (a == 192 and b == 168) or (a == 172 and 16 <= b <= 31) or (a == 169 and b == 254)
    return False


def generic_ua(base):
    """The same Chrome major version as the engine, but a plain Windows identity with no extra tokens."""
    m = re.search(r"Chrome/(\d+)", base or "")
    if not m:
        return base
    return ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) "
            f"Chrome/{m.group(1)}.0.0.0 Safari/537.36")


def chromium_flags(prefs, proxy_active):
    """Start-up switches (they only take effect on the next launch). The page script already protects WebRTC
    straight away; this adds the engine-level protection as well."""
    try:
        enabled = prefs.value("anon/enabled", False, type=bool)
        level = str(prefs.value("anon/level", "standard"))
        webrtc_on = prefs.value("anon/f/webrtc", default_for("webrtc", level), type=bool) \
            if prefs.contains("anon/f/webrtc") else default_for("webrtc", level)
    except Exception:
        return []
    if not enabled or not webrtc_on or proxy_active:      # with a proxy the proxy module already sets the strictest policy
        return []
    return ["--force-webrtc-ip-handling-policy=default_public_interface_only"]


# ------------------------------------------------------------------------------- per-site rules
# rules = {"example.com": {"mode": "off"}  or  {"mode": "custom", "f": {"canvas": False, "trackers": True}}}
SITE_ONLY_KEYS = ["trackers"]                       # per-site only: ad and tracker blocking on this site
GLOBAL_ONLY = {"require_proxy"}                      # the kill switch can never be switched off for one site


def site_key(host):
    h = (host or "").lower().strip().strip(".")
    return h[4:] if h.startswith("www.") else h


def valid_rule(r):
    return isinstance(r, dict) and r.get("mode") in ("off", "custom") and isinstance(r.get("f", {}), dict)


def find_rule(host, rules):
    """The most specific rule for a host (exact, then parent domains: 'a.b.example.com' -> 'b.example.com' -> ...)."""
    parts = site_key(host).split(".")
    for i in range(max(len(parts) - 1, 1)):
        r = rules.get(".".join(parts[i:]))
        if r is not None and valid_rule(r):
            return r
    return None


def effective(host, rules, state, enabled):
    """The protections that apply on this site: {feature key: bool} for every key in KEYS."""
    if not enabled:
        return {k: False for k in KEYS}
    r = find_rule(host, rules)
    out = {k: bool(state.get(k)) for k in KEYS}
    if r is None:
        return out
    if r["mode"] == "off":
        out = {k: (bool(state.get(k)) if k in GLOBAL_ONLY else False) for k in KEYS}
        return out
    for k, v in (r.get("f") or {}).items():
        if k in out and k not in GLOBAL_ONLY:
            out[k] = bool(v)
    return out


def tracker_override(host, rules):
    """True / False if this site has its own ad-and-tracker-blocking choice, else None (use the global switch)."""
    r = find_rule(host, rules)
    if r is None or "trackers" not in (r.get("f") or {}):
        return None
    return bool(r["f"]["trackers"])


# ------------------------------------------------------------------------------ secure DNS
DOH_PROVIDERS = {
    "cloudflare": ("Cloudflare (1.1.1.1)", "https://cloudflare-dns.com/dns-query"),
    "google": ("Google Public DNS", "https://dns.google/dns-query"),
    "quad9": ("Quad9 (blocks known malicious domains)", "https://dns.quad9.net/dns-query"),
    "custom": ("Custom address...", ""),
}
DOH_TRIAL = "SbDohTrial"


def doh_template(prefs):
    prov = str(prefs.value("dns/provider", "off"))
    if prov == "custom":
        url = str(prefs.value("dns/custom", "")).strip()
    else:
        url = DOH_PROVIDERS.get(prov, ("", ""))[1]
    return url if url.startswith("https://") else ""


def doh_flags(prefs, proxy_active=False):
    """-> (extra --enable-features entries, extra flags). Automatic mode: if the secure resolver cannot be reached the
    engine falls back to normal DNS (so a wrong address never leaves you offline). With a proxy the proxy resolves
    names itself, so secure DNS is not used."""
    try:
        url = doh_template(prefs)
    except Exception:
        return [], []
    if not url or proxy_active:
        return [], []
    from urllib.parse import quote
    return [f"DnsOverHttps<{DOH_TRIAL}"], [f"--force-fieldtrials={DOH_TRIAL}/Enabled",
                                           f"--force-fieldtrial-params={DOH_TRIAL}.Enabled:Fallback/true/Templates/{quote(url, safe='')}"]
