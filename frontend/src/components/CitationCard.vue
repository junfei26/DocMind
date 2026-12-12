<script setup lang="ts">
import { ref } from 'vue'
import { api } from '../api/binding'
import { toAppError } from '../api/errors'
import { t } from '../locales/zh-CN'
import type { Citation } from '../types/models'

const props = defineProps<{ citation: Citation }>()
const failed = ref('')

function errorText(e: unknown): string {
  const err = toAppError(e)
  return err.hint ? `${err.code} · ${err.message} · ${err.hint}` : `${err.code} · ${err.message}`
}

async function locate(): Promise<void> {
  failed.value = ''
  try {
    await api.revealInExplorer(props.citation.abs_path)
  } catch (e) {
    failed.value = errorText(e)
  }
}

async function open(): Promise<void> {
  failed.value = ''
  try {
    await api.openFile(props.citation.abs_path)
  } catch (e) {
    failed.value = errorText(e)
  }
}

async function openWith(): Promise<void> {
  failed.value = ''
  try {
    await api.openWithApplication(props.citation.abs_path)
  } catch (e) {
    failed.value = errorText(e)
  }
}
</script>

<template>
  <figure class="dm-cite">
    <header class="dm-cite__head">
      <span class="dm-cite__index">[{{ citation.index }}]</span>
      <span class="dm-cite__name" :title="citation.abs_path">{{ citation.display_name }}</span>
      <span class="dm-cite__locator">{{ citation.locator }}</span>
      <span class="dm-cite__score" :title="t.score">{{ Math.round(citation.score * 100) }}%</span>
    </header>

    <blockquote class="dm-cite__snippet">{{ citation.snippet }}</blockquote>

    <footer class="dm-cite__foot">
      <code class="dm-cite__path" :title="citation.abs_path">{{ citation.rel_path }}</code>
      <span class="dm-cite__actions">
        <button type="button" class="dm-btn dm-btn--ghost" @click="locate">{{ t.locate }}</button>
        <button type="button" class="dm-btn dm-btn--ghost" @click="open">{{ t.open }}</button>
        <button type="button" class="dm-btn dm-btn--ghost" @click="openWith">{{ t.chooseApp }}</button>
      </span>
    </footer>

    <p v-if="failed" class="dm-cite__error">{{ failed }}</p>
  </figure>
</template>
