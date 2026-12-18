@echo off
setlocal
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
    echo [L4D2 Mod Manager] Creating virtual environment...
    py -3 -m venv .venv 2>nul
    if errorlevel 1 python -m venv .venv
    if not exist ".venv\Scripts\python.exe" (
        echo Python 3.10+ is required. Please install Python and retry.
        pause
        exit /b 1
    )
)
".venv\Scripts\python.exe" -c "import PySide6, PIL, srctools, imageio_ffmpeg" 2>nul
if errorlevel 1 (
    echo [L4D2 Mod Manager] Installing/updating viewer and GUI dependencies...
    ".venv\Scripts\python.exe" -m pip install --upgrade pip
    ".venv\Scripts\python.exe" -m pip install -r requirements.txt
    if errorlevel 1 (
        echo Failed to install dependencies. Check network / proxy and retry.
        pause
        exit /b 1
    )
)
".venv\Scripts\python.exe" main.py %*
endlocal
