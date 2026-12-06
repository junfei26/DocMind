// Package model 存放跨进程共享的 DTO。JSON 一律 snake_case（AGENTS.md §4.1）。
package model

// TimestampLayout 是传输层统一时间格式：UTC RFC3339 带毫秒。
const TimestampLayout = "2006-01-02T15:04:05.000Z"

// Root 是一个已授权的文件或文件夹，是索引的边界。
// 时间字段用字符串而不是 time.Time：Wails 无法把 time.Time 映射成 TS 类型，
// 且 AGENTS.md §4.1 要求传输层统一 UTC RFC3339。
type Root struct {
	ID          string  `json:"id"`
	Path        string  `json:"path"`
	DisplayName string  `json:"display_name"`
	IsDir       bool    `json:"is_dir"`
	FileCount   int     `json:"file_count"`
	IndexedAt   *string `json:"indexed_at,omitempty"`
	CreatedAt   string  `json:"created_at"`
}

// Citation 是答案引用的唯一定义（AGENTS.md §7.4）。
type Citation struct {
	Index       int     `json:"index"`
	ChunkID     string  `json:"chunk_id"`
	RootID      string  `json:"root_id"`
	RelPath     string  `json:"rel_path"`
	AbsPath     string  `json:"abs_path"`
	DisplayName string  `json:"display_name"`
	Locator     string  `json:"locator"`
	TitlePath   string  `json:"title_path"`
	Snippet     string  `json:"snippet"`
	Score       float64 `json:"score"`
}

// QueryRequest 是 P1 → P2 的提问请求。
type QueryRequest struct {
	TraceID  string      `json:"trace_id"`
	RootIDs  []string    `json:"root_ids"`
	Question string      `json:"question"`
	TopK     int         `json:"top_k,omitempty"`
	LLM      *LLMConfig  `json:"llm,omitempty"`
	RAG      *RAGOptions `json:"rag,omitempty"`
}

// RAGOptions 是随提问传给 P2 的检索参数（来自 config.yaml 的 rag 段）。
// 不传时由 P2 用自己的默认值，保证接口向后兼容。
type RAGOptions struct {
	MinScore         float64 `json:"min_score"`
	MaxContextTokens int     `json:"max_context_tokens"`
}

// IndexOptions 是索引任务的切块与解析限制（来自 config.yaml 的 rag / ingest 段）。
type IndexOptions struct {
	ChunkSize       int `json:"chunk_size"`
	ChunkOverlap    int `json:"chunk_overlap"`
	MaxFileMB       int `json:"max_file_mb"`
	AudioMaxMinutes int `json:"audio_max_minutes"`
}

// LLMConfig 是随请求传给 P2 的 OpenAI 兼容端点参数（来自 config.yaml）。
// API Key 不走这里：经 X-LLM-Key 请求头传递（§6.1，P1-4 接凭据管理器）。
type LLMConfig struct {
	BaseURL        string  `json:"base_url"`
	Model          string  `json:"model"`
	Temperature    float64 `json:"temperature"`
	MaxTokens      int     `json:"max_tokens"`
	TimeoutSeconds int     `json:"timeout_seconds"`
}

// QueryEventError 是 SSE error 事件的负载（LLM 失败/流中断）。
type QueryEventError struct {
	Code      string `json:"code"`
	Message   string `json:"message"`
	Hint      string `json:"hint,omitempty"`
	Retryable bool   `json:"retryable"`
}

// QueryEvent 是 P2 SSE 单条事件。
type QueryEvent struct {
	Type         string           `json:"type"`
	Text         string           `json:"text,omitempty"`
	Message      string           `json:"message,omitempty"`
	Citations    []Citation       `json:"citations,omitempty"`
	NoHit        bool             `json:"no_hit,omitempty"`
	FinishReason string           `json:"finish_reason,omitempty"`
	M0           bool             `json:"m0,omitempty"`
	Error        *QueryEventError `json:"error,omitempty"`
}

// Job 是索引任务状态。
type Job struct {
	ID        string   `json:"job_id"`
	State     string   `json:"state"`
	Stage     string   `json:"stage"`
	Done      int      `json:"done"`
	Total     int      `json:"total"`
	Indexed   int      `json:"indexed"`
	Unchanged int      `json:"unchanged"`
	Skipped   int      `json:"skipped"`
	Failed    int      `json:"failed"`
	Cancelled bool     `json:"cancelled"`
	Reasons   []string `json:"reasons,omitempty"`
	File      string   `json:"file,omitempty"`
	Error     string   `json:"error,omitempty"`
}

// Health 是 /healthz 响应。
type Health struct {
	Status  string  `json:"status"`
	PID     int     `json:"pid"`
	Version string  `json:"version"`
	UptimeS float64 `json:"uptime_s"`
}

// Capabilities 是引擎能力自述。
type Capabilities struct {
	API           string   `json:"api"`
	Version       string   `json:"version"`
	Extensions    []string `json:"extensions"`
	ModelState    string   `json:"model_state"`
	LLMConfigured bool     `json:"llm_configured"`
}

// AudioModelStatus 是 whisper 档位状态（S-11）。
type AudioModelStatus struct {
	Name  string `json:"name"`
	State string `json:"state"` // not_downloaded | downloading | downloaded | ready | error
	Done  int64  `json:"done"`
	Total int64  `json:"total"`
	Error string `json:"error"`
}

// Session 是一个会话（P2-1b）。
type Session struct {
	ID           string `json:"id"`
	Title        string `json:"title"`
	CreatedAt    string `json:"created_at"`
	UpdatedAt    string `json:"updated_at"`
	MessageCount int    `json:"message_count"`
}

// Message 是一条历史消息（P2-1b；citations 为 §7.4 完整结构快照）。
type Message struct {
	ID           string     `json:"id"`
	SessionID    string     `json:"session_id"`
	Role         string     `json:"role"`
	Content      string     `json:"content"`
	Citations    []Citation `json:"citations"`
	NoHit        bool       `json:"no_hit"`
	FinishReason string     `json:"finish_reason"`
	TraceID      string     `json:"trace_id,omitempty"`
	CreatedAt    string     `json:"created_at"`
}
