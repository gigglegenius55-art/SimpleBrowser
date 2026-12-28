"""Voice features for Simple Browser - everything that needs no Qt (so it is testable anywhere).

  presets / profiles   the voice-changer presets and per-website profiles (-> the JSON the page script reads)
  text-to-speech       Windows' built-in speech (System.Speech, offline) driven through PowerShell, long-text chunking,
                       joining WAV files, simple effects, MP3 export (needs ffmpeg), optional Piper neural voices
  voice models         a Piper voice catalog: search, checksum-verified download, licence / model card
  permissions          what happens when a website asks for the microphone / camera
  compat report        'will this site work with my voice setup?'
"""
import array
import hashlib
import json
import math
import os
import re
import shutil
import subprocess
import sys
import tempfile
import wave
from urllib.parse import quote
from xml.sax.saxutils import escape

import anondata
import trackdata

# =================================================================== voice-changer presets
# key, label, group, params (pitch in semitones, bright -1..1, robot 0..1, echo 0..1, clarity, gain)
PRESETS = [
    ("natural", "Natural (your own voice, no change)", "Natural", dict(pitch=0)),
    ("male", "Male (slightly deeper)", "Male voices", dict(pitch=-2, bright=-0.15, clarity=True)),
    ("deep_male", "Deep male", "Male voices", dict(pitch=-4, bright=-0.3, clarity=True)),
    ("very_deep", "Very deep", "Male voices", dict(pitch=-7, bright=-0.5)),
    ("f2m", "Female to male", "Male voices", dict(pitch=-4.5, bright=-0.25, clarity=True)),
    ("female", "Female (soft)", "Female voices", dict(pitch=3, bright=0.2, clarity=True)),
    ("m2f", "Male to female", "Female voices", dict(pitch=4.5, bright=0.35, clarity=True)),
    ("bright_female", "Bright female", "Female voices", dict(pitch=6, bright=0.45, clarity=True)),
    ("anime", "Anime-style (bright)", "Anime-inspired", dict(pitch=5.5, bright=0.5)),
    ("anime_young", "Anime-style (youthful)", "Anime-inspired", dict(pitch=7, bright=0.6, clarity=True)),
    ("hero", "Hero (low and clear)", "Character-style", dict(pitch=-3, bright=0.1, clarity=True)),
    ("villain", "Villain (low with echo)", "Character-style", dict(pitch=-6, bright=-0.4, echo=0.35)),
    ("giant", "Giant", "Character-style", dict(pitch=-9, bright=-0.5, echo=0.2)),
    ("goblin", "Goblin", "Character-style", dict(pitch=3, bright=0.2, robot=0.25)),
    ("robot", "Robot", "Robot", dict(pitch=0, robot=0.8)),
    ("android", "Android", "Robot", dict(pitch=1, robot=0.5, echo=0.15)),
    ("metal_robot", "Metal robot", "Robot", dict(pitch=-2, robot=1.0)),
    ("chipmunk", "Chipmunk", "Cartoon", dict(pitch=9, bright=0.5)),
    ("cartoon", "Cartoon", "Cartoon", dict(pitch=7, bright=0.35)),
    ("squeaky", "Squeaky", "Cartoon", dict(pitch=11, bright=0.4)),
    ("radio", "Broadcast radio", "Studio", dict(pitch=-1, bright=0.25, clarity=True, gain=1.15)),
    ("podcast", "Warm podcast", "Studio", dict(pitch=-1.5, bright=-0.2, clarity=True, gain=1.1)),
    ("studio", "Studio clear", "Studio", dict(pitch=0, bright=0.15, clarity=True, gain=1.05)),
    ("walkie", "Walkie-talkie", "Comms", dict(pitch=1, bright=0.65, robot=0.2, clarity=True)),
    ("space", "Space comms", "Comms", dict(pitch=0, bright=0.35, robot=0.35, echo=0.3, clarity=True)),
    ("monster", "Monster", "Character-style", dict(pitch=-10, bright=-0.6, robot=0.15, echo=0.25)),
    ("elf", "Elf", "Character-style", dict(pitch=6.5, bright=0.4, clarity=True)),
    ("ghost", "Ghost", "Character-style", dict(pitch=-3, bright=-0.45, echo=0.75)),
    ("whisper", "Soft whisper", "Studio", dict(pitch=1, bright=0.5, clarity=True, gain=0.85)),
    ("bass", "Bass boost", "Studio", dict(pitch=-2.5, bright=-0.55, clarity=True, gain=1.15)),
]
PRESET_BY_KEY = {k: (label, group, params) for k, label, group, params in PRESETS}
PARAM_DEFAULTS = dict(pitch=0, bright=0, robot=0, echo=0, clarity=False, gain=1.0)
PARAM_RANGES = dict(pitch=(-24, 24), bright=(-1, 1), robot=(0, 1), echo=(0, 1), gain=(0, 3))


