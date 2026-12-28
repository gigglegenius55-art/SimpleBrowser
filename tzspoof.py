"""Time zone that follows the mock location (pure Python + JS, no Qt).

A website can compare three things: the IP address country, the GPS location and the clock's time zone. If the browser says
"Paris" but the clock says another zone, the mock is obvious. This module picks the time zone that belongs to the mock
location (the zone nearest to the chosen spot inside that country) and builds the page script that makes the clock follow it."""
import json, math, os

_ZONES = None


def _load():
    global _ZONES
    if _ZONES is None:
        try:
            with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "tzzones.json"), encoding="utf-8") as f:
                _ZONES = json.load(f)
        except (OSError, ValueError):
            _ZONES = {}
    return _ZONES


def _dist(a, b, c, d):
    p = math.pi / 180
    x = math.sin((c - a) * p / 2) ** 2 + math.cos(a * p) * math.cos(c * p) * math.sin((d - b) * p / 2) ** 2
    return 2 * 6371 * math.asin(math.sqrt(x))


_MAIN = {"US": "America/New_York", "RU": "Europe/Moscow", "BR": "America/Sao_Paulo", "CA": "America/Toronto", "AU": "Australia/Sydney",
         "MX": "America/Mexico_City", "ID": "Asia/Jakarta", "KZ": "Asia/Almaty", "CN": "Asia/Shanghai", "AR": "America/Argentina/Buenos_Aires",
         "CL": "America/Santiago", "CD": "Africa/Kinshasa", "PT": "Europe/Lisbon", "ES": "Europe/Madrid", "EC": "America/Guayaquil",
         "NZ": "Pacific/Auckland", "MY": "Asia/Kuala_Lumpur", "UA": "Europe/Kyiv", "MN": "Asia/Ulaanbaatar", "GL": "America/Nuuk"}


def default_place(cc):
    """(city name, lat, lon) of the main place of a country - the representative city of its main time zone."""
    zs = _load().get((cc or "").upper())
    if not zs:
        return None
    want = _MAIN.get(cc.upper())
    z = next((e for e in zs if e[0] == want), None) or zs[0]
    return z[0].split("/")[-1].replace("_", " "), z[1], z[2]


def zone_for(cc, lat, lon):
    """IANA zone name for a country code + coordinates, or None. Nearest zone inside the country; world-nearest if the
    country code is unknown."""
    z = _load()
    pool = z.get((cc or "").upper()) or [e for v in z.values() for e in v]
    if not pool:
        return None
    return min(pool, key=lambda e: _dist(lat, lon, e[1], e[2]))[0]


