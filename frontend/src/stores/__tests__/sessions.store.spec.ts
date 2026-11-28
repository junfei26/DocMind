// sessions.store 单测（工作单 P2-3 §4.4）。只 mock api/binding 适配层。
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { flushPromises } from '@vue/test-utils'
import { createPinia, setActivePinia } from 'pinia'
import { useSessionsStore } from '../sessions.store'
import type { Session } from '../../types/models'

const apiMock = vi.hoisted(() => ({
  listSessions: vi.fn(),
  createSession: vi.fn(),
  renameSession: vi.fn(),
  deleteSession: vi.fn()
}))
vi.mock('../../api/binding', () => ({ api: apiMock }))

function sessionFixture(id: string): Session {
  return {
    id,
    title: `会话 ${id}`,
    created_at: '2026-11-28T00:00:00.000Z',
    updated_at: '2026-11-28T00:00:00.000Z',
    message_count: 0
  }
}

describe('sessions.store', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    setActivePinia(createPinia())
  })

  it('空列表_自动新建会话并设为当前', async () => {
    apiMock.listSessions.mockResolvedValue([])
    apiMock.createSession.mockResolvedValue(sessionFixture('s-new'))
    const store = useSessionsStore()
    await store.load()
    expect(apiMock.createSession).toHaveBeenCalledTimes(1)
    expect(store.activeId).toBe('s-new')
    expect(store.sessions.map((s) => s.id)).toEqual(['s-new'])
  })

  it('删除当前会话_选中剩余第一条_删光则新建', async () => {
    apiMock.listSessions
      .mockResolvedValueOnce([sessionFixture('A'), sessionFixture('B')])
      .mockResolvedValueOnce([sessionFixture('B')])
      .mockResolvedValueOnce([])
    apiMock.createSession.mockResolvedValue(sessionFixture('s-new'))
    const store = useSessionsStore()
    await store.load()
    expect(store.activeId).toBe('A')

    await store.remove('A')
    expect(apiMock.deleteSession).toHaveBeenCalledWith('A')
    expect(store.activeId).toBe('B')

    await store.remove('B')
    expect(apiMock.createSession).toHaveBeenCalledTimes(1)
    expect(store.activeId).toBe('s-new')
  })

  it('重命名_调用 renameSession 并刷新列表', async () => {
    apiMock.listSessions
      .mockResolvedValueOnce([sessionFixture('A')])
      .mockResolvedValueOnce([{ ...sessionFixture('A'), title: '新标题' }])
    const store = useSessionsStore()
    await store.load()

    await store.rename('A', '新标题')
    expect(apiMock.renameSession).toHaveBeenCalledTimes(1)
    expect(apiMock.renameSession).toHaveBeenCalledWith('A', '新标题')
    expect(store.sessions[0]?.title).toBe('新标题')
    expect(apiMock.listSessions).toHaveBeenCalledTimes(2)
  })

  it('listSessions 失败_error 有值且不向外抛出', async () => {
    apiMock.listSessions.mockRejectedValue(new Error('E_INTERNAL: boom'))
    const store = useSessionsStore()
    await expect(store.load()).resolves.toBeUndefined() // 内部捕获，不抛
    expect(store.error).not.toBeNull()
    expect(store.error?.code).toBe('E_INTERNAL')
    await flushPromises()
  })
})
