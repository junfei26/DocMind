# 工作单 P2-1b · 会话列表与消息持久化

| 项 | 值 |
| --- | --- |
| 任务 | P2-1 后半（`docs/backlog.md` → P2-1） |
| 现状 | `sessions` / `messages` 表在 0001 就建好了，但**零代码使用**；`ListMessages` 在 §11-A 有签名、**未实现**；`Ask` 不落库；前端消息只存在内存，重启即丢 |
| 预估改动 | Go 6 文件（1 迁移 + sessions.go + sessions_test + model + binding + app）+ 前端 7 文件（1 新建 6 修改）+ 文档 3 处 |
| 验收人 | lead（提交前必须附命令输出，§8.4-29） |

---

## 0. 契约先行（先改 AGENTS.md，再写代码）

### 0.1 §11-A 绑定变更（签名固定，必须同步文档）

```go
// 变更：Ask 增加 sessionID（前端负责先 CreateSession）
Ask(question string, rootIDs []string, topK int, sessionID string) (messageID string, err error)

// 新增
CreateSession() (Session, error)
ListSessions(limit int) ([]Session, error)          // updated_at desc
RenameSession(sessionID, title string) error
DeleteSession(sessionID string) error                // 级联删消息

// 已列但未实现，本单补齐
ListMessages(sessionID string, limit int) ([]Message, error)   // 最新 N 条，按时间升序返回
```

> `Ask` 的返回值语义固定：**返回的是 assistant 消息 id**，与 `chat:*` 事件的 `message_id` 一致，前端用它关联流式草稿与历史记录。

### 0.2 §3 目录：`internal/store/` 增加 `sessions.go`

### 0.3 数据库：新增 `0002_messages_finish_reason.sql`

```sql
ALTER TABLE messages ADD COLUMN finish_reason TEXT NOT NULL DEFAULT 'stop';
```

取值：`stop` / `cancelled` / `error`（`docs/db-schema.md` 同步）。

### 0.4 错误码：不新增

- session 不存在 → `E_NOT_FOUND`
- 标题为空/过长（>80）→ `E_INPUT_INVALID`

---

## 1. 目标与验收故事

- 首次启动自动创建一个空会话；左侧显示会话列表，当前会话高亮。
- 提问后：用户消息与助理回答**落库**；重启应用后历史仍在。
- 点「新对话」→ 新会话；点历史会话 → 加载该会话消息；重命名/删除生效（删除需二次确认）。
- 流式中点「取消回答」→ 已生成的部分作为 `finish_reason=cancelled` 落库，历史里能看到。
- 删除当前会话 → 自动切到剩余最新会话；没有则新建一个空会话。
- 切换会话时必须先取消当前流式回答（避免事件串到别的会话）。

---

## 2. 范围

### 2.1 新建

| 文件 | 职责 |
| --- | --- |
| `internal/store/migrations/0002_messages_finish_reason.sql` | 迁移 |
| `internal/store/sessions.go` | 会话/消息 CRUD（与 Roots 同库） |
| `internal/store/sessions_test.go` | 单测 |
| `frontend/src/stores/sessions.store.ts` | 会话列表状态与操作 |

### 2.2 修改

| 文件 | 改动 |
| --- | --- |
| `internal/model/model.go` | `Session{id,title,created_at,updated_at,message_count}`、`Message{id,session_id,role,content,citations,no_hit,finish_reason,trace_id,created_at}` |
| `internal/binding/binding.go` | `Deps.Sessions`；`Ask` 加 `sessionID` 并落库；四个新方法；删除会话前取消其进行中的回答 |
| `internal/app/app.go` | 用同一个 `rootsDB` 构造 `store.NewSessions`，注入 Deps |
| `frontend/src/api/binding.ts` | 5 个新封装 + `ask` 带 sessionId |
| `frontend/src/stores/chat.store.ts` | 按会话加载/清空消息；`ask` 传 activeSessionId；取消/完成后刷新 |
| `frontend/src/App.vue` | 侧栏新增「会话」区块（新对话、列表、重命名/删除） |
| `frontend/src/views/ChatView.vue` | 切换会话后滚动到底；空会话提示 |
| `frontend/src/locales/zh-CN.ts` | 会话相关文案 |
| `frontend/src/types/models.ts` | `Session` / `Message` 类型 |
| `AGENTS.md` / `docs/db-schema.md` / `docs/backlog.md` | 契约与状态同步 |

