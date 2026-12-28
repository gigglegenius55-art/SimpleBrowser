"""YouTube ad removal (page script, runs only on youtube.com / youtube-nocookie.com).

Network rules cannot do this alone: YouTube sends the ads inside the same data as the video. So this script
 1. removes the ad fields (adPlacements, playerAds, adSlots ...) from YouTube's data before the player reads it
    (the first page data, fetch() answers and JSON.parse),
 2. if an ad still starts: mutes it, jumps to its end and clicks 'Skip', then puts your sound and speed back,
 3. hides ad containers (home-page ad rows, banners, companion ads, the 'ad blockers' warning).
YouTube changes its page often and some streams (live, some premieres) carry ads in the video itself: treat this as best effort."""

SELECTORS = ["#masthead-ad", "#player-ads", ".video-ads", ".ytp-ad-module", ".ytp-ad-overlay-container", ".ytp-ad-image-overlay",
             "ytd-ad-slot-renderer", "ytd-in-feed-ad-layout-renderer", "ytd-display-ad-renderer", "ytd-promoted-sparkles-web-renderer",
             "ytd-promoted-video-renderer", "ytd-banner-promo-renderer", "ytd-statement-banner-renderer", "ytd-companion-slot-renderer",
             "ytd-action-companion-ad-renderer", "ytd-player-legacy-desktop-watch-ads-renderer", "ytm-promoted-sparkles-web-renderer",
             "ytd-enforcement-message-view-model", "tp-yt-iron-overlay-backdrop.opened"]

SCRIPT = r"""
(function () {
  if (window.__sbYt) return;
  if (!/(^|\.)youtube(-nocookie)?\.com$/.test(location.hostname)) return;
  Object.defineProperty(window, '__sbYt', { value: 1 });
  var KEYS = ['adPlacements', 'playerAds', 'adSlots', 'adBreakHeartbeatParams', 'adBreakParams'];
  function strip(o, d) {
    d = d || 0;
    if (!o || typeof o !== 'object' || d > 4) return o;
    for (var i = 0; i < KEYS.length; i++) if (KEYS[i] in o) { try { delete o[KEYS[i]]; } catch (e) {} }
    if (o.playerResponse) strip(o.playerResponse, d + 1);
    if (o.response) strip(o.response, d + 1);
    if (Array.isArray(o)) for (var j = 0; j < o.length && j < 8; j++) strip(o[j], d + 1);
    return o;
  }
  var parse = JSON.parse;
  JSON.parse = function (t, r) { return strip(parse.call(this, t, r)); };
  var rjson = Response.prototype.json;
  Response.prototype.json = function () { return rjson.call(this).then(function (o) { return strip(o); }); };
  var pr;
  try { Object.defineProperty(window, 'ytInitialPlayerResponse', { configurable: true, get: function () { return pr; }, set: function (v) { pr = strip(v); } }); } catch (e) {}

  var css = '__SELECTORS__{display:none!important}';
  function addStyle() {
    var host = document.head || document.documentElement;
    if (!host) { setTimeout(addStyle, 5); return; }
    var s = document.createElement('style'); s.textContent = css; host.appendChild(s);
  }
  addStyle();

  var mute = null, rate = null;
  function tick() {
    var p = document.querySelector('.html5-video-player'), v = document.querySelector('.html5-video-player video');
    var warn = document.querySelector('ytd-enforcement-message-view-model');
    if (warn) { var dlg = warn.closest('tp-yt-paper-dialog') || warn; dlg.remove(); var bd = document.querySelector('tp-yt-iron-overlay-backdrop'); if (bd) bd.remove(); if (v && v.paused) { try { v.play(); } catch (e) {} } }
    if (!p || !v) return;
    if (p.classList.contains('ad-showing')) {
      if (mute === null) { mute = v.muted; rate = v.playbackRate; }
      v.muted = true;
      try { v.playbackRate = 16; } catch (e) {}
      var d = v.duration;
      if (isFinite(d) && d > 0) { try { v.currentTime = d; } catch (e) {} }
      var b = document.querySelectorAll('.ytp-skip-ad-button, .ytp-ad-skip-button, .ytp-ad-skip-button-modern, .ytp-ad-skip-button-container button, .ytp-ad-overlay-close-button');
      for (var i = 0; i < b.length; i++) { try { b[i].click(); } catch (e) {} }
    } else if (mute !== null) {
      v.muted = mute; try { v.playbackRate = rate || 1; } catch (e) {}
      mute = null; rate = null;
    }
  }
  setInterval(tick, 250);
})();
""".replace("__SELECTORS__", ",".join(SELECTORS))
