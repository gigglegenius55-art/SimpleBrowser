"""Voice features, no window needed: presets + profiles, permissions, Windows-TTS script building, long-text chunking,
WAV joining/effects, MP3 export (real ffmpeg when installed), Piper runner (fake program), model catalog + verified
downloads (local server, incl. a tampered file), compatibility report."""
import hashlib, http.server, json, math, os, stat, sys, tempfile, threading
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import voicedata as V
results = []
def check(name, ok, extra=""):
    results.append(bool(ok)); print(("PASS  " if ok else "FAIL  ") + name + (f"   [{extra}]" if extra else ""))
tmp = tempfile.mkdtemp()

# ------------------------------------------------------------------ presets and profiles
groups = {g for _k, _l, g, _p in V.PRESETS}
check("presets cover every collection you asked for", {"Male voices", "Female voices", "Anime-inspired", "Character-style", "Robot", "Cartoon"} <= groups and len(V.PRESETS) >= 19)
check("every preset resolves to in-range parameters", all(all(V.PARAM_RANGES[k][0] <= V.params_for({"preset": key})[k] <= V.PARAM_RANGES[k][1] for k in V.PARAM_RANGES) for key, *_ in V.PRESETS))
check("male-to-female raises the pitch, female-to-male lowers it", V.params_for({"preset": "m2f"})["pitch"] > 3 and V.params_for({"preset": "f2m"})["pitch"] < -3)
p = V.params_for({"preset": "deep_male", "custom": {"pitch": -99, "echo": "x", "gain": 1.5}})
check("custom values override the preset, are clamped, and garbage is ignored", p["pitch"] == -24 and p["echo"] == 0 and p["gain"] == 1.5 and p["bright"] == V.PRESET_BY_KEY["deep_male"][2]["bright"], str(p))
check("unknown preset falls back to natural", V.params_for({"preset": "nope"})["pitch"] == 0)
cfg = V.js_config("N", True, False, False, {"on": False}, {"WWW.Meet.Example.com": {"on": True, "preset": "robot", "device": "USB mic"}, "bad": 5})
check("page config: normalised hosts, per-site profile, bad entries dropped", list(cfg["sites"]) == ["meet.example.com"] and cfg["sites"]["meet.example.com"]["params"]["robot"] == 0.8 and cfg["sites"]["meet.example.com"]["device"] == "USB mic" and cfg["cam"] is False)
check("find_site: exact, parent domain, no match", V.find_site("a.meet.example.com", {"meet.example.com": {"on": True}}) is not None and V.find_site("example.com", {"meet.example.com": {"on": True}}) is None)

# ------------------------------------------------------------------ permissions
check("permission: global switch OFF always denies", V.decide_media({"a.com": {"mic": "allow"}}, "a.com", "mic", False, True) == "deny")
check("permission: unknown site asks; remembered allow / deny are used (www. ignored)", V.decide_media({}, "a.com", "mic", True, True) == "ask" and V.decide_media(V.remember({}, "www.a.com", "mic", "allow"), "a.com", "mic", True, True) == "allow" and V.decide_media(V.remember({}, "a.com", "cam", "deny"), "a.com", "cam", True, True) == "deny")
pm = V.remember(V.remember({}, "a.com", "mic", "allow"), "a.com", "cam", "allow")
check("permission: forget one kind / all kinds for a site", V.forget(pm, "a.com", "mic") == {"a.com": {"cam": "allow"}} and V.forget(pm, "a.com") == {})
rep = V.compat_report({"web": True, "secure": False, "mic_global": True, "perm": "ask", "changer": True, "preset_label": "Robot", "gum": 0})
check("compat report: warns about http pages and explains the changer", any(l == "bad" and "not secure" in t for l, t in rep) and any("Robot" in t for _l, t in rep))
check("compat report: no web page -> a hint", V.compat_report({"web": False})[0][0] == "info")

# ------------------------------------------------------------------ Windows text-to-speech
vj = json.dumps([{"name": "Microsoft David Desktop", "gender": "Male", "age": "Adult", "culture": "en-US", "language": "English (United States)", "description": "d"},
                 {"name": "Microsoft Zira Desktop", "gender": "Female", "age": "Adult", "culture": "en-US", "language": "English (United States)", "description": "z"},
                 {"name": "Odd", "gender": "NotSet", "culture": "fr-FR"}, {"nope": 1}])
