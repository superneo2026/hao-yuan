<script setup>
import { computed, nextTick, onBeforeUnmount, onMounted, reactive, ref, watch } from 'vue'
import { useRouter } from 'vue-router'
import { api } from '../api/client'
import { currentSession, setIdeFocus, state, toast } from '../stores/app'
import { t } from '../i18n'
import Icon from '../components/Icon.vue'
import Modal from '../components/Modal.vue'
import TerminalPanel from '../components/TerminalPanel.vue'
import CodeEditor from './CodeEditor.vue'
import FileExplorer from './FileExplorer.vue'

const props = defineProps({
  workspace: { type: String, default: '' },
  mobile: { type: Boolean, default: false }
})

const router = useRouter()
const TABS_KEY = 'hy.ideTabs.v1'
const TERM_KEY = 'hy.ideTerminal.v1'
const TERM_HEIGHT_KEY = 'hy.ideTerminalHeight.v1'
const TERM_WIDTH_KEY = 'hy.ideTerminalWidth.v1'
const TERM_PLACEMENT_KEY = 'hy.ideTerminalPlacement.v1'
const WORKSPACE_KEY = 'hy.ideWorkspace.v1'

const storedWorkspace = ref(localStorage.getItem(WORKSPACE_KEY) || '')

const items = ref([])
const loadingTree = ref(false)
const tabs = ref([])
const activePath = ref('')
const explorerOpen = ref(!props.mobile)
const saving = ref(false)
const opening = new Set()
const termOpen = ref(localStorage.getItem(TERM_KEY) === '1')
const storedHeight = Number(localStorage.getItem(TERM_HEIGHT_KEY) || 260)
const termHeight = ref(Math.max(160, Math.min(storedHeight || 260, (typeof window !== 'undefined' ? window.innerHeight : 800) - 180)))
const termPlacement = ref(localStorage.getItem(TERM_PLACEMENT_KEY) === 'right' ? 'right' : 'bottom')
const storedWidth = Number(localStorage.getItem(TERM_WIDTH_KEY) || 460)
const termWidth = ref(
  Math.max(
    300,
    Math.min(storedWidth || 460, Math.max(320, (typeof window !== 'undefined' ? window.innerWidth : 1280) - 360))
  )
)
let termHeightSaveTimer = 0
let termWidthSaveTimer = 0
let initializedFor = ''

const workspaceRoot = computed(() =>
  (props.workspace || storedWorkspace.value || currentSession.value?.workspace || state.settings?.default_workspace || '').trim()
)
const focusMode = computed(() => Boolean(state.ideFocus))
const activeTab = computed(() => tabs.value.find((tab) => tab.path === activePath.value) || null)
const dirtyPaths = computed(() => tabs.value.filter((tab) => tab.dirty).map((tab) => tab.path))

function basename(path) {
  return String(path || '').split('/').pop() || path
}

function persistTabs() {
  try {
    localStorage.setItem(
      TABS_KEY,
      JSON.stringify({
        workspace: workspaceRoot.value,
        paths: tabs.value.map((tab) => tab.path),
        active: activePath.value
      })
    )
  } catch {
    /* ignore */
  }
}

function readPersistedTabs() {
  try {
    const raw = localStorage.getItem(TABS_KEY)
    if (!raw) return null
    const data = JSON.parse(raw)
    return data && data.workspace === workspaceRoot.value ? data : null
  } catch {
    return null
  }
}

async function loadTree() {
  if (!workspaceRoot.value) {
    items.value = []
    return
  }
  loadingTree.value = true
  try {
    const data = await api.tree(workspaceRoot.value, 6000)
    items.value = Array.isArray(data?.items) ? data.items : []
  } catch (error) {
    items.value = []
    toast(error?.message || t('ide.loadFailed'), 'bad')
  } finally {
    loadingTree.value = false
  }
}

async function openFile(path, { activate = true, silent = false } = {}) {
  if (!workspaceRoot.value || !path) return
  const existing = tabs.value.find((tab) => tab.path === path)
  if (existing) {
    if (activate) {
      activePath.value = path
      persistTabs()
    }
    if (props.mobile) explorerOpen.value = false
    return
  }
  if (opening.has(path)) return
  opening.add(path)
  try {
    const data = await api.file(workspaceRoot.value, path)
    const content = data?.content ?? ''
    const realPath = data?.path || path
    tabs.value.push({
      path: realPath,
      name: basename(realPath),
      content,
      saved: content,
      mtime: data?.mtime || 0,
      eol: data?.eol || '\n',
      editable: data?.editable !== false,
      truncated: Boolean(data?.truncated),
      encoding: data?.encoding || 'utf-8',
      dirty: false
    })
    if (activate) activePath.value = realPath
    if (props.mobile) explorerOpen.value = false
    persistTabs()
  } catch (error) {
    if (!silent) toast(error?.message || t('ide.loadFailed'), 'bad')
  } finally {
    opening.delete(path)
  }
}

