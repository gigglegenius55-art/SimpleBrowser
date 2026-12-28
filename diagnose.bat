@echo off
echo ============================================
echo Simple Browser Diagnostic
echo ============================================
echo.
echo Python version:
python --version
echo.
echo Python location:
where python
echo.
echo Testing imports one by one...
echo.
python -c "import sys; print('Python OK:', sys.version)"
python -c "import PyQt6; print('PyQt6 OK')" || echo FAIL: PyQt6 not installed
python -c "from PyQt6.QtWebEngineWidgets import QWebEngineView; print('QtWebEngine OK')" || echo FAIL: QtWebEngine not installed
python -c "import PyQt6.QtSvg; print('QtSvg OK')" || echo FAIL: QtSvg not installed
echo.
echo Testing browser modules...
python -c "import sys; sys.path.insert(0,'.'); import netproxy; print('netproxy OK')"
python -c "import sys; sys.path.insert(0,'.'); import anondata; print('anondata OK')"
python -c "import sys; sys.path.insert(0,'.'); import fastdl; print('fastdl OK')"
python -c "import sys; sys.path.insert(0,'.'); import adfilter; print('adfilter OK')"
python -c "import sys; sys.path.insert(0,'.'); import filterlists; print('filterlists OK')"
python -c "import sys; sys.path.insert(0,'.'); import guarddata; print('guarddata OK')"
python -c "import sys; sys.path.insert(0,'.'); import privdata; print('privdata OK')"
python -c "import sys; sys.path.insert(0,'.'); import reader; print('reader OK')"
python -c "import sys; sys.path.insert(0,'.'); import themedata; print('themedata OK')"
python -c "import sys; sys.path.insert(0,'.'); import cooldata; print('cooldata OK')"
python -c "import sys; sys.path.insert(0,'.'); import voicedata; print('voicedata OK')"
echo.
echo Trying to start browser with full error output...
python -X utf8 browser.py 2>&1
echo.
echo ============================================
echo Done. Screenshot everything above this line.
echo ============================================
pause
