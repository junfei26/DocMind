# 工作单 P2-5 · CI（GitHub Actions）

| 项 | 值 |
| --- | --- |
| 任务 | P2-5（`docs/backlog.md`） |
| 现状 | 仓库**没有任何 workflow**；门禁只能手工跑；`-race` 因本机 CGO_ENABLED=0 不可用（ADR 0001）；`uv audit` 需要联网，本地常被跳过 |
| 预估改动 | 新增 `.github/workflows/ci.yml`（2 job）+ `scripts/smoke.ps1` 小改（CI 跳过图片 OCR）+ AGENTS/backlog |
| 验收人 | lead（必须附一次真实 Actions run 的链接/截图与日志摘要） |

---

## 0. 契约先行（先改 AGENTS.md，再写代码）

### 0.1 §3 目录树：新增 `.github/workflows/ci.yml`

### 0.2 §9.2 补充 CI 口径

- **windows job**：完整执行 1–18 步（即 `scripts/verify.ps1`），产物上传。
- **race job**：`ubuntu-latest` + `CGO_ENABLED=1` 跑 `go test ./... -race -count=1`。
  本机 `CGO_ENABLED=0` 无法跑 `-race`（ADR 0001），CI 是唯一的 race 证据来源。
- 已用 `GOOS=linux go build ./...` 与 `GOOS=linux go vet ./...` 验证测试代码可在 Linux 编译；
  `internal/sidecar` 的引擎集成测试在没有 venv/python+fastapi 时会自动 SKIP。
  若 Linux 上出现平台相关失败，回退方案：`windows-latest` + `choco install mingw` 后
  `CGO_ENABLED=1 go test ./... -race`（本机无 gcc，无法预先验证）。

### 0.3 CI 能力边界（必须写进 AGENTS，避免"CI 绿=全部覆盖"的误解）

- **P1-5 图片 OCR 不在 CI 覆盖**：GitHub Windows runner 不能保证有中文 OCR 语言包，
  且 `ocr_state=ready` 只代表"有任一 OCR 引擎"，不保证能识别中文。CI 用
  `DOCMIND_SMOKE_SKIP_IMAGE=1` 跳过 `sample.png` 的索引与断言；本机门禁仍完整覆盖。
- **P1-5 音频在 CI 覆盖**：CI 预下载 whisper `base`（有缓存）；失败则 smoke 自动跳过音频断言。
- LLM 全部走 `scripts/llm-stub.py`，CI 不需要任何密钥。

---

## 1. 目标与验收故事

- push / PR 到 `main` 自动触发；两个 job 全绿。
- `windows-verify` 产出可下载的 `DocMind.exe + sidecar onedir` 构件（保留 7 天）。
- `go-race` 在 Linux 上跑完 `go test ./... -race`（这是仓库第一次有 race 证据）。
- 本地 `verify.ps1` 行为不变（仍 18 通过 / 3 跳过）。
- 冷启动 CI（无缓存）能在 40 分钟内跑完；有缓存时 < 20 分钟。

---

## 2. 范围

### 2.1 新建

| 文件 | 职责 |
| --- | --- |
| `.github/workflows/ci.yml` | `windows-verify` + `go-race` 两个 job |

### 2.2 修改

| 文件 | 改动 |
| --- | --- |
| `scripts/smoke.ps1` | 支持 `DOCMIND_SMOKE_SKIP_IMAGE=1`：用临时语料副本（不含 `sample.png`）建索引，并跳过图片断言 |
| `AGENTS.md` | §3 目录树、§9.2 CI 口径、§9 能力边界 |
| `docs/backlog.md` | P2-5 指向本单 |

---

## 3. Workflow 结构（照抄）

### 3.1 触发与权限

```yaml
name: ci
on:
  push:
    branches: [main]
  pull_request:
  workflow_dispatch:

permissions:
  contents: read

concurrency:
  group: ci-${{ github.ref }}
  cancel-in-progress: true
```

### 3.2 `windows-verify`

```yaml
jobs:
  windows-verify:
    runs-on: windows-latest
    timeout-minutes: 40
    env:
      DOCMIND_SMOKE_SKIP_IMAGE: '1'
    steps:
      - uses: actions/checkout@v4
      - uses: actions/setup-go@v5
        with:
          go-version-file: go.mod
          cache: true
      - uses: actions/setup-node@v4
        with:
          node-version: '24'
          cache: npm
          cache-dependency-path: frontend/package-lock.json
      - uses: astral-sh/setup-uv@v6
        with:
          version: '0.13.9'
          python-version: '3.11'
          enable-cache: true
      - name: Install Wails CLI
        run: |
          go install github.com/wailsapp/wails/v2/cmd/wails@v2.17.1
          "$(go env GOPATH)\bin" | Out-File -FilePath $env:GITHUB_PATH -Encoding utf8 -Append
        shell: pwsh
      - name: Cache models
        uses: actions/cache@v4
        with:
          path: .cache/models
          key: models-whisper-base-${{ hashFiles('sidecar/uv.lock', 'scripts/fetch-models.ps1') }}
          restore-keys: models-whisper-base-
      - name: Sync sidecar deps
        run: uv sync --extra dev --frozen
        working-directory: sidecar
      - name: Fetch models (whisper base)
        run: powershell -ExecutionPolicy Bypass -File scripts/fetch-models.ps1 -Whisper base
        shell: pwsh
      - name: Verify
        run: powershell -ExecutionPolicy Bypass -File scripts/verify.ps1
        shell: pwsh
      - name: Upload artifacts
        uses: actions/upload-artifact@v4
        with:
          name: docmind-windows-x64
          path: |
            build/bin/DocMind.exe
            build/bin/sidecar/**
          retention-days: 7
```

