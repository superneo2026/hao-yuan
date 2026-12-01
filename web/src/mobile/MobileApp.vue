<script setup>
import { computed, onBeforeUnmount, onMounted } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { state } from '../stores/app'
import { t } from '../i18n'
import Icon from '../components/Icon.vue'
import NewTaskModal from '../components/NewTaskModal.vue'

const route = useRoute()
const router = useRouter()

const hasBack = computed(() => Boolean(route.meta?.mobileBack))
const pageTitle = computed(() => (route.meta?.mobileTitle ? t(route.meta.mobileTitle) : ''))
const showTabs = computed(() => route.name !== 'mobile-chat')
const connectionClass = computed(() => (state.connection === 'connected' ? 'done' : state.connection === 'connecting' ? 'running' : 'error'))
const connectionLabel = computed(() => {
  if (state.connection === 'connected') return t('conn.live')
  if (state.connection === 'connecting') return t('conn.connecting')
  return t('conn.offline')
})

const tabs = [
  { id: 'chats', path: '/m', labelKey: 'nav.sessions', icon: 'message' },
  { id: 'supervisor', path: '/m/supervisor', labelKey: 'nav.supervisor', icon: 'sparkles' },
  { id: 'new', labelKey: 'nav.newTask', icon: 'plus' },
  { id: 'tasks', path: '/m/tasks', labelKey: 'nav.orchestrator', icon: 'network' },
  { id: 'me', path: '/m/me', labelKey: 'nav.mine', icon: 'user' }
]

const activeTab = computed(() => {
  if (route.name === 'mobile-supervisor') return 'supervisor'
  if (route.name === 'mobile-tasks') return 'tasks'
  if (['mobile-me', 'mobile-settings', 'mobile-skills', 'mobile-plugins', 'mobile-plugin-center', 'mobile-usage'].includes(route.name)) return 'me'
  return 'chats'
})

function goTab(tab) {
  if (tab.id === 'new') {
    state.newTaskOpen = true
    return
  }
  if (route.path !== tab.path) router.push(tab.path)
}

function goBack() {
  const fallback = route.meta?.mobileBack
  if (fallback) router.push(fallback)
  else if (window.history.length > 1) router.back()
  else router.push('/m')
}

let viewportRaf = 0
function syncViewport() {
  if (viewportRaf) return
  viewportRaf = requestAnimationFrame(() => {
    viewportRaf = 0
    const vv = window.visualViewport
    const height = vv ? vv.height : window.innerHeight
    if (height) document.documentElement.style.setProperty('--m-vh', `${Math.round(height)}px`)
  })
}

onMounted(() => {
  syncViewport()
  window.visualViewport?.addEventListener('resize', syncViewport)
  window.visualViewport?.addEventListener('scroll', syncViewport)
  window.addEventListener('orientationchange', syncViewport)
})
onBeforeUnmount(() => {
  if (viewportRaf) cancelAnimationFrame(viewportRaf)
  window.visualViewport?.removeEventListener('resize', syncViewport)
  window.visualViewport?.removeEventListener('scroll', syncViewport)
  window.removeEventListener('orientationchange', syncViewport)
  document.documentElement.style.removeProperty('--m-vh')
})
</script>

<template>
  <div class="m-shell" :class="{ 'with-tabs': showTabs }" :style="{ height: 'var(--m-vh, 100dvh)' }">
    <header v-if="pageTitle" class="m-subhead">
      <button class="m-icon-btn" type="button" :aria-label="t('common.back')" @click="goBack">
        <Icon name="chevron-left" :size="21" />
      </button>
      <b class="m-subhead-title truncate">{{ pageTitle }}</b>
      <span class="m-subhead-status" :title="connectionLabel">
        <span class="status-dot" :class="connectionClass" />
      </span>
    </header>

    <main class="m-main">
      <router-view v-slot="{ Component }">
        <transition name="m-view" mode="out-in">
          <component :is="Component" :key="route.fullPath" />
        </transition>
      </router-view>
    </main>

    <nav v-if="showTabs" class="m-tabs" aria-label="Main navigation">
      <button
        v-for="tab in tabs"
        :key="tab.id"
        type="button"
        class="m-tab"
        :class="{ active: activeTab === tab.id, primary: tab.id === 'new' }"
        @click="goTab(tab)"
      >
        <span v-if="tab.id === 'new'" class="m-tab-new"><Icon :name="tab.icon" :size="22" :stroke="2.2" /></span>
        <template v-else>
          <Icon :name="tab.icon" :size="19" />
          <span>{{ t(tab.labelKey) }}</span>
        </template>
      </button>
    </nav>

    <NewTaskModal v-if="state.newTaskOpen" @close="state.newTaskOpen = false" />
  </div>
