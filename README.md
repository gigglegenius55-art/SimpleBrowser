# Simple Browser

> A fast, privacy-first Windows desktop browser built on **PyQt6 + QtWebEngine** with a **zero-install real-time voice changer**, **virtual camera & media-upload studio**, **built-in ad/tracker shields**, **anonymous sessions**, **thermal cooling manager**, and **41 themes**.

[![Python 3.11+](https://img.shields.io/badge/python-3.11%2B-3776AB?logo=python&logoColor=white)](https://www.python.org/)
[![PyQt6](https://img.shields.io/badge/UI-PyQt6%20%2B%20QtWebEngine-41CD52?logo=qt&logoColor=white)](https://www.riverbankcomputing.com/)
[![Zero-Install DSP](https://img.shields.io/badge/Voice%20%26%20Camera-Zero--Install%20In--Browser-0ea5e9)](#real-time-voice-changer--camera-studio)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)

---

## Highlights

- **Real-Time Voice Changer (Zero Windows Software / Zero Drivers)**
  - Runs directly inside the page's Web Audio `AudioWorklet` pipeline (`voicejs.py`) — Discord, Google Meet, Microsoft Teams, and Zoom Web hear the processed voice natively.
  - **30 curated presets** across Natural, Male, Female, Anime-inspired, Character, Robot, Cartoon, Studio, and Comms (`voicedata.py`).
  - Ultra-low-CPU DSP with a **1024-entry Hann window LUT**, **quadrature ring-mod oscillator**, **fast rational soft-limiter**, **branch-wrapped echo delay**, and **zero-cost neutral bypass**.
  - Per-site profiles, instant mute (`Ctrl+Alt+M`), microphone routing, and offline TTS injection (`System.Speech` / optional Piper neural voices).
- **Real-Time Camera Studio & File Upload (Zero Virtual-Cam Drivers)**
  - New `camerajs.py` engine supports three live modes:
    1. **Live Camera (`live`)** — native webcam **zero-overhead pass-through** (no canvas, no timer, no GPU copy when effects are off).
    2. **Media Upload (`file`)** — upload any **image** (PNG/JPG/WebP/GIF) or **looping video** (MP4/WebM/MOV) and stream it as a live `canvas.captureStream(fps)` track.
    3. **Privacy Card (`card`)** — instant customizable "Camera Paused" slate without dropping the call.
  - Lightweight optional effects: Mirror, Grayscale, Warm, Cool, Cyber, Vintage, Brightness, and Contrast.
  - Adaptive eco FPS capping (`24 fps` default, drops to `15 fps` in power-saver/cooling mode) and full resource cleanup on `track.stop()`.
  - Built-in **Voice & Camera Studio** test page (`voicetest.sb.invalid`) for instant mic, monitor, webcam, and file-upload preview.
- **Deep CPU, RAM & Power Optimization**
  - V8 JavaScript heap capped per tab (`--js-flags=--max-old-space-size=256`).
  - Renderer process cap (`--renderer-process-limit=3`) + `512×512` GPU tiles + `--enable-gpu-memory-buffer-video-frames`.
  - `BackForwardCache`, `PaintHolding`, `ScrollUnification`, `CompositeAfterPaint`, and HTTP/3 (when not proxied).
  - Weak-referenced background tab sleep/discard timers (`weakref`) so closed tabs are freed immediately instead of pinned in RAM for 30 minutes.
  - Automatic thermal cooling manager (`cooldata.py` / `cool.py`) that throttles idle tabs, pauses TTS, and switches Windows cooling policy when hot (never fakes fan control).
- **Privacy, Shields & Fast Downloads**
  - Built-in ad/tracker filtering (`adfilter.py`, `adhosts.py`, `contentfilter.py`) with EasyList / uBlock Origin / AdGuard syntax, cosmetic hiding, and redirect stripping.
  - Anonymous mode (`anondata.py`, `anonmode.py`), isolated incognito sessions (`sessions.py`), location privacy (`locationprivacy/`), timezone spoofing (`tzspoof.py`), and SOCKS5/Tor proxy gateway (`gateway.py`, `netproxy.py`).
  - **Fresh Start mode (ON by default, toggleable in Privacy menu)**: closing the browser wipes history, bookmarks/favorites, closed tabs, session, cookies, cache, and visited links; reopening always starts on a clean search engine with no saved bookmarks, favorites, or restored tabs.
  - Multi-connection download engine (`fastdl.py`) with adaptive segment scaling and keep-alive reuse.
- **Developer Tools Settings & Extensions Manager (`devtools.py`, `extensions.py`)**
  - Dedicated **Developer** menu (`Ctrl+Shift+I` / `F12` DevTools, `Ctrl+Shift+X` Extensions Manager, `Ctrl+F5` hard reload).
  - **Developer Tools Settings**: enable/disable DevTools, choose default layout (**Tab**, **Separate Window**, **Bottom Dock**, or **Right Dock**), toggle JavaScript, and opt-in **Remote Debugging Port** (`QTWEBENGINE_REMOTE_DEBUGGING`, off by default for security).
  - **Extensions Manager**: install **manifest content-script folders**, **`.zip` / `.sbext` archives** (with Zip-Slip path-traversal protection), **`.user.js` / `.js` userscripts**, and **`.css` user styles** with URL-match guards, enable/disable persistence, live reload, and remove.
  - *Honest note:* binary Chrome Web Store (`.crx`) packages require Chrome's full proprietary extension APIs and are not supported in QtWebEngine.
- **41 Themes & Custom Icon System**
  - Classic system look, **7 art themes** with wallpapers (`themes/`), and **31 palette themes** (`themes_palettes/`) including **12 newly added developer favorites**:
    - *Catppuccin Mocha*, *Catppuccin Latte*, *Tokyo Night*, *Tokyo Night Storm*, *One Dark Pro*, *GitHub Dark*, *Kanagawa Wave*, *Ayu Mirage*, *Everforest Dark*, *Cyberpunk Neon*, *Crimson Noir*, *Monokai Pro*.
  - Drop-in custom `.json`, `.qss`, `.zip`, `.sbtheme`, and custom button icon support.

---

## Real Benchmarks (No Faked Numbers)

Measured on this Linux VM (Python `3.12.16`, Node.js `v22.x`) using [`benchmark.py`](benchmark.py):

### VoiceDSP Throughput — 30 s @ 48 kHz mono (`block=128`)

| Mode | Baseline (ms) | Optimized (ms) | Speedup | Realtime Factor | Est. Single-Core CPU |
| :--- | ---: | ---: | ---: | ---: | ---: |
| `bypass_neutral` | 14.84 ms | **6.07 ms** | **2.44×** | **4,942.5×** | **0.020%** |
| `pitch_only` (+5 st) | 54.89 ms | **25.24 ms** | **2.17×** | **1,188.7×** | **0.084%** |
| `full_effects` (all on) | 112.82 ms | **58.38 ms** | **1.93×** | **513.9×** | **0.195%** |

### Other Subsystems

| Benchmark | Result |
| :--- | :--- |
| `litecrawl.py` (`933` local static HTML pages, 16 workers) | **`2.80 s`** wall (`333.7 pages/s`) · `2.32 s` CPU · **`1.04 MB` peak traced RAM** *(HTTP/1.1 keep-alive, no JS execution)* |
| Ad-filter (`122,000` rules, `3,000` URLs) | `3,046.6 ms` build · `69.87 MB` peak traced RAM · **`0.00224 ms/req`** (`446,801 req/s`) |
| `camerajs.py` injected payload | `7,471 B` raw · **`2,500 B` gzip** · zero canvas overhead in live pass-through |
| Theme palette validation (`34` built-in palettes) | **`0.423 ms`** · 100% valid hex colours |

### Lightweight Headless Crawler (`litecrawl.py`)

For static / light HTML pages that don't need Chromium or JavaScript execution, `litecrawl.py` uses pure Python stdlib with a persistent HTTP/1.1 keep-alive connection pool and streaming HTML parsing:

```bash
python3 litecrawl.py text  https://example.com
python3 litecrawl.py links https://example.com
python3 litecrawl.py crawl https://example.com --max-pages 500 --workers 16
python3 litecrawl.py bench --pages 933 --workers 16
```

> **Honest note:** `litecrawl.py` intentionally skips JavaScript execution, CSS layout, and screenshots to keep RAM near ~1 MB for static HTML crawling. For JS-rendered apps, screenshots, media, calls, voice changing, and virtual camera, use the full `SimpleBrowser` desktop app (`browser.py`).

### Honest Comparison: Simple Browser vs. `blood-browser`

Different tools built for different jobs — comparison based on our measured `benchmark.py` results and `blood-browser`'s published [README](https://github.com/context-dot-dev/blood-browser):

| Category | Simple Browser (`main`) | `blood-browser` (published README) |
| :--- | :--- | :--- |
| **Static HTML crawl (933 pages, no JS)** | **`2.80 s`** wall · **`1.04 MB`** peak traced RAM · `2.32 s` CPU (`litecrawl.py`) | `3.8 s` wall · `29 MB` RAM · **`1.3 s`** CPU *(runs its own JS engine)* |
| **JS-capable headless crawling** | Uses Chromium (`browser.py`, heavier) | **Yes** — built for it, 26 MB single binary |
| **Windows desktop app / GUI** | **Yes** (PyQt6 + QtWebEngine) | **No** (Linux & Apple-silicon macOS; WSL/Docker on Windows) |
| **Audio, video, Discord / Meet / Teams calls** | **Yes** + zero-install voice changer & virtual camera | **No** (*"Audio and video don't play"*) |
| **Ad / tracker shields & privacy mode** | **Built in** (122k-rule engine, `0.00224 ms/req`) | Not its purpose |
| **Themes & customization** | **41 themes** + custom icon system | Headless CLI only |
| **CDP / WebDriver / Playwright / MCP** | Not included | **Built in** |

Reproduce all benchmarks anytime:

```bash
python3 benchmark.py
```

---

## Quick Start

### Download Prebuilt Apps (No Python needed)

Go to the [Latest Release](https://github.com/gigglegenius55-art/SimpleBrowser/releases/latest) and download the archive for your OS *(built automatically via GitHub Actions)*:

- **Windows (x64):** `SimpleBrowser-Windows-x64.zip` — extract the whole folder and double-click `SimpleBrowser.exe`.
- **macOS (Apple Silicon):** `SimpleBrowser-macOS-arm64.tar.gz` — extract and open `SimpleBrowser.app` (on first launch, right-click → Open if Gatekeeper prompts for unsigned apps).
- **Linux (x64):** `SimpleBrowser-Linux-x64.tar.gz` — extract and run `./SimpleBrowser/SimpleBrowser`.

### Run from source

```bash
pip install -r requirements.txt
python browser.py
```

### Build Windows `.exe`

Double-click `build_app.bat` on Windows (Python 3.11+ on `PATH`). It installs dependencies, pre-compiles `.pyc` bytecode, builds `C:\SimpleBrowser_App\SimpleBrowser.exe` via PyInstaller, and creates a Desktop shortcut.

### Run Tests (headless, no GUI needed)

```bash
python3 test_voicejs.py     # 27/27 passed (Node.js Audio DSP + page wrapper)
python3 test_camerajs.py    #  9/9 passed (Node.js virtual camera & upload engine)
python3 test_voicedata.py   # 44/44 passed (30 presets, TTS, Piper, permissions)
python3 test_themedata.py   # 11/11 passed (34 palettes, 31 folders, 88 SVGs)
python3 test_adfilter.py    # 32/32 passed (122k-rule adblock engine)
python3 test_cooldata.py    # 32/32 passed (thermal hysteresis & power rules)
```

---

## Project Architecture

```text
SimpleBrowser/
├── browser.py              # Main PyQt6 / QtWebEngine browser & optimization flags
├── voice.py                # VoiceManager & VoicePage UI
├── voicejs.py              # Zero-install Web Audio VoiceDSP + Voice & Camera Studio page
├── voicedata.py            # 30 voice presets, TTS, Piper models, permissions
├── camerajs.py             # Zero-install virtual camera & image/video upload engine
├── themes.py / themedata.py / themesui.py / make_palette_themes.py
├── themes/                 # Art themes with wallpapers
├── themes_palettes/        # 31 generated palette themes (Catppuccin, Tokyo Night, etc.)
├── adfilter.py / adhosts.py / contentfilter.py / filterlists.py
├── anondata.py / anonmode.py / sessions.py / trackdata.py / inspector.py
├── cool.py / cooldata.py   # Thermal & power management
├── fastdl.py               # Multi-connection adaptive download engine
├── gateway.py / netproxy.py / torctl.py / tzspoof.py
├── locationprivacy/        # Geolocation privacy & simulation module
├── benchmark.py            # Reproducible real benchmark suite
└── test_*.py               # Automated Python + Node.js test suites
```

---

## Honest Notes & Limitations

- The voice changer is a **real-time signal-processing effect** (pitch, tone, robot, echo, clarity), **not** AI voice cloning.
- Browser-based apps (Discord Web, Google Meet, Teams Web, Zoom Web) receive the processed mic and virtual camera **without installing any software**. Native desktop apps cannot read an in-browser virtual device without a separate OS-level virtual cable (e.g., VB-CABLE).
- Hardware fan RPM control depends on what your PC firmware/drivers expose to Windows.

---

## License

Released under the [MIT License](LICENSE).
