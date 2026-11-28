import { computed, ref } from 'vue'
import { defineStore } from 'pinia'
import { api } from '../api/binding'
import { EVENT, off, on } from '../api/events'
import { toAppError } from '../api/errors'
import type {
  AppError,
  AppInfo,
  JobDone,
  JobProgress,
  Root,
  SidecarStatus
} from '../types/models'

export const useAppStore = defineStore('app', () => {
  const info = ref<AppInfo | null>(null)
  const status = ref<SidecarStatus>({ state: 'starting', port: 0, version: '' })
  const roots = ref<Root[]>([])
  const indexing = ref(false)
  const activeJobId = ref<string | null>(null)
  const progress = ref<JobProgress | null>(null)
  const summary = ref<JobDone | null>(null)
  const error = ref<AppError | null>(null)
  const busy = ref(false)
  // 主视图切换：'chat' 保留输入内容（App.vue 用 v-show，工作单 §4.3-7）
  const view = ref<'chat' | 'settings'>('chat')

  const ready = computed(() => status.value.state === 'ready')
  const progressPercent = computed(() => {
    const p = progress.value
    if (!p || p.total <= 0) return 0
    return Math.min(100, Math.round((p.done / p.total) * 100))
  })

  async function bootstrap(): Promise<void> {
    try {
      info.value = await api.getAppInfo()
      status.value = info.value.sidecar
      await refreshRoots()
    } catch (e) {
      error.value = toAppError(e)
    }
  }

  async function refreshRoots(): Promise<void> {
    try {
      roots.value = await api.listRoots()
    } catch (e) {
      error.value = toAppError(e)
    }
  }

  async function addFolder(): Promise<void> {
    if (busy.value) return
    busy.value = true
    try {
      const path = await api.pickFolder()
      if (path) roots.value = await api.addRoots([path])
    } catch (e) {
      error.value = toAppError(e)
    } finally {
      busy.value = false
    }
  }

  async function addFiles(): Promise<void> {
    if (busy.value) return
    busy.value = true
    try {
      const paths = await api.pickFiles()
      if (paths.length > 0) roots.value = await api.addRoots(paths)
    } catch (e) {
      error.value = toAppError(e)
    } finally {
      busy.value = false
    }
  }

  async function removeRoot(id: string): Promise<void> {
    try {
      await api.removeRoot(id)
      await refreshRoots()
    } catch (e) {
      error.value = toAppError(e)
    }
  }

  async function startIndex(): Promise<void> {
    if (!ready.value || indexing.value) return
    indexing.value = true
    activeJobId.value = null
    summary.value = null
    progress.value = null
    try {
      activeJobId.value = await api.startIndex([])
    } catch (e) {
      indexing.value = false
      error.value = toAppError(e)
    }
  }

  async function cancelIndex(): Promise<void> {
    const jobId = activeJobId.value
    if (!jobId || !indexing.value) return
    try {
      await api.cancelJob(jobId)
    } catch (e) {
      error.value = toAppError(e)
    }
  }

  async function restartEngine(): Promise<void> {
    try {
      await api.restartSidecar()
    } catch (e) {
      error.value = toAppError(e)
    }
  }

  function bindEvents(): void {
    on<SidecarStatus>(EVENT.sidecarStatus, (next) => {
      const prev = status.value.state
      status.value = next
      if (next.state === 'ready' && prev !== 'ready') void refreshRoots()
    })

    on<JobProgress>(EVENT.jobProgress, (p) => {
      progress.value = p
    })

    on<JobDone>(EVENT.jobDone, (d) => {
      indexing.value = false
      activeJobId.value = null
      progress.value = null
      summary.value = d
      void refreshRoots()
    })

    on<{ job_id: string; error: AppError }>(EVENT.jobError, (payload) => {
      indexing.value = false
      activeJobId.value = null
      progress.value = null
      error.value = payload.error ?? toAppError(payload)
    })
  }

  function unbindEvents(): void {
    off([
      EVENT.sidecarStatus,
      EVENT.jobProgress,
      EVENT.jobDone,
      EVENT.jobError,
      EVENT.chatDelta,
      EVENT.chatCitations,
      EVENT.chatDone,
      EVENT.chatError
    ])
  }

  function clearError(): void {
    error.value = null
  }

  function openSettings(): void {
    view.value = 'settings'
  }

  function closeSettings(): void {
    view.value = 'chat'
  }

  return {
    view,
    openSettings,
    closeSettings,
    info,
    status,
    roots,
    indexing,
    progress,
    progressPercent,
    summary,
    error,
    busy,
    ready,
    bootstrap,
    refreshRoots,
    addFolder,
    addFiles,
    removeRoot,
    startIndex,
    cancelIndex,
    restartEngine,
    bindEvents,
    unbindEvents,
    clearError
  }
})
