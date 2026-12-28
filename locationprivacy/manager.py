"""LocationPrivacyManager - ties the parts together.

   LocationPrivacyManager
   |- PermissionManager        (permissions.py)    who may get what
   |- LocationProfileManager   (profiles.py)       saved places
   |- CountryCityDatabase      (database.py)       searchable worldwide data
   |- CoordinateValidator      (validator.py)
   |- GeolocationProvider      (provider.py)       simulated / blocked / real
   |- SimulationEngine         (simulation.py)     the position sites receive
   |- MovementEngine           (movement.py)       routes and speed
   |- SitePermissionManager    (sites.py)          per-website rules
   '- dashboard()                                  honest status summary (UI lives in ui.py)

No Qt, no network, no reading of real device position. Everything is stored under `data_dir`.
"""
import os
import shutil
import time

from . import jsbridge
from .database import CountryCityDatabase, flag
from .jsonstore import delete_file, load_json, save_json
from .movement import MovementEngine
from .permissions import PermissionManager
from .profiles import LocationProfileManager
from .provider import BlockedProvider, RealProvider, SimulatedProvider
from .simulation import SimulationEngine
from .sites import SitePermissionManager, normalize_host
from .validator import CoordinateValidator, ValidationError

MODES = ("real", "simulated", "block")
MODE_LABELS = {"real": "Real Location", "simulated": "Simulated Location", "block": "Block Location"}
RECENT_SECONDS = 30


class LocationError(Exception):
    pass


class _Page:
    def __init__(self, send):
        self.send = send
        self.host = ""
        self.watchers = {}          # wid -> {"mode": 'simulated'|'real', "profile": id|None}


