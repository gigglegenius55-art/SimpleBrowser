'use strict';
/* voice_js_harness.js - tests the voice changer JavaScript in Node.
 * stdin: {dsp: "<VoiceDSP source>", cases: [{script, host, scenario}]}   stdout: {dsp: {...}, cases: [...]} */
const vm = require('vm');

function load(dspSrc) { return new Function(dspSrc + '; return VoiceDSP;')(); }
function tone(f, sr, secs, amp) { const n = Math.round(sr * secs), a = new Float32Array(n); for (let i = 0; i < n; i++) a[i] = (amp || 0.5) * Math.sin(2 * Math.PI * f * i / sr); return a; }
function mag(x, f, sr) { let re = 0, im = 0; for (let i = 0; i < x.length; i++) { const w = 0.5 - 0.5 * Math.cos(2 * Math.PI * i / x.length), ph = 2 * Math.PI * f * i / sr; re += x[i] * w * Math.cos(ph); im += x[i] * w * Math.sin(ph); } return Math.hypot(re, im) / x.length; }
function peak(x, sr, lo, hi) { let best = 0, bf = 0; for (let f = lo; f <= hi; f *= 1.004) { const m = mag(x, f, sr); if (m > best) { best = m; bf = f; } } return bf; }
function rms(x) { let s = 0; for (const v of x) s += v * v; return Math.sqrt(s / x.length); }
function run(VoiceDSP, params, input, sr) { const d = new VoiceDSP(sr); d.setParams(params); const out = new Float32Array(input.length); for (let i = 0; i < input.length; i += 512) d.process(input.subarray(i, Math.min(i + 512, input.length)), out.subarray(i, Math.min(i + 512, input.length))); return out; }

function dspTests(src) {
  const V = load(src), sr = 48000, R = {}, tail = (a) => a.subarray(Math.round(a.length * 0.4));
  const s440 = tone(440, sr, 1.5);
  for (const [name, st] of [['p12', 12], ['m12', -12], ['p4', 4], ['m7', -7], ['p0', 0]]) { const o = run(V, { pitch: st }, s440, sr); R[name] = peak(tail(o), sr, 150, 1800); R[name + 'rms'] = rms(tail(o)); }
  R.inRms = rms(tail(s440));
  const mu = run(V, { muted: true }, s440, sr); R.mutedTail = Math.max(...Array.from(tail(mu)).map(Math.abs));
  const d = new V(sr); d.setParams({ muted: true }); let o1 = new Float32Array(4096); d.process(s440.subarray(0, 4096), o1); d.setParams({ muted: false }); const o2 = new Float32Array(8192); d.process(s440.subarray(0, 8192), o2); R.unmuteMax = Math.max(...Array.from(o2.subarray(4000)).map(Math.abs));
  const rb = run(V, { robot: 1 }, s440, sr), rt = tail(rb); R.robotAt440 = mag(rt, 440, sr); R.robotAtSide = Math.max(mag(rt, 385, sr), mag(rt, 495, sr));
  const imp = new Float32Array(sr); imp[0] = 1; const eo = run(V, { echo: 1 }, imp, sr); const eN = Math.round(sr * 0.18); R.echoPeak = eo[eN]; R.echoFirst = eo[0];
  const noise = new Float32Array(sr); for (let i = 0; i < noise.length; i++) noise[i] = (Math.random() - 0.5) * 0.01;
  R.noiseRmsPlain = rms(tail(run(V, {}, noise, sr))); R.noiseRmsClarity = rms(tail(run(V, { clarity: true }, noise, sr)));
  const loud = tone(300, sr, 0.5, 3); R.limited = Math.max(...Array.from(run(V, { clarity: true }, loud, sr)).map(Math.abs));
  let bad = 0; const junk = new Float32Array(sr * 2); for (let i = 0; i < junk.length; i++) junk[i] = (Math.random() * 2 - 1) * 5;
  for (const p of [{ pitch: 24, bright: 1, robot: 1, echo: 1, clarity: true, gain: 3 }, { pitch: -24, bright: -1 }, { pitch: 'abc', bright: NaN, gain: 1e9 }]) { const o = run(V, p, junk, sr); for (const v of o) if (!(v >= -1 && v <= 1)) bad++; }
  R.badSamples = bad;
  const dd = new V(sr); dd.setParams({ pitch: 'abc', gain: 1e9, bright: 5, robot: -3 }); R.sanitized = [dd.p.pitch, dd.p.gain, dd.p.bright, dd.p.robot];
  const nanIn = new Float32Array(1024); nanIn[10] = NaN; const nanOut = run(V, { pitch: 5 }, nanIn, sr); R.nanOut = nanOut.some((v) => v !== v);
  const five = tone(220, sr, 5); const t0 = Date.now(); run(V, { pitch: 5, bright: 0.3, robot: 0.3, echo: 0.3, clarity: true }, five, sr); R.msPer5s = Date.now() - t0;
  R.vsBrightLow = rms(run(V, { bright: -1 }, tone(6000, sr, 0.3), sr)); R.vsBrightHigh = rms(run(V, { bright: 1 }, tone(6000, sr, 0.3), sr));
  return R;
}

