"""Tests for camerajs.py: config sanitization, pass-through detection, and Node execution against a mock MediaDevices."""
import json
import os
import shutil
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import camerajs as cj

results = []


def check(name, ok, extra=""):
    results.append(bool(ok))
    print(("PASS  " if ok else "FAIL  ") + name + (f"   [{extra}]" if extra else ""))


# 1. Config sanitization
c_def = cj.clean_camera_config({})
check("default camera config is live, 24 fps, 1280x720, no effects",
      c_def["mode"] == "live" and c_def["fps"] == 24 and c_def["width"] == 1280 and c_def["height"] == 720
      and not cj.has_visual_effects(c_def))

c_bad = cj.clean_camera_config({"mode": "invalid", "fps": 999, "brightness": -50, "contrast": "bad", "filter": "nope"})
check("invalid/out-of-range camera config is clamped safely",
      c_bad["mode"] == "live" and c_bad["fps"] == 30 and c_bad["brightness"] == 50
      and c_bad["contrast"] == 100 and c_bad["filter"] == "none", str(c_bad))

check("mirror or filter triggers canvas pipeline",
      cj.has_visual_effects({"mirror": True}) and cj.has_visual_effects({"filter": "cyber"}))
check("file mode and card mode trigger canvas pipeline",
      cj.has_visual_effects({"mode": "file"}) and cj.has_visual_effects({"mode": "card"}))

# 2. Node.js runtime tests
if not shutil.which("node"):
    print("SKIP  node is not installed - camera JS tests skipped")
else:
    harness = r"""
const vm = require('vm');
const fs = require('fs');
const payload = JSON.parse(fs.readFileSync(0, 'utf8'));

function makeEnv(script) {
  let calls = [];
  let timers = [];
  class Track {
    constructor(kind, label) { this.kind = kind; this.label = label; this.enabled = true; this.stopped = false; }
    stop() { this.stopped = true; }
  }
  class MediaStream {
    constructor(t) { this._t = (t || []).slice(); }
    getAudioTracks() { return this._t.filter(x => x.kind === 'audio'); }
    getVideoTracks() { return this._t.filter(x => x.kind === 'video'); }
  }
  class MediaDevices {
    async getUserMedia(c) {
      calls.push(JSON.parse(JSON.stringify(c)));
      const t = [];
      if (c.audio) t.push(new Track('audio', 'RealMic'));
      if (c.video) t.push(new Track('video', 'RealCam'));
      return new MediaStream(t);
    }
  }
  function makeCanvas() {
    return {
      width: 0, height: 0,
      getContext() {
        return {
          filter: 'none', fillStyle: '', font: '', textAlign: '', textBaseline: '',
          fillRect() {}, beginPath() {}, arc() {}, fill() {}, fillText() {},
          save() {}, restore() {}, translate() {}, scale() {}, drawImage() {},
        };
      },
      captureStream(fps) { return new MediaStream([new Track('video', 'CanvasCam:' + fps)]); },
    };
  }
  const ctx = {
    MediaStream, MediaDevices,
    document: { createElement: (tag) => tag === 'canvas' ? makeCanvas() : { muted: false, loop: false, playsInline: false, autoplay: false, play: () => Promise.resolve(), pause() {}, removeAttribute() {} } },
    Image: class { constructor() { this.complete = true; this.naturalWidth = 640; this.naturalHeight = 480; } },
    setTimeout: (fn, ms) => { const id = timers.length + 1; timers.push({ id, ms }); return id; },
    clearTimeout: () => {},
  };
  ctx.window = ctx; ctx.globalThis = ctx;
  ctx.navigator = { mediaDevices: new MediaDevices() };
  vm.createContext(ctx);
  vm.runInContext(script, ctx);
  return { ctx, calls, timers };
}

(async () => {
  const out = {};
  // A: live pass-through (zero canvas overhead)
  const a = makeEnv(payload.live);
  const sa = await a.ctx.navigator.mediaDevices.getUserMedia({ audio: true, video: true });
  out.liveLabel = sa.getVideoTracks()[0].label;
  out.liveTimers = a.timers.length;
  out.liveStatus = a.ctx.__sbCam_test.status();

  // B: file mode (image upload)
  const b = makeEnv(payload.file);
  const sb = await b.ctx.navigator.mediaDevices.getUserMedia({ video: true });
  const tb = sb.getVideoTracks()[0];
  out.fileLabel = tb.label;
  out.fileCalls = b.calls.length;
  out.fileStatus = b.ctx.__sbCam_test.status();
  tb.stop();
  out.fileAfterStop = b.ctx.__sbCam_test.status();

  // C: card mode with eco drop
  const c = makeEnv(payload.card);
  c.ctx.__sbCam_test.setEco(true);
  const sc = await c.ctx.navigator.mediaDevices.getUserMedia({ video: true });
  out.cardLabel = sc.getVideoTracks()[0].label;
  out.cardCalls = c.calls.length;
  out.cardFps = c.ctx.__sbCam_test.status().fps;

  // D: live mirror effect wraps real webcam
  const d = makeEnv(payload.mirror);
  const sd = await d.ctx.navigator.mediaDevices.getUserMedia({ video: true });
  out.mirrorLabel = sd.getVideoTracks()[0].label;
  out.mirrorCalls = d.calls.length;

  process.stdout.write(JSON.stringify(out));
})();
"""
    payload = {
        "live": cj.build_camera_script({"mode": "live"}, nonce="test"),
        "file": cj.build_camera_script({"mode": "file", "media_type": "image", "media_url": "data:image/png;base64,AAAA", "fps": 24}, nonce="test"),
        "card": cj.build_camera_script({"mode": "card", "card_text": "Away", "fps": 24}, nonce="test"),
        "mirror": cj.build_camera_script({"mode": "live", "mirror": True, "fps": 20}, nonce="test"),
    }
    p = subprocess.run(["node", "-e", harness], input=json.dumps(payload), capture_output=True, text=True, timeout=30)
    if p.returncode != 0:
        print(p.stderr)
        check("node harness ran", False)
    else:
        R = json.loads(p.stdout)
        check("live mode with no effects is true pass-through (zero timers/canvas)",
              R["liveLabel"] == "RealCam" and R["liveTimers"] == 0 and R["liveStatus"]["passThrough"] is True, str(R["liveStatus"]))
        check("file mode outputs canvas stream without touching real webcam",
              R["fileLabel"] == "CanvasCam:24" and R["fileCalls"] == 0 and R["fileStatus"]["canvasActive"] is True, str(R))
        check("file mode stop() cleans up active canvas session",
              R["fileAfterStop"]["canvasActive"] is False)
        check("card mode outputs privacy slate; eco mode caps fps to 15",
              R["cardLabel"] == "CanvasCam:15" and R["cardCalls"] == 0 and R["cardFps"] == 15)
        check("live mirror mode wraps real webcam into canvas stream",
              R["mirrorLabel"] == "CanvasCam:20" and R["mirrorCalls"] == 1)

print()
print(f"{sum(results)}/{len(results)} passed")
print("CAMERAJS PASSED" if all(results) else "CAMERAJS FAILED")
sys.exit(0 if all(results) else 1)
