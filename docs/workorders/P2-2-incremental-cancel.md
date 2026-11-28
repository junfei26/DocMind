# 工作单 P2-2 · 索引增量与取消

| 项 | 值 |
| --- | --- |
| 任务 | P2-2（`docs/backlog.md`） |
| 现状 | 每次索引都**全量重解析**；`sha256` 列留空未用；删除文件不软删；`POST /v1/jobs/{id}/cancel` 不存在；`CancelJob` 绑定在 AGENTS §11-A 里但**代码没有**；同 root 并发索引不拦截 |
| 预估改动 | Python 8 文件（1 迁移 + 6 改 + 1 新测试）+ Go 4 文件 + 前端 5 文件 + 文档 3 处 |
| 验收人 | lead（提交前必须附命令输出，§8.4-29） |

---

## 0. 契约先行（先改 AGENTS.md，再写代码）

### 0.1 §7.2 增量与删除：补充三条可执行规则

1. **快筛顺序固定**：`size + mtime_ns` 相同 → 直接判 `unchanged`（不读内容）；不同 → 分块读算 `sha256`，与库中相同 → 只更新 `mtime_ns` 并判 `unchanged`；不同 → 重建。
2. **删除只软删，且必须"根目录成功扫描"才允许**：root 路径不存在/不可读（如移动硬盘拔掉）→ 记 reason 并**跳过删除**，禁止把整棵树标记删除。
3. **重复索引不得改变 `chunk_id`**（`sha1(rel_path|locator|start|end)` 已稳定；增量重建后同一内容必须得到相同 id）。

### 0.2 §11-A 绑定：`CancelJob` 已列签名但实现缺失 → 本单补齐

```go
CancelJob(jobID string) error
```

### 0.3 §11-B 事件：`job:done` 增加两个字段（前端据此区分"完成"与"已取消"）

```json
{"job_id":"…","indexed":3,"unchanged":4,"skipped":0,"failed":0,"cancelled":false,"reasons":[]}
```

- `unchanged`：本次因内容未变而跳过的文件数（不再混入 `skipped`）。
- `cancelled`：true 表示用户取消，已经索引的文件**保留**。
- `job` 的 `state` 新增取值 `cancelled`。

### 0.4 错误码：不新增

- 同一 root 已有任务 → `E_CONFLICT`（§5.2 已登记）
- 取消不存在的 job → `E_NOT_FOUND`
- 取消已结束的 job → **幂等成功**（200，不改状态）

---

## 1. 目标与验收故事

- 同一目录二次索引：`job:done.unchanged == 候选文件数`、`indexed == 0`，且**不调用嵌入模型**；耗时主要由 stat 组成。
- 改一个文件的内容 → 只重建该文件，其余 `unchanged`。
- 只 touch 文件（mtime 变、内容不变）→ 不重建（sha256 判定），`unchanged` 计数。
- 文件被删 → 该文件从检索结果消失，`files.deleted_at` / `chunks.deleted_at` 有值，其它文件不受影响。
- 索引进行中点「取消索引」→ 5 秒内停止，`job.state=cancelled`、`job:done.cancelled=true`，UI 回到可输入状态，已索引内容可正常检索。
- 同一 root 连续点两次「建立索引」→ 第二次返回 `E_CONFLICT`，不产生第二个任务。

---

## 2. 范围

### 2.1 新建

| 文件 | 职责 |
| --- | --- |
| `sidecar/src/docmind/index/migrations/0003_chunks_deleted_at.sql` | `chunks.deleted_at` 列 + 索引（软删） |
| `sidecar/tests/test_incremental.py` | 增量/删除/冲突/取消的单测（用假 encoder 统计调用次数） |

### 2.2 修改

