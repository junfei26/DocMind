#!/usr/bin/env pwsh
# 把 Python 引擎打包成 onedir 可执行文件（AGENTS.md §2.5）。
# M0 环境没有 PyInstaller，脚本会给出安装指引并返回非 0。
[CmdletBinding()]
param()

$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
Set-Location $root
. (Join-Path $PSScriptRoot 'env.ps1')

$pyinstaller = $null
try { $pyinstaller = python -m PyInstaller --version 2>$null } catch { $pyinstaller = $null }

if (-not $pyinstaller) {
    Write-Host '未安装 PyInstaller，无法打包引擎。' -ForegroundColor Yellow
    Write-Host '安装后重试：'
    Write-Host '  python -m pip install pyinstaller' -ForegroundColor Cyan
    Write-Host '  或（推荐，M1 使用 uv）：uv sync --extra build && uv run pyinstaller sidecar/pyinstaller.spec'
    exit 1
}

$dist = Join-Path $root 'build\bin\_sidecar_tmp'
$work = Join-Path $root '.cache\pyinstaller'
Remove-Item -Recurse -Force $dist, $work -ErrorAction SilentlyContinue

python -m PyInstaller `
    --noconfirm --clean --onedir --console `
    --name docmind-sidecar `
    --distpath $dist --workpath $work --specpath $work `
    --paths (Join-Path $root 'sidecar\src') `
    (Join-Path $root 'sidecar\src\docmind\__main__.py')

if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }

$target = Join-Path $root 'build\bin\sidecar'
Remove-Item -Recurse -Force $target -ErrorAction SilentlyContinue
New-Item -ItemType Directory -Force -Path $target | Out-Null
Copy-Item -Path (Join-Path $dist 'docmind-sidecar\*') -Destination $target -Recurse -Force
Remove-Item -Recurse -Force $dist -ErrorAction SilentlyContinue

Write-Host "已产出 $(Join-Path $target 'docmind-sidecar.exe')" -ForegroundColor Green
exit 0
