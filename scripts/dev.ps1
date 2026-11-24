#!/usr/bin/env pwsh
# 全栈开发：固定端口 34115（Vite）+ 动态/固定 8765（引擎）。
# 引擎由 Go 主进程自己拉起，这里不预先启动，避免端口冲突（AGENTS.md §6.5）。
[CmdletBinding()]
param()

$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
Set-Location $root
. (Join-Path $PSScriptRoot 'env.ps1')

$env:DOCMIND_DEV = '1'
$env:DOCMIND_LOG_LEVEL = 'debug'

# P0-1 起引擎有第三方依赖：确保 sidecar/.venv 就绪，P1 的 python 回退会优先用它。
if (Test-Path (Join-Path $root 'sidecar\pyproject.toml')) {
    Push-Location (Join-Path $root 'sidecar')
    uv sync --extra dev --frozen
    Pop-Location
}

Write-Host '启动 wails dev（Vite 34115，引擎 8765）…' -ForegroundColor Cyan
wails dev
