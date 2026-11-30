@echo off
cd /d "%~dp0"
for /f "usebackq delims=" %%P in (`".venv\Scripts\python.exe" -c "import json;print(json.load(open('config.json')).get('port',8765))" 2^>nul`) do set "PORT=%%P"
if not defined PORT set "PORT=8765"
curl.exe -s -o nul "http://127.0.0.1:%PORT%/api/state"
if errorlevel 1 (
    start "" /b ".venv\Scripts\pythonw.exe" -m kiosk.server
    timeout /t 4 /nobreak >nul
)
start "" "http://127.0.0.1:%PORT%/admin"
