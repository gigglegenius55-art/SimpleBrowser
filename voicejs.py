"""Voice changer for web calls - the JavaScript (no Qt in this file, so it is tested with Node).

DSP_SRC        a pure JS class (VoiceDSP): ultra-low-CPU pitch shift (Hann LUT + dual-tap crossfade), brightness,
               robot (quadrature oscillator + bit crush), echo (branch-wrapped ring buffer), clarity (noise gate +
               fast rational soft limiter), gain / mute, and zero-cost neutral bypass. No Web Audio inside it.
PAGE_TEMPLATE  the page script. It wraps navigator.mediaDevices.getUserMedia: the website receives a PROCESSED microphone
               stream (real mic -> VoiceDSP -> destination), so Discord / Meet / Teams on the web hear the changed voice
               without any virtual-audio driver. It also gives instant mute, a camera switch, per-site profiles, routing to
               a chosen microphone, and lets the browser play generated speech into the call.
"""
import json

DSP_SRC = r"""
class VoiceDSP {
  constructor(sr) {
    this.sr = sr || 48000;
    this.W = Math.max(64, Math.round(this.sr * 0.035));            // pitch-shifter window, about 35 ms
    this.halfW = this.W * 0.5;
    var n = 1; while (n < this.W * 3) n <<= 1;
    this.N = n; this.mask = n - 1;
    this.buf = new Float32Array(n); this.wp = 0; this.d = 0;
    // Precomputed 1024-entry Hann window lookup table (eliminates 2 Math.cos calls/sample)
    this.lutN = 1024; this.lutMask = 1023;
    var lut = new Float32Array(1024);
    var twoPi = 2 * Math.PI;
    for (var k = 0; k < 1024; k++) lut[k] = 0.5 - 0.5 * Math.cos(twoPi * k / 1024);
    this.lut = lut;
    this.lutScale = 1024 / this.W;
    // Quadrature oscillator for robot ring-mod (eliminates Math.sin/sample)
    var rAng = twoPi * 55 / this.sr;
    this.rCos = Math.cos(rAng); this.rSin = Math.sin(rAng);
    this.oqI = 1; this.oqQ = 0;
    // Echo delay buffer
    this.eN = Math.max(1, Math.round(this.sr * 0.18)); this.ebuf = new Float32Array(this.eN); this.ep = 0;
    // Single-pole low-pass for brightness tilt
    this.lp = 0; this.lpa = 1 - Math.exp(-twoPi * 1500 / this.sr);
    this.env = 0; this.gate = 1; this.cur = 1;
    this.p = { pitch: 0, bright: 0, robot: 0, echo: 0, clarity: false, gain: 1, muted: false };
    this.ratio = 1; this.qL = 128; this.qInv = 1 / 128;
    // Precomputed soft-limiter scale (1 / tanh(1.5))
    this.tanh15Inv = 1 / Math.tanh(1.5);
  }
  setParams(q) {
    var p = this.p, c = function (v, lo, hi, d) { v = Number(v); return isFinite(v) ? Math.max(lo, Math.min(hi, v)) : d; };
    if (q.pitch !== undefined) p.pitch = c(q.pitch, -24, 24, 0);
    if (q.bright !== undefined) p.bright = c(q.bright, -1, 1, 0);
    if (q.robot !== undefined) p.robot = c(q.robot, 0, 1, 0);
    if (q.echo !== undefined) p.echo = c(q.echo, 0, 1, 0);
    if (q.gain !== undefined) p.gain = c(q.gain, 0, 3, 1);
    if (q.clarity !== undefined) p.clarity = !!q.clarity;
    if (q.muted !== undefined) p.muted = !!q.muted;
    this.ratio = Math.pow(2, p.pitch / 12);
    this.qL = Math.pow(2, 7 - 3 * p.robot);
    this.qInv = 1 / this.qL;
  }
  process(inp, out) {
    var p = this.p, n = inp.length;
    var pitch = p.pitch, shift = pitch > 0.01 || pitch < -0.01;
    var br = p.bright, rob = p.robot, ech = p.echo, clar = p.clarity;
    var target = p.muted ? 0 : p.gain;
    // Zero-cost fast path: neutral settings with settled gain -> direct copy (no per-sample math)
    if (!shift && br === 0 && rob === 0 && ech === 0 && !clar && !p.muted &&
        target === 1 && Math.abs(this.cur - 1) < 1e-4) {
      if (out !== inp) out.set(inp);
      return;
    }
    var buf = this.buf, mask = this.mask, wp = this.wp;
    var W = this.W, half = this.halfW, dA = this.d, step = 1 - this.ratio;
    var lut = this.lut, lutMask = this.lutMask, lutScale = this.lutScale;
    var lp = this.lp, lpa = this.lpa;
    var oqI = this.oqI, oqQ = this.oqQ, rCos = this.rCos, rSin = this.rSin;
    var qL = this.qL, qInv = this.qInv, doCrush = rob > 0.3;
    var ebuf = this.ebuf, ep = this.ep, eN = this.eN, echWet = ech * 0.7;
    var env = this.env, gate = this.gate, tanh15Inv = this.tanh15Inv;
    var cur = this.cur;
    var brPos = br > 0, brScale = brPos ? br * 1.3 : -br, brDry = 1 + br;
    var robDry = 1 - rob;

    for (var i = 0; i < n; i++) {
      var x = inp[i]; if (x !== x) x = 0;
      var y = x;
      if (shift) {                                                    // dual crossfading taps + Hann LUT (zero Math.cos)
        buf[wp] = x;
        var idxA = wp - 2 - dA, i0A = idxA | 0; if (idxA < i0A) i0A--;
        var fA = idxA - i0A;
        var sA = buf[i0A & mask] * (1 - fA) + buf[(i0A + 1) & mask] * fA;
        var dB = dA + half; if (dB >= W) dB -= W;
        var idxB = wp - 2 - dB, i0B = idxB | 0; if (idxB < i0B) i0B--;
        var fB = idxB - i0B;
        var sB = buf[i0B & mask] * (1 - fB) + buf[(i0B + 1) & mask] * fB;
        var wA = lut[(dA * lutScale) & lutMask];
        y = sA * wA + sB * (1 - wA);                                  // Hann(x) + Hann(x + W/2) == 1
        dA += step; if (dA < 0) dA += W; else if (dA >= W) dA -= W;
        wp = (wp + 1) & mask;
      }
      if (br !== 0) {                                                 // brightness: boost highs (+) or soften (-)
        lp += lpa * (y - lp);
        y = brPos ? y + brScale * (y - lp) : y * brDry + lp * brScale;
      }
      if (rob > 0) {                                                  // robot: quadrature ring mod + bit crush
        var nI = oqI * rCos - oqQ * rSin;
        oqQ = oqI * rSin + oqQ * rCos;
        oqI = nI;
        y = y * (robDry + oqQ * rob);
        if (doCrush) y = Math.round(y * qL) * qInv;
      }
      if (ech > 0) {                                                  // echo: 180 ms feedback delay (branch-wrap)
        var e = ebuf[ep]; ebuf[ep] = y + e * 0.35;
        if (++ep >= eN) ep = 0;
        y += e * echWet;
      }
      if (clar) {                                                     // clarity: gentle noise gate + fast rational tanh limiter
        var a = y < 0 ? -y : y;
        env += (a - env) * (a > env ? 0.02 : 0.0008);
        gate += ((env > 0.01 ? 1 : 0.3) - gate) * 0.002;
        var u = 1.5 * y * gate;
        if (u > 3) u = 1;
        else if (u < -3) u = -1;
        else { var u2 = u * u; u = u * (27 + u2) / (27 + 9 * u2); }
        y = u * tanh15Inv;
      }
      cur += (target - cur) * 0.01;                                   // click-free gain / mute
      y *= cur;
      out[i] = y > 1 ? 1 : (y < -1 ? -1 : y);
    }
    this.wp = wp; this.d = dA; this.lp = lp; this.ep = ep;
    this.env = env; this.gate = gate; this.cur = cur;
    if (rob > 0) {                                                    // re-normalize oscillator once per block (zero drift)
      var norm = 1 / Math.sqrt(oqI * oqI + oqQ * oqQ);
      this.oqI = oqI * norm; this.oqQ = oqQ * norm;
    }
  }
}
"""

