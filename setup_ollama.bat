@echo off
setlocal
cd /d "%~dp0"

set "ROOT=%~dp0"
set "ZIP=%ROOT%tools\ollama-windows-amd64.zip"
set "DEST=%ROOT%tools\ollama"

if exist "%DEST%\ollama.exe" (
  echo [OK] Portable Ollama already present: %DEST%\ollama.exe
  goto :done
)

if not exist "%ZIP%" (
  echo [INFO] Official Windows zip not found at:
  echo   %ZIP%
  echo [INFO] Download it from:
  echo   https://github.com/ollama/ollama/releases/latest/download/ollama-windows-amd64.zip
  echo [INFO] Keep the zip inside the project folder. Do NOT run OllamaSetup.exe
  echo        ^(that installs to C: drive^). This project keeps everything portable.
  goto :fallback
)

echo [INFO] Extracting portable Ollama into the project folder ...
powershell -NoProfile -Command "Expand-Archive -LiteralPath '%ZIP%' -DestinationPath '%DEST%' -Force"
if exist "%DEST%\ollama.exe" (
  echo [OK] Portable Ollama ready: %DEST%\ollama.exe
  goto :done
)
echo [WARN] ollama.exe not found after extraction, check the zip layout.

:fallback
where ollama >nul 2>nul
if errorlevel 1 (
  echo [WARN] No Ollama available yet; start_ollama.bat will refuse to start.
) else (
  echo [INFO] A system-wide Ollama exists; start_ollama.bat will reuse its binary,
  echo        but models STILL go to the project folder via OLLAMA_MODELS.
)

:done
if not exist "%ROOT%models" mkdir "%ROOT%models"
echo [INFO] Models directory: %ROOT%models
echo [INFO] Nothing is installed on C: drive by this script.
endlocal
