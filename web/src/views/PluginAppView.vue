<script setup>
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { useRoute } from 'vue-router'
import { getAuthToken } from '../api/client'
import { loadPlugins, setPluginFocus, state } from '../stores/app'
import { t } from '../i18n'
import Icon from '../components/Icon.vue'

const route = useRoute()
const loading = ref(false)
const iframeEl = ref(null)
const BRIDGE_VERSION = 1
const name = computed(() => String(route.params.name || ''))
const plugin = computed(() => (state.plugins || []).find((item) => item.name === name.value))
const frontend = computed(() => plugin.value?.frontend || {})
const appPath = computed(() => {
  const nav = frontend.value.nav || []
  const match = nav.find((item) => item.path === `/plugin/${name.value}`) || nav.find((item) => item.app)
  return String((match && (match.app || match.path)) || frontend.value.app || '').trim()
})
const ready = computed(() => !!(plugin.value && plugin.value.enabled && plugin.value.loaded && !plugin.value.error && appPath.value))
const errorText = computed(() => {
  if (loading.value) return t('common.loading')
  if (!plugin.value) return t('pluginApp.missing', { name: name.value })
  if (plugin.value.error) return plugin.value.error
  if (!plugin.value.enabled) return t('pluginApp.disabled')
  if (!plugin.value.loaded) return t('pluginApp.notLoaded')
  if (!appPath.value) return t('pluginApp.noApp')
  return ''
})
const sandboxed = computed(() => frontend.value.sandbox === true || frontend.value.sandbox === 'true')
const tokenDelivery = computed(() => {
  const explicit = String(frontend.value.token_delivery || frontend.value.tokenDelivery || '').trim()
  if (explicit) return explicit
  return sandboxed.value ? 'postmessage' : 'query'
})
const iframeSandbox = computed(() =>
  sandboxed.value ? 'allow-scripts allow-forms allow-downloads allow-popups allow-modals allow-pointer-lock' : undefined
)
const frameSrc = computed(() => {
  if (!ready.value) return ''
  if (tokenDelivery.value === 'postmessage') return appPath.value
  const token = getAuthToken()
  if (!token) return appPath.value
  return `${appPath.value}${appPath.value.includes('?') ? '&' : '?'}token=${encodeURIComponent(token)}`
})

function sendInit() {
  if (!ready.value) return
  const target = iframeEl.value && iframeEl.value.contentWindow
  if (!target) return
  target.postMessage(
    {
      type: 'haoyuan:plugin-init',
      apiVersion: BRIDGE_VERSION,
      bridgeVersion: BRIDGE_VERSION,
      plugin: name.value,
      token: getAuthToken() || ''
    },
    sandboxed.value ? '*' : window.location.origin
  )
}

async function reload() {
  loading.value = true
  try {
    await loadPlugins()
  } finally {
    loading.value = false
  }
}

function onPluginMessage(event) {
  const frame = iframeEl.value && iframeEl.value.contentWindow
  if (!frame || event.source !== frame) return
  if (sandboxed.value ? event.origin !== 'null' : event.origin !== window.location.origin) return
  const data = event.data || {}
  if (data.type === 'haoyuan:token-request') {
    sendInit()
    return
  }
  if (data.type === 'haoyuan:plugin-focus') setPluginFocus(!!data.value)
}

watch([name, frameSrc], () => setPluginFocus(false))

onMounted(async () => {
  window.addEventListener('message', onPluginMessage)
  if (!(state.plugins || []).length) await reload()
})

onBeforeUnmount(() => {
  window.removeEventListener('message', onPluginMessage)
  setPluginFocus(false)
})
</script>

<template>
  <div class="plugin-app">
    <iframe
      v-if="ready"
      ref="iframeEl"
      :key="frameSrc"
      :src="frameSrc"
      :sandbox="iframeSandbox"
      class="plugin-app-frame"
      allow="clipboard-read; clipboard-write; microphone; camera; fullscreen; gamepad"
      referrerpolicy="same-origin"
      @load="sendInit"
    />
    <div v-else class="plugin-app-empty">
      <Icon name="puzzle" :size="30" />
      <p>{{ errorText }}</p>
      <button class="btn" type="button" :disabled="loading" @click="reload">{{ t('pluginApp.reload') }}</button>
    </div>
  </div>
</template>

<style scoped>
.plugin-app { flex: 1; min-height: 0; display: flex; background: var(--bg-2); }
.plugin-app-frame { flex: 1; width: 100%; height: 100%; border: 0; background: var(--bg-2); }
.plugin-app-empty {
  flex: 1;
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  gap: 12px;
  color: var(--muted);
  padding: 32px;
  text-align: center;
}
.plugin-app-empty p { margin: 0; max-width: 460px; }
</style>
