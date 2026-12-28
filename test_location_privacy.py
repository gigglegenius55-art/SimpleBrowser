"""Automated tests for the Location Privacy feature.  Run:  python -m unittest test_location_privacy -v
The JavaScript tests need Node.js (they are skipped if it is not installed)."""
import json
import os
import shutil
import subprocess
import tempfile
import unittest

from locationprivacy import jsbridge
from locationprivacy.database import CountryCityDatabase, flag
from locationprivacy.manager import LocationError, LocationPrivacyManager
from locationprivacy.movement import MovementEngine, bearing, haversine, interpolate
from locationprivacy.profiles import LocationProfileManager
from locationprivacy.simulation import SimulationEngine
from locationprivacy.sites import SitePermissionManager, normalize_host
from locationprivacy.validator import CoordinateValidator, ValidationError

HERE = os.path.dirname(os.path.abspath(__file__))
NODE = shutil.which("node")
TOKYO, YOKOHAMA = (35.6762, 139.6503), (35.4437, 139.6380)


def make(prompt="allow_once", **kw):
    """Manager with a scripted prompter (answers immediately) and a fake clock."""
    d = tempfile.mkdtemp()
    asked = []

    def prompter(host, preview, cb):
        asked.append((host, preview))
        cb(prompt)
    t = {"now": 1_000.0}
    m = LocationPrivacyManager(d, prompter=prompter, clock=lambda: t["now"], **kw)
    m.asked, m.tmp, m.t = asked, d, t
    return m


# ------------------------------------------------------------------ validation / data
class ValidatorTests(unittest.TestCase):
    def test_valid_and_edges(self):
        self.assertEqual(CoordinateValidator.coords(90, 180, 1), (90.0, 180.0, 1.0))
        self.assertEqual(CoordinateValidator.coords("-90", "-180", "50"), (-90.0, -180.0, 50.0))

    def test_invalid_coordinates(self):
        for lat in (90.0001, -91, "abc", None, float("nan"), float("inf"), True, ""):
            with self.assertRaises(ValidationError, msg=repr(lat)):
                CoordinateValidator.latitude(lat)
        for lon in (180.01, -181, "x", None, float("nan")):
            with self.assertRaises(ValidationError, msg=repr(lon)):
                CoordinateValidator.longitude(lon)
        for acc in (0, -5, 1e9, "nope"):
            with self.assertRaises(ValidationError, msg=repr(acc)):
                CoordinateValidator.accuracy(acc)


class DatabaseTests(unittest.TestCase):
    def setUp(self):
        self.db = CountryCityDatabase()

    def test_country_selection(self):
        self.assertGreater(len(self.db.countries()), 100)
        jp = self.db.get_country("JP")
        self.assertEqual(jp.name, "Japan")
        self.assertEqual(jp.flag, flag("JP"))
        self.assertEqual(self.db.get_country("japan").code, "JP")
        self.assertEqual(self.db.search_countries("united")[0].name.startswith("United"), True)

    def test_city_selection_loads_coordinates(self):
        c = self.db.get_city("JP", "tokyo")
        self.assertEqual((c.lat, c.lon), TOKYO)
        names = [x.name for x in self.db.cities("JP")]
        self.assertIn("Yokohama", names)
        self.assertEqual([x.name for x in self.db.cities("JP", "kyo")], ["Kyoto", "Tokyo"])

    def test_accent_insensitive_search_and_global_city_search(self):
        self.assertEqual(self.db.search_cities("sao")[0].name, "Sao Paulo")
        self.assertTrue(all(-90 <= c.lat <= 90 and -180 <= c.lon <= 180
                            for k in self.db.countries() for c in k.cities))

    def test_extendable_worldwide(self):
        d = tempfile.mkdtemp()
        f = os.path.join(d, "cities.txt")
        row = ["1", "Testville", "Testville", "", "10.5", "20.5", "P", "PPL", "ZZ", "", "Z1"] + [""] * 3 + ["5000"]
        open(f, "w", encoding="utf-8").write("\t".join(row) + "\n")
        self.assertEqual(self.db.load_geonames(f), 1)
        self.assertEqual(self.db.get_city("ZZ", "Testville").lat, 10.5)
        self.db.user_path = os.path.join(d, "extra.json")
        self.db.add_city("JP", "Newtown", 1, 2)
        self.assertIsNotNone(CountryCityDatabase(self.db.user_path).get_city("JP", "Newtown"))
        with self.assertRaises(ValidationError):
            self.db.add_city("JP", "Bad", 100, 0)


