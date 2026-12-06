<script setup lang="ts">
import { nextTick, ref, watch } from 'vue'
import CitationCard from '../components/CitationCard.vue'
import Composer from '../components/Composer.vue'
import { t } from '../locales/zh-CN'
import { useAppStore } from '../stores/app.store'
import { useChatStore } from '../stores/chat.store'

const app = useAppStore()
const chat = useChatStore()
const scroller = ref<HTMLElement | null>(null)

watch(
  () => [chat.messages.length, chat.messages[chat.messages.length - 1]?.text],
  async () => {
    await nextTick()
    const el = scroller.value
    if (el) el.scrollTop = el.scrollHeight
  }
)

function send(text: string): void {
  void chat.ask(text)
}

function cancel(): void {
  void chat.cancel()
}
</script>

<template>
  <section class="dm-chat">
    <div ref="scroller" class="dm-messages">
      <div v-if="chat.messages.length === 0" class="dm-empty">
        <h2 class="dm-empty__title">{{ t.emptyTitle }}</h2>
        <p class="dm-empty__hint">{{ t.emptyHint }}</p>
        <p class="dm-empty__tip">{{ t.emptyTip }}</p>
      </div>

      <article
        v-for="message in chat.messages"
        :key="message.id"
        class="dm-msg"
        :class="`dm-msg--${message.role}`"
      >
        <div class="dm-msg__bubble">
          <p v-if="message.text" class="dm-msg__text">{{ message.text }}</p>
          <p v-else-if="message.state === 'streaming'" class="dm-msg__typing">{{ t.thinking }}</p>

          <div v-if="message.error" class="dm-msg__error">
            <strong>{{ t.errorTitle }} · {{ message.error.code }}</strong>
            <span>{{ message.error.message }}</span>
            <span v-if="message.error.hint" class="dm-msg__hint">{{ message.error.hint }}</span>
            <code v-if="message.error.trace_id" class="dm-msg__trace">
              {{ t.errorTrace }} {{ message.error.trace_id }}
            </code>
          </div>
        </div>

        <div v-if="message.citations.length > 0" class="dm-citations">
          <p class="dm-citations__title">{{ t.citationsTitle }}</p>
          <CitationCard
            v-for="citation in message.citations"
            :key="citation.chunk_id"
            :citation="citation"
          />
        </div>

        <p v-if="message.state === 'done' && message.m0" class="dm-msg__badge">{{ t.localSummaryBadge }}</p>
        <p v-if="message.state === 'done' && message.noHit" class="dm-msg__nohit">{{ t.noHit }}</p>
      </article>
    </div>

    <Composer :disabled="!app.ready" :pending="chat.pending" @send="send" @cancel="cancel" />
  </section>
</template>
