// 设置页状态：加载 / 编辑 / 校验 / 保存 / 测试连接 / 脏标记（工作单 P2-1 §3-§4）。
// Key 输入值只存在于组件 ref，绝不进 Pinia / localStorage / 日志（§8.2-10）。
import { computed, ref } from 'vue'
import { defineStore } from 'pinia'
import { api } from '../api/binding'
import { toAppError } from '../api/errors'
import type { AppError, AudioSettings, LLMSettings, RAGSettings, Settings } from '../types/models'
import { t } from '../locales/zh-CN'

function defaultLLM(): LLMSettings {
  return {
    provider: 'openai_compatible',
    base_url: '',
    model: '',
    temperature: 0.2,
    max_tokens: 2048,
    timeout_seconds: 120
  }
}

function defaultRAG(): RAGSettings {
  return {
    top_k: 8,
    min_score: 0.5,
    chunk_size: 512,
    chunk_overlap: 64,
    max_context_tokens: 6000,
    enable_rerank: false
  }
}

function defaultAudio(): AudioSettings {
  return { model: 'base' }
}

// number 输入框被清空时 v-model.number 会给出空串，统一按 NaN 处理
function num(value: unknown): number {
  if (typeof value === 'number' && Number.isFinite(value)) return value
  if (typeof value === 'string' && value.trim() !== '') {
    const parsed = Number(value)
    if (Number.isFinite(parsed)) return parsed
  }
  return Number.NaN
}

