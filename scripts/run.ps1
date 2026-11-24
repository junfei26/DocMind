#!/usr/bin/env powershell
# 启动应用并把诊断信息直接打出来（"双击没反应"时先用这个）。
[CmdletBinding()]
param(
    [int]$WaitSeconds = 8,
    [switch]$CheckOnly
)

$ErrorActionPreference = 'Continue'
$root = Split-Path -Parent $PSScriptRoot
$exe = Join-Path $root 'build\bin\DocMind.exe'
$exeDir = Split-Path $exe

if (-not (Test-Path $exe)) {
    Write-Host "未找到 $exe，请先执行 wails build" -ForegroundColor Yellow
    exit 1
}

# 候选数据目录：应用可能因为权限回退到别处（顺序与 preflight.go 一致）
$logDirs = @(
    (Join-Path $env:LOCALAPPDATA 'DocMind\logs'),
    (Join-Path $env:TEMP 'DocMind\logs'),
    (Join-Path $exeDir 'DocMind-data\logs'),
    $exeDir
) | Where-Object { $_ -and (Test-Path $_) }

# ---- 1) 自检：不创建窗口，只报告环境事实 ----
Write-Host '=== 自检（不弹窗口）===' -ForegroundColor Cyan
& $exe --self-check
$report = Join-Path $exeDir 'docmind-selfcheck.txt'
if (Test-Path $report) {
    Write-Host '--- 自检报告 ---' -ForegroundColor DarkGray
    Get-Content $report -Encoding utf8
}
if ($CheckOnly) { exit 0 }

# ---- 2) 真正启动 ----
$out = Join-Path $root '.cache\run.out'
$err = Join-Path $root '.cache\run.err'
Remove-Item $out, $err -ErrorAction SilentlyContinue

Write-Host ''
Write-Host "=== 启动 $exe" -ForegroundColor Cyan
$p = Start-Process -FilePath $exe -PassThru -RedirectStandardOutput $out -RedirectStandardError $err
Start-Sleep -Seconds $WaitSeconds

if (-not $p.HasExited) {
    Write-Host "进程仍在运行（pid = $($p.Id)），窗口应当已经出现。" -ForegroundColor Green
}
else {
    Write-Host "进程已退出，退出码 = $($p.ExitCode)" -ForegroundColor Red
}

# ---- 3) 汇总所有可能位置的日志 ----
foreach ($dir in $logDirs) {
    foreach ($name in 'fatal.log', 'boot.log', 'app.log') {
        $f = Join-Path $dir $name
        if (Test-Path $f) {
            Write-Host "--- $f 尾部 ---" -ForegroundColor DarkGray
            Get-Content $f -Encoding utf8 | Select-Object -Last 8
        }
    }
}
if (Test-Path $err) {
    $errText = Get-Content $err -Raw -Encoding utf8
    if ($errText.Trim()) {
        Write-Host '--- stderr 尾部 ---' -ForegroundColor DarkGray
        Get-Content $err -Encoding utf8 | Select-Object -Last 15
    }
}

if (-not $p.HasExited) {
    Write-Host ''
    Write-Host '按 Enter 关闭应用（或直接关窗口）' -ForegroundColor DarkGray
    Read-Host | Out-Null
    $null = $p.CloseMainWindow()
    Start-Sleep -Seconds 3
    if (-not $p.HasExited) { Stop-Process -Id $p.Id -Force }
    exit 0
}

Write-Host ''
Write-Host '把上面的输出发给我即可定位。' -ForegroundColor Yellow
exit 1
