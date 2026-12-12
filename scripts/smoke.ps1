#!/usr/bin/env pwsh
# 端到端冒烟（AGENTS.md §9.3）：
#   A. 启动 DocMind.exe，验证三进程握手 / 仅回环监听 / 退出无孤儿
#      （若当前环境无法创建 WebView2 控制器——例如受限沙箱——则记为 SKIP 并说明）
#   B. 单独起引擎，验证索引 / 检索 / 引用 / 无命中 / 优雅退出
[CmdletBinding()]
param(
    [int]$EnginePort = 8799
)

$ErrorActionPreference = 'Continue'
$root = Split-Path -Parent $PSScriptRoot
Set-Location $root
. (Join-Path $PSScriptRoot 'env.ps1')

# CI runner 常以管理员权限运行；启动提示是阻塞式消息框，自动化必须跳过。
$env:DOCMIND_SKIP_ELEVATION_WARNING = '1'

# P2-5：CI（GitHub runner 不保证有中文 OCR 语言包）设 DOCMIND_SMOKE_SKIP_IMAGE=1 时，
# 用不含 sample.png 的临时语料建索引并跳过图片断言；不设时本地行为完全不变。
$script:skipImage = ($env:DOCMIND_SMOKE_SKIP_IMAGE -eq '1')
$script:smokeDocs = ''

$script:errors = @()
$script:skips = @()

function Assert-True {
    param([bool]$Condition, [string]$Message)
    if ($Condition) {
        Write-Host "  [OK]   $Message" -ForegroundColor Green
    }
    else {
        Write-Host "  [FAIL] $Message" -ForegroundColor Red
        $script:errors += $Message
    }
}

function Note-Skip {
    param([string]$Message)
    Write-Host "  [SKIP] $Message" -ForegroundColor Yellow
    $script:skips += $Message
}

function Wait-Until {
    param([scriptblock]$Condition, [int]$TimeoutSeconds = 30, [int]$IntervalMs = 250)
    $deadline = (Get-Date).AddSeconds($TimeoutSeconds)
    while ((Get-Date) -lt $deadline) {
        if (& $Condition) { return $true }
        Start-Sleep -Milliseconds $IntervalMs
    }
    return $false
}

# 工具探测（与 verify.ps1 同名同义）。此前从未定义——exe 存在时引擎三级回退的
# elseif 分支不会执行，bug 一直潜伏；CI 模式实跑（sidecar exe 缺失）才暴露（P2-5）。
function Test-Tool {
    param([string]$Name)
    return [bool](Get-Command $Name -ErrorAction SilentlyContinue)
}

function Post-Json {
    param([string]$Uri, [hashtable]$Headers, $Body)
    $json = $Body | ConvertTo-Json -Depth 8 -Compress
    Invoke-WebRequest -Uri $Uri -Method Post -Headers $Headers `
        -ContentType 'application/json; charset=utf-8' `
        -Body ([Text.Encoding]::UTF8.GetBytes($json)) -UseBasicParsing -TimeoutSec 30
}

# ============================ A. 应用生命周期 ============================
Write-Host ''
Write-Host '=== A. 应用生命周期（DocMind.exe + 引擎）' -ForegroundColor Cyan

$exe = Join-Path $root 'build\bin\DocMind.exe'
if (-not (Test-Path $exe)) {
    Note-Skip '尚未构建 build\bin\DocMind.exe（先执行 wails build）'
}

$sidecarPid = 0
$logPath = ''

