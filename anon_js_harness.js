'use strict';
/* anon_js_harness.js - runs the Anonymous Mode page script against a mock browser, in Node.
 * stdin : JSON array of {script}   stdout: JSON array of probe results (one per case) */
const vm = require('vm');

function makeContext(host) {
  const logs = [];
  class Navigator {
    get hardwareConcurrency() { return 16; } get deviceMemory() { return 32; } get maxTouchPoints() { return 10; }
    get platform() { return 'Linux x86_64'; } get languages() { return ['hi-IN', 'hi']; } get language() { return 'hi-IN'; }
    get userAgentData() { return { brands: [] }; } get connection() { return { rtt: 50 }; } get gpu() { return {}; }
    getBattery() { return Promise.resolve({ level: 0.5 }); }
  }
  class Screen {
    get width() { return 2560; } get height() { return 1440; } get availWidth() { return 2560; } get availHeight() { return 1400; }
    get availLeft() { return 0; } get availTop() { return 0; } get colorDepth() { return 30; } get pixelDepth() { return 30; }
  }
  class MediaDevices { enumerateDevices() { return Promise.resolve([{ kind: 'audioinput', label: 'Real Mic' }]); } }
  class HTMLCanvasElement {
    constructor() { this.width = 0; this.height = 0; this.buf = null; }
    getContext() { return new CanvasRenderingContext2D(this); }
    toDataURL() { let s = 0; const b = this.buf || []; for (let i = 0; i < b.length; i++) s = (s * 31 + b[i]) >>> 0; return 'data:' + s; }
    toBlob() { return this.toDataURL(); }
  }
  class CanvasRenderingContext2D {
    constructor(c) { this.c = c; }
    drawImage(src) { this.c.buf = Uint8ClampedArray.from(src.buf || []); }
    getImageData(x, y, w, h) { return { data: Uint8ClampedArray.from(this.c.buf || []) }; }
    putImageData(id) { this.c.buf = Uint8ClampedArray.from(id.data); }
    fillSolid(r, g, b) { this.c.buf = new Uint8ClampedArray(this.c.width * this.c.height * 4); for (let i = 0; i < this.c.buf.length; i += 4) { this.c.buf[i] = r; this.c.buf[i + 1] = g; this.c.buf[i + 2] = b; this.c.buf[i + 3] = 255; } }
  }
  class WebGLRenderingContext { getParameter(p) { return 'REAL-' + p; } }
  class AudioBuffer {
    constructor() { this.a = new Float32Array(2000); }
    getChannelData() { return this.a; }
    copyFromChannel(dest) { dest.fill(0); }
  }
  class AnalyserNode { getFloatFrequencyData(arr) { arr.fill(-100); } }
  class RTCPeerConnection {
    constructor(cfg) { this.cfg = Object.assign({ iceTransportPolicy: 'all' }, cfg || {}); }
    getConfiguration() { return this.cfg; } setConfiguration(c) { this.cfg = Object.assign({}, c); } close() {}
  }
  const head = { firstChild: null, insertBefore(n) { head.inserted = n; } };
  const ctx = {
    Navigator, Screen, MediaDevices, HTMLCanvasElement, CanvasRenderingContext2D, WebGLRenderingContext,
    AudioBuffer, AnalyserNode, RTCPeerConnection, webkitRTCPeerConnection: RTCPeerConnection, DOMException,
    MutationObserver: class { observe() {} disconnect() {} },
    document: { head, createElement: (n) => (n === 'canvas' ? new HTMLCanvasElement() : { name: '', content: '' }), documentElement: {} },
    console: { debug: (m) => logs.push(String(m)), log() {} },
    setTimeout, clearTimeout, Promise, Intl, Date, Reflect, WeakSet, WeakMap, Object, Math, JSON, Uint8ClampedArray, Float32Array,
    queryLocalFonts: () => Promise.resolve([{ family: 'Real Font' }]),
  };
  ctx.navigator = new Navigator(); ctx.screen = new Screen(); ctx.navigator.mediaDevices = new MediaDevices();
  Object.defineProperty(Navigator.prototype, 'mediaDevices', { get() { return ctx.navigator.__md || (ctx.navigator.__md = new MediaDevices()); }, configurable: true });
  ctx.location = { hostname: host || 'example.com' }; ctx.top = ctx;
  ctx.window = ctx; ctx.globalThis = ctx;
  return { context: vm.createContext(ctx), logs };
}

const PROBE = `(async () => {
  const out = {}, nav = navigator;
  out.cores = nav.hardwareConcurrency; out.mem = nav.deviceMemory; out.touch = nav.maxTouchPoints; out.platform = nav.platform;
  out.langs = nav.languages.join(); out.lang = nav.language; out.ua = typeof nav.userAgentData; out.conn = typeof nav.connection; out.gpu = typeof nav.gpu;
  out.w = screen.width; out.h = screen.height; out.depth = screen.colorDepth;
  out.tz = new Date().getTimezoneOffset(); out.zone = new Intl.DateTimeFormat().resolvedOptions().timeZone;
  out.dtfInstance = (new Intl.DateTimeFormat()) instanceof Intl.DateTimeFormat;
  out.localeStr = new Date(0).toLocaleString('en-US');
  const c = document.createElement('canvas'); c.width = 64; c.height = 64; const x = c.getContext('2d'); x.fillSolid(100, 150, 200);
  const d = x.getImageData(0, 0, 64, 64).data; let diff = 0;
  for (let i = 0; i < d.length; i += 4) if (d[i] !== 100 || d[i + 1] !== 150 || d[i + 2] !== 200) diff++;
  out.canvasDiff = diff; out.url1 = c.toDataURL(); out.url2 = c.toDataURL();
  out.glRenderer = new WebGLRenderingContext().getParameter(37446); out.glVendor = new WebGLRenderingContext().getParameter(37445); out.glOther = new WebGLRenderingContext().getParameter(7936);
  const ab = new AudioBuffer(); const a1 = ab.getChannelData(0); let nz = 0; for (const v of a1) if (v !== 0) nz++; out.audioNZ = nz;
  const snap = Array.from(a1.slice(0, 300)); ab.getChannelData(0); out.audioStable = JSON.stringify(snap) === JSON.stringify(Array.from(a1.slice(0, 300)));
  out.rtc = (typeof RTCPeerConnection === 'undefined' || RTCPeerConnection === undefined) ? 'undef' : new RTCPeerConnection({ iceServers: [] }).getConfiguration().iceTransportPolicy;
  out.rtcInstance = (typeof RTCPeerConnection === 'function') ? (new RTCPeerConnection() instanceof RTCPeerConnection) : null;
  out.battery = await navigator.getBattery().then(() => 'ok', (e) => 'rejected:' + e.name);
  out.media = (await navigator.mediaDevices.enumerateDevices()).length;
  out.fonts = (await queryLocalFonts()).length;
  out.batToStr = navigator.getBattery.toString(); out.fnToStr = Function.prototype.toString.toString();
  await new Promise((r) => setTimeout(r, 700));
  return out;
})()`;

async function runCase(script, host) {
  const { context, logs } = makeContext(host);
  let err = null;
  try { vm.runInContext(script, context); } catch (e) { err = String(e && e.stack || e); }
  const out = await vm.runInContext(PROBE, context);
  out.scriptError = err; out.messages = logs;
  return out;
}

let buf = '';
process.stdin.on('data', (d) => (buf += d));
process.stdin.on('end', async () => {
  const cases = JSON.parse(buf), res = [];
  for (const c of cases) res.push(await runCase(c.script, c.host));
  process.stdout.write(JSON.stringify(res));
});
