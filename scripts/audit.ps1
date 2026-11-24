#!/usr/bin/env pwsh
# 依赖审计：有工具就跑，没有就跳过并说明（AGENTS.md §9.2-17）。
[CmdletBinding()]
param()

$ErrorActionPreference = 'Continue'
$root = Split-Path -Parent $PSScriptRoot
Set-Location $root
. (Join-Path $PSScriptRoot 'env.ps1')

$failed = 0

if (Get-Command govulncheck -ErrorAction SilentlyContinue) {
    Write-Host '=== govulncheck' -ForegroundColor Cyan
    govulncheck ./...
    if ($LASTEXITCODE -ne 0) { $failed++ }
}
else {
    Write-Host '[SKIP] govulncheck 未安装：go install golang.org/x/vuln/cmd/govulncheck@latest' -ForegroundColor Yellow
}

if (Get-Command pip-audit -ErrorAction SilentlyContinue) {
    Write-Host '=== pip-audit' -ForegroundColor Cyan
    pip-audit --path sidecar
    if ($LASTEXITCODE -ne 0) { $failed++ }
}
else {
    Write-Host '[SKIP] pip-audit 未安装（M0 无第三方依赖）' -ForegroundColor Yellow
}

Write-Host '[SKIP] npm audit：M1 在 CI 中执行（需要完整依赖树）' -ForegroundColor Yellow

if ($failed -gt 0) { exit 1 }
Write-Host 'AUDIT OK（含跳过项）' -ForegroundColor Green
exit 0
