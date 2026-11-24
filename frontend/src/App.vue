<script setup lang="ts">
import { computed, onMounted, onUnmounted } from 'vue'
import RootList from './components/RootList.vue'
import StatusPill from './components/StatusPill.vue'
import ChatView from './views/ChatView.vue'
import { t } from './locales/zh-CN'
import { useAppStore } from './stores/app.store'
import { useChatStore } from './stores/chat.store'

const app = useAppStore()
const chat = useChatStore()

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
      </div>

      <p v-else-if="app.summary" class="dm-summary">
        {{ t.indexingDone(app.summary.indexed) }}
        <span v-if="app.summary.skipped">{{ t.indexingSkipped(app.summary.skipped) }}</span>
      </p>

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

      <ChatView />
    </main>
  </div>
</template>
