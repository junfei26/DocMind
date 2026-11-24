#!/usr/bin/env powershell
# P0-3 验收：DOCMIND_STRICT_SIDECAR=1 下启动应用，必须
#   1) 引擎来源是打包的 docmind-sidecar.exe（不允许回退 python -m docmind）
#   2) 45s 内「引擎就绪」
#   3) app.log 无 ERROR
#   4) 关窗后主进程退出，且没有孤儿 docmind-sidecar 进程
# 任何一条不满足 → 退出码 1（AGENTS.md §9-14）。
[CmdletBinding()]
param(
    [int]$ReadySeconds = 45
)

$ErrorActionPreference = 'Continue'
$root = Split-Path -Parent $PSScriptRoot
Set-Location $root
. (Join-Path $PSScriptRoot 'env.ps1')

$script:failed = @()

function Assert-True {
    param([bool]$Condition, [string]$Message)
    if ($Condition) {
        Write-Host "  [OK]   $Message" -ForegroundColor Green
    }
    else {
        Write-Host "  [FAIL] $Message" -ForegroundColor Red
        $script:failed += $Message
    }
}

$exe = Join-Path $root 'build\bin\DocMind.exe'
if (-not (Test-Path $exe)) {
    Write-Host "未找到 $exe，请先执行 wails build" -ForegroundColor Red
    exit 1
}

$env:DOCMIND_STRICT_SIDECAR = '1'
$env:DOCMIND_DEV = '1'
$env:DOCMIND_HOME = Join-Path $root '.cache\strict-smoke'
Remove-Item -Recurse -Force $env:DOCMIND_HOME -ErrorAction SilentlyContinue
New-Item -ItemType Directory -Force -Path $env:DOCMIND_HOME | Out-Null

$appOut = Join-Path $root '.cache\strict-app.out'
$appErr = Join-Path $root '.cache\strict-app.err'
$proc = Start-Process -FilePath $exe -PassThru `
    -RedirectStandardOutput $appOut -RedirectStandardError $appErr

$log = Join-Path $env:DOCMIND_HOME 'logs\app.log'
$deadline = $ReadySeconds * 2
$ready = $false
for ($i = 0; $i -lt $deadline; $i++) {
    if ((Test-Path $log) -and ((Get-Content $log -Raw -Encoding utf8) -match '引擎就绪')) {
        $ready = $true
        break
    }
    if ($proc.HasExited) { break }
    Start-Sleep -Milliseconds 500
}

Write-Host "=== strict 模式验收（数据目录 $($env:DOCMIND_HOME)）" -ForegroundColor Cyan
$raw = if (Test-Path $log) { Get-Content $log -Raw -Encoding utf8 } else { '' }
$launchLine = Get-Content $log -Encoding utf8 -ErrorAction SilentlyContinue |
    Where-Object { $_ -match '已拉起引擎' } | Select-Object -Last 1

Assert-True $ready "$ReadySeconds 秒内「引擎就绪」"
# 实际日志形如 {"exe":"docmind-sidecar.exe","port":8765,"mode":"exe"}
Assert-True ($raw -match '"exe":"docmind-sidecar\.exe"') '引擎来源是打包的 docmind-sidecar.exe'
Assert-True ($raw -match '"mode":"exe"') 'strict 模式生效（mode=exe）'
Assert-True (-not ($raw -match '"mode":"python"')) '没有回退到 python -m docmind'
Assert-True (-not ($raw -match '"level":"ERROR"')) 'app.log 无 ERROR'
if ($launchLine) { Write-Host "  拉起日志: $launchLine" -ForegroundColor DarkGray }

$null = $proc.CloseMainWindow()
Start-Sleep -Seconds 3
if (-not $proc.HasExited) { Stop-Process -Id $proc.Id -Force }
Start-Sleep -Milliseconds 500
Assert-True $proc.HasExited '主进程已退出'

$orphans = @(Get-Process docmind-sidecar -ErrorAction SilentlyContinue)
Assert-True ($orphans.Count -eq 0) "没有孤儿 docmind-sidecar 进程（实际 $($orphans.Count) 个）"
if ($orphans.Count -gt 0) {
    $orphans | ForEach-Object { Stop-Process -Id $_.Id -Force -ErrorAction SilentlyContinue }
}

Write-Host ''
if ($script:failed.Count -gt 0) {
    Write-Host "STRICT CHECK FAILED（$($script:failed.Count) 项）" -ForegroundColor Red
    if (Test-Path $appErr) {
        Write-Host '--- stderr 尾部 ---' -ForegroundColor DarkGray
        Get-Content $appErr -Encoding utf8 | Select-Object -Last 10
    }
    exit 1
}

Write-Host 'STRICT CHECK OK' -ForegroundColor Green
exit 0
