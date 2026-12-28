"""Cooling for Simple Browser - the parts that need no Qt (so they are testable anywhere).

IMPORTANT HONESTY: a program cannot set fan speeds on Windows by itself - there is no universal interface and most laptops keep
that to their firmware. What this module supports:
  * reading temperatures / load / fan data where Windows exposes them (and saying so when it does not)
  * a controller that picks a cooling level (0 normal .. 3 maximum) with hysteresis, so it does not flap
  * helpers for Windows' own 'system cooling policy' (prefer fans over throttling) and optional CPU cap, with exact restore
  * user-configured commands (hooks) that can call a fan tool such as NBFC / FanControl / a vendor utility
"""
import json
import re
import shlex

LEVELS = {0: ("Normal", "Nothing is reduced."),
          1: ("Smart cooling", "Sleeps background tabs sooner and trims the browser's own work."),
          2: ("Emergency cooling", "Also pauses page animations, slows downloads, stops speech, asks Windows to spin fans before "
                                   "throttling, and runs your fan command."),
          3: ("Maximum cooling", "Also turns off GPU canvas/WebGL for new pages, discards idle tabs quickly, and (if you allow it) "
                                 "caps the CPU speed.")}
DEFAULTS = dict(t1=75, t2=85, t3=92, margin=5, up=2, down=6, load_limit=90, load_samples=12)


class CoolingController:
    """Turns a stream of samples (one every few seconds) into a level, with hysteresis:
       up   - needs `up` samples in a row at / above the higher level's threshold (immediately if 5 C beyond the Level-3 limit)
       down - one level at a time, only after `down` samples in a row at least `margin` C below the CURRENT level's threshold.
       With no temperature sensor it falls back to sustained CPU load (Level 1 only)."""

    def __init__(self, **kw):
        self.cfg = dict(DEFAULTS, **kw)
        self.level = 0
        self._up = self._down = self._load_up = 0

    def set_thresholds(self, t1, t2, t3):
        t1 = max(40, min(100, int(t1)))
        t2 = max(t1 + 1, min(105, int(t2)))
        t3 = max(t2 + 1, min(110, int(t3)))
        self.cfg.update(t1=t1, t2=t2, t3=t3)

    def _thr(self, level):
        return {1: self.cfg["t1"], 2: self.cfg["t2"], 3: self.cfg["t3"]}.get(level)

    def target_for(self, temp):
        c = self.cfg
        return 3 if temp >= c["t3"] else 2 if temp >= c["t2"] else 1 if temp >= c["t1"] else 0

    def update(self, temp, load=None):
        """temp: highest known temperature in C or None; load: CPU load 0..100 or None. Returns the new automatic level."""
        c = self.cfg
        if temp is None:                                              # no sensor: sustained heavy load only
            heavy = load is not None and load >= c["load_limit"]
            calm = load is None or load < c["load_limit"] - 15
            self._load_up = self._load_up + 1 if heavy else 0
            self._down = self._down + 1 if calm else 0
            if self.level == 0 and self._load_up >= c["load_samples"]:
                self.level = 1
            elif self.level >= 1 and self._down >= c["down"]:
                self.level = 0
                self._down = 0
            return self.level
        target = self.target_for(temp)
        if target > self.level:
            self._up += 1
            self._down = 0
            if self._up >= c["up"] or temp >= c["t3"] + 5:
                self.level = target
                self._up = 0
        elif self.level > 0 and temp <= self._thr(self.level) - c["margin"]:
            self._down += 1
            self._up = 0
            if self._down >= c["down"]:
                self.level -= 1
                self._down = 0
        else:
            self._up = self._down = 0
        return self.level


def effective_level(auto_level, auto_enabled, manual):
    """manual: None or 1..3 forced by the user (the MAX COOLING button is 3). Manual never lowers an automatic level."""
    base = auto_level if auto_enabled else 0
    return max(base, manual or 0)


