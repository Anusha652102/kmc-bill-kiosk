@echo off
setlocal EnableExtensions
cd /d "%~dp0"
call :find_kiosk
if defined URL goto :open
if exist "data\port.txt" del "data\port.txt" >nul 2>&1
start "" /b "%CD%\.venv\Scripts\pythonw.exe" -m kiosk.server
for /l %%i in (1,1,40) do (
    timeout /t 1 /nobreak >nul
    call :find_kiosk
    if defined URL goto :open
)
echo The kiosk server did not start.
pause
exit /b 1
:open
start "" "%URL%admin"
exit /b 0

:find_kiosk
set "URL="
set "PORT="
if exist "data\port.txt" set /p PORT=<"data\port.txt"
if not defined PORT exit /b 0
curl.exe -s "http://127.0.0.1:%PORT%/api/whoami" 2>nul | find "KMC-BILL-KIOSK" >nul
if not errorlevel 1 set "URL=http://127.0.0.1:%PORT%/"
exit /b 0
