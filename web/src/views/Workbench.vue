<script setup>
import { computed, nextTick, onBeforeUnmount, onMounted, reactive, ref, watch } from 'vue'
import { useRouter } from 'vue-router'
import { closeSessionTab, closeSessionTabs, loadActivity, loadSessionTeams, prefetchSession, reorderSessionTabs, renameSession, selectSession, startNewTask, state } from '../stores/app'
import { useHtmlPreview } from '../composables/useHtmlPreview'
import { kindLabel, sessionTitle, t } from '../i18n'
import { agentClass } from '../utils/agent'
import AccountMenu from '../components/AccountMenu.vue'
import AiOrb from '../components/AiOrb.vue'
import ApprovalCard from '../components/ApprovalCard.vue'
import BrandLogo from '../components/BrandLogo.vue'
import ChatTimeline from '../components/ChatTimeline.vue'
import Composer from '../components/Composer.vue'
import HtmlTabPane from '../components/HtmlTabPane.vue'
import Icon from '../components/Icon.vue'
import LanguageSelect from '../components/LanguageSelect.vue'
import PwaInstallButton from '../components/PwaInstallButton.vue'
import RightPanel from '../components/RightPanel.vue'
import StatusPill from '../components/StatusPill.vue'
import TeamApprovalCard from '../components/TeamApprovalCard.vue'
import TerminalPanel from '../components/TerminalPanel.vue'

const router = useRouter()
const isMac = /Mac|iPhone|iPad/.test(navigator.platform)
const shortcutLabel = isMac ? '⌘ N' : 'Ctrl N'
const RIGHT_PANEL_KEY = 'hy.rightOpen.v2'
const rightOpen = ref(window.innerWidth > 960 && localStorage.getItem(RIGHT_PANEL_KEY) === '1')
const rightWidth = ref(Number(localStorage.getItem('hy.rightWidth') || 420))
const TERMINAL_OPEN_KEY = 'hy.terminalOpen.v1'
const TERMINAL_HEIGHT_KEY = 'hy.terminalHeight.v1'
const termOpen = ref(localStorage.getItem(TERMINAL_OPEN_KEY) === '1')
const storedTermHeight = Number(localStorage.getItem(TERMINAL_HEIGHT_KEY) || 300)
const termHeight = ref(Math.max(180, Math.min(storedTermHeight || 300, window.innerHeight - 180)))
let termHeightSaveTimer = 0
let teamsTimer = 0

const { preview: htmlPreview, activateHtmlTab, deactivateHtmlTab, closeHtmlTab } = useHtmlPreview()
const session = computed(() => state.session)
const currentTitle = computed(() => (session.value ? sessionTitle(session.value) : t('session.workbenchTitle')))
const tabsRef = ref(null)
const tabs = computed(() =>
  state.openSessionIds
    .map((id) => state.sessions.find((item) => item.id === id))
    .filter(Boolean)
)
const htmlTabs = computed(() => htmlPreview.tabs)
const activeHtmlTab = computed(() => htmlTabs.value.find((tab) => tab.id === htmlPreview.activeId) || null)
const displayTitle = computed(() => (activeHtmlTab.value ? activeHtmlTab.value.title || 'HTML' : currentTitle.value))

watch(
  () => state.currentId,
  async (id) => {
    await nextTick()
    const el = Array.from(tabsRef.value?.children || []).find((node) => node.dataset.tabId === id)
    if (el) el.scrollIntoView({ block: 'nearest', inline: 'nearest' })
    loadSessionTeams(id)
  }
)

watch(
  () => [htmlPreview.activeId, htmlTabs.value.length],
  async ([id]) => {
    if (!id) return
    await nextTick()
    const el = Array.from(tabsRef.value?.children || []).find((node) => node.dataset.tabId === id)
    if (el) el.scrollIntoView({ block: 'nearest', inline: 'nearest' })
  }
)

watch(
  () => state.homeRequested,
  (value) => {
    if (value) deactivateHtmlTab()
  }
)

function refreshTeamsIfRunning() {
  if (!state.currentId) return
  const active = state.sessionTeams.some((team) => ['planning', 'running', 'merging'].includes(team.status))
  if (active) loadSessionTeams(state.currentId)
}

