<script setup lang="ts">
import { onBeforeUnmount, onMounted } from 'vue'
import { t } from '../locales/zh-CN'
import type { PreviewData } from '../types/models'

const props = defineProps<{
  open: boolean
  title: string
  loading: boolean
  error: string
  data: PreviewData | null
}>()

const emit = defineEmits<{ close: [] }>()

function onKeydown(event: KeyboardEvent): void {
  if (event.key === 'Escape' && props.open) emit('close')
}

onMounted(() => document.addEventListener('keydown', onKeydown))
onBeforeUnmount(() => document.removeEventListener('keydown', onKeydown))
</script>

<template>
  <Teleport to="body">
    <div v-if="open" class="dm-preview" role="dialog" aria-modal="true" @click.self="emit('close')">
      <section class="dm-preview__panel">
        <header class="dm-preview__head">
          <h2 class="dm-preview__title" :title="title">{{ title }}</h2>
          <button type="button" class="dm-preview__close" :aria-label="t.previewClose" @click="emit('close')">
            ×
          </button>
        </header>

        <div class="dm-preview__body">
          <p v-if="loading" class="dm-preview__hint">{{ t.previewLoading }}</p>
          <p v-else-if="error" class="dm-preview__error">{{ error }}</p>
          <template v-else-if="data">
            <pre v-if="data.kind === 'text'" class="dm-preview__text">{{ data.text }}</pre>
            <img v-else-if="data.kind === 'image'" class="dm-preview__image" :src="data.data_url" :alt="title" />
            <iframe
              v-else-if="data.kind === 'pdf'"
              class="dm-preview__pdf"
              :src="data.data_url"
              :title="title"
            />
            <audio v-else-if="data.kind === 'audio'" class="dm-preview__audio" controls :src="data.data_url" />
            <p v-else class="dm-preview__hint">{{ data.message || t.previewUnsupported }}</p>

            <p v-if="data.truncated" class="dm-preview__hint">{{ t.previewTruncated }}</p>
          </template>
        </div>
      </section>
    </div>
  </Teleport>
</template>

<style scoped>
.dm-preview {
  position: fixed;
  inset: 0;
  z-index: 1000;
  display: flex;
  align-items: center;
  justify-content: center;
  padding: 4vh 4vw;
  background: rgb(0 0 0 / 55%);
}

.dm-preview__panel {
  display: flex;
  flex-direction: column;
  width: min(1000px, 100%);
  max-height: 90vh;
  overflow: hidden;
  border: 1px solid var(--dm-border);
  border-radius: 10px;
  background: var(--dm-bg-panel);
  box-shadow: 0 24px 80px rgb(0 0 0 / 35%);
}

.dm-preview__head {
  display: flex;
  align-items: center;
  gap: 12px;
  padding: 12px 16px;
  border-bottom: 1px solid var(--dm-border);
}

.dm-preview__title {
  flex: 1;
  overflow: hidden;
  margin: 0;
  font-size: 14px;
  color: var(--dm-text);
  text-overflow: ellipsis;
  white-space: nowrap;
}

.dm-preview__close {
  border: 0;
  background: transparent;
  color: var(--dm-text-dim);
  font-size: 22px;
  line-height: 1;
  cursor: pointer;
}

.dm-preview__body {
  overflow: auto;
  padding: 16px;
}

.dm-preview__text {
  margin: 0;
  color: var(--dm-text);
  font: 12px/1.6 Consolas, 'Cascadia Code', monospace;
  white-space: pre-wrap;
  overflow-wrap: anywhere;
}

.dm-preview__image {
  display: block;
  max-width: 100%;
  max-height: 75vh;
  margin: 0 auto;
}

.dm-preview__pdf {
  width: 100%;
  height: 75vh;
  border: 0;
  background: #fff;
}

.dm-preview__audio {
  width: 100%;
}

.dm-preview__hint {
  color: var(--dm-text-dim);
  font-size: 13px;
}

.dm-preview__error {
  color: var(--dm-danger, #f87171);
  font-size: 13px;
}
</style>
