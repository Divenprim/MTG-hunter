@echo off
setlocal enabledelayedexpansion
cd /d "%~dp0"

rem  run.bat        -- this computer only (default)
rem  run.bat lan    -- visible to the local network: tablet, phone
rem  run.bat api    -- API service on this computer, do not open a browser
rem  run.bat api-lan -- API service on LAN; set MTGH_API_TOKEN first
rem
rem  Everything a person reads is printed by start.py, not from here.
rem  A .bat file is read by cmd in the OEM code page, so Russian text in it
rem  turns into garbage on most machines.  ASCII only below.

rem  The console must expect UTF-8 before a single Russian letter is
rem  printed.  Safe here: this file is pure ASCII, so switching the code
rem  page cannot confuse the parser reading it.
chcp 65001 >nul 2>nul

set "MTGH_HOST=127.0.0.1"
set "MTGH_PORT=8765"
set "MTGH_EXTRA="
if /i "%~1"=="lan" set "MTGH_HOST=0.0.0.0"
if /i "%~1"=="api" set "MTGH_EXTRA=no-browser"
if /i "%~1"=="api-lan" set "MTGH_HOST=0.0.0.0"
if /i "%~1"=="api-lan" set "MTGH_EXTRA=no-browser"
if /i "%~1"=="api-lan" if not defined MTGH_API_TOKEN (
    echo.
    echo   api-lan requires MTGH_API_TOKEN before launch.
    echo   Example: set MTGH_API_TOKEN=a-long-random-secret
    exit /b 1
)

rem  Finding Python is a task, not a command.  On Windows 11 the name
rem  "python" leads to a Microsoft Store stub that prints its own text and
rem  exits with an error.  A ready project environment is best; after that
rem  ask both the ordinary launcher and the identifier used by uv-managed
rem  Python, then fall back to bare executable names.
set "PYEXE="
if exist "%~dp0.venv\Scripts\python.exe" (
    "%~dp0.venv\Scripts\python.exe" -c "import fastapi, uvicorn" >nul 2>nul
    if not errorlevel 1 set PYEXE="%~dp0.venv\Scripts\python.exe"
)

for %%P in ("py -3.12" "py -V:Astral/CPython3.12" "python" "python3") do (
    if not defined PYEXE (
        %%~P -c "import sys; sys.exit(0 if sys.version_info[:2] == (3, 12) else 1)" >nul 2>nul
        if not errorlevel 1 set "PYEXE=%%~P"
    )
)

rem  uv can keep Python outside PATH and outside the normal py -3.12 alias.
rem  Ask it for the absolute interpreter path when it is available.
if not defined PYEXE (
    for /f "usebackq delims=" %%P in (`uv python find 3.12 2^>nul`) do (
        if not defined PYEXE (
            "%%P" -c "import sys; sys.exit(0 if sys.version_info[:2] == (3, 12) else 1)" >nul 2>nul
            if not errorlevel 1 set PYEXE="%%P"
        )
    )
)

if not defined PYEXE (
    echo.
    echo   Python 3.12 not found / Python 3.12 ne naiden
    echo.
    echo   Easiest option: download the self-contained portable release.
    echo   Source checkout: install Python 3.12 from https://www.python.org/downloads/
    echo   or run: uv python install 3.12
    echo   and tick "Add python.exe to PATH".
    echo.
    echo   Already installed? Then Windows intercepts the name "python":
    echo   Settings ^> Apps ^> Advanced app settings ^> App execution aliases,
    echo   turn off python.exe and python3.exe, then run this file again.
    echo.
    pause
    exit /b 1
)

%PYEXE% "%~dp0start.py" %MTGH_HOST% %MTGH_PORT% %MTGH_EXTRA%
if errorlevel 1 pause