function openTab(tab) {
  deactivateHtmlTab()
  if (tab.id === state.currentId) {
    if (state.homeRequested) {
      state.homeRequested = false
      router.push(`/s/${encodeURIComponent(tab.id)}`)
    }
    return
  }
  selectSession(tab.id)
  router.push(`/s/${encodeURIComponent(tab.id)}`)
}

function closeTab(id) {
  closeSessionTab(id)
}

const tabMenu = reactive({ open: false, x: 0, y: 0, tabId: '' })
const tabMenuIndex = computed(() => tabs.value.findIndex((tab) => tab.id === tabMenu.tabId))
const tabMenuHasLeft = computed(() => tabMenuIndex.value > 0)
const tabMenuHasRight = computed(
  () => tabMenuIndex.value >= 0 && tabMenuIndex.value < tabs.value.length - 1
)

function openTabMenu(event, tab) {
  const menuWidth = 196
  const menuHeight = 168
  tabMenu.tabId = tab.id
  tabMenu.x = Math.max(8, Math.min(event.clientX, window.innerWidth - menuWidth - 8))
  tabMenu.y = Math.max(8, Math.min(event.clientY, window.innerHeight - menuHeight - 8))
  tabMenu.open = true
}

function closeTabMenu() {
  tabMenu.open = false
}

function menuCloseCurrent() {
  const id = tabMenu.tabId
  closeTabMenu()
  if (id) closeTab(id)
}

function menuCloseOthers() {
  const id = tabMenu.tabId
  const ids = tabs.value.filter((tab) => tab.id !== id).map((tab) => tab.id)
  closeTabMenu()
  if (ids.length) closeSessionTabs(ids)
}

function menuCloseLeft() {
  const index = tabMenuIndex.value
  const ids = index > 0 ? tabs.value.slice(0, index).map((tab) => tab.id) : []
  closeTabMenu()
  if (ids.length) closeSessionTabs(ids)
}

function menuCloseRight() {
  const index = tabMenuIndex.value
  const ids = index >= 0 ? tabs.value.slice(index + 1).map((tab) => tab.id) : []
  closeTabMenu()
  if (ids.length) closeSessionTabs(ids)
}

function menuCloseAll() {
  const ids = [...state.openSessionIds]
  closeTabMenu()
  if (ids.length) closeSessionTabs(ids)
}

function onTabMenuGlobalMouseDown(event) {
  if (!tabMenu.open) return
  if (event.target instanceof Element && event.target.closest('.tab-context-menu')) return
  closeTabMenu()
}

function onTabMenuEscape(event) {
  if (event.key === 'Escape' && tabMenu.open) closeTabMenu()
}

function onTabMenuDismiss() {
  if (tabMenu.open) closeTabMenu()
}

const tabDrag = reactive({ id: '', overId: '', edge: '' })

function clearTabDrag() {
  tabDrag.id = ''
  tabDrag.overId = ''
  tabDrag.edge = ''
}

function onTabDragStart(event, tab) {
  closeTabMenu()
  tabDrag.id = tab.id
  event.dataTransfer.effectAllowed = 'move'
  event.dataTransfer.setData('text/plain', tab.id)
}

function onTabDragOver(event, tab) {
  if (!tabDrag.id || tab.id === tabDrag.id) return
  event.preventDefault()
  event.dataTransfer.dropEffect = 'move'
  const rect = event.currentTarget.getBoundingClientRect()
  tabDrag.overId = tab.id
  tabDrag.edge = event.clientX < rect.left + rect.width / 2 ? 'before' : 'after'
}

function onTabDrop(event, tab) {
  if (!tabDrag.id || tab.id === tabDrag.id) return
  event.preventDefault()
  reorderSessionTabs(tabDrag.id, tab.id, tabDrag.edge)
  clearTabDrag()
}

function onTabsWheel(event) {
  closeTabMenu()
  const el = event.currentTarget
  if (!el || el.scrollWidth <= el.clientWidth) return
  if (Math.abs(event.deltaY) <= Math.abs(event.deltaX)) return
  el.scrollLeft += event.deltaY
  event.preventDefault()
}

