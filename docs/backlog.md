# DocMind 后续任务清单（给 AI 的工作单）

> 用法：一次只领一个任务，先读 `AGENTS.md` 对应章节，改动前先跑
> `powershell -ExecutionPolicy Bypass -File scripts/verify.ps1` 确认基线是绿的。
> 每个任务都写了**验收标准**，做不到就不算完成（AGENTS.md §8.4-29）。

当前状态：M0 已跑通（三进程 + 索引 + 流式问答 + 引用 + 无孤儿退出）。
**P0 三件已完成（2026-11-24）**：P0-1 引擎迁移 FastAPI/uvicorn（零依赖 HTTP 层退役）；
P0-2 授权根与索引元数据落 SQLite（app.db / index.db，旧 JSON 一次性导入）；
P0-3 `docmind-sidecar.exe` 打包（onedir，冷启动 ≈2.7s，约 35MB）。
M0 的具体取舍见 `docs/adr/0001-m0-scope.md`（已被 ADR 0002 部分取代）。
**P1-1 已完成（2026-11-24）**：pdf/docx/xlsx/pptx 解析器接入（ingest/pdf.py、office.py、
dispatch.py），结构块落 chunks 表（locator/ title_path/chunk_id 契约化），
testdata/docs 放入四类真实样本；文本类改为逐行结构块。

**P1-2 / P1-3 已完成（2026-11-24）**：结构优先切块（<128 合并、512/64 重叠，
S-9 关闭）、fastembed bge-small-zh-v1.5 向量（sqlite-vec 0002 迁移，cosine）、
FTS5 中文 bigram + BM25、RRF 融合；OpenAI 兼容 SSE 流式回答（`/v1/query` 契约
新增 llm 参数与 X-LLM-Key 头），无命中短路、流开始后不重试；smoke 加 stub LLM
断言 [1] 角标。嵌入模型默认离线未缓存时自动降级 FTS（capabilities.model_state 上报）。

**P1-2 / P1-3 收尾（2026-11-25）**：config.yaml 的 `rag` 段真正接线——`min_score`
（检索阈值）、`chunk_size`/`chunk_overlap`（索引切块）、`max_context_tokens`（上下文预算）
经请求下发，改配置即生效；P1 到引擎补上 `X-LLM-Key` 透传（过渡实现读
`DOCMIND_LLM_KEY`，P1-4 接凭据管理器后替换）；HF Xet 缓存收进
`<data>/models/hf/xet`，模型下载不再污染 `%USERPROFILE%\.cache`。

---

## P0 — 先修这三件（不修会持续误导后续开发）

### P0-1 引擎迁移到 FastAPI，恢复契约

- **目标**：`sidecar/src/docmind/server.py` 从标准库 `http.server` 换成 FastAPI + uvicorn；
  `http_types.RequestContext` 的手写校验换成 Pydantic 模型（新建 `schemas/`）。
- **涉及**：`sidecar/server.py`、`sidecar/api/*`、`sidecar/schemas/`、`sidecar/pyproject.toml`
- **验收**：
  - `uv run pytest -q` 全绿（含现有 `tests/test_contract.py`，必要时改为 TestClient 版）
  - `powershell -File scripts/smoke.ps1` 仍全绿（对外行为不变）
  - `scripts/check-openapi.ps1` 一致
- **依赖**：能安装第三方依赖（`uv sync` 成功）

### P0-2 索引落 SQLite，替掉 roots.json / index.json

- **目标**：按 `docs/db-schema.md` 建 `app.db`（P1）与 `index.db`（P2），迁移现有实现。
- **涉及**：`internal/store/`、`sidecar/src/docmind/index/store.py`
- **验收**：
  - 迁移脚本 `NNNN_*.sql` 可从空库建出全部表
  - 重启后会话/根目录/索引不丢
  - `go test ./...` + `pytest` 全绿
- **注意**：两个库分属两个进程，禁止跨进程同写一个文件（AGENTS.md §3.1）

### P0-3 打包 Python 引擎为 exe

- **目标**：`scripts/build-sidecar.ps1` 产出 `build/bin/sidecar/docmind-sidecar.exe`（onedir）。
- **验收**：
  - `DOCMIND_STRICT_SIDECAR=1` 下启动应用，`app.log` 出现 `exe=docmind-sidecar` 且 `引擎就绪`
  - 安装包体积 ≤ 180MB（不含模型）
