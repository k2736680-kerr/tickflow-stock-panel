@echo off
rem 供计划任务调用：静默检查 3018，挂了就拉起（日志 data\logs\watchdog.log）
"C:\Windows\System32\WindowsPowerShell\v1.0\powershell.exe" -NoProfile -WindowStyle Hidden -ExecutionPolicy Bypass -File "%~dp0watchdog.ps1" -Quiet
exit /b 0