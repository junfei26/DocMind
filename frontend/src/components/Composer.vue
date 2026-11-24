<script setup lang="ts">
import { ref } from 'vue'
import { t } from '../locales/zh-CN'

const props = defineProps<{ disabled: boolean; pending: boolean }>()
const emit = defineEmits<{ send: [text: string]; cancel: [] }>()

const text = ref('')

function submit(): void {
  const value = text.value.trim()
  if (!value || props.disabled) return
  emit('send', value)
  text.value = ''
}

function onKeydown(event: KeyboardEvent): void {
  if (event.key === 'Enter' && !event.shiftKey) {
    event.preventDefault()
    submit()
  }
}
</script>

<template>
  <div class="dm-composer">
    <textarea
      v-model="text"
      class="dm-composer__input"
      rows="2"
      :placeholder="t.placeholder"
      :disabled="disabled"
      @keydown="onKeydown"
    />
    <button
      v-if="pending"
      type="button"
      class="dm-btn dm-btn--ghost dm-composer__action"
      @click="emit('cancel')"
    >
      {{ t.stop }}
    </button>
    <button
      v-else
      type="button"
      class="dm-btn dm-btn--primary dm-composer__action"
      :disabled="disabled || text.trim().length === 0"
      @click="submit"
    >
      {{ t.send }}
    </button>
  </div>
</template>