function loadRightPanelData() {
  if (!state.currentId) return
  loadActivity(state.currentId).catch(() => {})
}

function setRightOpen(open) {
  rightOpen.value = open
  state.rightPanelOpen = open
  localStorage.setItem(RIGHT_PANEL_KEY, open ? '1' : '0')
  if (open) loadRightPanelData()
}

function toggleRight() {
  setRightOpen(!rightOpen.value)
}

function setTerminalOpen(open) {
  termOpen.value = open
  localStorage.setItem(TERMINAL_OPEN_KEY, open ? '1' : '0')
}

function toggleTerminal() {
  setTerminalOpen(!termOpen.value)
}

function persistTerminalHeight(value) {
  termHeight.value = value
  clearTimeout(termHeightSaveTimer)
  termHeightSaveTimer = setTimeout(() => {
    localStorage.setItem(TERMINAL_HEIGHT_KEY, String(termHeight.value))
  }, 180)
}

function onTerminalShortcut(event) {
  const meta = event.metaKey || event.ctrlKey
  if (meta && event.key === '`') {
    event.preventDefault()
    toggleTerminal()
  }
}

onMounted(() => {
  loadSessionTeams(state.currentId)
  teamsTimer = window.setInterval(refreshTeamsIfRunning, 3000)
  state.rightPanelOpen = rightOpen.value
  if (rightOpen.value) loadRightPanelData()
  window.addEventListener('mousedown', onTabMenuGlobalMouseDown)
  window.addEventListener('keydown', onTabMenuEscape)
  window.addEventListener('keydown', onTerminalShortcut)
  window.addEventListener('hy:toggle-terminal', toggleTerminal)
  window.addEventListener('scroll', onTabMenuDismiss, true)
  window.addEventListener('resize', onTabMenuDismiss)
})

onBeforeUnmount(() => {
  window.removeEventListener('mousedown', onTabMenuGlobalMouseDown)
  window.removeEventListener('keydown', onTabMenuEscape)
  window.removeEventListener('keydown', onTerminalShortcut)
  window.removeEventListener('hy:toggle-terminal', toggleTerminal)
  window.removeEventListener('scroll', onTabMenuDismiss, true)
  window.removeEventListener('resize', onTabMenuDismiss)
  clearTimeout(termHeightSaveTimer)
  clearInterval(teamsTimer)
})

function startResize(event) {
  const startX = event.clientX
  const startWidth = rightWidth.value
  function move(moveEvent) {
    const next = Math.max(290, Math.min(620, startWidth + (startX - moveEvent.clientX)))
    rightWidth.value = next
  }
  function up() {
    localStorage.setItem('hy.rightWidth', String(rightWidth.value))
    window.removeEventListener('mousemove', move)
    window.removeEventListener('mouseup', up)
  }
  window.addEventListener('mousemove', move)
  window.addEventListener('mouseup', up)
}

async function editTitle() {
  if (!session.value) return
  const title = window.prompt(t('session.renamePrompt'), currentTitle.value)
  if (title) await renameSession(title.trim())
}

async function openNew() {
  const session = await startNewTask()
  if (session) router.push(`/s/${encodeURIComponent(session.id)}`)
}

function goConsole() {
  router.push('/console')
}
</script>

