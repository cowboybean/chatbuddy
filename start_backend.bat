@echo off
setlocal
cd /d "%~dp0backend"

if not exist ".venv\Scripts\python.exe" (
  echo [INFO] Creating Python venv in backend\.venv ...
  python -m venv .venv
)

if not exist ".venv\Scripts\uvicorn.exe" (
  echo [INFO] Installing backend dependencies from requirements.txt ...
  ".venv\Scripts\python.exe" -m pip install --upgrade pip
  ".venv\Scripts\python.exe" -m pip install -r requirements.txt
)

echo [INFO] Backend listening on http://127.0.0.1:8000
echo [INFO] API base: http://127.0.0.1:8000/api/v1
".venv\Scripts\python.exe" -m uvicorn app.main:app --host 127.0.0.1 --port 8000
endlocal
