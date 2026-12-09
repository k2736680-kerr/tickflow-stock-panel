@echo off
chcp 65001 >nul
cd /d "%~dp0"
title TickFlow 实时日志（关窗口不影响后端）
echo 实时日志：data\logs\backend-headless.err.log
echo 管道 / E1 记账 / 实时行情 都在这里；Ctrl+C 或关窗口只是不看，不停后端。
echo.
"C:\Windows\System32\WindowsPowerShell\v1.0\powershell.exe" -NoProfile -ExecutionPolicy Bypass -Command "Get-Content 'data\logs\backend-headless.err.log' -Wait -Tail 60 -Encoding utf8"
pause