@echo off
setlocal EnableExtensions
title KMC Bill Kiosk
cd /d "%~dp0"
if not exist ".venv\Scripts\pythonw.exe" (
    echo The kiosk is not installed yet. Run SETUP.bat first.
    pause
    exit /b 1
)
call :find_kiosk
if defined URL goto :open

REM Not running yet: start the server in the background and wait for it.
if exist "data\port.txt" del "data\port.txt" >nul 2>&1
start "" /b "%CD%\.venv\Scripts\pythonw.exe" -m kiosk.server
for /l %%i in (1,1,40) do (
    timeout /t 1 /nobreak >nul
    call :find_kiosk
    if defined URL goto :open
)
echo The kiosk server did not start.
echo Run this to see the error:  .venv\Scripts\python.exe -m kiosk.server
pause
exit /b 1

:open
REM Close an earlier kiosk window (only the one using the kiosk's own browser
REM profile in data\browser - normal Edge/Chrome windows are not touched).
set "KPROFILE=%CD%\data\browser"
powershell -NoProfile -ExecutionPolicy Bypass -Command "Get-CimInstance Win32_Process -Filter \"name='msedge.exe' or name='chrome.exe'\" | Where-Object { $_.CommandLine -and $_.CommandLine.Contains($env:KPROFILE) } | ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }"
timeout /t 1 /nobreak >nul
REM Full-screen kiosk window; receipts print straight to the default printer.
set "EDGE=%ProgramFiles(x86)%\Microsoft\Edge\Application\msedge.exe"
if not exist "%EDGE%" set "EDGE=%ProgramFiles%\Microsoft\Edge\Application\msedge.exe"
set "CHROME=%ProgramFiles%\Google\Chrome\Application\chrome.exe"
if not exist "%CHROME%" set "CHROME=%LocalAppData%\Google\Chrome\Application\chrome.exe"
if exist "%EDGE%" (
    start "" "%EDGE%" --kiosk "%URL%" --edge-kiosk-type=fullscreen --kiosk-printing --no-first-run --disable-translate --disable-features=Translate,TranslateUI --autoplay-policy=no-user-gesture-required --user-data-dir="%CD%\data\browser"
) else if exist "%CHROME%" (
    start "" "%CHROME%" --kiosk "%URL%" --kiosk-printing --no-first-run --disable-translate --disable-features=Translate,TranslateUI --autoplay-policy=no-user-gesture-required --user-data-dir="%CD%\data\browser"
) else (
    start "" "%URL%"
)
endlocal
exit /b 0

:find_kiosk
REM Sets URL only if OUR kiosk answers (another program may use the port).
set "URL="
set "PORT="
if exist "data\port.txt" set /p PORT=<"data\port.txt"
if not defined PORT exit /b 0
curl.exe -s "http://127.0.0.1:%PORT%/api/whoami" 2>nul | find "KMC-BILL-KIOSK" >nul
if not errorlevel 1 set "URL=http://127.0.0.1:%PORT%/"
exit /b 0