---

## 3. 数据契约（照抄）

### 3.1 表结构（0001 已存在，本单开始使用）

```sql
sessions(id TEXT PK, title TEXT NOT NULL DEFAULT '', created_at TEXT, updated_at TEXT)
messages(id TEXT PK, session_id TEXT REFERENCES sessions(id), role TEXT CHECK(role IN ('user','assistant')),
         content TEXT NOT NULL, citations TEXT, no_hit INTEGER NOT NULL DEFAULT 0,
         trace_id TEXT, created_at TEXT, finish_reason TEXT NOT NULL DEFAULT 'stop')
```

### 3.2 行为约定

1. **创建会话**：`title=""`；`ListSessions` 按 `updated_at DESC`，返回 `message_count`（子查询计数）。
2. **自动标题**：首次插入 user 消息且 `title` 为空时，`title = 问题前 30 字`（换行折叠为空格，去首尾空白）。
3. **消息写入**：
   - `Ask` 先写 user 消息（新 id），再流式请求；
   - `chat:done` → 写 assistant（`id=返回的 messageID`、`content=完整文本`、`citations=JSON`、`no_hit`、`finish_reason=stop`）；
   - 用户取消 → 写部分文本，`finish_reason=cancelled`；
   - 流式错误 → 若已有部分文本则写 `finish_reason=error`，否则不写；
   - 每次写消息都 `UPDATE sessions SET updated_at=?`。
4. **删除会话**：先取消该会话进行中的 ask，再在一个事务里 `DELETE messages WHERE session_id` + `DELETE sessions`（硬删；会话不是用户文件）。
5. **ListMessages**：`ORDER BY created_at DESC LIMIT ?` 后**反转为升序**返回；默认上限 200（前端传 200）。
6. **标题校验**：`strings.TrimSpace` 后 1–80 字符；空 → `E_INPUT_INVALID`；超长截断到 80（而不是报错，重命名体验更好）——注意：空报错、超长截断。
7. **DB 所有权**：`Sessions` 与 `Roots` 共用 `app.db` 的同一个 `*sql.DB`；**`Sessions.Close()` 不关闭连接**（由 `Roots.Close` 统一关闭），避免关库顺序问题。

### 3.3 citations JSON

`messages.citations` 存 `[]Citation` 的 JSON 快照（§7.4 的完整结构），读取时反序列化；解析失败按空数组处理并记 WARN（不阻塞历史加载）。

---

## 4. 前端行为

1. `sessions.store`：
   - `load()`：`ListSessions(100)`；空列表 → `CreateSession()`；
   - `activeId`：默认第一条；切换时调用 `chat.loadMessages(activeId)`；
   - `create()` / `rename(id,title)` / `remove(id)`；
   - 删除当前会话后：选列表第一条，空则新建。
2. `chat.store`：
   - `messages` 来自 `ListMessages`；新提问先 push 本地草稿（与事件同构），完成后以服务端为准刷新；
   - `ask()` 传 `activeSessionId`；切换会话前 `cancel()` 当前流式回答；
   - 事件只处理 `message_id` 属于当前会话的（assistant id 由 Ask 返回并记录）。
3. `App.vue`：
   - 侧栏顺序：brand → **会话**（`＋ 新对话` + 列表）→ 知识来源 → 操作 → 进度 → foot；
   - 会话项显示标题（单行截断 + `title` 悬停）、消息数；hover 出现重命名/删除；
   - 删除用 `confirm`；重命名用内联输入（Enter 提交、Esc 取消）。
