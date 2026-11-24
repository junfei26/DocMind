# ADR 0002：P0 完成，ADR 0001 的临时取舍作废

- 状态：已接受
- 日期：2026-11-24
- 取代：`docs/adr/0001-m0-scope.md`（保留为历史记录）
- 决策人：项目负责人 + AI 代理

## 背景

`ADR 0001` 记录的是 M0 阶段的临时取舍（标准库 HTTP、JSON 存储、无打包），
其中"收敛到 M1"的那批条目就是 `docs/backlog.md` 的 P0 任务。2026-11-24 这三项已落地，
ADR 0001 里"当前实现"一列已经与现实相反，继续留原文会误导后续 AI。

## 变更

| 项 | ADR 0001 的临时方案 | 现在 |
| --- | --- | --- |
| 引擎框架 | 标准库 `http.server` | **FastAPI + uvicorn**，路由在 `api/`，DTO 在 `schemas/`（Pydantic） |
| 请求校验 | `http_types.RequestContext` + 手写校验 | **Pydantic 模型**（`schemas/requests.py`、`responses.py`），`http_types.py` 已删除 |
| 应用存储 | `roots.json` | **SQLite `db/app.db`**（`internal/store/db.go` + 嵌入迁移，旧 JSON 一次性导入） |
| 索引 | `index.json` + 明文缓存 | **SQLite `index/index.db`**（`index/store.py` + `index/migrate.py` + 迁移）；P1-1 起缓存不再写入，仅在升级旧库时读取 |
| 引擎分发 | 开发态 `python -m docmind` | **PyInstaller onedir `docmind-sidecar.exe`**（约 35MB，冷启动 ≈2.5s） |
| 依赖管理 | 无法安装第三方包 | **uv + `uv.lock`**，CPython 3.11 由 uv 管理 |
| 质量门禁 | pytest/ruff/mypy 全部 SKIP | pytest 19 项、ruff、**mypy strict（已进门禁）** 全绿 |

## 仍然成立的部分

- 端口表、stdout 握手协议、随机 token、仅回环绑定：未变。
- 用户文件只读：未变，索引只写 `<data>/index`。
- 错误信封与 `E_*` 码表：未变。
- 引用契约（`chunk_id` / `abs_path` / `locator`）：未变。

## 仍未做（继续留在 backlog）

- P1-1～P1-5：PDF/Office 解析、切块与向量、LLM 接入、Key 凭据管理器、音视频 OCR。
- 会话/消息/设置三张表已建但暂无写入方（P1-3/P2-1）。
- `docs/backlog.md` 的 S-1（pnpm）、S-3（`line:N` locator）等小问题。

## 影响

- `AGENTS.md` 无需改动：它描述的就是目标态，现在实现与契约一致。
- 遇到"为什么 M0 用标准库"这类问题，请看 ADR 0001 的历史说明，不要再作为当前实现引用。
