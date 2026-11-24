<script setup lang="ts">
import { computed } from 'vue'
import { t } from '../locales/zh-CN'
import { useAppStore } from '../stores/app.store'

const app = useAppStore()

const label = computed(() => {
  switch (app.status.state) {
    case 'ready':
      return t.statusReady
    case 'starting':
      return t.statusStarting
    case 'degraded':
      return t.statusDegraded
    default:
      return t.statusFailed
  }
})
</script>

<template>
  <div class="dm-status" :class="`dm-status--${app.status.state}`">
    <span class="dm-status__dot" />
    <span class="dm-status__label">{{ label }}</span>
    <span v-if="app.status.port" class="dm-status__port">{{ t.port }} {{ app.status.port }}</span>
  </div>
</template>
