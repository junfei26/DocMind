#!/usr/bin/env pwsh
# 开发/构建环境：把 Go/npm/Python 缓存放回仓库内，避免写入用户目录（AGENTS.md §8 无越权写入）。
# 用法： . .\scripts\env.ps1
#
# 注意：如果系统执行策略是 Restricted，先执行
#   Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass
# 或直接用 pwsh -ExecutionPolicy Bypass -File <脚本>。

$root = Split-Path -Parent $PSScriptRoot

$env:GOPATH = Join-Path $root '.cache\gopath'
$env:GOCACHE = Join-Path $root '.cache\go-build'
$env:GOMODCACHE = Join-Path $root '.cache\gomod'
$env:GOTMPDIR = Join-Path $root '.cache\gotmp'
$env:npm_config_cache = Join-Path $root '.cache\npm'
$env:UV_CACHE_DIR = Join-Path $root '.cache\uv'
$env:UV_PYTHON_INSTALL_DIR = Join-Path $root '.cache\uv-python'
$env:PYTHONPATH = Join-Path $root 'sidecar\src'
$env:PYTHONUTF8 = '1'
$env:PYTHONIOENCODING = 'utf-8'
$env:CGO_ENABLED = '0'

New-Item -ItemType Directory -Force -Path $env:GOPATH, $env:GOCACHE, $env:GOMODCACHE, $env:GOTMPDIR, $env:npm_config_cache | Out-Null