PAGE_TEMPLATE = r"""
(function () {
  'use strict';
  var CFG = __CFG__;
  try {
    if (window.__sbVoiceDone) return;
    Object.defineProperty(window, '__sbVoiceDone', { value: true });
  } catch (e) {}
  if (typeof MediaDevices === 'undefined' || !navigator.mediaDevices) return;    // insecure page: there is no microphone API

  __DSP__

  // ---- keep our replacements looking like built-in functions (chains with any other script doing the same)
  var prevTS = Function.prototype.toString, ours = new WeakMap();
  var newTS = function toString() { return ours.has(this) ? ours.get(this) : prevTS.call(this); };
  ours.set(newTS, 'function toString() { [native code] }');
  try { Object.defineProperty(Function.prototype, 'toString', { value: newTS, writable: true, configurable: true }); } catch (e) {}
  function mask(fn, name) { try { ours.set(fn, 'function ' + name + '() { [native code] }'); } catch (e) {} return fn; }

  var log = console.debug.bind(console);
  function say(ev, data) {
    try { log('SBVOICE:' + CFG.nonce + ':' + JSON.stringify(Object.assign({ ev: ev }, data || {}))); } catch (e) {}
  }
  function topHost() {
    try { return window.top.location.hostname; } catch (e) {}
    try { var a = location.ancestorOrigins; if (a && a.length) return new URL(a[a.length - 1]).hostname; } catch (e) {}
    return location.hostname;
  }
  var h = String(topHost() || '').toLowerCase().replace(/^www\./, ''), parts = h.split('.'), SITE = null;
  for (var i = 0; i < Math.max(parts.length - 1, 1) && !SITE; i++) {
    var k = parts.slice(i).join('.');
    if (Object.prototype.hasOwnProperty.call(CFG.sites, k)) SITE = CFG.sites[k];
  }
  var PROFILE = SITE || CFG.default;                                 // {on, params, device}
  var state = { mic: !!CFG.mic, cam: !!CFG.cam, muted: !!CFG.muted, camOff: false };
  var sessions = [], plain = [], videos = [], gum = 0, speaking = [];
  var norm = function (s) { return String(s || '').toLowerCase().replace(/[^a-z0-9]+/g, ''); };
  var proto = MediaDevices.prototype, origGUM = proto.getUserMedia, origEnum = proto.enumerateDevices;

  function effMuted() { return state.muted || !state.mic; }
  function applyMute() {
    var m = effMuted();
    sessions.forEach(function (s) { s.set({ muted: m }); });
    plain.forEach(function (t) { try { t.enabled = !m; } catch (e) {} });
  }
  function applyCam() {
    var on = state.cam && !state.camOff;
    videos.forEach(function (t) { try { t.enabled = on; } catch (e) {} });
  }

  async function makeWorklet(ctx, params) {
    if (!ctx.audioWorklet || typeof AudioWorkletNode === 'undefined') throw new Error('no worklet');
    var code = VoiceDSP.toString() + ";\nregisterProcessor('sb-voice', class extends AudioWorkletProcessor {" +
      "constructor(){ super(); this.d = new VoiceDSP(sampleRate); this.port.onmessage = (e) => this.d.setParams(e.data); }" +
      "process(inputs, outputs){ var i = inputs[0] && inputs[0][0], o = outputs[0] && outputs[0][0]; if (!o) return true;" +
      "if (!i) { o.fill(0); return true; } this.d.process(i, o); return true; } });";
    var url = URL.createObjectURL(new Blob([code], { type: 'application/javascript' }));
    try {
      await Promise.race([ctx.audioWorklet.addModule(url), new Promise(function (_, rej) { setTimeout(function () { rej(new Error('timeout')); }, 1500); })]);
    } finally { URL.revokeObjectURL(url); }
    var node = new AudioWorkletNode(ctx, 'sb-voice', { numberOfInputs: 1, numberOfOutputs: 1, outputChannelCount: [1], channelCount: 1, channelCountMode: 'explicit' });
    node.port.postMessage(params);
    return node;
  }

  async function chain(stream) {
    var AC = window.AudioContext || window.webkitAudioContext;
    var ctx = new AC({ latencyHint: 'interactive' });
    try { await ctx.resume(); } catch (e) {}
    var inTracks = stream.getAudioTracks();
    var src = ctx.createMediaStreamSource(new MediaStream(inTracks));
    var dest = ctx.createMediaStreamDestination();
    var tts = ctx.createGain(); tts.connect(dest);                   // generated speech joins the call here
    var params = Object.assign({}, PROFILE.params, { muted: effMuted() });
    var dsp = new VoiceDSP(ctx.sampleRate); dsp.setParams(params);
    var node = null, kind = 'script', port = null;
    try { node = await makeWorklet(ctx, params); kind = 'worklet'; port = node.port; } catch (e) { node = null; }
    if (node) { src.connect(node); node.connect(dest); }
    else {
      node = ctx.createScriptProcessor(2048, 1, 1);
      node.onaudioprocess = function (e) { dsp.process(e.inputBuffer.getChannelData(0), e.outputBuffer.getChannelData(0)); };
      src.connect(node); node.connect(dest);
    }
    var sess = {
      ctx: ctx, tts: tts, kind: kind,
      set: function (p) { dsp.setParams(p); if (port) port.postMessage(p); }
    };
    sessions.push(sess);
    var outTrack = dest.stream.getAudioTracks()[0], origStop = outTrack.stop.bind(outTrack);
    outTrack.stop = mask(function stop() {
      origStop();
      inTracks.forEach(function (t) { try { t.stop(); } catch (e) {} });
      var ix = sessions.indexOf(sess); if (ix >= 0) sessions.splice(ix, 1);
      try { ctx.close(); } catch (e) {}
      say('mic-closed', { graph: true });
    }, 'stop');
    say('mic-open', { graph: true, kind: kind, preset: PROFILE.preset || '' });
    return new MediaStream([outTrack].concat(stream.getVideoTracks()));
  }

  async function reroute(self, c, stream) {
    try {
      var want = norm(PROFILE.device), t = stream.getAudioTracks()[0];
      if (!want || !t || norm(t.label).indexOf(want) >= 0) return stream;
      var devs = (await origEnum.call(self)).filter(function (d) { return d.kind === 'audioinput' && norm(d.label).indexOf(want) >= 0; });
      if (!devs.length) { say('device-missing', { want: PROFILE.device }); return stream; }
      var a = (c.audio && typeof c.audio === 'object') ? Object.assign({}, c.audio) : {};
      a.deviceId = { exact: devs[0].deviceId };
      var s2 = await origGUM.call(self, Object.assign({}, c, { audio: a, video: false }));
      stream.getAudioTracks().forEach(function (x) { x.stop(); });
      stream.getVideoTracks().forEach(function (v) { s2.addTrack(v); });
      say('routed', { to: devs[0].label });
      return s2;
    } catch (e) { return stream; }
  }

  var wrapped = mask(async function getUserMedia(constraints) {
    gum++;
    var c = (constraints && typeof constraints === 'object') ? constraints : {};
    var wantA = !!c.audio, wantV = !!c.video;
    if (wantA && !state.mic) { say('blocked', { what: 'microphone' }); throw new DOMException('Permission denied', 'NotAllowedError'); }
    if (wantV && !state.cam) {
      say('blocked', { what: 'camera' });
      if (!wantA) throw new DOMException('Permission denied', 'NotAllowedError');
      c = Object.assign({}, c, { video: false }); wantV = false;
    }
    var stream = await origGUM.call(this, c);
    stream.getVideoTracks().forEach(function (t) { t.enabled = state.cam && !state.camOff; videos.push(t); });
    if (!stream.getAudioTracks().length) return stream;
    if (PROFILE.device) stream = await reroute(this, c, stream);
    if (!PROFILE.on) {                                               // no voice changer here: only mute control
      stream.getAudioTracks().forEach(function (t) { t.enabled = !effMuted(); plain.push(t); });
      say('mic-open', { graph: false });
      return stream;
    }
    return await chain(stream);
  }, 'getUserMedia');
  try { Object.defineProperty(proto, 'getUserMedia', { value: wrapped, writable: true, configurable: true, enumerable: true }); } catch (e) {}

  // ---- control interface used by the browser (its name is secret per tab)
  function b64ToBuf(b64) {
    var bin = atob(b64), n = bin.length, u = new Uint8Array(n);
    for (var i = 0; i < n; i++) u[i] = bin.charCodeAt(i);
    return u.buffer;
  }
  var api = {
    set: function (p) { Object.assign(PROFILE.params, p || {}); sessions.forEach(function (s) { s.set(p || {}); }); },
    profile: function (on, params, device) {                         // live: the on/off switch, tone values and mic choice
      PROFILE.on = !!on; PROFILE.device = String(device || '');
      Object.assign(PROFILE.params, params || {});
      sessions.forEach(function (s) { s.set(params || {}); });
    },
    mute: function (b) { state.muted = !!b; applyMute(); },
    allow: function (mic, cam) { state.mic = !!mic; state.cam = !!cam; applyMute(); applyCam(); },
    cam: function (on) { state.camOff = !on; applyCam(); },
    speak: async function (b64, opts) {
      opts = opts || {};
      if (!sessions.length) throw new Error('no-active-call');
      var raw = b64ToBuf(b64), ends = [];
      for (var i = 0; i < sessions.length; i++) {
        var s = sessions[i], buf = await s.ctx.decodeAudioData(raw.slice(0));
        var node = s.ctx.createBufferSource(); node.buffer = buf;
        var g = s.ctx.createGain(); g.gain.value = opts.gain === undefined ? 1 : opts.gain;
        node.connect(g); g.connect(s.tts);
        if (opts.monitor) g.connect(s.ctx.destination);
        speaking.push(node);
        ends.push(new Promise(function (res) { node.onended = res; }));
        node.start();
      }
      await Promise.all(ends); say('speak-done', {});
      return true;
    },
    stopSpeak: function () { speaking.splice(0).forEach(function (n) { try { n.stop(); } catch (e) {} }); },
    status: function () {
      return { calls: sessions.length, plain: plain.length, gum: gum, muted: effMuted(), mic: state.mic, cam: state.cam,
               camOff: state.camOff, changer: !!PROFILE.on, kind: sessions.length ? sessions[0].kind : '' };
    }
  };
  try { Object.defineProperty(window, '__sbv_' + CFG.nonce, { value: api, enumerable: false }); } catch (e) {}
})();
"""