<template>
  <div class="workbench">
    <header class="topbar">
      <button class="icon-btn mobile-menu" :title="t('nav.menu')" @click="state.mobileNavOpen = !state.mobileNavOpen">
        <Icon name="menu" :size="18" />
      </button>
      <div class="topbar-left">
        <div class="topbar-title-row">
          <span v-if="activeHtmlTab" class="html-tab-orb"><Icon name="code" :size="15" /></span>
          <BrandLogo v-else-if="!session" :size="28" />
          <AiOrb v-else :status="session?.status || 'idle'" :size="28" :class="agentClass(session?.kind)" />
          <div
            class="topbar-title"
            :class="{ static: !!activeHtmlTab }"
            @click="activeHtmlTab ? null : editTitle()"
            :title="activeHtmlTab ? displayTitle : t('session.clickToRename')"
          >
            {{ displayTitle }}
          </div>
          <button
            type="button"
            class="new-chat-btn"
            :title="`${t('nav.newTask')} (${shortcutLabel})`"
            :aria-label="`${t('nav.newTask')} (${shortcutLabel})`"
            @click="openNew"
          >
            <Icon name="plus" :size="13" />
          </button>
        </div>
        <div class="topbar-meta">
          <template v-if="!activeHtmlTab">
            <StatusPill v-if="session" :status="session.status" />
            <span v-if="session" class="badge">{{ kindLabel(session.kind) }}</span>
            <span v-if="session?.workspace" class="tiny faint mono truncate topbar-workspace">{{ session.workspace }}</span>
          </template>
          <span v-else class="badge">HTML</span>
        </div>
      </div>
      <div class="spacer" />
      <div class="topbar-actions">
        <PwaInstallButton />
        <LanguageSelect />
        <button class="btn sm" :title="t('nav.newTask')" @click="openNew"><Icon name="plus" :size="14" /><span class="hide-sm">{{ t('nav.newTask') }}</span></button>
        <template v-if="!activeHtmlTab">
          <button class="icon-btn" :class="{ active: termOpen }" :title="`${t('terminal.title')} (Ctrl + \`)`" @click="toggleTerminal"><Icon name="terminal" :size="17" /></button>
          <button class="icon-btn" :class="{ active: rightOpen }" :title="t('session.planTitle')" @click="toggleRight">
            <Icon name="layers" :size="17" />
          </button>
        </template>
        <AccountMenu v-if="state.auth.authenticated" />
      </div>
    </header>

    <div v-if="tabs.length || htmlTabs.length" ref="tabsRef" class="session-tabs" role="tablist" @wheel="onTabsWheel">
      <div
        v-for="tab in tabs"
        :key="tab.id"
        class="session-tab"
        :class="[agentClass(tab.kind), {
          active: !activeHtmlTab && tab.id === state.currentId,
          dragging: tabDrag.id === tab.id,
          'drop-before': tabDrag.overId === tab.id && tabDrag.edge === 'before',
          'drop-after': tabDrag.overId === tab.id && tabDrag.edge === 'after'
        }]"
        role="tab"
        tabindex="0"
        :aria-selected="!activeHtmlTab && tab.id === state.currentId"
        :data-tab-id="tab.id"
        :title="sessionTitle(tab)"
        draggable="true"
        @mouseenter="prefetchSession(tab.id)"
        @focus="prefetchSession(tab.id)"
        @click="openTab(tab)"
        @keydown.enter.prevent="openTab(tab)"
        @keydown.space.prevent="openTab(tab)"
        @dragstart="onTabDragStart($event, tab)"
        @dragenter="onTabDragOver($event, tab)"
        @dragover="onTabDragOver($event, tab)"
        @drop="onTabDrop($event, tab)"
        @dragend="clearTabDrag"
        @contextmenu.prevent="openTabMenu($event, tab)"
      >
        <span class="status-dot" :class="tab.status === 'waiting_input' ? 'waiting' : tab.status" />
        <span class="tab-title truncate">{{ sessionTitle(tab) }}</span>
        <button
          type="button"
          class="tab-close"
          :title="t('session.closeTab')"
          :aria-label="`${t('session.closeTab')}: ${sessionTitle(tab)}`"
          @click.stop="closeTab(tab.id)"
          @keydown.enter.stop
          @keydown.space.stop
        >
          <Icon name="close" :size="11" />
        </button>
      </div>
      <div
        v-for="tab in htmlTabs"
        :key="tab.id"
        class="session-tab html-tab"
        :class="{ active: activeHtmlTab?.id === tab.id }"
        role="tab"
        tabindex="0"
        :aria-selected="activeHtmlTab?.id === tab.id"
        :data-tab-id="tab.id"
        :title="tab.title || 'HTML'"
        @click="activateHtmlTab(tab.id)"
        @keydown.enter.prevent="activateHtmlTab(tab.id)"
        @keydown.space.prevent="activateHtmlTab(tab.id)"
      >
        <span class="tab-html-ico"><Icon name="code" :size="12" /></span>
        <span class="tab-title truncate">{{ tab.title || 'HTML' }}</span>
        <button
          type="button"
          class="tab-close"
          :title="t('common.close')"
          :aria-label="`${t('common.close')}: ${tab.title || 'HTML'}`"
          @click.stop="closeHtmlTab(tab.id)"
          @keydown.enter.stop
          @keydown.space.stop
        >
          <Icon name="close" :size="11" />
        </button>
      </div>
      <button
        type="button"
        class="new-tab-btn"
        :title="`${t('nav.newTask')} (${shortcutLabel})`"
        :aria-label="`${t('nav.newTask')} (${shortcutLabel})`"
        @click="openNew"
      >
        <Icon name="plus" :size="12" />
      </button>
    </div>

    <div v-if="activeHtmlTab" class="workbench-body html-body">
      <HtmlTabPane :key="activeHtmlTab.id" :tab="activeHtmlTab" />
    </div>

    <div v-else-if="!session || state.homeRequested" class="no-session">
      <div class="empty-state">
        <div class="empty-inner">
          <div class="welcome-mark">
            <BrandLogo :size="60" />
          </div>
          <h2>{{ t('session.commandTeamTitle') }}</h2>
          <p>{{ t('session.commandTeamDesc') }}</p>
          <div class="row" style="justify-content: center; gap: 9px">
            <button class="btn primary lg" @click="openNew"><Icon name="plus" :size="16" /> {{ t('nav.newTask') }}</button>
            <button class="btn lg" @click="goConsole"><Icon name="activity" :size="16" /> {{ t('session.openConsole') }}</button>
          </div>
        </div>
      </div>
    </div>

    <div v-else class="workbench-body" :style="{ gridTemplateColumns: rightOpen ? `minmax(0, 1fr) 5px ${rightWidth}px` : 'minmax(0, 1fr)' }">
      <section class="main-column">
        <ChatTimeline />
        <div class="team-approval-wrap"><TeamApprovalCard /></div>
        <ApprovalCard />
        <Composer />
      </section>
      <template v-if="rightOpen">
        <div class="resizer" @mousedown.prevent="startResize" />
        <RightPanel @close="toggleRight" />
      </template>
    </div>

    <TerminalPanel
      v-if="termOpen && !activeHtmlTab"
      :height="termHeight"
      :workspace="session?.workspace || ''"
      @update:height="persistTerminalHeight"
      @close="setTerminalOpen(false)"
    />

    <div v-if="rightOpen && !activeHtmlTab" class="right-backdrop" @click="toggleRight" />

    <Teleport to="body">
      <div
        v-if="tabMenu.open"
        class="tab-context-menu"
        role="menu"
        :style="{ left: `${tabMenu.x}px`, top: `${tabMenu.y}px` }"
        @mousedown.stop
        @contextmenu.prevent
      >
        <button type="button" role="menuitem" @click="menuCloseCurrent">
          {{ t('session.closeCurrentTab') }}
        </button>
        <button type="button" role="menuitem" :disabled="tabs.length < 2" @click="menuCloseOthers">
          {{ t('session.closeOtherTabs', {}, '关闭其他对话框') }}
        </button>
        <button type="button" role="menuitem" :disabled="!tabMenuHasLeft" @click="menuCloseLeft">
          {{ t('session.closeTabsLeft') }}
        </button>
        <button type="button" role="menuitem" :disabled="!tabMenuHasRight" @click="menuCloseRight">
          {{ t('session.closeTabsRight') }}
        </button>
        <div class="menu-sep" />
        <button type="button" role="menuitem" class="menu-danger" @click="menuCloseAll">
          {{ t('session.closeAllTabs') }}
        </button>
      </div>
    </Teleport>
  </div>
