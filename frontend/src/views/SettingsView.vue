<script setup lang="ts">
import { computed, onMounted, onUnmounted, ref, watch } from 'vue'
import { api } from '../api/binding'
import { toAppError } from '../api/errors'
import { t } from '../locales/zh-CN'
import { useAppStore } from '../stores/app.store'
import { useSettingsStore } from '../stores/settings.store'
import type { AudioModelStatus } from '../types/models'

const app = useAppStore()
const settings = useSettingsStore()

// Key 输入值只存在于此 ref（§8.2-10）：不进 Pinia / localStorage / 日志
const keyInput = ref('')
// E_LLM_UNAUTHORIZED 时高亮 Key 输入框（工作单 §4.3-8）
const keyHighlight = ref(false)
// S-10：provider=ollama 本地模型无需 Key，Key 行整体替换为"无需"徽标
const usesApiKey = computed(() => settings.llm.provider !== 'ollama')

// S-11：音频模型状态与下载轮询
const audioStatus = ref<AudioModelStatus | null>(null)
const audioStatusError = ref('')
const audioDownloading = ref(false)
let audioTimer: number | undefined

const audioStatusText = computed(() => {
  switch (audioStatus.value?.state) {
    case 'ready':
      return t.audioReady
    case 'downloaded':
      return t.audioDownloaded
    case 'downloading':
      return t.audioDownloading
    case 'error':
      return t.audioError
    default:
      return t.audioNotDownloaded
  }
})

const audioBadgeClass = computed(() => {
  switch (audioStatus.value?.state) {
    case 'ready':
    case 'downloaded':
      return 'dm-badge--ok'
    case 'downloading':
    case 'error':
      return 'dm-badge--warn'
    default:
      return 'dm-badge--muted'
  }
})

function formatBytes(n: number): string {
  if (!n) return '0 B'
  const units = ['B', 'KB', 'MB', 'GB']
  let value = n
  let idx = 0
  while (value >= 1024 && idx < units.length - 1) {
    value /= 1024
    idx += 1
  }
  return `${idx === 0 ? value : value.toFixed(1)} ${units[idx]}`
}

const audioProgressText = computed(() => {
  const status = audioStatus.value
  if (!status) return ''
  return t.audioDownloadProgress(formatBytes(status.done), formatBytes(status.total))
})

async function refreshAudioStatus(): Promise<void> {
  try {
    audioStatus.value = await api.getAudioModelStatus(settings.audio.model)
    audioStatusError.value = ''
  } catch (e) {
    audioStatusError.value = toAppError(e).message
  }
}

function stopAudioPoll(): void {
  if (audioTimer !== undefined) {
    window.clearInterval(audioTimer)
    audioTimer = undefined
  }
}

function scheduleAudioPoll(): void {
  stopAudioPoll()
  audioTimer = window.setInterval(async () => {
    try {
      const next = await api.getAudioModelStatus(settings.audio.model)
      audioStatus.value = next
      if (next.state !== 'downloading') {
        stopAudioPoll()
        audioDownloading.value = false
      }
    } catch (e) {
      stopAudioPoll()
      audioDownloading.value = false
      audioStatusError.value = toAppError(e).message
    }
  }, 800)
}

async function downloadAudioModel(): Promise<void> {
  if (audioDownloading.value) return
  audioDownloading.value = true
  audioStatusError.value = ''
  try {
    audioStatus.value = await api.downloadAudioModel(settings.audio.model)
    scheduleAudioPoll()
  } catch (e) {
    audioDownloading.value = false
    audioStatusError.value = toAppError(e).message
  }
}

onMounted(() => {
  void settings.load()
  void refreshAudioStatus()
})

onUnmounted(stopAudioPoll)

// 工作单 §4.3-1：进入设置页时 getSettings()（v-show 常驻，进入时重读）
watch(
  () => app.view,
  (view) => {
    if (view === 'settings') {
      void settings.load()
      void refreshAudioStatus()
    }
  }
)

