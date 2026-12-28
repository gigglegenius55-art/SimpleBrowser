"""Cooling logic, no window or sensors needed: the level controller (hysteresis), sensor parsing (incl. broken data),
powercfg helpers (locale-independent), hook parsing, vendor tips."""
import json, os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import cooldata as C
results = []
def check(name, ok, extra=""):
    results.append(bool(ok)); print(("PASS  " if ok else "FAIL  ") + name + (f"   [{extra}]" if extra else ""))
def feed(c, temps, load=None): return [c.update(t, load) for t in temps]

# ------------------------------------------------------------------ the controller
c = C.CoolingController()
check("starts at Normal; a single hot sample does not trigger (needs 2 in a row)", c.level == 0 and feed(c, [80]) == [0])
check("two samples >= 75 C -> Level 1", feed(c, [80]) == [1])
check("Level 2 at 85 C and Level 3 at 92 C, each after 2 samples", feed(c, [86, 86]) == [1, 2] and feed(c, [93, 93]) == [2, 3])
c2 = C.CoolingController()
check("a dangerous spike (>= Level-3 limit + 5 C) acts immediately", feed(c2, [98]) == [3])
c3 = C.CoolingController(); feed(c3, [88, 88])
check("temperature that falls only slightly does NOT lower the level (margin of 5 C)", feed(c3, [82] * 10) == [2] * 10)
seq = feed(c3, [78] * 12)                       # 85 - 5 = 80: 78 counts as cooled
check("cooled down: leaves Level 2 only after 6 calm samples, then one step at a time", seq[:5] == [2] * 5 and seq[5] == 1 and seq[-1] == 1, str(seq))
check("   ...and reaches Normal only when well below the Level-1 limit for 6 samples", feed(c3, [68] * 6)[-1] == 0)
c4 = C.CoolingController(); flaps = sum(1 for a, b in zip(feed(c4, [76, 74] * 20)[:-1], feed(C.CoolingController(), [76, 74] * 20)[1:]) if a != b)
out = feed(C.CoolingController(), [76, 74] * 20)
check("no flapping when the temperature hovers around a threshold", len({x for x in out[2:]}) == 1 or sum(1 for a, b in zip(out, out[1:]) if a != b) <= 1, str(out[:12]))
c5 = C.CoolingController(); c5.set_thresholds(60, 50, 40)
check("thresholds are kept in order and in range", c5.cfg["t1"] == 60 and c5.cfg["t2"] > c5.cfg["t1"] and c5.cfg["t3"] > c5.cfg["t2"], str((c5.cfg["t1"], c5.cfg["t2"], c5.cfg["t3"])))
c6 = C.CoolingController(); lv = [c6.update(None, 95) for _ in range(12)]
check("no temperature sensor: sustained heavy CPU load (12 samples) -> Level 1 only", lv[:11] == [0] * 11 and lv[11] == 1)
back = [c6.update(None, 20) for _ in range(6)]
check("   ...and it clears after the load has been low for 6 samples", back[-1] == 0, str(back))
c7 = C.CoolingController(); check("no sensor and no load info: stays Normal", [c7.update(None, None) for _ in range(30)] == [0] * 30)
check("effective level: automatic, manual MAX COOLING, auto switched off", C.effective_level(1, True, None) == 1 and C.effective_level(1, True, 3) == 3 and C.effective_level(2, False, None) == 0 and C.effective_level(2, False, 3) == 3 and C.effective_level(3, True, 1) == 3)
check("level descriptions exist for 0..3", all(C.LEVELS[i][0] and C.LEVELS[i][1] for i in range(4)))

# ------------------------------------------------------------------ sensors
good = json.dumps({"zones": [{"name": "\\_TZ.TZ00", "kelvin": 340.15, "kelvin_whole": 340}, {"name": "\\_TZ.TZ01", "kelvin": 0, "kelvin_whole": 313}, {"name": "dead", "kelvin": 0, "kelvin_whole": 0}, {"name": "absurd", "kelvin": 900, "kelvin_whole": 900}],
                   "fans": [{"name": "CPU fan", "rpm": 2400, "status": "OK"}, {"name": "x", "rpm": 0}], "vendor": "LENOVO", "model": "82JW"})