async function restoreTabs() {
  const stored = readPersistedTabs()
  if (!stored || !Array.isArray(stored.paths) || !stored.paths.length) return
  for (const path of stored.paths.slice(0, 12)) {
    await openFile(path, { activate: false, silent: true })
  }
  if (stored.active && tabs.value.some((tab) => tab.path === stored.active)) {
    activePath.value = stored.active
  } else if (tabs.value.length) {
    activePath.value = tabs.value[0].path
  }
  persistTabs()
}

function activateTab(path) {
  activePath.value = path
  if (props.mobile) explorerOpen.value = false
  persistTabs()
}

function closeTab(path, event) {
  event?.stopPropagation()
  requestClosePaths([path])
}

const tabMenu = reactive({ open: false, x: 0, y: 0, path: '' })
const tabMenuIndex = computed(() => tabs.value.findIndex((tab) => tab.path === tabMenu.path))
const tabMenuHasCurrent = computed(() => tabMenuIndex.value >= 0)
const tabMenuHasLeft = computed(() => tabMenuIndex.value > 0)
const tabMenuHasRight = computed(
  () => tabMenuIndex.value >= 0 && tabMenuIndex.value < tabs.value.length - 1
)
const tabMenuHasOthers = computed(() => tabs.value.length > 1)

function openTabMenu(event, tab) {
  activePath.value = tab.path
  persistTabs()
  const width = 210
  const height = 228
  tabMenu.open = true
  tabMenu.path = tab.path
  tabMenu.x = Math.max(8, Math.min(event.clientX, window.innerWidth - width - 8))
  tabMenu.y = Math.max(8, Math.min(event.clientY, window.innerHeight - height - 8))
}

function closeTabMenu() {
  tabMenu.open = false
}

function onTabMenuGlobalDown(event) {
  if (!tabMenu.open) return
  if (event.target instanceof Element && event.target.closest('.ide-tab-menu')) return
  closeTabMenu()
}

function onTabMenuKey(event) {
  if (event.key === 'Escape') closeTabMenu()
}

function requestClosePaths(paths, focusPath = '') {
  const unique = [...new Set(paths)].filter((path) => tabs.value.some((tab) => tab.path === path))
  if (!unique.length) return
  const dirtyCount = tabs.value.filter((tab) => unique.includes(tab.path) && tab.dirty).length
  if (dirtyCount > 0) {
    dialog.kind = 'close-tabs'
    dialog.paths = unique
    dialog.focusPath = focusPath
    dialog.dirtyCount = dirtyCount
    dialog.error = ''
    dialog.open = true
    return
  }
  applyCloseTabs(unique, focusPath)
}

function applyCloseTabs(paths, focusPath = '') {
  const closing = new Set(paths)
  if (!closing.size) {
    closeDialog()
    return
  }
  const previousIndex = tabs.value.findIndex((tab) => tab.path === activePath.value)
  tabs.value = tabs.value.filter((tab) => !closing.has(tab.path))
  if (focusPath && tabs.value.some((tab) => tab.path === focusPath)) {
    activePath.value = focusPath
  } else if (!tabs.value.some((tab) => tab.path === activePath.value)) {
    if (!tabs.value.length) activePath.value = ''
    else {
      const nextIndex = Math.min(Math.max(previousIndex, 0), tabs.value.length - 1)
      activePath.value = tabs.value[nextIndex].path
    }
  }
  persistTabs()
  closeDialog()
}

function menuCloseCurrent() {
  const path = tabMenu.path
  closeTabMenu()
  requestClosePaths([path])
}

function menuCloseLeft() {
  const index = tabMenuIndex.value
  if (index <= 0) {
    closeTabMenu()
    return
  }
  const paths = tabs.value.slice(0, index).map((tab) => tab.path)
  closeTabMenu()
  requestClosePaths(paths)
}

function menuCloseRight() {
  const index = tabMenuIndex.value
  if (index < 0) {
    closeTabMenu()
    return
  }
  const paths = tabs.value.slice(index + 1).map((tab) => tab.path)
  closeTabMenu()
  requestClosePaths(paths)
}

function menuCloseOthers() {
  const path = tabMenu.path
  const paths = tabs.value.filter((tab) => tab.path !== path).map((tab) => tab.path)
  closeTabMenu()
  requestClosePaths(paths, path)
}

function menuCloseAll() {
  const paths = tabs.value.map((tab) => tab.path)
  closeTabMenu()
  requestClosePaths(paths)
}

function onEditorUpdate(path, content) {
  const tab = tabs.value.find((entry) => entry.path === path)
  if (!tab) return
  tab.content = content
  tab.dirty = content !== tab.saved
}

