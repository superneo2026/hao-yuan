<script setup>
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import {
  authBlocked,
  boot,
  closePalette,
  markUnauthorized,
  openPalette,
  purgeAllSessions,
  selectSession,
  setTheme,
  startNewTask,
  state,
  toast,
  toggleCapabilityNav,
  toggleNotes,
  toggleOpsNav,
  toggleRemoteNav,
  toggleSidebar
} from './stores/app'
import { t } from './i18n'
import AiOrb from './components/AiOrb.vue'
import AppTopbar from './components/AppTopbar.vue'
import AuthGate from './components/AuthGate.vue'
import CommandPalette from './components/CommandPalette.vue'
import Icon from './components/Icon.vue'
import Modal from './components/Modal.vue'
import NewTaskModal from './components/NewTaskModal.vue'
import NotesDrawer from './components/NotesDrawer.vue'
import PullToRefresh from './components/PullToRefresh.vue'
import SessionList from './components/SessionList.vue'
import SupervisorDock from './components/SupervisorDock.vue'
import ToastStack from './components/ToastStack.vue'
import UserAccountModal from './components/UserAccountModal.vue'
import WorkspaceSetupModal from './components/WorkspaceSetupModal.vue'
import MobileApp from './mobile/MobileApp.vue'

const router = useRouter()
const route = useRoute()
const isMobileRoute = computed(() => route.path === '/m' || route.path.startsWith('/m/'))

watch(
  () => state.currentId,
  (id) => {
    if (!id) {
      if (route.name === 'session') router.replace('/')
      return
    }
    if (route.name !== 'workbench' && route.name !== 'session') return
    const path = `/s/${encodeURIComponent(id)}`
    if (route.path === path) return
    // Preserve query params (e.g. a shared supervisor conversation link).
    router.replace({ path, query: { ...route.query } })
  }
)

watch(
  () => route.fullPath,
  () => {
    const id = typeof route.params.id === 'string' ? route.params.id : ''
    if (route.name === 'session') {
      state.homeRequested = false
      if (id && id !== state.currentId) selectSession(id, false)
      return
    }
    if (route.name === 'workbench' && !id && state.currentId && !state.homeRequested) {
      router.replace({ path: `/s/${encodeURIComponent(state.currentId)}`, query: { ...route.query } })
    }
  }
)

const baseNavItems = [
  { path: '/', labelKey: 'nav.workbench', icon: 'terminal' },
  {
    key: 'capability',
    labelKey: 'nav.capability',
    icon: 'layers',
    children: [
      { path: '/skills', labelKey: 'nav.skills', icon: 'sparkles' },
      { path: '/plugins', labelKey: 'plugins.tabInstalled', icon: 'puzzle' },
      { path: '/plugins/center', labelKey: 'plugins.tabMarket', icon: 'cloud' },
      { path: '/connectors', labelKey: 'connectors.title', icon: 'key' },
      { path: '/orchestrator', labelKey: 'nav.orchestrator', icon: 'network' },
      { path: '/ide', labelKey: 'ide.title', icon: 'code' }
    ]
  },
  {
    key: 'ops',
    labelKey: 'nav.ops',
    icon: 'activity',
    children: [
      { path: '/console', labelKey: 'nav.console', icon: 'activity' },
      { path: '/usage', labelKey: 'nav.usage', icon: 'chart' }
    ]
  }
]

const navItems = computed(() => {
  const items = baseNavItems.map((item) => (item.children ? { ...item, children: [...item.children] } : item))
  const extras = (state.pluginNav || []).filter((item) => item.path)
  if (extras.length) {
    const capability = items.find((item) => item.key === 'capability')
    if (capability) {
      for (const extra of extras) {
        if (capability.children.some((child) => child.path === extra.path)) continue
        capability.children.push({
          path: extra.path,
          label: extra.label || extra.plugin,
          icon: extra.icon || 'puzzle'
        })
      }
    }
  }
  return items
})

