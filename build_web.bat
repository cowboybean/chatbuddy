@echo off
setlocal
cd /d "%~dp0frontend"

if not exist "node_modules" (
  echo [INFO] Installing frontend dependencies ...
  call npm install
)

echo [INFO] Building frontend into ..\backend\static ...
call npm run build
if errorlevel 1 (
  echo [ERROR] Frontend build failed.
  pause
  exit /b 1
)
echo [DONE] Static files are served by backend at http://127.0.0.1:8000/
endlocal