async function persistSave(tab, force) {
  try {
    const data = await api.saveFile({
      workspace: workspaceRoot.value,
      path: tab.path,
      content: tab.content,
      base_mtime: tab.mtime,
      eol: tab.eol,
      force
    })
    if (data?.mtime) tab.mtime = data.mtime
    tab.saved = tab.content
    tab.dirty = false
    toast(t('ide.saved'), 'good', 1200)
  } catch (error) {
    if (error?.code === 409 && !force) {
      if (window.confirm(t('ide.conflictForce'))) {
        await persistSave(tab, true)
        return
      }
      return
    }
    toast(error?.message || t('ide.saveFailed'), 'bad')
  }
}

async function saveTab(path) {
  const tab = tabs.value.find((entry) => entry.path === path)
  if (!tab || !tab.editable || saving.value) return
  saving.value = true
  try {
    await persistSave(tab, false)
  } finally {
    saving.value = false
  }
}

const dialog = reactive({
  open: false,
  kind: '',
  value: '',
  parent: '',
  target: '',
  targetType: '',
  paths: [],
  focusPath: '',
  dirtyCount: 0,
  error: ''
})
const dialogBusy = ref(false)
const dialogInput = ref(null)

function cleanRelative(value) {
  return String(value || '')
    .trim()
    .replace(/^\/+|\/+$/g, '')
    .split('/')
    .filter((part) => part && part !== '.')
    .join('/')
}

function dialogErrorText() {
  if (dialog.kind === 'delete' || dialog.kind === 'close-tabs') return ''
  const raw = String(dialog.value || '').trim()
  if (!raw) return t('ide.pathRequired')
  if (dialog.kind === 'workspace') {
    if (!raw.startsWith('/')) return t('ide.workspaceAbsolute')
    if (raw.split('/').some((part) => part === '..')) return t('ide.pathInvalid')
    return ''
  }
  if (raw.startsWith('/')) return t('ide.pathInvalid')
  if (raw.split('/').some((part) => part === '..')) return t('ide.pathInvalid')
  if (!cleanRelative(raw)) return t('ide.pathRequired')
  return ''
}

const dialogTitle = computed(() => {
  if (dialog.kind === 'create-file') return t('ide.newFile')
  if (dialog.kind === 'create-dir') return t('ide.newFolder')
  if (dialog.kind === 'rename') return t('ide.rename')
  if (dialog.kind === 'delete') return t('ide.delete')
  if (dialog.kind === 'close-tabs') return t('ide.closeFiles')
  return t('ide.switchWorkspace')
})

const dialogSubtitle = computed(() => {
  if (dialog.kind === 'rename' || dialog.kind === 'delete') return dialog.target
  if (dialog.kind === 'create-file' || dialog.kind === 'create-dir') return dialog.parent || t('ide.root')
  if (dialog.kind === 'workspace') return t('ide.workspacePrompt')
  return ''
})

const previewPath = computed(() => {
  if (dialog.kind !== 'create-file' && dialog.kind !== 'create-dir') return ''
  const name = cleanRelative(dialog.value)
  const base = cleanRelative(dialog.parent)
  if (!name) return base || t('ide.root')
  return base ? `${base}/${name}` : name
})

const dialogValid = computed(() => !dialogErrorText())

const liveDialogError = computed(() => {
  if (dialog.kind === 'delete' || dialog.kind === 'close-tabs') return ''
  if (!String(dialog.value || '').trim()) return ''
  return dialogErrorText()
})

const dialogConfirmLabel = computed(() => {
  if (dialog.kind === 'rename') return t('ide.rename')
  if (dialog.kind === 'delete') return t('ide.delete')
  if (dialog.kind === 'close-tabs') return t('ide.closeAction')
  if (dialog.kind === 'workspace') return t('ide.switchAction')
  return t('ide.create')
})

function openDialog(kind, options = {}) {
  dialog.kind = kind
  dialog.value = options.value || ''
  dialog.parent = options.parent || ''
  dialog.target = options.target || ''
  dialog.targetType = options.targetType || ''
  dialog.error = ''
  dialog.open = true
  nextTick(() => {
    const input = dialogInput.value
    if (!input) return
    input.focus()
    input.select()
  })
}

function closeDialog() {
  dialog.open = false
  dialog.error = ''
}

function requestCloseDialog() {
  if (dialogBusy.value) return
  closeDialog()
}

function onCreate({ kind, parent }) {
  openDialog(kind === 'dir' ? 'create-dir' : 'create-file', {
    parent,
    value: kind === 'dir' ? 'new-folder' : 'untitled.txt'
  })
}

function onRename(path) {
  openDialog('rename', { target: path, value: path })
}

function onDelete({ path, type }) {
  openDialog('delete', { target: path, targetType: type })
}

function chooseWorkspace() {
  openDialog('workspace', { value: workspaceRoot.value || '/' })
}

async function runCreate(path, kind) {
  dialogBusy.value = true
  dialog.error = ''
  try {
    await api.createPath({ workspace: workspaceRoot.value, path, kind })
    await loadTree()
    if (kind === 'file') await openFile(path)
    toast(kind === 'dir' ? t('ide.folderCreated') : t('ide.fileCreated'), 'good', 1400)
    closeDialog()
  } catch (error) {
    dialog.error = error?.message || t('ide.actionFailed')
  } finally {
    dialogBusy.value = false
  }
}

