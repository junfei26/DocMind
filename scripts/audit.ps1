#!/usr/bin/env pwsh
# 依赖审计：Python（uv audit）/ Go（govulncheck）/ 前端（pnpm audit 生产依赖）。
# P2-4 起 Python 段用 `uv audit --no-dev`（pip-audit 因 ACL/挂起问题移除）。
# 前端用官方 registry：国内镜像（npmmirror）未实现 audit 的 security endpoint。
[CmdletBinding()]
param(
    # 只跑 Python 段并按其结果退出（供 verify.ps1 的 'python: uv audit' 步骤复用）
    [switch]$PythonOnly,
    # 只跑前端段并按其结果退出（供 verify.ps1 的 'frontend: pnpm audit' 步骤复用）
    [switch]$NodeOnly
)

$ErrorActionPreference = 'Continue'
$root = Split-Path -Parent $PSScriptRoot
Set-Location $root
. (Join-Path $PSScriptRoot 'env.ps1')

function Test-UvAudit {
    if (-not (Get-Command uv -ErrorAction SilentlyContinue)) {
        Write-Host '[SKIP] uv 未安装，无法执行 Python 依赖审计' -ForegroundColor Yellow
        return $true
    }
    Write-Host '=== uv audit --no-dev' -ForegroundColor Cyan
    Push-Location (Join-Path $root 'sidecar')
    # osv.dev 偶发连接超时：重试一次，漏洞命中仍会在第二次后失败
    for ($i = 1; $i -le 2; $i++) {
        uv audit --no-dev
        $code = $LASTEXITCODE
        if ($code -eq 0) { break }
        if ($i -lt 2) {
            Write-Host 'uv audit 失败，3 秒后重试…' -ForegroundColor Yellow
            Start-Sleep -Seconds 3
        }
    }
    Pop-Location
    if ($code -ne 0) {
        Write-Host 'uv audit 命中漏洞：升级依赖，或在 backlog 登记豁免（CVE 编号+理由）后用 --ignore-vuln 精确豁免' -ForegroundColor Yellow
        return $false
    }
    return $true
}

function Test-Govulncheck {
    if (-not (Get-Command govulncheck -ErrorAction SilentlyContinue)) {
        Write-Host '[SKIP] govulncheck 未安装：go install golang.org/x/vuln/cmd/govulncheck@v1.10.0' -ForegroundColor Yellow
        return $true
    }
    Write-Host '=== govulncheck' -ForegroundColor Cyan
    govulncheck ./...
    return $LASTEXITCODE -eq 0
}

function Test-PnpmAudit {
    if (-not (Get-Command pnpm -ErrorAction SilentlyContinue)) {
        Write-Host '[SKIP] pnpm 未安装，无法执行前端依赖审计' -ForegroundColor Yellow
        return $true
    }
    Write-Host '=== pnpm audit --prod（官方 registry）' -ForegroundColor Cyan
    Push-Location (Join-Path $root 'frontend')
    $oldRegistry = $env:npm_config_registry
    $env:npm_config_registry = 'https://registry.npmjs.org'
    pnpm audit --prod --audit-level=high
    $code = $LASTEXITCODE
    $env:npm_config_registry = $oldRegistry
    Pop-Location
    if ($code -ne 0) {
        Write-Host 'pnpm audit 命中 HIGH/CRITICAL：升级依赖或登记豁免；devDependencies 不阻塞发布' -ForegroundColor Yellow
        return $false
    }
    return $true
}

if ($PythonOnly) {
    if (-not (Test-UvAudit)) { exit 1 }
    Write-Host 'AUDIT OK（Python 段）' -ForegroundColor Green
    exit 0
}

if ($NodeOnly) {
    if (-not (Test-PnpmAudit)) { exit 1 }
    Write-Host 'AUDIT OK（前端段）' -ForegroundColor Green
    exit 0
}

$ok = $true
if (-not (Test-UvAudit)) { $ok = $false }
if (-not (Test-Govulncheck)) { $ok = $false }
if (-not (Test-PnpmAudit)) { $ok = $false }

if (-not $ok) { exit 1 }
Write-Host 'AUDIT OK' -ForegroundColor Green
exit 0
