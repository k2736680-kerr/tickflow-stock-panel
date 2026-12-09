# 看门狗：3018 没在监听就拉起后端；供计划任务每 5 分钟调一次。
# 用法：
#   powershell -NoProfile -ExecutionPolicy Bypass -File scripts\watchdog.ps1
#   powershell ... -File scripts\watchdog.ps1 -Quiet     # 只在真重启时写日志

param([int]$Port = 3018, [switch]$Quiet)

$ErrorActionPreference = 'Stop'
$Root = Split-Path -Parent $PSScriptRoot
$Entry = Join-Path $Root 'scripts\backend_headless.ps1'
$LogDir = Join-Path $Root 'data\logs'
New-Item -ItemType Directory -Force -Path $LogDir | Out-Null
$log = Join-Path $LogDir 'watchdog.log'
$ps = 'C:\Windows\System32\WindowsPowerShell\v1.0\powershell.exe'

function Write-Log($msg) {
    $line = "{0} {1}" -f (Get-Date -Format 'yyyy-MM-dd HH:mm:ss'), $msg
    Add-Content -Path $log -Value $line -Encoding utf8
    if (-not $Quiet) { Write-Host $line }
}

$listen = Get-NetTCPConnection -State Listen -LocalPort $Port -ErrorAction SilentlyContinue
if ($listen) {
    if (-not $Quiet) { Write-Host "UP (pid=$($listen[0].OwningProcess))" }
    exit 0
}

if (-not (Test-Path $Entry)) { Write-Log "FATAL 找不到 $Entry"; exit 1 }
Write-Log "DOWN -> 拉起后端"
Start-Process -FilePath $ps -ArgumentList @(
    '-NoProfile', '-WindowStyle', 'Hidden', '-ExecutionPolicy', 'Bypass', '-File', $Entry, '-Port', "$Port"
) -WindowStyle Hidden

for ($i = 0; $i -lt 50; $i++) {
    Start-Sleep -Seconds 2
    $l = Get-NetTCPConnection -State Listen -LocalPort $Port -ErrorAction SilentlyContinue
    if ($l) {
        Write-Log "OK 已恢复 pid=$($l[0].OwningProcess)（等待 $($i * 2) 秒）"
        exit 0
    }
}
Write-Log "FAIL 90 秒内未起来，看 data\logs\backend-headless.err.log"
exit 1