def clean_params(d):
    out = dict(PARAM_DEFAULTS)
    for k, (lo, hi) in PARAM_RANGES.items():
        try:
            v = float((d or {}).get(k, out[k]))
        except (TypeError, ValueError):
            v = out[k]
        out[k] = max(lo, min(hi, v)) if math.isfinite(v) else out[k]
    out["clarity"] = bool((d or {}).get("clarity", False))
    return out


def params_for(profile):
    """A profile is {'on', 'preset', 'custom': {...overrides...}, 'device'} -> the parameters the audio engine uses."""
    base = dict(PRESET_BY_KEY.get((profile or {}).get("preset"), PRESET_BY_KEY["natural"])[2])
    base.update((profile or {}).get("custom") or {})
    return clean_params(base)


def js_profile(profile):
    p = profile or {}
    return {"on": bool(p.get("on")), "params": params_for(p), "device": str(p.get("device") or "")[:80],
            "preset": p.get("preset") if p.get("preset") in PRESET_BY_KEY else "natural"}


def js_config(nonce, mic, cam, muted, default_profile, sites):
    """The settings object embedded in the page script."""
    return {"nonce": nonce, "mic": bool(mic), "cam": bool(cam), "muted": bool(muted),
            "default": js_profile(default_profile),
            "sites": {anondata.site_key(h): js_profile(p) for h, p in (sites or {}).items() if isinstance(p, dict)}}


def find_site(host, sites):
    """The profile for a host (exact, then parent domains), or None."""
    parts = anondata.site_key(host).split(".")
    for i in range(max(len(parts) - 1, 1)):
        p = sites.get(".".join(parts[i:]))
        if isinstance(p, dict):
            return p
    return None


# ========================================================================= permissions
def decide_media(perms, host, kind, mic_allowed, cam_allowed):
    """kind 'mic' | 'cam'. -> 'deny' (global switch off) | 'allow' / 'deny' (remembered for this site) | 'ask'."""
    if (kind == "mic" and not mic_allowed) or (kind == "cam" and not cam_allowed):
        return "deny"
    r = (perms or {}).get(anondata.site_key(host), {}).get(kind)
    return r if r in ("allow", "deny") else "ask"


def remember(perms, host, kind, decision):
    perms = {h: dict(v) for h, v in (perms or {}).items()}
    perms.setdefault(anondata.site_key(host), {})[kind] = decision
    return perms


def forget(perms, host, kind=None):
    perms = {h: dict(v) for h, v in (perms or {}).items()}
    h = anondata.site_key(host)
    if h in perms:
        if kind:
            perms[h].pop(kind, None)
        if not kind or not perms[h]:
            perms.pop(h, None)
    return perms


