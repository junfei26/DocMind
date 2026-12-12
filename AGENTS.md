# AGENTS.md — DocMind 本地文档问答桌面应用 · 工程契约

> **本文件是本仓库的唯一工程契约（Single Source of Truth）。**
> 任何 AI 编码代理（Claude Code / Codex / Cursor / Copilot / Gemini CLI…）与人类开发者，在写第一行代码之前必须完整读完本文件，并在每次交付前逐条自查。
>
> - 与本文件冲突的代码，一律视为 **bug**，不是"另一种做法"。
> - 需要变更约定时：**先改本文件**（写明理由与影响面），再改代码。
> - **端口、路径、字段名、事件名、错误码只能从本文件查**。禁止凭记忆、猜测或"看起来更合理"而新增。
> - 本文件缺规格时**停下来问人**，不要自己发明（发明出来的东西会成为后续所有 AI 的污染源）。

| 项 | 值 |
| --- | --- |
| 项目代号 | `DocMind`（全局替换时一起替换，不许混用别名） |
| 交付形态 | Windows 10/11 x64 桌面应用（代码保持可移植，但**只验收 Windows**） |
| 契约版本 | `1.0`（2026-11-24） |
| 需求对应 | 技术栈与目录 → §2 §3；命名与错误处理 → §4 §5；进程与端口 → §6；禁止事项 → §8；验收命令 → §9 |

---

## 0. 给 AI 的 5 分钟上手顺序

1. 读本文件 §1–§9（不要跳读 §6、§8、§9）。
2. 读实际版本事实：`go.mod`、`frontend/package.json`、`sidecar/pyproject.toml`、`wails.json`。
3. 读契约接口：`docs/openapi.yaml`（P1↔P2）、`docs/events.md`（P1→UI）。
4. 跑一次门禁：`powershell -ExecutionPolicy Bypass -File scripts/verify.ps1`，确认基线是绿的，再动手。
5. 定位改动用 `rg`，**先找现有实现，禁止重复造轮子**。

---

## 1. 产品边界

### 1.1 一句话定义

用户选择一个文件或文件夹，在对话框提出一个问题，应用**只基于所选内容**作答，并在答案下方给出**可点击、可定位的文件路径与原文引用**。

### 1.2 主流程（P0，必须端到端打通）

1. 用户点「添加文件 / 添加文件夹」→ 系统对话框选路径 → 路径加入"已授权根目录"列表（持久化）。
2. 后台自动（或用户手动点「建立索引」）扫描根目录内的白名单文件类型 → 解析 → 切块 → 计算向量 → 写入本地索引库。
3. 索引过程有进度（扫描 / 解析 / 切块 / 嵌入 / 落库）与可取消。
4. 用户在对话框提问 → 检索 top_k 片段 → 调用 LLM 流式作答 → 首字延迟可见。
5. 答案下方渲染引用卡片：序号、文件名、相对路径、页码或音频时间段、命中片段、相似度分值，点击可"在资源管理器中定位"。
6. 答案中允许出现 `[1] [2]` 角标，点击滚动到对应引用卡片。
7. 全程可离线配置（本地模型/Ollama），也支持 OpenAI 兼容在线接口。

### 1.3 验收故事（Given / When / Then）

- **G** 已授权 `testdata/`，已建索引 / **W** 提问"合同里的违约金比例是多少" / **T** 答案包含该比例，且至少 1 条引用的 `abs_path` 指向 `testdata/sample.pdf` 且文件真实存在。
- **G** 文件夹内有 `.pdf/.docx/.xlsx/.pptx/.mp3/.png` / **W** 提问 / **T** 六类内容都可被检索命中（各 1 条用例）。
- **G** 提问内容不在所选文件中 / **W** 提问 / **T** 回答明确说明"未在所选文件中找到相关内容"，**引用列表为空，不得编造**。
- **G** 索引进行中 / **W** 关闭主窗口 / **T** 5 秒内退出，`docmind-sidecar` 进程不残留，无崩溃弹窗。
- **G** 已删掉某个 API Key / **W** 提问 / **T** 提示 `E_LLM_UNAUTHORIZED` + 引导打开设置，而不是空白错误。

### 1.4 非目标（v0.1 明确不做，AI 不得自行扩展）

云同步、多用户/权限体系、协作、移动端、macOS/Linux 打包、修改或写回用户原文件、在线教育/知识图谱、Agent 自主规划、插件市场。

---

## 2. 技术栈（版本锁定）

**版本以 lockfile / `go.mod` / `pyproject.toml` 为准**；本表给的是主版本与选型理由。任何偏离都要在本文件登记。

### 2.1 三层

| 层 | 技术 | 主版本 | 选型理由 / 约束 |
| --- | --- | --- | --- |
| 桌面壳 P1 | **Wails v2** | v2.10.x | 单二进制、WebView2、Go 直连前端绑定；**禁用 v3 alpha** |
| 语言 P1 | Go | 1.26.12（`go.mod` 锁定；含 stdlib 安全补丁，govulncheck 要求） | 禁止使用新版本独有语法/标准库 |
| 前端 P3 | Vue 3 + TypeScript + Vite | Vue 3.5 / TS 5.6 / Vite 6 | `strict: true`、`noUncheckedIndexedAccess: true` |
| 状态 | Pinia | 2.x | 禁止引入 Vuex |
| 样式 | 原生 CSS + CSS 变量（scoped） | — | 不引入 Tailwind/UI 框架，避免风格漂移 |
| 包管理（前端） | **pnpm**（`packageManager: pnpm@9.15.9`） | 9.15.9 | 禁止 npm/yarn 混用；S-1 已完成迁移，锁文件为 `frontend/pnpm-lock.yaml` |
| 引擎 P2 | **Python** | 3.11.x（64-bit） | 3.12+ 的第三方轮子兼容性未验证 |
| 依赖管理（P2） | **uv** + `pyproject.toml` + `uv.lock` | — | 只用 uv，禁止 pip/conda/poetry 混装 |
| 服务框架 | FastAPI + uvicorn | FastAPI 0.115 / uvicorn 0.32 | **单 worker、单进程** |
| ASGI 并发 | asyncio + `anyio.to_thread` | — | CPU 密集任务走进程池，见 §7.6 |

### 2.2 文档解析（P2）

| 类型 | 库 | 备注 |
| --- | --- | --- |
| PDF | `pypdf`（提取文本）+ `pdfplumber`（页级/表格） | **不用 PyMuPDF**（AGPL，商用授权风险） |
| Word | `python-docx` | 提取段落 + 表格 + 标题层级 |
| Excel | `openpyxl` | 逐 sheet 转文本，跳过公式缓存缺失的单元格 |
| PPT | `python-pptx` | 按 slide 提取文本框 + 备注 |
| Markdown/文本/CSV | 标准库 + `chardet` 检测编码 | UTF-8 优先、BOM 处理 |
| HTML | `beautifulsoup4` + `lxml` | 去脚本样式 |
| 音频 | `whisper.cpp`（`pywhispercpp`，无 torch） | 模型首次下载到 `<data>/models/whisper`；**不用 faster-whisper**（ctranslate2 + PyAV 约 150MB，超预算，见 `docs/workorders/P1-5-feasibility.md`） |
| 图片 | `Windows.Media.Ocr`（系统 OCR） | 依赖系统 OCR 语言包；缺失时报 `E_INGEST_PARSE_FAILED` 并提示安装，**不静默跳过**；**不用 rapidocr**（cv2 单文件 90MB，见可行性报告） |
| 文件类型探测 | 扩展名白名单 + `python-magic`（可选，仅做二次校验） | 以扩展名为准，magic 不匹配只告警 |

### 2.3 检索与模型

