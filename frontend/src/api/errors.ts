import type { AppError } from '../types/models'

// Wails 把 Go 的 error 以字符串形式 reject（格式 "E_XXX: 文案"）。
// 这里解析回结构化错误，保证 UI 逻辑只依赖 code（AGENTS.md §5.1）。
const CODE_RE = /^(E_[A-Z_]+):\s*([\s\S]*)$/

export function toAppError(err: unknown): AppError {
  if (isAppError(err)) return err

  let raw = ''
  if (typeof err === 'string') raw = err
  else if (err instanceof Error) raw = err.message
  else if (err && typeof err === 'object') raw = JSON.stringify(err)

  const matched = CODE_RE.exec(raw)
  if (matched) {
    return { code: matched[1] ?? 'E_INTERNAL', message: matched[2] ?? raw, retryable: false }
  }
  return { code: 'E_INTERNAL', message: raw || '未知错误', retryable: false }
}

function isAppError(value: unknown): value is AppError {
  if (!value || typeof value !== 'object') return false
  const obj = value as Record<string, unknown>
  return typeof obj.code === 'string' && typeof obj.message === 'string'
}
