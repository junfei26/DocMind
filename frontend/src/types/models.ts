// 与 Go 侧 DTO 一一对应的类型（字段名即契约，snake_case）

export interface Root {
  id: string
  path: string
  display_name: string
  is_dir: boolean
  file_count: number
  indexed_at?: string
  created_at: string
}

export interface Citation {
  index: number
  chunk_id: string
  root_id: string
  rel_path: string
  abs_path: string
  display_name: string
  locator: string
  title_path: string
  snippet: string
  score: number
}

export type PreviewKind = 'text' | 'image' | 'pdf' | 'audio' | 'unsupported'

export interface PreviewData {
  kind: PreviewKind
  mime: string
  text?: string
  data_url?: string
  size: number
  truncated: boolean
  message?: string
}

export type SidecarState = 'starting' | 'ready' | 'degraded' | 'failed'

export interface SidecarStatus {
  state: SidecarState
  port: number
  version: string
  code?: string
  message?: string
}

export interface AppInfo {
  version: string
  data_dir: string
  os: string
  implementation: string
  sidecar: SidecarStatus
}

export interface AppError {
  code: string
  message: string
  hint?: string
  retryable: boolean
  trace_id?: string
  details?: Record<string, unknown>
}

export interface JobProgress {
  job_id: string
  stage: string
  done: number
  total: number
  file?: string
}

export interface JobDone {
  job_id: string
  indexed: number
  unchanged: number
  skipped: number
  failed: number
  cancelled: boolean
  reasons?: string[]
}

export interface ChatDelta {
  message_id: string
  seq: number
  text: string
}

export interface ChatCitations {
  message_id: string
  citations: Citation[]
}

export interface ChatDone {
  message_id: string
  finish_reason: string
  no_hit: boolean
  m0: boolean
}

export interface ChatError {
  message_id: string
  error: AppError
}

export interface Diagnostics {
  sidecar_status: SidecarStatus
  stderr_tail: string
  data_dir: string
  log_dir: string
}

// ---- 设置页（工作单 P2-1 §3.2：形状照抄，字段名即契约） --------------------

export interface LLMSettings {
  provider: string
  base_url: string
  model: string
  temperature: number
  max_tokens: number
  timeout_seconds: number
}

export interface RAGSettings {
  top_k: number
  min_score: number
  chunk_size: number
  chunk_overlap: number
  max_context_tokens: number
  enable_rerank: boolean
}

export type AudioModelName = 'tiny' | 'base' | 'small'

export interface AudioSettings {
  model: AudioModelName
}

export type AudioModelState =
  | 'not_downloaded'
  | 'downloading'
  | 'downloaded'
  | 'ready'
  | 'error'

export interface AudioModelStatus {
  name: AudioModelName
  state: AudioModelState
  done: number
  total: number
  error: string
}

export interface Settings {
  llm: LLMSettings
  rag: RAGSettings
  audio: AudioSettings
  has_api_key: boolean
}

export interface TestResult {
  ok: boolean
  latency_ms: number
  message?: string
}

// ---- 会话与消息持久化（P2-1b；字段名与 Go DTO 一致） ------------------------

export interface Session {
  id: string
  title: string
  created_at: string
  updated_at: string
  message_count: number
}

export interface Message {
  id: string
  session_id: string
  role: 'user' | 'assistant'
  content: string
  citations: Citation[]
  no_hit: boolean
  finish_reason: 'stop' | 'cancelled' | 'error'
  trace_id?: string
  created_at: string
}