| 能力 | 选型 | 约束 |
| --- | --- | --- |
| 向量库 | `sqlite-vec`（SQLite 扩展）+ `sqlite3` | 零服务、单文件、可备份；禁止引入 Chroma/Milvus/ES |
| 嵌入模型 | `fastembed`（ONNX Runtime），默认 `BAAI/bge-small-zh-v1.5` | **禁止 torch 依赖**（打包体积红线） |
| 重排（可选） | 默认关闭；开启时用 `bge-reranker-base` ONNX | 关闭时链路必须完整可用 |
| LLM | OpenAI 兼容 `/v1/chat/completions`（SSE 流式） | 供应商可配：DeepSeek / OpenAI / Ollama / vLLM |
| 关键词兜底 | SQLite FTS5（BM25）与向量做 RRF 融合 | 允许向量检索为空时仍有结果 |

### 2.4 Go 侧依赖（白名单，新增需登记）

`github.com/wailsapp/wails/v2`、`modernc.org/sqlite`（纯 Go，无 CGO）、`github.com/zalando/go-keyring`、`golang.org/x/sys/windows`（Job Object）、`gopkg.in/yaml.v3`、`github.com/google/uuid`、`go.uber.org/zap`（结构化日志）、`github.com/stretchr/testify`（测试）。

### 2.5 硬约束

- **CGO 必须关闭**（`CGO_ENABLED=0`），保证交叉构建与单文件分发。
- Python **必须** 用 PyInstaller 打成 `docmind-sidecar.exe`（`onedir` 模式，非 `onefile`，冷启动 < 3s），随安装包分发；**用户机器不需要装 Python**。
- 模型权重不打进安装包，首次使用时下载到数据目录（见 §11-B），并提供离线导入。
- 依赖体积预算：安装包 ≤ 180MB（不含模型），超出必须在 PR 里说明取舍。
  P1-5 后包体约 175MB（音频 +11MB、OCR +1.1MB），余量约 5MB；后续任何新增体积需先写 ADR 说明取舍。

---

## 3. 目录结构与职责边界

```
searching/
├── AGENTS.md                    # 本文件（唯一契约）
├── README.md                    # 给人看的：安装、截图、已知限制
├── wails.json                   # Wails 配置（devServer 端口等，见 §6.2）
├── go.mod / go.sum
├── Taskfile.yml                 # 可选：任务别名，逻辑以 scripts/*.ps1 为准
│
├── main.go                     # P1 入口：只做装配，不写业务（Wails CLI 要求 main 包在根目录）
├── internal/                    # P1 业务（禁止被 frontend 直接感知内部结构）
│   ├── app/                     # Wails App 生命周期、单实例、窗口
│   ├── binding/                 # 暴露给前端的 DTO 与方法（唯一对外出口）
│   ├── sidecar/                 # 子进程监管：启动/握手/健康/重启/优雅退出/Job Object
│   ├── client/                  # 调 P2 的 HTTP 客户端（注入 token、trace、超时、重试）
│   ├── security/                # 路径授权校验、密钥读写（keyring）、脱敏
│   ├── store/                   # app.db（会话、消息、根目录、设置）+ 迁移（sessions.go 会话/消息 CRUD）
│   ├── config/                  # config.yaml 读写与默认值
│   ├── event/                   # 事件名常量 + 发送封装
│   ├── apperr/                  # 错误类型、错误码、HTTP 映射
│   └── logging/                 # zap 初始化、滚动、trace_id
│
├── frontend/                    # P3（只与 P1 通信）
│   ├── package.json / pnpm-lock.yaml
│   ├── vite.config.ts
│   ├── index.html
│   ├── wailsjs/                 # ⚠ Wails 生成物，入库但禁止手改（P2-3，见 §3.1）
│   └── src/
│       ├── main.ts / App.vue
│       ├── api/                 # 绑定方法包装层（组件禁止直接调 window.go.*）
│       ├── stores/              # chat.store.ts / root.store.ts / settings.store.ts
│       ├── composables/         # useChatStream.ts / useEventBridge.ts
│       ├── components/          # 通用组件（CitationCard.vue …）
│       ├── views/               # 页面级（ChatView.vue / SettingsView.vue）
│       ├── types/               # 由 openapi/types 生成的类型 + 本地 UI 类型
│       ├── locales/zh-CN.ts     # 唯一面向用户的文案来源
│       └── styles/
│
├── sidecar/                     # P2
│   ├── pyproject.toml / uv.lock
│   ├── pyinstaller.spec
│   ├── src/docmind/
│   │   ├── __main__.py          # 入口：解析参数 → 启动 uvicorn → stdout 握手
│   │   ├── server.py            # FastAPI 实例、中间件、异常处理器、路由注册
│   │   ├── settings.py          # 运行参数（来自 CLI，不读 config.yaml）
│   │   ├── telemetry.py         # trace_id / 结构化日志（禁止上报）
│   │   ├── api/                 # routes_health.py / routes_index.py / routes_query.py / routes_admin.py
│   │   ├── schemas/             # 全部 Pydantic 模型（API 边界唯一真相）
│   │   ├── ingest/              # dispatch.py + pdf.py + office.py + audio.py + image.py + text.py
│   │   ├── chunking/            # splitter.py（结构优先）+ tokenizer.py
│   │   ├── embedding/           # encoder.py（fastembed 封装、批量、缓存）
│   │   ├── index/               # store.py（sqlite-vec + FTS5）、schema.sql、migrate.py
│   │   ├── rag/                 # retriever.py / fusion.py / prompt.py / prompts/*.md / citation.py
│   │   ├── llm/                 # client.py（OpenAI 兼容 SSE）、errors.py
│   │   └── errors.py            # DocMindError 体系 + 错误码
│   └── tests/                   # pytest：unit / contract / fixtures
│
├── build/                       # Wails 资源 + 打包产物
│   ├── appicon.png
│   ├── windows/                 # info.json / manifest / installer 资源
│   └── bin/                     # 构建产物（git 忽略）
│
├── scripts/
│   ├── dev.ps1                  # 全栈开发（先起 sidecar，再 wails dev）
│   ├── build-sidecar.ps1        # PyInstaller → build/bin/sidecar/docmind-sidecar.exe
│   ├── build.ps1                # 完整发布构建（含 sidecar + wails build）
│   ├── smoke.ps1                # 端到端冒烟（见 §9）
│   ├── verify.ps1               # 唯一门禁，串起 §9 全部命令
│   ├── check-openapi.ps1        # openapi.yaml 与实现/类型一致性
│   ├── audit.ps1                # govulncheck / uv audit（P2-4 起，替代 pip-audit）/ pnpm audit
│   └── fetch-models.ps1         # 预下载模型（离线打包用）
│
├── .github/
│   └── workflows/
│       └── ci.yml              # P2-5：windows-verify（verify.ps1 全量 1–18）+ go-race（Linux -race）
├── docs/
│   ├── openapi.yaml             # P1↔P2 接口契约（手写，受 check-openapi 校验）
│   ├── events.md                # P1→UI 事件契约
│   ├── db-schema.md             # app.db 与 index.db 表结构
│   ├── adr/                     # 架构决策记录（NNNN-title.md）
│   └── troubleshooting.md
│
└── testdata/                    # 冒烟用固定样本（小体积、可入库）
    ├── sample.pdf / sample.docx / sample.xlsx / sample.pptx
    ├── sample.mp3（< 30s）/ sample.png
    └── expected/answers.json    # 期望命中的答案片段（冒烟断言用）
```

### 3.1 谁能读写哪里（越界即违规）

| 资源 | 唯一写入方 | 其他进程 |
| --- | --- | --- |
| `<data>/config/config.yaml` | P1 | P2 只读启动参数，**禁止读写此文件** |
| `<data>/db/app.db` | P1 | P2 禁止访问 |
| `<data>/index/index.db` | P2 | P1 禁止访问（只传 root_id） |
| `<data>/logs/*.log` | P1 写 `app.log`；P2 写 `sidecar.log` | 禁止互写 |
| `<data>/models/*` | P2（下载/校验） | P1 只读展示进度 |
| 用户文件与文件夹 | **无人可写** | 只读（见 §7.1） |
| `frontend/wailsjs/**`、`frontend/src/types/generated.ts`、`build/bin/**` | 生成器 | 禁止手改；`wailsjs` **入库提交**（P2-3） |

