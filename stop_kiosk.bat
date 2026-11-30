@echo off
REM Stops the background kiosk server (close the kiosk window with Alt+F4 first).
powershell -NoProfile -ExecutionPolicy Bypass -Command "Get-CimInstance Win32_Process | Where-Object { $_.CommandLine -like '*kiosk.server*' } | ForEach-Object { Stop-Process -Id $_.ProcessId -Force }"
echo KMC Bill Kiosk stopped.
timeout /t 2 >nul
