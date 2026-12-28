@echo off
rem ONE CLICK: builds SimpleBrowser.exe from the source in this folder, installs it in C:\SimpleBrowser_App,
rem puts a "Simple Browser" shortcut on your Desktop and saves a backup zip of your source files.
cd /d "%~dp0"
echo Building the app - this takes a few minutes, please wait...
taskkill /f /im SimpleBrowser.exe >nul 2>&1
python -m pip install --quiet PyQt6 PyQt6-WebEngine pyinstaller tzdata
echo Pre-compiling Python files for faster first launch...
python -m compileall -q -j 0 .

python -m PyInstaller --noconfirm --noconsole --name SimpleBrowser --collect-submodules locationprivacy --add-data "themes;themes" --add-data "themes_palettes;themes_palettes" browser.py
if errorlevel 1 (echo. & echo Build FAILED. Copy the messages above to Claude. & goto end)
if exist "C:\SimpleBrowser_App" rmdir /s /q "C:\SimpleBrowser_App"
xcopy "dist\SimpleBrowser" "C:\SimpleBrowser_App\" /e /i /q /y >nul
if errorlevel 1 (echo Copy failed. The app is still in: %cd%\dist\SimpleBrowser & goto end)
rem a "themes" folder next to the exe: drop your own themes there
if not exist "C:\SimpleBrowser_App\themes" mkdir "C:\SimpleBrowser_App\themes"
copy /y "themes\THEMES_README.txt" "C:\SimpleBrowser_App\themes\" >nul
xcopy "themes\_template" "C:\SimpleBrowser_App\themes\_template\" /e /i /q /y >nul
powershell -NoProfile -Command "$d=[Environment]::GetFolderPath('Desktop'); $s=(New-Object -ComObject WScript.Shell).CreateShortcut($d+'\Simple Browser.lnk'); $s.TargetPath='C:\SimpleBrowser_App\SimpleBrowser.exe'; $s.WorkingDirectory='C:\SimpleBrowser_App'; $s.Save()"
if not exist "C:\SimpleBrowser_backup" mkdir "C:\SimpleBrowser_backup"
powershell -NoProfile -Command "Compress-Archive -Path '*.py','*.bat','*.js','*.txt','locationprivacy','themes','themes_palettes' -DestinationPath 'C:\SimpleBrowser_backup\SimpleBrowser_source.zip' -Force"
echo.
echo DONE.
echo   Your app:  C:\SimpleBrowser_App\SimpleBrowser.exe   (and a "Simple Browser" shortcut on your Desktop)
echo   Add your own themes: drop them into  C:\SimpleBrowser_App\themes   (see Themes menu in the browser)
echo   Your own button icons: drop pictures named back.png, refresh.svg, mic.png ... into  %%APPDATA%%\SimpleBrowser\icons
echo   Backup of your source code:  C:\SimpleBrowser_backup\SimpleBrowser_source.zip   - keep it!
:end
pause
