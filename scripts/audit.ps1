#!/usr/bin/env pwsh
# 依赖审计：有工具就跑，没有就跳过并说明（AGENTS.md §9.2-17）。
# P2-4 起 Python 段用 `uv audit --no-dev`（仅生产依赖；pip-audit 因 ACL/挂起问题移除，见工作单 P2-4 §0.3）。
[CmdletBinding()]
param(
    # 只跑 Python 段并按其结果退出（供 verify.ps1 的 'python: uv audit' 步骤复用）
    [switch]$PythonOnly
)

$ErrorActionPreference = 'Continue'
$root = Split-Path -Parent $PSScriptRoot
Set-Location $root
. (Join-Path $PSScriptRoot 'env.ps1')

$failed = 0

# ---- Python（uv audit，需要 uv >= 0.13；experimental，stderr 有 warning 属预期） ----
if (Get-Command uv -ErrorAction SilentlyContinue) {
    Write-Host '=== uv audit --no-dev' -ForegroundColor Cyan
    Push-Location (Join-Path $root 'sidecar')
    uv audit --no-dev
    $code = $LASTEXITCODE
    Pop-Location
    if ($code -ne 0) {
        Write-Host 'uv audit 命中漏洞：升级依赖，或在 backlog 登记豁免（CVE 编号+理由）后用 --ignore-vuln 精确豁免' -ForegroundColor Yellow
        $failed++
    }
}
else {
    Write-Host '[SKIP] uv 未安装，无法执行 Python 依赖审计' -ForegroundColor Yellow
}

if ($PythonOnly) {
    if ($failed -gt 0) { exit 1 }
    Write-Host 'AUDIT OK（Python 段）' -ForegroundColor Green
    exit 0
}

# ---- Go / 前端 ----
if (Get-Command govulncheck -ErrorAction SilentlyContinue) {
    Write-Host '=== govulncheck' -ForegroundColor Cyan
    govulncheck ./...
    if ($LASTEXITCODE -ne 0) { $failed++ }
}
else {
    Write-Host '[SKIP] govulncheck 未安装：go install golang.org/x/vuln/cmd/govulncheck@latest' -ForegroundColor Yellow
}

Write-Host '[SKIP] npm audit：M1 在 CI 中执行（需要完整依赖树）' -ForegroundColor Yellow

if ($failed -gt 0) { exit 1 }
Write-Host 'AUDIT OK（含跳过项）' -ForegroundColor Green
exit 0