class LocationPrivacyManager:
    def __init__(self, data_dir, prompter=None, clock=time.time, db=None):
        self.dir, self.clock = data_dir, clock
        os.makedirs(data_dir, exist_ok=True)
        self.prompter = prompter            # prompter(host, preview_text, callback(choice)) - asynchronous
        self.listeners = []
        self.db = db or CountryCityDatabase(os.path.join(data_dir, "extra_locations.json"))
        self.profiles = LocationProfileManager(os.path.join(data_dir, "profiles.json"), self.db,
                                               lambda: self._emit("profiles"))
        self.sites = SitePermissionManager(os.path.join(data_dir, "sites.json"), self._sites_changed)
        self.permissions = PermissionManager(self.sites, lambda: (self.enabled, self.mode))
        self.sim = SimulationEngine(clock)
        self.providers = {"simulated": SimulatedProvider(self.sim), "block": BlockedProvider(),
                          "real": RealProvider()}
        self.pages = {}                     # page_key -> _Page
        self.recent = {}                    # host -> last request time
        self._queue = {}                    # (page_key, host) -> [callbacks waiting for the prompt]
        self.movement = None
        self.movement_interval = 1.0

        self._settings_path = os.path.join(data_dir, "settings.json")
        s = load_json(self._settings_path, {})
        self.enabled = bool(s.get("enabled", True))
        self.mode = s.get("mode") if s.get("mode") in MODES else "real"
        self.current = s.get("current") if isinstance(s.get("current"), dict) else None
        if not self.current:
            c = self.db.get_city("JP", "Tokyo")
            self.current = {"country": "JP", "region": c.region, "city": c.name, "latitude": c.lat,
                            "longitude": c.lon, "accuracy": 50.0}
        try:
            self.sim.set_static(self.current["latitude"], self.current["longitude"], self.current["accuracy"])
        except (KeyError, ValidationError):
            self.current = None
            self.sim.set_static(35.6762, 139.6503, 50)
        self.sim.set_jitter(float(s.get("jitter", 0.0) or 0.0))
        self.jitter = self.sim.jitter

    # ------------------------------------------------------------- events / persistence
    def add_listener(self, fn):
        self.listeners.append(fn)

    def _emit(self, event):
        for fn in list(self.listeners):
            try:
                fn(event)
            except Exception:
                pass

    def _sites_changed(self):
        self._refresh_pages()
        self._emit("sites")

    def save(self):
        save_json(self._settings_path, {"enabled": self.enabled, "mode": self.mode,
                                        "current": self.current, "jitter": self.sim.jitter})

    # ------------------------------------------------------------- settings
    def set_enabled(self, on):
        self.enabled = bool(on)
        self._changed()

    def set_mode(self, mode):
        if mode not in MODES:
            raise LocationError(f"Unknown mode: {mode}")
        self.mode = mode
        self._changed()

    def set_jitter(self, fraction):
        self.sim.set_jitter(fraction)
        self.jitter = self.sim.jitter
        self._changed()

    def apply_location(self, latitude, longitude, accuracy=50, country="", region="", city=""):
        lat, lon, acc = CoordinateValidator.coords(latitude, longitude, accuracy)
        if self.movement and self.movement.state != MovementEngine.IDLE:
            self.stop_movement()
        self.current = {"country": country, "region": region, "city": city,
                        "latitude": lat, "longitude": lon, "accuracy": acc}
        self.sim.set_static(lat, lon, acc)
        self._changed()

    def apply_profile(self, pid):
        p = self.profiles.activate(pid)
        self.apply_location(p.latitude, p.longitude, p.accuracy, p.country, p.region, p.city)
        return p

    def _changed(self):
        self.save()
        self._refresh_pages()
        self._emit("settings")

    def current_label(self):
        c = self.current or {}
        place = c.get("city") or "Custom location"
        return f"{flag(c.get('country'))} {place}" if c.get("country") else f"\U0001F4CD {place}"

    # ------------------------------------------------------------- state of one website
    def site_state(self, host):
        """What this site would get right now: 'real' | 'simulated' | 'blocked' | 'ask' (plus a reason)."""
        r = self.permissions.resolve(host, None)
        if r.mode == "block":
            return "blocked", r.reason
        if r.mode == "prompt":
            g = self.permissions.global_mode()
            return "ask", f"asks you first, then {MODE_LABELS[g].lower()}"
        return ("simulated" if r.mode == "simulated" else "real"), r.reason

    def indicator(self, host=""):
        """Toolbar state: 'real' | 'simulated' | 'blocked'."""
        if host and self.sites.get(host):
            s, _ = self.site_state(host)
            if s in ("real", "simulated", "blocked"):
                return s
        g = self.permissions.global_mode()
        return {"real": "real", "simulated": "simulated", "block": "blocked"}[g]

    # ------------------------------------------------------------- pages (tabs)
    def page_script(self, page_key):
        return jsbridge.build_page_script(page_key)

    def register_page(self, page_key, send):
        self.pages[page_key] = _Page(send)

    def page_navigated(self, page_key, host=""):
        pg = self.pages.get(page_key)
        new = normalize_host(host)
        if pg:
            pg.watchers.clear()                     # watchers die with the old document
            if pg.host != new:                      # moved to another site: "allow once" no longer applies
                self.permissions.forget_page(page_key)
            pg.host = new
        else:
            self.permissions.forget_page(page_key)
        self._emit("requests")

    def page_closed(self, page_key):
        self.pages.pop(page_key, None)
        self.permissions.forget_page(page_key)
        for k in [k for k in self._queue if k[0] == page_key]:
            del self._queue[k]
        self._emit("requests")

    def handle_page_message(self, page_key, host, raw):
        """Called with every console message of a tab. True = it was ours and has been consumed."""
        if not isinstance(raw, str) or not raw.startswith(jsbridge.PREFIX):
            return False
        pg = self.pages.get(page_key)
        m = jsbridge.parse_message(raw, page_key)
        if pg is None or m is None:
            return True                      # looks like ours but has no valid nonce: swallow and ignore
        host = normalize_host(host)
        pg.host = host
        if m["t"] == "clear":
            pg.watchers.pop(m.get("wid"), None)
            self._emit("requests")
            return True
        rid, kind, wid = m.get("id"), m.get("kind"), m.get("wid")
        if not isinstance(rid, int) or kind not in ("cur", "watch"):
            return True
        self.recent[host] = self.clock()
        self._decide(page_key, host, lambda res: self._answer(page_key, pg, host, rid, kind, wid, res))
        self._emit("requests")
        return True

    # ---- decision (may involve one prompt, shared by every request waiting on it)
    def _decide(self, page_key, host, done):
        res = self.permissions.resolve(host, page_key)
        if res.mode != "prompt":
            return done(res)
        key = (page_key, host)
        waiting = self._queue.setdefault(key, [])
        waiting.append(done)
        if len(waiting) > 1:
            return
        g = self.permissions.global_mode()

        def answered(choice):
            if key not in self._queue:       # tab was closed meanwhile
                return
            cbs = self._queue.pop(key)
            if choice == "allow_once":
                self.permissions.remember(page_key, host, True)
            elif choice == "allow_always":
                self.permissions.remember(page_key, host, True)
                self.sites.set(host, "simulated" if g == "simulated" else "real")
            elif choice == "block_always":
                self.sites.set(host, "block")
            else:
                self.permissions.remember(page_key, host, False)
            for cb in cbs:
                cb(self.permissions.resolve(host, page_key))

        if self.prompter is None:
            return answered("deny")          # no way to ask the user -> never grant
        preview = self.preview_text(g)
        try:
            self.prompter(host, preview, answered)
        except Exception:
            answered("deny")

    def preview_text(self, mode):
        if mode == "simulated":
            return f"a simulated location ({self.current_label()})"
        if mode == "real":
            return "your real location, provided by your device through the browser"
        return "nothing"

    def _position_dict(self, profile_id=None):
        p = self.profiles.get(profile_id) if profile_id else None
        if p:
            from .simulation import Fix
            return Fix(p.latitude, p.longitude, p.accuracy, None, None, int(self.clock() * 1000)).to_dict()
        return self.providers["simulated"].request().fix.to_dict()

    def _answer(self, page_key, pg, host, rid, kind, wid, res):
        if res.mode == "simulated":
            msg = {"t": "dec", "id": rid, "mode": "sim", "pos": self._position_dict(res.profile)}
        elif res.mode == "real":
            msg = {"t": "dec", "id": rid, "mode": "real"}
        else:
            msg = {"t": "dec", "id": rid, "mode": "block"}
        if kind == "watch" and res.mode in ("simulated", "real"):
            pg.watchers[wid] = {"mode": res.mode, "profile": res.profile}
        self._send(page_key, msg)
        self._emit("requests")

    def _send(self, page_key, payload):
        pg = self.pages.get(page_key)
        if pg:
            try:
                pg.send(jsbridge.event_js(page_key, payload))
            except Exception:
                pass

    # ---- reacting to changes / movement
    def _refresh_pages(self):
        for key, pg in list(self.pages.items()):
            if not pg.watchers:
                continue
            res = self.permissions.resolve(pg.host, key)
            sim, revoke = [], []
            for wid, w in list(pg.watchers.items()):
                if res.mode == "simulated" and w["mode"] == "simulated":
                    w["profile"] = res.profile
                    sim.append(wid)
                elif res.mode != w["mode"] or res.mode in ("block", "prompt"):
                    revoke.append(wid)
                    del pg.watchers[wid]
            if sim:
                self._send(key, {"t": "pos", "wids": sim, "pos": self._position_dict(res.profile)})
            if revoke:
                self._send(key, {"t": "revoke", "wids": revoke})

    # ------------------------------------------------------------- native (browser) permission requests
    def native_request(self, page_key, host, callback):
        """The engine's own geolocation permission request (e.g. from an iframe the script does not cover).
        Granted ONLY when the answer is Real; in Simulated/Blocked mode it is denied so the real
        position can never reach a site by this path."""
        host = normalize_host(host)
        self._decide(page_key, host, lambda res: callback(res.mode == "real"))

    # ------------------------------------------------------------- movement
    def start_movement(self, waypoints, speed_mps=13.9, time_scale=1.0, interval=1.0, loop=False):
        if self.permissions.global_mode() != "simulated":
            raise LocationError("Switch Location Privacy to Simulated Location before starting a movement simulation.")
        pts = [(CoordinateValidator.latitude(a), CoordinateValidator.longitude(b)) for a, b in waypoints]
        CoordinateValidator.speed(speed_mps)
        interval = CoordinateValidator.interval(interval)
        if time_scale <= 0 or time_scale > 1000:
            raise ValidationError("Time scale must be between 0 and 1000")
        self.movement = MovementEngine(pts, speed_mps, time_scale, loop)
        self.movement_interval = interval
        self.sim.attach_movement(self.movement)
        self.movement.start()
        self.sim.lat, self.sim.lon = pts[0]
        self._refresh_pages()
        self._emit("movement")

    def start_profile_movement(self, pid):
        p = self.profiles.get(pid)
        if not p or not p.movement.get("destination"):
            raise LocationError("This profile has no movement settings")
        mv = p.movement
        d = mv["destination"]
        pts = [(p.latitude, p.longitude)] + [(w["lat"], w["lon"]) for w in mv.get("waypoints", [])] \
              + [(d["lat"], d["lon"])]
        self.apply_profile(pid)
        self.start_movement(pts, mv.get("speed_mps", 13.9), mv.get("time_scale", 1.0),
                            mv.get("interval", 1.0), mv.get("loop", False))

    def pause_movement(self):
        if self.movement:
            self.movement.pause()
            self._emit("movement")

    def resume_movement(self):
        if self.movement and self.movement.state == MovementEngine.PAUSED:
            self.movement.start()
            self._emit("movement")

    def stop_movement(self):
        if self.movement:
            self.movement.stop()
            self.sim.detach_movement()
            self.movement = None
            self._refresh_pages()
            self._emit("movement")

    def tick(self, dt):
        """Advance the simulation by dt seconds and tell every watching page. Driven by a timer in the UI."""
        if not self.movement or self.movement.state != MovementEngine.RUNNING:
            return None
        fix = self.sim.tick(dt)
        lat, lon = self.movement.position
        self.current = dict(self.current or {}, latitude=lat, longitude=lon, city="On the move", country="")
        self._refresh_pages()
        if self.movement.state == MovementEngine.FINISHED:
            self.save()
        self._emit("movement")
        return fix

    # ------------------------------------------------------------- dashboard
    def requesting_sites(self):
        now = self.clock()
        hosts = {pg.host for pg in self.pages.values() if pg.watchers and pg.host}
        hosts |= {h for h, t in self.recent.items() if now - t <= RECENT_SECONDS}
        return sorted(h for h in hosts if h)

    def dashboard(self):
        g = self.permissions.global_mode()
        browser_state = {"real": "Real", "simulated": "Simulated", "block": "Blocked"}[g]
        exposure = {
            "simulated": "Not exposed through browser geolocation",
            "block": "Not exposed - location requests are refused",
            "real": "Shared only with sites you allow, through the browser's normal permission prompt",
        }[g]
        if g == "real":
            exposure_ok = None
        else:
            exposure_ok = True
        return {
            "feature_on": self.enabled,
            "browser_location": browser_state,
            "selected_location": self.current_label(),
            "real_gps_exposure": exposure,
            "real_gps_protected": exposure_ok,
            "ip_location": "Network-dependent - not changed by this feature",
            "requesting_sites": self.requesting_sites(),
            "movement": None if not self.movement else self.movement.state,
            "scope": [
                "Browser geolocation API: controlled here.",
                "Device GPS / operating-system location: not modified. In Simulated and Blocked modes the browser simply never asks it.",
                "IP-based location: not changed. Only a VPN or proxy can change what your IP address suggests.",
                "Wi-Fi / cell positioning: not changed by this feature.",
                "Network / VPN / proxy location: separate from this feature.",
            ],
        }

    # ------------------------------------------------------------- data lifecycle
    def clear_temporary(self):
        """Forget per-page allowances, the recent-request list and any running movement."""
        self.stop_movement()
        self.permissions.clear()
        self.recent.clear()
        self._queue.clear()
        for pg in self.pages.values():
            pg.watchers.clear()
        self._emit("requests")

    def delete_all_data(self):
        """Wipe profiles, site rules, saved settings and extra locations from disk and memory."""
        self.clear_temporary()
        self.profiles.profiles, self.profiles.active_id = [], None
        self.sites.rules = {}
        for name in ("profiles.json", "sites.json", "settings.json", "extra_locations.json"):
            delete_file(os.path.join(self.dir, name))
        self.enabled, self.mode, self.current = True, "real", None
        c = self.db.get_city("JP", "Tokyo")
        self.current = {"country": "JP", "region": c.region, "city": c.name,
                        "latitude": c.lat, "longitude": c.lon, "accuracy": 50.0}
        self.sim.set_static(c.lat, c.lon, 50)
        self.sim.set_jitter(0)
        self.jitter = 0.0
        self._refresh_pages()
        self._emit("settings")

    def shutdown(self):
        self.stop_movement()
        self.save()
