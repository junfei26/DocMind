<script setup lang="ts">
import { t } from '../locales/zh-CN'
import type { Root } from '../types/models'

defineProps<{ roots: Root[] }>()
const emit = defineEmits<{ remove: [id: string] }>()
</script>

<template>
  <ul class="dm-roots">
    <li v-for="root in roots" :key="root.id" class="dm-root">
      <span class="dm-root__icon" aria-hidden="true">{{ root.is_dir ? '📁' : '📄' }}</span>
      <div class="dm-root__body">
        <span class="dm-root__name" :title="root.path">{{ root.display_name }}</span>
        <span class="dm-root__meta">
          {{ root.is_dir ? root.path : t.fileCount(root.file_count) }}
        </span>
      </div>
      <button
        class="dm-root__remove"
        type="button"
        :title="t.remove"
        :aria-label="`${t.remove} ${root.display_name}`"
        @click="emit('remove', root.id)"
      >
        ×
      </button>
    </li>
  </ul>
</template>