if (Test-Path $exe) {
    # 单实例锁：已有实例运行时，本进程会被拦下并弹「已在运行」后退出，
    # 表现为「45s 内没握手」，很容易误判成引擎坏了（GUI 手测后忘关窗口最常见）。
    $running = @(Get-Process DocMind -ErrorAction SilentlyContinue)
    if ($running.Count -gt 0) {
        throw "检测到已有 DocMind.exe 正在运行（PID: $($running.Id -join ', ')）。单实例锁会让冒烟进程直接退出，请先关闭应用再重试。"
    }

    $smokeData = Join-Path $root '.cache\smoke-app'
    Remove-Item -Recurse -Force $smokeData -ErrorAction SilentlyContinue
    New-Item -ItemType Directory -Force -Path $smokeData | Out-Null

    $env:DOCMIND_HOME = $smokeData
    $env:DOCMIND_DEV = '1'
    $env:DOCMIND_LOG_LEVEL = 'debug'

    $appOut = Join-Path $root '.cache\smoke-app.out'
    $appErr = Join-Path $root '.cache\smoke-app.err'
    # 必须重定向：GUI 进程若继承控制台句柄，会让调用方一直等管道 EOF
    $appProc = Start-Process -FilePath $exe -PassThru `
        -RedirectStandardOutput $appOut -RedirectStandardError $appErr

    $logPath = Join-Path $smokeData 'logs\app.log'
    $ready = Wait-Until -TimeoutSeconds 45 -Condition {
        (Test-Path $logPath) -and ((Get-Content $logPath -Raw -Encoding utf8) -match '引擎就绪')
    }

    if ($ready) {
        Assert-True $true '应用在 45s 内完成引擎握手'

        $line = Get-Content $logPath -Encoding utf8 | Where-Object { $_ -match '引擎就绪' } | Select-Object -Last 1
        $port = 0
        if ($line -match '"port":(\d+)') { $port = [int]$Matches[1] }
        Assert-True ($port -gt 0) "从日志解析到引擎端口（$port）"

        if ($port -gt 0) {
            Start-Sleep -Milliseconds 500
            $listeners = @(Get-NetTCPConnection -State Listen -LocalPort $port -ErrorAction SilentlyContinue)
            Assert-True ($listeners.Count -gt 0) "引擎在 $port 上监听"
            $bad = @($listeners | Where-Object { $_.LocalAddress -notin @('127.0.0.1', '::1') })
            Assert-True ($bad.Count -eq 0) '只绑定回环地址（没有 0.0.0.0）'
            $sidecarPid = ($listeners | Select-Object -First 1).OwningProcess
            Assert-True ($sidecarPid -gt 0) "拿到引擎 PID（$sidecarPid）"
        }

        $null = $appProc.CloseMainWindow()
        Start-Sleep -Seconds 2
        if (-not $appProc.HasExited) {
            Stop-Process -Id $appProc.Id -Force -ErrorAction SilentlyContinue
            Start-Sleep -Seconds 2
        }
        Assert-True $appProc.HasExited '主进程已退出'
    }
    else {
        if (-not $appProc.HasExited) {
            Stop-Process -Id $appProc.Id -Force -ErrorAction SilentlyContinue
        }
        $errText = ''
        if (Test-Path $appErr) { $errText = Get-Content $appErr -Raw -Encoding utf8 }
        if ($errText -match 'WebView2|controller') {
            Note-Skip '当前环境无法创建 WebView2 控制器（受限沙箱），GUI 生命周期改由 go test ./internal/sidecar 覆盖'
        }
        else {
            Assert-True $false '应用未能在 45s 内完成引擎握手'
            if ($errText) { Write-Host ($errText.Substring(0, [Math]::Min(600, $errText.Length))) -ForegroundColor DarkGray }
        }
    }

    if ($sidecarPid -gt 0) {
        $orphanGone = Wait-Until -TimeoutSeconds 8 -Condition {
            -not (Get-Process -Id $sidecarPid -ErrorAction SilentlyContinue)
        }
        Assert-True $orphanGone '引擎进程没有残留（无孤儿）'
    }

    if (Test-Path $logPath) {
        $logText = Get-Content $logPath -Raw -Encoding utf8
        Assert-True ($logText -match '应用初始化完成') '应用完成初始化（配置 / 日志 / 数据目录可用）'
        Assert-True ($logText -notmatch '"level":"ERROR"') 'app.log 中没有 ERROR'
        Assert-True ($logText -notmatch 'panic') 'app.log 中没有 panic'
    }
}

# ============================ B. 引擎契约 ============================
Write-Host ''
Write-Host '=== B. 引擎契约（索引 / 检索 / 引用 / 无命中 / 退出）' -ForegroundColor Cyan

$engineData = Join-Path $root '.cache\smoke-engine'
Remove-Item -Recurse -Force $engineData -ErrorAction SilentlyContinue
New-Item -ItemType Directory -Force -Path $engineData | Out-Null

$token = 'smoke-token'
$headers = @{ 'X-Sidecar-Token' = $token; 'X-Trace-Id' = 'smoke-trace' }
$engineOut = Join-Path $root '.cache\smoke-engine.out'
$engineErr = Join-Path $root '.cache\smoke-engine.err'

# P1-2：嵌入模型缓存放仓库 .cache（smoke 数据目录每次清空，不能重复下载模型）
$env:DOCMIND_MODELS_DIR = Join-Path $root '.cache\models'
$env:HF_ENDPOINT = 'https://hf-mirror.com'
$env:HF_HOME = Join-Path $root '.cache\models\hf'
$env:HF_HUB_DISABLE_SYMLINKS_WARNING = '1'

# 引擎启动三级回退：打包 exe（贴近生产）→ uv run（P0-1 后的解释器/依赖）→ 系统 python（M0 遗留）
$engineExe = Join-Path $root 'build\bin\sidecar\docmind-sidecar.exe'
$engineArgs = @('--host', '127.0.0.1', '--port', "$EnginePort",
    '--token', $token, '--data-dir', $engineData, '--log-level', 'info')
if (Test-Path $engineExe) {
    Write-Host "  引擎来源: exe（$($engineExe)）" -ForegroundColor DarkGray
    $engine = Start-Process -FilePath $engineExe -ArgumentList $engineArgs `
        -PassThru -NoNewWindow -RedirectStandardOutput $engineOut -RedirectStandardError $engineErr
}
elseif (Test-Tool 'uv') {
    Write-Host '  引擎来源: uv run python -m docmind' -ForegroundColor DarkGray
    $engine = Start-Process -FilePath 'uv' -WorkingDirectory (Join-Path $root 'sidecar') `
        -ArgumentList (@('run', 'python', '-X', 'utf8', '-m', 'docmind') + $engineArgs) `
        -PassThru -NoNewWindow -RedirectStandardOutput $engineOut -RedirectStandardError $engineErr
}
else {
    Write-Host '  引擎来源: 系统 python -m docmind' -ForegroundColor DarkGray
    $engine = Start-Process -FilePath 'python' -WorkingDirectory (Join-Path $root 'sidecar') `
        -ArgumentList (@('-X', 'utf8', '-m', 'docmind') + $engineArgs) `
        -PassThru -NoNewWindow -RedirectStandardOutput $engineOut -RedirectStandardError $engineErr
}

