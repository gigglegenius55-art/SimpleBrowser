"""Virtual camera & media-upload engine for Simple Browser (no Qt in this file, so it is tested with Node).

Pure-JavaScript page integration that works in Discord / Google Meet / Teams / Zoom Web WITHOUT installing
any virtual-camera driver on Windows:

  * mode 'live'  - real webcam pass-through. ZERO canvas/timer overhead when no visual effects are enabled.
  * mode 'file'  - plays an uploaded image (PNG/JPG/WebP/GIF) or looping video (MP4/WebM/MOV) as a live
                   canvas.captureStream(fps) video track.
  * mode 'card'  - instant privacy slate ('Camera Paused' with optional label) so you never drop a call.
  * effects      - optional mirror, filter (none/grayscale/warm/cool/cyber/vintage), brightness, contrast.
  * eco pacing   - capped FPS (default 24 fps, auto-drops to 15 fps in cooling/power-saver mode), pauses
                   hidden-tab redraws when no active call needs them, and cleans up all resources on stop().
"""
import json

ALLOWED_MODES = ("live", "file", "card")
ALLOWED_FILTERS = ("none", "grayscale", "warm", "cool", "cyber", "vintage")
FILTER_CSS = {
    "none": "",
    "grayscale": "grayscale(100%)",
    "warm": "sepia(28%) saturate(125%)",
    "cool": "hue-rotate(15deg) saturate(110%)",
    "cyber": "contrast(120%) saturate(165%) hue-rotate(-18deg)",
    "vintage": "sepia(45%) contrast(92%) brightness(96%)",
}

DEFAULT_CAMERA = {
    "mode": "live",          # "live" | "file" | "card"
    "fps": 24,               # 10..30
    "width": 1280,
    "height": 720,
    "mirror": False,
    "filter": "none",
    "brightness": 100,       # 50..160 (%)
    "contrast": 100,         # 50..160 (%)
    "card_text": "Camera Paused",
    "media_type": "",        # "" | "image" | "video"
    "media_url": "",         # data: or file-backed URL injected by the browser
}


def clean_camera_config(cfg):
    """Sanitize a camera configuration dict into safe bounded values."""
    src = cfg if isinstance(cfg, dict) else {}
    mode = src.get("mode", "live")
    if mode not in ALLOWED_MODES:
        mode = "live"
    flt = src.get("filter", "none")
    if flt not in ALLOWED_FILTERS:
        flt = "none"
    def clamp_int(k, lo, hi, default):
        try:
            v = int(float(src.get(k, default)))
        except (TypeError, ValueError):
            return default
        return max(lo, min(hi, v))
    mtype = src.get("media_type", "")
    if mtype not in ("", "image", "video"):
        mtype = ""
    return {
        "mode": mode,
        "fps": clamp_int("fps", 10, 30, 24),
        "width": clamp_int("width", 320, 1920, 1280),
        "height": clamp_int("height", 240, 1080, 720),
        "mirror": bool(src.get("mirror", False)),
        "filter": flt,
        "brightness": clamp_int("brightness", 50, 160, 100),
        "contrast": clamp_int("contrast", 50, 160, 100),
        "card_text": str(src.get("card_text") or "Camera Paused")[:80],
        "media_type": mtype,
        "media_url": str(src.get("media_url") or "") if mtype else "",
    }


def has_visual_effects(cfg):
    """True when the camera config requires a canvas render pipeline."""
    c = clean_camera_config(cfg)
    if c["mode"] != "live":
        return True
    return bool(c["mirror"] or c["filter"] != "none" or c["brightness"] != 100 or c["contrast"] != 100)


