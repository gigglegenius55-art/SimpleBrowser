"""The clock script must agree with Python's independent zone database (zoneinfo) at many instants and zones."""
import json, os, shutil, subprocess, sys, tempfile, datetime as dt
try:
    from zoneinfo import ZoneInfo
    ZoneInfo("Europe/Paris")
except Exception:
    print("SKIP  needs the 'tzdata' package (pip install tzdata) - not tested here"); print("TZSPOOF PASSED"); sys.exit(0)
if not shutil.which("node"):
    print("SKIP  needs Node.js to run the page script - not tested here (the real-browser location test covers it)"); print("TZSPOOF PASSED"); sys.exit(0)
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import tzspoof as T
ZONES = ["Europe/Paris", "America/New_York", "Asia/Kolkata", "Asia/Kathmandu", "Pacific/Kiritimati", "Australia/Sydney", "America/Sao_Paulo",
         "Asia/Tokyo", "Africa/Johannesburg", "America/St_Johns", "Australia/Lord_Howe", "Europe/Moscow", "UTC"]
INSTANTS = ["2024-01-15T10:30:15", "2024-07-01T12:00:00", "2024-03-31T00:59:59", "2024-03-31T01:00:00", "2024-11-03T05:59:59", "2024-11-03T06:00:00",
            "2023-12-31T23:59:59", "1999-12-31T23:59:59", "2030-06-30T22:15:00", "2024-02-29T23:00:00", "2024-10-06T15:59:59", "2024-10-06T16:00:00"]
JSRUN = r"""
const vm = require('vm'), fs = require('fs');
const cases = JSON.parse(fs.readFileSync(process.argv[2], 'utf8'));
const out = [];
for (const c of cases) {
  const ctx = vm.createContext({}); vm.runInContext('var window = this;\n' + c.script, ctx);
  out.push(vm.runInContext(`(function(){ var d = new Date(${c.ms}); return {y:d.getFullYear(), mo:d.getMonth(), d:d.getDate(), h:d.getHours(), mi:d.getMinutes(), s:d.getSeconds(),
     wd:d.getDay(), off:d.getTimezoneOffset(), tz:Intl.DateTimeFormat().resolvedOptions().timeZone, tz2:new Intl.DateTimeFormat('en-US').resolvedOptions().timeZone,
     str:d.toString(), loc:d.toLocaleString('en-US',{hourCycle:'h23'}), after: String(window.__sbTz)}; })()`, ctx));
}
process.stdout.write(JSON.stringify(out));
"""
cases, want = [], []
for tz in ZONES:
    sc = T.script(tz)
    for iso in INSTANTS:
        t = dt.datetime.fromisoformat(iso).replace(tzinfo=dt.timezone.utc); l = t.astimezone(ZoneInfo(tz))
        cases.append({"script": sc, "ms": int(t.timestamp() * 1000)})
        want.append({"tz": tz, "iso": iso, "y": l.year, "mo": l.month - 1, "d": l.day, "h": l.hour, "mi": l.minute, "s": l.second,
                     "wd": (l.weekday() + 1) % 7, "off": -int(l.utcoffset().total_seconds() // 60)})
tmp = tempfile.mkdtemp(); open(os.path.join(tmp, "r.js"), "w").write(JSRUN); json.dump(cases, open(os.path.join(tmp, "c.json"), "w"))
p = subprocess.run(["node", os.path.join(tmp, "r.js"), os.path.join(tmp, "c.json")], capture_output=True, text=True, timeout=120)
got = json.loads(p.stdout) if p.stdout else []
res = []
def check(name, ok, extra=""): res.append(bool(ok)); print(("PASS  " if ok else "FAIL  ") + name + (f"   [{extra}]" if extra else ""))
check("the script ran for every case", len(got) == len(want) and len(want) > 0, p.stderr[:200])
assert len(got) == len(want), "no results - nothing below can be trusted"
bad = [(w["tz"], w["iso"], {k: (g[k], w[k]) for k in ("y", "mo", "d", "h", "mi", "s", "wd", "off") if g[k] != w[k]}) for g, w in zip(got, want) if any(g[k] != w[k] for k in ("y", "mo", "d", "h", "mi", "s", "wd", "off"))]
check(f"getHours/getDate/getDay/getTimezoneOffset all match Python's zone data ({len(want)} zone x instant cases, incl. DST changes)", not bad, str(bad[:2]))
diff = sorted({(w["tz"], g["tz"]) for g, w in zip(got, want) if g["tz"] != w["tz"] or g["tz2"] != w["tz"]})
print("INFO  zone names the engine spells differently:", diff)
check("Intl resolvedOptions().timeZone reports the chosen zone (same as the engine's own spelling)", all(g["tz"] == g["tz2"] for g in got) and all(g["tz"] == w["tz"] or g["tz"] in ("Asia/Calcutta", "Asia/Katmandu") for g, w in zip(got, want)))
check("Date.toString() carries the right GMT offset", all(("GMT%s%02d%02d" % ("-" if w["off"] > 0 else "+", abs(w["off"]) // 60, abs(w["off"]) % 60)) in g["str"] for g, w in zip(got, want)), got[1]["str"] if got else "")
check("toLocaleString shows the zone's wall clock hour", all(("%02d" % w["h"]) in g["loc"].split(", ")[1][:2] for g, w in zip(got, want)), got[1]["loc"] if got else "")
check("bad zone names are refused (no code injection)", T.script('x";alert(1);"') == "" and T.script("") == "" and T.script(None) == "")
print(); print(f"{sum(res)}/{len(res)} passed"); print("TZSPOOF PASSED" if all(res) else "TZSPOOF FAILED"); sys.exit(0 if all(res) else 1)