- **依赖**：PyInstaller 可用

---

## P1 — 真正的 RAG（把"检索摘要"换成模型回答）

### P1-1 解析器：PDF / Word / Excel / PPT

- **目标**：`sidecar/src/docmind/ingest/` 增加 `pdf.py` / `office.py`，按 `AGENTS.md §2.2` 选型
  （`pypdf` + `pdfplumber`、`python-docx`、`openpyxl`、`python-pptx`）。
- **必须**：`locator` 按 §7.3 输出 `p12`（页）、`para:N`（段落）、`sheet:S1!r1:rN`、`slide:7`、`line:N`（纯文本）；每块带 `title_path`。
- **验收**：`testdata/` 放入真实的 pdf/docx/xlsx/pptx 各一份（含一份中文 PDF），`pytest` 能断言
  「文本非空 + locator 形状正确 + 序号递增 + 中文可还原」。样本可用
  `python testdata/make-fixtures.py` 重新生成（纯标准库，无外部依赖）。

### P1-2 切块 + 向量索引

- **目标**：结构优先切块（512 tokens / overlap 64），`sqlite-vec` 存向量，FTS5 关键词兜底 + RRF 融合。
- **涉及**：`sidecar/src/docmind/chunking/`、`embedding/`、`index/`
- **验收**：
  - `chunk_id` 可复现（同一文件两次索引得到相同 id）
  - 文本类（txt/md/csv）改为按段落累积到 512 tokens 再切，替换 P1-1 的"每个非空行一块"（见 S-9）
  - 向量检索为空时 FTS5 仍能出结果
  - 模型只加载一次（进程内单例），二次检索首字延迟显著下降

### P1-3 LLM 接入 + 引用映射

- **目标**：OpenAI 兼容 SSE 流式回答；**编号 → citation 由后端生成**，模型只输出 `[1]`。
- **涉及**：`sidecar/src/docmind/llm/`、`rag/prompt.py`、`rag/prompts/*.md`
- **必须**：
  - 无命中回答"未在所选文件中找到相关内容"，`citations=[]`
  - prompt 里不出现 `abs_path`（只给别名 + locator）
  - 流式开始后不重试（AGENTS.md §5.4）
- **验收**：`smoke.ps1` 加入"答案含 `[1]` 且 citation 可定位"断言

### P1-4 API Key 落 Windows 凭据管理器 ✅（2026-11-25 完成）

- **目标**：`SetAPIKey` / `HasAPIKey` / `TestLLM` 从 `E_NOT_IMPLEMENTED` 变成真实实现，
  用 `github.com/zalando/go-keyring`，Key 只在 P1 内存 + 每次请求 header 传给 P2。
- **验收**：
  - `config.yaml`、日志、崩溃报告里搜不到 Key
  - 删 Key 后提问返回 `E_LLM_UNAUTHORIZED` 并引导去设置页
- **落地说明**：`internal/security/keyring.go`（zalando/go-keyring v0.2.8，service
  `com.docmind.app`，account=provider）；`DOCMIND_LLM_KEY` 过渡路径已按 §8.2-10 删除；
  `TestLLM` 用 `GET {base_url}/models` 做连通性判定；`GetSettings.HasAPIKey` 补填。

### P1-5 音频转写与图片 OCR ✅（2026-11-28 完成，方案 C）

- **工作单**：[`docs/workorders/P1-5-audio-ocr.md`](workorders/P1-5-audio-ocr.md)（**方案 C**：whisper.cpp + Windows.Media.Ocr）
- **选型依据**：faster-whisper + rapidocr 实测约 304MB、裁剪后仍 215MB，超 180MB 预算 2.1 倍；
  方案 C 约 +12MB（音频 11 + OCR 1.1），见 [`P1-5-feasibility.md`](workorders/P1-5-feasibility.md)。
- **目标**：音频用 `pywhispercpp` + `miniaudio`（无 PyAV/ffmpeg），图片用系统 OCR（无需模型）；音频引用定位到时间段。
- **验收**：`testdata/sample.mp3`、`sample.png` 能被命中，citation 的 `locator` 是
  `t00:00:12.400-00:00:18.000` / `page:1`；包体 ≤180MB；重依赖懒加载。
