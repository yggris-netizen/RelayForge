@echo off
cd /d "C:\Projects\RelayForge"
set "PY_EXE=C:\Projects\RelayForge\.venv-1\Scripts\python.exe"
if not exist "%PY_EXE%" set "PY_EXE=C:\Projects\RelayForge\.venv\Scripts\python.exe"
if not exist "%PY_EXE%" set "PY_EXE=py -3"
start "RelayForge Dashboard" "%PY_EXE%" "C:\Projects\RelayForge\core\dashboard.py" --root "C:\Projects\RelayForge" --host 127.0.0.1 --port 8765
timeout /t 2 /nobreak >nul
start "" "http://127.0.0.1:8765/?lang=ru"