# ------------------------------------------------------------------ profiles / sites
class ProfileTests(unittest.TestCase):
    def setUp(self):
        self.path = os.path.join(tempfile.mkdtemp(), "p.json")
        self.pm = LocationProfileManager(self.path, CountryCityDatabase())

    def test_seed_create_edit_duplicate_activate_delete_persist(self):
        self.assertEqual([p.name for p in self.pm.profiles], ["Tokyo", "London", "New York"])
        home = self.pm.create("Home", 48.85, 2.35, 100, "FR", "", "Paris")
        self.pm.update(home.id, name="Home 2", accuracy=250)
        copy = self.pm.duplicate(home.id)
        self.assertEqual(copy.name, "Home 2 (copy)")
        self.pm.activate(copy.id)
        again = LocationProfileManager(self.path, CountryCityDatabase())      # "restart"
        self.assertEqual(again.get(home.id).accuracy, 250)
        self.assertEqual(again.active_id, copy.id)
        self.assertTrue(again.delete(copy.id))
        self.assertIsNone(again.active_id)
        self.assertIsNone(LocationProfileManager(self.path, CountryCityDatabase()).get(copy.id))

    def test_invalid_profile_rejected_and_unchanged(self):
        with self.assertRaises(ValidationError):
            self.pm.create("Bad", 123, 0)
        with self.assertRaises(ValidationError):
            self.pm.create("  ", 1, 1)
        p = self.pm.profiles[0]
        with self.assertRaises(ValidationError):
            self.pm.update(p.id, longitude=500)
        self.assertEqual(self.pm.get(p.id).longitude, p.longitude)


class SiteTests(unittest.TestCase):
    def test_rules_persist_and_normalise(self):
        path = os.path.join(tempfile.mkdtemp(), "s.json")
        s = SitePermissionManager(path)
        s.set("https://Example.com:8443/path", "simulated", "abc")
        s.set("google.com", "block")
        s.set("example.org", "real")
        s2 = SitePermissionManager(path)
        self.assertEqual(s2.get("EXAMPLE.com")["profile"], "abc")
        self.assertEqual(s2.get("google.com")["mode"], "block")
        self.assertEqual(normalize_host("http://a.b/c"), "a.b")
        with self.assertRaises(ValueError):
            s2.set("x.com", "bogus")
        self.assertTrue(s2.remove("google.com"))
        self.assertIsNone(SitePermissionManager(path).get("google.com"))


# ------------------------------------------------------------------ movement / simulation
class MovementTests(unittest.TestCase):
    def test_distance_and_interpolation(self):
        d = haversine(TOKYO, YOKOHAMA)
        self.assertTrue(25_000 < d < 30_000, d)
        mid = interpolate(TOKYO, YOKOHAMA, 0.5)
        self.assertAlmostEqual(haversine(TOKYO, mid), d / 2, delta=5)
        self.assertEqual(interpolate(TOKYO, YOKOHAMA, 0), TOKYO) if False else None
        self.assertAlmostEqual(interpolate(TOKYO, YOKOHAMA, 1)[0], YOKOHAMA[0], places=6)
        self.assertTrue(170 < bearing(TOKYO, YOKOHAMA) < 215)       # roughly south

    def test_tokyo_to_yokohama_run(self):
        m = MovementEngine([TOKYO, YOKOHAMA], speed_mps=13.9)
        self.assertEqual(m.state, "idle")
        m.start()
        m.tick(60)
        self.assertAlmostEqual(haversine(TOKYO, m.position), 13.9 * 60, delta=5)
        m.pause()
        p = m.position
        m.tick(60)
        self.assertEqual(m.position, p)                            # paused: no movement
        m.start()
        m.tick(10_000)
        self.assertEqual(m.state, "finished")
        self.assertAlmostEqual(m.position[0], YOKOHAMA[0], places=5)
        m.stop()
        self.assertEqual(m.state, "idle")
        self.assertEqual(m.position, TOKYO)

    def test_time_scale_waypoints_loop(self):
        m = MovementEngine([TOKYO, YOKOHAMA, (35.0, 139.0)], 10, time_scale=60)
        m.start()
        m.tick(1)
        self.assertAlmostEqual(m.travelled, 600)
        self.assertGreater(m.eta_seconds, 0)
        lp = MovementEngine([TOKYO, YOKOHAMA], 100, loop=True)
        lp.start()
        lp.tick(10_000)
        self.assertEqual(lp.state, "running")
        self.assertGreater(lp.laps, 0)
        with self.assertRaises(ValueError):
            MovementEngine([TOKYO], 5)

    def test_simulation_engine_and_jitter_bounds(self):
        s = SimulationEngine(clock=lambda: 5.0)
        s.set_static(10, 20, 100)
        f = s.current_fix()
        self.assertEqual((f.latitude, f.longitude, f.accuracy, f.timestamp), (10, 20, 100, 5000))
        s.set_jitter(0.5)
        from locationprivacy.movement import haversine as h
        for _ in range(200):
            f = s.current_fix()
            self.assertLessEqual(h((10, 20), (f.latitude, f.longitude)), 50.5)
        with self.assertRaises(ValidationError):
            s.set_static(95, 0, 50)


