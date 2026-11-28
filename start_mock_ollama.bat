@echo off
setlocal
cd /d "%~dp0"

echo [INFO] Starting MOCK Ollama on 127.0.0.1:11434
echo [INFO] For M1 interface regression only - NOT real inference.
"backend\.venv\Scripts\python.exe" "backend\scripts\mock_ollama.py"
endlocal
