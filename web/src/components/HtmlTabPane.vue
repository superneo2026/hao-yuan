<script setup>
import { onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { t } from '../i18n'
import Icon from './Icon.vue'
import { useHtmlPreview } from '../composables/useHtmlPreview'

const props = defineProps({
  tab: { type: Object, required: true }
})
const { reloadHtmlTab } = useHtmlPreview()
const loading = ref(true)
const maximized = ref(false)

watch(
  () => [props.tab.url, props.tab.nonce],
  () => {
    loading.value = true
  },
  { immediate: true }
)

watch(
  () => props.tab.id,
  () => {
    maximized.value = false
  }
)

function toggleMaximize() {
  maximized.value = !maximized.value
}

function onKeydown(event) {
  if (event.key !== 'Escape' || !maximized.value) return
  event.preventDefault()
  event.stopPropagation()
  maximized.value = false
}

onMounted(() => window.addEventListener('keydown', onKeydown, true))
onBeforeUnmount(() => window.removeEventListener('keydown', onKeydown, true))
</script>

<template>
  <section class="html-tab-pane" :class="{ maximized }">
    <div v-if="loading" class="html-tab-loading">
      <span class="html-tab-spinner" />
    </div>
    <div class="html-tab-actions">
      <button
        type="button"
        class="html-tab-tool"
        :title="t('common.refresh')"
        :aria-label="t('common.refresh')"
        @click="reloadHtmlTab(tab.id)"
      >
        <Icon name="refresh" :size="14" />
      </button>
      <button
        type="button"
        class="html-tab-tool"
        :title="maximized ? t('terminal.restore') : t('terminal.maximize')"
        :aria-label="maximized ? t('terminal.restore') : t('terminal.maximize')"
        @click="toggleMaximize"
      >
        <Icon :name="maximized ? 'minimize' : 'maximize'" :size="14" />
      </button>
    </div>
    <iframe
      :key="`${tab.url}-${tab.nonce}`"
      :src="tab.url"
      class="html-tab-frame"
      :class="{ ready: !loading }"
      :title="tab.title || 'HTML'"
      sandbox="allow-scripts allow-forms allow-modals allow-popups allow-downloads"
      referrerpolicy="no-referrer"
      @load="loading = false"
    />
  </section>
</template>

<style scoped>
.html-tab-pane {
  position: relative;
  min-width: 0;
  min-height: 0;
  display: flex;
  background: #fff;
}
.html-tab-pane.maximized {
  position: fixed;
  inset: 0;
  z-index: 9999;
  width: 100vw;
  height: 100vh;
  border-radius: 0;
}
.html-tab-frame {
  flex: 1;
  width: 100%;
  height: 100%;
  border: 0;
  background: #fff;
  opacity: 0;
  transition: opacity .18s ease;
}
.html-tab-frame.ready { opacity: 1; }
.html-tab-loading {
  position: absolute;
  inset: 0;
  z-index: 1;
  display: grid;
  place-items: center;
  pointer-events: none;
}
.html-tab-spinner {
  width: 24px;
  height: 24px;
  border-radius: 50%;
  border: 2px solid color-mix(in srgb, var(--ink, #e8edf7) 16%, transparent);
  border-top-color: var(--brand, #7c6cff);
  animation: html-tab-spin .8s linear infinite;
}
.html-tab-actions {
  position: absolute;
  top: 10px;
  right: 14px;
  z-index: 2;
  display: flex;
  align-items: center;
  gap: 6px;
}
.html-tab-tool {
  width: 30px;
  height: 30px;
  display: grid;
  place-items: center;
  border: 1px solid var(--line, rgba(0, 0, 0, .12));
  border-radius: 9px;
  background: color-mix(in srgb, var(--surface, #fff) 88%, transparent);
  color: var(--muted, #667085);
  box-shadow: 0 4px 14px rgba(0, 0, 0, .12);
  backdrop-filter: blur(8px);
  cursor: pointer;
  transition: color .14s ease, border-color .14s ease, background .14s ease;
}
.html-tab-tool:hover {
  color: var(--ink, #111827);
  border-color: var(--brand-line, rgba(124, 108, 255, .4));
  background: var(--surface, #fff);
}
@keyframes html-tab-spin {
  to { transform: rotate(360deg); }
}
</style>