- **验收后修复（2026-11-28）**：whisper 模型下载后落平铺文件（避免离线每次启动重试 ~22s）；
  `ingest.max_file_mb` / `ingest.audio_max_minutes` 经 `/v1/index.options` 真正生效；
  取消检查接 `JobRegistry` 状态（P2-2 接入取消接口后自动生效）；样本生成器固定 zip 时间戳，产物可复现。

---

## P2 — 体验与工程质量

### P2-1 设置页与会话列表 ✅（设置页 2026-11-27 / 会话列表 2026-11-28 完成）

- **工作单（设置页，已完成）**：[`docs/workorders/P2-1-settings-page.md`](workorders/P2-1-settings-page.md)
- **工作单（会话列表）**：[`docs/workorders/P2-1b-session-list.md`](workorders/P2-1b-session-list.md)（含消息持久化与 `Ask(sessionID)`）
- **目标**：前端新增 `SettingsView.vue`（LLM 地址/模型/Key/温度、RAG 参数）与左侧会话列表。
- **注意**：原记录「`GetSettings/SaveSettings` 的 DTO 字段名是 Go 结构体名」已核实为**不成立**——`Settings`
  带 json tag，Wails 生成的是 snake_case（`llm/rag/ui/privacy/has_api_key`），无需改 DTO；
  但 UI 侧仍应在 `types/models.ts` 自定义 interface，避免 `config.*` 生成类泄漏进组件。
- **验收后修复（2026-11-28）**：`ListSessions` 加 `rowid` 兜底排序（同毫秒不抖）；`ListMessages` 对不存在会话返回
  `E_NOT_FOUND`；旧流事件按 `message_id` 缓冲隔离，切换会话不再产生幽灵消息；空内容取消不落库；
  修复 `docs/backlog.md` / `docs/db-schema.md` 的 BOM 与 AGENTS 中重复的 `ListMessages` 行。

### P2-2 索引增量与取消 ✅（2026-11-28 完成）

- **工作单**：[`docs/workorders/P2-2-incremental-cancel.md`](workorders/P2-2-incremental-cancel.md)
- **目标**：`size + mtime` 快筛 + `sha256` 惰性校验；删除文件软删；`POST /v1/jobs/{id}/cancel` 真正生效；同 root 并发拦截 `E_CONFLICT`。
- **验收**：同一目录二次索引 `unchanged=全部`、不加载嵌入模型；取消后 5s 内停止、无残留线程、UI 回到可输入状态。
- **验收后修复（2026-11-28）**：子目录不可读（`os.walk` onerror）时跳过软删；变更文件复用已算 `sha256`（避免二次读）；
  取消时 `stage` 收尾为 `done`（Go 轮询据此等最终计数）；检索兜底过滤 `chunks.deleted_at`；
  补旧库 0003 迁移与遍历失败用例。

### P2-3 前端质量门禁 ✅（2026-11-28 完成）

- **工作单**：[`docs/workorders/P2-3-frontend-quality-gate.md`](workorders/P2-3-frontend-quality-gate.md)
- **目标**：接 eslint 9（flat config）+ vitest 3，补 `CitationCard` / `Composer` / 会话与聊天 store 的测试；`frontend/wailsjs` 生成物入库，解决新克隆 typecheck 失败。
- **验收**：`scripts/verify.ps1` 里 eslint / vitest 从 `[SKIP]` 变 `[OK]`，汇总 17 通过 / 4 跳过；幽灵消息回归用例可失败可恢复。
- **完成记录**：eslint 9.39.5 + vitest 3.2.7（精确版本）落地，17 个用例全过；`wailsjs` 入库（28f3e9b）并在门禁加 `wailsjs up-to-date` 同步校验；新克隆（worktree）`npm install && npm run typecheck` 通过；幽灵消息回归用例经"禁用修复→失败→恢复"自检有效。

### P2-4 Python 质量门禁 ✅（2026-11-28 完成）

- **工作单**：[`docs/workorders/P2-4-python-quality-gate.md`](workorders/P2-4-python-quality-gate.md)
- **目标**：`ruff check .` + `ruff format --check .` 同时进门禁；pytest 覆盖率 ≥ 60%（基线 80%）；依赖审计改用 `uv audit --no-dev`（替代不可用的 pip-audit）。
- **完成记录**：覆盖率 78.52%（76 passed / 5 skipped，`--cov-fail-under=60` 硬门槛，99% 反向验证非 0）；format 基线 10 文件纯格式化（AST 对比零差异）；`uv audit` 86 包无已知漏洞（漏洞命中经 requests==2.3.0 探针验证 exit 1）；`-SkipAudit` 离线路径 SKIP 而非 FAIL。汇总 **18 通过 / 3 跳过**（工作单预估 19 系笔误：ruff check+format 同一步、uv audit 替换 pip-audit SKIP，净 +1 步）。

