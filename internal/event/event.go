// Package event 收敛 P1 → 前端的事件名（AGENTS.md §11-B）。
package event

// 事件名一律 `<域>:<动作>`，全小写。新增事件必须先登记到 docs/events.md。
const (
	SidecarStatus = "sidecar:status"
	JobProgress   = "job:progress"
	JobDone       = "job:done"
	JobError      = "job:error"
	ChatDelta     = "chat:delta"
	ChatCitations = "chat:citations"
	ChatDone      = "chat:done"
	ChatError     = "chat:error"
	ModelProgress = "model:progress"
)

// Emitter 由 app 层注入，实际调用 Wails runtime.EventsEmit。
type Emitter func(name string, payload any)
