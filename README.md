# DocMind

本地文档问答桌面应用：选择一个文件或文件夹，用自然语言提问，答案附带**可点击、
可定位**的文件路径与原文引用。

技术栈：**Wails v2 + Go**（主进程） + **Vue 3 + TS**（界面） + **Python**（引擎 sidecar）。
工程约定见 [AGENTS.md](./AGENTS.md)——AI 与人共同遵守的唯一契约。

---

## 当前状态：M0 + P0 可运行

P0 已完成（见 docs/backlog.md）：引擎迁移 FastAPI/uvicorn、授权根与索引元数据落
SQLite（app.db / index.db）、引擎打包为 `docmind-sidecar.exe`（onedir）。

已经跑通的链路：

```
选文件夹 → 扫描 → 建索引 → 提问 → SSE 流式回答 → 引用卡片 → 定位文件 → 关窗退出无残留
```

**M0 的回答是"本地关键词检索摘要"，不是大模型生成**（界面有 `M0` 徽标明示）。
模型、向量检索、PDF/Office/音频/图片解析在 M1 接入，
取舍与收敛计划见 [docs/adr/0001-m0-scope.md](./docs/adr/0001-m0-scope.md)。

## 快速开始

```powershell
# 0) 环境（Go 1.23+ / Node 20+ / Python 3.11+ / wails CLI / uv）
#    uv 负责引擎的 Python 依赖（没有就先 python -m pip install uv）
wails doctor

# 1) 缓存与 PATH 指向仓库内（沙箱/受限环境必须）
Set-ExecutionPolicy -Scope Process Bypass -Force   # 脚本带 UTF-8 BOM，Restricted 策略下会被拦
. .\scripts\env.ps1

# 2) 开发模式（Vite 34115 + 引擎 8765）
powershell -ExecutionPolicy Bypass -File scripts\dev.ps1

# 3) 发布构建（产出 build\bin\DocMind.exe）
wails build -clean -platform windows/amd64

# 4) 一键验收
powershell -ExecutionPolicy Bypass -File scripts\verify.ps1
```

直接体验（不开发）：双击 `build\bin\DocMind.exe`。首次运行会在
`%LOCALAPPDATA%\DocMind\` 建数据目录；引擎由应用自动拉起（M0 用 `python -m docmind`，
打包成 `docmind-sidecar.exe` 后自动优先使用 exe）。

第一次构建会下载 Go 模块与前端依赖。`verify.ps1` 会把每个步骤标成
`[OK] / [SKIP] / [FAIL]`，`[SKIP]` 表示当前环境缺少该工具（原因会打印），
不计入失败；任何 `[FAIL]` 都会让退出码非 0。

## 目录速览

| 路径 | 作用 |
| --- | --- |
| `cmd/app` | 程序入口，只做装配 |
| `internal/app` | 生命周期：配置、日志、存储、引擎监管 |
| `internal/sidecar` | 子进程管理：启动 / 握手 / 健康巡检 / 自愈 / 杀树 |
| `internal/binding` | 暴露给前端的唯一出口 |
| `internal/client` | 调引擎的 HTTP 客户端（token、trace、SSE） |
| `frontend/` | Vue 3 界面 |
| `sidecar/` | Python 引擎（M0 零第三方依赖） |
| `scripts/` | `dev` / `verify` / `smoke` / `check-openapi` … |
| `docs/` | 接口契约、事件、数据库结构、ADR |
| `testdata/` | 冒烟用固定样本 |

## 进程与端口

| 进程 | dev | prod | 绑定 |
| --- | --- | --- | --- |
| Vite | 34115 | — | 127.0.0.1 |
| Wails 主进程 | 不监听 | 不监听 | — |
| Python 引擎 | 8765 | 系统分配 | 仅 127.0.0.1 |

前端**永远不直接**访问引擎端口，所有数据经 Go 中转，token 只存在 Go 内存里。

## 数据目录

`%LOCALAPPDATA%\DocMind\`（可用 `DOCMIND_HOME` 覆盖）
内含 `config/`、`db/app.db`、`index/index.db`、`models/`、`logs/`。
**用户自己的文件永远只读**——应用不会修改、移动或删除它们。

## 常用环境变量

| 变量 | 作用 |
| --- | --- |
| `DOCMIND_HOME` | 覆盖数据目录 |
| `DOCMIND_DEV=1` | 开发模式：引擎固定 8765、日志 debug |
| `DOCMIND_PYTHON` | 指定 Python 解释器 |
| `DOCMIND_SIDECAR` | 指定引擎可执行文件 |
| `DOCMIND_LLM_KEY` | 过渡：LLM 密钥（P1-4 接入凭据管理器后废弃，仅本机调试用） |
| `HF_ENDPOINT` | 模型下载镜像（如 `https://hf-mirror.com`） |
| `DOCMIND_STRICT_SIDECAR=1` | 禁止回退到 `python -m docmind`（发版校验用） |
| `DOCMIND_LOG_LEVEL` | `debug` / `info` / `warn` / `error` |