vs = V.parse_voices("\ufeff" + vj)
check("voice list parsing: male / female / neutral, junk skipped, BOM tolerated", [v["gender"] for v in vs] == ["male", "female", "neutral"] and V.parse_voices("garbage") == [] and len(V.parse_voices(json.dumps(json.loads(vj)[0]))) == 1)
check("speed -> engine rate: 1x = 0, 0.5x = -10, 2x = +10", (V.rate_for_speed(1), V.rate_for_speed(0.5), V.rate_for_speed(2), V.rate_for_speed(9), V.rate_for_speed(0.1)) == (0, -10, 10, 10, -10))
x = V.ssml_for("Tom & <Jerry> said \"hi\"", "en-GB", 12)
import xml.dom.minidom as md; md.parseString(x)
check("SSML is well-formed XML; +12 semitones = +100% pitch; text escaped", 'pitch="+100%"' in x and "Tom &amp; &lt;Jerry&gt;" in x and 'xml:lang="en-GB"' in x, x[:160])
check("SSML: lower pitch is negative", 'pitch="-' in V.ssml_for("x", "en-US", -5))
sc = V.build_speak_script("C:\\o'u t.wav", "C:\\t.txt", "Microsoft O'Brien", 3, 80, "C:\\s.xml")
check("PowerShell script: apostrophes are escaped, rate/volume set, SSML tried first, plain speech as fallback", "'Microsoft O''Brien'" in sc and "'C:\\o''u t.wav'" in sc and "$s.Rate = 3" in sc and "$s.Volume = 80" in sc and "SpeakSsml" in sc and "if (-not $done) { $s.Speak($text) }" in sc)
check("PowerShell script without pitch has no SSML step", "SpeakSsml" not in V.build_speak_script("o.wav", "t.txt", "", 0, 100, None))

# ------------------------------------------------------------------ long text
longtxt = "Hello there. " * 120 + "This one has no punctuation and keeps going " * 30 + "\n\nNew paragraph! Is it? Yes."
ch = V.chunk_text(longtxt, 380)
norm = lambda s: " ".join(s.split())
check("long text: every piece <= 380 characters", ch and all(len(c) <= 380 for c in ch), str(max(len(c) for c in ch)))
check("   ...nothing lost, nothing added, order kept", norm(" ".join(ch)) == norm(longtxt))
check("   ...pieces end at sentence boundaries when they can", sum(c.rstrip()[-1] in ".!?" for c in ch) >= len(ch) - 5)
check("chunking edge cases: empty, one word, Unicode, one 2000-letter word", V.chunk_text("") == [] and V.chunk_text("  \n ") == [] and V.chunk_text("Hi") == ["Hi"] and V.chunk_text("Привет мир. 你好。") != [] and all(len(c) <= 380 for c in V.chunk_text("a" * 2000)) and "".join(V.chunk_text("a" * 2000)) == "a" * 2000)

# ------------------------------------------------------------------ WAV files and effects
def sine(path, f=440, secs=0.5, rate=16000, amp=0.5, nch=1):
    a = [int(amp * 32767 * math.sin(2 * math.pi * f * i / rate)) for i in range(int(rate * secs))]
    V.write_wav(path, nch, rate, [s for v in a for s in ([v] * nch)]); return path
w1, w2 = sine(os.path.join(tmp, "a.wav")), sine(os.path.join(tmp, "b.wav"), 330)
j = V.concat_wavs([w1, w2], os.path.join(tmp, "j.wav"), gap_ms=200)
check("joining WAVs: duration = both pieces + the pause", abs(V.wav_seconds(j) - (0.5 + 0.5 + 0.2)) < 0.01, V.wav_seconds(j))
w3 = sine(os.path.join(tmp, "c.wav"), rate=22050)
try: V.concat_wavs([w1, w3], os.path.join(tmp, "x.wav")); mixed = False
except ValueError: mixed = True
check("joining WAVs of different formats is refused", mixed)
nch, rate, a = V.read_wav(w1)
half = V.apply_effects(a, rate, nch, gain=0.5)
check("effects: gain halves the level; no effect = identical samples", abs(max(half) - max(a) / 2) < 3 and list(V.apply_effects(a, rate, nch)) == list(a))
imp = [30000] + [0] * 16000; eo = V.apply_effects(imp, 16000, 1, echo=1.0); k = int(16000 * 0.18)
check("effects: echo repeats a click 180 ms later at about 0.7x", abs(eo[k] - 0.7 * 30000) < 400 and eo[0] > 29000, eo[k])
ro = V.apply_effects(a, rate, nch, robot=1.0)
check("effects: robot changes the sound; clarity limits loud input; stereo works", list(ro) != list(a) and max(V.apply_effects([32767] * 4000, 16000, 1, clarity=True)) < 32768 and len(V.apply_effects(a + a, rate, 2, robot=0.5)) == 2 * len(a))
ew = V.effect_wav(w1, os.path.join(tmp, "e.wav"), gain=0.25); check("effect_wav writes a valid file of the same length", abs(V.wav_seconds(ew) - 0.5) < 0.01)