</template>

<style scoped>
.workbench { display: flex; flex-direction: column; min-height: 0; height: 100%; }
.topbar { position: relative; z-index: 60; height: var(--topbar-h); flex: 0 0 var(--topbar-h); display: flex; align-items: center; gap: 10px; padding: 0 16px; border-bottom: 1px solid var(--line); background: color-mix(in srgb, var(--surface) 55%, transparent); backdrop-filter: blur(14px); }
.mobile-menu { display: none; }
.topbar-left { min-width: 0; display: flex; flex-direction: column; gap: 1px; }
.topbar-title-row { display: flex; align-items: center; gap: 8px; min-width: 0; }
.topbar-title { font-size: 13.5px; font-weight: 620; letter-spacing: -.01em; cursor: pointer; max-width: 380px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.topbar-title:hover { color: var(--agent, var(--brand)); }
.topbar-title.static { cursor: default; }
.topbar-title.static:hover { color: var(--ink); }
.html-tab-orb {
  flex: 0 0 28px;
  width: 28px;
  height: 28px;
  display: grid;
  place-items: center;
  border-radius: 9px;
  color: var(--brand);
  background: color-mix(in srgb, var(--brand) 14%, transparent);
}
.new-chat-btn {
  display: inline-grid;
  place-items: center;
  width: 20px;
  height: 20px;
  padding: 0;
  border-radius: 6px;
  border: 1px solid var(--line);
  background: var(--surface-2);
  color: var(--muted);
  flex: 0 0 auto;
  cursor: pointer;
  transition: color .14s var(--ease), border-color .14s var(--ease), background .14s var(--ease);
}
.new-chat-btn:hover { color: var(--ink); border-color: var(--brand-line); background: var(--surface-3); }
.topbar-meta { display: flex; align-items: center; gap: 6px; min-width: 0; }
.topbar-meta .badge { height: 18px; font-size: 9.5px; padding: 0 6px; }
.topbar-workspace { max-width: 280px; }
.topbar-actions { display: flex; align-items: center; gap: 6px; }
.session-tabs {
  flex: 0 0 auto; display: flex; align-items: center; gap: 6px;
  padding: 6px 16px; border-bottom: 1px solid var(--line);
  background: color-mix(in srgb, var(--surface) 70%, transparent);
  overflow-x: auto; overflow-y: hidden; scrollbar-width: thin;
}
.session-tabs::-webkit-scrollbar { height: 4px; }
.session-tabs::-webkit-scrollbar-thumb { background: var(--line-strong); border-radius: 999px; }
.new-tab-btn {
  position: sticky; right: 0; z-index: 2;
  display: inline-grid; place-items: center; flex: 0 0 auto;
  width: 28px; height: 28px; padding: 0; border-radius: 8px;
  border: 1px dashed var(--line-strong); background: var(--surface);
  color: var(--muted); cursor: pointer;
  box-shadow: -10px 0 12px color-mix(in srgb, var(--surface) 88%, transparent);
  transition: color .14s var(--ease), border-color .14s var(--ease), background .14s var(--ease);
}
.new-tab-btn:hover { color: var(--brand); border-color: var(--brand-line); background: var(--brand-soft); }
.new-tab-btn:focus-visible { outline: 2px solid var(--brand); outline-offset: 1px; }
.session-tab {
  display: inline-flex; align-items: center; gap: 7px; flex: 0 0 auto;
  max-width: 220px; height: 28px; padding: 0 8px 0 10px;
  border: 1px solid var(--line); border-radius: 8px; background: var(--surface-2);
  color: var(--muted); font-size: 11.5px; cursor: pointer;
  transition: background .15s var(--ease), border-color .15s var(--ease), color .15s var(--ease);
}
.session-tab:hover { background: var(--surface); border-color: var(--line-strong); color: var(--ink-2); }
.session-tab.active { background: var(--agent-soft, var(--brand-soft)); border-color: var(--agent-line, var(--brand-line)); color: var(--agent, var(--brand)); }
.session-tab .tab-title { max-width: 160px; }
.session-tab.active .tab-title { color: var(--ink); font-weight: 600; }
.session-tab .status-dot { flex: 0 0 5px; width: 5px; height: 5px; }
.html-tab .tab-html-ico {
  flex: 0 0 14px;
  width: 14px;
  height: 14px;
  display: grid;
  place-items: center;
  color: var(--brand);
}
.session-tab .tab-close { display: inline-grid; place-items: center; width: 16px; height: 16px; border-radius: 5px; color: var(--faint); opacity: .55; background: none; border: 0; padding: 0; font: inherit; cursor: pointer; }
.session-tab:hover .tab-close, .session-tab.active .tab-close { opacity: 1; }
.session-tab .tab-close:hover { background: color-mix(in srgb, var(--bad) 14%, transparent); color: var(--bad); }
.session-tab:focus-visible, .session-tab .tab-close:focus-visible { outline: 2px solid var(--brand); outline-offset: 1px; }
.session-tab.dragging { opacity: .4; }
.session-tab.drop-before { box-shadow: -2px 0 0 0 var(--brand); }
.session-tab.drop-after { box-shadow: 2px 0 0 0 var(--brand); }
.session-tab * { pointer-events: none; }
.session-tab .tab-close { pointer-events: auto; }
.tab-context-menu {
  position: fixed; z-index: 200; min-width: 180px; padding: 5px;
  display: flex; flex-direction: column; gap: 1px;
  background: var(--surface); border: 1px solid var(--line-strong);
  border-radius: 10px; box-shadow: var(--shadow-soft);
}
.tab-context-menu button {
  display: flex; align-items: center; width: 100%; height: 30px;
  padding: 0 9px; border: 0; border-radius: 6px;
  background: transparent; color: var(--ink-2);
  font: inherit; font-size: 12px; text-align: left; cursor: pointer;
}
.tab-context-menu button:hover:not(:disabled) { background: var(--surface-3); color: var(--ink); }
.tab-context-menu button:disabled { opacity: .38; cursor: default; }
.tab-context-menu .menu-danger:hover:not(:disabled) { background: color-mix(in srgb, var(--bad) 12%, transparent); color: var(--bad); }
.tab-context-menu .menu-sep { height: 1px; margin: 4px 6px; background: var(--line); }
.workbench-body { flex: 1; min-height: 0; display: grid; grid-template-rows: minmax(0, 1fr); }
.workbench-body.html-body { grid-template-columns: minmax(0, 1fr); overflow: hidden; }
.main-column { display: flex; flex-direction: column; min-width: 0; min-height: 0; }
.team-approval-wrap { flex: 0 0 auto; width: 100%; max-width: 948px; margin: 0 auto; padding: 0 24px; }
.resizer { width: 5px; cursor: col-resize; background: transparent; position: relative; z-index: 4; }
.resizer:hover { background: var(--brand-line); }
.no-session { flex: 1; min-height: 0; display: grid; place-items: center; }
.welcome-mark { display: flex; justify-content: center; margin-bottom: 18px; }
.welcome-mark .brand-logo { filter: drop-shadow(0 12px 26px color-mix(in srgb, var(--brand) 32%, transparent)); }
.topbar-left .brand-logo { filter: drop-shadow(0 4px 10px color-mix(in srgb, var(--brand) 26%, transparent)); }
.file-overlay { align-items: center; padding: 24px; }
.file-modal { width: min(1280px, calc(100vw - 48px)); height: min(880px, calc(100vh - 64px)); display: flex; flex-direction: column; background: var(--surface); border: 1px solid var(--line-strong); border-radius: 18px; box-shadow: var(--shadow-soft); overflow: hidden; animation: slide-up .2s var(--ease); }
.file-modal-head { display: flex; align-items: center; gap: 8px; padding: 11px 14px; border-bottom: 1px solid var(--line); }
.file-modal-body { flex: 1; min-height: 0; padding: 12px; }
.hide-sm { display: inline; }
.right-backdrop { display: none; }
@media (max-width: 960px) {
  .workbench-body { grid-template-columns: minmax(0, 1fr) !important; }
  .resizer { display: none; }
  .right-panel {
    position: fixed; top: 0; right: 0; bottom: 0;
    width: min(390px, 92vw); z-index: 78;
    background: var(--surface); box-shadow: var(--shadow-soft);
    border-left: 1px solid var(--line-strong);
  }
  .right-backdrop {
    display: block; position: fixed; inset: 0; z-index: 77;
    background: rgba(4, 6, 10, .5); backdrop-filter: blur(2px);
  }
  .mobile-menu { display: inline-grid; }
  .hide-sm { display: none; }
}
@media (max-width: 640px) {
  .team-approval-wrap { padding: 0 12px; }
  .topbar-meta { display: none; }
  .topbar-title { max-width: 46vw; }
  .session-tabs { padding: 6px 10px; }
  .session-tab { max-width: 168px; }
  .session-tab .tab-title { max-width: 112px; }
}
</style>