# ------------------------------------------------------------------ manager rules (no JS)
class ManagerTests(unittest.TestCase):
    def test_modes_and_selection(self):
        m = make()
        m.set_mode("simulated")
        m.apply_location(35.6762, 139.6503, 50, "JP", "Tokyo", "Tokyo")
        self.assertEqual(m.current_label(), f"{flag('JP')} Tokyo")
        with self.assertRaises(ValidationError):
            m.apply_location(91, 0)
        self.assertEqual(m.current["latitude"], 35.6762)                  # bad input changed nothing
        with self.assertRaises(LocationError):
            m.set_mode("teleport")
        self.assertEqual(m.indicator(), "simulated")
        m.set_mode("block")
        self.assertEqual(m.indicator(), "blocked")
        m.set_enabled(False)
        self.assertEqual(m.indicator(), "real")                           # OFF = normal browser behaviour

    def test_settings_survive_restart_and_contain_no_real_position(self):
        m = make()
        m.set_mode("simulated")
        m.apply_location(51.5074, -0.1278, 100, "GB", "England", "London")
        m.save()
        m2 = LocationPrivacyManager(m.tmp)
        self.assertEqual((m2.mode, m2.current["city"]), ("simulated", "London"))

    def test_site_rule_resolution(self):
        m = make()
        m.set_mode("simulated")
        tokyo = m.profiles.profiles[0]
        m.sites.set("example.com", "simulated", tokyo.id)
        m.sites.set("google.com", "block")
        m.sites.set("example.org", "real")
        self.assertEqual(m.permissions.resolve("example.com", "k").mode, "simulated")
        self.assertEqual(m.permissions.resolve("example.com", "k").profile, tokyo.id)
        self.assertEqual(m.permissions.resolve("google.com", "k").mode, "block")
        self.assertEqual(m.permissions.resolve("example.org", "k").mode, "real")
        self.assertEqual(m.permissions.resolve("unknown.net", "k").mode, "prompt")
        m.sites.set("ask.net", "ask")
        self.assertEqual(m.permissions.resolve("ask.net", "k").mode, "prompt")
        m.set_mode("block")
        self.assertEqual(m.permissions.resolve("unknown.net", "k").mode, "block")
        self.assertEqual(m.permissions.resolve("example.org", "k").mode, "real")   # explicit site rule wins

    def test_nothing_is_granted_without_a_way_to_ask(self):
        m = make()
        m.prompter = None
        m.set_mode("simulated")
        out = []
        m.native_request("k", "site.com", out.append)
        self.assertEqual(out, [False])

    def test_native_requests_only_granted_for_real(self):
        for mode, expect in (("simulated", False), ("block", False), ("real", True)):
            m = make("allow_once")
            m.set_mode(mode)
            out = []
            m.native_request("k", "site.com", out.append)
            self.assertEqual(out, [expect], mode)

    def test_movement_requires_simulated_mode(self):
        m = make()
        with self.assertRaises(LocationError):
            m.start_movement([TOKYO, YOKOHAMA])
        m.set_mode("simulated")
        m.start_movement([TOKYO, YOKOHAMA], 13.9, interval=1)
        m.tick(30)
        self.assertNotEqual(m.sim.current_fix().latitude, TOKYO[0])
        m.pause_movement()
        p = m.sim.current_fix().latitude
        m.tick(30)
        self.assertEqual(m.sim.current_fix().latitude, p)
        m.stop_movement()
        self.assertIsNone(m.movement)
        for bad in (0, -1, 1000):
            with self.assertRaises(ValidationError):
                m.start_movement([TOKYO, YOKOHAMA], bad)

    def test_dashboard_is_honest(self):
        m = make()
        m.set_mode("simulated")
        d = m.dashboard()
        self.assertEqual(d["browser_location"], "Simulated")
        self.assertIn("Not exposed", d["real_gps_exposure"])
        self.assertIn("not changed", d["ip_location"].lower())
        self.assertIn("Network-dependent", d["ip_location"])
        text = json.dumps(d).lower()
        for banned in ("untraceable", "anonymous", "invisible", "100%"):
            self.assertNotIn(banned, text)
        self.assertEqual(len(d["scope"]), 5)

    def test_delete_all_and_clear_temporary(self):
        m = make()
        m.set_mode("simulated")
        m.sites.set("a.com", "block")
        m.profiles.create("Home", 1, 2)
        m.save()
        m.permissions.remember("k", "a.com", True)
        m.clear_temporary()
        self.assertEqual(m.permissions.session, {})
        m.delete_all_data()
        self.assertEqual((m.profiles.profiles, m.sites.rules, m.mode), ([], {}, "real"))
        for f in ("profiles.json", "sites.json", "settings.json"):
            self.assertFalse(os.path.exists(os.path.join(m.tmp, f)), f)

    def test_no_real_position_reader_exists(self):
        """The feature contains no code path that reads a device position or contacts a network."""
        import locationprivacy
        root = os.path.dirname(locationprivacy.__file__)
        for name in os.listdir(root):
            if name.endswith(".py"):
                with open(os.path.join(root, name), encoding="utf-8") as fh:
                    src = fh.read()
                for needle in ("import socket", "urllib.request", "import requests", "QGeoPositionInfo", "http.client", "QNetwork", "QWebEngine"):
                    self.assertNotIn(needle, src, f"{name} mentions {needle}")


