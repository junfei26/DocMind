#!/usr/bin/env pwsh
# 预下载模型（离线打包 / 冒烟复用）。
#   -Whisper <tiny|base|small>   whisper.cpp ggml 模型（P1-5），默认 base，幂等
# 模型落在 DOCMIND_MODELS_DIR（env.ps1 → 仓库 .cache/models）下的 whisper/ 目录，
# 运行期 AudioModelManager 按同一目录候选顺序定位。
[CmdletBinding()]
param(
    [ValidateSet('tiny', 'base', 'small')]
    [string]$Whisper = 'base'
)

$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
Set-Location $root
. (Join-Path $PSScriptRoot 'env.ps1')

if (-not $env:HF_ENDPOINT) { $env:HF_ENDPOINT = 'https://hf-mirror.com' }
if (-not $env:HF_HOME) { $env:HF_HOME = Join-Path $env:DOCMIND_MODELS_DIR 'hf' }
$env:HF_HUB_DISABLE_SYMLINKS_WARNING = '1'

$python = Join-Path $root 'sidecar\.venv\Scripts\python.exe'
if (-not (Test-Path $python)) { $python = 'python' }

$srcDir = Join-Path $root 'sidecar\src'
$probeScript = Join-Path $root '.cache\fetch-models-run.py'
New-Item -ItemType Directory -Force -Path (Join-Path $env:DOCMIND_MODELS_DIR 'whisper') | Out-Null
$runner = @'
import logging
import sys
import time
from pathlib import Path

sys.path.insert(0, sys.argv[3])
logging.basicConfig(level=logging.INFO, format="%(message)s")
from docmind.ingest.audio_model import get_audio_model  # noqa: E402

data_dir = Path(sys.argv[1])
name = sys.argv[2]
manager = get_audio_model(data_dir, logging.getLogger("fetch-models"))
existing = manager.model_path(data_dir, name)
if existing:
    print(f"already exists: {existing} (skip download)")
else:
    started = time.time()
    path = manager.download(data_dir, name)
    print(f"downloaded: {path} ({path.stat().st_size // 1048576}MB, {time.time() - started:.0f}s)")
'@ -Replace 'sys.argv\[3\]', 'sys.argv[3]'
Set-Content -Path $probeScript -Value $runner -Encoding UTF8

& $python $probeScript (Join-Path $env:DOCMIND_MODELS_DIR 'whisper') $Whisper $srcDir
$code = $LASTEXITCODE
Remove-Item $probeScript -ErrorAction SilentlyContinue
if ($code -ne 0) {
    Write-Host '模型下载失败：检查网络或手动放置 ggml-<name>.bin 到 whisper 目录（离线导入）。' -ForegroundColor Red
    exit $code
}

Write-Host "whisper $Whisper 模型就绪（$env:DOCMIND_MODELS_DIR\whisper）" -ForegroundColor Green
exit 0
