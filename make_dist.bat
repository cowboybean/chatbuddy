@echo off
setlocal EnableDelayedExpansion
chcp 65001 >nul
cd /d "%~dp0"

set "SRC=%~dp0"
set "DIST=%SRC%dist\chatbuddy"
set "TPL=%SRC%scripts\dist"
set "PYVENV=%SRC%backend\.venv\Scripts\python.exe"
set "MANIFEST=models\manifests-v2\ollama.com\library\qwen3.6\35b-a3b-iq2m"

echo ==========================================================
echo   chatbuddy V1.7  make_dist.bat  (build distribution)
echo ==========================================================
echo.

REM ---------------- 0. preflight ----------------
if not exist "%PYVENV%" ( echo [ERROR] backend\.venv missing. Run start_backend.bat once on this dev machine. & goto :fail )
if not exist "%SRC%tools\ollama\ollama.exe" ( echo [ERROR] tools\ollama\ollama.exe missing. Run setup_ollama.bat first. & goto :fail )
if not exist "%SRC%%MANIFEST%" ( echo [ERROR] qwen3.6 manifest missing in models\. & goto :fail )
if not exist "%SRC%models\blobs\sha256-ba3a1d47a604f17ef74d913f9a9d9a2b456acc6925e7b168bfa2e6527246011c" ( echo [ERROR] qwen3.6 model blob missing. & goto :fail )
if not exist "%SRC%models\blobs\sha256-ee4357b1aa12093a3d1cdc15819d6258144bb35c30430fc33eece75ce9150acc" ( echo [ERROR] qwen3.6 config blob missing. & goto :fail )
if not exist "%SRC%models\blobs\sha256-a00920c28dfd776d75b999418d3736291dad8f7cede46bd8301cf64738460d0e" ( echo [ERROR] qwen3.6 params blob missing. & goto :fail )
where npm >nul 2>nul
if errorlevel 1 ( echo [ERROR] Node/npm not found. Needed only on the build machine. & goto :fail )
echo [OK] Preflight passed.
echo.

REM ---------------- 1. build frontend ----------------
echo [1/6] Building frontend into backend\static ...
pushd "%SRC%frontend"
if not exist "node_modules" call npm install
if errorlevel 1 ( echo [ERROR] npm install failed. & goto :fail )
call npm run build
if errorlevel 1 ( echo [ERROR] npm run build failed. & goto :fail )
popd
echo.

REM ---------------- 2. clean old output ----------------
echo [2/6] Cleaning old dist\chatbuddy ...
if exist "%DIST%" rmdir /s /q "%DIST%"
mkdir "%DIST%\backend\data" 2>nul
mkdir "%DIST%\backend\logs" 2>nul
mkdir "%DIST%\runtime\python\Lib\site-packages" 2>nul
mkdir "%DIST%\runtime\ollama" 2>nul
mkdir "%DIST%\models\blobs" 2>nul
mkdir "%DIST%\models\manifests-v2\ollama.com\library\qwen3.6" 2>nul
if not exist "%DIST%\backend" ( echo [ERROR] cannot create dist tree. & goto :fail )
echo.

REM ---------------- 3. relocatable Python runtime ----------------
echo [3/6] Assembling relocatable Python runtime ...
"%PYVENV%" -c "import os,sys;print(os.path.realpath(sys.base_prefix))" > "%TEMP%\cb_pybase.txt"
if errorlevel 1 ( echo [ERROR] cannot locate Python base_prefix. & goto :fail )
set /p PYBASE=<"%TEMP%\cb_pybase.txt"
del "%TEMP%\cb_pybase.txt" >nul 2>nul
echo     Python base: !PYBASE!
if not exist "!PYBASE!\python.exe" ( echo [ERROR] incomplete Python installation. & goto :fail )
robocopy "!PYBASE!" "%DIST%\runtime\python" /E /XD "!PYBASE!\Lib\site-packages" "!PYBASE!\Lib\test" "!PYBASE!\Scripts" "!PYBASE!\include" "!PYBASE!\libs" "!PYBASE!\Doc" /XF *.pyc /NFL /NDL /NJH /NJS /NP >nul
if errorlevel 8 ( echo [ERROR] copying Python runtime failed. & goto :fail )
robocopy "%SRC%backend\.venv\Lib\site-packages" "%DIST%\runtime\python\Lib\site-packages" /E /XF *.pyc /NFL /NDL /NJH /NJS /NP >nul
if errorlevel 8 ( echo [ERROR] copying Python dependencies failed. & goto :fail )
echo.

REM ---------------- 4. portable Ollama ----------------
echo [4/6] Copying portable Ollama (about 2.3 GB) ...
robocopy "%SRC%tools\ollama" "%DIST%\runtime\ollama" /E /NFL /NDL /NJH /NJS /NP >nul
if errorlevel 8 ( echo [ERROR] copying Ollama failed. & goto :fail )
echo.

REM ---------------- 5. backend, model, launcher ----------------
echo [5/6] Copying backend, qwen3.6 model and launcher (about 11.7 GB) ...
robocopy "%SRC%backend\app" "%DIST%\backend\app" /E /XD __pycache__ /XF *.pyc /NFL /NDL /NJH /NJS /NP >nul
if errorlevel 8 ( echo [ERROR] copying backend app failed. & goto :fail )
robocopy "%SRC%backend\static" "%DIST%\backend\static" /E /NFL /NDL /NJH /NJS /NP >nul
if errorlevel 8 ( echo [ERROR] copying static failed. & goto :fail )

