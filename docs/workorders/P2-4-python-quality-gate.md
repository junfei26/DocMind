# 工作单 P2-4 · Python 质量门禁

| 项 | 值 |
| --- | --- |
| 任务 | P2-4（`docs/backlog.md`） |
| 现状 | 门禁只跑 `ruff check src tests` + `mypy src`；**`ruff format --check` 不在门禁**（基线 10 文件/75 行未格式化）；**pytest 覆盖率没有度量**（实测 80%，但无门槛）；依赖审计两条 `[SKIP]`，`audit.ps1` 的 `pip-audit --path sidecar` 用法也是错的 |
| 预估改动 | Python 10 文件（**纯格式**）+ `pyproject.toml`/`uv.lock` + 脚本 2 + 文档 3 |
| 验收人 | lead（提交前必须贴 `verify.ps1` 汇总，§8.4-29） |

---

## 0. 契约先行（先改 AGENTS.md，再写代码）

### 0.1 §9.2 第 10 步：格式检查真正进门禁

现在写的是 `ruff check .; ruff format --check .`，实现只跑了 check。本单要求两步都跑，且**作用域统一为 `.`**
（当前是 `src tests`，漏了 `sidecar/conftest.py`、`sidecar/entry.py`；实测 `.` 下 `ruff check` 全绿）。

### 0.2 §9.2 第 12 步：覆盖率 ≥ 60% 从"口号"变"门槛"

`pyproject.toml` 增加 `[tool.coverage.*]`，门禁命令显式带 `--cov-fail-under=60`（双保险，不依赖配置解析）。
**基线实测 80%**（81 passed，1932 行中 392 行未覆盖），有 20 个百分点余量。

### 0.3 §9.2 第 17 步：Python 依赖审计改用 `uv audit`

`pip-audit` 的问题（本机实测）：

- 不在 dev 依赖里，门禁只能 SKIP；
- `pip-audit -r requirements` 会走 pip 解析 200+ 包，**在本机挂起 10 分钟以上**（`--no-deps` 也一样）；
- 默认缓存写 `%LOCALAPPDATA%\pip-audit`，本机 ACL 直接 `WinError 5`。

`uv 0.13` 已自带 `uv audit`：实测 `uv audit --no-dev` **1ms 解析 85 包、84 包审计、无已知漏洞**，不需要新增依赖。

**契约改动**：
- §9.1 环境前置：`uv ≥ 0.13`（`uv audit` 要求）；
- §9.2 第 17 步：`pip-audit` → `uv audit --no-dev`（仅生产依赖，不含 pytest/mypy 等 dev 工具）；
- 说明 `uv audit` 目前是 experimental，会有 warning 但可正常判定退出码。

### 0.4 错误/失败口径

- 格式不通过 → 门禁失败（不是 warning）。
- 覆盖率低于 60% → 门禁失败。
- `uv audit` 命中漏洞 → 门禁失败；无法立即升级的，必须在 `docs/backlog.md` 登记豁免（CVE 编号 + 理由），并用 `--ignore-vuln` 精确豁免，禁止 `--ignore` 全量放行。
- 离线环境允许 `verify.ps1 -SkipAudit`（见 §5），但 CI 必须跑。

---

## 1. 目标与验收故事

- `uv run ruff format --check .` 0 diff；`uv run ruff check .` 仍 0 error。
- `uv run pytest` 默认带覆盖率报告，TOTAL ≥ 60%，低于门槛返回非 0。
- 依赖审计一条命令：无已知漏洞；命中时门禁能失败。
- `verify.ps1` 汇总从 **17 通过 / 4 跳过** 变为 **19 通过 / 3 跳过**（剩下：golangci-lint、govulncheck、pnpm audit）。

---

## 2. 范围

### 2.1 修改

| 文件 | 改动 |
| --- | --- |
| `sidecar/pyproject.toml` | dev extra 增加 `pytest-cov`；新增 `[tool.coverage.run]` / `[tool.coverage.report]`（`fail_under = 60`） |
| `sidecar/uv.lock` | `uv lock` 生成 |
| `sidecar/src/**`、`sidecar/tests/**`、`sidecar/conftest.py` | **仅 ruff format 重排**（10 文件，75 行 diff） |
| `scripts/verify.ps1` | pytest 带 coverage；新增 `ruff format --check .`；新增 `python: uv audit`；删除 `pip-audit` SKIP；新增 `-SkipAudit` |
| `scripts/audit.ps1` | 删掉错误的 `pip-audit --path sidecar`，改为 `uv audit --no-dev`；新增 `-PythonOnly` 供 verify 调用 |
| `AGENTS.md` | §9.1 uv 版本、§9.2 第 10/12/17 步口径 |
| `docs/backlog.md` | P2-4 标记完成 + 记录 |

---

## 3. 配置与命令（照抄）

### 3.1 `pyproject.toml`

```toml
[project.optional-dependencies]
dev = [
    "pytest>=8.3",
    "pytest-cov>=6.0",
    ...
]

[tool.coverage.run]
source = ["docmind"]
branch = false

[tool.coverage.report]
fail_under = 60
show_missing = true
skip_covered = true
```

> `source = ["docmind"]` 依赖 `pytest.ini_options.pythonpath = ["src"]`（已存在）。
> 不启用 branch coverage：当前链路是 I/O 编排，分支覆盖收益低，先建立门槛。