// ---------------------------------------------------------------- the page script against a mock browser
function makeEnv(host, opt) {
  opt = opt || {}; const msgs = [], calls = [], ctxs = [];
  class MediaStream { constructor(t) { this._t = (t || []).slice(); } getAudioTracks() { return this._t.filter((x) => x.kind === 'audio'); } getVideoTracks() { return this._t.filter((x) => x.kind === 'video'); } addTrack(t) { this._t.push(t); } }
  class Track { constructor(kind, label) { this.kind = kind; this.label = label || ''; this.enabled = true; this.stopped = false; } stop() { this.stopped = true; } }
  class MediaDevices {
    async getUserMedia(c) { calls.push(JSON.parse(JSON.stringify(c))); const t = []; if (c.audio) t.push(new Track('audio', c.audio && c.audio.deviceId ? 'Mic B (USB)' : 'Mic A (Built-in)')); if (c.video) t.push(new Track('video', 'Cam')); return new MediaStream(t); }
    async enumerateDevices() { return [{ kind: 'audioinput', label: 'Mic A (Built-in)', deviceId: 'a' }, { kind: 'audioinput', label: 'Mic B (USB)', deviceId: 'b' }, { kind: 'videoinput', label: 'Cam', deviceId: 'v' }]; }
  }
  class AudioContext {
    constructor() { this.sampleRate = 48000; this.destination = {}; this.closed = false; ctxs.push(this); }
    resume() { return Promise.resolve(); } close() { this.closed = true; }
    createMediaStreamSource() { return { connect() {} }; }
    createMediaStreamDestination() { const t = new Track('audio', 'dest'); this.destTrack = t; return { stream: new MediaStream([t]), connect() {} }; }
    createGain() { return { gain: { value: 1 }, connect() {} }; }
    createScriptProcessor() { const n = { connect() {} }; this.sp = n; return n; }
    createBufferSource() { const n = { connect() {}, start() { setTimeout(() => n.onended && n.onended(), 5); }, stop() {} }; return n; }
    decodeAudioData() { return Promise.resolve({}); }
  }
  const ctx = {
    MediaStream, MediaDevices, AudioContext, DOMException,        // (JavaScript built-ins come from the context itself)
    setTimeout, atob: (s) => Buffer.from(s, 'base64').toString('binary'),
    console: { debug: (m) => msgs.push(String(m)), log() {} }, location: { hostname: host || 'example.com' },
  };
  ctx.window = ctx; ctx.top = ctx; ctx.globalThis = ctx;
  if (!opt.insecure) ctx.navigator = { mediaDevices: new MediaDevices() };
  else ctx.navigator = {};
  return { context: vm.createContext(ctx), msgs, calls, ctxs, Track, MediaStream };
}

