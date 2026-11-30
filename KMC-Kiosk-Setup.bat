@echo off
setlocal EnableExtensions DisableDelayedExpansion
title KMC Bill Kiosk - Setup
REM ================================================================
REM  KMC Bill Kiosk - small setup (DEMO - no real payments)
REM  Downloads the latest kiosk from GitHub, installs it to
REM  %USERPROFILE%\KMC-Bill-Kiosk and puts icons on the desktop.
REM  Run it again any time to UPDATE: settings and payments are kept.
REM ================================================================
set "REPO=Anusha652102/kmc-bill-kiosk"
set "BRANCH=main"
REM Optional: a Google API key (Gemini "AIza..." or Vertex "AQ....") for the
REM voice assistant. Keep a copy of this file WITH a key private.
set "PRESET_KEY="
set "DEST=%USERPROFILE%\KMC-Bill-Kiosk"
set "WORK=%TEMP%\kmc-kiosk-%RANDOM%%RANDOM%"
set "ZIP=%WORK%\kiosk.zip"
set "URL=https://github.com/%REPO%/archive/refs/heads/%BRANCH%.zip"

echo ============================================================
echo   KMC Bill Kiosk - Setup
echo   Install folder: %DEST%
echo ============================================================
echo.
mkdir "%WORK%" >nul 2>&1

echo [1/3] Downloading the latest kiosk from GitHub ...
powershell -NoProfile -ExecutionPolicy Bypass -Command "$ProgressPreference='SilentlyContinue'; [Net.ServicePointManager]::SecurityProtocol=[Net.SecurityProtocolType]::Tls12; try { Invoke-WebRequest -UseBasicParsing -Uri $env:URL -OutFile $env:ZIP; exit 0 } catch { Write-Host $_.Exception.Message; exit 1 }"
if not errorlevel 1 goto :downloaded
curl.exe -L --fail --retry 3 -o "%ZIP%" "%URL%"
if errorlevel 1 (
    echo [X] Download failed. Check the internet connection and try again.
    goto :fail
)
:downloaded

echo [2/3] Unpacking ...
powershell -NoProfile -ExecutionPolicy Bypass -Command "try { Expand-Archive -Force -LiteralPath $env:ZIP -DestinationPath (Join-Path $env:WORK 'src'); exit 0 } catch { Write-Host $_.Exception.Message; exit 1 }"
if errorlevel 1 (
    mkdir "%WORK%\src" >nul 2>&1
    tar -xf "%ZIP%" -C "%WORK%\src"
    if errorlevel 1 (
        echo [X] Could not unpack the download.
        goto :fail
    )
)
set "SRC="
for /d %%D in ("%WORK%\src\*") do (
    if exist "%%~fD\kiosk\server.py" set "SRC=%%~fD"
)
if not defined SRC (
    echo [X] The download does not contain the kiosk program.
    goto :fail
)

echo [3/3] Copying to %DEST% ...
REM /E without /MIR: config.json, data\ (payments) and .venv are kept.
robocopy "%SRC%" "%DEST%" /E /NFL /NDL /NJH /NJS /NP /R:3 /W:2 >nul
if errorlevel 8 (
    echo [X] Copy failed. Close the kiosk with Alt+F4, run stop_kiosk.bat, then try again.
    goto :fail
)
rmdir /s /q "%WORK%" >nul 2>&1
if not defined PRESET_KEY goto :run_setup
> "%DEST%\config.default.json" echo {"gemini_api_key": "%PRESET_KEY%"}
:run_setup
echo.
call "%DEST%\SETUP.bat"
exit /b %errorlevel%

:fail
rmdir /s /q "%WORK%" >nul 2>&1
echo.
pause
exit /b 1