# ------------------------------------------------------------------------------- sensors
PS_SENSORS = r"""
[Console]::OutputEncoding = [Text.Encoding]::UTF8
$ErrorActionPreference = 'SilentlyContinue'
$zones = @()
foreach ($z in (Get-CimInstance -Namespace root/cimv2 -ClassName Win32_PerfFormattedData_Counters_ThermalZoneInformation)) {
  $zones += [pscustomobject]@{ name = $z.Name; kelvin = $z.HighPrecisionTemperature; kelvin_whole = $z.Temperature } }
if ($zones.Count -eq 0) {
  foreach ($z in (Get-CimInstance -Namespace root/wmi -ClassName MSAcpi_ThermalZoneTemperature)) {
    $zones += [pscustomobject]@{ name = $z.InstanceName; kelvin = ($z.CurrentTemperature / 10.0); kelvin_whole = [int]($z.CurrentTemperature / 10.0) } } }
$fans = @()
foreach ($f in (Get-CimInstance -ClassName Win32_Fan)) { $fans += [pscustomobject]@{ name = $f.Name; rpm = $f.DesiredSpeed; status = $f.Status } }
$cs = Get-CimInstance -ClassName Win32_ComputerSystem
ConvertTo-Json -Compress -InputObject ([pscustomobject]@{ zones = @($zones); fans = @($fans); vendor = $cs.Manufacturer; model = $cs.Model })
"""
NVIDIA_ARGS = ["--query-gpu=temperature.gpu,utilization.gpu,fan.speed", "--format=csv,noheader,nounits"]


def _c(v):
    try:
        v = float(v)
    except (TypeError, ValueError):
        return None
    return v if 5 <= v <= 130 else None                            # anything else is a broken sensor, not a temperature


def parse_sensors(text):
    """PS_SENSORS output -> {'temps': [(name, C)], 'cpu_temp': max or None, 'fans': [(name, rpm)], 'vendor', 'model'}."""
    try:
        d = json.loads((text or "").strip().lstrip("\ufeff") or "{}")
    except ValueError:
        return {"temps": [], "cpu_temp": None, "fans": [], "vendor": "", "model": ""}
    temps = []
    for z in d.get("zones") or []:
        if not isinstance(z, dict):
            continue
        k = z.get("kelvin") if z.get("kelvin") not in (None, 0, "") else z.get("kelvin_whole")
        try:
            c = _c(float(k) - 273.15)
        except (TypeError, ValueError):
            c = None
        if c is not None:
            temps.append((str(z.get("name", "zone")), round(c, 1)))
    fans = []
    for f in d.get("fans") or []:
        try:
            rpm = int(f.get("rpm") or 0)
        except (TypeError, ValueError, AttributeError):
            continue
        if rpm > 0:
            fans.append((str(f.get("name", "fan")), rpm))
    return {"temps": temps, "cpu_temp": max((t for _n, t in temps), default=None), "fans": fans,
            "vendor": str(d.get("vendor") or ""), "model": str(d.get("model") or "")}


def parse_nvidia(text):
    """'67, 12, 40' -> {'temp': 67.0, 'util': 12.0, 'fan_pct': 40.0}; fields that are not numbers become None."""
    for line in (text or "").strip().splitlines():
        parts = [p.strip() for p in line.split(",")]
        if len(parts) >= 3:
            def num(p):
                try:
                    return float(p)
                except ValueError:
                    return None
            return {"temp": _c(num(parts[0])), "util": num(parts[1]), "fan_pct": num(parts[2])}
    return {"temp": None, "util": None, "fan_pct": None}


def cpu_load_from_times(prev, cur):
    """Windows GetSystemTimes values (idle, kernel, user) twice -> load 0..100 (kernel time includes idle time)."""
    if not prev or not cur:
        return None
    di, dk, du = cur[0] - prev[0], cur[1] - prev[1], cur[2] - prev[2]
    total = dk + du
    return None if total <= 0 else max(0.0, min(100.0, 100.0 * (1 - di / total)))


def make_snapshot(sens, gpu, load, power):
    """One reading for the controller and the page. 'hot' = the highest temperature we know."""
    temps = [t for t in (sens.get("cpu_temp"), gpu.get("temp")) if t is not None]
    return {"cpu_temp": sens.get("cpu_temp"), "gpu_temp": gpu.get("temp"), "gpu_util": gpu.get("util"),
            "gpu_fan_pct": gpu.get("fan_pct"), "fans": sens.get("fans", []), "load": load, "hot": max(temps, default=None),
            "ac": (power or {}).get("ac"), "battery": (power or {}).get("battery"),
            "vendor": sens.get("vendor", ""), "model": sens.get("model", "")}


def capabilities(snap_history_has_temp, has_gpu, has_fan_rpm, windows, nvidia_smi_found, hooks):
    return [("Temperature sensor", "found" if snap_history_has_temp else "NOT reported by this PC "
            "(automatic cooling then reacts to sustained CPU load only)"),
            ("GPU temperature", "found (NVIDIA)" if has_gpu else "not available" + ("" if nvidia_smi_found else " (needs nvidia-smi)")),
            ("Fan speed (RPM)", "reported" if has_fan_rpm else "NOT reported - most laptops do not expose fan speed to programs"),
            ("Windows cooling policy", "available" if windows else "Windows only"),
            ("Your fan commands", f"{hooks} configured" if hooks else "none configured")]


