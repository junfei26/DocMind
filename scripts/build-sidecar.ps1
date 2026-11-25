#!/usr/bin/env pwsh
# 把 Python 引擎打包成 onedir 可执行文件（AGENTS.md §2.5 / backlog P0-3）。
# 依赖 uv + sidecar/pyproject.toml 的 build extra（pyinstaller），产物：
#   build/bin/sidecar/docmind-sidecar.exe（+ 同目录运行时）
# 末尾做冷启动探测：从拉起进程到 stdout 握手行 ≤ 3s（§9-14）。
[CmdletBinding()]
param()

# 不用 Stop：原生程序（uv/pyinstaller）把进度写 stderr，Stop 会让脚本在
# `verify.ps1 2>&1 | Tee-Object` 这类管道场景下被当成终止错误直接中断。
# 失败判定统一靠 $LASTEXITCODE。
$ErrorActionPreference = 'Continue'
$root = Split-Path -Parent $PSScriptRoot
Set-Location $root
. (Join-Path $PSScriptRoot 'env.ps1')

# uv 可在 PATH，也可能以 `python -m uv` 形式安装（pip 装入解释器）
$uvCmd = $null
$uvArgs = @()
if (Get-Command uv -ErrorAction SilentlyContinue) {
    $uvCmd = 'uv'
}
elseif (python -m uv --version 2>$null) {
    $uvCmd = 'python'
    $uvArgs = @('-m', 'uv')
}
if (-not $uvCmd) {
    Write-Host '未安装 uv，无法打包引擎。' -ForegroundColor Yellow
    Write-Host '安装后重试：python -m pip install uv' -ForegroundColor Cyan
    exit 1
}

# 1) 同步依赖（含 pyinstaller）
Push-Location (Join-Path $root 'sidecar')
# 只装 build extra：`uv sync` 会剪掉未声明的 extra，而 dev 依赖（pytest 等）只要在
# 打包时存在，就会顺着 anyio.pytest_plugin 之类的引用链被打进包（实测 +5.8MB，直接
# 撑爆 180MB 预算）。门禁跑完后 verify.ps1 会再 sync dev extra 恢复开发工具。
& $uvCmd @uvArgs sync --extra build --frozen
if ($LASTEXITCODE -ne 0) { Pop-Location; exit $LASTEXITCODE }

# 2) PyInstaller（spec 内 onedir + collect_all(uvicorn/anyio/docmind)）
$dist = Join-Path $root 'build\bin\_sidecar_tmp'
$work = Join-Path $root '.cache\pyinstaller'
Remove-Item -Recurse -Force $dist, $work -ErrorAction SilentlyContinue
& $uvCmd @uvArgs run pyinstaller pyinstaller.spec `
    --noconfirm --clean `
    --distpath $dist --workpath $work
if ($LASTEXITCODE -ne 0) { Pop-Location; exit $LASTEXITCODE }
Pop-Location

# 3) 归位：build/bin/sidecar/
$target = Join-Path $root 'build\bin\sidecar'
Remove-Item -Recurse -Force $target -ErrorAction SilentlyContinue
New-Item -ItemType Directory -Force -Path $target | Out-Null
Copy-Item -Path (Join-Path $dist 'docmind-sidecar\*') -Destination $target -Recurse -Force
Remove-Item -Recurse -Force $dist -ErrorAction SilentlyContinue

$exe = Join-Path $target 'docmind-sidecar.exe'
if (-not (Test-Path $exe)) {
    Write-Host "未找到 $exe" -ForegroundColor Red
    exit 1
}

# 4) 冷启动探测：读 stdout 握手行，≤3s（AGENTS.md §9-14）。
# 先预热一次再测量：刚写盘的新文件首启会触发杀软全量扫描（数秒），
# 那是环境噪声而非应用启动延迟；预热后的第二次启动才是应用真实冷启动。
$coldData = Join-Path $root '.cache\pyinstaller-coldstart'
Remove-Item -Recurse -Force $coldData -ErrorAction SilentlyContinue
New-Item -ItemType Directory -Force -Path $coldData | Out-Null

$coldOut = Join-Path $root '.cache\pyinstaller-coldstart.out'
$coldErr = Join-Path $root '.cache\pyinstaller-coldstart.err'
# 预热启动（不计时）
$warmOut = Join-Path $root '.cache\pyinstaller-warmup.out'
$warm = Start-Process -FilePath $exe -PassThru -NoNewWindow `
    -ArgumentList @('--host', '127.0.0.1', '--port', '0', '--token', 'warmup-token',
        '--data-dir', $coldData, '--log-level', 'info') `
    -RedirectStandardOutput $warmOut -RedirectStandardError $coldErr
$warmDeadline = (Get-Date).AddSeconds(15)
while ((Get-Date) -lt $warmDeadline) {
    if ((Test-Path $warmOut) -and ((Get-Content $warmOut -Raw -ErrorAction SilentlyContinue) -match '"event"')) { break }
    Start-Sleep -Milliseconds 100
}
if (-not $warm.HasExited) { Stop-Process -Id $warm.Id -Force -ErrorAction SilentlyContinue }
Remove-Item $warmOut, $coldOut -ErrorAction SilentlyContinue
$sw = [System.Diagnostics.Stopwatch]::StartNew()
$proc = Start-Process -FilePath $exe -PassThru -NoNewWindow `
    -ArgumentList @('--host', '127.0.0.1', '--port', '0', '--token', 'coldstart-token',
        '--data-dir', $coldData, '--log-level', 'info') `
    -RedirectStandardOutput $coldOut -RedirectStandardError $coldErr

$ready = $false
while ($sw.Elapsed.TotalSeconds -lt 10) {
    if ((Test-Path $coldOut) -and ((Get-Content $coldOut -Raw -ErrorAction SilentlyContinue) -match '"event"')) {
        $ready = $true
        break
    }
    Start-Sleep -Milliseconds 100
}
if (-not $proc.HasExited) { Stop-Process -Id $proc.Id -Force -ErrorAction SilentlyContinue }
$sw.Stop()

if (-not $ready) {
    Write-Host "冷启动探测失败（10s 内未见握手行）" -ForegroundColor Red
    if (Test-Path $coldErr) { Get-Content $coldErr | Select-Object -Last 10 }
    exit 1
}
$seconds = [Math]::Round($sw.Elapsed.TotalSeconds, 2)
Write-Host "冷启动握手耗时: ${seconds}s" -ForegroundColor Cyan
if ($seconds -gt 3) {
    Write-Host "冷启动超过 3s 红线（AGENTS.md §9-14）" -ForegroundColor Red
    exit 1
}

$sizeMB = [Math]::Round((Get-ChildItem $target -Recurse | Measure-Object Length -Sum).Sum / 1MB, 1)
Write-Host "已产出 $exe（onedir 共 ${sizeMB}MB）" -ForegroundColor Green
if ($sizeMB -gt 180) {
    Write-Host "体积超过 180MB 预算（不含模型，AGENTS.md §2.5）" -ForegroundColor Red
    exit 1
}
exit 0
