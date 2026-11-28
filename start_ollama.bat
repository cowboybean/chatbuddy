@echo off
setlocal
cd /d "%~dp0"

set "OLLAMA_HOST=127.0.0.1:11434"
set "OLLAMA_MODELS=%~dp0models"
set "OLLAMA_NUM_PARALLEL=1"
set "OLLAMA_MAX_LOADED_MODELS=1"
if not exist "%OLLAMA_MODELS%" mkdir "%OLLAMA_MODELS%"

set "OLLAMA_EXE="
if exist "%~dp0tools\ollama\ollama.exe" set "OLLAMA_EXE=%~dp0tools\ollama\ollama.exe"
if not defined OLLAMA_EXE (
  for /f "delims=" %%i in ('where ollama 2^>nul') do if not defined OLLAMA_EXE set "OLLAMA_EXE=%%i"
)
if not defined OLLAMA_EXE (
  echo [ERROR] Ollama not found. Run setup_ollama.bat first.
  echo         Portable binary expected at tools\ollama\ollama.exe
  pause
  exit /b 1
)

echo [INFO] Ollama binary    : %OLLAMA_EXE%
echo [INFO] Ollama host      : %OLLAMA_HOST%
echo [INFO] Models directory : %OLLAMA_MODELS%
echo [INFO] Models live in the PROJECT folder, NOT on C: drive.
echo [INFO] Starting ollama serve ... ^(keep this window open^)
"%OLLAMA_EXE%" serve
endlocal