def compat_report(f):
    """f: facts about a tab -> list of (level, text); level 'ok' | 'warn' | 'bad' | 'info'."""
    out = []
    if not f.get("web"):
        return [("info", "Open a web page in another tab, then check again.")]
    if not f.get("secure"):
        out.append(("bad", "This page is not secure (http). Browsers only offer the microphone to https pages and localhost."))
    if not f.get("mic_global"):
        out.append(("bad", "The microphone is switched OFF for the whole browser (Voice > Microphone and camera)."))
    d = f.get("perm")
    out.append(("ok" if d == "allow" else "bad" if d == "deny" else "info",
                {"allow": "You allowed the microphone for this site.", "deny": "You blocked the microphone for this site.",
                 "ask": "The site will ask you when it first wants the microphone."}.get(d, "")))
    if f.get("changer"):
        out.append(("ok", f"Voice changer is ON for this site (preset: {f.get('preset_label', '?')}). Leave and rejoin a call after "
                          "changing it - calls take the microphone once, when they start."))
    else:
        out.append(("info", "Voice changer is OFF for this site: the real microphone is used (mute still works)."))
    if f.get("gum"):
        out.append(("ok", f"This page has asked for the microphone {f['gum']} time(s)"
                          + (f", and the voice chain is running ({f.get('kind', '?')})." if f.get("calls") else ".")))
    else:
        out.append(("info", "This page has not used the microphone yet. If you are about to join a call, do it now and check again."))
    if f.get("device"):
        out.append(("info", f"Microphone routing: this site is told to use the device matching '{f['device']}'."))
    if f.get("audible"):
        out.append(("info", "The tab is playing sound right now."))
    out.append(("info", "Browser-based calls (Discord, Google Meet, Teams on the web) take the microphone from this browser, so the changed "
                        "voice reaches them. Desktop apps cannot see it - see the Help tab for a virtual cable."))
    return out


# ============================================================ Windows text-to-speech (System.Speech via PowerShell)
PS_LIST_VOICES = r"""
[Console]::OutputEncoding = [Text.Encoding]::UTF8
Add-Type -AssemblyName System.Speech
$s = New-Object System.Speech.Synthesis.SpeechSynthesizer
$out = @()
foreach ($v in $s.GetInstalledVoices()) {
  if ($v.Enabled) {
    $i = $v.VoiceInfo
    $out += [pscustomobject]@{ name = $i.Name; gender = $i.Gender.ToString(); age = $i.Age.ToString(); culture = $i.Culture.Name; language = $i.Culture.DisplayName; description = $i.Description }
  }
}
$s.Dispose()
ConvertTo-Json -InputObject @($out) -Compress
"""


def ps_quote(s):
    return "'" + str(s).replace("'", "''") + "'"


def parse_voices(text):
    """JSON from PS_LIST_VOICES -> [{'name','gender','age','culture','language','description'}], tolerant of junk."""
    try:
        data = json.loads((text or "").strip().lstrip("\ufeff") or "[]")
    except ValueError:
        return []
    if isinstance(data, dict):
        data = [data]
    out = []
    for v in data if isinstance(data, list) else []:
        if isinstance(v, dict) and v.get("name"):
            g = str(v.get("gender", "")).lower()
            out.append({"name": str(v["name"]), "gender": g if g in ("male", "female") else "neutral",
                        "age": str(v.get("age", "")), "culture": str(v.get("culture", "")),
                        "language": str(v.get("language", "")) or str(v.get("culture", "")),
                        "description": str(v.get("description", ""))})
    return out


def rate_for_speed(speed):
    """Speed 0.5x .. 2x -> System.Speech Rate -10 .. +10."""
    speed = max(0.5, min(2.0, float(speed)))
    return int(round(max(-10, min(10, (speed - 1) * 20 if speed < 1 else (speed - 1) * 10))))


def ssml_for(text, lang, pitch_semitones):
    pct = int(round((2 ** (float(pitch_semitones) / 12) - 1) * 100))
    return ('<?xml version="1.0" encoding="UTF-8"?>'
            f'<speak version="1.0" xmlns="http://www.w3.org/2001/10/synthesis" xml:lang="{escape(lang or "en-US")}">'
            f'<prosody pitch="{pct:+d}%">{escape(text)}</prosody></speak>')


