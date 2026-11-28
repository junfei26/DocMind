// 会话列表状态与操作（P2-1b 工作单 §4）。
// 切换会话的副作用（取消流式、加载消息）由 chat.store 监听 activeId 完成，
// 本 store 不反向依赖 chat.store，避免循环。
import { ref } from 'vue'
import { defineStore } from 'pinia'
import { api } from '../api/binding'
import { toAppError } from '../api/errors'
import type { AppError, Session } from '../types/models'

export const useSessionsStore = defineStore('sessions', () => {
  const sessions = ref<Session[]>([])
  const activeId = ref<string | null>(null)
  const error = ref<AppError | null>(null)
  const loading = ref(false)

  // 加载列表；空列表自动新建一个空会话（工作单 §1）
  async function load(): Promise<void> {
    loading.value = true
    error.value = null
    try {
      sessions.value = await api.listSessions(100)
      if (sessions.value.length === 0) {
        await create()
      }
      if (!activeId.value) {
        activeId.value = sessions.value[0]?.id ?? null
      }
    } catch (e) {
      error.value = toAppError(e)
    } finally {
      loading.value = false
    }
  }

  async function refresh(): Promise<void> {
    try {
      sessions.value = await api.listSessions(100)
      if (!sessions.value.some((s) => s.id === activeId.value)) {
        activeId.value = sessions.value[0]?.id ?? null
      }
      if (sessions.value.length === 0) {
        await create()
      }
    } catch (e) {
      error.value = toAppError(e)
    }
  }

  async function create(): Promise<string> {
    error.value = null
    try {
      const sess = await api.createSession()
      sessions.value = [sess, ...sessions.value]
      activeId.value = sess.id
      return sess.id
    } catch (e) {
      error.value = toAppError(e)
      throw e
    }
  }

  function setActive(id: string): void {
    activeId.value = id
  }

  async function rename(id: string, title: string): Promise<void> {
    error.value = null
    try {
      await api.renameSession(id, title)
      await refresh()
    } catch (e) {
      error.value = toAppError(e)
    }
  }

  // 删除当前会话后：选列表第一条，空则新建（工作单 §1）
  async function remove(id: string): Promise<void> {
    error.value = null
    try {
      await api.deleteSession(id)
      await refresh()
    } catch (e) {
      error.value = toAppError(e)
    }
  }

  function clearError(): void {
    error.value = null
  }

  return {
    sessions,
    activeId,
    error,
    loading,
    load,
    refresh,
    create,
    setActive,
    rename,
    remove,
    clearError
  }
})
