#!/usr/bin/env pwsh
# 唯验收门禁：对应 AGENTS.md §9。任何 [FAIL] 都会让退出码非 0。
# [SKIP] 表示当前环境缺少该步骤所需的工具（原因会打印），不计入失败。
[CmdletBinding()]
param(
    [switch]$SkipWailsBuild,
    [switch]$SkipNodeBuild,
    [switch]$SkipAudit   # 离线时跳过 uv audit（需联网）；CI 必须跑（P2-4）
)

$ErrorActionPreference = 'Continue'
$root = Split-Path -Parent $PSScriptRoot
Set-Location $root
. (Join-Path $PSScriptRoot 'env.ps1')

$script:failed = @()
$script:skipped = @()
$script:passed = 0

function Invoke-Step {
    param([string]$Name, [scriptblock]$Action)

    Write-Host ""
    Write-Host "=== $Name" -ForegroundColor Cyan
    & $Action
    $code = $LASTEXITCODE
    if ($code -eq 0) {
        Write-Host "[OK]   $Name" -ForegroundColor Green
        $script:passed++
    }
    else {
        Write-Host "[FAIL] $Name (exit $code)" -ForegroundColor Red
        $script:failed += $Name
    }
}

function Skip-Step {
    param([string]$Name, [string]$Reason)
    Write-Host ""
    Write-Host "[SKIP] $Name —— $Reason" -ForegroundColor Yellow
    $script:skipped += "$Name ($Reason)"
}

function Test-Tool {
    param([string]$Name)
    return [bool](Get-Command $Name -ErrorAction SilentlyContinue)
}

# ---- P1 Go ----------------------------------------------------------------
# 新鲜克隆没有 frontend/dist 时，main.go 的 //go:embed all:frontend/dist 会让
# go build/vet/test 失败（P2-5 实测）；先创建 gitignore 内的占位目录。
Invoke-Step 'go build ./...' {
    & (Join-Path $PSScriptRoot 'ensure-frontend-dist.ps1')
    go build ./...
}
Invoke-Step 'go vet ./...' { go vet ./... }

if (Test-Tool 'golangci-lint') {
    Invoke-Step 'golangci-lint run' { golangci-lint run ./... }
}
else {
    Skip-Step 'golangci-lint run' '未安装 golangci-lint'
}

# 说明：CGO_ENABLED=0 时 Windows 不支持 -race，故不启用数据竞争检测（见 ADR 0001）
Invoke-Step 'go test ./...' { go test ./... -count=1 }

# ---- P3 前端 --------------------------------------------------------------
if (Test-Tool 'npm') {
    Invoke-Step 'frontend: npm install' {
        Push-Location (Join-Path $root 'frontend')
        npm install --no-audit --no-fund
        Pop-Location
    }
    Invoke-Step 'frontend: typecheck (vue-tsc)' {
        Push-Location (Join-Path $root 'frontend')
        npm run typecheck
        Pop-Location
    }
    if (-not $SkipNodeBuild) {
        Invoke-Step 'frontend: build (vite)' {
            Push-Location (Join-Path $root 'frontend')
            npm run build
            Pop-Location
        }
    }
    Invoke-Step 'frontend: eslint' {
        Push-Location (Join-Path $root 'frontend')
        npm run lint
        Pop-Location
    }
    Invoke-Step 'frontend: vitest' {
        Push-Location (Join-Path $root 'frontend')
        npm run test
        Pop-Location
    }
}
else {
    Skip-Step 'frontend' '未安装 npm'
}

# ---- P2 引擎 --------------------------------------------------------------
if (Test-Tool 'uv') {
    Invoke-Step 'python: uv sync' {
        Push-Location (Join-Path $root 'sidecar')
        uv sync --extra dev --frozen
        Pop-Location
    }
    Invoke-Step 'python: pytest' {
        Push-Location (Join-Path $root 'sidecar')
        # 覆盖率硬门槛 ≥60%（P2-4；pyproject 里另有 addopts 双保险）
        uv run pytest -q --cov=docmind --cov-report=term-missing --cov-fail-under=60
        Pop-Location
    }
    Invoke-Step 'python: ruff' {
        Push-Location (Join-Path $root 'sidecar')
        uv run ruff check .
        # 必须显式短路：否则 check 失败后 format 成功会把 $LASTEXITCODE 覆盖成 0
        if ($LASTEXITCODE -ne 0) {
            Pop-Location
            return
        }
        uv run ruff format --check .
        Pop-Location
    }
    # mypy strict 必须进门禁：单独手工跑等于没跑（ADR 0002）
    Invoke-Step 'python: mypy' {
        Push-Location (Join-Path $root 'sidecar')
        uv run mypy src
        Pop-Location
    }
}
elseif (Test-Tool 'python') {
    Invoke-Step 'python: compileall' { python -m compileall -q (Join-Path $root 'sidecar\src') }
    Skip-Step 'python: pytest' '未安装 uv（P0-1 起引擎与测试依赖 sidecar/.venv）'
    Skip-Step 'python: ruff' '未安装 uv'
    Skip-Step 'python: mypy' '未安装 uv'
}
else {
    Skip-Step 'python' '未安装 python/uv'
}