def build_speak_script(wav, textfile, voice, rate, volume, ssmlfile=None):
    """A PowerShell script that writes one WAV. If the pitch (SSML) path fails it falls back to plain speech."""
    sel = f"try {{ $s.SelectVoice({ps_quote(voice)}) }} catch {{ }}" if voice else ""
    ssml = (f"try {{ $x = [IO.File]::ReadAllText({ps_quote(ssmlfile)}, [Text.Encoding]::UTF8); $s.SpeakSsml($x); $done = $true }} "
            "catch { }") if ssmlfile else ""
    return (f"$ErrorActionPreference = 'Stop'\nAdd-Type -AssemblyName System.Speech\n"
            f"$s = New-Object System.Speech.Synthesis.SpeechSynthesizer\n$s.Rate = {int(rate)}\n$s.Volume = {int(volume)}\n{sel}\n"
            f"$s.SetOutputToWaveFile({ps_quote(wav)})\n"
            f"$text = [IO.File]::ReadAllText({ps_quote(textfile)}, [Text.Encoding]::UTF8)\n$done = $false\n{ssml}\n"
            "if (-not $done) { $s.Speak($text) }\n$s.Dispose()\n")


def powershell_exe():
    return shutil.which("powershell") or shutil.which("pwsh") or "powershell"


def no_window():
    return getattr(subprocess, "CREATE_NO_WINDOW", 0)


def sapi_synthesize(text, wav, voice="", lang="en-US", speed=1.0, pitch=0.0, volume=100, timeout=120):
    """Write one WAV with the Windows voice. Returns (path, note) - note says when pitch had to be skipped."""
    work = tempfile.mkdtemp(prefix="sb_tts_")
    try:
        tf = os.path.join(work, "t.txt")
        with open(tf, "w", encoding="utf-8") as f:
            f.write(text)
        sf = None
        if abs(float(pitch)) > 0.05:
            sf = os.path.join(work, "s.xml")
            with open(sf, "w", encoding="utf-8") as f:
                f.write(ssml_for(text, lang, pitch))
        ps = os.path.join(work, "run.ps1")
        with open(ps, "w", encoding="utf-8-sig") as f:
            f.write(build_speak_script(wav, tf, voice, rate_for_speed(speed), max(0, min(100, int(volume))), sf))
        r = subprocess.run([powershell_exe(), "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-File", ps],
                           capture_output=True, text=True, timeout=timeout, creationflags=no_window())
        if r.returncode != 0 or not os.path.exists(wav) or os.path.getsize(wav) < 100:
            raise RuntimeError((r.stderr or r.stdout or "the speech engine produced no audio").strip()[:300])
        return wav, ""
    finally:
        shutil.rmtree(work, ignore_errors=True)


def list_sapi_voices(timeout=30):
    work = tempfile.mkdtemp(prefix="sb_tts_")
    try:
        ps = os.path.join(work, "list.ps1")
        with open(ps, "w", encoding="utf-8-sig") as f:
            f.write(PS_LIST_VOICES)
        r = subprocess.run([powershell_exe(), "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-File", ps],
                           capture_output=True, timeout=timeout, creationflags=no_window())
        return parse_voices(r.stdout.decode("utf-8", errors="replace"))
    finally:
        shutil.rmtree(work, ignore_errors=True)


# ---------------------------------------------------------------------------- long text
def chunk_text(text, max_chars=380):
    """Split long text at sentence ends (then commas, then spaces) so that no piece is longer than max_chars."""
    text = re.sub(r"[ \t]+", " ", (text or "").replace("\r", "")).strip()
    if not text:
        return []
    pieces = []
    for para in re.split(r"\n\s*\n|\n", text):
        para = para.strip()
        if not para:
            continue
        pieces += re.findall(r"[^.!?。！？]+[.!?。！？]+[\"')\]]*|[^.!?。！？]+$", para) or [para]
    out, cur = [], ""
    for s in (p.strip() for p in pieces):
        if not s:
            continue
        while len(s) > max_chars:                                   # one enormous sentence: cut at a comma / space
            cut = max(s.rfind(",", 0, max_chars), s.rfind(";", 0, max_chars), s.rfind(" ", 0, max_chars))
            cut = cut + 1 if cut > max_chars // 3 else max_chars
            if cur:
                out.append(cur)
                cur = ""
            out.append(s[:cut].strip())
            s = s[cut:].strip()
        if cur and len(cur) + 1 + len(s) > max_chars:
            out.append(cur)
            cur = s
        else:
            cur = (cur + " " + s).strip()
    if cur:
        out.append(cur)
    return [c for c in out if c]