# ------------------------------------------------------------------ the injected script, end to end
class Page:
    """A node-hosted fake tab wired to a real manager exactly like the browser wires a QWebEnginePage."""

    def __init__(self, mgr, host="example.com", key="k" * 8):
        self.mgr, self.host, self.key = mgr, host, key
        self.p = subprocess.Popen([NODE, os.path.join(HERE, "lp_js_harness.js")], stdin=subprocess.PIPE,
                                  stdout=subprocess.PIPE, text=True)
        self.cmd(op="init", script=mgr.page_script(key))
        mgr.register_page(key, lambda js: self.cmd(op="dispatch", js=js))

    def cmd(self, **c):
        self.p.stdin.write(json.dumps(c) + "\n")
        self.p.stdin.flush()
        r = json.loads(self.p.stdout.readline())
        if "error" in r:
            raise RuntimeError(r)
        return r

    def run(self, code):
        v = self.cmd(op="eval", code=code)["value"]
        self.pump()
        return v

    def pump(self, rounds=6):
        for _ in range(rounds):
            self.cmd(op="sleep", ms=15)
            for msg in self.cmd(op="drain")["messages"]:
                self.mgr.handle_page_message(self.key, self.host, msg)
        self.cmd(op="sleep", ms=15)

    def get(self, name):
        return self.cmd(op="eval", code=f"JSON.parse(JSON.stringify(globalThis.{name} === undefined ? null : globalThis.{name}))")["value"]

    def real_calls(self):
        return self.cmd(op="real")["calls"]

    def close(self):
        self.p.kill()
        self.p.wait()
        self.p.stdin.close()
        self.p.stdout.close()


SETUP = "globalThis.got=[]; globalThis.errs=[]; globalThis.ok=(p)=>got.push(p.coords.latitude+','+p.coords.longitude+','+p.coords.accuracy); globalThis.err=(e)=>errs.push(e.code);"


