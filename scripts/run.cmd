@echo off
rem 双击本文件即可启动 DocMind 并看到诊断输出（"双击 exe 没反应"时用这个）。
rem 日志位置：%LOCALAPPDATA%\DocMind\logs\
setlocal
cd /d "%~dp0.."
powershell -NoProfile -ExecutionPolicy Bypass -File "scripts\run.ps1"
echo.
pause