const navGroupStateKey = { capability: 'capabilityNavOpen', ops: 'opsNavOpen' }
const capabilityGroupActive = computed(() => ['ide', 'orchestrator', 'skills', 'plugins', 'plugin-center', 'plugin-app', 'connectors', 'connector-center', 'mobile-connectors', 'mobile-connector-center'].includes(route.name) || route.path.startsWith('/plugin/'))
const opsGroupActive = computed(() => ['console', 'usage', 'remote', 'remote-system'].includes(route.name))
const showTopbar = computed(() => !['workbench', 'session'].includes(route.name) && !state.pluginFocus)
const remoteReady = computed(() => state.remote.enabled)
const remoteSystems = computed(() => state.remote.outgoing || [])
const remoteGroupActive = computed(() => ['remote', 'remote-system'].includes(route.name))

function isGroupActive(item) {
  return item.key === 'capability' ? capabilityGroupActive.value : opsGroupActive.value
}

function isGroupOpen(item) {
  return Boolean(state[navGroupStateKey[item.key]])
}

function onGroupParent(item) {
  state.mobileNavOpen = false
  if (state.sidebarCollapsed) {
    router.push(item.children[0].path)
    return
  }
  if (item.key === 'capability') toggleCapabilityNav()
  else toggleOpsNav()
}

function onRemoteParent() {
  if (state.sidebarCollapsed) router.push('/remote')
  else toggleRemoteNav()
}

const brandStatus = computed(() => state.sessions.find((item) => ['running', 'queued', 'waiting_input'].includes(item.status))?.status || 'idle')

const connectionLabel = computed(() => {
  if (state.connection === 'connected') return t('conn.live')
  if (state.connection === 'connecting') return t('conn.connecting')
  return t('conn.offline')
})

async function newTask() {
  const session = await startNewTask()
  if (session) router.push(`/s/${encodeURIComponent(session.id)}`)
}

function goHome() {
  state.mobileNavOpen = false
  state.homeRequested = true
  router.push('/')
}

const clearConfirmOpen = ref(false)
const clearing = ref(false)
const sessionCount = computed(() => state.sessions.length)

function openClearConfirm() {
  state.mobileNavOpen = false
  clearConfirmOpen.value = true
}

async function doClearHistory() {
  if (clearing.value) return
  clearing.value = true
  try {
    await purgeAllSessions()
    clearConfirmOpen.value = false
  } catch (error) {
    toast(error?.message || String(error), 'bad')
  } finally {
    clearing.value = false
  }
}

function onGlobalKey(event) {
  const meta = event.metaKey || event.ctrlKey
  if (meta && event.key.toLowerCase() === 'k') {
    event.preventDefault()
    openPalette()
  } else if (meta && event.altKey && event.key.toLowerCase() === 'n') {
    event.preventDefault()
    toggleNotes()
  } else if (meta && event.key.toLowerCase() === 'n') {
    event.preventDefault()
    newTask()
  } else if (meta && event.key.toLowerCase() === 'b') {
    event.preventDefault()
    toggleSidebar()
  } else if (event.key === 'Escape' && state.pluginFocus) {
    event.preventDefault()
    state.pluginFocus = false
    document.querySelector('iframe.plugin-app-frame')?.contentWindow?.postMessage(
      { type: 'haoyuan:plugin-focus', value: false },
      window.location.origin
    )
  } else if (event.key === 'Escape') {
    closePalette()
    state.mobileNavOpen = false
    if (state.newTaskOpen) state.newTaskOpen = false
    if (state.workspaceSetupOpen) state.workspaceSetupOpen = false
  }
}

onMounted(() => {
  boot()
  window.addEventListener('keydown', onGlobalKey)
  window.addEventListener('hy:unauthorized', markUnauthorized)
})
onBeforeUnmount(() => {
  window.removeEventListener('keydown', onGlobalKey)
  window.removeEventListener('hy:unauthorized', markUnauthorized)
})
</script>

