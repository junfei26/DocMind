# P1 → 前端事件契约

事件名一律 `<域>:<动作>`。新增事件必须先改本文件，再改 `internal/event` 与
`frontend/src/api/events.ts`。前端只用 `EventsOn` 订阅，卸载时必须 `EventsOff`。

| 事件 | payload（snake_case） | 何时发 |
| --- | --- | --- |
| `sidecar:status` | `{state: starting\|ready\|degraded\|failed\|stopped, port, version, code?, message?}` | 引擎状态机每次变更；`OnDomReady` 会补发一次当前快照。`stopped` = 被主动关闭（应用退出/重启引擎），`failed` = 崩溃且超出重启预算 |
| `job:progress` | `{job_id, stage: scan\|parse\|chunk\|embed\|persist\|done, done, total, file?}` | 索引任务轮询（250ms 一次，前端可再节流） |
| `job:done` | `{job_id, indexed, skipped, failed, reasons[]}` | 索引任务成功结束 |
| `job:error` | `{job_id, error: AppError}` | 索引任务失败 |
| `chat:delta` | `{message_id, seq, text}` | 流式回答的每个增量；`seq` 单调递增 |
| `chat:citations` | `{message_id, citations: Citation[]}` | 在 `chat:done` 之前发送，一次发完 |
| `chat:done` | `{message_id, finish_reason, no_hit, m0}` | 回答结束（正常或"未命中"） |
| `chat:error` | `{message_id, error: AppError}` | 流中断、引擎异常、被取消 |
| `model:progress` | `{name, done, total, state}` | M1 模型下载/加载（M0 不触发） |

`AppError` 形状见 `AGENTS.md §5.1`：`{code, message, hint?, retryable, trace_id?, details?}`。

## 时序（一次提问）

```
UI            P1(Go)                  P2(Python)
 |  Ask(question)                        |
 |------------>| 校验 root / 生成 trace   |
 |<-- msg_id --|                         |
 |             |-- POST /v1/query ------>|
 |             |<-- SSE delta -----------|
 |<-- chat:delta (逐条) -----------------|
 |             |<-- SSE citations -------|
 |<-- chat:citations --------------------|
 |             |<-- SSE done ------------|
 |<-- chat:done -------------------------|
```

**注意**：`Ask` 只保证"已受理"，答案完全靠事件回传；前端必须容忍 `chat:delta`
先于 `Ask` 的 Promise resolve 到达（用 `message_id` 缓冲）。