# ------------------------------------------------------------------------------ WAV files
def read_wav(path):
    with wave.open(path, "rb") as w:
        if w.getsampwidth() != 2:
            raise ValueError("only 16-bit WAV files are supported")
        nch, rate = w.getnchannels(), w.getframerate()
        a = array.array("h")
        a.frombytes(w.readframes(w.getnframes()))
    if sys.byteorder == "big":
        a.byteswap()
    return nch, rate, a


def write_wav(path, nch, rate, samples):
    a = array.array("h", samples)
    if sys.byteorder == "big":
        a.byteswap()
    with wave.open(path, "wb") as w:
        w.setnchannels(nch)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(a.tobytes())


def concat_wavs(paths, out, gap_ms=120):
    """Join WAV files (same format) with a short pause between them."""
    fmt, joined = None, array.array("h")
    for p in paths:
        nch, rate, a = read_wav(p)
        if fmt is None:
            fmt = (nch, rate)
        elif fmt != (nch, rate):
            raise ValueError("the pieces have different audio formats")
        if joined:
            joined.extend([0] * (int(rate * gap_ms / 1000) * nch))
        joined.extend(a)
    if fmt is None:
        raise ValueError("nothing to join")
    write_wav(out, fmt[0], fmt[1], joined)
    return out


def wav_seconds(path):
    with wave.open(path, "rb") as w:
        return w.getnframes() / float(w.getframerate() or 1)


def apply_effects(samples, rate, nch=1, robot=0.0, echo=0.0, gain=1.0, clarity=False):
    """Simple effects for generated speech (the live voice changer has its own, richer engine in JavaScript)."""
    out = array.array("h", samples)
    if not (robot > 0 or echo > 0 or clarity or abs(gain - 1.0) > 1e-3):
        return out
    n = len(out) // nch
    for c in range(nch):
        eN = max(1, int(rate * 0.18))
        ebuf = [0.0] * eN
        ep, phase, env, gate = 0, 0.0, 0.0, 1.0
        rinc = 2 * math.pi * 55 / rate
        for i in range(n):
            idx = i * nch + c
            y = out[idx] / 32768.0
            if robot > 0:
                y = y * (1 - robot) + y * math.sin(phase) * robot
                phase += rinc
                if phase > 6.283185307:
                    phase -= 6.283185307
                if robot > 0.3:
                    q = 2 ** (7 - 3 * robot)
                    y = round(y * q) / q
            if echo > 0:
                e = ebuf[ep]
                ebuf[ep] = y + e * 0.35
                ep = (ep + 1) % eN
                y = y + e * echo * 0.7
            if clarity:
                a = abs(y)
                env += (a - env) * (0.02 if a > env else 0.0008)
                gate += ((1.0 if env > 0.01 else 0.3) - gate) * 0.002
                y = math.tanh(1.5 * y * gate) / math.tanh(1.5)
            y *= gain
            out[idx] = int(max(-1.0, min(1.0, y)) * 32767)
    return out


def effect_wav(src, dst, **kw):
    nch, rate, a = read_wav(src)
    write_wav(dst, nch, rate, apply_effects(a, rate, nch, **kw))
    return dst


# -------------------------------------------------------------------------------- MP3
def find_ffmpeg(extra_dirs=()):
    for d in extra_dirs:
        for n in ("ffmpeg.exe", "ffmpeg"):
            p = os.path.join(d, n)
            if os.path.isfile(p):
                return p
    return shutil.which("ffmpeg")


