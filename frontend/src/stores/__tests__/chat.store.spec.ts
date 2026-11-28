// chat.store 单测（工作单 P2-3 §4.3）。只 mock api/binding 与 api/events 两个模块。
// events 用 handler 表模拟 on()，测试里按事件名手动派发。
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { flushPromises } from '@vue/test-utils'
import { createPinia, setActivePinia } from 'pinia'
import { useChatStore } from '../chat.store'
import { useSessionsStore } from '../sessions.store'
import { EVENT } from '../../api/events'
import type { Message, Session } from '../../types/models'

const apiMock = vi.hoisted(() => ({
  ask: vi.fn(),
  cancelAsk: vi.fn(),
  listMessages: vi.fn(),
  listSessions: vi.fn(),
  createSession: vi.fn(),
  renameSession: vi.fn(),
  deleteSession: vi.fn()
}))
vi.mock('../../api/binding', () => ({ api: apiMock }))

const eventsMock = vi.hoisted(() => {
  const handlers = new Map<string, Array<(payload: unknown) => void>>()
  return {
    on: vi.fn((name: string, handler: (payload: unknown) => void) => {
      const list = handlers.get(name) ?? []
      list.push(handler)
      handlers.set(name, list)
    }),
    off: vi.fn(),
    // 按事件名手动派发（模拟 Wails EventsOn 回调）
    emit(name: string, payload: unknown): void {
      for (const handler of handlers.get(name) ?? []) handler(payload)
    },
    clear(): void {
      handlers.clear()
    }
  }
})
vi.mock('../../api/events', () => ({
  EVENT: {
    sidecarStatus: 'sidecar:status',
    jobProgress: 'job:progress',
    jobDone: 'job:done',
    jobError: 'job:error',
    chatDelta: 'chat:delta',
    chatCitations: 'chat:citations',
    chatDone: 'chat:done',
    chatError: 'chat:error',
    modelProgress: 'model:progress'
  },
  on: eventsMock.on,
  off: eventsMock.off
}))

function msgFixture(id: string, overrides: Partial<Message> = {}): Message {
  return {
    id,
    session_id: 'A',
    role: 'assistant',
    content: '回答',
    citations: [],
    no_hit: false,
    finish_reason: 'stop',
    created_at: '2026-11-28T00:00:00.000Z',
    ...overrides
  }
}

function sessionFixture(id: string): Session {
  return {
    id,
    title: `会话 ${id}`,
    created_at: '2026-11-28T00:00:00.000Z',
    updated_at: '2026-11-28T00:00:00.000Z',
    message_count: 0
  }
}

describe('chat.store', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    eventsMock.clear()
    setActivePinia(createPinia())
  })

  it('加载历史_user_assistant 映射_cancelled 视为 done_citations 空归一', async () => {
    apiMock.listMessages.mockResolvedValue([
      msgFixture('u1', { role: 'user', content: '问题' }),
      msgFixture('a1', { finish_reason: 'cancelled', citations: undefined as unknown as Message['citations'] })
    ])
    const chat = useChatStore()
    await chat.loadMessages('A')

    expect(apiMock.listMessages).toHaveBeenCalledWith('A', 200)
    expect(chat.messages).toHaveLength(2)
    expect(chat.messages[0]).toMatchObject({ id: 'u1', role: 'user', state: 'done' })
    expect(chat.messages[1]).toMatchObject({ id: 'a1', role: 'assistant', state: 'done' })
    expect(chat.messages[1]!.citations).toEqual([])
  })

  it('回归_切换会话不产生幽灵消息', async () => {
    apiMock.listMessages.mockResolvedValue([])
    const sessions = useSessionsStore()
    sessions.sessions = [sessionFixture('A'), sessionFixture('B')]
    sessions.activeId = 'A'
    const chat = useChatStore()
    chat.bindEvents()
    await flushPromises() // A 的 watch 完成后开始提问

    apiMock.ask.mockResolvedValue('m1')
    await chat.ask('问题') // user + streaming 草稿 m1
    expect(chat.messages).toHaveLength(2)
    eventsMock.emit(EVENT.chatDelta, { message_id: 'm1', seq: 0, text: '部分回答' })

    // 切到 B：watch 应取消流式、清缓冲并加载 B 的历史
    apiMock.listMessages.mockResolvedValue([msgFixture('b1', { session_id: 'B' })])
    sessions.activeId = 'B'
    await flushPromises()

    // 派发 A 旧流的滞留事件：不得在 B 的视图里生成幽灵消息
    eventsMock.emit(EVENT.chatDelta, { message_id: 'm1', seq: 1, text: '更多' })
    eventsMock.emit(EVENT.chatDone, { message_id: 'm1', finish_reason: 'stop', no_hit: false, m0: false })
    await flushPromises()

    expect(chat.messages).toHaveLength(1)
    expect(chat.messages[0]!.id).toBe('b1')
    expect(chat.pending).toBe(false)
  })

  it('事件缓冲_delta 先于 ask 返回到达_文本回填不丢', async () => {
    apiMock.listMessages.mockResolvedValue([])
    const sessions = useSessionsStore()
    sessions.activeId = 'A'
    const chat = useChatStore()
    chat.bindEvents()
    await flushPromises()

    let resolveAsk!: (value: string) => void
    apiMock.ask.mockImplementation(
      () => new Promise<string>((resolve) => { resolveAsk = resolve })
    )
    const askPromise = chat.ask('问题')
    await flushPromises() // user 消息已入列，api.ask 挂起

    // delta 在 message_id 返回前到达 → 进缓冲
    eventsMock.emit(EVENT.chatDelta, { message_id: 'mX', seq: 0, text: '缓冲文本' })
    expect(chat.messages).toHaveLength(1) // 不产生未知消息

    resolveAsk('mX')
    await askPromise
    await flushPromises()

    expect(chat.messages).toHaveLength(2)
    expect(chat.messages[1]!.text).toBe('缓冲文本')
    expect(chat.messages[1]!.state).toBe('streaming')
  })

  it('提问带当前会话_id_pending 先真后由 done 复位', async () => {
    apiMock.listMessages.mockResolvedValue([])
    const sessions = useSessionsStore()
    sessions.activeId = 'sess-9'
    const chat = useChatStore()
    chat.bindEvents()
    await flushPromises()

    apiMock.ask.mockResolvedValue('m9')
    await chat.ask('  问题  ')
    expect(apiMock.ask).toHaveBeenCalledWith('问题', [], 0, 'sess-9')
    expect(chat.pending).toBe(true)

    eventsMock.emit(EVENT.chatDone, { message_id: 'm9', finish_reason: 'stop', no_hit: false, m0: false })
    await flushPromises()
    expect(chat.pending).toBe(false)
    expect(chat.messages).toHaveLength(2)
    expect(chat.messages[1]!.state).toBe('done')
  })
})