async function runRename(src, dst) {
  dialogBusy.value = true
  dialog.error = ''
  try {
    await api.movePath({ workspace: workspaceRoot.value, src, dst })
    for (const tab of tabs.value) {
      if (tab.path === src) {
        tab.path = dst
        tab.name = basename(dst)
      } else if (tab.path.startsWith(`${src}/`)) {
        tab.path = `${dst}${tab.path.slice(src.length)}`
        tab.name = basename(tab.path)
      }
    }
    if (activePath.value === src) activePath.value = dst
    await loadTree()
    persistTabs()
    toast(t('ide.renamed'), 'good', 1200)
    closeDialog()
  } catch (error) {
    dialog.error = error?.message || t('ide.actionFailed')
  } finally {
    dialogBusy.value = false
  }
}

async function runDelete(path, type) {
  dialogBusy.value = true
  dialog.error = ''
  try {
    await api.deletePath(workspaceRoot.value, path, type === 'dir')
    const prefix = `${path}/`
    tabs.value = tabs.value.filter((tab) => tab.path !== path && !tab.path.startsWith(prefix))
    if (!tabs.value.some((tab) => tab.path === activePath.value)) {
      activePath.value = tabs.value[0]?.path || ''
    }
    await loadTree()
    persistTabs()
    toast(t('ide.deleted'), 'good', 1200)
    closeDialog()
  } catch (error) {
    dialog.error = error?.message || t('ide.actionFailed')
  } finally {
    dialogBusy.value = false
  }
}

async function runWorkspace(path) {
  dialogBusy.value = true
  dialog.error = ''
  try {
    await api.tree(path, 5)
    storedWorkspace.value = path
    localStorage.setItem(WORKSPACE_KEY, path)
    initializedFor = ''
    await initForWorkspace()
    closeDialog()
  } catch (error) {
    dialog.error = error?.message || t('ide.loadFailed')
  } finally {
    dialogBusy.value = false
  }
}

async function confirmDialog() {
  if (dialogBusy.value) return
  if (dialog.kind === 'close-tabs') {
    applyCloseTabs(dialog.paths, dialog.focusPath)
    return
  }
  if (dialog.kind === 'delete') {
    await runDelete(dialog.target, dialog.targetType)
    return
  }
  const error = dialogErrorText()
  if (error) {
    dialog.error = error
    return
  }
  const raw = String(dialog.value || '').trim()
  if (dialog.kind === 'workspace') {
    await runWorkspace(raw)
    return
  }
  if (dialog.kind === 'rename') {
    const dst = cleanRelative(raw)
    if (!dst || dst === dialog.target) {
      closeDialog()
      return
    }
    await runRename(dialog.target, dst)
    return
  }
  const name = cleanRelative(raw)
  if (!name) {
    dialog.error = t('ide.pathRequired')
    return
  }
  const base = cleanRelative(dialog.parent)
  const path = base ? `${base}/${name}` : name
  await runCreate(path, dialog.kind === 'create-dir' ? 'dir' : 'file')
}

function toggleExplorer() {
  explorerOpen.value = !explorerOpen.value
}

function toggleFocus() {
  setIdeFocus(!focusMode.value)
}

function setTerminalOpen(open) {
  termOpen.value = open
  localStorage.setItem(TERM_KEY, open ? '1' : '0')
}

function toggleTerminal() {
  setTerminalOpen(!termOpen.value)
}

function persistTermHeight(value) {
  termHeight.value = value
  clearTimeout(termHeightSaveTimer)
  termHeightSaveTimer = setTimeout(() => {
    localStorage.setItem(TERM_HEIGHT_KEY, String(termHeight.value))
  }, 180)
}

function persistTermWidth(value) {
  termWidth.value = value
  clearTimeout(termWidthSaveTimer)
  termWidthSaveTimer = setTimeout(() => {
    localStorage.setItem(TERM_WIDTH_KEY, String(termWidth.value))
  }, 180)
}

function setTermPlacement(value) {
  termPlacement.value = value === 'right' ? 'right' : 'bottom'
  localStorage.setItem(TERM_PLACEMENT_KEY, termPlacement.value)
}

function goTerminal() {
  router.push('/m/terminal')
}

function goSettings() {
  router.push(props.mobile ? '/m/settings' : '/settings')
}

function onTerminalShortcut(event) {
  if (props.mobile) return
  const meta = event.metaKey || event.ctrlKey
  if (meta && event.key === '`') {
    event.preventDefault()
    toggleTerminal()
  }
}

function onBeforeUnload(event) {
  if (!tabs.value.some((tab) => tab.dirty)) return
  event.preventDefault()
  event.returnValue = ''
}