> **wailsjs 入库（P2-3 起）**：修改 Go 绑定/DTO 后必须重新 `wails build`（或 `wails dev`）并**提交 `wailsjs` 变更**，否则门禁 `frontend: wailsjs up-to-date` 失败。`wails generate module` 是生成新项目模块，**不会**生成绑定，不要用它。禁止手改该目录，漂移一律以重新生成解决。

---

## 4. 命名规范

### 4.1 通用

| 对象 | 规则 | 示例 |
| --- | --- | --- |
| ID | UUIDv7，小写带连字符 | `0193a1f2-7c3d-7b21-9a4e-0d1c2b3a4f50` |
| 时间 | 传输/存储一律 UTC RFC3339 毫秒 | `2026-11-24T01:02:03.456Z`（本地化只在前端做） |
| JSON 字段 | **统一 snake_case**（跨语言同构，禁止 camelCase） | `root_id`、`created_at`、`rel_path` |
| 布尔字段 | `is_*` / `has_*` / `can_*` | `is_indexed`、`has_audio` |
| 事件名 | `<域>:<动作>`，全小写 | `sidecar:status`、`chat:delta` |
| 错误码 | `E_<域>_<原因>`，全大写 | `E_INGEST_UNSUPPORTED` |
| 环境变量 | `DOCMIND_<段>_<段>` | `DOCMIND_DEV_DIRECT` |
| 分支 | `feat|fix|docs|chore/<scope>-<kebab>` | `feat/rag-citation-card` |
| 提交 | Conventional Commits，中文摘要 | `feat(sidecar): 增加音频时间戳引用` |
| 文档/脚本文件 | kebab-case | `check-openapi.ps1`、`db-schema.md` |
| 临时文件 | `<data>/tmp/<用途>-<uuid7>` | `parse-0193….tmp` |

### 4.2 Go（P1）

- 包名小写单数、无下划线：`sidecar`、`apperr`；文件名 `snake_case.go`；测试 `xxx_test.go`。
- 导出类型/函数 `PascalCase`；未导出 `camelCase`；缩写连写：`ID`、`URL`、`HTTP`、`RootID`。
- 接口名：单方法用 `-er`（`Retriever`），否则名词（`IndexClient`）。
- 错误变量：`ErrXxx = errors.New("...")`；包装一律 `fmt.Errorf("sidecar start: %w", err)`，**禁止 `%v` 包错**。
- 结构体字段必须带 `json` 与 `yaml` tag（配置类）；DTO 一律显式 tag，禁止依赖默认名。
- 常量用类型化 iota 或字符串常量块；业务魔法值一律提常量。

### 4.3 Python（P2）

- 模块/包 `snake_case`；类 `PascalCase`；函数/变量 `snake_case`；常量 `UPPER_SNAKE`；私有 `_prefix`。
- **所有 API 边界与跨模块数据结构用 Pydantic 模型**，禁止 `dict[str, Any]` 透传（内部临时字典允许，但不得跨函数边界）。
- 公开函数必须有类型注解；`mypy` 不通过即失败。
- `async` 函数命名不加 `async_` 前缀；同步阻塞函数以 `_sync` 结尾并只在 `to_thread`/进程池中调用。
- 测试：`tests/test_<module>.py`，`test_<行为>_<条件>_<预期>`。

### 4.4 TypeScript / Vue（P3）

- 组件 `PascalCase.vue`（`CitationCard.vue`）；视图 `XxxView.vue`；布局 `XxxLayout.vue`。
- composable `useXxx.ts`；store `xxx.store.ts`，导出 `useXxxStore`；工具 `kebab-case.ts`。
- 类型/接口 `PascalCase`，**禁止 `I` 前缀**；枚举用联合字面量 `type Status = 'idle' | ...`，禁止 `enum`。
- 变量/函数 `camelCase`；常量 `UPPER_SNAKE`；事件名与后端一致用字符串常量对象 `EVENTS.sidecarStatus`。
- CSS class：`dm-<block>-<element>--<modifier>`；CSS 变量 `--dm-<语义>`（`--dm-bg-panel`）。
- 禁止 `any`（确需时用 `unknown` + 收窄，或加 `// eslint-disable-next-line` 并写明原因）。

### 4.5 数据库

- 表名复数 `snake_case`：`roots`、`messages`、`chunks`；列 `snake_case`；主键 `id TEXT`（UUIDv7）。
- 外键 `<单数表>_id`；时间列 `created_at` / `updated_at` / `indexed_at`；软删 `deleted_at`。
- 索引 `idx_<表>_<列...>`；唯一索引 `uq_<表>_<列...>`。
- 每张表必须有 `created_at`；迁移文件 `NNNN_<描述>.sql`（四位数递增，永不修改已合入的迁移）。

### 4.6 路径（Windows 专项，最容易出错）

