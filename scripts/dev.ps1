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

Write-Host '启动 wails dev（Vite 34115，引擎 8765）…' -ForegroundColor Cyan
wails dev