| 文件 | 改动 |
| --- | --- |
| `sidecar/src/docmind/index/store.py` | 增量快筛、sha256、软删、取消检查、`unchanged` 计数、`Job` 字段 |
| `sidecar/src/docmind/index/migrate.py` | 0003 迁移接入（沿用现有 NNNN 机制） |
| `sidecar/src/docmind/api/routes_index.py` | `POST /v1/jobs/{job_id}/cancel`；启动时 `E_CONFLICT` 检查 |
| `sidecar/src/docmind/schemas/requests.py` | 取消请求体（可复用 `TraceOnlyRequest`） |
| `sidecar/src/docmind/schemas/responses.py` | `JobStatusResponse` 增加 `unchanged` / `cancelled` |
| `sidecar/src/docmind/state.py` | `JobRegistry` 增加按 root 的活跃任务登记与取消 |
| `docs/openapi.yaml` | cancel 路由 + job 字段 |
| `internal/client/client.go` | `CancelJob(ctx, traceID, jobID)` → POST |
| `internal/binding/binding.go` | `CancelJob` 绑定实现；`pollJob` 处理 `cancelled`；`job:done` 带 `unchanged/cancelled` |
| `internal/model/model.go` | `Job` 增加 `Unchanged` / `Cancelled` |
| `frontend/src/api/binding.ts` | `cancelJob(jobId)` |
| `frontend/src/stores/app.store.ts` | `cancelIndex()`；`job:done` 区分取消 |
| `frontend/src/App.vue` | 索引进度区加「取消索引」按钮 + 取消后的结果文案 |
| `frontend/src/locales/zh-CN.ts` | `cancelIndex` / `indexingCancelled(n)` 文案 |
| `frontend/src/types/models.ts` | `JobDone` 增加 `unchanged` / `cancelled` |
| `docs/backlog.md` | P2-2 标记完成；`S-13`（compact 接口未实现） |

---

## 3. 数据契约（照抄）

### 3.1 增量判定（每个候选文件）

```
row == files[doc_id]
if row is None or row.deleted_at is not None:        → 重建
elif row.size == stat.size and row.mtime_ns == stat.mtime_ns:
                                                     → unchanged（不读内容）
else:
    sha = sha256_file(path)      # 1MB 分块读，禁止整文件载入（§8.3-18）
    if sha == row.sha256:        → 只更新 mtime_ns + sha256，unchanged
    else:                        → 重建
```

- 重建时写入 `sha256`（此前该列一直为空，本单开始填充）。
- `unchanged` 计数进 `job.unchanged`；`skipped` 仍只表示"不在白名单/被跳过"，语义不变。

### 3.2 删除（软删）

```
seen = 本次扫描到的 (root_id, rel_path) 集合
for row in files where root_id in scanned_roots and deleted_at is null and (root_id, rel_path) not in seen:
    files.deleted_at = now
    chunks.deleted_at = now for that doc_id
    DELETE FROM fts_chunks WHERE chunk_id in (...)
    DELETE FROM vec_chunks WHERE chunk_id in (...)
```

- **仅当该 root 本次扫描成功**（路径存在且遍历完成）才执行上面的删除；root 缺失/不可读时只 `add_reason`，不删。
- 检索两路（FTS / vec）都必须过滤 `chunks.deleted_at IS NULL`（FTS 行已删除，vec 行已删除，但仍在 SQL 里加 join 过滤作为兜底）。

### 3.3 取消

```
POST /v1/jobs/{job_id}/cancel  → 200 {"job_id": "...", "state": "cancelled"}
```

- 未知 job → 404 `E_NOT_FOUND`；
- job 已 `done`/`failed`/`cancelled` → 200 幂等，不改状态；
- running → 置 `state=cancelled`，扫描线程在**下一个检查点**退出：
  - 每处理完一个文件；
  - 音频解析的每 5 分钟切片（P1-5 已埋 `should_cancel`，本单接线后生效）；
  - 嵌入批量之后（避免取消后仍写半批向量）。
- 取消后：不删除已写入的文档，`job` 收尾为 `state=cancelled`，`job:done.cancelled=true`，`indexed/unchanged/failed` 为已完成部分。
- 取消**必须释放**该 root 的活跃任务登记，否则用户会一直撞 `E_CONFLICT`。

---

## 4. 并发与冲突（E_CONFLICT）

- `JobRegistry.start(job_id, root_ids)`：若任一 root 已有 running job → 抛 `E_CONFLICT`（hint「该目录正在索引，请等待或取消」）。
- 结束（done/failed/cancelled）必须在 `finally` 里释放登记。
- 单测覆盖：同 root 第二次启动 409；第一个结束后可再次启动。

---

## 5. 实现顺序（建议）

1. 迁移 0003 + `Job`/`JobRegistry` 字段；先把状态机跑通（不改增量逻辑）。
2. `store.scan` 增量快筛 + sha256 + `unchanged` 计数（先不做删除）。
3. 删除软删 + 检索过滤 + "root 不可读不删"保护。
4. cancel 路由 + registry 取消 + 检查点 + 冲突拦截。
5. Go 绑定 `CancelJob` + `pollJob` 取消分支 + `job:done` 新字段。
6. 前端取消按钮 + 文案 + 类型。
7. 测试与 smoke。

