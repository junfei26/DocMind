import { ref, watch } from 'vue'
import { defineStore } from 'pinia'
import { api } from '../api/binding'
import { EVENT, on } from '../api/events'
import { toAppError } from '../api/errors'
import { useSessionsStore } from './sessions.store'
import type {
  AppError,
  ChatCitations,
  ChatDelta,
  ChatDone,
  ChatError,
  Citation
} from '../types/models'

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
  const sessions = useSessionsStore()
  const messages = ref<ChatMessage[]>([])
  const pending = ref(false)
  const streamingId = ref('')
  const error = ref<AppError | null>(null)
  // 事件可能先于 message_id 返回到达：按 id 缓冲，等 ensure(id) 时回填。
  // 切换会话会清空缓冲，旧流事件因此不会在当前会话里生成幽灵消息（工作单 §4.2）。
  const bufferedText = new Map<string, string>()
  const bufferedCitations = new Map<string, Citation[]>()
  const bufferedDone = new Map<string, ChatDone>()
  const bufferedError = new Map<string, AppError>()

  function find(id: string): ChatMessage | undefined {
    return messages.value.find((m) => m.id === id)
  }

  function ensure(id: string): ChatMessage {
    const existing = find(id)
    if (existing) return existing
    const done = bufferedDone.get(id)
    const failure = bufferedError.get(id)
    const draft: ChatMessage = {
      id,
      role: 'assistant',
      text: bufferedText.get(id) ?? '',
      citations: bufferedCitations.get(id) ?? [],
      state: failure ? 'error' : done ? 'done' : 'streaming',
      noHit: done?.no_hit ?? false,
      m0: done?.m0 ?? false,
      error: failure
    }
    bufferedText.delete(id)
    bufferedCitations.delete(id)
    bufferedDone.delete(id)
    bufferedError.delete(id)
    messages.value.push(draft)
    return draft
  }

  function clearBuffers(): void {
    bufferedText.clear()
    bufferedCitations.clear()
    bufferedDone.clear()
    bufferedError.clear()
  }

  // 加载历史消息（P2-1b）：服务端为准映射为本地草稿
  async function loadMessages(sessionId: string): Promise<void> {
    try {
      const history = await api.listMessages(sessionId, 200)
      error.value = null
      messages.value = history.map((m) => ({
        id: m.id,
        role: m.role,
        text: m.content,
        citations: m.citations ?? [],
        state: (m.finish_reason === 'error' ? 'error' : 'done') as 'done' | 'error',
        noHit: m.no_hit,
        m0: false
      }))
    } catch (e) {
      messages.value = []
      error.value = toAppError(e)
    }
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
      const id = await api.ask(q, [], 0, sessions.activeId ?? '')
      streamingId.value = id
      ensure(id)
      void sessions.refresh() // 消息数/标题徽标更新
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

  // 工作单 §4.2：切换会话先取消流式回答，再加载该会话历史；清空事件缓冲后，
  // 旧流的 delta/citations/done/error 都只会进缓冲，不会在当前会话里生成幽灵消息
  watch(
    () => sessions.activeId,
    async (id, prev) => {
      if (id && id !== prev) {
        await cancel()
        clearBuffers()
        streamingId.value = ''
        pending.value = false
        await loadMessages(id)
      }
    }
  )

  function bindEvents(): void {
    on<ChatDelta>(EVENT.chatDelta, (d) => {
      const msg = find(d.message_id)
      if (!msg) {
        bufferedText.set(d.message_id, (bufferedText.get(d.message_id) ?? '') + d.text)
        return
      }
      msg.text += d.text
    })

    on<ChatCitations>(EVENT.chatCitations, (payload) => {
      const msg = find(payload.message_id)
      if (!msg) {
        bufferedCitations.set(payload.message_id, payload.citations)
        return
      }
      msg.citations = payload.citations
    })

    on<ChatDone>(EVENT.chatDone, (d) => {
      const msg = find(d.message_id)
      if (msg) {
        msg.state = 'done'
        msg.noHit = d.no_hit
        msg.m0 = d.m0
      } else {
        bufferedDone.set(d.message_id, d)
      }
      if (streamingId.value === d.message_id) {
        pending.value = false
        streamingId.value = ''
      }
    })

    on<ChatError>(EVENT.chatError, (payload) => {
      const msg = find(payload.message_id)
      if (msg) {
        msg.state = 'error'
        msg.error = payload.error
      } else {
        bufferedError.set(payload.message_id, payload.error)
      }
      if (streamingId.value === payload.message_id) {
        pending.value = false
        streamingId.value = ''
      }
    })
  }

  return { messages, pending, streamingId, error, ask, cancel, loadMessages, bindEvents }
})
