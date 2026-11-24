// P1 → UI 事件名与 Go 侧 internal/event 保持一致（AGENTS.md §11-B）。
import { EventsOff, EventsOn } from '../../wailsjs/runtime/runtime'

export const EVENT = {
  sidecarStatus: 'sidecar:status',
  jobProgress: 'job:progress',
  jobDone: 'job:done',
  jobError: 'job:error',
  chatDelta: 'chat:delta',
  chatCitations: 'chat:citations',
  chatDone: 'chat:done',
  chatError: 'chat:error',
  modelProgress: 'model:progress'
} as const

export function on<T>(name: string, handler: (payload: T) => void): void {
  EventsOn(name, handler as (data: unknown) => void)
}

export function off(names: string[]): void {
  names.forEach((name) => EventsOff(name))
}
