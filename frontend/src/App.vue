<script setup lang="ts">
import { computed, onMounted, onUnmounted, ref } from 'vue'
import RootList from './components/RootList.vue'
import StatusPill from './components/StatusPill.vue'
import ChatView from './views/ChatView.vue'
import SettingsView from './views/SettingsView.vue'
import { t } from './locales/zh-CN'
import { useAppStore } from './stores/app.store'
import { useChatStore } from './stores/chat.store'
import { useSessionsStore } from './stores/sessions.store'

const app = useAppStore()
const chat = useChatStore()
const sessions = useSessionsStore()

// 内联重命名（Enter 提交、Esc 取消，工作单 §4.3）
const renamingId = ref('')
const renameDraft = ref('')

function startRename(id: string, title: string): void {
  renamingId.value = id
  renameDraft.value = title
}

async function commitRename(id: string): Promise<void> {
  const title = renameDraft.value.trim()
  renamingId.value = ''
  if (title) await sessions.rename(id, title)
}

function cancelRename(): void {
  renamingId.value = ''
}

async function removeSession(id: string): Promise<void> {
  if (!window.confirm(t.deleteSessionConfirm)) return
  await sessions.remove(id)
}

const stageLabel = computed(() => {
  switch (app.progress?.stage) {
    case 'scan':
      return t.stageScan
    case 'parse':
      return t.stageParse
    case 'chunk':
      return t.stageChunk
    case 'embed':
      return t.stageEmbed
    case 'persist':
      return t.stagePersist
    default:
      return t.stageDone
  }
})

onMounted(async () => {
  app.bindEvents()
  chat.bindEvents()
  await app.bootstrap()
  await sessions.load()
})

onUnmounted(() => {
  app.unbindEvents()
})
</script>

