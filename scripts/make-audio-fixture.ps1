#!/usr/bin/env pwsh
# 重新生成 testdata/docs/sample.mp3（P1-5 音频样本，Windows only）。
#
# 步骤：
#   1) Windows SAPI（zh-CN 语音，优先 Microsoft Huihui）合成 11s 合同文本 → 临时 wav
#   2) lameenc（uv 临时环境，不进项目依赖）把 wav 编码为 mp3
# 文本与 docs/workorders/P1-5-audio-spike.md 的标准答案一致，便于 CER 复测。
# 运行：powershell -ExecutionPolicy Bypass -File scripts/make-audio-fixture.ps1
[CmdletBinding()]
param()

$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
Set-Location $root
. (Join-Path $PSScriptRoot 'env.ps1')

$text = '根据采购合同第三条，违约金按合同总额的百分之零点五计算。逾期超过三十日，甲方有权解除合同。'
$wavPath = Join-Path $root '.cache\sample-fixture.wav'
$mp3Path = Join-Path $root 'testdata\docs\sample.mp3'

# 1) SAPI 合成（优先 Huihui，其次任意 zh-CN 语音，最后默认语音）
Add-Type -AssemblyName System.Speech
$speech = New-Object System.Speech.Synthesis.SpeechSynthesizer
$preferred = $speech.GetInstalledVoices() | Where-Object {
    $_.VoiceInfo.Name -like '*Huihui*' -or $_.VoiceInfo.Culture.Name -like 'zh-*'
} | Select-Object -First 1
if ($preferred) {
    $speech.SelectVoice($preferred.VoiceInfo.Name)
    Write-Host "使用语音: $($preferred.VoiceInfo.Name)" -ForegroundColor Cyan
}
else {
    Write-Host '未找到 zh 语音，使用系统默认语音' -ForegroundColor Yellow
}
$fmt = New-Object System.Speech.AudioFormat.SpeechAudioFormatInfo(16000, [System.Speech.AudioFormat.AudioBitsPerSample]::Sixteen, [System.Speech.AudioFormat.AudioChannel]::Mono)
$speech.SetOutputToWaveFile($wavPath, $fmt)
$speech.Speak($text)
$speech.SetOutputToNull()
$speech.Dispose()

if (-not (Test-Path $wavPath)) {
    Write-Host 'SAPI 合成失败：未产出 wav' -ForegroundColor Red
    exit 1
}

# 2) lameenc 编码为 mp3（uv --with 临时安装，不污染项目依赖）
$python = Join-Path $root 'sidecar\.venv\Scripts\python.exe'
if (-not (Test-Path $python)) { $python = 'python' }
$encodeScript = @'
import sys
from pathlib import Path

import lameenc

wav_path = Path(sys.argv[1])
mp3_path = Path(sys.argv[2])
raw = wav_path.read_bytes()

# 找 data 块（标准 RIFF 布局）
idx = raw.find(b"data")
if idx < 0:
    raise SystemExit("wav 缺少 data 块")
pcm = raw[idx + 8:]

encoder = lameenc.Encoder()
encoder.set_bit_rate(128)
encoder.set_in_sample_rate(16000)
encoder.set_channels(1)
encoder.set_quality(5)
mp3 = encoder.encode(pcm) + encoder.flush()
mp3_path.write_bytes(bytes(mp3))
print(f"mp3 written: {mp3_path} ({mp3_path.stat().st_size} bytes, pcm {len(pcm)//2} frames)")
'@
$tmpScript = Join-Path $root '.cache\make-audio-fixture-encode.py'
New-Item -ItemType Directory -Force -Path (Join-Path $root '.cache') | Out-Null
Set-Content -Path $tmpScript -Value $encodeScript -Encoding UTF8

$uvCmd = $null
$uvArgs = @()
if (Get-Command uv -ErrorAction SilentlyContinue) { $uvCmd = 'uv' }
elseif (python -m uv --version 2>$null) { $uvCmd = 'python'; $uvArgs = @('-m', 'uv') }
if (-not $uvCmd) {
    Write-Host '未安装 uv，无法临时安装 lameenc。' -ForegroundColor Red
    exit 1
}
Push-Location (Join-Path $root 'sidecar')
& $uvCmd @uvArgs run --with lameenc python $tmpScript $wavPath $mp3Path
$code = $LASTEXITCODE
Pop-Location
Remove-Item $tmpScript, $wavPath -ErrorAction SilentlyContinue
if ($code -ne 0) { exit $code }

Write-Host "已产出 $mp3Path" -ForegroundColor Green
exit 0