// 切换档位时刷新该档位的下载状态
watch(
  () => settings.audio.model,
  () => {
    stopAudioPoll()
    audioDownloading.value = false
    void refreshAudioStatus()
  }
)

// 工作单 §4.3-8：任何 E_LLM_UNAUTHORIZED 都显示 hint 并高亮 Key 输入框
watch(
  () => settings.error,
  (err) => {
    if (err?.code === 'E_LLM_UNAUTHORIZED') keyHighlight.value = true
  }
)

// 用户开始重新输入 Key 后取消高亮
watch(keyInput, () => {
  if (keyHighlight.value && keyInput.value.length > 0) keyHighlight.value = false
})

async function save(): Promise<void> {
  const keyToSave = usesApiKey.value ? keyInput.value : ''
  const ok = await settings.save(keyToSave)
  if (ok) keyInput.value = ''
}

async function clearKey(): Promise<void> {
  if (!window.confirm(t.clearKeyConfirm)) return
  await settings.clearKey()
  keyInput.value = ''
}

async function reset(): Promise<void> {
  await settings.reset()
  keyInput.value = ''
}

function backToChat(): void {
  app.closeSettings()
}
</script>

<template>
  <section class="dm-settings">
    <header class="dm-settings__header">
      <div class="dm-settings__heading">
        <h1 class="dm-settings__title">{{ t.settings }}</h1>
        <p class="dm-settings__hint">{{ t.settingsHint }}</p>
      </div>
      <button type="button" class="dm-btn dm-btn--ghost" @click="backToChat">
        {{ t.backToChat }}
      </button>
    </header>

    <p v-if="settings.error" class="dm-settings__error">
      {{ settings.error.code }} · {{ settings.error.message }}
      <span v-if="settings.error.hint"> · {{ settings.error.hint }}</span>
    </p>

    <div class="dm-settings__body">
      <section class="dm-card">
        <h2 class="dm-card__title">{{ t.llmSection }}</h2>

        <div class="dm-field">
          <label class="dm-field__label" for="settings-provider">{{ t.provider }}</label>
          <select id="settings-provider" v-model="settings.llm.provider" class="dm-field__input">
            <option value="openai_compatible">openai_compatible</option>
            <option value="ollama">ollama</option>
          </select>
        </div>

        <div class="dm-field">
          <label class="dm-field__label" for="settings-base-url">{{ t.baseUrl }}</label>
          <input
            id="settings-base-url"
            v-model="settings.llm.base_url"
            type="text"
            class="dm-field__input"
            :placeholder="t.baseUrlPlaceholder"
            spellcheck="false"
          />
          <p v-if="settings.fieldErrors.base_url" class="dm-field__error">
            {{ settings.fieldErrors.base_url }}
          </p>
        </div>

        <div class="dm-field">
          <label class="dm-field__label" for="settings-model">{{ t.model }}</label>
          <input
            id="settings-model"
            v-model="settings.llm.model"
            type="text"
            class="dm-field__input"
            spellcheck="false"
          />
          <p v-if="settings.fieldErrors.model" class="dm-field__error">
            {{ settings.fieldErrors.model }}
          </p>
        </div>

        <div v-if="usesApiKey" class="dm-field">
          <label class="dm-field__label" for="settings-key">{{ t.apiKey }}</label>
          <div class="dm-keyrow">
            <input
              id="settings-key"
              v-model="keyInput"
              type="password"
              class="dm-field__input"
              :class="{ 'dm-field__input--error': keyHighlight }"
              :placeholder="settings.hasApiKey ? t.apiKeyKeepPlaceholder : t.apiKeyPlaceholder"
              autocomplete="off"
            />
            <span
              class="dm-badge"
              :class="settings.hasApiKey ? 'dm-badge--ok' : 'dm-badge--warn'"
            >
              {{ settings.hasApiKey ? t.apiKeyConfigured : t.apiKeyMissing }}
            </span>
            <button
              v-if="settings.hasApiKey"
              type="button"
              class="dm-btn dm-btn--ghost"
              @click="clearKey"
            >
              {{ t.clearKey }}
            </button>
          </div>
          <p class="dm-field__note">{{ t.settingsHint }}</p>
        </div>
        <div v-else class="dm-field">
          <span class="dm-field__label">{{ t.apiKey }}</span>
          <span class="dm-badge dm-badge--muted">{{ t.apiKeyNotNeeded }}</span>
        </div>

        <div class="dm-fieldrow">
          <div class="dm-field">
            <label class="dm-field__label" for="settings-temperature">{{ t.temperature }}</label>
            <input
              id="settings-temperature"
              v-model.number="settings.llm.temperature"
              type="number"
              step="0.1"
              min="0"
              max="2"
              class="dm-field__input"
            />
            <p v-if="settings.fieldErrors.temperature" class="dm-field__error">
              {{ settings.fieldErrors.temperature }}
            </p>
          </div>
          <div class="dm-field">
            <label class="dm-field__label" for="settings-max-tokens">{{ t.maxTokens }}</label>
            <input
              id="settings-max-tokens"
              v-model.number="settings.llm.max_tokens"
              type="number"
              step="1"
              min="1"
              max="32768"
              class="dm-field__input"
            />
            <p v-if="settings.fieldErrors.max_tokens" class="dm-field__error">
              {{ settings.fieldErrors.max_tokens }}
            </p>
          </div>
          <div class="dm-field">
            <label class="dm-field__label" for="settings-timeout">{{ t.timeoutSeconds }}</label>
            <input
              id="settings-timeout"
              v-model.number="settings.llm.timeout_seconds"
              type="number"
              step="1"
              min="1"
              max="600"
              class="dm-field__input"
            />
            <p v-if="settings.fieldErrors.timeout_seconds" class="dm-field__error">
              {{ settings.fieldErrors.timeout_seconds }}
            </p>
          </div>
        </div>

        <div class="dm-testrow">
          <button
            type="button"
            class="dm-btn dm-btn--ghost"
            :disabled="settings.dirty || settings.testing"
            @click="settings.testConnection"
          >
            {{ settings.testing ? t.testing : t.testConnection }}
          </button>
          <span v-if="settings.dirty" class="dm-testrow__hint">{{ t.unsaved }}</span>
          <span
            v-else-if="settings.testResult"
            class="dm-testresult"
            :class="settings.testResult.ok ? 'dm-testresult--ok' : 'dm-testresult--fail'"
          >
            {{ settings.testResult.text }}
          </span>
        </div>
      </section>

      <section class="dm-card">
        <h2 class="dm-card__title">{{ t.ragSection }}</h2>

        <div class="dm-fieldrow">
          <div class="dm-field">
            <label class="dm-field__label" for="settings-top-k">{{ t.topK }}</label>
            <input
              id="settings-top-k"
              v-model.number="settings.rag.top_k"
              type="number"
              step="1"
              min="1"
              max="100"
              class="dm-field__input"
            />
            <p v-if="settings.fieldErrors.top_k" class="dm-field__error">
              {{ settings.fieldErrors.top_k }}
            </p>
          </div>
          <div class="dm-field">
            <label class="dm-field__label" for="settings-min-score">{{ t.minScore }}</label>
            <input
              id="settings-min-score"
              v-model.number="settings.rag.min_score"
              type="number"
              step="0.05"
              min="0"
              max="1"
              class="dm-field__input"
            />
            <p v-if="settings.fieldErrors.min_score" class="dm-field__error">
              {{ settings.fieldErrors.min_score }}
            </p>
          </div>
        </div>

        <div class="dm-fieldrow">
          <div class="dm-field">
            <label class="dm-field__label" for="settings-chunk-size">{{ t.chunkSize }}</label>
            <input
              id="settings-chunk-size"
              v-model.number="settings.rag.chunk_size"
              type="number"
              step="1"
              min="64"
              max="4096"
              class="dm-field__input"
            />
            <p v-if="settings.fieldErrors.chunk_size" class="dm-field__error">
              {{ settings.fieldErrors.chunk_size }}
            </p>
          </div>
          <div class="dm-field">
            <label class="dm-field__label" for="settings-chunk-overlap">
              {{ t.chunkOverlap }}
            </label>
            <input
              id="settings-chunk-overlap"
              v-model.number="settings.rag.chunk_overlap"
              type="number"
              step="1"
              min="0"
              class="dm-field__input"
            />
            <p v-if="settings.fieldErrors.chunk_overlap" class="dm-field__error">
              {{ settings.fieldErrors.chunk_overlap }}
            </p>
          </div>
          <div class="dm-field">
            <label class="dm-field__label" for="settings-context-tokens">
              {{ t.maxContextTokens }}
            </label>
            <input
              id="settings-context-tokens"
              v-model.number="settings.rag.max_context_tokens"
              type="number"
              step="1"
              min="256"
              max="32000"
              class="dm-field__input"
            />
            <p v-if="settings.fieldErrors.max_context_tokens" class="dm-field__error">
              {{ settings.fieldErrors.max_context_tokens }}
            </p>
          </div>
        </div>

        <div class="dm-field">
          <span class="dm-field__label">{{ t.ragSection }} · rerank</span>
          <span class="dm-badge dm-badge--muted">{{ t.rerankUnsupported }}</span>
        </div>
      </section>

      <section class="dm-card">
        <h2 class="dm-card__title">{{ t.audioSection }}</h2>

        <div class="dm-field">
          <label class="dm-field__label" for="settings-audio-model">{{ t.audioModel }}</label>
          <select id="settings-audio-model" v-model="settings.audio.model" class="dm-field__input">
            <option value="tiny">{{ t.audioTiny }}</option>
            <option value="base">{{ t.audioBase }}</option>
            <option value="small">{{ t.audioSmall }}</option>
          </select>
          <p class="dm-field__note">{{ t.audioModelHint }}</p>
        </div>

        <div class="dm-field">
          <span class="dm-field__label">{{ t.audioModelStatus }}</span>
          <div class="dm-keyrow">
            <span class="dm-badge" :class="audioBadgeClass">{{ audioStatusText }}</span>
            <button
              v-if="audioStatus?.state === 'not_downloaded' || audioStatus?.state === 'error'"
              type="button"
              class="dm-btn dm-btn--ghost"
              :disabled="audioDownloading"
              @click="downloadAudioModel"
            >
              {{ audioDownloading ? t.audioDownloading : t.downloadAudioModel }}
            </button>
          </div>
          <p v-if="audioStatus?.state === 'downloading'" class="dm-field__note">
            {{ audioProgressText }}
          </p>
          <p v-if="audioStatusError" class="dm-field__error">{{ audioStatusError }}</p>
        </div>
      </section>
    </div>

    <footer class="dm-settings__actions">
      <span v-if="settings.saved" class="dm-settings__saved">{{ t.saved }}</span>
      <span v-else-if="settings.dirty" class="dm-settings__unsaved">{{ t.unsaved }}</span>
      <span class="dm-settings__spacer" />
      <button
        type="button"
        class="dm-btn dm-btn--ghost"
        :disabled="!settings.dirty || settings.saving"
        @click="reset"
      >
        {{ t.reset }}
      </button>
      <button
        type="button"
        class="dm-btn dm-btn--primary"
        :disabled="!settings.canSave || settings.saving"
        @click="save"
      >
        {{ settings.saving ? t.saving : t.save }}
      </button>
    </footer>
  </section>
</template>
