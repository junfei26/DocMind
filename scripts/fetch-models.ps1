#!/usr/bin/env pwsh
# 预下载模型（M1 才有模型）。M0 直接返回成功。
[CmdletBinding()]
param()

Write-Host 'M0 不包含任何模型：嵌入 / ASR / OCR 模型在 M1 接入。' -ForegroundColor Yellow
Write-Host '届时本脚本会把模型下载到 <data>\models，并支持离线导入。' -ForegroundColor Yellow
exit 0