async function scenario(name, script, host, nonce, dspSrc) {
  const insecure = name === 'insecure';
  const env = makeEnv(host, { insecure }); const out = { err: null };
  try { vm.runInContext(script, env.context); } catch (e) { out.err = String(e.stack || e); return out; }
  const api = () => env.context['__sbv_' + nonce];
  const gum = (c) => env.context.navigator.mediaDevices.getUserMedia(c);
  const parsed = () => env.msgs.filter((m) => m.startsWith('SBVOICE:' + nonce + ':')).map((m) => JSON.parse(m.slice(('SBVOICE:' + nonce + ':').length)));
  try {
    if (name === 'insecure') { out.api = typeof api(); return out; }
    if (name === 'mic_blocked') { try { await gum({ audio: true }); out.rejected = false; } catch (e) { out.rejected = e.name; } out.events = parsed().map((e) => e.ev); }
    if (name === 'plain_mute') { const s = await gum({ audio: true }); const t = s.getAudioTracks()[0]; out.label = t.label; api().mute(true); out.afterMute = t.enabled; api().mute(false); out.afterUnmute = t.enabled; out.events = parsed(); out.status = api().status(); }
    if (name === 'changer') {
      const s = await gum({ audio: true }); const t = s.getAudioTracks()[0]; out.label = t.label; const c = env.ctxs[0]; const orig = env.calls.length;
      const V = load(dspSrc), sr = 48000, input = tone(440, sr, 1.5), res = new Float32Array(input.length);
      for (let i = 0; i < input.length; i += 2048) { const n = Math.min(2048, input.length - i); const o = new Float32Array(n); c.sp.onaudioprocess({ inputBuffer: { getChannelData: () => input.subarray(i, i + n) }, outputBuffer: { getChannelData: () => o } }); res.set(o, i); }
      out.peak = peak(res.subarray(Math.round(res.length * 0.4)), sr, 150, 1800);
      out.status = api().status(); api().set({ pitch: 0 }); out.afterSet = 'ok'; api().mute(true); const o = new Float32Array(2048); for (let k = 0; k < 4; k++) c.sp.onaudioprocess({ inputBuffer: { getChannelData: () => input.subarray(0, 2048) }, outputBuffer: { getChannelData: () => o } }); out.mutedMax = Math.max(...Array.from(o).map(Math.abs));
      t.stop(); out.origStopped = s.getAudioTracks().length >= 0; out.ctxClosed = c.closed; out.statusAfter = api().status(); out.events = parsed().map((e) => e.ev);
    }
    if (name === 'video_blocked') { const s = await gum({ audio: true, video: true }); out.videoTracks = s.getVideoTracks().length; out.call = env.calls[0]; try { await gum({ video: true }); out.vidOnly = false; } catch (e) { out.vidOnly = e.name; } }
    if (name === 'site_profile') { const s = await gum({ audio: true }); out.label = s.getAudioTracks()[0].label; }
    if (name === 'route') { const s = await gum({ audio: true }); out.label = s.getAudioTracks()[0].label; out.calls = env.calls; out.events = parsed().map((e) => e.ev); }
    if (name === 'allow_api') { const s = await gum({ audio: true, video: true }); const a = s.getAudioTracks()[0], v = s.getVideoTracks()[0]; api().allow(false, true); out.micOff = a.enabled; api().allow(true, true); out.micOn = a.enabled; api().cam(false); out.camOff = v.enabled; api().cam(true); out.camOn = v.enabled; api().allow(true, false); out.camPolicyOff = v.enabled; }
    if (name === 'speak') { try { await api().speak('AAAA'); out.noCall = false; } catch (e) { out.noCall = e.message; } await gum({ audio: true }); out.spoke = await api().speak('AAAA', { monitor: true }); api().stopSpeak(); out.events = parsed().map((e) => e.ev); }
    if (name === 'native') { out.ts = vm.runInContext('MediaDevices.prototype.getUserMedia.toString()', env.context); out.tsFn = vm.runInContext('Function.prototype.toString.toString()', env.context); const enumerable = Object.keys(env.context).some((k) => k.startsWith('__sbv')); out.leak = enumerable; }
  } catch (e) { out.err = String(e.stack || e); }
  return out;
}

let buf = ''; process.stdin.on('data', (d) => (buf += d));
process.stdin.on('end', async () => {
  const inp = JSON.parse(buf), res = { dsp: dspTests(inp.dsp), cases: [] };
  for (const c of inp.cases) res.cases.push(await scenario(c.scenario, c.script, c.host, c.nonce, inp.dsp));
  process.stdout.write(JSON.stringify(res));
});
