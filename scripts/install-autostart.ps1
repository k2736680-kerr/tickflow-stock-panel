# 开机/登录自启：无窗口常驻后端（盘后 15:30 的 daily_pipeline 才会跑）
#
# 安装（不需要管理员）：
#   powershell -NoProfile -ExecutionPolicy Bypass -File scripts\install-autostart.ps1
# 卸载：
#   powershell -NoProfile -ExecutionPolicy Bypass -File scripts\install-autostart.ps1 -Uninstall
# 看是否已装：
#   powershell -NoProfile -ExecutionPolicy Bypass -File scripts\install-autostart.ps1 -Status
#
# 用 HKCU\...\Run（只对当前用户、登录即启），不写系统服务、不动计划任务。

param(
    [switch]$Uninstall,
    [switch]$Status,
    [int]$Port = 3018
)

$ErrorActionPreference = 'Stop'
$Root = Split-Path -Parent $PSScriptRoot
$Entry = Join-Path $Root 'scripts\backend_headless.ps1'
$RunKey = 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Run'
$Name = 'TickFlowBackend'

# 用绝对路径，避免 PATH 里没有 powershell.exe 时静默失败
$PsExe = 'C:\Windows\System32\WindowsPowerShell\v1.0\powershell.exe'
if (-not (Test-Path $PsExe)) {
    $PsExe = (Get-Command pwsh -ErrorAction SilentlyContinue).Source
}
if (-not $PsExe) { throw '找不到 powershell.exe / pwsh.exe' }
$Value = "`"$PsExe`" -NoProfile -WindowStyle Hidden -ExecutionPolicy Bypass -File `"$Entry`" -Port $Port"

if ($Status) {
    $cur = (Get-ItemProperty -Path $RunKey -Name $Name -ErrorAction SilentlyContinue).$Name
    if ($cur) { Write-Host "已安装:`n  $cur" } else { Write-Host '未安装（登录不会自动启动后端）' }
    $listen = Get-NetTCPConnection -State Listen -LocalPort $Port -ErrorAction SilentlyContinue
    Write-Host ("端口 {0}: {1}" -f $Port, $(if ($listen) { '正在监听' } else { '无进程' }))
    exit 0
}

if ($Uninstall) {
    Remove-ItemProperty -Path $RunKey -Name $Name -ErrorAction SilentlyContinue
    Write-Host '已移除自启项（当前正在跑的进程不受影响）'
    exit 0
}

if (-not (Test-Path $Entry)) { throw "找不到 $Entry" }
New-ItemProperty -Path $RunKey -Name $Name -Value $Value -PropertyType String -Force | Out-Null
Write-Host "已安装自启：登录后隐藏启动后端 http://127.0.0.1:$Port （日志 data\logs\backend-headless.log）"
Write-Host '想立刻生效就手动跑一次：'
Write-Host "  powershell -NoProfile -WindowStyle Hidden -File `"$Entry`""
