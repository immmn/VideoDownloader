@echo off
rem Builds "dist\Video Downloader Setup.exe": an installer with folder choice and shortcuts.
rem First builds the app itself (build_portable.bat), then puts it inside the installer.
cd /d "%~dp0"
call "%~dp0build_portable.bat"
if errorlevel 1 exit /b 1

set "PY=venv\Scripts\python.exe"
echo Building installer...
"%PY%" -m PyInstaller --noconfirm --clean --onefile --windowed ^
    --name "Video Downloader Setup" --icon icon.ico ^
    --add-data "dist\Video Downloader.exe;payload" ^
    --add-data "installer\setup.html;installer" --add-data "ui\style.css;ui" --add-data "icon.ico;." ^
    --exclude-module tkinter --exclude-module PIL --exclude-module yt_dlp ^
    setup.py
if errorlevel 1 (
    echo Build failed.
    pause
    exit /b 1
)
rmdir /s /q build 2>nul
del /q "Video Downloader.spec" "Video Downloader Setup.spec" 2>nul
echo Built: dist\Video Downloader Setup.exe