# ------------------------------------------------------------------------ Windows power settings
def parse_powercfg_query(text):
    """The last two 0x........ values of `powercfg /query` are the AC and DC setting (locale-independent)."""
    vals = re.findall(r"0x[0-9a-fA-F]{8}", text or "")
    return (int(vals[-2], 16), int(vals[-1], 16)) if len(vals) >= 2 else None


SETTINGS = {"syscoolpol": ("SUB_PROCESSOR", "SYSCOOLPOL"), "procmax": ("SUB_PROCESSOR", "PROCTHROTTLEMAX")}


def powercfg_query_cmd(setting):
    sub, alias = SETTINGS[setting]
    return ["powercfg", "/query", "SCHEME_CURRENT", sub, alias]


def powercfg_set_cmds(setting, ac, dc):
    sub, alias = SETTINGS[setting]
    return [["powercfg", "/setacvalueindex", "SCHEME_CURRENT", sub, alias, str(int(ac))],
            ["powercfg", "/setdcvalueindex", "SCHEME_CURRENT", sub, alias, str(int(dc))],
            ["powercfg", "/setactive", "SCHEME_CURRENT"]]


def power_plan_for(level, cap_percent, allow_policy=True, allow_cap=False):
    """What to ask Windows for at a level: {'syscoolpol': 1, 'procmax': 80} (only the settings we want to change)."""
    want = {}
    if level >= 2 and allow_policy:
        want["syscoolpol"] = 1                                          # 1 = active: spin fans BEFORE throttling the CPU
    if level >= 3 and allow_cap:
        want["procmax"] = max(40, min(100, int(cap_percent)))
    return want


# ----------------------------------------------------------------------------------- hooks
def parse_hook(cmd):
    """A user's command line -> (argv, error). No shell is ever used; the program must be a full path or on PATH."""
    cmd = (cmd or "").strip()
    if not cmd:
        return [], ""
    try:
        argv = [a[1:-1] if len(a) >= 2 and a[0] == a[-1] and a[0] in "\"'" else a for a in shlex.split(cmd, posix=False)]
    except ValueError as e:
        return [], f"cannot read the command: {e}"
    if not argv:
        return [], "empty command"
    if any(ch in argv[0] for ch in "|&;<>"):
        return [], "write just one program (no pipes or &)"
    return argv, ""


def render_hook(argv, level, temp):
    t = "" if temp is None else f"{temp:.0f}"
    return [a.replace("{level}", str(level)).replace("{temp}", t) for a in argv]


# ---------------------------------------------------------------------------- vendor advice
VENDOR_TIPS = [
    ("lenovo", "Lenovo: use Lenovo Vantage > Device > Power > Thermal mode (Performance / Extreme performance)."),
    ("dell", "Dell / Alienware: use Dell Optimizer or Alienware Command Center > Thermal (e.g. 'Cool' or 'Ultra performance' fan profile)."),
    ("alienware", "Alienware: use Alienware Command Center > Fusion / Thermal profiles."),
    ("hp", "HP / OMEN: use OMEN Gaming Hub or HP Command Center > Performance control > Performance / Cool mode."),
    ("hewlett", "HP / OMEN: use OMEN Gaming Hub or HP Command Center > Performance control > Performance / Cool mode."),
    ("asus", "ASUS: use Armoury Crate > Operating mode (Turbo / Performance) or Fan Xpert."),
    ("msi", "MSI: use MSI Center > User Scenario / Fan speed (Cooler Boost)."),
    ("acer", "Acer: use NitroSense / PredatorSense > Fan control (Max)."),
    ("gigabyte", "Gigabyte / AORUS: use Control Center > Fan Control."),
    ("razer", "Razer: use Razer Synapse > Performance > Fan."),
    ("microsoft", "Surface: fan behaviour is set by Windows' power mode (Settings > System > Power > Best performance)."),
]


def vendor_tip(vendor, model=""):
    v = (vendor or "").lower()
    for key, tip in VENDOR_TIPS:
        if key in v:
            return tip
    return "Look for your maker's control app (fan / thermal mode); desktops can use the fan settings in the BIOS or the motherboard's utility."


def stamp(ts):
    import time
    return time.strftime("%H:%M:%S", time.localtime(ts))