> "%DIST%\backend\.env" echo APP_VERSION=1.7.0
>> "%DIST%\backend\.env" echo APP_HOST=127.0.0.1
>> "%DIST%\backend\.env" echo APP_PORT=8000
>> "%DIST%\backend\.env" echo APP_DEBUG=false
>> "%DIST%\backend\.env" echo API_PREFIX=/api/v1
>> "%DIST%\backend\.env" echo STATIC_DIR=static
>> "%DIST%\backend\.env" echo DATA_DIR=data
>> "%DIST%\backend\.env" echo DB_PATH=data/chatbuddy.db
>> "%DIST%\backend\.env" echo LOG_DIR=logs
>> "%DIST%\backend\.env" echo OLLAMA_BASE_URL=http://127.0.0.1:11434
>> "%DIST%\backend\.env" echo OLLAMA_MODEL=qwen3.6:35b-a3b-iq2m
>> "%DIST%\backend\.env" echo OLLAMA_NUM_CTX=4096
>> "%DIST%\backend\.env" echo OLLAMA_KEEP_ALIVE=5m
>> "%DIST%\backend\.env" echo OLLAMA_PRELOAD_ON_STARTUP=true
>> "%DIST%\backend\.env" echo OLLAMA_THINK=false
>> "%DIST%\backend\.env" echo TASK_TIMEOUT_SECONDS=300
>> "%DIST%\backend\.env" echo LOCK_BUSY_HTTP_STATUS=423
>> "%DIST%\backend\.env" echo TOOLS_ENABLED=true
>> "%DIST%\backend\.env" echo TOOL_MAX_ROUNDS=2
>> "%DIST%\backend\.env" echo TOOL_TIMEOUT_SECONDS=5
>> "%DIST%\backend\.env" echo TOOL_RESULT_MAX_CHARS=500
>> "%DIST%\backend\.env" echo TOOL_PROMPT_MAX_CHARS=800
>> "%DIST%\backend\.env" echo TOOL_NETWORK_ENABLED=false
>> "%DIST%\backend\.env" echo SCRIPT_MAX_TOKENS=900
>> "%DIST%\backend\.env" echo SCRIPT_SUMMARY_MESSAGES=12
>> "%DIST%\backend\.env" echo SCRIPT_MAX_STAGE_ROUNDS=8
>> "%DIST%\backend\.env" echo SCRIPT_MAX_STAGES=8
>> "%DIST%\backend\.env" echo SCRIPT_MAX_ROLES=8
>> "%DIST%\backend\.env" echo SCRIPT_MAX_CLUES=24
>> "%DIST%\backend\.env" echo SCRIPT_MAX_ENDINGS=6
>> "%DIST%\backend\.env" echo SCRIPT_OPTION_COUNT=2
>> "%DIST%\backend\.env" echo SCRIPT_MAX_IMPORT_BYTES=262144
>> "%DIST%\backend\.env" echo LOG_LEVEL=INFO

copy /y "%SRC%models\blobs\sha256-ba3a1d47a604f17ef74d913f9a9d9a2b456acc6925e7b168bfa2e6527246011c" "%DIST%\models\blobs\" >nul
if errorlevel 1 ( echo [ERROR] copying model blob failed. & goto :fail )
copy /y "%SRC%models\blobs\sha256-ee4357b1aa12093a3d1cdc15819d6258144bb35c30430fc33eece75ce9150acc" "%DIST%\models\blobs\" >nul
copy /y "%SRC%models\blobs\sha256-a00920c28dfd776d75b999418d3736291dad8f7cede46bd8301cf64738460d0e" "%DIST%\models\blobs\" >nul
copy /y "%SRC%%MANIFEST%" "%DIST%\%MANIFEST%" >nul
if errorlevel 1 ( echo [ERROR] copying model manifest failed. & goto :fail )

copy /y "%TPL%\run.bat" "%DIST%\run.bat" >nul
copy /y "%TPL%\stop.bat" "%DIST%\stop.bat" >nul
copy /y "%TPL%\start.ps1" "%DIST%\runtime\start.ps1" >nul
copy /y "%TPL%\stop.ps1" "%DIST%\runtime\stop.ps1" >nul
copy /y "%TPL%\USER_GUIDE.md" "%DIST%\USER_GUIDE.md" >nul
copy /y "%TPL%\USER_GUIDE.md" "%DIST%\使用说明.md" >nul 2>nul
echo.

REM ---------------- 6. verify ----------------
echo [6/6] Verifying package ...
"%DIST%\runtime\python\python.exe" -c "import fastapi,uvicorn,httpx,pydantic,aiosqlite,loguru,dotenv;print('     bundled Python: dependencies OK')"
if errorlevel 1 ( echo [ERROR] bundled Python cannot import backend dependencies. & goto :fail )
for %%F in ("%DIST%\runtime\ollama\ollama.exe" "%DIST%\backend\static\index.html" "%DIST%\models\blobs\sha256-ba3a1d47a604f17ef74d913f9a9d9a2b456acc6925e7b168bfa2e6527246011c" "%DIST%\%MANIFEST%" "%DIST%\run.bat" "%DIST%\runtime\start.ps1") do (
  if not exist %%F ( echo [ERROR] missing: %%F & goto :fail )
)
powershell -NoProfile -Command "$s=(Get-ChildItem '%DIST%' -Recurse -File -ErrorAction SilentlyContinue | Measure-Object -Property Length -Sum).Sum; Write-Host ('     Package size: {0:N2} GB' -f ($s/1GB))"
echo.
echo [OK] Distribution package ready:
echo      %DIST%
echo.
echo Next: copy the whole "chatbuddy" folder to another Windows PC,
echo       extract it, then double-click run.bat. See docs/ for notes.
goto :done

:fail
echo.
echo [FAILED] Build aborted. Fix the issue above and run make_dist.bat again.
endlocal
exit /b 1

:done
endlocal
exit /b 0
