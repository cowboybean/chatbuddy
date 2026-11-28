@echo off
setlocal
cd /d "%~dp0frontend"

if not exist "node_modules" (
  echo [INFO] Installing frontend dependencies ...
  call npm install
)

echo [INFO] Vite dev server on http://127.0.0.1:5173
echo [INFO] /api proxied to http://127.0.0.1:8000
call npm run dev -- --host 127.0.0.1 --port 5173
endlocal