def build_script(cfg):
    """cfg: {nonce, mic, cam, muted, default: {on, params, device, preset}, sites: {host: {...}}}"""
    return PAGE_TEMPLATE.replace("__DSP__", DSP_SRC).replace("__CFG__", json.dumps(cfg))


# A built-in page for "Voice & Camera Studio" (opened with an https origin so mic & camera are allowed).
TEST_HOST = "voicetest.sb.invalid"
TEST_PAGE = r"""<!doctype html><meta charset="utf-8"><title>Voice & Camera Studio</title>
<style>
 :root{--bg:#f4f5f7;--card:#fff;--fg:#1f2328;--muted:#6b7280;--bd:#d9dce1;--acc:#2563eb;--ok:#16a34a;--warn:#b45309}
 @media (prefers-color-scheme: dark){:root{--bg:#0f1117;--card:#181b24;--fg:#e6e8eb;--muted:#9aa1ab;--bd:#2a3040;--acc:#60a5fa;--ok:#22c55e;--warn:#f59e0b}}
 *{box-sizing:border-box} body{font:14px/1.5 system-ui,Segoe UI,sans-serif;margin:0;padding:24px;color:var(--fg);background:var(--bg)}
 .wrap{max-width:920px;margin:0 auto} h1{font-size:22px;margin:0 0 4px} .sub{color:var(--muted);margin:0 0 20px}
 .grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(340px,1fr));gap:16px}
 .card{background:var(--card);border:1px solid var(--bd);border-radius:12px;padding:18px}
 h2{font-size:16px;margin:0 0 8px} .row{display:flex;gap:8px;flex-wrap:wrap;align-items:center;margin:10px 0}
 button,select,input[type=file]{font:inherit;padding:7px 13px;border-radius:8px;border:1px solid var(--bd);background:var(--bg);color:var(--fg);cursor:pointer}
 button.primary{background:var(--acc);border-color:var(--acc);color:#fff;font-weight:600}
 #meter{height:18px;border:1px solid var(--bd);border-radius:9px;overflow:hidden;margin:12px 0;background:var(--bg)}
 #bar{height:100%;width:0;background:var(--ok);transition:width .05s linear}
 .preview{width:100%;aspect-ratio:16/9;background:#000;border-radius:8px;object-fit:contain;display:block;border:1px solid var(--bd)}
 .info{color:var(--muted);font-size:13px;min-height:20px} .warn{color:var(--warn);font-size:12px}
 .pill{display:inline-block;padding:2px 8px;border-radius:999px;font-size:11px;font-weight:600;background:var(--bd);color:var(--fg)}
</style>
<div class="wrap">
  <h1>Voice &amp; Camera Studio</h1>
  <p class="sub">Zero-install real-time test &amp; preview &mdash; everything runs locally inside the browser, no drivers needed.</p>
  <div class="grid">
    <section class="card">
      <h2>Microphone &amp; Voice Changer <span class="pill" id="micPill">Idle</span></h2>
      <p class="info">Press Start and speak. The meter shows what websites hear <b>after</b> your voice changer.</p>
      <div class="row">
        <button class="primary" id="go">Start microphone test</button>
        <button id="stopMic" disabled>Stop</button>
      </div>
      <div class="row">
        <label><input type="checkbox" id="hear"> Hear myself</label>
        <span class="warn">(use headphones to avoid feedback)</span>
      </div>
      <div id="meter"><div id="bar"></div></div>
      <div class="info" id="info">Not started.</div>
      <audio id="audio"></audio>
    </section>

    <section class="card">
      <h2>Camera &amp; Media Upload <span class="pill" id="camPill">Off</span></h2>
      <p class="info">Turn on your real camera, or upload an image/video file to preview &amp; play here.</p>
      <video id="camVid" class="preview" autoplay playsinline muted loop></video>
      <img id="camImg" class="preview" style="display:none" alt="Uploaded preview">
      <div class="row">
        <button class="primary" id="camOn">Start live camera</button>
        <button id="camStop" disabled>Stop</button>
        <label><input type="checkbox" id="mirror"> Mirror</label>
      </div>
      <div class="row">
        <label for="fileIn">Upload image / video:</label>
        <input type="file" id="fileIn" accept="image/*,video/*">
      </div>
      <div class="info" id="camInfo">Camera off.</div>
    </section>
  </div>
</div>
<script>
var stream = null, raf = 0, ctx = null, camStream = null, objUrl = null;
var micPill = document.getElementById('micPill'), camPill = document.getElementById('camPill');
document.getElementById('go').onclick = async function () {
  var info = document.getElementById('info');
  try { stream = await navigator.mediaDevices.getUserMedia({ audio: true }); }
  catch (e) { info.textContent = 'Could not use the microphone: ' + e.name; document.title = 'mictest: ' + e.name; micPill.textContent = 'Blocked'; return; }
  ctx = new AudioContext(); try { await ctx.resume(); } catch (e) {}
  var an = ctx.createAnalyser(); an.fftSize = 1024; ctx.createMediaStreamSource(stream).connect(an);
  var t = stream.getAudioTracks()[0];
  info.textContent = 'Listening... (' + (t ? t.label : 'microphone') + ')';
  micPill.textContent = 'Live';
  document.getElementById('go').disabled = true;
  document.getElementById('stopMic').disabled = false;
  document.title = 'mictest: running';
  var buf = new Float32Array(an.fftSize);
  (function tick() {
    if (!stream) return;
    an.getFloatTimeDomainData(buf); var s = 0; for (var i = 0; i < buf.length; i++) s += buf[i] * buf[i];
    var r = Math.sqrt(s / buf.length); window.__sbLevel = Math.max(window.__sbLevel || 0, r);
    document.getElementById('bar').style.width = Math.min(100, r * 400) + '%';
    raf = requestAnimationFrame(tick);
  })();
};
document.getElementById('stopMic').onclick = function () {
  if (raf) cancelAnimationFrame(raf);
  if (stream) { stream.getTracks().forEach(function (t) { t.stop(); }); stream = null; }
  if (ctx) { try { ctx.close(); } catch (e) {} ctx = null; }
  document.getElementById('audio').srcObject = null;
  document.getElementById('hear').checked = false;
  document.getElementById('bar').style.width = '0%';
  document.getElementById('info').textContent = 'Stopped.';
  document.getElementById('go').disabled = false;
  document.getElementById('stopMic').disabled = true;
  micPill.textContent = 'Idle';
};
document.getElementById('hear').onchange = function () {
  var a = document.getElementById('audio');
  if (this.checked && stream) { a.srcObject = stream; a.play(); } else { a.srcObject = null; }
};
function clearCam() {
  if (camStream) { camStream.getTracks().forEach(function (t) { t.stop(); }); camStream = null; }
  if (objUrl) { URL.revokeObjectURL(objUrl); objUrl = null; }
  var v = document.getElementById('camVid'), im = document.getElementById('camImg');
  v.srcObject = null; v.removeAttribute('src'); v.style.display = 'block';
  im.removeAttribute('src'); im.style.display = 'none';
  document.getElementById('camOn').disabled = false;
  document.getElementById('camStop').disabled = true;
  camPill.textContent = 'Off';
  document.getElementById('camInfo').textContent = 'Camera off.';
}
document.getElementById('camOn').onclick = async function () {
  clearCam();
  try { camStream = await navigator.mediaDevices.getUserMedia({ video: true }); }
  catch (e) { document.getElementById('camInfo').textContent = 'Could not open camera: ' + e.name; camPill.textContent = 'Blocked'; return; }
  var v = document.getElementById('camVid'); v.srcObject = camStream; v.play().catch(function(){});
  document.getElementById('camOn').disabled = true;
  document.getElementById('camStop').disabled = false;
  camPill.textContent = 'Live';
  document.getElementById('camInfo').textContent = 'Real-time camera active.';
};
document.getElementById('camStop').onclick = clearCam;
document.getElementById('mirror').onchange = function () {
  var tf = this.checked ? 'scaleX(-1)' : 'none';
  document.getElementById('camVid').style.transform = tf;
  document.getElementById('camImg').style.transform = tf;
};
document.getElementById('fileIn').onchange = function () {
  var f = this.files && this.files[0]; if (!f) return;
  clearCam();
  objUrl = URL.createObjectURL(f);
  var v = document.getElementById('camVid'), im = document.getElementById('camImg');
  if (f.type.indexOf('video/') === 0) {
    v.src = objUrl; v.style.display = 'block'; im.style.display = 'none'; v.play().catch(function(){});
    camPill.textContent = 'Video';
  } else {
    im.src = objUrl; im.style.display = 'block'; v.style.display = 'none';
    camPill.textContent = 'Image';
  }
  document.getElementById('camStop').disabled = false;
  document.getElementById('camInfo').textContent = 'Playing uploaded file: ' + f.name;
};
</script>"""