4. 文案全部进 `locales/zh-CN.ts`：`newChat`、`sessions`、`untitledSession`、`rename`、`delete`、`deleteSessionConfirm`、`messageCount(n)`、`cancelAnswer`。

---

## 5. 测试

### 5.1 Go 单测（`internal/store/sessions_test.go`）

| 用例 | 断言 |
| --- | --- |
| CRUD | 创建 → 列表 1 条 → 重命名 → 删除 → 列表 0 条且消息被级联删除 |
| 排序 | 两个会话先后更新 → `ListSessions` 按 `updated_at` 倒序 |
| 自动标题 | 首次 user 消息后 title 非空且 ≤30 字；第二次提问不改标题 |
| 消息顺序/上限 | 写 5 条取 3 条 → 返回最新 3 条且升序 |
| citations 往返 | JSON 序列化→反序列化一致；损坏 JSON 不 panic |
| 校验 | 空标题 → `E_INPUT_INVALID`；81 字 → 截断到 80 |
| 迁移 | 旧库（0001）插入消息后应用 0002 → 列存在、旧行 `finish_reason='stop'` |

### 5.2 命令

```powershell
. .\scripts\env.ps1
go build ./... ; go vet ./... ; go test ./... -count=1
npm --prefix frontend run typecheck
npm --prefix frontend run build
powershell -ExecutionPolicy Bypass -File scripts\build-sidecar.ps1
powershell -ExecutionPolicy Bypass -File scripts\smoke.ps1
powershell -ExecutionPolicy Bypass -File scripts\verify.ps1   # VERIFY OK
```

> 本单只动 P1（Go + 前端），sidecar 不需要改；`build-sidecar` 仍要跑，确认 wails 生成绑定后前端类型正确。

### 5.3 手工验收

1. 启动应用 → 左侧有一个「新对话」会话；提问后左侧标题变成问题前 30 字；
2. 关闭应用重开 → 会话与消息都在，顺序正确；
3. 新建第二个会话、提问、再切回第一个 → 消息正确切换，无串台；
4. 流式中点「取消回答」→ 历史里出现部分回答（`cancelled` 样式可选）；
5. 删除当前会话 → 自动切到下一条；删光后自动新建空会话。

---

## 6. 风险与已知限制

1. `Ask` 是**签名变更**，`frontend/wailsjs` 生成物会变，必须 `wails build` 后前端才通过 typecheck；旧调用点（chat.store）同步改。
2. 会话删除是**硬删**（会话不是用户文件，不适用 §7.1 软删）。
3. 消息不存 token 用量/模型名（表里没有列）；若后续要「重新生成」需另加迁移。
4. 事件没有会话维度：切换会话时若后台流仍在，可能收到旧会话事件 → 前端按 `message_id` 过滤，且切换前主动 `CancelAsk`。
5. 历史消息超过 200 条时只显示最近 200（分页不在本单）。

---

## 7. 提交拆分（建议 5 个）

```
docs(agents): P2-1b 会话绑定与消息持久化契约
feat(store): 会话与消息 CRUD + finish_reason 迁移
feat(app): Ask 落库与会话绑定（Create/List/Rename/DeleteSession）
feat(frontend): 会话列表与消息加载
test(store): 会话/消息/迁移单测
```

---

## 8. 自检清单（提交前逐条打勾）

- [ ] AGENTS §11-A 与实现签名一致；`docs/db-schema.md` 更新 finish_reason
- [ ] `Ask` 返回 assistant messageID，且与事件 `message_id` 相同
- [ ] 用户消息先落库、assistant 仅在 done/cancel/有内容的 error 时落库
- [ ] 自动标题只在首次提问且 title 为空时设置
- [ ] 删除会话前取消其进行中的 ask，且级联删消息
- [ ] 切换会话先取消流式回答，事件按 message_id 过滤
- [ ] 所有用户可见文案在 locales，无硬编码中文
- [ ] `go test` / `typecheck` / `build` / `verify.ps1` 全绿并贴输出
- [ ] 未改动 sidecar / openapi（本单不涉及 P2）
