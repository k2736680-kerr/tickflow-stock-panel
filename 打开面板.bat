@echo off
chcp 65001 >nul
cd /d "%~dp0"
title TickFlow 打开面板
echo 检查后台是否在跑（没跑会自动拉起，最多等 90 秒）...
"C:\Windows\System32\WindowsPowerShell\v1.0\powershell.exe" -NoProfile -ExecutionPolicy Bypass -File "%~dp0scripts\watchdog.ps1"
echo.
echo 打开面板 http://127.0.0.1:3018
start "" "http://127.0.0.1:3018"
timeout /t 2 >nul