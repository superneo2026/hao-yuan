<script setup>
import { computed, onBeforeUnmount, onMounted, reactive, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { api } from '../api/client'
import { toast } from '../stores/app'
import { useKnowledge } from '../knowledge/store.js'
import { copyText } from '../knowledge/utils.js'
import KbIcon from '../components/KbIcon.vue'
import KnowledgeTree from '../components/knowledge/KnowledgeTree.vue'
import KnowledgeDoc from '../components/knowledge/KnowledgeDoc.vue'
import KnowledgeBase from '../components/knowledge/KnowledgeBase.vue'
import TrashModal from '../components/knowledge/TrashModal.vue'
import FolderModal from '../components/knowledge/FolderModal.vue'
import BaseModal from '../components/knowledge/BaseModal.vue'
import '../knowledge/ui.css'

const route = useRoute()
const router = useRouter()
const { state, loadBases, loadTree, setExpanded, createDoc, createFolder, saveBase } = useKnowledge()

const PANEL_KEY = 'hy.kb.panelOpen'
const MODE_KEY = 'hy.kb.treeMode'

function readPref(key, fallback) {
  try {
    const value = localStorage.getItem(key)
    return value === null ? fallback : value === '1'
  } catch {
    return fallback
  }
}

function writePref(key, value) {
  try {
    localStorage.setItem(key, value ? '1' : '0')
  } catch {
    /* storage is best-effort */
  }
}

const isMobile = ref(false)
const panelOpen = ref(readPref(PANEL_KEY, true))
const mobileTreeOpen = ref(false)
const treeMode = ref(readPref(MODE_KEY, true) ? 'tree' : 'outline')
const docRef = ref(null)
const baseRef = ref(null)
const docMeta = ref({ title: '', baseId: '' })
const headings = ref([])
const activeHeading = ref('')
const stats = ref(null)
const trashOpen = ref(false)
const baseModalOpen = ref(false)
const folderModal = reactive({ open: false, baseId: '', folder: null })
const importInput = ref(null)
const importBaseId = ref('')

const isStandalone = computed(() => route.name === 'knowledge-standalone')
const isDoc = computed(() => route.name === 'knowledge-doc')
const docId = computed(() => (isDoc.value ? String(route.params.docId || '') : ''))
const baseId = computed(() => {
  if (isDoc.value) return docMeta.value.baseId || ''
  if (isStandalone.value) return ''
  return String(route.params.baseId || '')
})
const panelVisible = computed(() => (isMobile.value ? mobileTreeOpen.value : panelOpen.value))

function syncViewport() {
  isMobile.value = window.innerWidth <= 860
}

function togglePanel() {
  if (isMobile.value) {
    mobileTreeOpen.value = !mobileTreeOpen.value
    return
  }
  panelOpen.value = !panelOpen.value
  writePref(PANEL_KEY, panelOpen.value)
}

function expandPanel() {
  panelOpen.value = true
  writePref(PANEL_KEY, true)
}

function setTreeMode(mode) {
  treeMode.value = mode
  writePref(MODE_KEY, mode === 'tree')
}

function openDoc(id) {
  mobileTreeOpen.value = false
  if (!id) return
  router.push({ name: 'knowledge-doc', params: { docId: id } })
}

function openBase(id) {
  mobileTreeOpen.value = false
  if (id === '' || id === null || id === undefined) {
    router.push({ name: 'knowledge-standalone' })
    return
  }
  router.push({ name: 'knowledge-base', params: { baseId: id } })
}

async function onCreateDoc(payload = {}) {
  const target = payload.baseId !== undefined ? payload.baseId : (isStandalone.value ? '' : baseId.value || state.bases[0]?.id || '')
  try {
    const created = await createDoc(target, { parent_doc_id: payload.parentDocId || '', folder_id: payload.folderId || '' })
    mobileTreeOpen.value = false
    if (created?.id) openDoc(created.id)
  } catch (error) {
    toast(error.message || '创建失败', 'bad', 4000)
  }
}

function openFolderModal(payload = {}) {
  folderModal.baseId = payload.baseId || baseId.value
  folderModal.folder = null
  folderModal.open = true
}

async function saveFolder(payload) {
  folderModal.open = false
  try {
    if (payload.id) await api.updateKnowledgeFolder(payload.id, { name: payload.name })
    else await createFolder(folderModal.baseId, { name: payload.name })
    toast(payload.id ? '已重命名' : '文件夹已创建', 'good', 1600)
  } catch (error) {
    toast(error.message || '保存失败', 'bad', 4000)
  }
}

async function saveBaseModal(payload) {
  baseModalOpen.value = false
  try {
    const saved = await saveBase(payload)
    toast(payload.id ? '已保存' : '知识库已创建', 'good', 1600)
    if (!payload.id && saved?.id) openBase(saved.id)
  } catch (error) {
    toast(error.message || '保存失败', 'bad', 4000)
  }
}

async function shareBase() {
  const link = `${window.location.origin}${window.location.pathname}#/knowledge/base/${encodeURIComponent(baseId.value)}`
  toast((await copyText(link)) ? '知识库链接已复制' : '复制失败', 'good', 1600)
}

async function copyDocLink(id) {
  const link = `${window.location.origin}${window.location.pathname}#/knowledge/doc/${encodeURIComponent(id)}`
  toast((await copyText(link)) ? '文档链接已复制' : '复制失败', 'good', 1600)
}

function startImport() {
  importBaseId.value = baseId.value || ''
  importInput.value?.click()
}

async function onImportFile(event) {
  const file = event.target.files?.[0]
  event.target.value = ''
  if (!file || importBaseId.value === null || importBaseId.value === undefined) return
  try {
    const created = await api.addKnowledgeDocFile(importBaseId.value, file)
    await loadTree(importBaseId.value, true)
    toast('文件已导入', 'good', 1800)
    if (created?.id) openDoc(created.id)
  } catch (error) {
    toast(error.message || '导入失败', 'bad', 5000)
  }
}

async function refreshTrees() {
  await loadBases(true)
  for (const base of state.bases) await loadTree(base.id, true)
  if (Object.prototype.hasOwnProperty.call(state.trees, '')) await loadTree('', true)
}

function onDocMoved(id) {
  if (id && id === docId.value) docRef.value?.load?.(id)
}

function onKeydown(event) {
  if ((event.metaKey || event.ctrlKey) && event.key === '\\') {
    event.preventDefault()
    togglePanel()
  }
}

onMounted(async () => {
  syncViewport()
  window.addEventListener('resize', syncViewport)
  window.addEventListener('keydown', onKeydown)
  await loadBases()
  if (state.bases[0]) await loadTree(state.bases[0].id)
  api
    .knowledgeStats()
    .then((res) => {
      stats.value = res
    })
    .catch(() => {})
})

onBeforeUnmount(() => {
  window.removeEventListener('resize', syncViewport)
  window.removeEventListener('keydown', onKeydown)
})
</script>

<template>
  <div class="kws" :class="{ 'panel-closed': !panelVisible, mobile: isMobile }">
    <div v-if="isMobile && mobileTreeOpen" class="kws-scrim" @click="mobileTreeOpen = false"></div>

    <div class="kws-tree" :class="{ open: mobileTreeOpen }">
      <KnowledgeTree
        :base-id="baseId"
        :doc-id="docId"
        :mode="treeMode"
        :headings="headings"
        :active-heading="activeHeading"
        :doc-title="docMeta.title"
        :stats="stats"
        @open-base="openBase"
        @open-doc="openDoc"
        @open-folder="(row) => setExpanded(row.id, true)"
        @switch-base="openBase"
        @go-home="router.push('/knowledge')"
        @toggle-panel="togglePanel"
        @mode-change="setTreeMode"
        @open-trash="trashOpen = true"
        @share-base="shareBase"
        @copy-link="copyDocLink"
        @heading-click="(id) => docRef?.scrollToHeading(id)"
        @create-doc="onCreateDoc"
        @create-folder="openFolderModal"
        @doc-moved="onDocMoved"
        @error="(error) => toast(error?.message || '操作失败', 'bad', 4000)"
      />
    </div>

    <main class="kws-main">
      <button
        v-if="!isMobile && !panelOpen"
        type="button"
        class="kws-expand-fab"
        title="展开目录 (Ctrl+\)"
        aria-label="展开目录"
        @click="expandPanel"
      >
        <KbIcon name="sidebar-in" :size="16" />
        <span>展开目录</span>
      </button>
      <KnowledgeDoc
        v-if="isDoc"
        ref="docRef"
        :doc-id="docId"
        :panel-open="panelVisible"
        @toggle-panel="togglePanel"
        @meta="(value) => (docMeta = value)"
        @headings="(value) => (headings = value)"
        @active-heading="(value) => (activeHeading = value)"
      />
      <KnowledgeBase
        v-else
        ref="baseRef"
        :base-id="baseId"
        :panel-open="panelVisible"
        :stats="stats"
        @toggle-panel="togglePanel"
        @meta="(value) => (docMeta = value)"
        @create-folder="openFolderModal"
        @import="startImport"
        @changed="refreshTrees"
      />
    </main>

    <TrashModal v-if="trashOpen" @close="trashOpen = false" @changed="refreshTrees" />
    <FolderModal v-if="folderModal.open" :folder="folderModal.folder" @close="folderModal.open = false" @save="saveFolder" />
    <BaseModal v-if="baseModalOpen" :color-index="state.bases.length" @close="baseModalOpen = false" @save="saveBaseModal" />
    <input
      ref="importInput"
      type="file"
      hidden
      accept=".txt,.md,.markdown,.pdf,.docx,.html,.htm,.json,.csv,.log,.xml,.yaml,.yml,text/*,application/pdf"
      @change="onImportFile"
    />
  </div>
</template>

<style scoped>
.kws { position: relative; flex: 1; min-width: 0; min-height: 0; display: flex; background: var(--kb-bg); color: var(--kb-ink); }
.kws-tree { flex: 0 0 auto; display: flex; min-height: 0; width: 280px; overflow: hidden; transition: width .22s ease, opacity .18s ease; }
.kws-main { position: relative; flex: 1; min-width: 0; min-height: 0; display: flex; flex-direction: column; }
.kws-scrim { position: fixed; inset: 0; z-index: 60; background: rgba(31, 35, 41, .38); backdrop-filter: blur(2px); }
.kws-expand-fab {
  position: absolute;
  top: 68px;
  left: 14px;
  z-index: 30;
  display: inline-flex;
  align-items: center;
  gap: 7px;
  height: 34px;
  padding: 0 12px 0 9px;
  border: 1px solid var(--kb-line);
  border-radius: 99px;
  background: var(--kb-bg);
  color: var(--kb-ink-2);
  font-size: 12.5px;
  font-weight: 550;
  cursor: pointer;
  box-shadow: var(--kb-shadow);
  animation: kws-fab-in .18s ease-out;
  transition: color .14s, border-color .14s, box-shadow .14s, transform .12s;
}
.kws-expand-fab:hover { color: var(--kb-blue); border-color: var(--kb-blue-line); box-shadow: var(--kb-shadow-lg); transform: translateY(-1px); }
.kws-expand-fab:active { transform: translateY(0); }
@keyframes kws-fab-in {
  from { opacity: 0; transform: translateX(-6px); }
  to { opacity: 1; transform: none; }
}

@media (min-width: 861px) {
  .kws.panel-closed .kws-tree { width: 0; opacity: 0; pointer-events: none; }
}
.kws.mobile .kws-tree {
  position: fixed;
  inset: 0 auto 0 0;
  z-index: 70;
  width: 280px;
  transform: translateX(-100%);
  transition: transform .22s ease;
  box-shadow: var(--kb-shadow-lg);
}
.kws.mobile .kws-tree.open { transform: translateX(0); }

@media print {
  .kws-tree,
  .kws-scrim { display: none !important; }
  .kws-main :deep(.kwh),
  .kws-main :deep(.kdoc-float),
  .kws-main :deep(.kfind),
  .kws-main :deep(.kpanel) { display: none !important; }
  .kws-main :deep(.kdoc-scroll),
  .kws-main :deep(.kwb-scroll) { overflow: visible !important; }
  .kws-main :deep(.kdoc-canvas) { padding: 0 !important; max-width: none !important; }
}
</style>
