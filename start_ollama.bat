@echo off
setlocal
cd /d "%~dp0"

set "OLLAMA_HOST=127.0.0.1:11434"
set "OLLAMA_MODELS=%~dp0models"
set "OLLAMA_NUM_PARALLEL=1"
set "OLLAMA_MAX_LOADED_MODELS=1"

where ollama >nul 2>nul
if errorlevel 1 (
  echo [ERROR] ollama is not installed or not in PATH.
  echo Install from https://ollama.com/download , then run pull_model.bat
  pause
  exit /b 1
)

echo [INFO] Ollama host      : %OLLAMA_HOST%
echo [INFO] Models directory : %OLLAMA_MODELS%
echo [INFO] Starting ollama serve ... (keep this window open)
ollama serve
endlocal
