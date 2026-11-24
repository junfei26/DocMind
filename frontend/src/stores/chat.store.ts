import { ref } from 'vue'
import { defineStore } from 'pinia'
import { api } from '../api/binding'
import { EVENT, on } from '../api/events'
import { toAppError } from '../api/errors'
import type { AppError, ChatCitations, ChatDelta, ChatDone, ChatError, Citation } from '../types/models'

export interface ChatMessage {
  id: string
  role: 'user' | 'assistant'
  text: string
  citations: Citation[]
  state: 'streaming' | 'done' | 'error'
  noHit: boolean
  m0: boolean
  error?: AppError
}

export const useChatStore = defineStore('chat', () => {
  const messages = ref<ChatMessage[]>([])
  const pending = ref(false)
  const streamingId = ref('')
  // 事件可能先于 message_id 返回到达，这里先缓冲再回填
  const buffered = new Map<string, string>()

  function find(id: string): ChatMessage | undefined {
    return messages.value.find((m) => m.id === id)
  }

  function ensure(id: string): ChatMessage {
    const existing = find(id)
    if (existing) return existing
    const draft: ChatMessage = {
      id,
      role: 'assistant',
      text: buffered.get(id) ?? '',
      citations: [],
      state: 'streaming',
      noHit: false,
      m0: false
    }
    buffered.delete(id)
    messages.value.push(draft)
    return draft
  }

  async function ask(question: string): Promise<void> {
    const q = question.trim()
    if (!q || pending.value) return

    messages.value.push({
      id: `local-${Date.now()}`,
      role: 'user',
      text: q,
      citations: [],
      state: 'done',
      noHit: false,
      m0: false
    })
    pending.value = true

    try {
      const id = await api.ask(q, [], 0)
      streamingId.value = id
      ensure(id)
    } catch (e) {
      pending.value = false
      messages.value.push({
        id: `err-${Date.now()}`,
        role: 'assistant',
        text: '',
        citations: [],
        state: 'error',
        noHit: false,
        m0: false,
        error: toAppError(e)
      })
    }
  }

  async function cancel(): Promise<void> {
    if (!streamingId.value) return
    try {
      await api.cancelAsk(streamingId.value)
    } catch {
      // 取消失败不阻塞 UI：done/error 事件会把状态收尾
    }
  }

  function bindEvents(): void {
    on<ChatDelta>(EVENT.chatDelta, (d) => {
      const msg = find(d.message_id)
      if (!msg) {
        buffered.set(d.message_id, (buffered.get(d.message_id) ?? '') + d.text)
        return
      }
      msg.text += d.text
    })

    on<ChatCitations>(EVENT.chatCitations, (payload) => {
      ensure(payload.message_id).citations = payload.citations
    })

    on<ChatDone>(EVENT.chatDone, (d) => {
      const msg = ensure(d.message_id)
      msg.state = 'done'
      msg.noHit = d.no_hit
      msg.m0 = d.m0
      pending.value = false
      streamingId.value = ''
    })

    on<ChatError>(EVENT.chatError, (payload) => {
      const msg = ensure(payload.message_id)
      msg.state = 'error'
      msg.error = payload.error
      pending.value = false
      streamingId.value = ''
    })
  }

  return { messages, pending, streamingId, ask, cancel, bindEvents }
})