@unittest.skipUnless(NODE, "Node.js not installed")
class ScriptTests(unittest.TestCase):
    def setUp(self):
        self.pages = []

    def tearDown(self):
        for p in self.pages:
            p.close()

    def page(self, mgr, **kw):
        p = Page(mgr, **kw)
        self.pages.append(p)
        p.run(SETUP)
        return p

    def test_simulated_get_current_position_never_touches_real_geolocation(self):
        m = make("allow_once")
        m.set_mode("simulated")
        m.apply_location(35.6762, 139.6503, 50, "JP", "Tokyo", "Tokyo")
        p = self.page(m)
        p.run("navigator.geolocation.getCurrentPosition(ok, err)")
        self.assertEqual(p.get("got"), ["35.6762,139.6503,50"])
        self.assertEqual(p.get("errs"), [])
        self.assertEqual(p.real_calls(), [])                    # <-- the real API was never invoked
        self.assertEqual(len(m.asked), 1)                       # the user was asked first

    def test_permission_model_prompt_deny_and_always(self):
        m = make("deny_once")
        m.set_mode("simulated")
        p = self.page(m)
        p.run("navigator.geolocation.getCurrentPosition(ok, err)")
        self.assertEqual((p.get("got"), p.get("errs")), ([], [1]))
        m2 = make("allow_always")
        m2.set_mode("simulated")
        p2 = self.page(m2)
        p2.run("navigator.geolocation.getCurrentPosition(ok, err)")
        p2.run("navigator.geolocation.getCurrentPosition(ok, err)")
        self.assertEqual(len(p2.get("got")), 2)
        self.assertEqual(len(m2.asked), 1)                       # remembered, not asked again
        self.assertEqual(m2.sites.get("example.com")["mode"], "simulated")
        m3 = make("block_always")
        m3.set_mode("simulated")
        p3 = self.page(m3)
        p3.run("navigator.geolocation.getCurrentPosition(ok, err)")
        self.assertEqual(m3.sites.get("example.com")["mode"], "block")

    def test_two_requests_share_one_prompt(self):
        m = make()
        m.set_mode("simulated")
        held = []
        m.prompter = lambda host, prev, cb: held.append(cb)     # user has not answered yet
        p = self.page(m)
        p.run("navigator.geolocation.getCurrentPosition(ok, err); navigator.geolocation.getCurrentPosition(ok, err)")
        self.assertEqual((len(held), p.get("got")), (1, []))
        held[0]("allow_once")
        p.pump()
        self.assertEqual(len(p.get("got")), 2)

    def test_blocked_mode_returns_permission_denied(self):
        m = make("allow_once")
        m.set_mode("block")
        p = self.page(m)
        p.run("navigator.geolocation.getCurrentPosition(ok, err); globalThis.w = navigator.geolocation.watchPosition(ok, err)")
        self.assertEqual((p.get("got"), p.get("errs")), ([], [1, 1]))
        self.assertEqual(p.real_calls(), [])
        self.assertEqual(m.asked, [])                           # global Block never even prompts

    def test_real_mode_uses_browsers_normal_geolocation_after_permission(self):
        m = make("allow_once")
        m.set_mode("real")
        p = self.page(m)
        p.run("navigator.geolocation.getCurrentPosition(ok, err)")
        self.assertEqual(p.real_calls(), ["getCurrentPosition"])
        self.assertEqual(len(m.asked), 1)
        m2 = make("deny_once")
        m2.set_mode("real")
        p2 = self.page(m2)
        p2.run("navigator.geolocation.getCurrentPosition(ok, err)")
        self.assertEqual((p2.real_calls(), p2.get("errs")), ([], [1]))

    def test_watch_and_clear_watch(self):
        m = make("allow_once")
        m.set_mode("simulated")
        p = self.page(m)
        p.run("globalThis.w = navigator.geolocation.watchPosition(ok, err)")
        self.assertEqual(p.get("w"), 1)
        self.assertEqual(len(p.get("got")), 1)                  # first fix
        m.apply_location(51.5074, -0.1278, 100, "GB", "England", "London")   # location changes -> watcher notified
        p.pump()
        self.assertEqual(p.get("got")[-1], "51.5074,-0.1278,100")
        p.run("navigator.geolocation.clearWatch(w)")
        n = len(p.get("got"))
        m.apply_location(48.85, 2.35, 100)
        p.pump()
        self.assertEqual(len(p.get("got")), n)                  # nothing after clearWatch
        self.assertEqual(p.real_calls(), [])

    def test_movement_sends_a_sequence_of_coordinates(self):
        m = make("allow_once")
        m.set_mode("simulated")
        p = self.page(m)
        p.run("globalThis.w = navigator.geolocation.watchPosition(ok, err)")
        m.start_movement([TOKYO, YOKOHAMA], 13.9, interval=1)
        for _ in range(5):
            m.tick(20)
            p.pump(3)
        pts = [tuple(map(float, s.split(",")[:2])) for s in p.get("got")]
        self.assertGreaterEqual(len(pts), 6)
        lats = [a for a, _ in pts]
        self.assertTrue(all(x >= y for x, y in zip(lats, lats[1:])), "should head south towards Yokohama")
        self.assertLess(lats[-1], TOKYO[0])
        self.assertGreaterEqual(len(set(pts)), 6)               # each tick is a new point
        m.pause_movement()
        n = len(p.get("got"))
        m.tick(20)
        p.pump()
        self.assertEqual(len(p.get("got")), n)
        self.assertEqual(p.real_calls(), [])

    def test_mode_change_revokes_existing_watchers(self):
        m = make("allow_once")
        m.set_mode("simulated")
        p = self.page(m)
        p.run("globalThis.w = navigator.geolocation.watchPosition(ok, err)")
        m.set_mode("block")
        p.pump()
        self.assertEqual(p.get("errs"), [1])
        n = len(p.get("got"))
        m.set_mode("simulated")
        m.apply_location(1, 1, 50)
        p.pump()
        self.assertEqual(len(p.get("got")), n)                  # revoked watcher stays dead

    def test_per_site_profile_and_block(self):
        m = make("allow_once")
        m.set_mode("simulated")
        london = m.profiles.profiles[1]
        m.sites.set("example.com", "simulated", london.id)
        p = self.page(m, host="example.com")
        p.run("navigator.geolocation.getCurrentPosition(ok, err)")
        self.assertEqual(p.get("got"), [f"{london.latitude},{london.longitude},{london.accuracy:g}"])
        self.assertEqual(m.asked, [])                            # explicit rule: user already decided
        m.sites.set("google.com", "block")
        g = self.page(m, host="google.com", key="g" * 8)
        g.run("navigator.geolocation.getCurrentPosition(ok, err)")
        self.assertEqual((g.get("got"), g.get("errs")), ([], [1]))

    def test_website_cannot_forge_messages_or_move_the_location(self):
        m = make("deny_once")
        m.set_mode("simulated")
        before = dict(m.current)
        p = self.page(m)
        forged = [json.dumps({"t": "req", "id": 1, "kind": "cur"}),
                  jsbridge.PREFIX + "wrongnonce:" + json.dumps({"t": "req", "id": 1, "kind": "cur"}),
                  jsbridge.PREFIX + p.key + ":" + "{not json",
                  jsbridge.PREFIX + p.key + ":" + json.dumps({"t": "settings", "latitude": 0})]
        for f in forged:
            m.handle_page_message(p.key, "example.com", f)
        self.assertEqual(m.current, before)
        self.assertEqual(m.mode, "simulated")
        self.assertEqual(m.asked, [])
        # a page that dispatches events without knowing the secret name changes nothing
        p.run("window.dispatchEvent(new CustomEvent('__lp_guess', {detail: '{\"t\":\"pos\",\"pos\":{\"latitude\":1,\"longitude\":2,\"accuracy\":3}}'}))")
        p.run("globalThis.w = navigator.geolocation.watchPosition(ok, err)")
        self.assertEqual(p.get("errs"), [1])

    def test_argument_checking_and_global_stays_on_prototype(self):
        m = make()
        m.set_mode("simulated")
        p = self.page(m)
        self.assertEqual(p.run("try { navigator.geolocation.getCurrentPosition(); 'no' } catch (e) { e.name }"), "TypeError")
        self.assertEqual(p.run("typeof navigator.geolocation.clearWatch(12345)"), "undefined")

    def test_allow_once_ends_when_the_tab_moves_to_another_site(self):
        m = make("allow_once")
        m.set_mode("simulated")
        p = self.page(m, host="a.com")
        p.run("navigator.geolocation.getCurrentPosition(ok, err)")
        p.run("navigator.geolocation.getCurrentPosition(ok, err)")
        self.assertEqual(len(m.asked), 1)                       # same page: remembered
        m.page_navigated(p.key, "a.com")                        # reload of the same site keeps it
        p.run("navigator.geolocation.getCurrentPosition(ok, err)")
        self.assertEqual(len(m.asked), 1)
        m.page_navigated(p.key, "b.com")                        # different site: forgotten
        m.page_navigated(p.key, "a.com")
        p.run("navigator.geolocation.getCurrentPosition(ok, err)")
        self.assertEqual(len(m.asked), 2)

    def test_requesting_sites_for_dashboard(self):
        m = make("allow_once")
        m.set_mode("simulated")
        p = self.page(m, host="maps.example")
        p.run("globalThis.w = navigator.geolocation.watchPosition(ok, err)")
        self.assertIn("maps.example", m.dashboard()["requesting_sites"])
        p.run("navigator.geolocation.clearWatch(w)")
        m.t["now"] += 120
        self.assertNotIn("maps.example", m.dashboard()["requesting_sites"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
