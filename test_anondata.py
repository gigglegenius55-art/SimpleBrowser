"""Anonymous Mode, no window needed: the injected page script is run against a mock browser in Node,
and the URL helpers are checked. (Real-engine checks are in test_anon.py.)"""
import json, os, shutil, subprocess, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import anondata as A

results = []
def check(name, ok, extra=""):
    results.append(bool(ok)); print(("PASS  " if ok else "FAIL  ") + name + (f"   [{extra}]" if extra else ""))

# ---------------------------------------------------------------- helpers
check("strip_tracking removes utm_/fbclid/gclid, keeps the rest", A.strip_tracking("a=1&utm_source=x&fbclid=y&q=hello%20w") == ("a=1&q=hello%20w", True))
check("strip_tracking leaves clean queries alone", A.strip_tracking("a=1&b=2") == ("a=1&b=2", False))
check("strip_tracking can empty a query", A.strip_tracking("utm_medium=z&gclid=1") == ("", True))
check("is_local: loopback / private / .local", all(A.is_local(h) for h in ("localhost", "127.0.0.1", "192.168.1.5", "10.0.0.2", "172.20.1.1", "printer.local", "[::1]")))
check("is_local: public hosts are not", not any(A.is_local(h) for h in ("example.com", "8.8.8.8", "172.32.0.1", "172.15.0.1")))
ua = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) QtWebEngine/6.8.0 Chrome/122.0.6261.171 Safari/537.36"
check("generic_ua keeps the engine's Chrome major, drops QtWebEngine", A.generic_ua(ua).endswith("Chrome/122.0.0.0 Safari/537.36") and "Qt" not in A.generic_ua(ua))
check("every feature has a default for both levels", all(A.default_for(k, lv) in (True, False) for k in A.KEYS for lv in ("standard", "strict")))
check("empty configuration injects nothing", A.build_script({}, "n", 1).startswith("/*"))
class FakePrefs(dict):
    def contains(self, k): return k in self
    def value(self, k, d=None, type=None): return self.get(k, d)
check("start-up flag: off by default, on only when Anonymous mode + WebRTC protection are on, not when a proxy is set",
      A.chromium_flags(FakePrefs(), False) == [] and A.chromium_flags(FakePrefs({"anon/enabled": True}), False) == ["--force-webrtc-ip-handling-policy=default_public_interface_only"]
      and A.chromium_flags(FakePrefs({"anon/enabled": True}), True) == [] and A.chromium_flags(FakePrefs({"anon/enabled": True, "anon/f/webrtc": False}), False) == [])
check("self-test page builds and embeds the expectations", "__EXPECT__" not in A.selftest_html({"canvas": True}) and '"canvas": true' in A.selftest_html({"canvas": True}))

# ------------------------------------------------------- the page script, in Node
if not shutil.which("node"):
    print("SKIP  node not installed - page-script tests skipped"); print("THEMEDATA-STYLE PASSED (partial)" if all(results) else "FAILED"); sys.exit(0 if all(results) else 1)
ALL = {k: True for k in A.JS_KEYS}
cases = [
    {"script": ""},                                                                   # 0 baseline: nothing protected
    {"script": A.build_script(ALL, "NONCE1", 1234)},                                  # 1 everything on, seed 1234
    {"script": A.build_script(ALL, "NONCE2", 99999)},                                 # 2 everything on, other seed
    {"script": A.build_script({"canvas": True}, "N3", 1234)},                         # 3 only canvas
    {"script": A.build_script(dict(ALL, webrtc=True), "N4", 5, webrtc="off", referrer="none")},   # 4 strict webrtc off
]
env = dict(os.environ, TZ="Asia/Kolkata")
p = subprocess.run(["node", os.path.join(os.path.dirname(os.path.abspath(__file__)), "anon_js_harness.js")],
                   input=json.dumps(cases), capture_output=True, text=True, env=env, timeout=60)
if p.returncode:
    print(p.stderr); check("node harness ran", False); sys.exit(1)
base, full, other, only_canvas, strict = json.loads(p.stdout)

check("test has teeth: unprotected mock shows the real values", base["cores"] == 16 and base["tz"] == -330 and base["zone"] in ("Asia/Kolkata", "Asia/Calcutta") and base["canvasDiff"] == 0 and base["battery"] == "ok")
check("script runs with no errors", all(c["scriptError"] is None for c in (full, other, only_canvas, strict)), str([c["scriptError"] for c in (full, other, strict)]))
check("hardware masked (4 cores, 8 GB, 0 touch, Win32)", (full["cores"], full["mem"], full["touch"], full["platform"]) == (4, 8, 0, "Win32"))
check("language masked", full["langs"] == "en-US,en" and full["lang"] == "en-US")
check("screen masked to 1920x1080, 24-bit", (full["w"], full["h"], full["depth"]) == (1920, 1080, 24))
check("client hints / connection / WebGPU hidden", (full["ua"], full["conn"], full["gpu"]) == ("undefined",) * 3)
check("time zone masked to UTC (offset + Intl)", full["tz"] == 0 and full["zone"] == "UTC", f'{full["tz"]} {full["zone"]}')
check("   ...Intl.DateTimeFormat still works with instanceof; toLocaleString is UTC", full["dtfInstance"] and full["localeStr"].startswith("1/1/1970"), full["localeStr"])
check("canvas: a solid colour no longer reads back identical", full["canvasDiff"] > 0, str(full["canvasDiff"]))
check("canvas: output differs from the unprotected one", full["url1"] != base["url1"])
check("canvas: stable within a session (same seed -> same result)", full["url1"] == full["url2"])
check("canvas: different session seed -> different fingerprint", full["url1"] != other["url1"])
check("canvas protection alone doesn't touch other things", only_canvas["cores"] == 16 and only_canvas["canvasDiff"] > 0)
check("WebGL vendor/renderer replaced; other parameters pass through", full["glRenderer"] == A.FAKE["renderer"] and full["glVendor"] == A.FAKE["vendor"] and full["glOther"] == "REAL-7936")
check("audio: silent buffer gets noise, and it does not pile up on re-read", full["audioNZ"] > 0 and full["audioStable"] and base["audioNZ"] == 0)
check("WebRTC forced to relay-only; instanceof still true", full["rtc"] == "relay" and full["rtcInstance"] is True)
check("WebRTC 'off' mode removes the API", strict["rtc"] == "undef")
check("battery rejected with NotAllowedError", full["battery"] == "rejected:NotAllowedError")
check("media device list empty; font list empty", full["media"] == 0 and full["fonts"] == 0 and base["media"] == 1)
check("replacements look native to toString()", "[native code]" in full["batToStr"] and "[native code]" in full["fnToStr"])
check("monitor reported the APIs the page touched (with the right nonce)",
      any(m.startswith("SBANON:NONCE1:") and "canvas" in m and "hardware" in m for m in full["messages"]), str(full["messages"])[:140])
check("no monitor chatter when nothing is touched/protected", base["messages"] == [])
print(); print(f"{sum(results)}/{len(results)} passed"); print("ANONDATA PASSED" if all(results) else "ANONDATA FAILED")
sys.exit(0 if all(results) else 1)