- 内存/DB 中**只存绝对路径**（`filepath.Abs` + `filepath.Clean`），保留用户原始大小写，不做 `ToLower` 存储。
- 路径比较用大小写不敏感（`strings.EqualFold`、Python `os.path.normcase`），因为 Windows 不区分。
- 支持长路径（>260）：Go 加 `\\?\` 前缀（`golang.org/x/sys/windows` 处理），Python 用 `pathlib` 并对 `open` 前加前缀。
- 前端展示用 `rel_path`（相对已授权根）+ 根别名，绝对路径放 `title` 提示；**禁止在图谱/日志里输出完整用户路径**（脱敏为 `…\父目录\文件名`）。

---

## 5. 错误处理约定

### 5.1 统一错误信封（P1 binding 与 P2 HTTP 共用形状）

```json
{
  "error": {
    "code": "E_INGEST_UNSUPPORTED",
    "message": "不支持的文件类型：.xyz",
    "hint": "支持 pdf / docx / xlsx / pptx / txt / md / mp3 / wav / png / jpg",
    "retryable": false,
    "trace_id": "0193a1f2-7c3d-7b21-9a4e-0d1c2b3a4f50",
    "details": { "ext": ".xyz", "rel_path": "docs/a.xyz" }
  }
}
```

- `code` 稳定、可判定，前端逻辑**只依赖 code，不依赖 message 文案**。
- `message`/`hint` 是**兜底文案**；正式 UI 文案走 `frontend/src/locales/zh-CN.ts`，按 `code` 渲染。
- `details` 只能放非敏感、非用户原文的结构化数据。
- `trace_id` 必须同时出现在日志、UI 错误卡片（可复制）与 toast 中。

### 5.2 错误码表（新增必须先登记在此）

| code | HTTP | retryable | 触发场景 | 用户该怎么做 |
| --- | --- | --- | --- | --- |
| `E_INPUT_INVALID` | 400 | false | 参数缺失/格式错/路径不在授权根 | 重新选择文件 |
| `E_INPUT_TOO_LARGE` | 413 | false | 超过单文件/音频时长上限 | 拆分后重试 |
| `E_INPUT_UNSUPPORTED` | 422 | false | 扩展名不在白名单 | 换格式 |
| `E_AUTH_TOKEN` | 401 | false | sidecar token 缺失/不符 | 重启应用（内部错误） |
| `E_NOT_FOUND` | 404 | false | root/job/message 不存在 | 刷新 |
| `E_CONFLICT` | 409 | false | 同一 root 已有索引任务 | 等待或取消 |
| `E_JOB_CANCELLED` | 409 | false | 任务被取消 | — |
| `E_INGEST_PARSE_FAILED` | 422 | false | 文件损坏/受密码保护/无文本层 | 跳过该文件 |
| `E_INGEST_ENCRYPTED` | 422 | false | PDF 加密 | 先解密 |
| `E_MODEL_NOT_READY` | 503 | **true** | 模型未下载/加载中 | 等待进度或去设置下载 |
| `E_LLM_UNAUTHORIZED` | 502 | false | 未配置 Key / Key 失效 | 打开设置填写 Key |
| `E_LLM_RATE_LIMIT` | 429 | **true** | 供应商限流 | 自动退避重试 |
| `E_LLM_TIMEOUT` | 504 | **true** | 上游超时 | 自动重试 1 次 |
| `E_LLM_UPSTREAM` | 502 | **true** | 上游 5xx/网络 | 自动重试 1 次 |
| `E_LLM_CONTEXT_OVERFLOW` | 422 | false | 上下文超限 | 减少 top_k / 换长上下文模型 |
| `E_SIDECAR_DOWN` | 503 | **true** | P1 合成的"引擎不可用" | 重启引擎按钮 |
| `E_STORAGE_FULL` | 507 | false | 磁盘/配额不足 | 清理磁盘 |
| `E_NOT_IMPLEMENTED` | 501 | false | 功能尚未实现（M0 占位） | 等待版本更新 |
| `E_INTERNAL` | 500 | false | 未预期异常 | 提交日志与 trace_id |

### 5.3 Go（P1）规则

- 库代码**禁止 `panic`**（仅 `init` 期配置致命错误可 `panic` 并附说明），**禁止 `log.Fatal`/`os.Exit`**（只能在根目录 `main.go` 顶层）。
- 绑定方法签名一律 `(T, error)`；返回前必须 `apperr.From(err)` 转成 `*AppError`（含 code/hint/trace_id）。
- 一切跨进程调用必须带 `context.WithTimeout`（默认：健康检查 2s，检索 30s，流式首字 60s，总 180s）。
- 错误只能被**记录一次**（在边界处），禁止层层 `log.Error` 刷屏。
- `defer` 关闭 + `errors.Join` 合并清理错误；忽略错误必须显式 `_ =` 并说明。

### 5.4 Python（P2）规则

- 异常体系：`DocMindError(code, message, hint=None, retryable=False, http_status=500, details=None)`，子类按域：`IngestError`、`IndexError`、`LLMError`、`ConfigError`。
- FastAPI 统一 `@app.exception_handler(DocMindError)` + `RequestValidationError` + 兜底 `Exception`，三者都输出 §5.1 信封。
- **禁止裸 `except:`**；`except Exception as e` 只允许在边界转译，且必须 `raise X(...) from e` 或记录后返回信封；**禁止把 `str(e)` 直接返回前端**（可能含路径/密钥/堆栈）。
- 取消语义：`asyncio.CancelledError` 必须向上传播（`raise`），清理放 `finally`，禁止吞掉。
- 重试：只对 `retryable=True` 且幂等的操作重试，最多 2 次，退避 `0.5s × 2^n + jitter`；**流式响应一旦开始输出不得重试**（改为向 UI 报错并提供"重试"按钮）。
- 超时：所有出站 HTTP 必须显式 `timeout=`；禁止默认无限等待。

### 5.5 日志

- 结构化 JSON 一行一条：`{"ts","level","proc":"app|sidecar","trace_id","module","msg",...}`。
- `WARN` 及以上必须带 `code`；`trace_id` 从 P1 生成，经 `X-Trace-Id` 传给 P2，贯穿全程。
- **永不落日志**：API Key、token、用户文件内容全文、用户提问原文（`privacy.log_content: false` 时；置 true 仅调试且 UI 明示）。
- 滚动：单文件 10MB × 5 份；`app.log`（P1）与 `sidecar.log`（P2）分开，P1 同时捕获 P2 的 stderr（最多保留最后 200 行用于诊断）。
- 崩溃：P1 安装 panic 恢复写入 `logs/crash-<ts>.log`，UI 提供"打开日志目录"。

---

## 6. 进程模型、启动方式与端口

### 6.1 三个进程，一条信任边界

```
┌────────────────────────────────────────────┐
│ P1  Wails App (Go)  ← 唯一父进程/管理者     │
│   · 窗口与 WebView 宿主                     │
│   · 持有 API Key（Windows 凭据管理器）      │
│   · app.db（会话/设置/根目录）              │
│   · sidecar 监管（启动/健康/重启/杀树）      │
└───────▲───────────────────────┬────────────┘
        │ Wails Bindings        │ HTTP 127.0.0.1:<动态端口>
        │ + Events（单向）       │ Header: X-Sidecar-Token / X-Trace-Id / X-LLM-Key
┌───────┴───────────┐   ┌───────▼────────────────────────────┐
│ P3 前端 (WebView)  │   │ P2 Sidecar (Python/FastAPI)        │
│  · 只与 P1 通信     │   │  · 解析/切块/嵌入/检索/调 LLM      │
│  · 无 token、无端口 │   │  · index.db（sqlite-vec + FTS5）   │
└───────────────────┘   └────────────────────────────────────┘
```

**铁律：前端永远不直接访问 P2 的 HTTP 端口**（WebView 里没有 token，也不该有）。所有数据经 P1 中转。唯一例外是 §6.6 的开发直连模式，且必须显式开关。

### 6.2 端口分配表

| 进程 / 服务 | dev | prod（安装后） | 绑定地址 | 说明 |
| --- | --- | --- | --- | --- |
| Vite dev server | **34115**（`strictPort: true`） | — | `127.0.0.1` | 仅开发；见 `wails.json` 与 `vite.config.ts` |
| Wails App (P1) | **不监听任何端口** | 不监听 | — | 只用 Binding + Events；**禁止给 P1 加 HTTP 端口** |
| Python Sidecar (P2) | **8765**（固定；被占用则报错退出，不自动换） | **OS 随机空闲端口**（`bind 127.0.0.1:0`） | `127.0.0.1` only | 实际端口经 stdout 握手回传 P1 |
| 开发直连 P2 | 8765 | 禁用 | `127.0.0.1` | 需 `DOCMIND_DEV_DIRECT=1` 且 token 从日志读取 |

> 修改端口必须同时改：本表 + `wails.json`（`frontend:dev:serverUrl` 相关）/ `vite.config.ts` + `internal/sidecar` 常量 + `scripts/dev.ps1`。

### 6.3 启动顺序（P1 视角）

1. 单实例锁：使用 Wails 内置 `SingleInstanceLock{UniqueId: "com.docmind.app"}`；第二实例激活已有窗口后 `os.Exit(0)`。
2. 解析数据根：`%LOCALAPPDATA%\DocMind\`（可被 `DOCMIND_HOME` 覆盖，仅开发用）。
3. 加载 `config/config.yaml`（不存在则写默认值）；迁移 `app.db`（schema_version 不匹配则迁移，不可降级则不启动并提示）。
4. 选端口：dev 固定 8765；prod `net.Listen("tcp","127.0.0.1:0")` 拿到端口后**立即关闭监听**再交给子进程（避免 TOCTOU 时加 1 次重试）。
5. 生成 32 字节随机 token（base64url），**只存内存**。
6. 先设状态 `starting` → 前端渲染启动遮罩。
7. 拉起子进程（见 §6.4）。
8. 等待握手（超时 30s）→ 校验 `GET /healthz` → 状态 `ready` → 前端解锁输入框。
9. 后台预热：加载嵌入模型（异步，进度发 `model:progress`）。

### 6.4 子进程启动方式（唯一正确姿势）

```
build\bin\sidecar\docmind-sidecar.exe ^
  --host 127.0.0.1 ^
  --port <8765|动态> ^
  --token <base64url> ^
  --data-dir "%LOCALAPPDATA%\DocMind" ^
  --parent-pid <P1 pid> ^
  --log-level info