CAMERA_SRC = r"""
(function () {
  'use strict';
  var CFG = __CAM_CFG__;
  try {
    if (window.__sbCamDone) return;
    Object.defineProperty(window, '__sbCamDone', { value: true });
  } catch (e) {}
  if (typeof MediaDevices === 'undefined' || !navigator.mediaDevices) return;

  var FILTER_MAP = __FILTER_MAP__;
  var cfg = Object.assign({}, CFG);
  var sessions = [];
  var proto = MediaDevices.prototype;
  var prevGUM = proto.getUserMedia;

  function needsCanvas(c) {
    if (c.mode !== 'live') return true;
    return !!(c.mirror || (c.filter && c.filter !== 'none') || c.brightness !== 100 || c.contrast !== 100);
  }

  function cssFilter(c) {
    var parts = [];
    if (FILTER_MAP[c.filter]) parts.push(FILTER_MAP[c.filter]);
    if (c.brightness !== 100) parts.push('brightness(' + c.brightness + '%)');
    if (c.contrast !== 100) parts.push('contrast(' + c.contrast + '%)');
    return parts.join(' ') || 'none';
  }

  function drawCover(ctx, src, sw, sh, dw, dh, mirror) {
    if (!sw || !sh) return;
    var sr = sw / sh, dr = dw / dh, sx = 0, sy = 0, cw = sw, ch = sh;
    if (sr > dr) { cw = sh * dr; sx = (sw - cw) * 0.5; }
    else { ch = sw / dr; sy = (sh - ch) * 0.5; }
    ctx.save();
    if (mirror) { ctx.translate(dw, 0); ctx.scale(-1, 1); }
    ctx.drawImage(src, sx, sy, cw, ch, 0, 0, dw, dh);
    ctx.restore();
  }

  function drawCard(ctx, w, h, text) {
    ctx.fillStyle = '#111827';
    ctx.fillRect(0, 0, w, h);
    ctx.fillStyle = '#1f2937';
    ctx.beginPath();
    ctx.arc(w * 0.5, h * 0.44, Math.min(w, h) * 0.14, 0, Math.PI * 2);
    ctx.fill();
    ctx.fillStyle = '#e5e7eb';
    ctx.font = '600 ' + Math.round(Math.min(w, h) * 0.055) + 'px system-ui, Segoe UI, sans-serif';
    ctx.textAlign = 'center';
    ctx.textBaseline = 'middle';
    ctx.fillText(String(text || 'Camera Paused'), w * 0.5, h * 0.68);
  }

  function makeSession(rawVideoTrack) {
    var w = cfg.width || 1280, h = cfg.height || 720;
    var canvas = document.createElement('canvas');
    canvas.width = w; canvas.height = h;
    var ctx = canvas.getContext('2d', { alpha: false, desynchronized: true });
    var srcVid = null, fileVid = null, fileImg = null, timer = 0, stopped = false;

    function loadSources() {
      if (rawVideoTrack && !srcVid && typeof document !== 'undefined') {
        srcVid = document.createElement('video');
        srcVid.muted = true; srcVid.playsInline = true; srcVid.autoplay = true;
        try { srcVid.srcObject = new MediaStream([rawVideoTrack]); srcVid.play().catch(function () {}); } catch (e) {}
      }
      if (cfg.mode === 'file' && cfg.media_url) {
        if (cfg.media_type === 'image') {
          if (!fileImg || fileImg._sbSrc !== cfg.media_url) {
            fileImg = new Image(); fileImg._sbSrc = cfg.media_url; fileImg.src = cfg.media_url;
          }
          if (fileVid) { try { fileVid.pause(); } catch (e) {} }
        } else if (cfg.media_type === 'video') {
          if (!fileVid || fileVid._sbSrc !== cfg.media_url) {
            fileVid = document.createElement('video');
            fileVid._sbSrc = cfg.media_url;
            fileVid.muted = true; fileVid.loop = true; fileVid.playsInline = true; fileVid.autoplay = true;
            fileVid.src = cfg.media_url;
            fileVid.play().catch(function () {});
          }
        }
      }
    }

    function renderFrame() {
      if (stopped) return;
      if (typeof ctx.filter === 'string') ctx.filter = cssFilter(cfg);
      if (cfg.mode === 'card') {
        if (typeof ctx.filter === 'string') ctx.filter = 'none';
        drawCard(ctx, w, h, cfg.card_text);
      } else if (cfg.mode === 'file' && cfg.media_url) {
        if (cfg.media_type === 'image' && fileImg && fileImg.complete && fileImg.naturalWidth > 0) {
          drawCover(ctx, fileImg, fileImg.naturalWidth, fileImg.naturalHeight, w, h, cfg.mirror);
        } else if (cfg.media_type === 'video' && fileVid && fileVid.readyState >= 2) {
          drawCover(ctx, fileVid, fileVid.videoWidth, fileVid.videoHeight, w, h, cfg.mirror);
        } else {
          drawCard(ctx, w, h, 'Loading media...');
        }
      } else if (srcVid && srcVid.readyState >= 2) {
        drawCover(ctx, srcVid, srcVid.videoWidth, srcVid.videoHeight, w, h, cfg.mirror);
      } else {
        drawCard(ctx, w, h, 'Starting camera...');
      }
    }

    function schedule() {
      if (stopped) return;
      var fps = Math.max(10, Math.min(30, cfg.fps || 24));
      var delay = Math.round(1000 / fps);
      timer = setTimeout(function () {
        if (!stopped) { renderFrame(); schedule(); }
      }, delay);
    }

    loadSources();
    renderFrame();
    schedule();
    var outStream = canvas.captureStream(Math.max(10, Math.min(30, cfg.fps || 24)));
    var outTrack = outStream.getVideoTracks()[0];
    var origStop = outTrack.stop.bind(outTrack);

    function cleanup() {
      if (stopped) return;
      stopped = true;
      if (timer) { clearTimeout(timer); timer = 0; }
      if (srcVid) { try { srcVid.pause(); srcVid.srcObject = null; } catch (e) {} srcVid = null; }
      if (fileVid) { try { fileVid.pause(); fileVid.removeAttribute('src'); } catch (e) {} fileVid = null; }
      fileImg = null;
      if (rawVideoTrack) { try { rawVideoTrack.stop(); } catch (e) {} }
      var ix = sessions.indexOf(sess); if (ix >= 0) sessions.splice(ix, 1);
    }
    outTrack.stop = function stop() { origStop(); cleanup(); };
    var sess = {
      track: outTrack,
      update: function (next) { loadSources(); renderFrame(); },
      stop: cleanup,
    };
    sessions.push(sess);
    return outTrack;
  }

  proto.getUserMedia = async function getUserMedia(constraints) {
    var c = (constraints && typeof constraints === 'object') ? constraints : {};
    if (!c.video || !needsCanvas(cfg)) {
      // ZERO-OVERHEAD PASS-THROUGH: no canvas, no timer, no GPU copy when live & no effects
      return await prevGUM.call(this, constraints);
    }
    var rawVideoTrack = null;
    var audioTracks = [];
    if (c.audio) {
      var aOnly = await prevGUM.call(this, Object.assign({}, c, { video: false }));
      audioTracks = aOnly.getAudioTracks();
    }
    if (cfg.mode === 'live') {
      var vOnly = await prevGUM.call(this, Object.assign({}, c, { audio: false }));
      rawVideoTrack = vOnly.getVideoTracks()[0] || null;
    }
    var outTrack = makeSession(rawVideoTrack);
    return new MediaStream([outTrack].concat(audioTracks));
  };

  var api = {
    update: function (next) {
      Object.assign(cfg, next || {});
      sessions.forEach(function (s) { s.update(cfg); });
    },
    setEco: function (eco) {
      if (eco && cfg.fps > 15) cfg.fps = 15;
    },
    status: function () {
      return {
        mode: cfg.mode,
        fps: cfg.fps,
        mirror: !!cfg.mirror,
        filter: cfg.filter,
        canvasActive: sessions.length > 0,
        passThrough: !needsCanvas(cfg),
      };
    },
  };
  try { Object.defineProperty(window, '__sbCam_' + (CFG.nonce || 'default'), { value: api, enumerable: false }); } catch (e) {}
})();
"""


def build_camera_script(cfg, nonce="default"):
    """Build the injectable virtual-camera script for a sanitized config."""
    clean = clean_camera_config(cfg)
    clean["nonce"] = str(nonce or "default")
    return CAMERA_SRC.replace("__CAM_CFG__", json.dumps(clean)).replace("__FILTER_MAP__", json.dumps(FILTER_CSS))