async function initForWorkspace() {
  const root = workspaceRoot.value
  if (!root || initializedFor === root) return
  initializedFor = root
  tabs.value = []
  activePath.value = ''
  await loadTree()
  await restoreTabs()
}

watch(workspaceRoot, () => {
  initForWorkspace()
})

onMounted(() => {
  setIdeFocus(false)
  initForWorkspace()
  window.addEventListener('keydown', onTerminalShortcut)
  window.addEventListener('hy:toggle-terminal', toggleTerminal)
  window.addEventListener('beforeunload', onBeforeUnload)
  window.addEventListener('mousedown', onTabMenuGlobalDown)
  window.addEventListener('keydown', onTabMenuKey)
  window.addEventListener('scroll', closeTabMenu, true)
  window.addEventListener('resize', closeTabMenu)
})

onBeforeUnmount(() => {
  setIdeFocus(false)
  window.removeEventListener('keydown', onTerminalShortcut)
  window.removeEventListener('hy:toggle-terminal', toggleTerminal)
  window.removeEventListener('beforeunload', onBeforeUnload)
  window.removeEventListener('mousedown', onTabMenuGlobalDown)
  window.removeEventListener('keydown', onTabMenuKey)
  window.removeEventListener('scroll', closeTabMenu, true)
  window.removeEventListener('resize', closeTabMenu)
  clearTimeout(termHeightSaveTimer)
  clearTimeout(termWidthSaveTimer)
})
</script>