<template>
  <div class="dm-app">
    <aside class="dm-sidebar">
      <div class="dm-brand">
        <span class="dm-brand__mark">DM</span>
        <div class="dm-brand__text">
          <p class="dm-brand__name">{{ t.appTitle }}</p>
          <p class="dm-brand__sub">{{ t.sources }}</p>
        </div>
      </div>

      <div class="dm-sidebar__section dm-sessions">
        <div class="dm-sessions__head">
          <span class="dm-sessions__title">{{ t.sessions }}</span>
          <button
            type="button"
            class="dm-btn dm-btn--ghost dm-sessions__new"
            @click="sessions.create"
          >
            ＋ {{ t.newChat }}
          </button>
        </div>
        <ul class="dm-sessions__list">
          <li
            v-for="s in sessions.sessions"
            :key="s.id"
            class="dm-sessions__item"
            :class="{ 'dm-sessions__item--active': s.id === sessions.activeId }"
            @click="sessions.setActive(s.id)"
          >
            <template v-if="renamingId === s.id">
              <input
                v-model="renameDraft"
                class="dm-sessions__rename"
                type="text"
                @keydown.enter="commitRename(s.id)"
                @keydown.esc="cancelRename"
                @click.stop
              />
            </template>
            <template v-else>
              <span class="dm-sessions__item-title" :title="s.title || t.untitledSession">
                {{ s.title || t.untitledSession }}
              </span>
              <span class="dm-sessions__item-count">{{ t.messageCount(s.message_count) }}</span>
              <span class="dm-sessions__item-actions" @click.stop>
                <button
                  type="button"
                  class="dm-sessions__action"
                  :aria-label="t.rename"
                  @click="startRename(s.id, s.title)"
                >
                  ✎
                </button>
                <button
                  type="button"
                  class="dm-sessions__action"
                  :aria-label="t.delete"
                  @click="removeSession(s.id)"
                >
                  ×
                </button>
              </span>
            </template>
          </li>
        </ul>
        <p v-if="sessions.error" class="dm-sessions__error">
          {{ sessions.error.code }} · {{ sessions.error.message }}
        </p>
      </div>

      <div class="dm-sidebar__section">
        <RootList :roots="app.roots" @remove="app.removeRoot" />
        <p v-if="app.roots.length === 0" class="dm-sidebar__empty">
          {{ t.noRoots }}
          <span class="dm-sidebar__hint">{{ t.noRootsHint }}</span>
        </p>
      </div>

      <div class="dm-sidebar__actions">
        <button type="button" class="dm-btn dm-btn--ghost" :disabled="app.busy" @click="app.addFolder">
          {{ t.addFolder }}
        </button>
        <button type="button" class="dm-btn dm-btn--ghost" :disabled="app.busy" @click="app.addFiles">
          {{ t.addFiles }}
        </button>
        <button
          type="button"
          class="dm-btn dm-btn--primary"
          :disabled="!app.ready || app.indexing || app.roots.length === 0"
          @click="app.startIndex"
        >
          {{ t.buildIndex }}
        </button>
      </div>

      <div v-if="app.indexing" class="dm-progress">
        <div class="dm-progress__bar">
          <div class="dm-progress__fill" :style="{ width: `${app.progressPercent}%` }" />
        </div>
        <p class="dm-progress__text">
          {{ stageLabel }} · {{ app.progress?.done ?? 0 }}/{{ app.progress?.total ?? 0 }}
        </p>
        <button
          type="button"
          class="dm-btn dm-btn--ghost dm-progress__cancel"
          @click="app.cancelIndex"
        >
          {{ t.cancelIndex }}
        </button>
      </div>

      <p v-else-if="app.summary?.cancelled" class="dm-summary">
        {{ t.indexingCancelled(app.summary.indexed) }}
        <span v-if="app.summary.skipped">{{ t.indexingSkipped(app.summary.skipped) }}</span>
      </p>

      <p v-else-if="app.summary" class="dm-summary">
        {{ t.indexingDone(app.summary.indexed) }}
        <span v-if="app.summary.unchanged">{{ t.indexingUnchanged(app.summary.unchanged) }}</span>
        <span v-if="app.summary.skipped">{{ t.indexingSkipped(app.summary.skipped) }}</span>
      </p>

      <div class="dm-sidebar__tools">
        <button
          type="button"
          class="dm-btn dm-btn--icon"
          :aria-label="t.settings"
          :title="t.settings"
          @click="app.openSettings"
        >
          <svg viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor"
               stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
            <circle cx="12" cy="12" r="3" />
            <path d="M19.4 15a1.65 1.65 0 0 0 .33 1.82l.06.06a2 2 0 1 1-2.83 2.83l-.06-.06a1.65 1.65 0 0 0-1.82-.33 1.65 1.65 0 0 0-1 1.51V21a2 2 0 1 1-4 0v-.09A1.65 1.65 0 0 0 9 19.4a1.65 1.65 0 0 0-1.82.33l-.06.06a2 2 0 1 1-2.83-2.83l.06-.06a1.65 1.65 0 0 0 .33-1.82 1.65 1.65 0 0 0-1.51-1H3a2 2 0 1 1 0-4h.09A1.65 1.65 0 0 0 4.6 9a1.65 1.65 0 0 0-.33-1.82l-.06-.06a2 2 0 1 1 2.83-2.83l.06.06a1.65 1.65 0 0 0 1.82.33H9a1.65 1.65 0 0 0 1-1.51V3a2 2 0 1 1 4 0v.09a1.65 1.65 0 0 0 1 1.51 1.65 1.65 0 0 0 1.82-.33l.06-.06a2 2 0 1 1 2.83 2.83l-.06.06a1.65 1.65 0 0 0-.33 1.82V9a1.65 1.65 0 0 0 1.51 1H21a2 2 0 1 1 0 4h-.09a1.65 1.65 0 0 0-1.51 1z" />
          </svg>
        </button>
      </div>

      <div class="dm-sidebar__foot">
        <code class="dm-sidebar__path" :title="app.info?.data_dir">{{ app.info?.data_dir }}</code>
        <span class="dm-sidebar__version">v{{ app.info?.version }}</span>
      </div>
    </aside>

    <main class="dm-main">
      <header class="dm-topbar">
        <div class="dm-topbar__text">
          <h1 class="dm-topbar__title">{{ t.appTitle }}</h1>
          <p class="dm-topbar__sub">{{ t.appSubtitle }}</p>
        </div>
        <StatusPill />
      </header>

      <div v-if="!app.ready" class="dm-banner">
        <span>{{ app.status.state === 'failed' ? t.statusFailed : t.statusStarting }}</span>
        <code v-if="app.status.code" class="dm-banner__code">{{ app.status.code }}</code>
        <button type="button" class="dm-btn dm-btn--ghost" @click="app.restartEngine">
          {{ t.restartEngine }}
        </button>
      </div>

      <div v-if="app.error" class="dm-errorbar">
        <span>{{ app.error.code }} · {{ app.error.message }}</span>
        <button type="button" class="dm-errorbar__close" :aria-label="t.errorTitle" @click="app.clearError">
          ×
        </button>
      </div>

      <ChatView v-show="app.view === 'chat'" />
      <SettingsView v-show="app.view === 'settings'" />
    </main>
  </div>
</template>
