@echo off
setlocal
cd /d "%~dp0"

set "OLLAMA_HOST=127.0.0.1:11434"
set "OLLAMA_MODELS=%~dp0models"
set "MODEL=qwen3.6:35b-a3b-iq2m"
set "MODELFILE=%~dp0Modelfile.qwen36"
set "GGUF=%~dp0models\qwen\Qwen3.6-35B-A3B-Uncensored-HauhauCS-Aggressive-IQ2_M.gguf"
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
if not exist "%GGUF%" (
  echo [ERROR] Local GGUF not found: %GGUF%
  pause
  exit /b 1
)
if not exist "%MODELFILE%" (
  echo [ERROR] Modelfile not found: %MODELFILE%
  pause
  exit /b 1
)

echo [INFO] Models directory : %OLLAMA_MODELS%
echo [INFO] Source GGUF      : %GGUF%
echo [INFO] Importing as     : %MODEL%
echo [INFO] NOTE: start_ollama.bat must be running in another window first.
"%OLLAMA_EXE%" create %MODEL% -f "%MODELFILE%"
if errorlevel 1 (
  echo [ERROR] Import failed. Make sure Ollama server is running (start_ollama.bat).
  pause
  exit /b 1
)
echo [DONE] Verify with: "%OLLAMA_EXE%" list
echo [NOTE] Rollback: set OLLAMA_MODEL=qwen2.5:7b-instruct-q4_K_M in backend\.env
endlocal
