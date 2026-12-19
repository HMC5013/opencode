@echo off
rem OpenCode local custom launcher: skip router if already running
curl.exe -sf -m 2 http://127.0.0.1:11435/stats >nul 2>nul
if %errorlevel%==0 goto launch
echo Starting local router...
start "" pythonw "%~dp0router.py"
timeout /t 2 >nul
curl.exe -sf -m 2 http://127.0.0.1:11435/stats >nul 2>nul
if %errorlevel%==0 goto launch
echo Router not responding. Old Qwen router may hold port 11435.
echo Run: taskkill /IM pythonw.exe /F  then double-click this file again.
pause
exit /b 1
:launch
if exist "%~dp0opencode-desktop.exe" (
  start "" "%~dp0opencode-desktop.exe"
  exit /b 0
)
echo opencode-desktop.exe not found in this folder.
pause
