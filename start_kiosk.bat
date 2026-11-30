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
start "" /b ".venv\Scripts\pythonw.exe" -m kiosk.server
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

:find_kiosk
REM Sets URL only if OUR kiosk answers (another program may use the port).
set "URL="
set "PORT="
if exist "data\port.txt" set /p PORT=<"data\port.txt"
if not defined PORT exit /b 0
curl.exe -s "http://127.0.0.1:%PORT%/api/whoami" 2>nul | find "KMC-BILL-KIOSK" >nul
if not errorlevel 1 set "URL=http://127.0.0.1:%PORT%/"
exit /b 0