<template>
  <AuthGate v-if="authBlocked || state.authSetupOpen" />
  <MobileApp v-else-if="isMobileRoute" />

  <div v-else class="app-shell" :class="{ 'sidebar-collapsed': state.sidebarCollapsed, 'mobile-nav-open': state.mobileNavOpen, 'ide-focus': state.ideFocus, 'plugin-focus': state.pluginFocus }">
    <aside class="sidebar">
      <div class="sidebar-head">
        <button type="button" class="brand-btn" :title="t('nav.workbench')" @click="goHome">
          <AiOrb :status="brandStatus" :size="42" />
          <div class="brand-text">
            <b>{{ t('app.title') }}</b>
            <span>{{ t('app.tagline') }}</span>
          </div>
        </button>
        <button
          class="icon-btn collapse-btn"
          :title="state.sidebarCollapsed ? t('nav.expandSidebar') : t('nav.collapseSidebar')"
          @click="toggleSidebar"
        >
          <Icon :name="state.sidebarCollapsed ? 'chevron-right' : 'panel'" :size="15" />
        </button>
      </div>

      <div style="padding: 0 12px 8px">
        <button class="btn primary new-task-btn" style="width: 100%" :title="t('nav.newTask')" @click="newTask">
          <Icon name="plus" :size="15" /> <span class="new-task-label">{{ t('nav.newTask') }}</span>
          <span class="new-task-kbd">⌘N</span>
        </button>
      </div>

      <div class="sidebar-scroll">
        <nav class="nav-section">
          <div class="nav-label">{{ t('nav.workspace') }}</div>
          <template v-for="item in navItems" :key="item.key || item.path">
            <router-link
              v-if="!item.children"
              :to="item.path"
              class="nav-link"
              :class="{ 'router-link-active': item.path === '/' && route.name === 'session' }"
              @click="state.mobileNavOpen = false"
            >
              <Icon :name="item.icon" :size="16" class="icon" />
              <span>{{ t(item.labelKey) }}</span>
            </router-link>
            <div v-else class="nav-group">
              <button
                type="button"
                class="nav-link nav-parent"
                :class="{ 'router-link-active': isGroupActive(item) }"
                @click="onGroupParent(item)"
              >
                <Icon :name="item.icon" :size="16" class="icon" />
                <span>{{ t(item.labelKey) }}</span>
                <Icon class="nav-caret" :class="{ open: isGroupOpen(item) }" name="chevron-down" :size="13" />
              </button>
              <div v-show="isGroupOpen(item)" class="nav-sub">
                <router-link
                  v-for="child in item.children"
                  :key="child.path"
                  :to="child.path"
                  class="nav-link nav-sublink"
                  active-class="nav-prefix"
                  exact-active-class="router-link-active"
                  @click="state.mobileNavOpen = false"
                >
                  <Icon :name="child.icon" :size="14" class="icon" />
                  <span>{{ child.labelKey ? t(child.labelKey, {}, child.label || child.labelKey) : child.label }}</span>
                </router-link>
                <template v-if="item.key === 'ops' && remoteReady">
                  <button
                    type="button"
                    class="nav-link nav-sublink nav-sub-parent"
                    :class="{ 'router-link-active': remoteGroupActive }"
                    @click="onRemoteParent"
                  >
                    <Icon name="globe" :size="14" class="icon" />
                    <span>{{ t('nav.remote') }}</span>
                    <Icon class="nav-caret" :class="{ open: state.remoteNavOpen }" name="chevron-down" :size="12" />
                  </button>
                  <div v-show="state.remoteNavOpen" class="nav-sub nav-sub-inner">
                    <router-link
                      to="/remote"
                      class="nav-link nav-sub-sublink"
                      exact-active-class="router-link-active"
                      @click="state.mobileNavOpen = false"
                    >
                      <Icon name="network" :size="13" class="icon" />
                      <span>{{ t('remote.overview') }}</span>
                    </router-link>
                    <router-link
                      v-for="system in remoteSystems"
                      :key="system.id"
                      :to="`/remote/system/${system.id}`"
                      class="nav-link nav-sub-sublink"
                      active-class="nav-prefix"
                      exact-active-class="router-link-active"
                      @click="state.mobileNavOpen = false"
                    >
                      <span class="remote-status-dot" :class="system.status" />
                      <span class="remote-nav-name">{{ system.name || system.target_name || system.url }}</span>
                    </router-link>
                  </div>
                </template>
              </div>
            </div>
          </template>
          <router-link to="/settings" class="nav-link" @click="state.mobileNavOpen = false">
            <Icon name="settings" :size="16" class="icon" />
            <span>{{ t('nav.settings') }}</span>
          </router-link>
        </nav>

        <div class="sidebar-divider" />

        <SessionList @new="newTask" />
      </div>

      <div class="sidebar-clear">
        <button
          type="button"
          class="clear-history-btn"
          :title="t('nav.clearHistory')"
          @click="openClearConfirm"
        >
          <Icon name="trash" :size="15" />
          <span class="clear-history-label">{{ t('nav.clearHistory') }}</span>
        </button>
      </div>

      <div class="sidebar-foot">
        <span class="status-dot" :class="state.connection === 'connected' ? 'done' : state.connection === 'connecting' ? 'running' : 'error'" />
        <span class="foot-text tiny muted">{{ connectionLabel }}</span>
        <span class="foot-version tiny muted">v{{ state.health?.version || '—' }}</span>
        <span class="spacer" />
        <template v-if="!showTopbar">
          <button class="icon-btn" :title="state.theme === 'dark' ? t('nav.switchLight') : t('nav.switchDark')" @click="setTheme(state.theme === 'dark' ? 'light' : 'dark')">
            <Icon :name="state.theme === 'dark' ? 'sun' : 'moon'" :size="15" />
          </button>
          <button class="icon-btn" :title="t('nav.commandPalette')" @click="openPalette">
            <Icon name="command" :size="15" />
          </button>
        </template>
      </div>
    </aside>

    <main class="main">
      <AppTopbar v-if="showTopbar" />
      <div class="main-view">
        <router-view />
      </div>
    </main>
  </div>

  <div v-if="state.mobileNavOpen && !isMobileRoute" class="mobile-backdrop" @click="state.mobileNavOpen = false" />

  <CommandPalette v-if="!isMobileRoute" />
  <PullToRefresh />
  <ToastStack />
  <NotesDrawer v-if="!isMobileRoute && !authBlocked && !state.authSetupOpen" />
  <NewTaskModal v-if="state.newTaskOpen && !isMobileRoute" @close="state.newTaskOpen = false" />
  <Modal v-if="clearConfirmOpen" :title="t('nav.clearHistory')" width="440px" @close="clearConfirmOpen = false">
    <p class="clear-history-desc">
      {{ sessionCount ? t('clearHistory.desc', { count: sessionCount }) : t('clearHistory.empty') }}
    </p>
    <template #footer>
      <button class="btn" :disabled="clearing" @click="clearConfirmOpen = false">{{ t('common.cancel') }}</button>
      <button v-if="sessionCount" class="btn danger" :disabled="clearing" @click="doClearHistory">
        {{ clearing ? t('clearHistory.clearing') : t('clearHistory.confirm') }}
      </button>
    </template>
  </Modal>
  <WorkspaceSetupModal v-if="state.workspaceSetupOpen" @close="state.workspaceSetupOpen = false" />
  <UserAccountModal v-if="state.accountOpen" @close="state.accountOpen = false" />
  <SupervisorDock v-if="!isMobileRoute && !authBlocked && !state.authSetupOpen" />
