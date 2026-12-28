"""Voice changer JavaScript, tested in Node: the audio engine (measured pitch, mute, echo, robot, limits) and the page
script against a mock browser (mic blocking, mute, camera, per-site profiles, microphone routing, speech injection)."""
import json, os, shutil, subprocess, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import voicejs as VJ
results = []
def check(name, ok, extra=""):
    results.append(bool(ok)); print(("PASS  " if ok else "FAIL  ") + name + (f"   [{extra}]" if extra else ""))
if not shutil.which("node"):
    print("SKIP  node is not installed - voice JavaScript tests skipped"); sys.exit(0)
N = "NONCEV"
P = {"pitch": 0, "bright": 0, "robot": 0, "echo": 0, "clarity": False, "gain": 1}
def cfg(**k):
    base = {"nonce": N, "mic": True, "cam": True, "muted": False, "default": {"on": False, "params": dict(P), "device": ""}, "sites": {}}
    base.update(k); return base
def case(scenario, host="example.com", **k): return {"scenario": scenario, "host": host, "nonce": N, "script": VJ.build_script(cfg(**k))}
on12 = {"on": True, "params": dict(P, pitch=12), "device": "", "preset": "chip"}
cases = [case("insecure"), case("mic_blocked", mic=False), case("plain_mute"), case("changer", default=on12), case("video_blocked", cam=False),
         case("site_profile", "meet.example.com", sites={"example.com": on12}), case("site_profile", "other.org", sites={"example.com": on12}),
         case("route", default={"on": False, "params": dict(P), "device": "usb"}), case("allow_api"), case("speak", default=on12), case("native", default=on12)]
p = subprocess.run(["node", os.path.join(os.path.dirname(os.path.abspath(__file__)), "voice_js_harness.js")], input=json.dumps({"dsp": VJ.DSP_SRC, "cases": cases}), capture_output=True, text=True, timeout=120)
if p.returncode: print(p.stderr); check("node harness ran", False); sys.exit(1)
R = json.loads(p.stdout); D = R["dsp"]; C = R["cases"]
near = lambda a, b, tol: abs(a - b) <= tol
# ------------------------------------------------------------- the audio engine
check("pitch +12 semitones: a 440 Hz tone comes out near 880 Hz", near(D["p12"], 880, 30), D["p12"])
check("pitch -12 semitones: near 220 Hz", near(D["m12"], 220, 14), D["m12"])
check("pitch +4 semitones: near 554 Hz", near(D["p4"], 554, 22), D["p4"])
check("pitch -7 semitones: near 294 Hz", near(D["m7"], 293.7, 15), D["m7"])
check("pitch 0: untouched", near(D["p0"], 440, 6) and near(D["p0rms"], D["inRms"], 0.02), f'{D["p0"]} {D["p0rms"]:.3f}/{D["inRms"]:.3f}')
check("shifted audio keeps its loudness (0.6x - 1.1x)", all(0.6 * D["inRms"] <= D[k] <= 1.1 * D["inRms"] for k in ("p12rms", "m12rms", "p4rms")), str([round(D[k], 3) for k in ("p12rms", "m12rms", "p4rms", "inRms")]))
check("mute: silence within 20 ms-ish, and unmute brings the voice back", D["mutedTail"] < 0.001 and D["unmuteMax"] > 0.2, f'{D["mutedTail"]} {D["unmuteMax"]}')
check("robot: the original tone is replaced by ring-modulation sidebands", D["robotAtSide"] > 3 * D["robotAt440"], f'{D["robotAtSide"]:.4f} vs {D["robotAt440"]:.4f}')
check("echo: a click is repeated 180 ms later at 0.7x, and the direct sound stays", near(D["echoPeak"], 0.7, 0.02) and D["echoFirst"] > 0.9, f'{D["echoPeak"]} {D["echoFirst"]}')
check("clarity: a quiet hiss is gated down, loud input is limited below full scale", D["noiseRmsClarity"] < 0.5 * D["noiseRmsPlain"] and D["limited"] <= 1.0, f'{D["noiseRmsClarity"]:.5f}/{D["noiseRmsPlain"]:.5f}')
check("brightness: negative softens, positive boosts a 6 kHz tone", D["vsBrightLow"] < 0.5 * D["vsBrightHigh"], f'{D["vsBrightLow"]:.3f} {D["vsBrightHigh"]:.3f}')
check("extreme / garbage settings never produce NaN or out-of-range samples", D["badSamples"] == 0 and not D["nanOut"])
check("settings are sanitised (text, NaN, huge values)", D["sanitized"] == [0, 3, 1, 0], str(D["sanitized"]))
check("fast enough for real time: 5 s of audio with every effect on in < 1.5 s", D["msPer5s"] < 1500, f'{D["msPer5s"]} ms')
# ------------------------------------------------------------- the page script
ins, blocked, plain, chg, vid, siteOn, siteOff, route, allow, speak, native = C
check("script loads without errors in every scenario", all(c.get("err") is None for c in C), str([c.get("err") for c in C if c.get("err")])[:300])
check("insecure page (no microphone API): script does nothing, harmlessly", ins["api"] == "undefined")
check("microphone switched OFF: getUserMedia is refused with NotAllowedError", blocked["rejected"] == "NotAllowedError" and "blocked" in blocked["events"])
check("no changer on this site: the real stream is passed through; mute / unmute work instantly", plain["label"] == "Mic A (Built-in)" and plain["afterMute"] is False and plain["afterUnmute"] is True and plain["events"][0]["graph"] is False, str(plain["events"]))
check("changer ON: the site receives the PROCESSED track, not the real microphone", chg["label"] == "dest")
check("   ...the processing is wired in: +12 semitones through the stream => about 880 Hz", near(chg["peak"], 880, 30), chg["peak"])
check("   ...mute silences the stream; stop() releases the real mic and closes audio", chg["mutedMax"] < 0.001 and chg["ctxClosed"] and chg["statusAfter"]["calls"] == 0 and "mic-closed" in chg["events"] and "mic-open" in chg["events"], str(chg["events"]))
check("camera OFF: video is stripped from audio+video requests, refused for video-only", vid["videoTracks"] == 0 and vid["call"].get("video") is False and vid["vidOnly"] == "NotAllowedError", str(vid))
check("per-site profile: the rule for example.com covers meet.example.com but not other.org", siteOn["label"] == "dest" and siteOff["label"] == "Mic A (Built-in)")
check("microphone routing: asks again for the matching device and uses it", route["label"] == "Mic B (USB)" and route["calls"][1]["audio"]["deviceId"] == {"exact": "b"} and "routed" in route["events"], str(route["calls"]))
check("live controls: mic off / on, camera on / off, camera policy", (allow["micOff"], allow["micOn"], allow["camOff"], allow["camOn"], allow["camPolicyOff"]) == (False, True, False, True, False), str(allow))
check("speak(): refused when no call is active, plays into an active call", speak["noCall"] == "no-active-call" and speak["spoke"] is True and "speak-done" in speak["events"], str(speak))
check("replacements look native; the control interface is not enumerable", "[native code]" in native["ts"] and "[native code]" in native["tsFn"] and native["leak"] is False)
print(); print(f"{sum(results)}/{len(results)} passed"); print("VOICEJS PASSED" if all(results) else "VOICEJS FAILED")
sys.exit(0 if all(results) else 1)
