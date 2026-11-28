@echo off
setlocal
cd /d "%~dp0"

set "OLLAMA_HOST=127.0.0.1:11434"
set "OLLAMA_MODELS=%~dp0models"
set "MODEL=qwen2.5:7b-instruct-q4_K_M"

where ollama >nul 2>nul
if errorlevel 1 (
  echo [ERROR] ollama is not installed or not in PATH.
  echo Install from https://ollama.com/download first.
  pause
  exit /b 1
)

echo [INFO] Pulling %MODEL% (7B, Q4_K_M, about 4.7 GB) ...
echo [INFO] Fallback: ollama pull qwen2.5:7b   (default tag is also Q4_K_M)
ollama pull %MODEL%
if errorlevel 1 (
  echo [WARN] Tag not found, falling back to qwen2.5:7b ...
  ollama pull qwen2.5:7b
)
echo [DONE] Verify with: ollama list
endlocal