### 3.2 门禁命令（`scripts/verify.ps1`）

```powershell
Invoke-Step 'python: pytest' {
    Push-Location (Join-Path $root 'sidecar')
    uv run pytest -q --cov=docmind --cov-report=term-missing --cov-fail-under=60
    Pop-Location
}
Invoke-Step 'python: ruff' {
    Push-Location (Join-Path $root 'sidecar')
    uv run ruff check .
    uv run ruff format --check .
    Pop-Location
}
Invoke-Step 'python: uv audit' {
    & (Join-Path $PSScriptRoot 'audit.ps1') -PythonOnly
}
```

- `ruff check .` 与 `format --check .` 放同一步：任一失败 `$LASTEXITCODE` 非 0。
- 删除 `Skip-Step 'pip-audit' ...`。
- `param()` 增加 `[switch]$SkipAudit`；为真时 `Skip-Step 'python: uv audit' '本地离线（-SkipAudit）'`。

### 3.3 `audit.ps1`

```powershell
[CmdletBinding()]
param([switch]$PythonOnly)

# Python 依赖审计（P2-4）：仅生产依赖，uv >= 0.13
if (Get-Command uv -ErrorAction SilentlyContinue) {
    Write-Host '=== uv audit --no-dev' -ForegroundColor Cyan
    Push-Location (Join-Path $root 'sidecar')
    uv audit --no-dev
    $code = $LASTEXITCODE
    Pop-Location
    if ($code -ne 0) { $failed++ }
}
else {
    Write-Host '[SKIP] uv 未安装，无法执行依赖审计' -ForegroundColor Yellow
}

if ($PythonOnly) { ... 直接收尾 ... }
# 其余 govulncheck / npm 审计保持
```

- 删掉 `pip-audit` 分支（连同 `--path sidecar` 的错误用法）。
- `-PythonOnly` 只跑 Python 段并按其结果退出，供 `verify.ps1` 复用。

---

## 4. 一次性格式化（单独提交）

当前基线：

```
$ uv run ruff format --check .
10 files would be reformatted, 43 files already formatted
```

处理方式：

```powershell
cd sidecar
uv run ruff format .
uv run ruff check .
uv run ruff format --check .   # 0 diff
```

- **只允许格式变化**：提交前用 `git diff --stat` 确认无逻辑改动；禁止顺手改 import/命名。
- 单独一个 `style(sidecar): ruff format 基线` 提交，便于 `git blame` 跳过。

---

## 5. 验收命令

```powershell
. .\scripts\env.ps1
cd sidecar
uv sync --extra dev --frozen
uv run ruff check .
uv run ruff format --check .
uv run pytest -q --cov=docmind --cov-report=term-missing --cov-fail-under=60
uv run mypy src
cd ..
go build ./... ; go vet ./... ; go test ./... -count=1
powershell -ExecutionPolicy Bypass -File scripts\audit.ps1 -PythonOnly
powershell -ExecutionPolicy Bypass -File scripts\verify.ps1   # 期望 19 通过 / 3 跳过 / VERIFY OK
```

**必须贴出的数字**：pytest 总覆盖率（当前 80%）、`uv audit` 审计包数（当前 84）、verify 汇总。

---

## 6. 风险与已知限制

1. **`uv audit` 是 experimental**：warning 会出现在 stderr；若未来 uv 改命令名，只需改 `audit.ps1` 一处。CI 需固定 uv ≥ 0.13。
2. **审计需要网络**：离线 `uv audit` 会失败；本地用 `-SkipAudit`，CI 必须联网跑。
3. **覆盖率会随跳过的媒体测试波动**：缺 whisper 模型/OCR 语言包时 `test_audio`/`test_image` SKIP，覆盖率会降；60% 门槛留了 20 个点余量，若未来逼近门槛，应补测试而不是降门槛。
4. **格式提交噪声**：10 文件/75 行纯空白/换行变化，单独提交并在交付说明标注。
5. **`--cov=docmind` 依赖 `pythonpath=src`**：若未来改 src 布局需同步。
6. **不引入 branch coverage**：先建立"有门槛"的习惯，P2-5 CI 稳定后再评估。

---

## 7. 提交拆分（建议 4 个）

```
docs(agents): P2-4 Python 质量门禁口径（format/coverage/uv audit）
style(sidecar): ruff format 基线（10 文件，仅格式）
build(sidecar): 增加 pytest-cov 与覆盖率门槛
chore(scripts): verify 接入 format/coverage 与 uv audit
```

---

## 8. 自检清单（提交前逐条打勾）

- [ ] `ruff check .` 与 `ruff format --check .` 作用域一致且都为 0
- [ ] pytest 默认命令就带覆盖率（不依赖 CI 额外参数）
- [ ] 覆盖率故意跌破 60% 时门禁真的会失败（临时改 `fail_under=99` 验证一次再恢复）
- [ ] `uv audit` 命中漏洞时 audit.ps1 返回非 0（可用 `--ignore-vuln` 反向验证或 mock 一条假 CVE 记录后移除）
- [ ] `verify.ps1 -SkipAudit` 在离线时仍可跑通，且汇总里是 SKIP 不是 FAIL
- [ ] `uv.lock` 已更新并提交，`uv sync --frozen` 无变更
- [ ] 格式提交只含空白/换行，`git diff --stat` 已核对
- [ ] AGENTS §9.1/§9.2 与实现一致
