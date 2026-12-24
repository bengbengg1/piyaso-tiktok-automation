@echo off
setlocal
pushd "%~dp0" || exit /b 1
set "PUBLISH_ENABLED=false"
set "PYTHONUTF8=1"
if not exist ".venv\Scripts\python.exe" py -3.12 -m venv .venv
if not exist ".venv\Scripts\python.exe" "%LocalAppData%\Programs\Python\Python312\python.exe" -m venv .venv
".venv\Scripts\python.exe" -m pip install --only-binary=:all: -r requirements-tiktok.txt || goto end
".venv\Scripts\python.exe" -m playwright install chromium || goto end
".venv\Scripts\python.exe" studio_preview.py
:end
pause