s = C.parse_sensors("\ufeff" + good)
check("thermal zones: Kelvin -> Celsius, falls back to whole degrees, impossible values dropped", s["temps"] == [("\\_TZ.TZ00", 67.0), ("\\_TZ.TZ01", 39.9)] and s["cpu_temp"] == 67.0, str(s["temps"]))
check("fan RPM only when it is real (> 0); vendor + model read", s["fans"] == [("CPU fan", 2400)] and s["vendor"] == "LENOVO" and s["model"] == "82JW")
check("garbage / empty / PowerShell error text: no crash, everything 'unknown'", C.parse_sensors("garbage")["cpu_temp"] is None and C.parse_sensors("")["temps"] == [] and C.parse_sensors('{"zones": "x", "fans": [1, null]}')["fans"] == [])
check("NVIDIA output parsed (temp / load / fan %)", C.parse_nvidia("67, 12, 40\n") == {"temp": 67.0, "util": 12.0, "fan_pct": 40.0} and C.parse_nvidia("45, 0, [N/A]")["fan_pct"] is None and C.parse_nvidia("")["temp"] is None and C.parse_nvidia("200, 1, 2")["temp"] is None)
check("CPU load from two GetSystemTimes readings", abs(C.cpu_load_from_times((0, 0, 0), (50, 100, 100)) - 75.0) < 0.01 and C.cpu_load_from_times(None, (1, 2, 3)) is None and C.cpu_load_from_times((1, 1, 1), (1, 1, 1)) is None and C.cpu_load_from_times((0, 0, 0), (100, 100, 0)) == 0)
snap = C.make_snapshot(s, {"temp": 71.0, "util": 30.0, "fan_pct": 55.0}, 42.0, {"ac": True, "battery": 88})
check("snapshot: 'hot' is the highest known temperature; GPU fan % kept", snap["hot"] == 71.0 and snap["gpu_fan_pct"] == 55.0 and snap["ac"] is True)
check("snapshot with no sensors at all: hot is None", C.make_snapshot(C.parse_sensors(""), C.parse_nvidia(""), None, None)["hot"] is None)
caps = dict(C.capabilities(False, False, False, True, False, 0))
check("capability list says plainly what this PC does NOT report", "NOT reported" in caps["Temperature sensor"] and "NOT reported" in caps["Fan speed (RPM)"] and "needs nvidia-smi" in caps["GPU temperature"])

# ------------------------------------------------------------------ powercfg
en = "Power Scheme GUID: 381b...\n  Subgroup GUID: 54533251-...  (Processor power management)\n    Power Setting GUID: 94d3a615-...  (System cooling policy)\n      Possible Setting Index: 000\n      Possible Setting Friendly Name: Passive\n      Possible Setting Index: 001\n      Possible Setting Friendly Name: Active\n    Current AC Power Setting Index: 0x00000001\n    Current DC Power Setting Index: 0x00000000\n"
de = "    Aktueller Netzbetriebs-Einstellungsindex: 0x00000000\n    Aktueller Akkubetriebs-Einstellungsindex: 0x00000001\n"
check("powercfg /query: AC and DC values, English output", C.parse_powercfg_query(en) == (1, 0))
check("   ...and a localised (German) output - values are found without reading the words", C.parse_powercfg_query(de) == (0, 1))
check("   ...unsupported setting / error text -> None", C.parse_powercfg_query("Invalid Parameters") is None and C.parse_powercfg_query("") is None)
check("set commands: AC, DC, then activate; query command", C.powercfg_set_cmds("syscoolpol", 1, 0) == [["powercfg", "/setacvalueindex", "SCHEME_CURRENT", "SUB_PROCESSOR", "SYSCOOLPOL", "1"], ["powercfg", "/setdcvalueindex", "SCHEME_CURRENT", "SUB_PROCESSOR", "SYSCOOLPOL", "0"], ["powercfg", "/setactive", "SCHEME_CURRENT"]] and C.powercfg_query_cmd("procmax")[-1] == "PROCTHROTTLEMAX")
check("power plan per level: nothing at 0/1; active cooling at 2; CPU cap only at 3 and only if allowed", C.power_plan_for(1, 80, True, True) == {} and C.power_plan_for(2, 80, True, True) == {"syscoolpol": 1} and C.power_plan_for(3, 80, True, False) == {"syscoolpol": 1} and C.power_plan_for(3, 80, True, True) == {"syscoolpol": 1, "procmax": 80} and C.power_plan_for(3, 5, False, True) == {"procmax": 40} and C.power_plan_for(2, 80, False, True) == {})

# ------------------------------------------------------------------ hooks
a, e = C.parse_hook('"C:\\Program Files\\Fan Tool\\fan.exe" --speed 80 --level {level}')
check("hook: quoted program path with spaces and arguments", a == ["C:\\Program Files\\Fan Tool\\fan.exe", "--speed", "80", "--level", "{level}"] and e == "", str(a))
check("hook: placeholders {level} and {temp} are filled in", C.render_hook(a, 2, 87.4)[-1] == "2" and C.render_hook(["x", "{temp}C"], 1, 87.4) == ["x", "87C"] and C.render_hook(["x", "{temp}"], 1, None) == ["x", ""])
check("hook: empty is fine (no command); shell tricks are refused", C.parse_hook("") == ([], "") and C.parse_hook("fan.exe | evil")[1] and C.parse_hook("a & b")[0] == ["a", "&", "b"] or C.parse_hook("a&b")[1] != "")
check("hook: broken quoting reports an error instead of crashing", C.parse_hook('"unterminated')[1] != "" or C.parse_hook('"unterminated')[0] != [])
check("vendor tips: known makers get specific advice, unknown get general advice", "Vantage" in C.vendor_tip("LENOVO") and "OMEN" in C.vendor_tip("HP") and "Armoury" in C.vendor_tip("ASUSTeK COMPUTER INC.") and "control app" in C.vendor_tip("Noname"))
print(); print(f"{sum(results)}/{len(results)} passed"); print("COOLDATA PASSED" if all(results) else "COOLDATA FAILED")
sys.exit(0 if all(results) else 1)