$engineReady = Wait-Until -TimeoutSeconds 30 -Condition {
    (Test-Path $engineOut) -and ((Get-Content $engineOut -Raw) -match '"event"')
}
Assert-True $engineReady '引擎打印握手行'

$base = "http://127.0.0.1:$EnginePort"
try {
    $health = Invoke-RestMethod -Uri "$base/healthz" -Headers $headers -TimeoutSec 10
    Assert-True ($health.status -eq 'ok') 'GET /healthz 返回 ok'

    $unauthorized = $false
    try {
        $null = Invoke-RestMethod -Uri "$base/healthz" -TimeoutSec 10
    }
    catch {
        $unauthorized = ($_.Exception.Response.StatusCode.value__ -eq 401)
    }
    Assert-True $unauthorized '缺少 token 时返回 401'

    $docs = Join-Path $root 'testdata\docs'
    if ($script:skipImage) {
        $script:smokeDocs = Join-Path $env:TEMP ("docmind-smoke-docs-" + [guid]::NewGuid())
        New-Item -ItemType Directory -Force -Path $script:smokeDocs | Out-Null
        Get-ChildItem $docs -File | Where-Object { $_.Name -ne 'sample.png' } |
            Copy-Item -Destination $script:smokeDocs
        $docs = $script:smokeDocs
        Write-Host '  CI 模式：语料不含 sample.png（跳过图片 OCR）' -ForegroundColor DarkGray
    }
    $indexResp = Post-Json -Uri "$base/v1/index" -Headers $headers -Body @{
        roots = @(@{ id = 'smoke-root'; path = $docs; display_name = 'docs'; is_dir = $true })
    }
    $job = $indexResp.Content | ConvertFrom-Json
    Assert-True ([bool]$job.job_id) '创建索引任务返回 job_id'

    $script:lastJob = $null
    $done = Wait-Until -TimeoutSeconds 60 -Condition {
        $st = Invoke-RestMethod -Uri "$base/v1/jobs/$($job.job_id)" -Headers $headers -TimeoutSec 10
        $script:lastJob = $st
        $st.state -in @('done', 'failed')
    }
    Assert-True $done '索引任务在 60s 内结束'
    if ($script:lastJob) {
        Assert-True ($script:lastJob.state -eq 'done') "索引任务状态为 done（实际 $($script:lastJob.state)）"
        Assert-True ($script:lastJob.failed -eq 0) '索引没有失败文件'
        Assert-True ($script:lastJob.indexed -ge 2) '至少索引 2 个文件'
    }

    $expected = Get-Content (Join-Path $root 'testdata\expected\answers.json') -Raw -Encoding utf8 | ConvertFrom-Json
    foreach ($case in $expected.questions) {
        $resp = Post-Json -Uri "$base/v1/query" -Headers $headers -Body @{
            question = $case.question
            root_ids = @('smoke-root')
            top_k    = 5
        }
        $events = @()
        foreach ($sseLine in ($resp.Content -split "`n")) {
            if ($sseLine -match '^data: (.+)$') {
                $events += ($Matches[1] | ConvertFrom-Json)
            }
        }
        $answer = ($events | Where-Object { $_.type -eq 'delta' } | ForEach-Object { $_.text }) -join ''
        $citeEvent = $events | Where-Object { $_.type -eq 'citations' } | Select-Object -Last 1
        $doneEvent = $events | Where-Object { $_.type -eq 'done' } | Select-Object -Last 1

        Assert-True ([bool]$doneEvent) "「$($case.question)」收到 done 事件"

        if ($case.expect_no_hit) {
            Assert-True ($doneEvent.no_hit -eq $true) "「$($case.question)」判定为无命中"
            Assert-True (@($citeEvent.citations).Count -eq 0) "「$($case.question)」引用为空"
        }
        else {
            foreach ($kw in $case.expect_keywords) {
                Assert-True ($answer -like "*$kw*") "「$($case.question)」答案含关键字 $kw"
            }
            $citations = @($citeEvent.citations)
            Assert-True ($citations.Count -ge 1) "「$($case.question)」至少 1 条引用"
            $target = $citations | Where-Object { $_.display_name -eq $case.expect_citation_file } | Select-Object -First 1
            Assert-True ([bool]$target) "引用命中 $($case.expect_citation_file)"
            if ($target) {
                Assert-True (Test-Path $target.abs_path) "引用路径真实存在：$($target.display_name)"
            }
        }
    }

    # ---- P1-3：本地 stub LLM，验证 OpenAI 兼容流式 + [1] 引用映射 ----
    $stubPort = $EnginePort + 1
    $stubErr = Join-Path $root '.cache\llm-stub.err'
    $stub = $null
    $stubPy = 'python'
    if (Test-Path (Join-Path $root 'sidecar\.venv\Scripts\python.exe')) {
        $stubPy = Join-Path $root 'sidecar\.venv\Scripts\python.exe'
    }
    if (Test-Path (Join-Path $root 'scripts\llm-stub.py')) {
        $stub = Start-Process -FilePath $stubPy `
            -ArgumentList @((Join-Path $root 'scripts\llm-stub.py'), '--port', "$stubPort") `
            -PassThru -NoNewWindow -RedirectStandardOutput (Join-Path $root '.cache\llm-stub.out') `
            -RedirectStandardError $stubErr
        $stubReady = Wait-Until -TimeoutSeconds 15 -Condition {
            (Test-Path $stubErr) -and ((Get-Content $stubErr -Raw) -match 'listening')
        }
        Assert-True $stubReady "stub LLM 在 $stubPort 就绪"
    }

    if ($stub) {
        try {
            $llmHeaders = @{
                'X-Sidecar-Token' = $token
                'X-Trace-Id'      = 'smoke-trace'
                'X-LLM-Key'       = 'stub-key'
            }
            $llmResp = Post-Json -Uri "$base/v1/query" -Headers $llmHeaders -Body @{
                question = '违约金比例是多少？'
                root_ids = @('smoke-root')
                top_k    = 5
                llm      = @{ base_url = "http://127.0.0.1:$stubPort/v1"; model = 'stub-model'; temperature = 0.2; max_tokens = 256 }
            }
            $llmEvents = @()
            foreach ($sseLine in ($llmResp.Content -split "`n")) {
                if ($sseLine -match '^data: (.+)$') {
                    $llmEvents += ($Matches[1] | ConvertFrom-Json)
                }
            }
            $llmAnswer = ($llmEvents | Where-Object { $_.type -eq 'delta' } | ForEach-Object { $_.text }) -join ''
            $llmCite = $llmEvents | Where-Object { $_.type -eq 'citations' } | Select-Object -Last 1
            $llmDone = $llmEvents | Where-Object { $_.type -eq 'done' } | Select-Object -Last 1
            $llmErrorEvent = $llmEvents | Where-Object { $_.type -eq 'error' } | Select-Object -Last 1

            Assert-True (-not $llmErrorEvent) "LLM 流没有 error 事件"
            Assert-True ($llmAnswer -like '*[1]*') 'P1-3：答案含 [1] 角标'
            Assert-True ([bool]$llmCite) 'P1-3：收到 citations 事件'
            $llmCitations = @($llmCite.citations)
            Assert-True ($llmCitations.Count -ge 1) 'P1-3：至少 1 条引用'
            if ($llmCitations.Count -ge 1) {
                Assert-True (Test-Path $llmCitations[0].abs_path) 'P1-3：引用可定位（abs_path 真实存在）'
            }
            Assert-True ([bool]$llmDone) 'P1-3：收到 done 事件'
            Assert-True ($llmDone.no_hit -eq $false) 'P1-3：done.no_hit=false'
        }
        finally {
            if ($stub -and -not $stub.HasExited) { Stop-Process -Id $stub.Id -Force -ErrorAction SilentlyContinue }
        }
    }
    else {
        Note-Skip 'P1-3 stub LLM 断言（缺少 scripts/llm-stub.py）'
    }

    # ---- P2-2：二次索引增量断言（unchanged == 文件数、indexed == 0） ----
    $reIndex = Post-Json -Uri "$base/v1/index" -Headers $headers -Body @{
        roots = @(@{ id = 'smoke-root'; path = $docs; display_name = 'docs'; is_dir = $true })
    }
    $reJob = $reIndex.Content | ConvertFrom-Json
    Assert-True ([bool]$reJob.job_id) 'P2-2：二次索引返回 job_id'
    $reDone = Wait-Until -TimeoutSeconds 60 -Condition {
        $st = Invoke-RestMethod -Uri "$base/v1/jobs/$($reJob.job_id)" -Headers $headers -TimeoutSec 10
        $script:lastReJob = $st
        $st.state -in @('done', 'failed', 'cancelled')
    }
    Assert-True $reDone 'P2-2：二次索引任务结束'
    if ($script:lastReJob) {
        Assert-True ($script:lastReJob.state -eq 'done') "P2-2：二次索引 done（实际 $($script:lastReJob.state)）"
        Assert-True ($script:lastReJob.indexed -eq 0) "P2-2：二次索引 indexed=0（实际 $($script:lastReJob.indexed)）"
        Assert-True ($script:lastReJob.unchanged -ge 8) "P2-2：unchanged 覆盖全部文件（实际 $($script:lastReJob.unchanged)）"
    }

    # ---- P1-5：媒体语料断言（模型/语言包缺失时 SKIP 并说明，不静默通过） ----
    $caps = Invoke-RestMethod -Uri "$base/v1/capabilities" -Headers $headers -TimeoutSec 10
    $audioReady = ($caps.audio_model_state -eq 'ready') -or ($caps.audio_model_state -eq 'loading')
    $whisperBin = Join-Path $env:DOCMIND_MODELS_DIR ("whisper" + [IO.Path]::DirectorySeparatorChar + "ggml-base.bin")
    if (-not $audioReady -and -not (Test-Path $whisperBin)) {
        Note-Skip 'P1-5 音频断言（whisper 模型未下载：先跑 scripts/fetch-models.ps1）'
    }
    if ($script:skipImage -or $caps.ocr_state -ne 'ready') {
        Note-Skip 'P1-5 图片断言（CI 跳过 / 系统 OCR 语言包不可用）'
    }
    if ($audioReady -or (Test-Path $whisperBin)) {
        $audioResp = Post-Json -Uri "$base/v1/query" -Headers $headers -Body @{
            question = '音频里违约金怎么规定的'
            root_ids = @('smoke-root')
            top_k    = 5
        }
        $audioCites = @()
        foreach ($sseLine in ($audioResp.Content -split "`n")) {
            if ($sseLine -match '^data: (.+)$') {
                $ev = $Matches[1] | ConvertFrom-Json
                if ($ev.type -eq 'citations') { $audioCites = @($ev.citations) }
            }
        }
        $audioCite = $audioCites | Where-Object { $_.rel_path -like '*.mp3' } | Select-Object -First 1
        Assert-True ([bool]$audioCite) 'P1-5：音频引用命中 sample.mp3'
        if ($audioCite) {
            Assert-True ($audioCite.locator -match '^t\d\d:\d\d:\d\d\.\d{3}-') "P1-5：音频 locator 形状（$($audioCite.locator)）"
        }

        # S-12：自然问句没有可检索关键词时，按模态回退到音频文件
        $audioNatural = Post-Json -Uri "$base/v1/query" -Headers $headers -Body @{
            question = '音频里说了什么'
            root_ids = @('smoke-root')
            top_k    = 5
        }
        $naturalCites = @()
        foreach ($sseLine in ($audioNatural.Content -split "`n")) {
            if ($sseLine -match '^data: (.+)$') {
                $ev = $Matches[1] | ConvertFrom-Json
                if ($ev.type -eq 'citations') { $naturalCites = @($ev.citations) }
            }
        }
        $naturalAudio = $naturalCites | Where-Object { $_.rel_path -like '*.mp3' } | Select-Object -First 1
        Assert-True ([bool]$naturalAudio) 'S-12：自然问句「音频里说了什么」命中 sample.mp3'
    }
    if (-not $script:skipImage -and $caps.ocr_state -eq 'ready') {
        $imgResp = Post-Json -Uri "$base/v1/query" -Headers $headers -Body @{
            question = '图片里的合同编号是什么'
            root_ids = @('smoke-root')
            top_k    = 5
        }
        $imgCites = @()
        foreach ($sseLine in ($imgResp.Content -split "`n")) {
            if ($sseLine -match '^data: (.+)$') {
                $ev = $Matches[1] | ConvertFrom-Json
                if ($ev.type -eq 'citations') { $imgCites = @($ev.citations) }
            }
        }
        $imgCite = $imgCites | Where-Object { $_.rel_path -like '*.png' } | Select-Object -First 1
        Assert-True ([bool]$imgCite) 'P1-5：图片引用命中 sample.png'
        if ($imgCite) {
            Assert-True ($imgCite.locator -eq 'page:1') "P1-5：图片 locator（$($imgCite.locator)）"
        }

        # S-12：自然问句没有可检索关键词时，按模态回退到图片文件
        $imgNatural = Post-Json -Uri "$base/v1/query" -Headers $headers -Body @{
            question = '图片里写了什么'
            root_ids = @('smoke-root')
            top_k    = 5
        }
        $imgNaturalCites = @()
        foreach ($sseLine in ($imgNatural.Content -split "`n")) {
            if ($sseLine -match '^data: (.+)$') {
                $ev = $Matches[1] | ConvertFrom-Json
                if ($ev.type -eq 'citations') { $imgNaturalCites = @($ev.citations) }
            }
        }
        $naturalImg = $imgNaturalCites | Where-Object { $_.rel_path -like '*.png' } | Select-Object -First 1
        Assert-True ([bool]$naturalImg) 'S-12：自然问句「图片里写了什么」命中 sample.png'
    }

    # S-12 后续：无内容词的总结问句按文件多样性回退
    $genericResp = Post-Json -Uri "$base/v1/query" -Headers $headers -Body @{
        question = '这个文件主要讲了什么'
        root_ids = @('smoke-root')
        top_k    = 5
    }
    $genericCites = @()
    foreach ($sseLine in ($genericResp.Content -split "`n")) {
        if ($sseLine -match '^data: (.+)$') {
            $ev = $Matches[1] | ConvertFrom-Json
            if ($ev.type -eq 'citations') { $genericCites = @($ev.citations) }
        }
    }
    Assert-True ($genericCites.Count -ge 1) 'S-12b：泛化问句命中至少 1 条引用'
    $genericFiles = @($genericCites | ForEach-Object { $_.rel_path } | Select-Object -Unique)
    Assert-True ($genericFiles.Count -ge 2) "S-12b：泛化问句覆盖至少 2 个文件（实际 $($genericFiles.Count)）"

    $shutdown = Post-Json -Uri "$base/v1/admin/shutdown" -Headers $headers -Body @{}
    Assert-True ($shutdown.StatusCode -eq 200) 'POST /v1/admin/shutdown 返回 200'
}
catch {
    Assert-True $false "引擎契约测试异常：$($_.Exception.Message)"
}
finally {
    $stopped = Wait-Until -TimeoutSeconds 8 -IntervalMs 200 -Condition { $engine.HasExited }
    if (-not $stopped) {
        Stop-Process -Id $engine.Id -Force -ErrorAction SilentlyContinue
    }
    Assert-True $stopped '引擎响应 shutdown 后自行退出'
    if ($script:smokeDocs -and (Test-Path $script:smokeDocs)) {
        Remove-Item -Recurse -Force $script:smokeDocs -ErrorAction SilentlyContinue
    }
}

Write-Host ''
if ($script:skips.Count -gt 0) {
    Write-Host '跳过的步骤：' -ForegroundColor Yellow
    $script:skips | ForEach-Object { Write-Host "  - $_" -ForegroundColor DarkYellow }
}

if ($script:errors.Count -gt 0) {
    Write-Host "SMOKE FAILED（$($script:errors.Count) 项）" -ForegroundColor Red
    $script:errors | ForEach-Object { Write-Host "  - $_" -ForegroundColor Red }
    if ($logPath -and (Test-Path $logPath)) {
        Write-Host '--- app.log 尾部 ---' -ForegroundColor DarkGray
        Get-Content $logPath -Encoding utf8 | Select-Object -Last 15
    }
    if (Test-Path $engineErr) {
        Write-Host '--- sidecar stderr 尾部 ---' -ForegroundColor DarkGray
        Get-Content $engineErr -Encoding utf8 | Select-Object -Last 10
    }
    exit 1
}

Write-Host 'SMOKE OK' -ForegroundColor Green
exit 0
