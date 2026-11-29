@echo off
setlocal
cd /d "%~dp0"

set "PY=python"
%PY% --version >nul 2>&1
if errorlevel 1 set "PY=py -3"
%PY% --version >nul 2>&1
if not errorlevel 1 (
  %PY% api\haoyuan_engine.py stop
  if not errorlevel 1 exit /b 0
)

echo [HaoYuan] Engine stop failed; falling back to port cleanup...
set "PORTS=8030 8130"
for /f "usebackq delims=" %%v in (`powershell -NoProfile -Command "try { if (Test-Path -LiteralPath 'api\data\runtime.json') { $r = Get-Content -Raw -LiteralPath 'api\data\runtime.json' -ErrorAction Stop | ConvertFrom-Json; @($r.api_port, $r.web_port) | Where-Object { $_ -gt 0 } } } catch { }"`) do call set "PORTS=%%PORTS%% %%v"
for %%p in (%PORTS%) do (
  for /f "tokens=5" %%a in ('netstat -ano ^| findstr ":%%p " ^| findstr LISTENING') do (
    echo [HaoYuan] Stopping PID %%a ^(port %%p^)
    taskkill /F /PID %%a >nul 2>&1
  )
)
echo [HaoYuan] Stopped.
exit /b 0