def mp3_command(ffmpeg, wav, mp3, bitrate="128k"):
    return [ffmpeg, "-y", "-loglevel", "error", "-i", wav, "-codec:a", "libmp3lame", "-b:a", bitrate, mp3]


def export_mp3(ffmpeg, wav, mp3):
    if not ffmpeg:
        raise RuntimeError("MP3 export needs ffmpeg (not found). WAV export always works.")
    r = subprocess.run(mp3_command(ffmpeg, wav, mp3), capture_output=True, text=True, timeout=120, creationflags=no_window())
    if r.returncode != 0 or not os.path.exists(mp3):
        raise RuntimeError((r.stderr or "ffmpeg failed").strip()[:300])
    return mp3


# ============================================================================ Piper neural voices (optional)
def find_piper(folders=()):
    for d in folders:
        for sub in ("", "piper"):
            for n in ("piper.exe", "piper"):
                p = os.path.join(d, sub, n)
                if os.path.isfile(p):
                    return p
    return shutil.which("piper")


def scan_models(folder):
    """Installed Piper voices: every <name>.onnx that has its <name>.onnx.json next to it."""
    out = []
    try:
        names = sorted(os.listdir(folder))
    except OSError:
        return out
    for n in names:
        if n.endswith(".onnx") and os.path.exists(os.path.join(folder, n + ".json")):
            key = n[:-5]
            try:
                with open(os.path.join(folder, n + ".json"), encoding="utf-8") as f:
                    cfg = json.load(f)
            except (OSError, ValueError):
                cfg = {}
            lang = (cfg.get("language") or {}) if isinstance(cfg.get("language"), dict) else {}
            tail = key.rsplit("-", 1)[-1]
            out.append({"key": key, "path": os.path.join(folder, n), "lang": lang.get("code", key.split("-")[0]),
                        "language": lang.get("name_english", ""), "speakers": int(cfg.get("num_speakers", 1) or 1),
                        "rate": int((cfg.get("audio") or {}).get("sample_rate", 22050)),
                        "quality": tail if tail in ("x_low", "low", "medium", "high") else "",
                        "has_card": os.path.exists(os.path.join(folder, key + ".MODEL_CARD.txt"))})
    return out


def piper_command(exe, model, out_wav, speed=1.0, speaker=None):
    cmd = [exe, "--model", model, "--output_file", out_wav, "--length_scale", f"{1.0 / max(0.5, min(2.0, speed)):.3f}"]
    if speaker is not None:
        cmd += ["--speaker", str(int(speaker))]
    return cmd


def run_piper(exe, model, text, out_wav, speed=1.0, speaker=None, timeout=180):
    r = subprocess.run(piper_command(exe, model, out_wav, speed, speaker), input=text.encode("utf-8"), capture_output=True,
                       timeout=timeout, creationflags=no_window())
    if r.returncode != 0 or not os.path.exists(out_wav) or os.path.getsize(out_wav) < 100:
        raise RuntimeError((r.stderr or b"").decode("utf-8", "replace").strip()[-300:] or "piper produced no audio")
    return out_wav


# ----------------------------------------------------------------------------- the catalog
CATALOG_URL = "https://huggingface.co/rhasspy/piper-voices/resolve/main/voices.json"
FILES_BASE = "https://huggingface.co/rhasspy/piper-voices/resolve/main"
PIPER_RELEASES = "https://github.com/rhasspy/piper/releases"
MAX_MODEL_BYTES = 600 * 1024 * 1024


