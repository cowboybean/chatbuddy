@echo off
chcp 65001 >nul
cd /d "%~dp0"
echo [chatbuddy] starting, please wait ...
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0runtime\start.ps1"
echo.
pause
