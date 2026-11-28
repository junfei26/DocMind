#!/usr/bin/env pwsh
# 确保 frontend/dist 存在（P2-5）。
#
# main.go 用 `//go:embed all:frontend/dist` 嵌入前端产物；而 dist 被 .gitignore，
# 新鲜克隆直接 `go build ./...` / `go vet` / `go test` 会报
#   pattern all:frontend/dist: no matching files found
# 本地因为历史构建产物一直存在，问题被掩盖。verify.ps1 与 CI 的 go-race job 在
# Go 步骤前调用本脚本；`wails build` / `vite build` 会用真实产物覆盖它。
#
# 只创建 gitignore 目录内的占位文件，不产生可提交内容。
[CmdletBinding()]
param()

$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
$dist = Join-Path $root 'frontend/dist'
$index = Join-Path $dist 'index.html'

$hasFiles = $false
if (Test-Path -LiteralPath $dist) {
    $hasFiles = [bool](Get-ChildItem -LiteralPath $dist -File -ErrorAction SilentlyContinue)
}

if ($hasFiles) {
    Write-Host '  frontend/dist 已存在，跳过占位（P2-5）' -ForegroundColor DarkGray
    exit 0
}

New-Item -ItemType Directory -Force -Path $dist | Out-Null
$placeholder = '<!doctype html><meta charset="utf-8"><title>DocMind</title>'
[IO.File]::WriteAllText($index, $placeholder, (New-Object System.Text.UTF8Encoding($false)))
Write-Host '  frontend/dist 缺失：已创建占位 index.html（仅用于 go build；wails build 会覆盖）' -ForegroundColor DarkGray
exit 0
