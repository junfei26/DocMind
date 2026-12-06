# ADR 0001：M0 骨架的取舍与收敛计划

> ⚠️ **本 ADR 已被 [ADR 0002](./0002-p0-complete.md) 取代（2026-11-24）。**
> 下文"当前实现"一列（标准库 `http.server`、`roots.json`、`index.json`）是 M0 的历史状态，
> **不是现在的实现**。现在的实现是 FastAPI + 两个 SQLite 库 + 打包 exe。
> 本文件保留为历史记录，用来解释"当时为什么这么将就"。

- 状态：已取代（原：已接受·临时决策）
- 日期：2026-11-24
- 决策人：项目负责人 + AI 代理

## 背景

目标是先把"三进程骨架"跑起来：Wails 主进程把 Python 引擎拉起、完成握手、
前端拿到 `ready` 后能走通"选文件 → 建索引 → 提问 → 看引用 → 退出无残留"。

当前构建环境的两个硬约束：

1. **Python 侧无法安装第三方包**：沙箱对 `tempfile.mkdtemp()` 创建的目录不给
   当前用户写权限，`pip` / `uv` 在解包阶段的临时目录直接 `PermissionError`。
2. **未安装 pnpm / uv**：`npm` 可用，Python 为 3.14（非契约锁定的 3.11）。

> **更新（2026-12-06）**：S-1 已完成，前端已迁移到 **pnpm 9.15.9**（`pnpm-lock.yaml` + `packageManager` + CI `pnpm/action-setup`）。下表"npm"为 M0 当时的环境限制，不再代表当前实现。

## 决策

M0 采用**零第三方依赖**的最小实现，保证"能构建、能跑、能验收"，而不是先堆架构。

| 项 | 契约要求 | M0 实际 | 原因 | 收敛到 |
| --- | --- | --- | --- | --- |
| 引擎框架 | FastAPI + uvicorn | 标准库 `http.server` | 无法安装依赖 | M1 替换 `server.py`（路由层已隔离） |
| 引擎入口 | `uvicorn.run` | `ThreadingHTTPServer` | 同上 | 同上 |
| 数据校验 | Pydantic 模型 | `http_types.RequestContext` + 手写校验 | 同上 | M1 全量 Pydantic |
| 应用存储 | SQLite `app.db` | `roots.json` | 减少 M0 面积 | M1 迁移 `internal/store` |
| 索引 | sqlite-vec + FTS5 | `index.json` + 明文缓存 | 同上 | M1 迁移 `sidecar/src/docmind/index` |
| 日志 | zap | 标准库 `log/slog` | 去掉一个依赖 | 可保持 slog（更轻） |
| 前端包管理 | pnpm | npm（缓存指向仓库内） | 环境无 pnpm | M1 切换 pnpm |
| 测试 | `go test -race` | `go test`（无 `-race`） | `CGO_ENABLED=0` 时 Windows 不支持 race | CI 上单独开 race |
| 引擎分发 | PyInstaller onedir | 开发态 `python -m docmind` | 无 PyInstaller | M1 打包 exe，`DOCMIND_STRICT_SIDECAR=1` 生效 |
| 回答生成 | LLM + 引用映射 | 关键词检索摘要 + 真实引用 | 无模型、无 Key | M1 接 LLM，引用仍由后端生成 |

## 刻意保留的契约部分（未走样）

以下内容在 M0 就已严格落地，后续只增不改：

- 端口表：Vite 34115 / P1 不监听 / 引擎 dev 8765、prod 动态端口（AGENTS.md §6.2）。
- 握手协议：引擎 stdout 单行 JSON `{"event":"ready",...}`，其余日志走 stderr。
- token 鉴权：每次启动生成随机 token，经命令行传入，只存 P1 内存。
- 回环绑定：引擎拒绝非 `127.0.0.1` 的 `--host`（退出码 3）。
- 错误信封与错误码：Go 与 Python 共用同一形状，`E_*` 码表可对齐。
- 事件名与 payload：`internal/event` ↔ `frontend/src/api/events.ts` ↔ `docs/events.md`。
- 只读承诺：引擎只读用户文件，索引缓存只写 `<data>/index`。
- 孤儿防护：Windows Job Object + 引擎侧父进程监听（双保险）。
- 引用契约：`chunk_id` / `abs_path` / `locator` 可在前端直接定位与校验。

## 已知缺口（M1 必做）

1. `Ask` 的绑定签名用基础类型（`question, rootIDs, topK`）而非 `AskRequest`
   结构体：Wails 依据 Go 字段名生成 TS 类型，会破坏 snake_case 约定。
2. `E_NOT_IMPLEMENTED` 已登记：`SetAPIKey` / `TestLLM` 尚未实现。
3. 索引只在文件粒度，没有切块与向量；`locator` 用到 `line:N`（AGENTS.md §7.3 未定义
   纯文本的 locator，M1 补进契约）。
4. 无 eslint / vitest / ruff / mypy（工具未安装），`verify.ps1` 以 `[SKIP]` 显式标注。

## 影响

- 用户可见差异：回答是"检索摘要"而非模型生成，UI 有 `M0` 徽标明示，不会伪装成 AI 回答。
- 迁移成本被限制在三个文件：`sidecar/src/docmind/server.py`、`internal/store`、
  `sidecar/src/docmind/index/store.py`。
