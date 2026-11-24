#!/usr/bin/env pwsh
# 契约一致性：docs/openapi.yaml 的路径必须与引擎实现的路由一一对应（AGENTS.md §10-4）。
[CmdletBinding()]
param()

$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
$openapiPath = Join-Path $root 'docs\openapi.yaml'
$apiDir = Join-Path $root 'sidecar\src\docmind\api'

if (-not (Test-Path $openapiPath)) {
    Write-Host "缺少 docs/openapi.yaml" -ForegroundColor Red
    exit 1
}

# 1) 从 openapi 取 path
$specPaths = @{}
foreach ($line in Get-Content $openapiPath -Encoding utf8) {
    if ($line -match '^\s{2}(/\S+):\s*$') {
        $specPaths[$Matches[1]] = $true
    }
}

# 2) 从实现取 route（FastAPI 装饰器 `@router.get("/path")`；兼容旧式 ("GET", "/path"）
$implRoutes = @{}
foreach ($file in Get-ChildItem $apiDir -Filter '*.py') {
    foreach ($line in Get-Content $file.FullName -Encoding utf8) {
        if ($line -match '^\s*@(app|router)\.(get|post|put|delete)\(\s*"([^"]+)"') {
            $implRoutes[$Matches[3]] = $true
        }
        elseif ($line -match '\(\s*"(GET|POST|PUT|DELETE)",\s*"([^"]+)"') {
            $implRoutes[$Matches[2]] = $true
        }
    }
}

$missingInImpl = @($specPaths.Keys | Where-Object { -not $implRoutes.ContainsKey($_) })
$missingInSpec = @($implRoutes.Keys | Where-Object { -not $specPaths.ContainsKey($_) })

Write-Host "openapi 路径: $($specPaths.Count)  实现路由: $($implRoutes.Count)"

$ok = $true
if ($missingInImpl.Count -gt 0) {
    Write-Host "契约里有、实现里没有：" -ForegroundColor Red
    $missingInImpl | ForEach-Object { Write-Host "  - $_" }
    $ok = $false
}
if ($missingInSpec.Count -gt 0) {
    Write-Host "实现里有、契约里没有（先补 docs/openapi.yaml）：" -ForegroundColor Red
    $missingInSpec | ForEach-Object { Write-Host "  - $_" }
    $ok = $false
}

if (-not $ok) { exit 1 }
Write-Host "openapi 契约一致" -ForegroundColor Green
exit 0