```

Go 侧要求：

- `exec.Command` + `SysProcAttr{CreationFlags: CREATE_NO_WINDOW}`；**禁止 `cmd /c`、禁止 shell 拼接**（无 shell，无注入面）。
- 环境变量**白名单**：`SystemRoot`、`PATH`、`TEMP`、`LOCALAPPDATA`、`HF_HOME=<data>\models\hf`、`HF_ENDPOINT`（可选）、`DOCMIND_HOME`、`PYTHONUNBUFFERED=1`、`OMP_NUM_THREADS=2`、`TOKENIZERS_PARALLELISM=false`；S-11 另有 `DOCMIND_WHISPER_MODEL=<config.audio.model>`（由 P1 显式注入，不复用父进程值）。**不要继承 `OPENAI_API_KEY` 等密钥变量**（显式从 env map 里删除）。
- stdout 只用于协议（NDJSON 握手/事件），stderr 由 P1 异步读入环形缓冲（最后 200 行）。
- 进 Windows **Job Object**（`JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE`）→ P1 崩溃/被杀也不会留下孤儿进程。
- 子进程异常退出（非 0）→ 记录 exit code + 最后 stderr → 按 §6.7 重启策略处理。

Python 侧要求：

- 启动到 `uvicorn.run(app, host, port, log_config=None)`；绑定失败 → stderr 打印原因 → `exit(2)`。
- 绑定成功后**立即**向 stdout 打印单行 JSON 并 `flush()`：

```json
{"event":"ready","pid":41234,"port":8751,"version":"0.1.0","api":"v1"}
```

- 另起线程监控 `--parent-pid`（Windows 用 `OpenProcess`+`WaitForSingleObject`，跨平台用 `psutil.pid_exists` 轮询 5s），父进程消失则 `os._exit(0)`（双保险）。
- 收到 `POST /v1/admin/shutdown` → 取消所有 job → 关闭 sqlite 连接 → `exit 0`。

### 6.5 端口占用与冲突处理

- dev：8765 被占用 → **直接失败**，UI/终端给出：占用 PID（`Get-NetTCPConnection -LocalPort 8765`）+ 处置建议。**禁止静默换端口**（会让 §6.2 的契约失效）。
- prod：动态端口理论上不冲突；若 `bind` 失败 → 重试 3 次（间隔 100/300/900ms）→ 仍失败报 `E_SIDECAR_DOWN`。

### 6.6 开发模式（两种，别混用）

```powershell
# 方式 A（推荐，一键全栈）：scripts/dev.ps1
#   1) 设置 DOCMIND_DEV=1（引擎固定 8765、日志 debug）
#   2) wails dev → Vite 34115 带 HMR
#   3) 引擎由 P1 自己拉起，脚本不预先启动，避免端口冲突
powershell -ExecutionPolicy Bypass -File scripts/dev.ps1

