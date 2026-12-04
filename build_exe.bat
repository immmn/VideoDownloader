@echo off
rem Builds "Video Downloader.exe" (a tiny launcher) with the C# compiler that ships with Windows.
cd /d "%~dp0"
set "CSC=%WINDIR%\Microsoft.NET\Framework64\v4.0.30319\csc.exe"
if not exist "%CSC%" set "CSC=%WINDIR%\Microsoft.NET\Framework\v4.0.30319\csc.exe"
"%CSC%" /nologo /target:winexe /optimize+ /win32icon:icon.ico /r:System.Windows.Forms.dll /out:"Video Downloader.exe" launcher.cs
if errorlevel 1 (
    echo Build failed.
    pause
    exit /b 1
)
echo Built: Video Downloader.exe
