"""Media player controls for video and audio on web pages.

* A small control bar appears on top of any <video> you hover: back / play-pause / forward 10 s, speed,
  loop and mute - on every site, whatever the site's own player offers.
* The same actions are available from the browser's Media menu and keyboard (F7 / F8 / F9 ...), for the
  video or audio that is playing in the current tab.
The script lives in Qt's isolated world: it can use the page's DOM but the page cannot see or change it.
"""
import json

SCRIPT = r"""
(function () {
  'use strict';
  if (window.__lpMedia) return;
  var SPEEDS = [0.5, 0.75, 1, 1.25, 1.5, 1.75, 2, 3];
  var host = null, bar = null, cur = null, hideT = 0;

  function allMedia(doc, out) {
    try {
      Array.prototype.forEach.call(doc.querySelectorAll('video,audio'), function (m) { out.push(m); });
      Array.prototype.forEach.call(doc.querySelectorAll('iframe'), function (f) {
        try { if (f.contentDocument) allMedia(f.contentDocument, out); } catch (e) {}
      });
    } catch (e) {}
    return out;
  }
  function primary() {
    var list = allMedia(document, []);
    var playing = list.filter(function (m) { return !m.paused && !m.ended; });
    var pool = playing.length ? playing : list;
    pool.sort(function (a, b) { return (b.videoWidth * b.videoHeight || 0) - (a.videoWidth * a.videoHeight || 0); });
    return pool[0] || null;
  }
  function nextSpeed(r, dir) {
    var i = 0, best = 1e9;
    SPEEDS.forEach(function (s, k) { var d = Math.abs(s - r); if (d < best) { best = d; i = k; } });
    return SPEEDS[Math.max(0, Math.min(SPEEDS.length - 1, i + dir))];
  }
  function info(m) {
    return m ? { has: true, paused: m.paused, time: m.currentTime, duration: isFinite(m.duration) ? m.duration : 0,
                 rate: m.playbackRate, muted: m.muted, loop: m.loop, kind: m.tagName.toLowerCase() } : { has: false };
  }
  function run(m, cmd, arg) {
    if (!m) return;
    if (cmd === 'toggle') { m.paused ? m.play() : m.pause(); }
    else if (cmd === 'play') m.play();
    else if (cmd === 'pause') m.pause();
    else if (cmd === 'seek') m.currentTime = Math.max(0, Math.min(m.duration || 1e9, m.currentTime + Number(arg || 0)));
    else if (cmd === 'speed') m.playbackRate = arg === 'faster' ? nextSpeed(m.playbackRate, 1) :
                                                arg === 'slower' ? nextSpeed(m.playbackRate, -1) : Number(arg) || 1;
    else if (cmd === 'loop') m.loop = !m.loop;
    else if (cmd === 'mute') m.muted = !m.muted;
  }
  window.__lpMedia = function (cmd, arg) {
    var m = primary(); run(m, cmd, arg);
    return JSON.stringify(info(m));
  };
  window.__lpMediaAll = function (cmd) { allMedia(document, []).forEach(function (m) { run(m, cmd); }); return 'ok'; };

  // ---- hover control bar on <video>
  function build() {
    if (host) return;
    host = document.createElement('div');
    host.style.cssText = 'all:initial;position:fixed;left:0;top:0;width:0;height:0;z-index:2147483647';
    var root = host.attachShadow({ mode: 'closed' });
    root.innerHTML = '<style>.b{position:fixed;display:none;gap:2px;padding:3px;border-radius:8px;background:rgba(20,20,20,.78);' +
      'font:13px system-ui,sans-serif;color:#fff;user-select:none;pointer-events:auto}' +
      '.b button{all:unset;cursor:pointer;padding:3px 7px;border-radius:5px}.b button:hover{background:rgba(255,255,255,.22)}' +
      '.on{background:rgba(80,160,255,.55)!important}</style><div class="b">' +
      '<button data-c="seek" data-a="-10" title="Back 10 s">\u23EA10</button>' +
      '<button data-c="toggle" title="Play / pause">\u23EF</button>' +
      '<button data-c="seek" data-a="10" title="Forward 10 s">10\u23E9</button>' +
      '<button data-c="speed" data-a="slower" title="Slower">\u2212</button><button data-s="1" title="Speed: click for 1x">1x</button>' +
      '<button data-c="speed" data-a="faster" title="Faster">+</button>' +
      '<button data-c="loop" title="Loop">\uD83D\uDD01</button><button data-c="mute" title="Mute">\uD83D\uDD07</button></div>';
    bar = root.querySelector('.b');
    bar.addEventListener('click', function (e) {
      var b = e.target.closest ? e.target.closest('button') : null; if (!b || !cur) return;
      e.stopPropagation(); e.preventDefault();
      if (b.dataset.s) cur.playbackRate = 1; else run(cur, b.dataset.c, b.dataset.a);
      refresh();
    }, true);
    ['mousedown', 'mouseup', 'pointerdown', 'dblclick'].forEach(function (t) {
      bar.addEventListener(t, function (e) { e.stopPropagation(); }, true);
    });
    (document.fullscreenElement || document.documentElement).appendChild(host);
  }
  function refresh() {
    if (!bar || !cur) return;
    bar.querySelector('[data-s]').textContent = (Math.round(cur.playbackRate * 100) / 100) + 'x';
    bar.querySelector('[data-c=loop]').className = cur.loop ? 'on' : '';
    bar.querySelector('[data-c=mute]').className = cur.muted ? 'on' : '';
  }
  function show(v) {
    var r = v.getBoundingClientRect();
    if (r.width < 220 || r.height < 120) return;
    build(); cur = v; refresh();
    bar.style.display = 'flex'; bar.style.left = Math.max(4, r.left + 8) + 'px'; bar.style.top = Math.max(4, r.top + 8) + 'px';
    clearTimeout(hideT); hideT = setTimeout(function () { bar.style.display = 'none'; }, 2600);
  }
  document.addEventListener('mousemove', function (e) {
    if (document.fullscreenElement) return;
    var els = document.elementsFromPoint(e.clientX, e.clientY), v = null;
    for (var i = 0; i < els.length; i++) if (els[i].tagName === 'VIDEO') { v = els[i]; break; }
    if (v) show(v);
  }, true);
})();
"""


def js(cmd, arg=None):
    """JavaScript for one command on the main media of a page. Run it in the ApplicationWorld."""
    return f"window.__lpMedia && window.__lpMedia({json.dumps(cmd)}, {json.dumps(arg)})"


def js_all(cmd):
    return f"window.__lpMediaAll && window.__lpMediaAll({json.dumps(cmd)})"
