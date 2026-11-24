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
  skipped: number
  failed: number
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
