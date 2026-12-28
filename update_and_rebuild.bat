@echo off
rem Tests everything, then runs build_app.bat. Several browser windows open and close by themselves - that is normal.
cd /d "%~dp0"
set "FAILS="

echo [1/6] Download engine: rapid pause/resume with 16 connections - every file must be identical...
set DELAY=0.05
python -X utf8 -u test_stress.py 20 16
if errorlevel 1 (echo. & echo STOPPED: the download engine test failed - exe NOT built. Copy the messages above to Claude. & goto end)
echo [2/6] Download engine: speed, work stealing, speed limit, resume...
python -X utf8 -u test_fastdl2.py
if errorlevel 1 (echo. & echo STOPPED: the download speed test failed - exe NOT built. Copy the messages above to Claude. & goto end)

echo [3/6] Browser features: pop-ups, media controls, media viewer, themes...
set DELAY=
python -X utf8 -u test_features.py
if errorlevel 1 set "FAILS=%FAILS% [pop-ups/media-controls/viewer]"
python -X utf8 -u test_themes.py
if errorlevel 1 set "FAILS=%FAILS% [themes]"
python -X utf8 -u test_mediaviewer.py
if errorlevel 1 set "FAILS=%FAILS% [media-viewer-widget]"

echo [4/6] VPN / proxy (HTTP proxy and SOCKS5)...
python -X utf8 -u test_proxy.py http
if errorlevel 1 set "FAILS=%FAILS% [vpn-http]"
python -X utf8 -u test_proxy.py socks
if errorlevel 1 set "FAILS=%FAILS% [vpn-socks5]"

echo [5/6] Downloads page and location privacy...
set DELAY=0.04
python -X utf8 -u test_integration.py
if errorlevel 1 set "FAILS=%FAILS% [downloads-page]"
python -X utf8 -m unittest test_location_privacy
if errorlevel 1 set "FAILS=%FAILS% [location-unit-tests]"
python -X utf8 -u smoke_test_location.py
if errorlevel 1 set "FAILS=%FAILS% [location-smoke]"

echo [6/6] Themes + icons + incognito, privacy (anonymous mode, sessions, tracking), voice and cooling...
set DELAY=
python -X utf8 -u test_themedata.py
if errorlevel 1 set "FAILS=%FAILS% [theme-data]"
python -X utf8 -u test_iconset.py
if errorlevel 1 set "FAILS=%FAILS% [icons-incognito]"
python -X utf8 -u test_anondata.py
if errorlevel 1 set "FAILS=%FAILS% [anon-data]"
python -X utf8 -u test_anon.py
if errorlevel 1 set "FAILS=%FAILS% [anon-engine]"
python -X utf8 -u test_sessiondata.py
if errorlevel 1 set "FAILS=%FAILS% [session-data]"
python -X utf8 -u test_sessions.py
if errorlevel 1 set "FAILS=%FAILS% [sessions-engine]"
python -X utf8 -u test_trackdata.py
if errorlevel 1 set "FAILS=%FAILS% [track-data]"
python -X utf8 -u test_inspect.py
if errorlevel 1 set "FAILS=%FAILS% [inspector-engine]"
python -X utf8 -u test_voicejs.py
if errorlevel 1 set "FAILS=%FAILS% [voice-js]"
python -X utf8 -u test_voicedata.py
if errorlevel 1 set "FAILS=%FAILS% [voice-data]"
python -X utf8 -u test_voice.py
if errorlevel 1 set "FAILS=%FAILS% [voice-engine]"
python -X utf8 -u test_cooldata.py
if errorlevel 1 set "FAILS=%FAILS% [cool-data]"
python -X utf8 -u test_cool.py
if errorlevel 1 set "FAILS=%FAILS% [cool-engine]"
python -X utf8 -u test_adfilter.py
if errorlevel 1 set "FAILS=%FAILS% [ad-filter]"
python -X utf8 -u test_guard_lists.py
if errorlevel 1 set "FAILS=%FAILS% [guard-lists]"
python -X utf8 -u test_shields.py
if errorlevel 1 set "FAILS=%FAILS% [shields-engine]"
python -X utf8 -u test_ads_real.py
if errorlevel 1 set "FAILS=%FAILS% [ads-real]"
python -X utf8 -u test_proxy_real.py
if errorlevel 1 set "FAILS=%FAILS% [proxy-real]"
python -X utf8 -u test_location_real.py
if errorlevel 1 set "FAILS=%FAILS% [location-real]"
python -X utf8 -u test_tzspoof.py
if errorlevel 1 set "FAILS=%FAILS% [clock-zone]"
python -X utf8 -u test_ytblock_real.py
if errorlevel 1 set "FAILS=%FAILS% [youtube-ads]"
python -X utf8 -u test_gateway.py
if errorlevel 1 set "FAILS=%FAILS% [gateway]"
python -X utf8 -u test_countries.py
if errorlevel 1 set "FAILS=%FAILS% [countries]"
python -X utf8 -u test_torctl.py
if errorlevel 1 set "FAILS=%FAILS% [tor-control]"
python -X utf8 -u test_gateway_real.py
if errorlevel 1 set "FAILS=%FAILS% [gateway-real]"

if defined FAILS (echo.& echo Some checks did not pass - the app will still be built:%FAILS%)
call build_app.bat
:end