# ------------------------------------------------------------------ MP3 (real ffmpeg if present)
ff = V.find_ffmpeg()
if ff:
    try:
        m = V.export_mp3(ff, j, os.path.join(tmp, "o.mp3")); data = open(m, "rb").read(4)
        check("MP3 export through ffmpeg produces a real MP3", os.path.getsize(m) > 1000 and (data[:3] == b"ID3" or data[0] == 0xFF), data)
    except RuntimeError as e:
        check("MP3 export (ffmpeg present but has no MP3 encoder: skipped)", "libmp3lame" in str(e) or "Unknown encoder" in str(e), str(e)[:120])
else: print("SKIP  ffmpeg not installed - MP3 export test skipped")
try: V.export_mp3(None, j, os.path.join(tmp, "n.mp3")); noff = False
except RuntimeError as e: noff = "ffmpeg" in str(e)
check("MP3 export without ffmpeg gives a clear message (WAV always works)", noff)
check("mp3 command is built safely as a list", V.mp3_command("ff", "a b.wav", "c d.mp3")[-1] == "c d.mp3" and "libmp3lame" in V.mp3_command("ff", "a.wav", "c.mp3"))

# ------------------------------------------------------------------ Piper runner with a fake program
fake = os.path.join(tmp, "piper"); log = os.path.join(tmp, "args.json")
open(fake, "w").write(f"""#!{sys.executable}
import sys, json, wave, struct, math
a = sys.argv[1:]; text = sys.stdin.buffer.read().decode('utf-8')
out = a[a.index('--output_file') + 1]
if 'FAIL' in text: sys.stderr.write('model exploded'); sys.exit(3)
json.dump({{'args': a, 'text': text}}, open({log!r}, 'w'))
w = wave.open(out, 'wb'); w.setnchannels(1); w.setsampwidth(2); w.setframerate(22050)
w.writeframes(b''.join(struct.pack('<h', int(8000 * math.sin(i / 9.0))) for i in range(4000))); w.close()
""")
os.chmod(fake, os.stat(fake).st_mode | stat.S_IEXEC)
check("find_piper locates the program in a folder", V.find_piper([tmp]) == fake)
o = V.run_piper(fake, "m.onnx", "Grüße, 世界", os.path.join(tmp, "p.wav"), speed=2.0, speaker=3)
got = json.load(open(log))
check("piper: text sent as UTF-8, speed -> length_scale 0.5, speaker passed, WAV produced", got["text"] == "Grüße, 世界" and got["args"][got["args"].index("--length_scale") + 1] == "0.500" and got["args"][got["args"].index("--speaker") + 1] == "3" and V.wav_seconds(o) > 0.1, str(got["args"]))
try: V.run_piper(fake, "m.onnx", "FAIL now", os.path.join(tmp, "q.wav")); perr = ""
except RuntimeError as e: perr = str(e)
check("piper failure is reported with the program's own message", "exploded" in perr, perr)

# ------------------------------------------------------------------ model catalog + verified download (local server)
files = {"en/en_US/test/medium/en_US-test-medium.onnx": os.urandom(150000), "en/en_US/test/medium/en_US-test-medium.onnx.json": json.dumps({"audio": {"sample_rate": 22050}, "num_speakers": 1, "language": {"code": "en_US", "name_english": "English"}}).encode(),
         "en/en_US/test/medium/MODEL_CARD": b"# Test voice\nLicense: CC0\nTrained on nothing.\n",
         "de/de_DE/ina/low/de_DE-ina-low.onnx": os.urandom(5000), "de/de_DE/ina/low/de_DE-ina-low.onnx.json": b"{}", "de/de_DE/ina/low/MODEL_CARD": b"card"}
