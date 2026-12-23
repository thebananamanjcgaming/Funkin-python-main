@echo off
REM ===========================================================================
REM  Friday Night Funkin' Python source port - Windows setup
REM
REM  Installs every runtime dependency listed in requirements.txt:
REM    pygame         - rendering, input and mixer (audio playback)
REM    numpy          - audio spectrum bars + title-screen hue shift
REM    opencv-python  - video cutscene decoding (cv2)
REM    imageio-ffmpeg - bundled ffmpeg for cutscene audio extraction
REM
REM  Usage:
REM    setup.bat              install into the current Python environment
REM    setup.bat venv         create/use a .venv in this folder, then install
REM    setup.bat --no-install skip the editable project install
REM ===========================================================================
setlocal EnableExtensions
cd /d "%~dp0"

REM silence pygame's banner in every child Python this script runs
set "PYGAME_HIDE_SUPPORT_PROMPT=1"

set "USE_VENV=0"
set "SKIP_PROJECT=0"
:parse_args
if "%~1"=="" goto args_done
if /i "%~1"=="venv" set "USE_VENV=1"
if /i "%~1"=="--no-install" set "SKIP_PROJECT=1"
shift
goto parse_args
:args_done

echo ===========================================================
echo  Friday Night Funkin' Vibe-Slice Engine - dependency setup
echo ===========================================================
echo.

REM --- Locate Python (and catch the Windows Store dummy stub) ---------------
where python >nul 2>nul
if errorlevel 1 (
    echo [ERROR] "python" was not found on PATH.
    echo         Install Python 3.10 or newer from https://python.org
    echo         and tick "Add python.exe to PATH" in the installer.
    goto :fail
)

python -c "import sys" >nul 2>nul
if errorlevel 1 (
    echo [ERROR] Found Windows Store Python stub instead of a real Python install.
    echo         Install Python 3.10 or newer from https://python.org
    echo         and tick "Add python.exe to PATH" in the installer.
    goto :fail
)

for /f "delims=" %%v in ('python -c "import sys; print(str(sys.version_info[0]) + '.' + str(sys.version_info[1]))"') do set "PYVER=%%v"
python -c "import sys; sys.exit(0 if sys.version_info[:2] >= (3, 10) else 1)"
if errorlevel 1 (
    echo [ERROR] Python %PYVER% detected, but this project needs 3.10 or newer.
    goto :fail
)
echo [OK] Found Python %PYVER%

REM --- Optional virtual environment -----------------------------------------
if "%USE_VENV%"=="1" (
    if exist ".venv\Scripts\python.exe" (
        echo [OK] Reusing existing .venv
    ) else (
        echo [..] Creating virtual environment in .venv
        python -m venv .venv
        if errorlevel 1 (
            echo [ERROR] Failed to create the virtual environment.
            goto :fail
        )
        echo [OK] Created .venv
    )
    set "PY=.venv\Scripts\python.exe"
    call ".venv\Scripts\activate.bat"
) else (
    set "PY=python"
)

REM --- Upgrade pip (avoids stale-wheel failures on the OpenCV/numpy wheels) ---
echo.
echo [..] Upgrading pip
"%PY%" -m pip install --upgrade pip
if errorlevel 1 echo [WARN] pip upgrade failed; continuing with the installed pip.

REM --- Runtime dependencies from requirements.txt ----------------------------
echo.
echo [..] Installing dependencies from requirements.txt
echo      (pygame, numpy, opencv-python, imageio-ffmpeg - this can take a few minutes)
"%PY%" -m pip install -r requirements.txt
if errorlevel 1 (
    echo.
    echo [ERROR] Dependency install failed. Check the pip output above for the cause.
    goto :fail
)
echo [OK] Dependencies installed

REM --- Swap standard pygame for pygame-ce cleanly ----------------------------
echo.
echo [..] Switching pygame to pygame-ce
"%PY%" -m pip uninstall -y pygame >nul 2>nul
"%PY%" -m pip install --force-reinstall pygame-ce
if errorlevel 1 (
    echo [ERROR] Failed to install pygame-ce.
    goto :fail
)
echo [OK] pygame-ce installed

REM --- Install the project itself (makes "import funkin" work anywhere) ------
if "%SKIP_PROJECT%"=="0" (
    echo.
    echo [..] Installing the project in editable mode
    "%PY%" -m pip install -e .
    if errorlevel 1 (
        echo [WARN] Editable project install failed. The game still runs via main.py.
    ) else (
        echo [OK] Project installed in editable mode
    )
)

REM --- Verify every dependency actually imports ----------------------------
echo.
echo [..] Verifying installed dependencies
"%PY%" -c "import pygame, numpy, cv2, imageio_ffmpeg; print('pygame-ce     ', pygame.version.ver); print('numpy         ', numpy.__version__); print('opencv-python ', cv2.__version__); print('imageio-ffmpeg', imageio_ffmpeg.__version__)"
if errorlevel 1 (
    echo [ERROR] One or more dependencies failed to import.
    goto :fail
)

echo.
echo [..] Import-checking the ported modules
"%PY%" main.py --check --skip-tests
if errorlevel 1 echo [WARN] Import check reported problems; run "%PY%" main.py --check for details.

echo.
echo [..] Downloading the game assets...
"%PY%" download_assets.py
if errorlevel 1 (
    echo [ERROR] Asset download failed.
    goto :fail
)

echo.
echo ==========================================================
echo  Setup complete.
echo  Start the game with:  "%PY%" main.py
echo ==========================================================
if "%USE_VENV%"=="1" echo  The .venv\Scripts folder is now active in this window.
pause
endlocal & exit /b 0

:fail
echo.
echo Setup failed. Fix the problem above and run setup.bat again.
pause
endlocal & exit /b 1