---

## 6. 验收（缺一不可）

### 6.1 命令

```powershell
. .\scripts\env.ps1
cd sidecar
uv sync --extra dev --extra build --frozen
uv run pytest -q
uv run ruff check src tests
uv run mypy src
cd ..
go build ./... ; go vet ./... ; go test ./... -count=1
powershell -ExecutionPolicy Bypass -File scripts\verify.ps1
```

### 6.2 必须存在的单测（`test_incremental.py`）

| 用例 | 断言 |
| --- | --- |
| 二次扫描全部未变 | `unchanged == 文件数`、`indexed == 0`、假 encoder `embed` 调用 **0 次** |
| 改内容 | 仅该文件 `indexed=1`，其余 `unchanged`；旧 chunk_id 消失、新 id 出现 |
| 只 touch | `unchanged` 包含该文件且 `indexed=0`（sha256 相等） |
| 删除文件 | `files.deleted_at` 非空、`chunks.deleted_at` 非空、检索不到该文件 |
| root 不存在 | 不删除任何行，`reasons` 有记录 |
| 并发同 root | 第二次 `E_CONFLICT` |
| 取消 | 处理到一半置 cancelled → 任务在 5s 内结束、`state=cancelled`、`indexed` 为已完成数 |
| 取消幂等 | 对 done/cancelled job 再取消返回成功且状态不变 |

### 6.3 性能断言（本机实测写进交付说明）

- `testdata/docs`（7 文件）二次索引：`unchanged=7`、`indexed=0`、耗时与首次对比（记录两次数值）；
- 二次索引不得加载嵌入模型（`capabilities.model_state` 仍 `not_loaded`）；
- 日志中不得出现第二次的 `stage=embed`。

### 6.4 smoke 新增（可选但建议）

索引两次：第二次 `job:done.unchanged` 等于文件数；取消断言不做进 smoke（时序不稳），列入手工验收。

### 6.5 手工验收

- 索引大目录时点「取消索引」→ 按钮立即禁用、进度条停止、5 秒内出现「已取消（已索引 N 个）」；
- 取消后立刻再次索引 → 不报 `E_CONFLICT`；
- 拔掉移动硬盘后索引 → 只报错不删索引（重新插上后内容仍在）。

---

## 7. 风险与已知限制

1. **取消是协作式**：解析单个超大文件期间不会立即中断（音频按 5 分钟切片检查，PDF 单页解析不可中断）；UI 文案避免承诺"立即"。
2. **`compact` 不在本单**：`POST /v1/index/compact` 仍未实现，软删的 chunk 会占空间 → 登记 `S-13`。
3. **sha256 只对变更候选计算**：mtime 精度问题（如程序改写但 mtime 相同）理论上会漏更；可接受，若要更强可加 size 二次确认（本单已含）。
4. **并发为进程内**：单 sidecar 单进程，registry 足够；不需要跨进程锁。
5. **取消后不自动重跑未完成的文件**：下次索引会按增量补齐（未写入的文件没有 files 行 → 视为新增）。

---

## 8. 提交拆分（建议 5 个）

```
docs(agents): P2-2 增量/删除/取消语义与 job:done 字段
feat(sidecar): 索引增量快筛与 sha256 校验
feat(sidecar): 删除文件软删与检索过滤（0003 迁移）
feat(sidecar): 任务取消接口与同 root 冲突拦截
feat(app): CancelJob 绑定与前端取消索引
test(sidecar): 增量/删除/冲突/取消单测
```

---

## 9. 自检清单（提交前逐条打勾）

- [ ] AGENTS §7.2/§11-A/§11-B 与实现一致；openapi 与 Pydantic 一致
- [ ] `unchanged` 与 `skipped` 语义分离，`job:done` 两个新字段都下发
- [ ] `sha256` 分块读（≤1MB/次），无整文件载入
- [ ] root 不可读时**绝不**软删
- [ ] 检索两路都过滤 `deleted_at`
- [ ] 取消后释放 root 登记；重复取消幂等
- [ ] 迁移 0003 可在已有 index.db 上平滑升级（用旧库副本验证）
- [ ] 前端取消按钮在非索引状态不可见/禁用；取消后 UI 回到可输入
- [ ] `pytest` / `ruff` / `mypy` / `go test` / `verify.ps1` 全绿并贴输出
- [ ] 包体无增长（本单不加依赖）