# 方式 B（只调 P2，不需要界面）
cd sidecar; uv run python -m docmind --host 127.0.0.1 --port 8765 --token devt0ken --data-dir ./.devdata --log-level debug
#   调试请求必须带 X-Sidecar-Token: devt0ken
```

### 6.7 健康检查、重启与退出

- 健康：P1 每 **5s** `GET /healthz`（超时 2s，带 token），期望 `{"status":"ok","version":...,"pid":...}`（不耗时，不触发模型加载）。
- 判定崩溃：连续 **3 次**失败；或进程 exit。
- 自愈：10 分钟内最多重启 **3 次**（指数退避 1/3/9s）；超限 → 状态 `failed`，UI 显示"引擎已停止"+「重启引擎」按钮 +「打开日志」。重启后**进行中的任务全部作废**（job 标记 cancelled），UI 明确提示。
- 优雅退出（窗口关闭 / 系统关机 `WM_QUERYENDSESSION`）：
  1. `POST /v1/admin/shutdown`（超时 5s）
  2. 等待进程退出最多 **5s**
  3. `TerminateProcess`（`taskkill /T /F` 等价，用 Job Object 关闭兜底）
  4. 关闭 app.db
  5. `os.Exit(0)`（只在 main 顶层）

---

## 7. RAG 与数据处理硬规则

### 7.1 用户文件只读（最高优先级红线）

- 应用对用户选择的文件/文件夹**只做读操作**：不移动、不改名、不写回、不删除、不改权限、不生成旁车文件（如 `.docmind`）。
- 一切写入只能发生在 `<data>` 目录内。
- `DELETE /v1/index/{root_id}` 只删索引与元数据，**永不触碰原文件**；UI 文案必须是"移除索引"而不是"删除文件"。
- 路径参数必须校验：`filepath.Abs` → 解析 symlink/junction（`EvalSymlinks`）→ 必须位于某个已授权 root 内，否则 `E_INPUT_INVALID`（防 `..` 与符号链接穿越）。

### 7.2 索引与增量

- 索引主键：`(root_id, rel_path)`；`rel_path` 用 `/` 分隔并做 Unicode NFC 归一。
- 变更检测（P2-2 起，快筛顺序固定）：`size + mtime_ns` 相同 → 直接判 `unchanged`（不读内容）；不同 → 分块读（≤1MB/次，禁整文件载入）算 `sha256`，与库中相同 → 只更新 `mtime_ns` 并判 `unchanged`；不同 → 重建。
- 重建时写入 `sha256`（P2-2 起该列开始填充）；重复索引不得改变 `chunk_id`（`sha1(rel_path|locator|start|end)` 已稳定）。
- 文件被删 → 标记其 chunks `deleted_at`（软删），不立即 VACUUM；`POST /v1/index/compact` 时清理（S-13）。**删除只软删，且必须"根目录成功扫描"才允许**：root 路径不存在/不可读（如移动硬盘拔掉）→ 记 reason 并跳过删除，禁止把整棵树标记删除。
- 同一 root 同时只允许一个索引 job（`E_CONFLICT`）；任务结束（done/failed/cancelled）必须释放登记。
- 扫描跳过：隐藏目录（`.` 开头）、`node_modules`、`__pycache__`、`$RECYCLE.BIN`、`System Volume Information`、以及 > 配置上限的文件；跳过项要计数并在 `job:done` 里返回理由汇总。

### 7.3 切块

- 默认 `chunk_size=512 tokens`、`overlap=64`；**优先按结构切**（标题/页/sheet/slide/段落），结构块小于 128 tokens 再合并，避免语义截断。
- `chunk_id = sha1(rel_path + "|" + locator + "|" + str(start) + "|" + str(end))`（稳定、可复现）。
- `locator` 规范：PDF→`p12`（页码）；Word→`para:N`（N 为正文段落序号，从 1 起；python-docx 无法计算渲染页码，P1-1 登记取代原 `p12`）；Excel→`sheet:S1!r4:r30`（S 后为 sheet 序号，r 后为行号区间）；PPT→`slide:7`；纯文本类（txt/md/csv/html/json 等）→`line:N`（该 chunk 起始行号；P1-2 起相邻同标题小块先合并再按 512/64 切分，不再逐行成块，见 backlog S-9）；音频→`tHH:MM:SS.mmm-tHH:MM:SS.mmm`（例 `t00:01:23.400-00:01:58.100`；起止均为该 segment 在音频中的绝对时间，毫秒三位，终点不得超过音频时长）；图片→`page:1`。
- 每个 chunk 必须带 `title_path`（如 `合同 > 第三条 违约责任`）以便引用可读。

### 7.4 引用（Citation）契约

```json
{
  "index": 1,
  "chunk_id": "9f2c…",
  "root_id": "0193…",
  "rel_path": "合同/2026-采购合同.pdf",
  "abs_path": "D:\\docs\\合同\\2026-采购合同.pdf",
  "display_name": "2026-采购合同.pdf",
  "locator": "p12",
  "title_path": "合同 > 第三条 违约责任",
  "snippet": "…违约金按合同总额的 0.5%/日 计算…",
  "score": 0.82
}
```

- 引用**只能来自本次检索命中的 chunk**；`chunk_id` 必须能在 `index.db` 查到（冒烟用例会断言）。
- 模型只允许输出角标编号 `[1]`；**编号 → citation 的映射由后端生成**，禁止让模型输出路径（会幻觉、会拼错）。
- 无命中：回答固定为"未在所选文件中找到相关内容"，`citations=[]`，`no_hit=true`。
- 自然问句回退（S-12，P2-5 后）：常规两路都为空、且问题点名「图片/照片/截图」或「音频/录音/语音」时，
  只在该模态文件的向量候选中回退（相似度下限 `0.2`）；仍为空才 `no_hit`。该回退**不改变**常规检索的
  `min_score`，无关问题（如「火星殖民计划」）不得因回退而命中。
- 泛化总结回退（S-12 后续）：问题含「讲了什么/主要内容/总结/概括」等强意图、且**不含内容词**时，
  直接按文件多样性取选中 root 的向量候选（下限 `0.25`，每个文件先取最高分 chunk）；含内容词
  （如「合同里讲了什么」）仍先走常规检索，常规为空才回退。点名图片/音频时只走模态回退，不扩散到全库。
- 引用片段原样展示（可高亮 query 关键词），不二次摘要。
- `abs_path` 仅在本地 JSON 中流转用于"打开/定位"，**不发给 LLM**；发给 LLM 的 prompt 里路径替换为 `[1] 文件别名 · p12`。

### 7.5 Prompt 规则

- 所有 prompt 模板放 `sidecar/src/docmind/rag/prompts/*.md`，带版本号注释；**禁止在 .py 里拼长字面量**。
- 模板变量统一 `{{question}}`、`{{context}}`、`{{instructions}}`；用 `string.Template` 或 `jinja2.StrictUndefined`，禁止裸 `f-string` 拼 prompt。
- 必须包含：只用给定资料、无法回答时说不知道、角标格式 `[n]`、输出语言跟随提问语言。
- 上下文预算：`max_context_tokens` 默认 6000，超限先减 top_k 再截断（从低分片段开始丢弃）。

### 7.6 并发与资源

- CPU 密集（解析/OCR/ASR/嵌入）：`ProcessPoolExecutor(max_workers=min(4, cpu//2))`；模型对象**每进程单例**，禁止每次调用重建。
- 事件循环内禁止阻塞调用；FastAPI 路由中阻塞 I/O 用 `run_in_threadpool`。
- 全局并发闸：同时处理的文件数 ≤ `ingest.workers`（默认 2），LLM 并发请求 ≤ 2。
- 内存上限：单文件解析峰值 ≤ 512MB；超限降级（PDF 按页流式处理）。
- 首次检索/嵌入会加载模型：加载期间 `capabilities` 报 `model_state: loading`，UI 显示"模型加载中"。

---

## 8. 禁止事项（硬红线，违反即回滚）

### 8.1 架构与进程

1. ❌ 前端直接 `fetch('http://127.0.0.1:8765/...')` 或持有 sidecar token。
2. ❌ 给 P1（Wails）新增 HTTP/WebSocket 监听端口。
3. ❌ 生产环境调用 `PATH` 里的 `python`/`pip`/`uv`（必须用打包的 `docmind-sidecar.exe`）。
4. ❌ 用 `shell=True`、`os.system`、`cmd /c`、拼接命令行字符串启动子进程。
5. ❌ sidecar 绑定 `0.0.0.0`、`::` 或任何非回环地址；❌ 关闭 token 校验；❌ 用固定 token。
6. ❌ 在 P2 中读写 `config.yaml`、`app.db`；❌ 在 P1 中直接读写 `index.db`。
7. ❌ 引入第二个 Python 进程、本地消息队列、Redis、Docker 等额外运行时。
8. ❌ 允许孤儿进程：不建 Job Object、不处理父进程退出、不实现 `/shutdown`。
9. ❌ 在 Wails 绑定方法里做 > 100ms 的同步工作（长任务必须 job_id + 事件）。

### 8.2 安全与隐私

10. ❌ API Key 出现在：源码、`config.yaml`、`.env` 提交、日志、URL query、前端 `localStorage`、崩溃报告。只能用 Windows 凭据管理器 + 内存（P1-4 起：凭据管理器是唯一存储，读取只在 P1 内存中，经 `X-LLM-Key` 头传给 P2）。
11. ❌ 把用户提问原文或文件全文发往**非用户配置**的第三方端点；❌ 默认开启遥测/统计。
12. ❌ 停用 CSP、开启 `eval`、把远程页面加载进 WebView、用 `shell.openExternal` 打开未经校验的 URL。
13. ❌ 跳过路径授权校验（`..`、symlink、UNC 路径、盘符根目录 `C:\` 作为 root 需二次确认）。
14. ❌ 在日志/错误信息里输出完整用户路径、token、Key（必须脱敏）。

### 8.3 数据

15. ❌ 修改/删除/移动用户原文件（见 §7.1）。这是产品级承诺。
16. ❌ 让 LLM 生成文件路径或 `chunk_id`；❌ 引用无法在索引中校验。
17. ❌ 无命中时编造答案或伪造引用。
18. ❌ 一次性把整个文件读入内存（大文件必须流式/分页）。
19. ❌ 破坏性 schema 变更不写迁移、修改已合入的迁移文件、未经备份 `DROP TABLE`。

### 8.4 代码质量

20. ❌ `panic` / `log.Fatal` / `os.Exit` 出现在 `internal/` 与 `sidecar/src/`（仅允许在 `main.go` 顶层与 `__main__.py`）。
21. ❌ 裸 `except:`；❌ 吞异常后返回空结果；❌ 用 `str(e)` 当用户文案。
22. ❌ API 边界用 `any` / `interface{}` / `dict[str, Any]` / 无类型 JSON。
23. ❌ 手改生成物：`frontend/wailsjs/**`、`frontend/src/types/generated.ts`、`build/bin/**`、`uv.lock`/`pnpm-lock.yaml` 手编辑。
24. ❌ 硬编码用户可见中文文案在 Go/Python 里（走 `locales/zh-CN.ts` + error code）。
25. ❌ 未更新 lockfile 就新增依赖；❌ 依赖写 `latest`/`*`/`^` 大范围版本；❌ 引入 AGPL/SSPL 依赖（如 PyMuPDF、Ghostscript）；❌ 引入 torch。
26. ❌ 提交模型权重、虚拟环境、`node_modules`、构建产物、`.devdata`、密钥文件。
27. ❌ 顺手重构无关文件、改无关格式、批量格式化整仓（制造超大 diff）。
28. ❌ 用 mock 冒充真实链路来让测试"通过"（集成测试必须连真实 sidecar；unit 可 mock）。
29. ❌ 未跑 §9 就宣称"完成"、或只贴"应该可以了"（必须贴命令与结果）。

### 8.5 AI 协作行为

30. ❌ 自行发明字段名、端口、错误码、目录（先改本文件，再动手）。
31. ❌ 一次性输出 > 500 行改动而不给分步计划与自检结果。
32. ❌ 遇到规格冲突自行"选一个更合理的"并不告知。
33. ❌ 声称"已测试通过"但没有对应命令输出；❌ 隐去失败项。

---

## 9. 验收命令清单

### 9.1 环境前置

| 检查 | 命令 | 期望 |
| --- | --- | --- |
| Wails 环境 | `wails doctor` | 全部 `SUCCESS`（含 WebView2） |
| Go | `go version` | ≥ go1.26.12（含 stdlib 安全补丁） |
| Node/pnpm | `node -v; pnpm -v` | Node 24.x（jsdom 31 要求 ≥22.22.2；本机 24.20）/ pnpm 9.15.9 |
| Python/uv | `uv --version; uv run python -V` | uv ≥ 0.13（`uv audit` 要求，P2-4）/ Python 3.11.x |

### 9.2 分层命令（每层失败即中止）

| # | 目的 | 命令 | 通过标准 |
| --- | --- | --- | --- |
| 1 | P1 编译 | `go build ./...` | 退出码 0，无警告 |
| 2 | P1 静态检查 | `go vet ./...` | 退出码 0 |
| 3 | P1 Lint | `golangci-lint run ./...` | 0 issues |
| 4 | P1 单测 | `go test ./... -race -count=1` | 全 PASS；`internal/sidecar` 覆盖率 ≥ 70% |
| 5 | 前端依赖 | `pnpm -C frontend install --frozen-lockfile` | 无 lockfile 变更 |
| 6 | 前端类型 | `pnpm -C frontend typecheck` | `vue-tsc --noEmit` 0 error |
| 7 | 前端 Lint | `pnpm -C frontend lint` | 0 error（warning ≤ 0） |
| 8 | 前端单测 | `pnpm -C frontend test` | 全 PASS |
| 9 | P2 依赖 | `cd sidecar; uv sync --frozen` | 无 lockfile 变更 |
| 10 | P2 Lint/格式 | `cd sidecar; uv run ruff check .; uv run ruff format --check .` | 两者作用域均为 `.`（含 conftest/entry，不只 src tests）；0 error / 0 diff |
| 11 | P2 类型 | `cd sidecar; uv run mypy src` | 0 error |
| 12 | P2 单测 | `cd sidecar; uv run pytest -q --cov=docmind --cov-report=term-missing --cov-fail-under=60` | 全 PASS，覆盖率 ≥ 60%（硬门槛，低于即非 0；P2-4） |
| 13 | 契约一致性 | `powershell -ExecutionPolicy Bypass -File scripts/check-openapi.ps1` | `openapi.yaml` ↔ Pydantic ↔ TS 类型 无差异 |
| 14 | P2 打包 | `powershell -ExecutionPolicy Bypass -File scripts/build-sidecar.ps1` | 产出 `build/bin/sidecar/docmind-sidecar.exe`，冷启动 ≤ 3s |
| 15 | P1 打包 | `wails build -clean -platform windows/amd64` | 产出 `build/bin/DocMind.exe` |
| 16 | 端到端冒烟 | `powershell -ExecutionPolicy Bypass -File scripts/smoke.ps1` | 见 §9.3 断言全通过 |
| 17 | 依赖审计 | `powershell -ExecutionPolicy Bypass -File scripts/audit.ps1`；Python 段为 `uv audit --no-dev`（仅生产依赖），Go 段 `govulncheck`，前端段 `pnpm audit --prod --audit-level=high`（官方 registry；镜像未实现 audit security endpoint） | 无 HIGH/CRITICAL；CVE 有豁免记录（`--ignore-vuln` 精确豁免 + backlog 登记，禁止 `--ignore` 全量放行） |
| 18 | 一键门禁 | `powershell -ExecutionPolicy Bypass -File scripts/verify.ps1` | 1–17 全绿，末尾打印 `VERIFY OK` |

> **Windows PowerShell 5.1 注意**（本机实测）：
> - 脚本是 UTF-8 **带 BOM**，且执行策略为 Restricted 时需要
>   `Set-ExecutionPolicy -Scope Process Bypass` 或 `powershell -ExecutionPolicy Bypass -File ...`。
> - `CGO_ENABLED=0` 下 `-race` 不可用，第 4 步改为 `go test ./... -count=1`（见 ADR 0001）。
> - 前端包管理器为 **pnpm 9.15.9**（`packageManager` 固定），`wails.json` 的 `frontend:install/build/dev` 均为 pnpm；第 5–8 步与 §9.2 表格一致。
> - `esbuild` / WebView2 需要创建子进程管道：若在受限沙箱里跑，`vite build` 与 GUI 冒烟会失败，需在普通终端或完全权限下执行。
> - P2-3 起 `frontend/wailsjs` 生成物入库：`wails build` 之后门禁额外执行 `frontend: wailsjs up-to-date`
>   （`git diff --exit-code -- frontend/wailsjs`），绑定漂移即失败；禁止手改，重新生成后提交。
> - `main.go` 用 `//go:embed all:frontend/dist`：**新鲜克隆**没有 `frontend/dist` 时单独 `go build` 会报
>   `pattern all:frontend/dist: no matching files found`；`verify.ps1` 与 CI 的 `go-race` 会先调用
>   `scripts/ensure-frontend-dist.ps1` 创建 gitignore 内的占位文件（`wails build` / `vite build` 会覆盖它）。
>   本地因为历史产物一直存在，这个坑曾被掩盖，P2-5 实跑 CI 前发现。

### 9.3 `smoke.ps1` 必须断言的事

1. 启动 `build/bin/DocMind.exe`（`--no-splash --data-dir <临时目录>`），**10s** 内进入 ready（读日志 `sidecar state=ready`）。
2. 只有 `127.0.0.1` 监听：`Get-NetTCPConnection -OwningProcess <sidecar pid> -State Listen` 的 `LocalAddress` 必须是 `127.0.0.1`；**不得出现** `0.0.0.0`/`::`。
3. 建索引 `testdata/`（含 pdf/docx/xlsx/pptx/mp3/png 各一）→ 任务完成，`failed=0`。
4. 提问 `testdata/expected/answers.json` 中的每个问题 → 答案包含期望关键词，且 ≥1 条引用的 `abs_path` 文件存在（`Test-Path`）。
5. 提问一个"文件里不存在"的问题 → `no_hit=true` 且 `citations=[]`。
6. 关闭窗口 → 5s 内主进程退出；`Get-Process docmind-sidecar -ErrorAction SilentlyContinue` 必须为空（无孤儿）。
7. 退出后日志无 `ERROR`/`panic`/`Traceback` 级别记录（白名单除外）。

### 9.4 手工验收（每次发版前，结果贴到 PR）

- 分栏拖拽与窗口缩放不闪烁；超长文件名截断且悬停有 `title`。
- 断网 + 未配 Key：提问给出 `E_LLM_UNAUTHORIZED` 引导，不卡死。
- 索引 5GB 文件夹时内存 ≤ 1.5GB、UI 不卡（可取消）。
- 拔掉移动硬盘后索引：报错可读、不崩溃、不重复弹窗。
- 中文/英文/日文文件名与内容均正常。

### 9.5 CI（P2-5 起，`.github/workflows/ci.yml`）

- **触发**：push 到 `main`、PR、手动 dispatch；`concurrency` 按 ref 取消旧 run；权限仅 `contents: read`。
- **windows-verify**（`windows-latest`，40 分钟上限）：完整执行 §9.2 第 1–18 步（即 `scripts/verify.ps1`），成功后上传 `DocMind.exe + sidecar onedir` 构件（保留 7 天）；预装 wails CLI v2.17.1（与 `go.mod` 一致）、golangci-lint **v2.15.0**、govulncheck **v1.10.0**、pnpm **9.15.9**（`pnpm/action-setup`）、uv 0.13.9、Python 3.11、Node 24；whisper `base` 模型与 `.cache` 下 go/pnpm/uv 缓存走 Actions cache（键含 `go.sum` / `frontend/pnpm-lock.yaml` / `sidecar/uv.lock` / `fetch-models.ps1` 哈希）。
- **go-race**（`ubuntu-latest`，15 分钟上限）：先跑 `scripts/ensure-frontend-dist.ps1`（`go:embed` 需要非空 dist），再 `CGO_ENABLED=1 go test ./... -race -count=1`。本机 `CGO_ENABLED=0` 跑不了 `-race`（ADR 0001），**CI 是唯一的 race 证据来源**；`internal/sidecar` 引擎集成测试在无 venv/python+fastapi 时自动 SKIP。
- **能力边界（CI 绿 ≠ 全部覆盖，不得作为"已验证"依据）**：
  - P1-5 **图片 OCR 不在 CI 覆盖**：runner 不保证中文 OCR 语言包，CI 设 `DOCMIND_SMOKE_SKIP_IMAGE=1`（smoke 用不含 `sample.png` 的临时语料建索引并跳过图片断言；`sidecar/tests/test_image.py` 的 OCR 用例也据此整体 SKIP）；本机门禁仍完整覆盖。
  - P1-5 **音频在 CI 覆盖**（预下载 whisper base；下载失败 smoke 自动 SKIP 音频断言）。
  - LLM 全部走 `scripts/llm-stub.py`，CI 不需要任何密钥；`uv audit` 联网必跑（本地可 `-SkipAudit`）。

---

## 10. 协作流程（AI 行为准则）

1. **先复述再动手**：用 3–6 行复述需求 + 影响文件 + 计划步骤；用户说"直接做"才可跳过确认。
2. **小步提交**：一个功能一个 PR/一次交付；单次 diff 目标 ≤ 400 行；禁止"顺手"改无关代码。
3. **改前先找**：`rg "<关键函数名>"` 确认是否已有实现；复用优先于新增。
4. **契约先行**：新增接口 → 先改 `docs/openapi.yaml` + `docs/events.md` → 再写实现 → 最后 `check-openapi.ps1`。
5. **新依赖四问**：必需吗？体积多少？许可证？有没有 lockfile？四问都要在交付说明里回答。
6. **交付说明固定四段**：改了什么 / 为什么 / 怎么验证（贴命令与输出摘要）/ 未做与风险。
7. **不许沉默降级**：做不完、做不了、发现规格冲突 → 明确说，并给选项。
8. **自检清单**（提交前逐条打勾）：
   - [ ] 端口、路径、字段名与 §6/§4 一致
   - [ ] 新错误码已登记 §5.2
   - [ ] 用户可见文案在 `locales/zh-CN.ts`
   - [ ] 无 `panic`/裸 `except`/`any`
   - [ ] 未触碰用户文件
   - [ ] 已跑 `verify.ps1`（或说明哪一步没跑、为什么）

---

## 11. 附录

### A. P1 暴露给前端的绑定（`internal/binding`，签名固定）

```go
GetAppInfo() (AppInfo, error)
PickFiles() ([]string, error)
PickFolder() (string, error)
AddRoots(paths []string) ([]Root, error)
RemoveRoot(rootID string) error
ListRoots() ([]Root, error)
StartIndex(rootIDs []string) (jobID string, err error)
CancelJob(jobID string) error
Ask(question string, rootIDs []string, topK int, sessionID string) (messageID string, err error)  // 返回 assistant 消息 id，与 chat:* 事件 message_id 一致；前端负责先 CreateSession
CreateSession() (Session, error)
ListSessions(limit int) ([]Session, error)          // updated_at desc
RenameSession(sessionID, title string) error
DeleteSession(sessionID string) error                // 级联删消息；删除前取消该会话进行中的回答
ListMessages(sessionID string, limit int) ([]Message, error)   // 最新 N 条，按时间升序返回
CancelAsk(messageID string) error
RevealInExplorer(relPath string) error   // 绝对路径亦可；内部校验必须落在已授权根内
OpenFile(relPath string) error
OpenFileWith(relPath string) error   // 弹出 Windows“打开方式”选择框
OpenWithApplication(relPath string) error   // 选择任意 .exe 打开文件（不依赖系统关联）
ReadPreview(relPath string) (PreviewData, error)   // 内置预览：文本/图片/PDF/音频；只读、根目录校验
GetSettings() (Settings, error)          // 永不返回 Key
SaveSettings(s Settings) error
SetAPIKey(provider, key string) error     // 写凭据管理器
HasAPIKey(provider string) (bool, error)
TestLLM(provider string) (TestResult, error)
GetAudioModelStatus(name string) (AudioModelStatus, error)   // S-11：name 空 = 当前档位
DownloadAudioModel(name string) (AudioModelStatus, error)    // S-11：后台下载，前端轮询状态
RestartSidecar() error
```

### B. 事件（P1 → 前端，`wailsjs/runtime` EventsOn）

| 事件 | payload | 说明 |
| --- | --- | --- |
| `sidecar:status` | `{state:"starting\|ready\|degraded\|failed\|stopped", port, version, code?, message?}` | 状态机唯一来源 |
| `job:progress` | `{job_id, stage:"scan\|parse\|chunk\|embed\|persist", done, total, file?}` | 节流 ≥ 100ms |
| `job:done` | `{job_id, indexed, unchanged, skipped, failed, cancelled, reasons[]}` | `unchanged`：内容未变跳过的文件数（P2-2）；`cancelled`：true=用户取消，已索引内容保留 |
| `job:error` | `{job_id, error:{code,message,hint,trace_id}}` | |
| `chat:delta` | `{message_id, seq, text}` | 顺序保证 `seq` 递增，前端按 seq 拼接 |
| `chat:citations` | `{message_id, citations:[Citation]}` | 在 `chat:done` 之前发 |
| `chat:done` | `{message_id, finish_reason, usage, no_hit}` | |
| `chat:error` | `{message_id, error:{...}}` | 流中断也发这个 |
| `model:progress` | `{name, done, total, state}` | 下载/加载 |

### C. 数据目录布局

```
%LOCALAPPDATA%\DocMind\
├── config\config.yaml      # P1 读写；P2 禁止
├── db\app.db               # P1：sessions/messages/roots/settings/schema_version
├── index\index.db          # P2：files/chunks/vec_chunks(fts5)
├── models\                 # 嵌入/ASR/OCR 模型（HF_HOME=models\hf）
├── logs\app.log, sidecar.log, crash-*.log
├── cache\                  # 解析中间产物，可安全删除
└── tmp\                    # 临时文件，启动时清理 > 24h
```

### D. `config.yaml` 默认值（字段名即契约）

```yaml
version: 1
llm:
  provider: openai_compatible   # openai_compatible（需要 Key）| ollama（本地，无需 Key，S-10）
  base_url: https://api.deepseek.com/v1
  model: deepseek-chat
  temperature: 0.2
  max_tokens: 2048
  timeout_seconds: 120
rag:
  top_k: 8
  # 0.5 依据 P1-2 实测：bge-small-zh-v1.5 无关对余弦 ~0.24-0.42，相关对 >=0.6，0.35 无区分度
  min_score: 0.5
  chunk_size: 512
  chunk_overlap: 64
  max_context_tokens: 6000
  enable_rerank: false
ingest:
  workers: 2
  max_file_mb: 500
  audio_max_minutes: 120
  extensions: [".pdf",".docx",".xlsx",".pptx",".txt",".md",".csv",".html",".mp3",".wav",".m4a",".png",".jpg",".jpeg"]
audio:
  model: base   # tiny | base | small（S-11；保存后引擎自动重启）
ui:
  theme: system
  locale: zh-CN
privacy:
  log_content: false
```

### E. 默认决策（可直接一票否决，否决后改本文件再改代码）

| 决策 | 选择 | 备选 |
| --- | --- | --- |
| Wails 版本 | v2.10 | v3（等稳定后再评估） |
| 前端框架 | Vue 3 + TS | React |
| 向量库 | sqlite-vec | LanceDB |
| 嵌入模型 | bge-small-zh-v1.5（ONNX） | bge-m3（体积大 3 倍） |
| 默认 LLM | OpenAI 兼容（DeepSeek 为示例） | 本地 Ollama |
| 平台 | Windows only 验收 | 后续 macOS |

### F. 术语

| 词 | 含义 |
| --- | --- |
| P1 / P2 / P3 | Go 主进程 / Python sidecar / 前端 WebView |
| root | 用户授权的一个文件或文件夹（索引的边界） |
| chunk | 索引最小检索单元，带 locator 与 title_path |
| locator | chunk 在原文中的定位串（`p12`、`sheet:S1!r4:r30`、`t00:01:23-00:01:58`） |
| no_hit | 检索无命中，回答必须明说"未找到" |
| 握手 | P2 通过 stdout 单行 JSON 上报端口/版本 |

---

**修改本文件时，请在提交信息里写明 `docs(agents): <改了什么，为什么>`，并在 PR 描述中列出受影响的代码位置。**