### P2-5 CI ✅（2026-11-28 完成）

- **工作单**：[`docs/workorders/P2-5-ci.md`](workorders/P2-5-ci.md)
- **目标**：GitHub Actions（windows-latest）：`verify.ps1` 全流程 + `go test -race`（ubuntu job 开 CGO）+ 产物上传；CI 跳过图片 OCR（runner 语言包不可控）。
- **完成证据**（run [`46126946747`](https://github.com/junfei26/DocMind/actions/runs/46126946747)，commit `2b48f11`）：
  - `windows-verify` **success**：日志 `VERIFY OK`、`[FAIL]` 0 条；产物 `docmind-windows-x64` **85,913,392 B**，含 `DocMind.exe`（16,261,632 B）与 `sidecar/docmind-sidecar.exe`（16,032,863 B），共 671 条目。
  - `go-race` **success**：`apperr/binding/client/security/sidecar/store` 全部 `ok`，无 `DATA RACE`。
- **CI 排障记录（均已修）**：whisper 平铺落盘先 resolve 符号链接（Windows runner 上 HF 返回相对 symlink）；两条 Linux 上写死 `D:\` 路径的测试改用 `filepath.Join`；CI Node 20 → **24**（`jsdom@31` engines 要求 `^22.22.2 || ^24.15.0 || >=26`，`undici@8` 在 import 时用 Node 22+ 的 zstd）；smoke 与新克隆 `//go:embed frontend/dist` 缺目录问题由 `scripts/ensure-frontend-dist.ps1` 兜底；`test_image` 在 `DOCMIND_SMOKE_SKIP_IMAGE=1` 时跳过（runner 只有非中文 OCR）。

---

## 附：已知小问题（随手可修）

| 编号 | 问题 | 位置 |
| --- | --- | --- |
| S-1 | ~~契约写 pnpm，M0 实际用 npm~~ | 已解决（2026-12-06）：`pnpm-lock.yaml` + `packageManager: pnpm@9.15.9`，Wails/verify/audit/CI 全部切 pnpm，`package-lock.json` 删除 |
| S-2 | ~~`docs/db-schema.md` 仍是规划态~~ | 已随 P0-2 更新为落地态（2026-11-24） |
| S-3 | ~~纯文本的 `locator` 用了 `line:N`，契约 §7.3 未定义~~ | 已随 P1-1 登记进 §7.3（含 Word→para:N 理由，2026-11-24） |
| S-4 | ~~`GetDiagnostics` / `E_NOT_IMPLEMENTED` 未纳入 §11-A 全部条目~~ | 已关闭（2026-12-06）：代码中已无 `GetDiagnostics`；`E_NOT_IMPLEMENTED` 仅作为保留错误码，§11-A 无需补齐 |
| S-5 | smoke Phase A 在受限沙箱会 SKIP | 保留（属预期），在 PR 里说明 |
| S-6 | ~~前端 `M0` 徽标文案硬编码在 locales 里，接 LLM 后要删~~ | 已修（2026-12-06）：改为 `localSummaryBadge`「本地检索摘要（未配置大模型）」，不再出现 M0 字样 |
| S-7 | ~~`.gitattributes` 只加了二进制规则（PDF/Office/图片），脚本与文本的换行策略仍未统一~~ | 已落地（2026-12-06）：`.gitattributes` 增加代码/文档 LF、`.ps1/.cmd/.bat` CRLF 规则；`git status` 无大规模假脏 |
| S-8 | ~~中文 PDF 无样本：CJK 文本提取（ToUnicode）未验证，核心场景有盲区~~ | 已补 `testdata/docs/采购合同-中文.pdf`（非嵌入 Identity-H CIDFontType2 + 非平凡 ToUnicode CMap，纯标准库生成，可用 `python testdata/make-fixtures.py` 重建）；`test_cn_pdf_extracts_chinese_via_tounicode` 覆盖 pdfplumber 路径、`test_cn_pdf_pypdf_fallback_also_decodes_chinese` 覆盖 pypdf 回退路径，两条都断言中文原文且不得出现 `(cid:`（2026-11-24） |
| S-9 | ~~文本类当前"每个非空行一块"~~ | 已随 P1-2 结构优先切块关闭（相邻同标题块合并，§7.3） |
| S-10 | ~~ollama 免 Key 走 M0~~ | 已修（2026-11-27）：llmConfig 以地址+模型为启用条件，TestLLM/llmProbe 对 ollama 免 Key，UI 徽标按 provider 切换 |
| S-11 | ~~音频模型档位（tiny/base/small）进设置页 + 下载进度 UI~~ | 已解决（2026-12-06）：`audio.model` 进 config/Settings，设置页可选档位；P2 新增 `GET/POST /v1/models/audio(/download)`，后台流式下载并按字节轮询进度；切换档位保存后 P1 异步重启引擎，`DOCMIND_WHISPER_MODEL` 由 P1 注入。设置页手工回归通过（2026-12-06，commit `18b09ea`） |
| S-12 | ~~bigram 检索对自然问句覆盖不足（如「图片里写了什么」被守卫拦截）~~ | 已解决（2026-12-06）：常规两路为空且问题点名图片/音频时，按模态回退到该模态文件的向量候选（下限 0.2）；`图片里写了什么`→`sample.png`、`音频里说了什么`→`sample.mp3`，无关问题仍 no_hit；smoke 两条断言 + `test_retrieval_modality.py` 覆盖，契约见 AGENTS §7.4 |
| S-13 | ~~`POST /v1/index/compact` 未实现：软删 chunk 占空间~~ | 已解决（2026-12-06）：实现 `IndexStore.compact()`（清理软删 files/chunks + VACUUM，幂等），新增 `POST /v1/index/compact` 返回 `{chunks_purged, files_purged}`，openapi/单测/HTTP E2E 覆盖（软删 1 文件 → `1/1`，二次调用 `0/0`） |
| S-14 | ~~泛化总结问句（「这个文件主要讲了什么」「帮我总结一下」）被严格检索挡成 no_hit~~ | 已解决（2026-12-06）：强总结意图且无内容词时，按文件多样性取向量候选（下限 0.25，每文件先取最高分）；含内容词仍先常规检索；smoke 断言覆盖至少 2 个文件 |
| S-15 | ~~普通文件未执行 `ingest.max_file_mb`：600MB 文本会被读入并记为 failed~~ | 已修复（2026-12-12）：scan 在 sha256/parse 前统一大小守卫，超限按 skipped 计数并返回原因；单测 `test_scan_skips_file_over_max_size` 覆盖 |
| S-16 | 大文件夹性能/边界验收 | 已验收 P2（2026-12-12）：5,000 files / 5.25GB 全量 421.4s、内存峰值 WS 280MB / Private 737MB；增量 1.1s；取消 1s；根目录丢失不软删；报告见 [`docs/perf/2026-12-12-large-folder.md`](perf/2026-12-12-large-folder.md)。P1/UI 层未自动化，待真实窗口手工确认 |
| S-17 | ~~引用卡片「定位」点击无反应，「打开」偶发失败，且无法选择应用~~ | 部分可用（2026-12-12）：定位改为 `explorer.exe /select,` + 独立路径参数；「选择应用…」可选取任意 `.exe` 并记录请求日志。当前 Windows 会话仍不显示 DocMind 启动的子进程窗口（手动 Edge/explorer 正常，Notepad AppX 自身崩溃）；外部打开/定位未闭环，由 S-18 内置预览兜底 |
| S-18 | ~~当前 Windows 会话无法显示 DocMind 子进程窗口，外部应用/定位不可用~~ | 已验收（2026-12-12）：引用卡片「预览」内置渲染文本/图片/PDF/音频（`ReadPreview` 只读、根目录校验、文本 2MB 截断、二进制 20MB 上限）；HTML 按源码显示防注入；用户手工验收通过 |

---

## 每个任务的完成定义（DoD）

1. 代码 + 测试 + 需要的文档（`docs/openapi.yaml`、`docs/events.md`、AGENTS.md 若改契约）
2. `powershell -ExecutionPolicy Bypass -File scripts/verify.ps1` 全绿（`[SKIP]` 必须写明原因）
3. 交付说明四段：改了什么 / 为什么 / 怎么验证（贴命令与输出）/ 未做与风险