def parse_catalog(text):
    """voices.json (Piper's published index) -> list of entries. Anything malformed is skipped."""
    try:
        data = json.loads(text)
    except ValueError:
        return []
    out = []
    for key, v in (data.items() if isinstance(data, dict) else []):
        if not isinstance(v, dict) or not isinstance(v.get("files"), dict):
            continue
        files = v["files"]
        onnx = next((p for p in files if p.endswith(".onnx")), None)
        cfg = next((p for p in files if p.endswith(".onnx.json")), None)
        card = next((p for p in files if p.rsplit("/", 1)[-1] == "MODEL_CARD"), None)
        if not onnx or not cfg:
            continue
        lang = v.get("language") if isinstance(v.get("language"), dict) else {}
        out.append({"key": str(key), "name": str(v.get("name", key)), "lang": str(lang.get("code", "")),
                    "family": str(lang.get("family", "")), "language": str(lang.get("name_english", "")),
                    "country": str(lang.get("country_english", "")), "quality": str(v.get("quality", "")),
                    "speakers": int(v.get("num_speakers", 1) or 1), "onnx": onnx, "config": cfg, "card": card,
                    "size": int((files[onnx] or {}).get("size_bytes", 0)),
                    "md5": {p: (files[p] or {}).get("md5_digest", "") for p in (onnx, cfg, card) if p}})
    return sorted(out, key=lambda e: (e["language"], e["country"], e["name"], e["quality"]))


def search_catalog(entries, query="", lang="", quality=""):
    q = (query or "").lower().split()
    res = []
    for e in entries:
        hay = " ".join((e["key"], e["name"], e["language"], e["country"], e["lang"])).lower()
        if all(w in hay for w in q) and (not lang or e["lang"].lower().startswith(lang.lower()) or e["family"] == lang) \
                and (not quality or e["quality"] == quality):
            res.append(e)
    return res


def human_size(n):
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024 or unit == "GB":
            return f"{n:.0f} {unit}" if unit == "B" else f"{n:.1f} {unit}"
        n /= 1024.0


def _download(url, dest, mode, proxy_url, expect_md5, progress, max_bytes=MAX_MODEL_BYTES, timeout=60):
    opener = trackdata.make_opener(mode, proxy_url)
    import urllib.request
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"})
    part, md5, got = dest + ".part", hashlib.md5(), 0
    try:
        with opener.open(req, timeout=timeout) as r, open(part, "wb") as f:
            total = int(r.headers.get("Content-Length") or 0)
            while True:
                chunk = r.read(1 << 16)
                if not chunk:
                    break
                got += len(chunk)
                if got > max_bytes:
                    raise ValueError("file is too big")
                md5.update(chunk)
                f.write(chunk)
                if progress:
                    progress(got, total)
        if expect_md5 and md5.hexdigest().lower() != expect_md5.lower():
            raise ValueError("checksum mismatch - the download was damaged or tampered with")
        os.replace(part, dest)
    finally:
        if os.path.exists(part):
            os.remove(part)


def download_model(entry, dest_dir, base_url=FILES_BASE, mode="direct", proxy_url=None, progress=None):
    """Download a voice (model + config + model card), verifying checksums. Nothing is kept if anything fails."""
    os.makedirs(dest_dir, exist_ok=True)
    key = entry["key"]
    jobs = [(entry["onnx"], key + ".onnx"), (entry["config"], key + ".onnx.json")]
    if entry.get("card"):
        jobs.append((entry["card"], key + ".MODEL_CARD.txt"))
    done = []
    try:
        for path, name in jobs:
            dest = os.path.join(dest_dir, name)
            _download(base_url.rstrip("/") + "/" + quote(path), dest, mode, proxy_url, entry["md5"].get(path, ""),
                      (lambda g, t, n=name: progress(n, g, t)) if progress else None)
            done.append(dest)
    except Exception:
        for d in done:
            try:
                os.remove(d)
            except OSError:
                pass
        raise
    return [os.path.join(dest_dir, n) for _p, n in jobs]


def read_license(folder, key):
    """The voice's model card (this is where its licence and training data are described)."""
    try:
        with open(os.path.join(folder, key + ".MODEL_CARD.txt"), encoding="utf-8", errors="replace") as f:
            return f.read(6000)
    except OSError:
        return ""


def remove_model(folder, key):
    for suffix in (".onnx", ".onnx.json", ".MODEL_CARD.txt"):
        try:
            os.remove(os.path.join(folder, key + suffix))
        except OSError:
            pass
