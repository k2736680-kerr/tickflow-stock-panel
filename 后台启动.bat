@echo off
chcp 65001 >nul
cd /d "%~dp0"
title TickFlow 后台
REM 双击本文件 = 无窗口启动后台（只用后端，自带前端 dist）
REM 关掉「后台窗口」或注销/重启 才会停；日志在 data\logs\
echo 正在后台启动 TickFlow（面板 http://127.0.0.1:3018）...
start "" /b "C:\Windows\System32\WindowsPowerShell\v1.0\powershell.exe" -NoProfile -WindowStyle Hidden -ExecutionPolicy Bypass -File "%~dp0scripts\backend_headless.ps1" -Port 3018
timeout /t 3 >nul
echo 已发起启动，约 60 秒后可用。查看是否在跑：
echo   powershell -NoProfile -ExecutionPolicy Bypass -File scripts\install-autostart.ps1 -Status
pause