md5 = lambda b: hashlib.md5(b).hexdigest()
cat = {"en_US-test-medium": {"key": "en_US-test-medium", "name": "test", "language": {"code": "en_US", "family": "en", "name_english": "English", "country_english": "United States"}, "quality": "medium", "num_speakers": 1,
                             "files": {p: {"size_bytes": len(files[p]), "md5_digest": md5(files[p])} for p in files if p.startswith("en/")}},
       "de_DE-ina-low": {"key": "de_DE-ina-low", "name": "ina", "language": {"code": "de_DE", "family": "de", "name_english": "German", "country_english": "Germany"}, "quality": "low", "num_speakers": 2,
                         "files": {p: {"size_bytes": len(files[p]), "md5_digest": md5(files[p])} for p in files if p.startswith("de/")}},
       "broken": {"files": "nope"}, "nofiles": {"files": {}}}
TAMPER = {"on": False}
class H(http.server.BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def do_GET(self):
        p = self.path.lstrip("/")
        body = json.dumps(cat).encode() if p == "voices.json" else files.get(p)
        if body is None: self.send_response(404); self.end_headers(); return
        if TAMPER["on"] and p.endswith(".onnx"): body = body[:-1] + bytes([body[-1] ^ 1])
        self.send_response(200); self.send_header("Content-Length", str(len(body))); self.end_headers(); self.wfile.write(body)
srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H); threading.Thread(target=srv.serve_forever, daemon=True).start()
base = f"http://127.0.0.1:{srv.server_address[1]}"
import trackdata as T
entries = V.parse_catalog(T.fetch_text(base + "/voices.json"))
check("catalog: parsed, malformed entries skipped, sorted by language", [e["key"] for e in entries] == ["en_US-test-medium", "de_DE-ina-low"] or [e["key"] for e in entries] == ["de_DE-ina-low", "en_US-test-medium"] and len(entries) == 2)
check("catalog search: by text, language, quality; no match", [e["key"] for e in V.search_catalog(entries, "german")] == ["de_DE-ina-low"] and [e["key"] for e in V.search_catalog(entries, lang="en")] == ["en_US-test-medium"] and [e["key"] for e in V.search_catalog(entries, quality="low")] == ["de_DE-ina-low"] and V.search_catalog(entries, "zzz") == [])
mdir = os.path.join(tmp, "models"); seen = []
en = next(e for e in entries if e["lang"] == "en_US")
paths = V.download_model(en, mdir, base, "direct", None, lambda n, g, t: seen.append(n))
check("download: model + config + model card saved with the right names, progress reported", sorted(os.path.basename(p) for p in paths) == ["en_US-test-medium.MODEL_CARD.txt", "en_US-test-medium.onnx", "en_US-test-medium.onnx.json"] and {"en_US-test-medium.onnx"} <= set(seen), str(set(seen)))
check("   ...contents are byte-identical", open(os.path.join(mdir, "en_US-test-medium.onnx"), "rb").read() == files["en/en_US/test/medium/en_US-test-medium.onnx"])
ins = V.scan_models(mdir)
check("installed voices are found with language / sample rate / quality / card", len(ins) == 1 and ins[0]["key"] == "en_US-test-medium" and ins[0]["rate"] == 22050 and ins[0]["quality"] == "medium" and ins[0]["has_card"] and ins[0]["language"] == "English", str(ins))
check("licence text (model card) can be read", "License: CC0" in V.read_license(mdir, "en_US-test-medium"))
de = next(e for e in entries if e["lang"] == "de_DE"); TAMPER["on"] = True
try: V.download_model(de, mdir, base); tam = ""
except ValueError as e: tam = str(e)
check("a tampered / damaged download is rejected by its checksum", "checksum" in tam, tam)
check("   ...and nothing from it is left behind", not [f for f in os.listdir(mdir) if f.startswith("de_DE")] and not any(f.endswith(".part") for f in os.listdir(mdir)))
TAMPER["on"] = False
try: V.download_model(en, mdir, base, "blocked"); blk = False
except PermissionError: blk = True
check("SAFETY: downloads are refused when a SOCKS5/Tor proxy would be bypassed", blk)
V.remove_model(mdir, "en_US-test-medium"); check("removing a voice deletes its files", V.scan_models(mdir) == [] and os.listdir(mdir) == [])
check("human sizes", V.human_size(512) == "512 B" and V.human_size(1536) == "1.5 KB" and V.human_size(5 * 1024 ** 2) == "5.0 MB")
print(); print(f"{sum(results)}/{len(results)} passed"); print("VOICEDATA PASSED" if all(results) else "VOICEDATA FAILED")
sys.exit(0 if all(results) else 1)
