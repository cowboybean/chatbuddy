@echo off
setlocal
cd /d "%~dp0"

set "OLLAMA_HOST=127.0.0.1:11434"
set "OLLAMA_MODELS=%~dp0models"
set "MODEL=qwen2.5:7b-instruct-q4_K_M"
if not exist "%OLLAMA_MODELS%" mkdir "%OLLAMA_MODELS%"

set "OLLAMA_EXE="
if exist "%~dp0tools\ollama\ollama.exe" set "OLLAMA_EXE=%~dp0tools\ollama\ollama.exe"
if not defined OLLAMA_EXE (
  for /f "delims=" %%i in ('where ollama 2^>nul') do if not defined OLLAMA_EXE set "OLLAMA_EXE=%%i"
)
if not defined OLLAMA_EXE (
  echo [ERROR] Ollama not found. Run setup_ollama.bat first.
  pause
  exit /b 1
)

echo [INFO] Models directory : %OLLAMA_MODELS%
echo [INFO] Pulling %MODEL% ^(7B, Q4_K_M, about 4.7 GB^) into the PROJECT folder ...
"%OLLAMA_EXE%" pull %MODEL%
if errorlevel 1 (
  echo [WARN] Tag not found, falling back to qwen2.5:7b ...
  "%OLLAMA_EXE%" pull qwen2.5:7b
)
echo [DONE] Verify with: "%OLLAMA_EXE%" list
endlocal