<template>
  <section class="ide" :class="{ mobile, focus: focusMode }">
    <header class="ide-toolbar">
      <button type="button" class="ide-btn" :class="{ active: explorerOpen }" :title="t('ide.explorer')" @click="toggleExplorer">
        <Icon name="menu" :size="mobile ? 18 : 16" />
      </button>
      <button type="button" class="ide-workspace mono" :title="t('ide.switchWorkspace')" @click="chooseWorkspace">
        <span class="ide-workspace-dot" />
        <span class="truncate">{{ workspaceRoot || t('ide.noWorkspace') }}</span>
        <Icon name="chevron-down" :size="11" class="ide-workspace-caret" />
      </button>
      <div class="spacer" />
      <span v-if="activeTab?.dirty" class="ide-dirty">{{ t('ide.unsaved') }}</span>
      <button
        type="button"
        class="ide-btn"
        :disabled="!activeTab || !activeTab.dirty || saving || activeTab.editable === false"
        :title="t('ide.save')"
        @click="saveTab(activePath)"
      >
        <Icon name="check" :size="16" />
      </button>
      <button v-if="!mobile" type="button" class="ide-btn" :class="{ active: termOpen }" :title="t('ide.terminal')" @click="toggleTerminal">
        <Icon name="terminal" :size="16" />
      </button>
      <button v-if="!mobile" type="button" class="ide-btn" :class="{ active: focusMode }" :title="focusMode ? t('ide.restore') : t('ide.maximize')" @click="toggleFocus">
        <Icon :name="focusMode ? 'minimize' : 'maximize'" :size="16" />
      </button>
      <button v-else type="button" class="ide-btn" :title="t('ide.terminal')" @click="goTerminal">
        <Icon name="terminal" :size="18" />
      </button>
      <button type="button" class="ide-btn" :title="t('ide.refresh')" @click="loadTree">
        <Icon name="refresh" :size="16" />
      </button>
    </header>

    <div v-if="!workspaceRoot" class="ide-empty">
      <span class="ide-empty-icon"><Icon name="folder" :size="24" /></span>
      <b>{{ t('ide.noWorkspace') }}</b>
      <p>{{ t('ide.noWorkspaceDesc') }}</p>
      <button type="button" class="btn primary sm" @click="goSettings">{{ t('ide.openWorkspace') }}</button>
    </div>

    <template v-else>
      <div class="ide-content" :class="`term-${termPlacement}`">
      <div class="ide-body">
        <aside v-if="!mobile && explorerOpen" class="ide-explorer">
          <FileExplorer
            :items="items"
            :selected="activePath"
            :dirty-paths="dirtyPaths"
            :loading="loadingTree"
            @open="openFile"
            @create="onCreate"
            @rename="onRename"
            @delete="onDelete"
            @refresh="loadTree"
          />
        </aside>

        <div v-if="mobile && explorerOpen" class="ide-drawer-backdrop" @click="explorerOpen = false" />
        <aside v-if="mobile && explorerOpen" class="ide-explorer ide-drawer">
          <FileExplorer
            :items="items"
            :selected="activePath"
            :dirty-paths="dirtyPaths"
            :loading="loadingTree"
            @open="openFile"
            @create="onCreate"
            @rename="onRename"
            @delete="onDelete"
            @refresh="loadTree"
          />
        </aside>

        <section class="ide-main">
          <div v-if="tabs.length" class="ide-tabs">
            <div
              v-for="tab in tabs"
              :key="tab.path"
              class="ide-tab"
              :class="{ active: tab.path === activePath }"
              :title="tab.path"
              @click="activateTab(tab.path)"
              @contextmenu.prevent="openTabMenu($event, tab)"
            >
              <span v-if="tab.dirty" class="ide-tab-dot" />
              <span class="truncate">{{ tab.name }}</span>
              <button type="button" class="ide-tab-close" :title="t('ide.closeTab')" @click="closeTab(tab.path, $event)">
                <Icon name="close" :size="10" />
              </button>
            </div>
          </div>

          <div class="ide-editor-area">
            <div v-if="!tabs.length" class="ide-editor-empty">
              <span class="ide-empty-icon"><Icon name="code" :size="22" /></span>
              <b>{{ t('ide.noOpen') }}</b>
              <p>{{ t('ide.noOpenDesc') }}</p>
            </div>
            <template v-else>
              <div v-if="activeTab && activeTab.editable === false" class="ide-readonly">
                <Icon name="shield" :size="14" />
                <span>{{ activeTab.encoding === 'non-utf8' ? t('ide.nonUtf8') : t('ide.truncatedReadonly') }}</span>
              </div>
              <div class="ide-editors">
                <CodeEditor
                  v-for="tab in tabs"
                  v-show="tab.path === activePath"
                  :key="tab.path"
                  :tab="tab"
                  :active="tab.path === activePath"
                  :theme="state.theme"
                  @update="onEditorUpdate"
                  @save="saveTab"
                />
              </div>
            </template>
          </div>
        </section>
      </div>

      <TerminalPanel
        v-if="!mobile && termOpen"
        dockable
        :height="termHeight"
        :width="termWidth"
        :placement="termPlacement"
        :workspace="workspaceRoot"
        @update:height="persistTermHeight"
        @update:width="persistTermWidth"
        @update:placement="setTermPlacement"
        @close="setTerminalOpen(false)"
      />
      </div>
    </template>

    <Modal
      v-if="dialog.open"
      :title="dialogTitle"
      :subtitle="dialogSubtitle"
      width="min(480px, calc(100vw - 24px))"
      @close="requestCloseDialog"
    >
      <div class="ide-dialog">
        <template v-if="dialog.kind === 'delete' || dialog.kind === 'close-tabs'">
          <div class="ide-dialog-warning">
            <Icon :name="dialog.kind === 'delete' ? 'trash' : 'close'" :size="17" />
            <div>
              <b v-if="dialog.kind === 'delete'" class="mono">{{ dialog.target }}</b>
              <b v-else>{{ t('ide.closeDirtyMany', { count: dialog.dirtyCount }) }}</b>
              <p>{{ dialog.kind === 'delete' ? t('ide.deleteWarn') : t('ide.closeDirtyHint') }}</p>
            </div>
          </div>
        </template>
        <template v-else>
          <label class="ide-dialog-label" for="ide-dialog-input">
            {{ dialog.kind === 'workspace' ? t('ide.workspacePath') : dialog.kind === 'rename' ? t('ide.renamePrompt') : t('ide.name') }}
          </label>
          <input
            id="ide-dialog-input"
            ref="dialogInput"
            v-model="dialog.value"
            class="ide-dialog-input mono"
            :placeholder="dialog.kind === 'workspace' ? '/root/hao-yuan' : dialog.kind === 'rename' ? 'src/new-name.js' : dialog.kind === 'create-dir' ? 'components' : 'src/utils.js'"
            spellcheck="false"
            autocomplete="off"
            @keydown.enter.prevent="confirmDialog"
            @keydown.esc.prevent="requestCloseDialog"
          />
          <div v-if="dialog.kind === 'create-file' || dialog.kind === 'create-dir'" class="ide-dialog-preview">
            <span>{{ t('ide.finalPath') }}</span>
            <code class="mono truncate">{{ previewPath }}</code>
          </div>
        </template>
        <p v-if="dialog.error || liveDialogError" class="ide-dialog-error">{{ dialog.error || liveDialogError }}</p>
      </div>
      <template #footer>
        <button type="button" class="btn" :disabled="dialogBusy" @click="requestCloseDialog">
          {{ t('common.cancel') }}
        </button>
        <button
          type="button"
          class="btn"
          :class="dialog.kind === 'delete' || dialog.kind === 'close-tabs' ? 'danger' : 'primary'"
          :disabled="dialogBusy || !dialogValid"
          @click="confirmDialog"
        >
          {{ dialogBusy ? t('ide.working') : dialogConfirmLabel }}
        </button>
      </template>
    </Modal>

    <Teleport to="body">
      <div
        v-if="tabMenu.open"
        class="ide-tab-menu"
        :style="{ left: `${tabMenu.x}px`, top: `${tabMenu.y}px` }"
        @mousedown.stop
        @contextmenu.prevent
      >
        <button type="button" :disabled="!tabMenuHasCurrent" @click="menuCloseCurrent">
          {{ t('ide.closeCurrent') }}
        </button>
        <button type="button" :disabled="!tabMenuHasLeft" @click="menuCloseLeft">
          {{ t('ide.closeLeft') }}
        </button>
        <button type="button" :disabled="!tabMenuHasRight" @click="menuCloseRight">
          {{ t('ide.closeRight') }}
        </button>
        <div class="menu-sep" />
        <button type="button" :disabled="!tabMenuHasOthers" @click="menuCloseOthers">
          {{ t('ide.closeOthers') }}
        </button>
        <div class="menu-sep" />
        <button type="button" class="danger" :disabled="!tabs.length" @click="menuCloseAll">
          {{ t('ide.closeAll') }}
        </button>
      </div>
    </Teleport>
  </section>