// 字段校验（工作单 P2-1 §3.3）：返回 字段名 → 用户可读错误（locales 键渲染）
function validate(
  llm: LLMSettings,
  rag: RAGSettings,
  audio: AudioSettings
): Record<string, string> {
  const errors: Record<string, string> = {}

  const base = llm.base_url.trim().replace(/\/+$/, '')
  if (!/^https?:\/\//.test(base)) errors.base_url = t.invalidBaseUrl
  if (!llm.model.trim()) errors.model = t.invalidModel

  const temperature = num(llm.temperature)
  if (Number.isNaN(temperature) || temperature < 0 || temperature > 2) {
    errors.temperature = t.invalidRange(0, 2)
  }
  const maxTokens = num(llm.max_tokens)
  if (Number.isNaN(maxTokens) || maxTokens < 1 || maxTokens > 32768) {
    errors.max_tokens = t.invalidRange(1, 32768)
  }
  const timeout = num(llm.timeout_seconds)
  if (Number.isNaN(timeout) || timeout < 1 || timeout > 600) {
    errors.timeout_seconds = t.invalidRange(1, 600)
  }

  const topK = num(rag.top_k)
  if (Number.isNaN(topK) || topK < 1 || topK > 100) {
    errors.top_k = t.invalidRange(1, 100)
  }
  const minScore = num(rag.min_score)
  if (Number.isNaN(minScore) || minScore < 0 || minScore > 1) {
    errors.min_score = t.invalidRange(0, 1)
  }
  const chunkSize = num(rag.chunk_size)
  if (Number.isNaN(chunkSize) || chunkSize < 64 || chunkSize > 4096) {
    errors.chunk_size = t.invalidRange(64, 4096)
  }
  const overlap = num(rag.chunk_overlap)
  if (Number.isNaN(overlap) || overlap < 0 || overlap >= chunkSize) {
    errors.chunk_overlap = t.invalidOverlap
  }
  const contextTokens = num(rag.max_context_tokens)
  if (Number.isNaN(contextTokens) || contextTokens < 256 || contextTokens > 32000) {
    errors.max_context_tokens = t.invalidRange(256, 32000)
  }
  if (!['tiny', 'base', 'small'].includes(audio.model)) {
    errors.audio_model = t.invalidAudioModel
  }
  return errors
}

export const useSettingsStore = defineStore('settings', () => {
  const llm = ref<LLMSettings>(defaultLLM())
  const rag = ref<RAGSettings>(defaultRAG())
  const audio = ref<AudioSettings>(defaultAudio())
  const hasApiKey = ref(false)

  const loading = ref(false)
  const loaded = ref(false)
  const saving = ref(false)
  const saved = ref(false)
  const testing = ref(false)
  const error = ref<AppError | null>(null)
  const testResult = ref<{ ok: boolean; text: string } | null>(null)
  // 已保存形状的快照（JSON），用于脏标记
  const baseline = ref('')

  const formSnapshot = computed(() => JSON.stringify({ llm: llm.value, rag: rag.value, audio: audio.value }))
  const dirty = computed(() => loaded.value && formSnapshot.value !== baseline.value)
  const fieldErrors = computed<Record<string, string>>(() => validate(llm.value, rag.value, audio.value))
  const canSave = computed(() => dirty.value && Object.keys(fieldErrors.value).length === 0)

  let savedTimer: number | undefined

  function apply(next: Settings): void {
    llm.value = { ...next.llm }
    rag.value = { ...next.rag }
    audio.value = { ...(next.audio ?? defaultAudio()) }
    hasApiKey.value = next.has_api_key
    baseline.value = JSON.stringify({ llm: llm.value, rag: rag.value, audio: audio.value })
    loaded.value = true
  }

  // 工作单 §4.3-1：进入设置页时加载；失败展示 code + hint
  async function load(): Promise<void> {
    loading.value = true
    error.value = null
    try {
      apply(await api.getSettings())
    } catch (e) {
      error.value = toAppError(e)
    } finally {
      loading.value = false
    }
  }

  // 工作单 §4.3-3：先 setApiKey（有输入才调）再 saveSettings；任一步失败都停在本页
  async function save(keyInput: string): Promise<boolean> {
    if (Object.keys(fieldErrors.value).length > 0) return false
    saving.value = true
    error.value = null
    try {
      const key = keyInput.trim()
      if (key !== '') {
        await api.setApiKey(llm.value.provider, key)
      }
      const payload: Settings = {
        llm: { ...llm.value, base_url: llm.value.base_url.trim().replace(/\/+$/, '') },
        rag: { ...rag.value },
        audio: { ...audio.value },
        has_api_key: hasApiKey.value
      }
      await api.saveSettings(payload)
      await load() // 刷新 has_api_key 与基线
      saved.value = true
      window.clearTimeout(savedTimer)
      savedTimer = window.setTimeout(() => {
        saved.value = false
      }, 2000)
      return true
    } catch (e) {
      error.value = toAppError(e)
      return false
    } finally {
      saving.value = false
    }
  }

  // 清除已保存 Key（幂等）；组件侧负责 confirm 二次确认
  async function clearKey(): Promise<void> {
    error.value = null
    try {
      await api.setApiKey(llm.value.provider, '')
      hasApiKey.value = false
    } catch (e) {
      error.value = toAppError(e)
    }
  }

  // 工作单 §4.3-5：测试连接使用已保存配置（UI 在 dirty 时禁用按钮并提示）
  async function testConnection(): Promise<void> {
    if (dirty.value || testing.value) return
    testing.value = true
    testResult.value = null
    try {
      const result = await api.testLLM(llm.value.provider)
      testResult.value = result.ok
        ? { ok: true, text: t.testOk(result.latency_ms) }
        : { ok: false, text: result.message ?? '' }
    } catch (e) {
      const appErr = toAppError(e)
      const hint = appErr.hint ? ` · ${appErr.hint}` : ''
      testResult.value = { ok: false, text: `${appErr.code} · ${appErr.message}${hint}` }
    } finally {
      testing.value = false
    }
  }

  // 工作单 §4.1：重置 = 丢弃改动重读 getSettings
  async function reset(): Promise<void> {
    error.value = null
    testResult.value = null
    await load()
  }

  function clearSavedNotice(): void {
    saved.value = false
  }

  return {
    llm,
    rag,
    audio,
    hasApiKey,
    loading,
    loaded,
    saving,
    saved,
    testing,
    error,
    testResult,
    dirty,
    fieldErrors,
    canSave,
    load,
    save,
    clearKey,
    testConnection,
    reset,
    clearSavedNotice
  }
})
