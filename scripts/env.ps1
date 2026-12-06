#!/usr/bin/env pwsh
# 开发/构建环境：把 Go/pnpm/Python 缓存放回仓库内，避免写入用户目录（AGENTS.md §8 无越权写入）。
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
# pnpm 读取 npm_config_store_dir；store 收进仓库，CI 的 .cache 缓存可直接复用
$env:npm_config_store_dir = Join-Path $root '.cache\pnpm-store'
$env:UV_CACHE_DIR = Join-Path $root '.cache\uv'
$env:DOCMIND_MODELS_DIR = Join-Path $root '.cache\models'
$env:UV_PYTHON_INSTALL_DIR = Join-Path $root '.cache\uv-python'
# 临时目录也收进仓库：否则 pytest 会在 sidecar/ 下生成 pytest-of-*，它带异常 ACL，
# 直接让 `go build ./...` 报 "Access is denied"（2026-11-25 踩过）。
$env:TMP = Join-Path $root '.cache\tmp'
$env:TEMP = $env:TMP
$env:TMPDIR = $env:TMP
$env:PYTHONPATH = Join-Path $root 'sidecar\src'
$env:PYTHONUTF8 = '1'
$env:PYTHONIOENCODING = 'utf-8'
$env:CGO_ENABLED = '0'
# 本地/CI 安装的 Go 工具（golangci-lint、govulncheck）走仓库 GOPATH，避免写用户目录；
# golangci-lint 默认缓存到 %LOCALAPPDATA%，受限 ACL 下会初始化失败，这里指到仓库内。
$env:PATH = "$env:GOPATH\bin;$env:PATH"
$localPnpm = Join-Path $root '.cache\bin'
if (Test-Path $localPnpm) {
    # 本机 Node 目录不可写时，corepack shim 放在仓库 .cache\bin（仅开发环境；CI 用 pnpm action）
    $env:PATH = "$localPnpm;$env:PATH"
}
$env:GOLANGCI_LINT_CACHE = Join-Path $root '.cache\golangci-lint'

New-Item -ItemType Directory -Force -Path $env:GOPATH, $env:GOCACHE, $env:GOMODCACHE, $env:GOTMPDIR, $env:npm_config_cache, $env:npm_config_store_dir, $env:UV_CACHE_DIR, $env:TMP, $env:GOLANGCI_LINT_CACHE | Out-Null