</template>

<style scoped>
.main { min-width: 0; min-height: 0; display: flex; flex-direction: column; overflow: hidden; }
.app-shell.plugin-focus { grid-template-columns: minmax(0, 1fr); }
.app-shell.plugin-focus .sidebar,
.app-shell.plugin-focus .app-topbar { display: none; }
.app-shell.plugin-focus .main { flex: 1; }
.main-view { flex: 1; min-height: 0; display: flex; flex-direction: column; }
.collapse-btn { margin-left: auto; }

.sidebar {
  background:
    radial-gradient(520px 300px at 0% 0%, color-mix(in srgb, var(--brand) 10%, transparent), transparent 62%),
    radial-gradient(380px 260px at 100% 100%, color-mix(in srgb, var(--brand-2) 6%, transparent), transparent 60%),
    linear-gradient(180deg, color-mix(in srgb, var(--surface) 94%, transparent), color-mix(in srgb, var(--bg-2) 88%, transparent));
  box-shadow: inset -1px 0 0 color-mix(in srgb, #fff 5%, transparent);
}
.sidebar-head { padding: 20px 16px 14px; gap: 12px; }
.brand-btn {
  display: flex;
  align-items: center;
  gap: 12px;
  min-width: 0;
  padding: 0;
  border: 0;
  background: transparent;
  font-family: inherit;
  text-align: left;
  cursor: pointer;
  border-radius: 13px;
  transition: filter .16s var(--ease), transform .16s var(--ease);
}
.brand-btn:hover .brand-mark { filter: brightness(1.1) saturate(1.05); }
.brand-btn:active { transform: scale(.985); }
.brand-btn:focus-visible { outline: 2px solid var(--brand); outline-offset: 2px; }
.brand-mark {
  border-radius: 13px;
  box-shadow: 0 12px 32px color-mix(in srgb, var(--brand) 38%, transparent);
}
.brand-text b { font-size: 15.5px; letter-spacing: -.02em; }
.brand-text span { font-size: 9.5px; letter-spacing: .15em; text-transform: uppercase; color: var(--faint); }
.collapse-btn { width: 30px; height: 30px; }

.sidebar-clear { padding: 8px 12px; }
.clear-history-btn {
  width: 100%;
  display: inline-flex;
  align-items: center;
  gap: 8px;
  min-height: 34px;
  padding: 7px 11px;
  border-radius: 10px;
  border: 1px dashed color-mix(in srgb, var(--bad) 26%, var(--line));
  background: transparent;
  color: color-mix(in srgb, var(--bad) 72%, var(--muted));
  font-family: inherit;
  font-size: 12px;
  font-weight: 560;
  cursor: pointer;
  transition: background .16s var(--ease), color .16s var(--ease), border-color .16s var(--ease);
}
.clear-history-btn:hover {
  background: color-mix(in srgb, var(--bad) 10%, transparent);
  border-color: color-mix(in srgb, var(--bad) 45%, transparent);
  color: var(--bad);
}
.clear-history-btn:disabled { opacity: .55; cursor: default; }
.clear-history-desc { margin: 0; font-size: 13px; line-height: 1.65; color: var(--ink-2); }

.new-task-btn {
  position: relative;
  height: 42px;
  border-radius: 13px;
  font-size: 13px;
  letter-spacing: .01em;
  box-shadow: 0 14px 32px color-mix(in srgb, var(--brand) 30%, transparent);
  overflow: hidden;
}
.new-task-btn::after {
  content: "";
  position: absolute;
  inset: 0;
  background: linear-gradient(110deg, transparent 22%, rgba(255, 255, 255, .22) 48%, transparent 72%);
  transform: translateX(-120%);
  transition: transform .55s var(--ease);
}
.new-task-btn:hover::after { transform: translateX(120%); }
.new-task-kbd { margin-left: auto; font-family: var(--font-mono); font-size: 9px; opacity: .72; }

.nav-section { margin: 10px 0 6px; }
.nav-label {
  padding: 2px 12px 8px;
  font-size: 9.5px;
  letter-spacing: .18em;
  color: var(--faint);
}
.nav-link {
  position: relative;
  min-height: 40px;
  padding: 8px 11px;
  border-radius: 11px;
  font-size: 13px;
  font-weight: 560;
  color: var(--ink-2);
  transition: background .16s var(--ease), color .16s var(--ease), border-color .16s var(--ease), transform .16s var(--ease);
}
.nav-link .icon { width: 17px; height: 17px; color: var(--muted); transition: color .16s var(--ease); }
.nav-link:hover { background: color-mix(in srgb, var(--surface-2) 84%, transparent); color: var(--ink); border-color: transparent; }
.nav-link.router-link-active {
  background: linear-gradient(110deg, color-mix(in srgb, var(--brand) 15%, transparent), color-mix(in srgb, var(--brand-2) 7%, transparent));
  border-color: color-mix(in srgb, var(--brand) 26%, var(--line));
  color: var(--ink);
  box-shadow: inset 0 1px 0 rgba(255, 255, 255, .07), 0 10px 26px color-mix(in srgb, var(--brand) 10%, transparent);
}
.nav-link.router-link-active::before {
  content: "";
  position: absolute;
  left: -1px;
  top: 10px;
  bottom: 10px;
  width: 3px;
  border-radius: 3px;
  background: linear-gradient(var(--brand), var(--brand-2));
  box-shadow: 0 0 14px color-mix(in srgb, var(--brand) 70%, transparent);
}
.nav-link.router-link-active .icon { color: var(--brand); }

.nav-group { display: flex; flex-direction: column; }
.nav-parent { width: 100%; background: transparent; text-align: left; cursor: pointer; font-family: inherit; }
.nav-caret { margin-left: auto; color: var(--faint); transition: transform .18s var(--ease); }
.nav-caret.open { transform: rotate(180deg); }
.nav-sub {
  display: flex;
  flex-direction: column;
  gap: 3px;
  margin: 4px 0 6px 18px;
  padding-left: 11px;
  border-left: 1px solid var(--line);
}
.nav-sublink { min-height: 34px; padding: 7px 10px; font-size: 12.5px; border-radius: 9px; }
.nav-sublink .icon { width: 15px; height: 15px; }
.nav-sublink:hover { background: color-mix(in srgb, var(--surface-2) 75%, transparent); }
.nav-sublink.router-link-active {
  background: color-mix(in srgb, var(--brand) 11%, transparent);
  border-color: transparent;
  color: var(--brand);
  box-shadow: none;
}
.nav-sublink.router-link-active::before { display: none; }
.nav-sublink.router-link-active .icon { color: var(--brand); }
.nav-sub-parent { width: 100%; background: transparent; text-align: left; cursor: pointer; font-family: inherit; }
.nav-sub-inner { margin: 3px 0 4px 10px; padding-left: 8px; }
.nav-sub-sublink { min-height: 30px; padding: 6px 9px; font-size: 12px; border-radius: 8px; }
.nav-sub-sublink .icon { width: 13px; height: 13px; }
.remote-nav-name { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.remote-status-dot {
  width: 7px; height: 7px; flex: 0 0 7px; border-radius: 50%;
  background: var(--faint);
  box-shadow: 0 0 0 3px color-mix(in srgb, var(--faint) 15%, transparent);
}
.remote-status-dot.approved { background: var(--good); box-shadow: 0 0 0 3px color-mix(in srgb, var(--good) 16%, transparent); }
.remote-status-dot.pending { background: var(--warn); box-shadow: 0 0 0 3px color-mix(in srgb, var(--warn) 16%, transparent); }
.remote-status-dot.revoked, .remote-status-dot.rejected { background: var(--bad); box-shadow: 0 0 0 3px color-mix(in srgb, var(--bad) 16%, transparent); }

.sidebar-divider { height: 1px; background: var(--line); margin: 14px 10px; }
.sidebar-foot {
  border-top: 1px solid var(--line);
  background: color-mix(in srgb, var(--surface) 55%, transparent);
  backdrop-filter: blur(12px);
  padding: 12px 14px;
}
.sidebar-foot .icon-btn { width: 30px; height: 30px; }

.mobile-backdrop { position: fixed; inset: 0; background: rgba(0,0,0,.45); z-index: 65; display: none; }
.sidebar-collapsed .brand-text, .sidebar-collapsed .nav-link span, .sidebar-collapsed .new-task-label, .sidebar-collapsed .new-task-kbd, .sidebar-collapsed .nav-label { display: none; }
.sidebar-collapsed .sidebar-head { flex-direction: column; justify-content: center; gap: 8px; padding: 14px 8px 10px; }
.sidebar-collapsed .collapse-btn { display: inline-grid; margin-left: 0; width: 38px; height: 28px; border: 1px solid var(--line); background: var(--surface-2); }
.sidebar-collapsed .nav-link { justify-content: center; padding: 9px 0; }
.sidebar-collapsed .nav-link.router-link-active::before { top: 12px; bottom: 12px; }
.sidebar-collapsed .nav-sub, .sidebar-collapsed .nav-caret { display: none; }
.sidebar-collapsed .nav-parent { justify-content: center; padding: 9px 0; }
.sidebar-collapsed .new-task-btn { padding: 0; }
.sidebar-collapsed .sidebar-foot { flex-direction: column; gap: 7px; padding: 10px 8px; }
.sidebar-collapsed .clear-history-label { display: none; }
.sidebar-collapsed .clear-history-btn { justify-content: center; padding: 9px 0; }
.sidebar-collapsed .sidebar-foot .spacer { display: none; }
.sidebar-collapsed .sidebar-foot .foot-text, .sidebar-collapsed .sidebar-foot .foot-version { display: none; }
@media (min-width: 641px) and (max-width: 860px) {
  .nav-sub, .nav-sub-inner { margin-left: 0; padding-left: 0; border-left: none; }
  .nav-sublink, .nav-sub-sublink, .nav-sub-parent { justify-content: center; padding: 9px 0; }
  .nav-caret { display: none; }
  .nav-parent { justify-content: center; padding: 9px 0; }
}
@media (max-width: 640px) {
  .mobile-backdrop { display: block; }
}
</style>