</template>

<style scoped>
.ide { flex: 1; min-height: 0; display: flex; flex-direction: column; background: var(--bg); }
.ide-toolbar {
  flex: 0 0 auto; display: flex; align-items: center; gap: 6px; height: 40px;
  padding: 0 10px; border-bottom: 1px solid var(--line);
  background: color-mix(in srgb, var(--surface) 72%, transparent);
  backdrop-filter: blur(14px);
}
.ide-workspace {
  display: inline-flex; align-items: center; gap: 6px; min-width: 0; max-width: 46%;
  height: 26px; padding: 0 7px; border: 1px solid transparent; border-radius: 7px;
  background: transparent; color: var(--muted); font: inherit; font-size: 11px;
  text-align: left; cursor: pointer;
  transition: color .14s var(--ease), border-color .14s var(--ease), background .14s var(--ease);
}
.ide-workspace:hover { color: var(--ink); border-color: var(--line); background: var(--surface-2); }
.ide-workspace > .truncate { min-width: 0; flex: 1; }
.ide-workspace-dot { width: 6px; height: 6px; flex: 0 0 6px; border-radius: 50%; background: var(--good); }
.ide-workspace-caret { flex: 0 0 auto; color: var(--faint); }
.ide-btn {
  display: inline-grid; place-items: center; width: 30px; height: 30px; padding: 0;
  border: 1px solid transparent; border-radius: 8px; background: transparent; color: var(--muted);
  transition: color .14s var(--ease), background .14s var(--ease), border-color .14s var(--ease);
}
.ide-btn:hover:not(:disabled) { color: var(--ink); background: var(--surface-3); border-color: var(--line); }
.ide-btn.active { color: var(--brand); background: var(--brand-soft); border-color: var(--brand-line); }
.ide-btn:disabled { opacity: .38; cursor: default; }
.ide-dirty {
  height: 20px; padding: 0 8px; display: inline-flex; align-items: center; border-radius: 999px;
  border: 1px solid color-mix(in srgb, var(--warn) 34%, var(--line)); background: var(--warn-soft);
  color: var(--warn); font-size: 10px; font-weight: 600;
}
.ide-content { flex: 1; min-height: 0; min-width: 0; display: flex; }
.ide-content.term-bottom { flex-direction: column; }
.ide-content.term-right { flex-direction: row; }
.ide-body { flex: 1; min-height: 0; min-width: 0; display: flex; }
.ide-explorer {
  flex: 0 0 auto; width: 250px; min-height: 0; border-right: 1px solid var(--line);
  background: var(--surface);
}
.ide-main { flex: 1; min-width: 0; min-height: 0; display: flex; flex-direction: column; background: var(--surface); }
.ide-tabs {
  flex: 0 0 auto; display: flex; align-items: stretch; gap: 2px; min-height: 36px;
  padding: 3px 6px 0; border-bottom: 1px solid var(--line); overflow-x: auto; overflow-y: hidden;
  background: color-mix(in srgb, var(--surface-2) 60%, transparent); scrollbar-width: thin;
}
.ide-tabs::-webkit-scrollbar { height: 3px; }
.ide-tab {
  display: inline-flex; align-items: center; gap: 6px; flex: 0 0 auto; max-width: 220px;
  height: 32px; padding: 0 7px 0 11px; border: 1px solid transparent; border-bottom: 0;
  border-radius: 8px 8px 0 0; color: var(--muted); font-size: 11.5px; cursor: pointer;
  transition: background .14s var(--ease), color .14s var(--ease), border-color .14s var(--ease);
}
.ide-tab:hover { background: color-mix(in srgb, var(--surface-3) 60%, transparent); color: var(--ink-2); }
.ide-tab.active { background: var(--surface); border-color: var(--line); color: var(--ink); }
.ide-tab span.truncate { max-width: 160px; }
.ide-tab-dot { width: 6px; height: 6px; flex: 0 0 6px; border-radius: 50%; background: var(--warn); }
.ide-tab-close {
  display: inline-grid; place-items: center; width: 16px; height: 16px; padding: 0;
  border: 0; border-radius: 5px; background: transparent; color: var(--faint); opacity: 0; cursor: pointer;
}
.ide-tab:hover .ide-tab-close, .ide-tab.active .ide-tab-close { opacity: .85; }
.ide-tab-close:hover { background: color-mix(in srgb, var(--bad) 14%, transparent); color: var(--bad); opacity: 1; }
.ide-editor-area { flex: 1; min-height: 0; display: flex; flex-direction: column; background: var(--surface); }
.ide-editors { flex: 1; min-height: 0; position: relative; }
.ide-editors :deep(.code-editor) { position: absolute; inset: 0; }
.ide-readonly {
  flex: 0 0 auto; display: flex; align-items: center; gap: 7px; padding: 8px 12px;
  border-bottom: 1px solid color-mix(in srgb, var(--warn) 30%, var(--line));
  background: var(--warn-soft); color: var(--warn); font-size: 11.5px;
}
.ide-editor-empty, .ide-empty {
  flex: 1; min-height: 0; display: flex; flex-direction: column; align-items: center; justify-content: center;
  gap: 8px; padding: 30px; text-align: center; color: var(--muted);
  background:
    radial-gradient(520px 260px at 50% 0%, color-mix(in srgb, var(--brand) 7%, transparent), transparent 70%),
    var(--surface);
}
.ide-empty b, .ide-editor-empty b { color: var(--ink); font-size: 15px; letter-spacing: -.02em; }
.ide-empty p, .ide-editor-empty p { margin: 0 0 4px; max-width: 380px; font-size: 12.5px; line-height: 1.65; }
.ide-empty-icon {
  display: grid; place-items: center; width: 48px; height: 48px; border-radius: 14px;
  color: var(--brand); background: var(--brand-soft); border: 1px solid var(--brand-line);
}
.ide-drawer-backdrop { position: fixed; inset: 0; z-index: 77; background: rgba(4, 6, 10, .45); backdrop-filter: blur(2px); }
.ide-drawer {
  position: fixed; top: 0; left: 0; bottom: 0; width: min(86vw, 340px); z-index: 78;
  border-right: 1px solid var(--line-strong); box-shadow: var(--shadow-soft);
}
.ide-dialog { display: flex; flex-direction: column; gap: 9px; }
.ide-dialog-label { font-size: 11.5px; font-weight: 600; color: var(--muted); }
.ide-dialog-input {
  height: 40px; padding: 0 12px; border-radius: 9px; border: 1px solid var(--line-strong);
  background: var(--surface-2); color: var(--ink); font-size: 13px; outline: none;
  transition: border-color .14s var(--ease), background .14s var(--ease), box-shadow .14s var(--ease);
}
.ide-dialog-input:focus { border-color: var(--brand-line); background: var(--surface); box-shadow: 0 0 0 3px var(--brand-soft); }
.ide-dialog-preview {
  display: flex; align-items: center; gap: 8px; padding: 8px 10px;
  border: 1px dashed var(--line); border-radius: 8px; background: var(--surface-2);
  font-size: 11px; color: var(--muted);
}
.ide-dialog-preview code { min-width: 0; color: var(--ink-2); font-size: 11.5px; }
.ide-dialog-error { margin: 0; color: var(--bad); font-size: 12px; }
.ide-dialog-warning {
  display: flex; align-items: flex-start; gap: 10px; padding: 12px;
  border: 1px solid color-mix(in srgb, var(--bad) 30%, var(--line));
  border-radius: 10px; background: var(--bad-soft);
}
.ide-dialog-warning :deep(svg) { flex: 0 0 auto; margin-top: 1px; color: var(--bad); }
.ide-dialog-warning b { display: block; color: var(--ink); font-size: 12.5px; word-break: break-all; }
.ide-dialog-warning p { margin: 4px 0 0; color: var(--muted); font-size: 12px; }

.ide-tab-menu {
  position: fixed;
  z-index: 200;
  min-width: 196px;
  padding: 5px;
  display: flex;
  flex-direction: column;
  gap: 1px;
  background: var(--surface);
  border: 1px solid var(--line-strong);
  border-radius: 10px;
  box-shadow: var(--shadow-soft);
}
.ide-tab-menu button {
  display: flex;
  align-items: center;
  width: 100%;
  height: 30px;
  padding: 0 9px;
  border: 0;
  border-radius: 6px;
  background: transparent;
  color: var(--ink-2);
  font: inherit;
  font-size: 12px;
  text-align: left;
  cursor: pointer;
}
.ide-tab-menu button:hover:not(:disabled) { background: var(--surface-3); color: var(--ink); }
.ide-tab-menu button:disabled { opacity: .38; cursor: default; }
.ide-tab-menu button.danger:hover:not(:disabled) { background: color-mix(in srgb, var(--bad) 12%, transparent); color: var(--bad); }
.ide-tab-menu .menu-sep { height: 1px; margin: 4px 6px; background: var(--line); }

@media (max-width: 900px) {
  .ide-explorer:not(.ide-drawer) { width: 210px; }
}
</style>
