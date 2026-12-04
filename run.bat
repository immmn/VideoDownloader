@echo off
cd /d "%~dp0"

rem Prefer the regular python.org Python: MSYS2 Python can't install curl_cffi
rem (needed for TikTok) and its venv pythonw.exe is broken.
set "BASEPY="
for /d %%D in ("%LOCALAPPDATA%\Programs\Python\Python3*") do (
    if exist "%%D\python.exe" set "BASEPY=%%D\python.exe"
)
if not defined BASEPY set "BASEPY=python"

if not exist "venv\Scripts\python.exe" (
    echo Creating Python environment...
    "%BASEPY%" -m venv venv
    if errorlevel 1 (
        echo Python not found. Install it from python.org
        pause
        exit /b 1
    )
)
set "PY=venv\Scripts\python.exe"

echo Updating yt-dlp...
"%PY%" -m pip install -q -U "yt-dlp[default,curl-cffi]" 2>nul
"%PY%" -m pip install -q pywebview pillow send2trash 2>nul

rem The app hides this console window once its main window is up.
echo Starting...
"%PY%" app.py --hide-console
if errorlevel 1 pause
