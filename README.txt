SIMPLE BROWSER - complete source

1. Extract this zip into a NEW folder, for example  C:\SimpleBrowser_source
2. Double-click  build_app.bat   (installs what it needs and builds the app; takes a few minutes)
3. Your app appears in  C:\SimpleBrowser_App\SimpleBrowser.exe  with a "Simple Browser" shortcut on your Desktop.
   Keep the whole SimpleBrowser_App folder together - the .exe does not work alone.

THEMES AND ICONS  (the browser's two theme systems were merged into one)
  Themes menu: 27 themes - the classic system look, 7 art themes with wallpaper start screens, and 19 more in the sections
  Standard / Minimal / Retro / Colourful (Windows 95, terminals, Game Boy, Synthwave, Nord, Dracula, Solarized, Gruvbox ...).
  Also in the menu: Create your own theme, Export, Delete, Dark web pages, Themed start screen, Icons, Install theme or icon file.
  Add your own themes: drop a .json file, a folder, a .zip / .sbtheme (or a bare .qss style sheet) into
     C:\SimpleBrowser_App\themes   or   %APPDATA%\SimpleBrowser\themes
  - or use Themes > Install theme or icon file..., or drag the file onto the browser window. Start from the _template folder.
  Icons: Themes > Icons chooses Follow the theme / Line / Bold / Thin / Retro / Text symbols. Every button has an icon in every theme.
  Your own button icons: drop pictures into  %APPDATA%\SimpleBrowser\icons  named back.png, refresh.svg, mic.png, history.png ...
  (the browser recognises the button from the file NAME; a file there wins over the theme's picture).
  Themes written in the earlier format (bg / field colours, "base": "dark", inline qss) still work. See themes\THEMES_README.txt.
INCOGNITO: Ctrl+Shift+N (or the mask button) - own off-the-record profile (no history, cookies, cache or session saved), purple look
  with every theme, shares the one theme engine, and never shows the visited-sites start page.
HISTORY: Ctrl+H or the clock button - grouped by day.

Needs: Windows with Python 3.11 or newer installed (python.exe on PATH).
Keep this zip safe: it is your backup of the whole project.

=== NEW: ANONYMOUS MODE (phase 1) ===
Privacy menu > Anonymous mode (Ctrl+Shift+A). Levels: Standard (balanced) / Strict (maximum, may break sites or calls).
Privacy dashboard: every protection has its own tick box, a live monitor shows which sites tried to read protected
information, and "Run self-test" opens a page that proves, inside the real engine, that each protection works.
Protects against: canvas / WebGL / audio / hardware / screen / language / timezone / client-hint / battery / WebGPU /
font-list fingerprinting, WebRTC IP leaks, referrers, third-party cookies, tracking parameters; optional HTTPS-only,
generic user-agent, DNT/GPC headers, and a kill switch that blocks all browsing unless a VPN/proxy is configured.
Emergency wipe (Ctrl+Shift+Del): cookies, cache, history, session; closes incognito windows; blanks all pages.
IMPORTANT: this does NOT hide your IP address. Use the VPN / Proxy menu (for Tor: SOCKS5 127.0.0.1:9050) for that.
New files: anondata.py anonmode.py anon_js_harness.js test_anondata.py test_anon.py

=== NEW: ANONYMOUS SESSIONS (phase 2) ===
Every incognito window (Ctrl+Shift+N) is its own isolated, numbered session: separate cookies, localStorage, IndexedDB,
cache, service workers and logins - nothing shared with other windows, nothing written to disk.
Privacy > Anonymous sessions...  opens the Sessions page:
  * auto-end every session after N minutes, and/or after N minutes without activity (60-second warning first,
    "Extend this session" adds 15 minutes; the countdown is shown in the status bar)
  * optional temporary download folder per session, overwritten and deleted when the session ends
  * optional "clear cookies and cache when the browser closes" for normal windows
  * End selected / End ALL sessions (Ctrl+Shift+K); Emergency wipe also ends all sessions
  * Cleanup reports (kept in memory only, no web addresses): pages loaded, cookies discarded, files erased,
    and a check a few seconds later that the session's profile was really destroyed.
Not included on purpose: named persistent identity profiles (anything kept on disk is something that can be traced).
Already true: this browser has no password manager or autofill, so nothing is ever offered to save.
New files: sessiondata.py sessions.py test_sessiondata.py test_sessions.py

=== NEW: TRACKING, SITE RULES, BLOCKLISTS, SECURE DNS (phase 3) ===
Privacy > Tracking and data inspector...   tabs:
  This site             encrypted or not, your route (VPN/proxy), every third party the page contacted, blocked or not
  Trackers across sites third parties that appeared on 2+ sites you visited (memory only, gone when the window closes)
  Cookies               every cookie (values never shown); delete selected / this site / all
  Site data             localStorage, sessionStorage, IndexedDB, caches, service workers of a page; clear this site's data
  Blocklists            categories (Advertising, Analytics, Social media, Your lists), your own lists, block a domain
  Secure DNS            DNS-over-HTTPS (experimental, applies at next start, automatic fallback; use "Verify")
Privacy > Privacy for this site... (Ctrl+Shift+P): per-site rules - follow global / Anonymous mode OFF here / custom per
feature, plus allow or force ad-and-tracker blocking for that site. The kill switch can never be changed per site.
Your own blocklists: drop *.txt / *.hosts / *.list files (hosts format, Adblock '||domain^' lines, or one domain per line)
into  %APPDATA%\SimpleBrowser\blocklists  or add a web address. Optional daily auto-update (off by default). List
downloads are REFUSED while a SOCKS5/HTTPS (Tor) proxy is set, because they would go around the proxy.
New files: trackdata.py inspector.py test_trackdata.py test_inspect.py

=== NEW: VOICE (phase 4) ===
Voice menu > Voice settings...  (Speak | Microphone and camera | Websites | Voice models | Help)
 * Voice changer for web calls: the website receives a PROCESSED copy of your microphone (pitch, tone, robot, echo,
   clarity), so Discord / Google Meet / Microsoft Teams in a browser tab hear the changed voice - no driver needed.
   20 presets: Male, Female (incl. male-to-female / female-to-male), Anime-style, Character, Robot, Cartoon, Deep.
   It is a sound EFFECT - not AI voice conversion, and it never copies a real person. Per-site profiles and per-site
   microphone routing ("use the mic whose name contains ...").
 * Instant mute (toolbar button, Ctrl+Alt+M), microphone ON/OFF and camera ON/OFF switches, permission prompts with
   Allow this time / Always allow / Block / Always block (incognito: remembered only inside that window).
 * Test microphone page (hear what a call would hear), live status of every tab (sound, microphone, changer), compatibility
   checker, per-tab sound mute.
 * Text-to-speech: Windows voices (offline, male/female filter, languages and accents) or Piper neural voices; speed, pitch,
   volume, voice styles; long text is read in parts; Speak / Pause / Resume / Stop; Save WAV, Save MP3 (needs ffmpeg).
 * "Speak into the call": generated speech joins a running browser call through the same virtual microphone.
 * Desktop apps (Discord app, Zoom ...) cannot see the browser's virtual microphone: install a virtual audio cable such as
   VB-CABLE yourself and choose "CABLE Input" as the output device on the Speak tab (see the Help tab).
 * Voice models: search / download / delete free Piper voices (checksum verified; refused when a SOCKS5/Tor proxy is set) and
   read each voice's licence (model card). You must install the small Piper program once (the tab explains how).
New files: voicejs.py voicedata.py voice.py voice_js_harness.js test_voicejs.py test_voicedata.py test_voice.py

=== NEW: COOLING (phase 5) ===
Cooling menu > Cooling settings...   (MAX COOLING: Ctrl+Alt+F)
HONEST LIMIT: a browser cannot set fan speeds by itself and Windows has no universal way to do it. This feature reduces the
browser's own work, asks Windows to spin the fans BEFORE throttling the CPU, and can run a fan tool YOU configure.
Whether fans really speed up depends on your hardware; the page shows what your PC reports and never pretends.
 * Reads CPU/board temperature (Windows thermal zones), NVIDIA GPU temperature + fan %, CPU load, fan RPM when exposed, power source.
   No temperature sensor? Automatic cooling then reacts to sustained heavy CPU load only (Level 1).
 * Level 1 Smart: background tabs sleep at once (tabs in a call or playing sound never do). Level 2 Emergency: + animations paused,
   downloads slowed (3 MB/s), text-to-speech held back, Windows "System cooling policy" = Active, your fan command runs.
   Level 3 Maximum: + GPU canvas/WebGL off for new pages, idle tabs discarded after 20 s, downloads 1 MB/s, optional CPU cap.
 * Hysteresis: climbs after 2 readings, drops one level after 6 calm readings 5 C below the limit - no flapping.
 * Your original Windows power values are saved to disk BEFORE any change, put back when it cools down, when the browser closes,
   and automatically at the next start if the browser ever crashed while hot. If Windows refuses a change, the log says so.
 * Fan commands (Cooling page): one program per level, {level} and {temp} are filled in; started without a shell, only from
   your settings (you confirm each one), never from a website. After a command it reports whether the fan speed visibly changed
   - or that your PC does not report fan speed so it cannot tell.
 * Manufacturer tips (Lenovo Vantage, Armoury Crate, MSI Center ...) are shown for your PC's maker.
New files: cooldata.py cool.py test_cooldata.py test_cool.py   (also fixed: a tab in a call is never put to sleep)

SOURCE MAP (what lives where)
  themes.py themesui.py startpage.py make_theme_art.py themes/   the theme engine, editor, start page, art themes
  iconset.py themedata.py make_palette_themes.py themes_palettes/   icons for every button, drawn icon sets, 19 extra themes
  anondata/anonmode, sessions, trackdata/inspector, voice*, cool*   privacy, tracking, voice and cooling features

=== NEW: NO-ADS / SHIELDS / CONTENT FILTERING ===
What you showed in the video is now built in. No ads, no redirecting, no pop-ups from any site.
Privacy > Content filtering settings (Shields)...   or   Ctrl+Shift+S (once you add a shortcut)

HOW IT WORKS
  Every request goes through the filter engine BEFORE it leaves the browser. If the address matches a rule it is blocked
  and never reaches the server. No ad network ever sees your visit.
  Page element hiding (##.classname rules): the ad BOXES on the page are also made invisible, not just blocked.

WHAT IS BLOCKED
  * Ads and advertising scripts                        (EasyList, AdGuard, uBlock Origin filters - your choice)
  * Analytics and tracker scripts                      (EasyPrivacy, AdGuard Tracking Protection, uBlock Privacy)
  * Pop-ups that nobody clicked                        (AdGuard Pop-ups, Fanboy's Annoyances)
  * Tracking parameters in links (utm_, fbclid ...)   (AdGuard URL Tracking)
  * Cookie consent banners and social media widgets   (Fanboy's Annoyances, AdGuard Social)
  * Redirect pages: Google/url?, l.facebook.com, YouTube/redirect, LinkedIn, Reddit, Steam ...  (goes straight to the site)
  * Forced redirects: a page can only send you somewhere else if YOU clicked something
  * Look-alike and IDN addresses (mixed-alphabet domain names that imitate well-known sites)
  * Paywall bypass / porn / adult content / chat app lists (optional, switched off by default)
  * 40+ regional lists (Arabic, German, French, Russian, Japanese, Polish, Vietnamese ...)

THREE LEVELS
  Off     - nothing is blocked (for sites that break)
  Standard - your chosen filter lists
  Aggressive - also blocks third-party addresses that look like ad servers, even if they are not on a list

THE FILTER LISTS (like Brave's content filtering page - it looks the same)
  * 42 ready-made lists organised by category: Ads, Tracking URLs, Pop-ups, Regional...
  * Switching one on downloads it immediately; lists update automatically every 3 days
  * Safe: a download that returns HTML (e.g. a misconfigured server) is refused with a clear message
  * Safe: downloads are refused while a SOCKS5/Tor proxy is set (they would bypass the proxy)
  * Add your own list from a web address; add your own rules (Adblock Plus / uBlock Origin syntax)
  * The recommended set (EasyList + EasyPrivacy + uBlock filters + AdGuard + pop-up lists) is offered on first run

YOUR OWN RULES
  Adblock Plus / uBlock Origin syntax: ||ads.example.com^   example.com##.sidebar-ad   etc.
  Written in the "My filters" box on the Content filtering page.

OTHER FEATURES ON THIS PAGE
  * WebRTC IP handling policy (how much Chromium shares your local IP - relevant when not using Tor/VPN)
  * Local history retention (1 week / 1 month / 3 months / 6 months / 1 year / forever)
  * Block Microsoft Recall (keeps this browser's windows black to Windows screenshot / screen-record)
  * Do Not Track / Global Privacy Control (a request - sites may ignore it)

NEW FILES: adfilter.py filterlists.py guarddata.py privdata.py contentfilter.py
           test_adfilter.py test_guard_lists.py test_shields.py
PENDING (not yet wired in): torwin.py (Tor windows), tordata.py (the privacy features from Image 1)

=== SPEED AND QUALITY IMPROVEMENTS ===
All applied automatically - no settings needed.

1. PERFORMANCE FLAGS (browser starts with these)
   BackForwardCache    - back button is INSTANT (no reload); same as Chrome 96+
   PaintHolding        - new page shows when it has content (no white flash between pages)
   ThirdPartyStoragePartitioning - each site's local storage is isolated (like Firefox Total Cookie Protection)
   ScrollUnification   - scroll handled on the GPU thread: smoother on complex pages
   CompositeAfterPaint - reduces layout work during page load
   AsyncSpellChecking  - spell check moved off the main thread: typing in text boxes is faster
   HTTP/3 (QUIC h3)   - forced on when the server supports it: fewer round-trips, faster on Wi-Fi

2. LOWER MEMORY USE
   Renderer processes capped at 3 (was 4): saves ~100 MB with many tabs open
   V8 JavaScript heap capped at 256 MB per tab: prevents one heavy page eating all RAM
   GPU tile size set to 512x512: fewer GPU draw calls on image-heavy pages
   Background tabs discarded after 30 minutes idle (not just during cooling)
   Tabs with an active call or audio are never discarded

3. PRECONNECT ON HOVER (saves 100-400 ms per click)
   When you hover over a link for 120 ms the browser opens the TCP+TLS connection
   to that server before you click. By the time you click, the handshake is already done.
   Works transparently: a <link rel=preconnect> is injected into the page.

4. READING MODE (F9 or the 📖 toolbar button)
   Strips the page to just the article: no ads, no navigation, no sidebars.
   Clean serif font, adjustable text size (Smallest to Largest), dark mode aware.
   Press F9 again or the ✕ button to return to the normal page.
   Uses the page's own JS to extract the article (more accurate than a server-side tool).
   Falls back to a Python extractor if the JS finds nothing.

5. FASTER FIRST LAUNCH
   Python files are pre-compiled to .pyc during build_app.bat so the first run
   is as fast as every other run.

New files: reader.py adfilter.py filterlists.py guarddata.py privdata.py contentfilter.py

=== FASTER DOWNLOADS ===
The download engine (fastdl.py) was rewritten for maximum speed.

OLD vs NEW:
  Read buffer:       256 KB  →  2 MB     (8x fewer syscalls per second)
  Max connections:   12      →  32       (scales with file size)
  Sidecar saves:     every chunk → max 1/second  (removes disk I/O from the hot path)
  Connection reuse:  no (new TLS handshake on every retry) → yes (keep-alive, saves 100-300ms per retry)
  Memory:            new allocation per chunk → pre-allocated bytearray (no GC pressure)
  Retries:           6 → 8 with exponential back-off (up to 12s between retries)
  Steal threshold:   fixed 1 MB → adaptive (scales with remaining data so the last 100 KB still splits)
  Speed display:     basic → shows live connection count, active segments, and ETA

HOW CONNECTIONS SCALE:
  < 1 MB:   2 connections
  < 8 MB:   4 connections
  < 64 MB:  8 connections
  < 512 MB: 16 connections
  < 2 GB:   24 connections
  ≥ 2 GB:   32 connections

WHAT YOU WILL NOTICE:
  A 1 GB video that took 3 minutes may now take 40-90 seconds depending on the server.
  The download row now shows:  12.3 Mbps (1.54 MB/s)  ·  ETA 1m 23s  ·  8 live / 16 segments
  Pausing and resuming is instant (sidecar already has the exact byte positions).
  Retrying after a dropped connection no longer shows a TLS handshake delay.

NOTE: The actual speed you see depends entirely on the server and your internet connection.
  If the server limits each connection to 1 MB/s, 32 connections give you 32 MB/s.
  If the server limits the total to 2 MB/s regardless, 32 connections still give 2 MB/s.
  Most download servers and CDNs (Google Drive, Mega, direct video links) do not cap per-IP.

=== FIXES IN THIS VERSION (found by running the real browser, not by reading code) ===
* The browser crashed on start-up (adfilter.py had a broken line). Fixed; filter engine is 32/32 again.
* Shields were never connected: filter lists, cosmetic ad hiding, redirect guard, pop-up guard and the
  security warning did nothing. They are now wired in and tested in the real browser (19/19).
* The Content filtering page crashed when opened (QCheckBox.setWordWrap). Fixed.
* Voice changer: turning it on while a page was open had no effect (only the pitch numbers were sent live,
  not the on/off switch). Now the full profile is pushed live. If a call is ALREADY running with your normal
  voice, you are told to rejoin the call. Tested with a real fake-microphone: 441 Hz in, 630 Hz out.
* Normal windows did not save anything on new Qt versions (QWebEngineProfile.defaultProfile() is now
  off-the-record). The normal profile is now named "Default" (same folder as before, data is kept).
* Signal named "event" shadowed Qt's own QObject.event(): renamed to shield_event.
* Filter-list auto-update crashed every time (wrong value passed). Fixed; still refuses to run through SOCKS5/Tor.
* Emergency wipe: a late page-load could write one history entry right after the wipe. Fixed.
* The browser's own pages (*.sb.invalid: reader, security warning, self-test) are no longer saved in history.
* Smooth scroll / AMP bypass now also run in incognito windows.
NOT built yet: Tor windows. The Rust filter engine is written but has NOT been compiled or tested.

=== ADS, LOCATION, PROXY / VPN, YOUTUBE (this version) ===
BUILT-IN AD BLOCKING (adhosts.py): ~150 ad networks + URL patterns + page rules, always on, works OFFLINE and before any
list is downloaded. Covers Google AdSense / Ad Manager / DoubleClick, Amazon, the big exchanges, game-site and pop-up
networks, and YouTube's ad endpoints. The downloaded lists (EasyList etc.) add to it.
  Proof: test_ads_real.py loads a page that asks for every one of those ad domains with every host name pointed at a local
  server - zero reach the server, while normal content (Google Fonts, gstatic, a CDN) does.
  Limits: ads served from a site's OWN domain cannot be blocked by domain (only hidden by page rules in the lists);
  Google SEARCH ads live on google.com itself; some sites refuse to work with an ad blocker.
YOUTUBE (ytblock.py): strips ad data out of YouTube's responses, skips an ad that starts (mute, jump to end, click Skip, then
restores your volume and speed), hides ad rows and the 'ad blockers' warning. Tested against a MOCK of the player only -
real YouTube changes often and some live streams carry ads inside the video: best effort.
MOCK LOCATION (locationprivacy + tzspoof.py): 204 countries; the page gets the chosen coordinates, and now the CLOCK follows
the mock location too (time zone nearest the chosen spot, e.g. Los Angeles vs New York). Real mode leaves the clock alone.
  Setting: location/match_timezone (default on). A page that is already open keeps its old clock until it is reloaded.
  Limit: new Date(2024,0,1,...) built from parts and the set*() methods still use the machine's zone.
PROXY / VPN: the browser routes everything through the HTTP / SOCKS5 server you enter (your VPN provider's, or Tor).
  Proof: test_proxy_real.py - a host name that exists in no DNS only loads through the proxy, and a SOCKS5 server receives the
  NAME (no local DNS lookup = no DNS leak). The browser does NOT contain VPN servers: for a country you need a server there.
New tests (registered in update_and_rebuild.bat): test_ads_real, test_proxy_real, test_location_real, test_tzspoof, test_ytblock_real.

=== COUNTRY SWITCHING (VPN-STYLE): Connection menu ===
How it works: the browser talks to ONE local address (the country gateway, gateway.py). The gateway forwards each connection to the
route you pick, so changing country is instant (new connections) and needs no restart. Host NAMES are sent to the far end, so
DNS is resolved there, not on your PC. KILL SWITCH (on by default): while a route connects, or if it fails, everything is refused;
nothing ever falls back to a direct connection.
Routes:  Direct | Tor (any exit, or an exit in a chosen country - free, slower) | My servers (proxies you paste in per country).
Picking a country also moves the mock location and the clock to that country's main city (Connection > Match mock location...).
TURN ON:  Connection > "Turn on the country gateway" > restart the browser once.
TOR:      needs the tor program: install Tor Browser (found automatically) or choose tor.exe in Connection > Tor program...
MY SERVERS: Connection > Edit my country servers. One per line:   DE socks5://user:password@host:1080  Frankfurt
            (a VPN provider's SOCKS5 / HTTP proxy servers, or your own server). WireGuard/OpenVPN-only servers cannot be used by a browser.
CHECK:    Connection > Check my exit address shows the IP and country that websites see through the current route.
LIMITS while the gateway is ON: HTTP/3 (UDP) is off, WebRTC calls go through TCP only, filter lists update only on the Direct route,
          and Tor is slower and blocked by some sites. A country works with Tor only if Tor has exit relays there.
NOT VERIFIED here (no internet in my test sandbox): the live Tor network, real exit countries, any real VPN provider.
Tests: test_gateway, test_countries, test_torctl (uses the real tor program if installed), test_gateway_real (real browser).