# ---- 契约一致性 ------------------------------------------------------------
Invoke-Step 'check-openapi' { & (Join-Path $PSScriptRoot 'check-openapi.ps1') }

# ---- 构建 ----------------------------------------------------------------
# 注意顺序：wails build -clean 会清空 build\bin，必须先构建 P1 再打包 sidecar。
$wailsBuilt = $false
if (-not $SkipWailsBuild) {
    if (Test-Tool 'wails') {
        Invoke-Step 'wails build' { wails build -clean -platform windows/amd64 }
        $wailsBuilt = $true
    }
    else {
        Skip-Step 'wails build' '未安装 wails CLI'
    }
}

# 生成物同步校验（P2-3）：wailsjs 已入库，绑定漂移必须在这里暴露。
# 该检查只在工作区已提交/已暂存 wailsjs 时可靠；漂移 = 重新生成后提交。
if ($wailsBuilt) {
    Invoke-Step 'frontend: wailsjs up-to-date' {
        git diff --exit-code -- frontend/wailsjs
        if ($LASTEXITCODE -ne 0) {
            Write-Host 'frontend/wailsjs 与重新生成的绑定不一致：请提交 wailsjs 生成物（禁止手改）。' -ForegroundColor Yellow
        }
    }
}
else {
    Skip-Step 'frontend: wailsjs up-to-date' 'wails build 未执行（跳过或未安装 wails CLI）'
}

if (Test-Tool 'uv') {
    Invoke-Step 'sidecar: pyinstaller 打包' { & (Join-Path $PSScriptRoot 'build-sidecar.ps1') }
}
else {
    Skip-Step 'sidecar: pyinstaller 打包' '未安装 uv'
}

# ---- 端到端冒烟 ----------------------------------------------------------
$exe = Join-Path $root 'build\bin\DocMind.exe'
if (Test-Path $exe) {
    Invoke-Step 'smoke' { & (Join-Path $PSScriptRoot 'smoke.ps1') }
}
else {
    Skip-Step 'smoke' '尚未构建 build\bin\DocMind.exe'
}

# ---- 依赖审计 ------------------------------------------------------------
if (Test-Tool 'govulncheck') {
    Invoke-Step 'govulncheck' { govulncheck ./... }
}
else {
    Skip-Step 'govulncheck' '未安装 govulncheck'
}
if ($SkipAudit) {
    Skip-Step 'python: uv audit' '本地离线（-SkipAudit）'
    Skip-Step 'frontend: npm audit' '本地离线（-SkipAudit）'
}
else {
    Invoke-Step 'python: uv audit' { & (Join-Path $PSScriptRoot 'audit.ps1') -PythonOnly }
    if (Test-Tool 'npm') {
        Invoke-Step 'frontend: npm audit' { & (Join-Path $PSScriptRoot 'audit.ps1') -NodeOnly }
    }
    else {
        Skip-Step 'frontend: npm audit' '未安装 npm'
    }
}

# ---- 收尾：恢复 dev 依赖 --------------------------------------------------
# 打包步骤用 --extra build 会剪掉 dev extra；恢复它，避免门禁跑完后
# `uv run pytest` 报 "Failed to spawn: pytest"（反复踩过的坑）。
if (Test-Tool 'uv') {
    Push-Location (Join-Path $root 'sidecar')
    uv sync --extra dev --frozen 2>&1 | Out-Null
    Pop-Location
}

# ---- 汇总 ----------------------------------------------------------------
Write-Host ""
Write-Host "---------------- 汇总 ----------------" -ForegroundColor Cyan
Write-Host ("通过: {0}  跳过: {1}  失败: {2}" -f $script:passed, $script:skipped.Count, $script:failed.Count)
if ($script:skipped.Count -gt 0) {
    Write-Host "跳过明细:" -ForegroundColor Yellow
    $script:skipped | ForEach-Object { Write-Host "  - $_" -ForegroundColor DarkYellow }
}
if ($script:failed.Count -gt 0) {
    Write-Host "失败项:" -ForegroundColor Red
    $script:failed | ForEach-Object { Write-Host "  - $_" -ForegroundColor Red }
    exit 1
}

Write-Host "VERIFY OK" -ForegroundColor Green
exit 0
