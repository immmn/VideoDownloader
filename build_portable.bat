@echo off
rem Збирає переносний "dist\Video Downloader.exe": один файл, Python усередині.
rem Цей exe можна копіювати на інші ПК. Поруч із ним програма створить папку
rem VideoDownloader_data (налаштування, історія, ffmpeg, Deno, оновлення yt-dlp).
cd /d "%~dp0"
set "PY=venv\Scripts\python.exe"
if not exist "%PY%" (
    echo Run run.bat first: it creates the Python environment.
    pause
    exit /b 1
)

echo Updating dependencies...
"%PY%" -m pip install -q -U pyinstaller "yt-dlp[default,curl-cffi]" pywebview send2trash

echo Building...
"%PY%" -m PyInstaller --noconfirm --clean --onefile --windowed ^
    --name "Video Downloader" --icon icon.ico ^
    --add-data "ui;ui" --add-data "icon.ico;." ^
    --collect-data yt_dlp_ejs --copy-metadata yt-dlp --copy-metadata yt-dlp-ejs ^
    --exclude-module tkinter --exclude-module PIL ^
    app.py
if errorlevel 1 (
    echo Build failed.
    pause
    exit /b 1
)
echo Built: dist\Video Downloader.exe