JS = r"""
(function () {
  if (window.__sbTz) return;
  var TZ = __TZ__, DTF = Intl.DateTimeFormat, DP = Date.prototype;
  try { new DTF('en-US', { timeZone: TZ }); } catch (e) { return; }
  Object.defineProperty(window, '__sbTz', { value: TZ });
  var fmt = new DTF('en-US', { timeZone: TZ, hourCycle: 'h23', year: 'numeric', month: 'numeric', day: 'numeric',
                               hour: 'numeric', minute: 'numeric', second: 'numeric' });
  var nameFmt = new DTF('en-US', { timeZone: TZ, timeZoneName: 'long' });
  var gmtOf = Function.prototype.call.bind(DP.getTime);
  var DAYS = ['Sun','Mon','Tue','Wed','Thu','Fri','Sat'], MON = ['Jan','Feb','Mar','Apr','May','Jun','Jul','Aug','Sep','Oct','Nov','Dec'];
  function loc(t) {                                           // the wall clock of TZ at instant t (ms)
    var f = {}, ps = fmt.formatToParts(new Date(t - (((t % 1000) + 1000) % 1000)));
    for (var i = 0; i < ps.length; i++) if (ps[i].type !== 'literal') f[ps[i].type] = parseInt(ps[i].value, 10);
    var ms = Date.UTC(f.year, f.month - 1, f.day, f.hour, f.minute, f.second);
    f.off = Math.round((ms - (t - (((t % 1000) + 1000) % 1000))) / 60000);   // minutes east of UTC
    f.wd = new Date(Date.UTC(f.year, f.month - 1, f.day)).getUTCDay();
    return f;
  }
  function pad(n, w) { n = String(Math.abs(n)); while (n.length < (w || 2)) n = '0' + n; return n; }
  function def(obj, name, fn) {
    Object.defineProperty(fn, 'name', { value: name });
    try { fn.toString = function () { return 'function ' + name + '() { [native code] }'; }; } catch (e) {}
    Object.defineProperty(obj, name, { value: fn, writable: true, configurable: true });
  }
  [['getFullYear', 'year', 0], ['getMonth', 'month', -1], ['getDate', 'day', 0], ['getHours', 'hour', 0],
   ['getMinutes', 'minute', 0], ['getSeconds', 'second', 0]].forEach(function (g) {
    def(DP, g[0], function () { var t = gmtOf(this); return isNaN(t) ? NaN : loc(t)[g[1]] + g[2]; });
  });
  def(DP, 'getDay', function () { var t = gmtOf(this); return isNaN(t) ? NaN : loc(t).wd; });
  def(DP, 'getTimezoneOffset', function () { var t = gmtOf(this); return isNaN(t) ? NaN : -loc(t).off; });
  function gmtStr(f) { var o = f.off, s = o < 0 ? '-' : '+'; return 'GMT' + s + pad(Math.floor(Math.abs(o) / 60)) + pad(Math.abs(o) % 60); }
  function zname(t) { var ps = nameFmt.formatToParts(new Date(t)); for (var i = 0; i < ps.length; i++) if (ps[i].type === 'timeZoneName') return ps[i].value; return TZ; }
  function dateStr(f) { return DAYS[f.wd] + ' ' + MON[f.month - 1] + ' ' + pad(f.day) + ' ' + (f.year < 0 ? '-' + pad(f.year, 6) : pad(f.year, 4)); }
  function timeStr(f, t) { return pad(f.hour) + ':' + pad(f.minute) + ':' + pad(f.second) + ' ' + gmtStr(f) + ' (' + zname(t) + ')'; }
  def(DP, 'toString', function () { var t = gmtOf(this); if (isNaN(t)) return 'Invalid Date'; var f = loc(t); return dateStr(f) + ' ' + timeStr(f, t); });
  def(DP, 'toDateString', function () { var t = gmtOf(this); return isNaN(t) ? 'Invalid Date' : dateStr(loc(t)); });
  def(DP, 'toTimeString', function () { var t = gmtOf(this); return isNaN(t) ? 'Invalid Date' : timeStr(loc(t), t); });
  ['toLocaleString', 'toLocaleDateString', 'toLocaleTimeString'].forEach(function (n) {
    var orig = DP[n];
    def(DP, n, function (l, o) { o = Object.assign({}, o); if (!o.timeZone) o.timeZone = TZ; return orig.call(this, l, o); });
  });
  var P = new Proxy(DTF, {
    construct: function (t, a) { a = Array.prototype.slice.call(a); a[1] = Object.assign({}, a[1]); if (!a[1].timeZone) a[1].timeZone = TZ; return new t(a[0], a[1]); },
    apply: function (t, th, a) { a = Array.prototype.slice.call(a); a[1] = Object.assign({}, a[1]); if (!a[1].timeZone) a[1].timeZone = TZ; return t(a[0], a[1]); }
  });
  Object.defineProperty(Intl, 'DateTimeFormat', { value: P, writable: true, configurable: true });
})();
"""


def script(tz):
    """The page script for IANA zone `tz` ('' / None -> empty string = leave the clock alone)."""
    if not tz or not all(c.isalnum() or c in "/_+-" for c in tz):
        return ""
    return JS.replace("__TZ__", json.dumps(tz))
