"""Tor control: tested against the REAL tor program (config, control port, country selection, geoip) when it is installed,
and against a fake control port for the parsing. (Reaching the live Tor network cannot be tested offline.)"""
import os, socket, socketserver, sys, tempfile, threading
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import torctl as T
res = []
def check(name, ok, extra=""): res.append(bool(ok)); print(("PASS  " if ok else "FAIL  ") + name + (f"   [{extra}]" if extra else ""))
NS = """r relayA AAAA BBBB 2024-01-01 00:00:00 1.2.3.4 9001 0
s Exit Fast Running Valid
r relayB AAAA BBBB 2024-01-01 00:00:00 5.6.7.8 9001 0
s Exit BadExit Running Valid
r relayC AAAA BBBB 2024-01-01 00:00:00 9.9.9.9 9001 0
s Fast Running Valid
r relayD AAAA BBBB 2024-01-01 00:00:00 8.8.4.4 9001 0
s Exit Running Valid
"""
p = T.parse_ns(NS)
check("router list parser reads IP and flags", p[0] == ("1.2.3.4", {"Exit", "Fast", "Running", "Valid"}) and len(p) == 4, str(p[:1]))
class Fake(socketserver.ThreadingTCPServer):
    allow_reuse_address = True; daemon_threads = True
    def __init__(self):
        geo = {"1.2.3.4": "de", "8.8.4.4": "us", "5.6.7.8": "fr"}
        class H(socketserver.StreamRequestHandler):
            def handle(h):
                for raw in h.rfile:
                    c = raw.decode().strip()
                    if c.startswith("GETINFO ns/all"):
                        h.wfile.write(b"250+ns/all=\r\n" + NS.replace("\n", "\r\n").encode() + b".\r\n250 OK\r\n")
                    elif c.startswith("GETINFO ip-to-country/"):
                        ip = c.split("/")[1]; h.wfile.write(b"250-ip-to-country/%s=%s\r\n250 OK\r\n" % (ip.encode(), geo.get(ip, "??").encode()))
                    elif c.startswith("GETINFO status/bootstrap-phase"):
                        h.wfile.write(b'250-status/bootstrap-phase=NOTICE BOOTSTRAP PROGRESS=45 TAG=loading_descriptors SUMMARY="Loading relay descriptors"\r\n250 OK\r\n')
                    else: h.wfile.write(b"250 OK\r\n")
        super().__init__(("127.0.0.1", 0), H); threading.Thread(target=self.serve_forever, daemon=True).start()
f = Fake(); tc = T.TorControl(f.server_address[1])
check("exit countries: counts usable exits per country, ignores BadExit and non-exits", tc.exit_countries() == {"de": 1, "us": 1}, str(tc.exit_countries()))
check("bootstrap progress is read", tc.bootstrap() == (45, "Loading relay descriptors"))
for bad in ("de;DROP", "d", "deu", "1a", ""):
    try: tc.set_exit_country(bad); ok = False
    except ValueError: ok = True
    if not ok: break
check("a country code that is not two letters is refused before anything is sent (no command injection)", ok)
tc.close()
tor = T.find_tor()
if not tor:
    print("SKIP  the real tor program is not installed here: real-Tor checks not run")
else:
    tmp = tempfile.mkdtemp(); tp = T.TorProcess(tor, tmp); started = tp.start()
    check(f"the real tor program starts and the control port accepts our cookie login   [{tor}]", started, tp.error)
    if started:
        c = tp.control
        check("tor version is read over the control port", (c.getinfo("version") or "").startswith("0."), c.getinfo("version"))
        c.set_exit_country("de")
        ok1, l1 = c.cmd("GETCONF ExitNodes"); ok2, l2 = c.cmd("GETCONF StrictNodes")
        check("exit country Germany: tor is configured ExitNodes={de} StrictNodes=1", ok1 and "{de}" in l1[0] and ok2 and l2[0].endswith("1"), f"{l1} {l2}")
        c.set_exit_country("jp"); check("switching to Japan changes it live", "{jp}" in c.cmd("GETCONF ExitNodes")[1][0])
        c.set_exit_country(None); ok, l = c.cmd("GETCONF ExitNodes"); ok2, l2 = c.cmd("GETCONF StrictNodes")
        check("'any exit' removes the country restriction", ok and "{" not in l[0] and l2[0].endswith("0"), f"{l} {l2}")
        check("the geoip database is loaded (8.8.8.8 is in the US)", c.getinfo("ip-to-country/8.8.8.8") == "us")
        check("NEWNYM (fresh circuits) is accepted", c.newnym())
        pct, summ = c.bootstrap(); check("bootstrap progress is readable (it cannot finish: no internet route to the Tor network here)", 0 <= pct <= 100, f"{pct}% {summ}")
        s = socket.create_connection(("127.0.0.1", tp.socks_port), timeout=5); s.sendall(b"\x05\x01\x00"); check("tor's SOCKS port answers the SOCKS5 handshake", s.recv(2) == b"\x05\x00"); s.close()
        check("the torrc written for tor sets the SOCKS port with circuit isolation and a private control cookie",
              "IsolateSOCKSAuth" in open(os.path.join(tmp, "torrc")).read() and "CookieAuthentication 1" in open(os.path.join(tmp, "torrc")).read())
        tp.stop(); check("tor is stopped cleanly", not tp.alive())

if tor:
    import time, countries as C, gateway as G
    gw = G.Gateway(); gw.start(); gw.set_upstream({"kind": "direct"}); r = C.CountryRouter(gw, tempfile.mkdtemp(), kill_switch=True)
    r.use_tor("de"); t0 = time.time()
    while time.time() - t0 < 20 and not (r.tor and r.tor.alive() and r.status()["progress"] >= 0 and "Connecting" in r.status()["text"]): time.sleep(0.3)
    time.sleep(3); st = r.status()
    check("router + the real tor: shows 'Connecting to Tor (DE)...' and stays BLOCKED while Tor cannot finish (no leak)", st["busy"] and st["blocked"] and "Tor (DE)" in st["text"] and r.tor.alive(), st["text"])
    import socket as _s
    c = _s.create_connection(("127.0.0.1", gw.port), timeout=10); c.sendall(b"\x05\x01\x00"); c.recv(2); c.sendall(b"\x05\x01\x00\x03\x0bexample.com\x00\x50"); rep = c.recv(10); c.close()
    check("   ...and a browser connection at that moment is refused", rep[1] != 0, f"reply code {rep[1]}")
    r.shutdown(); time.sleep(1); check("   ...and Tor is stopped on shutdown", not r.tor.alive())
print(); print(f"{sum(res)}/{len(res)} passed"); print("TORCTL PASSED" if all(res) else "TORCTL FAILED"); os._exit(0 if all(res) else 1)
