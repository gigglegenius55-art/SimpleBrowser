"""Country router: server list parsing, and the kill-switch state machine (with a fake Tor so every case can be forced)."""
import os, sys, tempfile, threading, time
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import countries as C, gateway as G
res = []
def check(name, ok, extra=""): res.append(bool(ok)); print(("PASS  " if ok else "FAIL  ") + name + (f"   [{extra}]" if extra else ""))
s, errs = C.parse_servers("""# comment
DE socks5://alice:p%40ss@de1.example.com:1080  Frankfurt
us http://us1.example.com
FR socks5h://fr1.example.com
JP fr2.example.com:9050
""")
check("server list: SOCKS5 with login (password %40 decoded), HTTP default port 8080, socks5h, bare host:port", errs == [] and
      s["DE"][0] == {"kind": "socks5", "host": "de1.example.com", "port": 1080, "user": "alice", "password": "p@ss", "label": "Frankfurt"} and
      s["US"][0]["kind"] == "http" and s["US"][0]["port"] == 8080 and s["FR"][0]["kind"] == "socks5" and s["JP"][0]["port"] == 9050, str(s["DE"][0]))
_, errs = C.parse_servers("DEU socks5://x:1\nDE ftp://x:1\nDE http://:80\nDE\nDE socks5://h:99999")
check("bad lines are reported with their line number, never silently ignored", len(errs) == 5 and errs[0].startswith("line 1"), str(errs[:2]))
check("the exit check reads Cloudflare's trace answer", C.parse_trace("fl=1\nip=203.0.113.9\nloc=DE\ntls=TLSv1.3") == {"ip": "203.0.113.9", "loc": "DE"})
class FakeCtl:
    def __init__(s, t): s.t = t
    def bootstrap(s):
        if s.t.fail_boot: return (30, "stuck")
        s.t.pct = min(100, s.t.pct + 50); return (s.t.pct, "")
    def set_exit_country(s, cc): s.t.countries.append(cc)
    def exit_countries(s): return {"de": 80, "us": 200}
class FakeTor:
    def __init__(s, path, d): s.pct = 0; s.fail_boot = False; s.countries = []; s.socks_port = 9999; s.control = FakeCtl(s); s._alive = False; s.error = ""; s.gate = None
    def start(s):
        if FakeTor.gate: FakeTor.gate.wait(5)
        if FakeTor.refuse: s.error = "tor stopped at start-up"; return False
        s._alive = True; return True
    def alive(s): return s._alive
    def stop(s): s._alive = False
FakeTor.gate = None; FakeTor.refuse = False
def wait(cond, t=8):
    t0 = time.time()
    while not cond() and time.time() - t0 < t: time.sleep(0.02)
    return cond()
def mk(kill=True):
    FakeTor.gate = None; FakeTor.refuse = False
    gw = G.Gateway(); gw.set_upstream({"kind": "direct"})
    return gw, C.CountryRouter(gw, tempfile.mkdtemp(), tor_path="/fake/tor", kill_switch=kill, tor_factory=FakeTor)
