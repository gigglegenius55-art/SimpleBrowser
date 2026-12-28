"""Reproducible, real benchmark suite for Simple Browser (no fake numbers).

Measures:
  1. VoiceDSP real-time audio throughput & estimated single-core CPU % (Node.js, 48 kHz, block=128)
  2. Ad-filter engine parse/index time, match latency, and tracemalloc memory footprint (122k rules)
  3. CameraJS script payload size (raw & gzip) and zero-overhead pass-through check
  4. Theme palette generation & validation speed

Run:  python3 benchmark.py
"""
import gzip
import json
import os
import shutil
import subprocess
import sys
import time
import tracemalloc

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import adfilter
import camerajs
import litecrawl
import themedata
import voicejs


def bench_voicedsp():
    if not shutil.which("node"):
        return {"skipped": "node not installed"}
    js = r"""
const fs = require('fs');
const src = fs.readFileSync(0, 'utf8');
const VoiceDSP = new Function(src + '; return VoiceDSP;')();
const sr = 48000, secs = 30, N = sr * secs, block = 128;
const inp = new Float32Array(N);
for (let i = 0; i < N; i++) inp[i] = 0.5 * Math.sin(2 * Math.PI * 220 * i / sr);
const out = new Float32Array(N);

function runCase(label, params) {
  const d = new VoiceDSP(sr);
  d.setParams(params);
  for (let i = 0; i < 4096; i += block) d.process(inp.subarray(i, i + block), out.subarray(i, i + block));
  const t0 = process.hrtime.bigint();
  for (let i = 0; i < N; i += block) d.process(inp.subarray(i, i + block), out.subarray(i, i + block));
  const ms = Number(process.hrtime.bigint() - t0) / 1e6;
  return {
    label,
    audio_seconds: secs,
    sample_rate_hz: sr,
    block_size: block,
    elapsed_ms: +ms.toFixed(2),
    samples_per_sec: Math.round(N / (ms / 1000)),
    realtime_factor: +((secs * 1000) / ms).toFixed(1),
    est_single_core_cpu_pct: +((ms / (secs * 1000)) * 100).toFixed(3),
  };
}
console.log(JSON.stringify([
  runCase('bypass_neutral', { pitch: 0, bright: 0, robot: 0, echo: 0, clarity: false, gain: 1 }),
  runCase('pitch_only',     { pitch: 5, bright: 0, robot: 0, echo: 0, clarity: false, gain: 1 }),
  runCase('full_effects',   { pitch: 5, bright: 0.3, robot: 0.3, echo: 0.3, clarity: true, gain: 1 }),
]));
"""
    p = subprocess.run(["node", "-e", js], input=voicejs.DSP_SRC, capture_output=True, text=True, check=True)
    return json.loads(p.stdout)


def bench_adfilter():
    lines = []
    for i in range(100_000):
        lines.append(f"||ad{i}.tracker{i % 50}.example^")
    for i in range(2_000):
        lines.append(f"@@||safe{i}.example^")
    for i in range(20_000):
        lines.append(f"example{i % 100}.com##.ad-box-{i}")
    raw = "\n".join(lines)

    tracemalloc.start()
    t0 = time.perf_counter()
    eng = adfilter.build([raw])
    parse_ms = (time.perf_counter() - t0) * 1000
    _cur, peak = tracemalloc.get_traced_memory()
    tracemalloc.stop()

    urls = [f"https://ad{i}.tracker{i % 50}.example/pixel.js" for i in range(1000)] + \
           [f"https://clean{i}.wikipedia.org/wiki/Page_{i}" for i in range(2000)]
    t1 = time.perf_counter()
    blocked = sum(1 for u in urls if eng.check(u, "news.example.org", "script", True)[0] == "block")
    match_ms = (time.perf_counter() - t1) * 1000

    return {
        "rules_total": len(lines),
        "parse_index_ms": round(parse_ms, 1),
        "peak_memory_mb": round(peak / (1024 * 1024), 2),
        "test_requests": len(urls),
        "blocked_count": blocked,
        "avg_match_ms": round(match_ms / len(urls), 5),
        "requests_per_sec": round(len(urls) / (match_ms / 1000)),
    }


def bench_camerajs():
    script = camerajs.build_camera_script({"mode": "live"}, nonce="bench")
    raw_bytes = script.encode("utf-8")
    gz_bytes = gzip.compress(raw_bytes, compresslevel=9)
    return {
        "script_bytes": len(raw_bytes),
        "gzip_bytes": len(gz_bytes),
        "live_passthrough_canvas_needed": camerajs.has_visual_effects({"mode": "live"}),
    }


def bench_themes():
    t0 = time.perf_counter()
    valid = all(themedata.valid_colour(v) for t in themedata.BUILTIN.values() for v in t["colors"].values())
    ms = (time.perf_counter() - t0) * 1000
    return {
        "builtin_palettes": len(themedata.BUILTIN),
        "extra_theme_folders": len([k for k in themedata.BUILTIN if k not in ("system", "light", "dark")]),
        "all_colors_valid": valid,
        "validate_ms": round(ms, 3),
    }


def main():
    report = {
        "voicedsp": bench_voicedsp(),
        "adfilter": bench_adfilter(),
        "camerajs": bench_camerajs(),
        "themes": bench_themes(),
        "litecrawl_933": litecrawl.run_local_bench(page_count=933, workers=16),
    }
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
