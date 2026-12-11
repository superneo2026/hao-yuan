@echo off
setlocal
cd /d "%~dp0.."

set "PY=python"
%PY% --version >nul 2>&1
if errorlevel 1 set "PY=py -3"
%PY% --version >nul 2>&1
if errorlevel 1 (
  echo [HaoYuan] Python 3.10+ not found. Install Python and retry.
  exit /b 1
)

echo [HaoYuan] Restarting the unified engine...
%PY% api\haoyuan_engine.py serve --restart --detach %*
exit /b %errorlevel%