gw, r = mk()
r.use_direct(); check("direct: the gateway goes out directly", gw.upstream["kind"] == "direct" and r.status()["text"] == "Direct - no VPN")
text = "DE socks5://u:p@de1.example.com:1080 Frankfurt\nUS http://us1.example.com:8080\n"
check("saving a valid server list works and is remembered", r.save_servers(text) == [] and C.CountryRouter(gw, r.data_dir).servers["DE"][0]["host"] == "de1.example.com")
bad_before = open(r.servers_path).read(); check("an invalid list is refused and the saved one is untouched", r.save_servers("XX ftp://nonsense") != [] and open(r.servers_path).read() == bad_before)
check("my server: the gateway switches to that country's server", r.use_server("de") and gw.upstream["host"] == "de1.example.com" and r.status()["cc"] == "DE", r.status()["text"])
check("a country with no saved server is reported, route unchanged", not r.use_server("BR") and gw.upstream["host"] == "de1.example.com" and "BR" in r.error)
# ---- Tor, kill switch ON
gw, r = mk(True); FakeTor.gate = threading.Event(); r.use_tor("de")
check("KILL SWITCH ON: while Tor is still starting, the gateway is BLOCKED (nothing leaks)", gw.upstream["kind"] == "blocked" and r.status()["busy"], r.status()["text"])
FakeTor.gate.set(); check("Tor ready -> the gateway now uses Tor's SOCKS port", wait(lambda: gw.upstream.get("kind") == "socks5" and gw.upstream.get("port") == 9999), str(gw.upstream))
check("   ...and Tor was told to use Germany", r.tor.countries == ["de"] and r.status()["text"] == "Connected: Tor (DE)", r.status()["text"])
u1 = gw.upstream["user"]; r.use_tor("jp"); wait(lambda: r.tor.countries == ["de", "jp"] and not r.busy)
check("switching Germany -> Japan: new exit country and a NEW circuit login (no reuse of German circuits)", r.tor.countries == ["de", "jp"] and gw.upstream["user"] != u1)
# ---- failures
gw, r = mk(True); FakeTor.refuse = True; r.use_tor("de"); wait(lambda: not r.busy)
check("Tor fails to start + kill switch ON: stays BLOCKED and says so (no silent direct connection)", gw.upstream["kind"] == "blocked" and r.status()["text"].startswith("BLOCKED (kill switch)"), r.status()["text"])
gw, r = mk(False); FakeTor.refuse = True; r.use_tor("de"); wait(lambda: not r.busy)
check("Tor fails + kill switch OFF: goes back to the route you had", gw.upstream["kind"] == "direct" and r.error != "", r.status()["text"])
gw, r = mk(True); C.BOOTSTRAP_TIMEOUT = 1.5; orig = FakeTor.__init__
def _slow(s, p, d): orig(s, p, d); s.fail_boot = True
FakeTor.__init__ = _slow; r.use_tor(None); wait(lambda: not r.busy, 10); FakeTor.__init__ = orig; C.BOOTSTRAP_TIMEOUT = 150
check("Tor cannot reach its network (stuck): reported after the timeout, still blocked", "stuck at 30%" in r.error and gw.upstream["kind"] == "blocked", r.error[:70])
r2 = C.CountryRouter(gw, tempfile.mkdtemp(), tor_path="", kill_switch=True, tor_factory=FakeTor)
import torctl; orig_find = torctl.find_tor; torctl.find_tor = lambda saved="": ""; r2.use_tor("de"); wait(lambda: not r2.busy); torctl.find_tor = orig_find
check("no Tor program installed: a clear message tells the user what to do", "Tor program was not found" in r2.error, r2.error[:80])
# ---- changing your mind while connecting
gw, r = mk(True); FakeTor.gate = threading.Event(); r.use_tor("de"); r.use_direct(); FakeTor.gate.set(); time.sleep(1.0)
check("choosing Direct while Tor is still connecting cancels it (Tor finishing later does not hijack the route)", gw.upstream["kind"] == "direct" and r.status()["text"] == "Direct - no VPN", str(gw.upstream))
gw, r = mk(True); r.use_tor("de"); wait(lambda: not r.busy)
check("exit countries: the live list from Tor when it is ready", r.exit_countries() == {"DE": 80, "US": 200}, str(r.exit_countries()))
check("exit countries: a sensible built-in list before Tor is ready", "DE" in C.CountryRouter(G.Gateway(), tempfile.mkdtemp()).exit_countries())
hs, herrs = C.parse_servers("CH https://ch1.example.com Zurich\n")
check("https:// proxy stays encrypted ('https', default port 443) and is not downgraded to http",
      herrs == [] and hs["CH"][0]["kind"] == "https" and hs["CH"][0]["port"] == 443, str(hs.get("CH")))
gw, r = mk(True); r.use_tor("de"); wait(lambda: not r.busy)
r.tor._alive = False
check("dead Tor process is detected in status() instead of claiming Connected",
      "Tor stopped" in r.status()["text"] and "BLOCKED" in r.status()["text"], r.status()["text"])
r.tor._alive = True; calls = {"n": 0}
orig_ec = r.tor.control.exit_countries
def _count_ec():
    calls["n"] += 1; return orig_ec()
r.tor.control.exit_countries = _count_ec
r.exit_countries(); r.exit_countries()
check("exit_countries() is cached so opening the Connection menu stays instant", calls["n"] == 1, f"calls={calls['n']}")
print(); print(f"{sum(res)}/{len(res)} passed"); print("COUNTRIES PASSED" if all(res) else "COUNTRIES FAILED"); os._exit(0 if all(res) else 1)
