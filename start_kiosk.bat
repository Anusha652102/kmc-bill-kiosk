@echo off
setlocal EnableExtensions
title KMC Bill Kiosk
cd /d "%~dp0"
if not exist ".venv\Scripts\pythonw.exe" (
    echo The kiosk is not installed yet. Run SETUP.bat first.
    pause
    exit /b 1
)
for /f "usebackq delims=" %%P in (`".venv\Scripts\python.exe" -c "import json;print(json.load(open('config.json')).get('port',8765))" 2^>nul`) do set "PORT=%%P"
if not defined PORT set "PORT=8765"
set "URL=http://127.0.0.1:%PORT%/"

REM Start the kiosk server in the background unless it is already running.
curl.exe -s -o nul "%URL%api/state"
if errorlevel 1 (
    start "" /b ".venv\Scripts\pythonw.exe" -m kiosk.server
    for /l %%i in (1,1,30) do (
        timeout /t 1 /nobreak >nul
        curl.exe -s -o nul "%URL%api/state" && goto :up
    )
    echo The kiosk server did not start. Run: .venv\Scripts\python.exe -m kiosk.server
    pause
    exit /b 1
)
:up
REM Full-screen kiosk window; receipts print straight to the default printer.
set "EDGE=%ProgramFiles(x86)%\Microsoft\Edge\Application\msedge.exe"
if not exist "%EDGE%" set "EDGE=%ProgramFiles%\Microsoft\Edge\Application\msedge.exe"
set "CHROME=%ProgramFiles%\Google\Chrome\Application\chrome.exe"
if not exist "%CHROME%" set "CHROME=%LocalAppData%\Google\Chrome\Application\chrome.exe"
if exist "%EDGE%" (
    start "" "%EDGE%" --kiosk "%URL%" --edge-kiosk-type=fullscreen --kiosk-printing --no-first-run --user-data-dir="%CD%\data\browser"
) else if exist "%CHROME%" (
    start "" "%CHROME%" --kiosk "%URL%" --kiosk-printing --no-first-run --user-data-dir="%CD%\data\browser"
) else (
    start "" "%URL%"
)
endlocal
exit /b 0