</template>

<style scoped>
.m-shell {
  position: relative;
  z-index: 1;
  height: 100%;
  height: 100dvh;
  min-height: 0;
  display: flex;
  flex-direction: column;
  background: var(--bg);
  overflow: hidden;
}
.m-main { flex: 1; min-height: 0; display: flex; flex-direction: column; overflow: hidden; }
.m-main > :deep(*) { min-height: 0; }
.m-subhead {
  flex: 0 0 auto;
  display: flex;
  align-items: center;
  gap: 8px;
  min-height: calc(52px + env(safe-area-inset-top, 0px));
  padding: env(safe-area-inset-top, 0px) 12px 0 8px;
  border-bottom: 1px solid var(--line);
  background: color-mix(in srgb, var(--surface) 82%, transparent);
  backdrop-filter: blur(18px) saturate(140%);
}
.m-icon-btn {
  width: 40px;
  height: 40px;
  display: grid;
  place-items: center;
  border: 0;
  border-radius: 12px;
  background: transparent;
  color: var(--ink-2);
}
.m-icon-btn:active { background: var(--surface-3); }
.m-subhead-title { flex: 1; min-width: 0; font-size: 15px; letter-spacing: -.02em; }
.m-subhead-status { display: grid; place-items: center; width: 24px; }

.m-tabs {
  flex: 0 0 auto;
  display: grid;
  grid-template-columns: repeat(5, 1fr);
  align-items: end;
  border-top: 1px solid var(--line);
  background: color-mix(in srgb, var(--surface) 90%, transparent);
  backdrop-filter: blur(20px) saturate(140%);
  padding: 5px 4px calc(5px + env(safe-area-inset-bottom, 0px));
  z-index: 50;
}
.m-tab {
  height: 52px;
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  gap: 3px;
  border: 0;
  background: transparent;
  color: var(--faint);
  font-size: 10px;
  font-weight: 580;
  letter-spacing: .01em;
  border-radius: 14px;
  transition: color .14s var(--ease), background .14s var(--ease);
  -webkit-tap-highlight-color: transparent;
}
.m-tab svg { transition: transform .16s var(--ease); }
.m-tab.active { color: var(--brand); }
.m-tab.active svg { transform: translateY(-1px); }
.m-tab:active { background: var(--surface-2); }
.m-tab.primary { justify-content: flex-end; padding-bottom: 2px; }
.m-tab-new {
  width: 48px;
  height: 48px;
  display: grid;
  place-items: center;
  margin-top: -22px;
  border-radius: 17px;
  color: #fff;
  background: var(--brand-gradient-vivid);
  box-shadow: 0 12px 28px color-mix(in srgb, var(--brand) 38%, transparent), inset 0 1px 0 rgba(255, 255, 255, .26);
  border: 1px solid color-mix(in srgb, var(--brand) 70%, #fff);
}
.m-tab-new:active { transform: scale(.96); }
.m-view-enter-active, .m-view-leave-active { transition: opacity .14s var(--ease), transform .14s var(--ease); }
.m-view-enter-from { opacity: 0; transform: translateY(4px); }
.m-view-leave-to { opacity: 0; transform: translateY(-3px); }
@media (prefers-reduced-motion: reduce) {
  .m-view-enter-active, .m-view-leave-active { transition: none; }
}
</style>
