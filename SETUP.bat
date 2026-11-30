@echo off
setlocal EnableExtensions DisableDelayedExpansion
title KMC Bill Kiosk - Setup
cd /d "%~dp0"
if not exist "kiosk\server.py" (
    echo [X] kiosk\server.py was not found next to this SETUP file.
    echo     Extract the whole zip first, then run SETUP.bat from inside it.
    pause
    exit /b 1
)

echo ============================================================
echo   KMC Bill Kiosk - Setup  (DEMO - no real payments)
echo   Folder: %CD%
echo ============================================================
echo.

set "PIP_CACHE_DIR=%CD%\.pipcache"
set "PIP_DISABLE_PIP_VERSION_CHECK=1"

REM ---- 1. Python 3.11 - 3.13 ------------------------------------------
call :find_python
if defined PY goto :have_python
echo [!] Python 3.11 - 3.13 not found. Installing Python 3.12 ...
where winget >nul 2>&1
if errorlevel 1 goto :python_direct
winget install -e --id Python.Python.3.12 --scope user --silent --accept-package-agreements --accept-source-agreements
call :find_python
if defined PY goto :have_python
:python_direct
echo [..] Downloading Python 3.12 from python.org ...
set "PYINST=%TEMP%\python-3.12-installer.exe"
powershell -NoProfile -ExecutionPolicy Bypass -Command "$ProgressPreference='SilentlyContinue'; [Net.ServicePointManager]::SecurityProtocol=[Net.SecurityProtocolType]::Tls12; try { Invoke-WebRequest -UseBasicParsing -Uri 'https://www.python.org/ftp/python/3.12.10/python-3.12.10-amd64.exe' -OutFile $env:PYINST; exit 0 } catch { exit 1 }"
if errorlevel 1 curl.exe -L --fail -o "%PYINST%" "https://www.python.org/ftp/python/3.12.10/python-3.12.10-amd64.exe"
if not exist "%PYINST%" goto :no_python
"%PYINST%" /quiet InstallAllUsers=0 PrependPath=1 Include_launcher=1 Include_test=0
del "%PYINST%" >nul 2>&1
call :find_python
if defined PY goto :have_python
:no_python
echo [X] Python could not be installed automatically.
echo     Install Python 3.12 from https://www.python.org/downloads/
echo     (tick "Add python.exe to PATH") and run SETUP.bat again.
goto :fail

:have_python
echo [OK] Python: %PY%
%PY% --version
echo.

REM ---- 2. Private environment -----------------------------------------
set "VPY=%CD%\.venv\Scripts\python.exe"
if exist "%VPY%" (
    "%VPY%" -c "import sys, pip" >nul 2>&1
    if errorlevel 1 rmdir /s /q ".venv"
)
if not exist "%VPY%" (
    echo [..] Creating the Python environment ...
    %PY% -m venv .venv
    if errorlevel 1 (
        echo [X] Could not create the Python environment.
        goto :fail
    )
)

REM ---- 3. Packages (retry once with a clean environment) ---------------
REM An already-running kiosk (from an older install) locks its files - stop it first.
set "KDIR=%CD%"
powershell -NoProfile -ExecutionPolicy Bypass -Command "Get-CimInstance Win32_Process | Where-Object { $_.CommandLine -and ($_.CommandLine -like '*-m kiosk.server*' -or $_.CommandLine.Contains((Join-Path $env:KDIR 'data\browser'))) } | ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }"
echo [..] Installing packages (a few minutes the first time) ...
"%VPY%" -m pip install --upgrade pip
"%VPY%" -m pip install -r requirements.txt
if not errorlevel 1 goto :packages_ok
echo [!] Install failed - cleaning up and trying once more ...
if exist ".pipcache" rmdir /s /q ".pipcache"
rmdir /s /q ".venv"
%PY% -m venv .venv
"%VPY%" -m pip install --upgrade pip
"%VPY%" -m pip install --no-cache-dir -r requirements.txt
if errorlevel 1 (
    echo [X] Package installation failed. Check the internet connection and
    echo     send a screenshot of the first red error line.
    goto :fail
)
:packages_ok
if exist ".pipcache" rmdir /s /q ".pipcache"
echo [OK] Packages installed.
echo.

REM ---- 4. Settings: Gemini key for the voice assistant -----------------
"%VPY%" -m kiosk.setup_config --auto
echo.

REM ---- 5. Desktop shortcuts --------------------------------------------
set "KDIR=%CD%"
powershell -NoProfile -ExecutionPolicy Bypass -Command "$d=[Environment]::GetFolderPath('Desktop'); $w=New-Object -ComObject WScript.Shell; $s=$w.CreateShortcut((Join-Path $d 'KMC Bill Kiosk.lnk')); $s.TargetPath=(Join-Path $env:KDIR 'start_kiosk.bat'); $s.WorkingDirectory=$env:KDIR; $s.IconLocation=(Join-Path $env:KDIR 'kiosk\static\kiosk.ico'); $s.WindowStyle=7; $s.Description='KMC Bill Kiosk'; $s.Save(); $a=$w.CreateShortcut((Join-Path $d 'KMC Kiosk Admin.lnk')); $a.TargetPath=(Join-Path $env:KDIR 'admin.bat'); $a.WorkingDirectory=$env:KDIR; $a.IconLocation=(Join-Path $env:KDIR 'kiosk\static\kiosk.ico'); $a.WindowStyle=7; $a.Save()"
if errorlevel 1 (
    echo [!] Shortcut not created - start the kiosk with start_kiosk.bat
) else (
    echo [OK] Desktop icons created: "KMC Bill Kiosk" and "KMC Kiosk Admin".
)

echo.
echo ============================================================
echo   Setup complete!
echo   Start: double-click "KMC Bill Kiosk" on the desktop.
echo   Leave the full-screen kiosk: press Alt+F4.
echo ============================================================
echo.
choice /C YN /N /T 15 /D Y /M "Start the kiosk now? [Y/N] - starts by itself in 15 seconds: "
if errorlevel 2 goto :done
start "" "%CD%\start_kiosk.bat"
:done
endlocal
exit /b 0

:fail
echo.
pause
endlocal
exit /b 1

:find_python
set "PY="
for %%V in (3.12 3.11 3.13) do (
    if not defined PY (
        py -%%V -c "import sys" >nul 2>&1 && set "PY=py -%%V"
    )
)
if defined PY exit /b 0
for %%P in ("%LocalAppData%\Programs\Python\Python312\python.exe" "%LocalAppData%\Programs\Python\Python311\python.exe" "%LocalAppData%\Programs\Python\Python313\python.exe") do (
    if not defined PY (
        if exist %%P set "PY=%%P"
    )
)
if defined PY exit /b 0
python -c "import sys; sys.exit(0 if (3,11) <= sys.version_info[:2] <= (3,13) else 1)" >nul 2>&1 && set "PY=python"
exit /b 0