要点：

- `setup-uv` 的 `enable-cache` 缓存 uv 的包缓存；`uv sync` 在 fetch-models 前，因为脚本优先用 `sidecar/.venv`。
- 模型缓存键含 `uv.lock` 与 fetch 脚本哈希；模型名 base 固定。
- `wails` 安装后用 `GITHUB_PATH` 追加 `%GOPATH%\bin`，后续 `verify.ps1` 才能找到 wails。
- job 超时 40 分钟；PyInstaller + smoke 是大头。

### 3.3 `go-race`

```yaml
  go-race:
    runs-on: ubuntu-latest
    timeout-minutes: 15
    env:
      CGO_ENABLED: '1'
    steps:
      - uses: actions/checkout@v4
      - uses: actions/setup-go@v5
        with:
          go-version-file: go.mod
          cache: true
      - name: go test -race
        run: go test ./... -race -count=1
```

> Linux 上 `internal/sidecar` 的引擎集成测试会自动 SKIP（找不到 `Scripts/python.exe`，系统 python 也没有 fastapi）。
> `GOOS=linux go build ./...` 与 `go vet ./...` 本机已通过，测试代码可编译。

---

## 4. `smoke.ps1` 改动（CI 图片跳过）

现状：`$docs = testdata\docs` 直接建索引；缺 OCR 引擎时图片解析会失败，缺中文 OCR 时识别为空导致引用断言失败。

改法：

1. 脚本开头读取 `$skipImage = ($env:DOCMIND_SMOKE_SKIP_IMAGE -eq '1')`。
2. `$docs` 初始化后，若 `$skipImage`：

```powershell
$smokeDocs = Join-Path $env:TEMP ("docmind-smoke-docs-" + [guid]::NewGuid())
New-Item -ItemType Directory -Force -Path $smokeDocs | Out-Null
Get-ChildItem $docs -File | Where-Object { $_.Name -ne 'sample.png' } |
    Copy-Item -Destination $smokeDocs
$docs = $smokeDocs
```

3. P1-5 图片断言条件改为：

```powershell
if ($skipImage -or $caps.ocr_state -ne 'ready') {
    Note-Skip 'P1-5 图片断言（CI 跳过 / 系统 OCR 语言包不可用）'
}
```

4. 临时目录在 `finally` 清理（与 smoke 现有的清理逻辑一致）。

**不改本地默认行为**：不设环境变量时 smoke 与现在完全一致。

---

## 5. 验收

### 5.1 必须贴出的证据

1. 一次真实 GitHub Actions run 的链接（或 `gh run view` 输出摘要）：两个 job 均绿。
2. `windows-verify` 日志尾部：`通过: 18  跳过: 3  失败: 0` + `VERIFY OK`。
3. `go-race` 日志尾部：各包 `ok`，无 `DATA RACE`。
4. artifact 列表：`docmind-windows-x64` 存在，大小合理（约 150–200MB），包含 `DocMind.exe` 与 `sidecar/docmind-sidecar.exe`。
5. 本地 `verify.ps1` 复跑仍 18/3。

### 5.2 冷/热缓存时间

- 冷缓存（首次）：记录总耗时，目标 ≤ 40 min。
- 热缓存（二次 push）：记录总耗时，目标 ≤ 20 min。

### 5.3 PR 检查项（可选但建议）

在 `ci.yml` 里给 `windows-verify` 配 `status` 检查名，PR 页能看到两个 required check。

---

## 6. 风险与已知限制

1. **OCR 覆盖缺口**：CI 不跑图片 OCR（见 §0.3）；这是 runner 能力限制，不是代码缺陷。若未来要覆盖，需在 CI 里 `Add-WindowsCapability` 安装 zh-CN OCR 语言包，成功后去掉 `DOCMIND_SMOKE_SKIP_IMAGE`。
2. **模型下载**：`fetch-models.ps1` 默认走 `hf-mirror.com`，失败会让 job 红；缓存恢复后基本不触发。需要时在脚本里加 2 次重试（本单不强制）。
3. **race 在 Linux**：测试代码已交叉编译通过，但运行时平台差异仍可能暴露（例如路径大小写语义）。若失败，按 §0.2 回退到 windows + mingw。
4. **CI 分钟数**：windows job 约 15–25 分钟；私有仓库要留意额度。
5. **artifact 体积**：onedir 约 168MB，上传耗时；保留 7 天避免堆积。
6. **`uv audit` 联网**：CI 必须联网；本地仍可用 `-SkipAudit`。
7. **不做缓存清理策略**：GitHub cache 10GB 上限，当前只用 models/uv/go/npm，够用。

---

## 7. 提交拆分（建议 3 个）

```
docs(agents): P2-5 CI 口径与能力边界
chore(scripts): smoke 支持 CI 跳过图片 OCR
ci: 新增 windows-verify 与 go-race 工作流
```

---

## 8. 自检清单（提交前逐条打勾）

- [ ] workflow 语法通过（`actionlint` 或 GitHub 解析）
- [ ] `windows-verify` 无缓存冷跑通过，且日志里有 `VERIFY OK`
- [ ] `go-race` 通过且确实带 `-race`（日志可见）
- [ ] artifact 可下载、能解压、内含 exe 与 sidecar
- [ ] `DOCMIND_SMOKE_SKIP_IMAGE=1` 时 smoke 不再索引 `sample.png`，且本地默认行为未变
- [ ] CI 不使用任何密钥；LLM 走 stub
- [ ] 本地 `verify.ps1` 仍 18/3
- [ ] AGENTS §9.2 与 workflow 实际步骤一致（步数、命令、版本）
