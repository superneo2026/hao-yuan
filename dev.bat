@echo off
setlocal
cd /d "%~dp0"

set "PY=python"
%PY% --version >nul 2>&1
if errorlevel 1 set "PY=py -3"
%PY% --version >nul 2>&1
if errorlevel 1 (
  echo [HaoYuan] Python 3.10+ not found. Install Python and retry.
  exit /b 1
)

if not exist "web\node_modules" (
  echo [HaoYuan] Installing frontend dependencies...
  pushd web
  call npm install --no-audit --no-fund
  popd
)

start "HaoYuan Engine" cmd /k "%PY% api\haoyuan_engine.py serve --no-open --no-web"

set "APIPORT="
for /f "usebackq delims=" %%v in (`powershell -NoProfile -Command "$p=$null; for($i=0;$i -lt 120 -and -not $p;$i++){ Start-Sleep -Milliseconds 500; try{ if(Test-Path -LiteralPath 'api\data\runtime.json'){ $p=[int](Get-Content -Raw -LiteralPath 'api\data\runtime.json' -ErrorAction Stop | ConvertFrom-Json).api_port } }catch{} }; if($p){$p}else{8030}"`) do set "APIPORT=%%v"
echo [HaoYuan] API port: %APIPORT%

cd web
set "HAOYUAN_API_PORT=%APIPORT%"
call npm run dev
