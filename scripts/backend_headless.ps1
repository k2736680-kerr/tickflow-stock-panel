# 无窗口常驻后端（供开机自启 / 后台使用）
# 用法：
#   powershell -NoProfile -WindowStyle Hidden -File scripts\backend_headless.ps1
#   powershell -NoProfile -ExecutionPolicy Bypass -File scripts\backend_headless.ps1 -Port 3018
#
# 与 启动.bat 的区别：不弹窗口、不带 --reload、不启前端；后端自带前端 dist，访问 http://127.0.0.1:3018 即面板。
# 日志：data\logs\backend-headless.log（标准输出）、backend-headless.err.log（uvicorn/异常）。
# 进程在，盘后 15:30 的 daily_pipeline 才会跑（含 E1 自动记账）。

param([int]$Port = 3018)

$ErrorActionPreference = 'Stop'
$Root = Split-Path -Parent $PSScriptRoot
$BackendDir = Join-Path $Root 'backend'
$Python = Join-Path $BackendDir '.venv\Scripts\python.exe'
if (-not (Test-Path $Python)) { throw "找不到虚拟环境 python：$Python" }

$LogDir = Join-Path $Root 'data\logs'
New-Item -ItemType Directory -Force -Path $LogDir | Out-Null
$outLog = Join-Path $LogDir 'backend-headless.log'
$errLog = Join-Path $LogDir 'backend-headless.err.log'

$envFile = Join-Path $Root '.env'
$argv = @('-m', 'uvicorn', 'app.main:app')
if (Test-Path $envFile) { $argv += @('--env-file', $envFile) }
$argv += @('--host', '127.0.0.1', '--port', "$Port")

# 用 Start-Process 而不是直接调用：ps5.1 会把 uvicorn 的 stderr 当 NativeCommandError，
# 配合 ErrorActionPreference=Stop 会中途退出（表现为“启动即消失、日志 0 字节”）。
$p = Start-Process -FilePath $Python -ArgumentList $argv -WorkingDirectory $BackendDir `
    -RedirectStandardOutput $outLog -RedirectStandardError $errLog `
    -WindowStyle Hidden -PassThru
$p.WaitForExit()
exit $p.ExitCode
