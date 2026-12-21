<script setup>
import { computed, nextTick, onBeforeUnmount, onMounted, reactive, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { api, knowledgeHtmlPageUrl } from '../api/client'
import { openHtmlPreview } from '../composables/useHtmlPreview'
import { state, toast } from '../stores/app'
import { countDescendants } from '../knowledge/utils.js'
import Icon from '../components/Icon.vue'

const route = useRoute()
const router = useRouter()

const palette = ['#7c6cff', '#3dd6f5', '#3ad9a2', '#f2b968', '#f47787', '#ff78be', '#5f9cf0', '#b18cff']

const emptyStats = {
  bases: 0, folders: 0, docs: 0, chars: 0, pinned: 0, starred: 0, views: 0,
  recent: [], favorites: [], viewed: [], top_bases: [], tags: []
}


const stats = ref({ ...emptyStats })
const bases = ref([])
const loading = ref(false)

const nav = ref('home')
const sidebarOpen = ref(false)
const sideCollapsed = ref(readSideCollapsed())
const baseQuery = ref('')
const openBases = reactive(new Set())
const expandedNodes = reactive(new Set())
const trees = reactive({})
const dragState = reactive({ active: false, kind: '', id: '', baseId: '' })
const dropState = reactive({ id: '', zone: '', root: '' })
const baseDrag = ref('')
const baseDrop = reactive({ id: '', zone: '' })

const activeBaseId = ref('')
const activeFolderId = ref(null)
const activeTag = ref('')


const query = ref('')
const searching = ref(false)
const searched = ref(false)
const results = ref([])
const resultTerms = ref([])
const resultTook = ref(0)
const resultTotal = ref(0)
const lastQuery = ref('')

const globalDocs = ref([])
const globalTotal = ref(0)
const globalLoading = ref(false)

const htmlPages = ref([])
const htmlTotal = ref(0)
const htmlPage = ref(1)
const htmlPageSize = ref(12)
const htmlTotalPages = ref(1)
const htmlQuery = ref('')
const htmlLoading = ref(false)
const htmlJump = ref('')
let htmlSearchTimer = null
const htmlPageList = computed(() => {
  const total = Math.max(1, htmlTotalPages.value || 1)
  const cur = htmlPage.value || 1
  if (total <= 7) return Array.from({ length: total }, (_, i) => i + 1)
  const out = []
  if (cur <= 4) {
    out.push(1, 2, 3, 4, 5, '…', total)
  } else if (cur >= total - 3) {
    out.push(1, '…', total - 4, total - 3, total - 2, total - 1, total)
  } else {
    out.push(1, '…', cur - 1, cur, cur + 1, '…', total)
  }
  return out
})




const baseModal = ref(false)
const saving = ref(false)
const baseForm = reactive({ id: '', name: '', description: '', color: palette[0] })
const createModal = reactive({ open: false, baseId: '', saving: false })
const folderModal = ref(false)
const folderForm = reactive({ id: '', base_id: '', parent_id: '', name: '' })
const confirm = reactive({ open: false, kind: '', id: '', title: '', extra: null })
const fileInput = ref(null)
const scrollRef = ref(null)
const rowMenu = reactive({ open: false, x: 0, y: 0, kind: '', id: '', baseId: '', row: null })
const renaming = reactive({ id: '', kind: '', baseId: '', value: '' })

let searchTimer = null
let searchSeq = 0


const filteredBases = computed(() => {
  const q = baseQuery.value.trim().toLowerCase()
  if (!q) return bases.value
  return bases.value.filter(
    (b) => (b.name || '').toLowerCase().includes(q) || (b.description || '').toLowerCase().includes(q)
  )
})


const suggestions = computed(() => {
  const items = bases.value.slice(0, 3).map((b) => b.name)
  items.push('产品说明', '操作手册', '常见问题')
  return [...new Set(items)].slice(0, 6)
})


const crumbs = computed(() => {
  if (nav.value === 'starred') return ['我的收藏']
  if (nav.value === 'library') return ['全部文档']
  if (nav.value === 'html') return ['HTML页面']
  if (nav.value === 'tags') return activeTag.value ? ['标签', activeTag.value] : ['标签']
  if (nav.value === 'search') return ['检索结果']
  return ['知识库']
})


function baseColor(base) {
  if (!base) return palette[0]
  if (base.color) return base.color
  const seed = base.id || base.name || ''
  let hash = 0
  for (let i = 0; i < seed.length; i += 1) hash = (hash * 31 + seed.charCodeAt(i)) | 0
  return palette[Math.abs(hash) % palette.length]
}
function baseColorBy(id, name) {
  return baseColor(bases.value.find((b) => b.id === id) || { id, name })
}
function gradient(color) {
  return `linear-gradient(135deg, ${color}, color-mix(in srgb, ${color} 55%, #ffffff))`
}
function initial(name) {
  return (name || '?').trim().slice(0, 1).toUpperCase()
}
function baseDocCount(id) {
  return bases.value.find((b) => b.id === id)?.doc_count || 0
}
function fmtNum(value) {
  const n = Number(value) || 0
  if (n >= 1000000) return `${(n / 1000000).toFixed(1)}M`
  if (n >= 1000) return `${(n / 1000).toFixed(1)}k`
  return String(n)
}
function fmtSize(value) {
  const n = Number(value) || 0
  if (n >= 1024 * 1024) return `${(n / 1024 / 1024).toFixed(1)} MB`
  if (n >= 1024) return `${(n / 1024).toFixed(1)} KB`
  return `${n} B`
}
function fmtDate(value) {
  if (!value) return '—'
  const date = new Date(value)
  if (Number.isNaN(date.getTime())) return String(value).slice(0, 10)
  return date.toLocaleDateString(undefined, { year: 'numeric', month: 'short', day: 'numeric' })
}
function timeAgo(value) {
  if (!value) return '—'
  const then = new Date(value).getTime()
  if (Number.isNaN(then)) return fmtDate(value)
  const diff = Date.now() - then
  if (diff < 60000) return '刚刚'
  if (diff < 3600000) return `${Math.floor(diff / 60000)} 分钟前`
  if (diff < 86400000) return `${Math.floor(diff / 3600000)} 小时前`
  if (diff < 86400000 * 7) return `${Math.floor(diff / 86400000)} 天前`
  return fmtDate(value)
}
function escapeHtml(text) {
  return String(text || '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' })[c])
}
function escapeRe(text) {
  return String(text).replace(/[.*+?^${}()|[\]\\]/g, '\\$&')
}
function highlight(text, terms) {
  const safe = escapeHtml(text)
  const list = [...new Set((terms || []).map((term) => escapeHtml(term)).filter(Boolean))].sort((a, b) => b.length - a.length)
  if (!list.length) return safe
  try {
    return safe.replace(new RegExp(`(${list.map(escapeRe).join('|')})`, 'gi'), '<mark>$1</mark>')
  } catch {
    return safe
  }
}

function flattenFolders(folders) {
  const out = []
  const walk = (parentId, depth) => {
    for (const folder of (folders || []).filter((f) => (f.parent_id || '') === parentId)) {
      out.push({ ...folder, depth })
      walk(folder.id, depth + 1)
    }
  }
  walk('', 0)
  return out
}
function folderSort(a, b) {
  return (a.sort || 0) - (b.sort || 0) || String(a.name || '').localeCompare(String(b.name || ''))
}
function docSort(a, b) {
  return (a.sort || 0) - (b.sort || 0) || new Date(b.updated_at || 0) - new Date(a.updated_at || 0)
}
function treeRowsFor(baseId) {
  const tree = trees[baseId]
  if (!tree) return []
  const folders = tree.folders || []
  const docs = tree.docs || []
  const rows = []
  const childDocsOf = (kind, id) =>
    docs
      .filter((d) => {
        const parentDoc = d.parent_doc_id || ''
        if (kind === 'doc') return parentDoc === id
        if (parentDoc) return false
        const folder = d.folder_id || ''
        return kind === 'root' ? folder === '' : folder === id
      })
      .sort(docSort)
  const pushDoc = (item, depth) => {
    const hasChildren = docs.some((d) => (d.parent_doc_id || '') === item.id)
    const open = expandedNodes.has(item.id)
    rows.push({ type: 'doc', id: item.id, depth, doc: item, open, hasChildren })
    if (open) {
      for (const child of childDocsOf('doc', item.id)) pushDoc(child, depth + 1)
    }
  }
  const walkFolder = (parentId, depth) => {
    const childFolders = folders.filter((f) => (f.parent_id || '') === parentId).sort(folderSort)
    for (const folder of childFolders) {
      const open = expandedNodes.has(folder.id)
      rows.push({ type: 'folder', id: folder.id, depth, folder, open })
      if (open) walkFolder(folder.id, depth + 1)
    }
    for (const item of childDocsOf(parentId ? 'folder' : 'root', parentId)) {
      pushDoc(item, depth)
    }
  }
  walkFolder('', 0)
  return rows
}
function toggleFolderTree(id) {
  if (expandedNodes.has(id)) expandedNodes.delete(id)
  else expandedNodes.add(id)
}
function revealFolder(baseId, folderId) {
  const tree = trees[baseId]
  if (!folderId || !tree) return
  const parents = new Map((tree.folders || []).map((f) => [f.id, f.parent_id || '']))
  const guard = new Set()
  let current = folderId
  while (current && parents.has(current) && !guard.has(current)) {
    expandedNodes.add(current)
    guard.add(current)
    current = parents.get(current)
  }
}
function revealDoc(baseId, docId) {
  const tree = trees[baseId]
  if (!docId || !tree) return
  const docMap = new Map((tree.docs || []).map((d) => [d.id, d]))
  const guard = new Set()
  let current = docMap.get(docId)?.parent_doc_id || ''
  while (current && docMap.has(current) && !guard.has(current)) {
    expandedNodes.add(current)
    guard.add(current)
    current = docMap.get(current).parent_doc_id || ''
  }
  const folderId = docMap.get(docId)?.folder_id || ''
  if (folderId) revealFolder(baseId, folderId)
}
function resetBaseDrag() {
  baseDrag.value = ''
  baseDrop.id = ''
  baseDrop.zone = ''
}
function onBaseDragStart(event, base) {
  baseDrag.value = base.id
  try {
    event.dataTransfer.effectAllowed = 'move'
    event.dataTransfer.setData('text/plain', `base:${base.id}`)
  } catch {
    /* ignore */
  }
}
function onBaseDragOver(event, base) {
  if (!baseDrag.value || baseDrag.value === base.id) return
  const rect = event.currentTarget.getBoundingClientRect()
  const zone = event.clientY - rect.top < rect.height / 2 ? 'before' : 'after'
  baseDrop.id = base.id
  baseDrop.zone = zone
  try {
    event.dataTransfer.dropEffect = 'move'
  } catch {
    /* ignore */
  }
}
function onBaseDragLeave(base) {
  if (baseDrop.id === base.id) {
    baseDrop.id = ''
    baseDrop.zone = ''
  }
}
async function onBaseDrop(event, base) {
  const draggedId = baseDrag.value
  const zone = baseDrop.id === base.id && baseDrop.zone ? baseDrop.zone : 'before'
  resetBaseDrag()
  if (!draggedId || draggedId === base.id) return
  const list = [...bases.value]
  const fromIndex = list.findIndex((item) => item.id === draggedId)
  if (fromIndex < 0) return
  const [moved] = list.splice(fromIndex, 1)
  let targetIndex = list.findIndex((item) => item.id === base.id)
  if (targetIndex < 0) return
  if (zone === 'after') targetIndex += 1
  list.splice(targetIndex, 0, moved)
  bases.value = list
  try {
    await api.reorderKnowledgeBases(list.map((item) => item.id))
    toast('知识库排序已保存', 'good', 1400)
  } catch (error) {
    toast(error.message || '排序失败', 'bad', 4000)
    await loadBases()
  }
}

function resetDrag() {
  dragState.active = false
  dragState.kind = ''
  dragState.id = ''
  dragState.baseId = ''
  dropState.id = ''
  dropState.zone = ''
  dropState.root = ''
}
function onTreeDragStart(event, row, baseId) {
  dragState.active = true
  dragState.kind = row.type
  dragState.id = row.id
  dragState.baseId = baseId
  try {
    event.dataTransfer.effectAllowed = 'move'
    event.dataTransfer.setData('text/plain', `${row.type}:${row.id}`)
  } catch {
    /* ignore */
  }
}
function zoneFor(event, row) {
  const rect = event.currentTarget.getBoundingClientRect()
  const y = event.clientY - rect.top
  const height = rect.height || 1
  if (y < height * 0.3) return 'before'
  if (y > height * 0.7) return 'after'
  return 'inside'
}
function onTreeDragOver(event, row) {
  if (!dragState.active || dragState.id === row.id) return
  if (dragState.kind === 'folder' && row.type === 'doc') {
    dropState.id = ''
    dropState.zone = ''
    return
  }
  let zone = zoneFor(event, row)
  if (dragState.kind === 'doc' && row.type === 'folder') zone = 'inside'
  dropState.id = row.id
  dropState.zone = zone
  dropState.root = ''
}
function onTreeDragLeave(row) {
  if (dropState.id === row.id) {
    dropState.id = ''
    dropState.zone = ''
  }
}
async function onTreeDrop(event, row, baseId) {
  const drag = { ...dragState }
  const zone = dropState.id === row.id ? dropState.zone : zoneFor(event, row)
  resetDrag()
  if (!drag.active || drag.baseId !== baseId || drag.id === row.id) return
  const tree = trees[baseId] || { folders: [], docs: [] }
  let parentId = ''
  let parentDocId = ''
  let position = -1
  if (drag.kind === 'doc') {
    if (row.type === 'folder') {
      parentId = row.id
    } else if (zone === 'inside') {
      parentDocId = row.id
    } else {
      parentDocId = row.doc.parent_doc_id || ''
      parentId = row.doc.folder_id || ''
      const siblings = (tree.docs || [])
        .filter((d) => {
          if ((d.parent_doc_id || '') !== parentDocId) return false
          if (parentDocId) return true
          return (d.folder_id || '') === parentId
        })
        .sort(docSort)
      const index = siblings.findIndex((d) => d.id === row.id)
      position = index < 0 ? -1 : zone === 'after' ? index + 1 : index
    }
  } else {
    if (row.type === 'doc') {
      toast('请把文件夹拖到文件夹或知识库根目录', 'warn', 2200)
      return
    }
    if (zone === 'inside') {
      parentId = row.id
    } else {
      parentId = row.folder.parent_id || ''
      const siblings = (tree.folders || []).filter((f) => (f.parent_id || '') === parentId).sort(folderSort)
      const index = siblings.findIndex((f) => f.id === row.id)
      position = index < 0 ? -1 : zone === 'after' ? index + 1 : index
    }
  }
  await applyMove(drag, baseId, parentId, parentDocId, position)
}
async function onRootDrop(event, baseId) {
  const drag = { ...dragState }
  resetDrag()
  if (!drag.active || drag.baseId !== baseId) return
  await applyMove(drag, baseId, '', '', -1)
}
async function applyMove(drag, baseId, parentId, parentDocId, position) {
  try {
    await api.moveKnowledgeNode({
      kind: drag.kind,
      id: drag.id,
      base_id: baseId,
      parent_id: parentId,
      parent_doc_id: parentDocId || '',
      position
    })
    if (parentId) expandedNodes.add(parentId)
    if (parentDocId) expandedNodes.add(parentDocId)
    await loadTree(baseId)
    toast('已移动', 'good', 1500)
  } catch (error) {
    toast(error.message, 'bad', 5000)
  }
}

function closeRowMenu() {
  rowMenu.open = false
  rowMenu.row = null
}
function openRowMenu(event, row, baseId) {
  event.preventDefault()
  event.stopPropagation()
  const width = 196
  const height = row.type === 'doc' ? 252 : 156
  rowMenu.open = true
  rowMenu.kind = row.type
  rowMenu.id = row.id
  rowMenu.baseId = baseId
  rowMenu.row = row
  rowMenu.x = Math.max(8, Math.min(event.clientX, (window.innerWidth || 1200) - width - 8))
  rowMenu.y = Math.max(8, Math.min(event.clientY, (window.innerHeight || 800) - height - 8))
}
function quickCreateChild(row, baseId) {
  if (!row) return
  if (row.type === 'doc') {
    expandedNodes.add(row.id)
    openCreateDoc(baseId, { parentDocId: row.id, folderId: row.doc?.folder_id || '' })
  } else {
    expandedNodes.add(row.id)
    openCreateDoc(baseId, { folderId: row.id })
  }
}
function startRename(row, baseId) {
  if (!row) return
  renaming.id = row.id
  renaming.kind = row.type
  renaming.baseId = baseId
  renaming.value = row.type === 'doc' ? row.doc?.title || '' : row.folder?.name || ''
  closeRowMenu()
  nextTick(() => {
    const input = document.querySelector('.tree-rename')
    if (input) {
      input.focus()
      input.select?.()
    }
  })
}
function cancelRename() {
  renaming.id = ''
  renaming.kind = ''
  renaming.baseId = ''
  renaming.value = ''
}
async function commitRename() {
  const id = renaming.id
  const kind = renaming.kind
  const baseId = renaming.baseId
  const value = renaming.value.trim()
  if (!id) return
  cancelRename()
  if (!value) return
  try {
    if (kind === 'doc') {
      await api.updateKnowledgeDoc(id, { title: value })
      if (trees[baseId]) {
        const treeDoc = (trees[baseId].docs || []).find((d) => d.id === id)
        if (treeDoc) treeDoc.title = value
      }
    } else if (kind === 'folder') {
      await api.updateKnowledgeFolder(id, { name: value })
      if (trees[baseId]) {
        const folder = (trees[baseId].folders || []).find((f) => f.id === id)
        if (folder) folder.name = value
      }
    }
    toast('已重命名', 'good', 1500)
    if (baseId) {
      await loadTree(baseId)
    }
  } catch (error) {
    toast(error.message, 'bad', 5000)
  }
}
async function duplicateFromMenu() {
  const row = rowMenu.row
  const baseId = rowMenu.baseId || row?.doc?.base_id || ''
  closeRowMenu()
  if (!row?.doc) return
  try {
    await api.duplicateKnowledgeDoc(row.doc.id)
    toast('已复制为副本', 'good')
    await refresh()
    if (baseId) await loadTree(baseId)
  } catch (error) {
    toast(error.message, 'bad', 5000)
  }
}
async function starFromMenu() {
  const row = rowMenu.row
  closeRowMenu()
  if (!row?.doc) return
  const next = !row.doc.starred
  await toggleStarDoc(row.doc.id)
  row.doc.starred = next
}
function renameFromMenu() {
  startRename(rowMenu.row, rowMenu.baseId)
}
function deleteFromMenu() {
  const row = rowMenu.row
  const baseId = rowMenu.baseId
  closeRowMenu()
  if (!row) return
  if (row.type === 'doc') askDeleteDoc({ id: row.id, title: row.doc?.title, baseId })
  else askDeleteFolder(row.folder)
}

async function loadStats() {
  try {
    stats.value = { ...emptyStats, ...(await api.knowledgeStats()) }
  } catch {
    /* keep defaults */
  }
}
async function loadBases() {
  try {
    const res = await api.knowledgeBases()
    bases.value = res.bases || []
  } catch {
    bases.value = []
  }
}
async function refresh() {
  loading.value = true
  try {
    await Promise.all([loadStats(), loadBases()])
    if (activeBaseId.value && !bases.value.some((b) => b.id === activeBaseId.value)) {
      activeBaseId.value = ''
      if (nav.value === 'base' || nav.value === 'doc') goHome()
    }
  } finally {
    loading.value = false
  }
}
async function loadTree(baseId) {
  try {
    trees[baseId] = baseId === '' ? await api.knowledgeStandaloneTree() : await api.knowledgeTree(baseId)
  } catch {
    trees[baseId] = { folders: [], docs: [] }
  }
}

function toggleBase(id) {
  if (openBases.has(id)) {
    openBases.delete(id)
    return
  }
  openBases.add(id)
  if (!trees[id]) loadTree(id)
}

function readSideCollapsed() {
  try {
    return localStorage.getItem('hy.kbSideCollapsed') === '1'
  } catch {
    return false
  }
}
function persistSideCollapsed(value) {
  try {
    localStorage.setItem('hy.kbSideCollapsed', value ? '1' : '0')
  } catch {
    /* storage is best-effort */
  }
}
function isDesktopSidebar() {
  return typeof window !== 'undefined' && window.matchMedia('(min-width: 961px)').matches
}
function closeSidebar() {
  sidebarOpen.value = false
  if (isDesktopSidebar()) {
    sideCollapsed.value = true
    persistSideCollapsed(true)
  }
}
function expandSidebar() {
  sideCollapsed.value = false
  persistSideCollapsed(false)
}
function toggleKnowledgeSidebar() {
  if (isDesktopSidebar()) {
    if (sideCollapsed.value) expandSidebar()
    else closeSidebar()
  } else {
    sidebarOpen.value = true
  }
}

async function applyRoute() {
  const legacyDoc = typeof route.query.doc === 'string' ? route.query.doc : ''
  if (legacyDoc) {
    router.replace({ name: 'knowledge-doc', params: { docId: legacyDoc } })
    return
  }
  if (route.name === 'knowledge-html') {
    nav.value = 'html'
    activeBaseId.value = ''
    activeFolderId.value = null
    activeTag.value = ''
    await loadHtmlPages(1)
    if (scrollRef.value) scrollRef.value.scrollTop = 0
    return
  }
  nav.value = 'home'
}

function goHome() {
  if (route.name === 'knowledge-html') {
    router.push({ name: 'knowledge' }).catch(() => {})
    return
  }
  nav.value = 'home'
  activeBaseId.value = ''
  activeFolderId.value = null
  sidebarOpen.value = false
  if (scrollRef.value) scrollRef.value.scrollTop = 0
}

function enterBase(id) {
  if (id === null || id === undefined) return
  if (id === '') {
    router.push({ name: 'knowledge-standalone' })
    return
  }
  router.push({ name: 'knowledge-base', params: { baseId: String(id) } })
}

function openFolder(baseId, folderId) {
  expandedNodes.add(folderId)
  enterBase(baseId)
}

function onQueryInput() {
  clearTimeout(searchTimer)
  if (!query.value.trim()) {
    if (nav.value === 'search') goHome()
    return
  }
  searchTimer = setTimeout(() => doSearch(), 340)
}
async function doSearch() {
  clearTimeout(searchTimer)
  const q = query.value.trim()
  if (!q) {
    if (nav.value === 'search') goHome()
    return
  }
  const seq = ++searchSeq
  searching.value = true
  searched.value = true
  nav.value = 'search'
  lastQuery.value = q
  sidebarOpen.value = false
  if (scrollRef.value) scrollRef.value.scrollTop = 0
  try {
    const res = await api.searchKnowledge({ query: q, limit: 40 })
    if (seq !== searchSeq) return
    results.value = res.hits || []
    resultTerms.value = res.terms || []
    resultTook.value = res.took_ms || 0
    resultTotal.value = res.total || results.value.length
  } catch (error) {
    if (seq === searchSeq) toast(error.message, 'bad', 5000)
  } finally {
    if (seq === searchSeq) searching.value = false
  }
}
function quickSearch(text) {
  query.value = text
  doSearch()
}
function resetSearch() {
  clearTimeout(searchTimer)
  searchSeq += 1
  query.value = ''
  searched.value = false
  results.value = []
  resultTerms.value = []
  resultTotal.value = 0
  lastQuery.value = ''
  searching.value = false
  if (nav.value === 'search') goHome()
}

async function openStarred() {
  nav.value = 'starred'
  activeBaseId.value = ''
  sidebarOpen.value = false
  await loadGlobal({ starred: true })
  if (scrollRef.value) scrollRef.value.scrollTop = 0
}
async function openLibrary() {
  nav.value = 'library'
  activeBaseId.value = ''
  activeTag.value = ''
  sidebarOpen.value = false
  await loadGlobal({})
  if (scrollRef.value) scrollRef.value.scrollTop = 0
}
async function loadHtmlPages(page = htmlPage.value, options = {}) {
  const silent = !!options.silent
  if (!silent) htmlLoading.value = true
  try {
    const res = await api.knowledgeHtmlPages({
      page,
      page_size: htmlPageSize.value,
      q: htmlQuery.value.trim()
    })
    htmlPages.value = res.items || res.pages || []
    htmlTotal.value = Number(res.total) || 0
    htmlPage.value = Number(res.page) || 1
    htmlTotalPages.value = Math.max(1, Number(res.total_pages) || 1)
  } catch (error) {
    if (!silent) {
      htmlPages.value = []
      htmlTotal.value = 0
      htmlPage.value = 1
      htmlTotalPages.value = 1
      toast(error.message || '加载 HTML 页面失败', 'bad', 4000)
    }
  } finally {
    if (!silent) htmlLoading.value = false
  }
}
async function openHtmlPages() {
  sidebarOpen.value = false
  if (route.name !== 'knowledge-html') {
    await router.push({ name: 'knowledge-html' })
    return
  }
  nav.value = 'html'
  activeBaseId.value = ''
  activeTag.value = ''
  await loadHtmlPages(1)
  if (scrollRef.value) scrollRef.value.scrollTop = 0
}
async function openHtmlSourcesDir() {
  try {
    const res = await api.openKnowledgeHtmlPagesDir()
    toast(`已打开源文件路径：${res?.path || ''}`, 'good', 2800)
  } catch (error) {
    toast(error.message || '打开源文件路径失败', 'bad', 4000)
  }
}
async function openHtmlLocation(item) {
  if (!item?.id) return
  if (item.exists === false) {
    toast('源文件已被删除', 'warn', 2600)
    return
  }
  try {
    const res = await api.openKnowledgeHtmlPageLocation(item.id)
    toast(`已打开源文件位置：${res?.path || ''}`, 'good', 2800)
  } catch (error) {
    toast(error.message || '打开源文件位置失败', 'bad', 4000)
  }
}
function onHtmlQueryInput() {
  clearTimeout(htmlSearchTimer)
  htmlSearchTimer = setTimeout(() => loadHtmlPages(1), 300)
}
function resetHtmlSearch() {
  clearTimeout(htmlSearchTimer)
  htmlQuery.value = ''
  loadHtmlPages(1)
}
function htmlGoPage(page) {
  const target = Math.max(1, Math.min(htmlTotalPages.value || 1, Number(page) || 1))
  if (target === htmlPage.value && htmlLoading.value) return
  loadHtmlPages(target)
  if (scrollRef.value) scrollRef.value.scrollTop = 0
}
function htmlJumpTo() {
  const value = Number(String(htmlJump.value || '').trim())
  if (!value) return
  htmlJump.value = ''
  htmlGoPage(value)
}
function openHtmlPage(item) {
  if (item?.exists === false) {
    toast('源文件已被删除', 'warn', 2600)
    return
  }
  const url = knowledgeHtmlPageUrl(item, 'view')
  if (!url) return
  openHtmlPreview(url, item.title || '')
  router.push(state.currentId ? `/s/${encodeURIComponent(state.currentId)}` : '/')
}
function goTags() {
  nav.value = 'tags'
  activeTag.value = ''
  sidebarOpen.value = false
}
async function openTag(tag) {
  nav.value = 'tags'
  activeTag.value = tag
  sidebarOpen.value = false
  await loadGlobal({ tag })
  if (scrollRef.value) scrollRef.value.scrollTop = 0
}
async function loadGlobal(params) {
  globalLoading.value = true
  try {
    const res = await api.knowledgeAllDocs({ ...params, limit: 200 })
    globalDocs.value = res.docs || []
    globalTotal.value = res.total || globalDocs.value.length
  } catch {
    globalDocs.value = []
    globalTotal.value = 0
  } finally {
    globalLoading.value = false
  }
}

function openDoc(id) {
  if (!id) return
  router.push({ name: 'knowledge-doc', params: { docId: String(id) } })
}

function syncTreeDoc(id, patch) {
  for (const key of Object.keys(trees)) {
    const item = (trees[key].docs || []).find((entry) => entry.id === id)
    if (item) Object.assign(item, patch)
  }
}

function openCreateModal() {
  closeRowMenu()
  createModal.baseId = ''
  createModal.open = true
}

async function openCreateDoc(baseId, options = {}) {
  const opts = options && typeof options === 'object' ? options : {}
  const explicit = opts.baseId !== undefined || (baseId !== undefined && baseId !== null)
  if (!explicit) {
    openCreateModal()
    return
  }
  const targetBase = opts.baseId !== undefined ? opts.baseId : baseId
  await createDocIn(targetBase, opts)
}

async function createDocIn(targetBase, opts = {}) {
  closeRowMenu()
  try {
    const saved = await api.addKnowledgeDocText(targetBase, {
      title: '',
      content: '',
      tags: '',
      folder_id: targetBase ? opts.folderId || '' : '',
      parent_doc_id: opts.parentDocId || ''
    })
    await refresh()
    await loadTree(targetBase)
    if (saved?.id) router.push({ name: 'knowledge-doc', params: { docId: saved.id } })
    return saved
  } catch (error) {
    toast(error.message || '创建失败', 'bad', 5000)
  }
}

async function confirmCreateDoc() {
  if (createModal.saving) return
  createModal.saving = true
  try {
    const target = createModal.baseId === null || createModal.baseId === undefined ? '' : createModal.baseId
    const saved = await createDocIn(target, {})
    if (saved?.id) createModal.open = false
  } finally {
    createModal.saving = false
  }
}

async function toggleStarDoc(id) {
  try {
    const res = await api.starKnowledgeDoc(id)
    syncTreeDoc(id, { starred: res.starred })
    toast(res.starred ? '已加入收藏' : '已取消收藏', 'good', 1800)
    await loadStats()
    if (nav.value === 'starred') await loadGlobal({ starred: true })
    else if (nav.value === 'library') await loadGlobal({})
    else if (nav.value === 'tags' && activeTag.value) await loadGlobal({ tag: activeTag.value })
  } catch (error) {
    toast(error.message, 'bad', 5000)
  }
}
async function copyText(text) {
  try {
    await navigator.clipboard.writeText(text)
    toast('链接已复制', 'good', 2000)
  } catch {
    toast('复制失败，请手动复制', 'warn', 3000)
  }
}

function askDeleteDoc(target) {
  confirm.open = true
  confirm.kind = 'doc'
  confirm.id = target.id
  confirm.title = target.title || '未命名文档'
  confirm.extra = target.baseId !== undefined ? countDescendants(trees[target.baseId], target.id) : 0
}
function askDeleteBase(base) {
  if (!base?.id) return
  confirm.open = true
  confirm.kind = 'base'
  confirm.id = base.id
  confirm.title = base.name || '未命名知识库'
}
function askDeleteFolder(folder) {
  confirm.open = true
  confirm.kind = 'folder'
  confirm.id = folder.id
  confirm.title = folder.name || '未命名文件夹'
}
function askDeleteHtml(item) {
  if (!item?.id) return
  confirm.open = true
  confirm.kind = 'html'
  confirm.id = item.id
  confirm.title = item.title || 'HTML 页面'
  confirm.extra = item.exists === false
}
async function confirmDelete() {
  const { kind, id } = confirm
  try {
    if (kind === 'base') {
      await api.deleteKnowledgeBase(id)
      if (activeBaseId.value === id) goHome()
      delete trees[id]
      openBases.delete(id)
      baseModal.value = false
      toast('知识库已删除', 'good')
    } else if (kind === 'folder') {
      await api.deleteKnowledgeFolder(id)
      if (activeFolderId.value === id) activeFolderId.value = null
      folderModal.value = false
      toast('文件夹已删除', 'good')
    } else if (kind === 'html') {
      await api.deleteKnowledgeHtmlPage(id)
      toast('HTML 页面已删除', 'good')
    } else {
      await api.trashKnowledgeDoc(id)
      toast('文档已移入回收站', 'good')
    }
    confirm.open = false
    await refresh()
    if (kind === 'html') await loadHtmlPages(htmlPage.value)
    if (nav.value === 'starred') await loadGlobal({ starred: true })
    if (nav.value === 'library') await loadGlobal({})
    if (nav.value === 'tags' && activeTag.value) await loadGlobal({ tag: activeTag.value })
    if (searched.value && query.value.trim()) await doSearch()
  } catch (error) {
    toast(error.message, 'bad', 6000)
  }
}

function openBaseModal(base) {
  baseForm.id = base?.id || ''
  baseForm.name = base?.name || ''
  baseForm.description = base?.description || ''
  baseForm.color = base?.color || palette[bases.value.length % palette.length]
  baseModal.value = true
}
async function saveBase() {
  const name = baseForm.name.trim()
  if (!name) {
    toast('名称不能为空', 'bad')
    return
  }
  saving.value = true
  try {
    if (baseForm.id) {
      await api.updateKnowledgeBase(baseForm.id, { name, description: baseForm.description, color: baseForm.color })
      toast('已保存', 'good')
    } else {
      const created = await api.createKnowledgeBase({ name, description: baseForm.description, color: baseForm.color })
      toast('知识库已创建', 'good')
      await refresh()
      baseModal.value = false
      enterBase(created.id)
      return
    }
    baseModal.value = false
    await refresh()
  } catch (error) {
    toast(error.message, 'bad', 6000)
  } finally {
    saving.value = false
  }
}

function openFolderModal(folder) {
  if (!activeBaseId.value) {
    toast('请先选择知识库', 'warn')
    return
  }
  folderForm.id = folder?.id || ''
  folderForm.base_id = folder?.base_id || activeBaseId.value
  folderForm.parent_id = folder?.parent_id || (activeFolderId.value || '')
  folderForm.name = folder?.name || ''
  folderModal.value = true
}
async function saveFolder() {
  const name = folderForm.name.trim()
  if (!name) {
    toast('文件夹名称不能为空', 'bad')
    return
  }
  saving.value = true
  try {
    if (folderForm.id) {
      await api.updateKnowledgeFolder(folderForm.id, { name, parent_id: folderForm.parent_id })
      toast('已保存', 'good')
    } else {
      await api.createKnowledgeFolder(folderForm.base_id, { name, parent_id: folderForm.parent_id })
      toast('文件夹已创建', 'good')
    }
    folderModal.value = false
    await loadTree(folderForm.base_id)
  } catch (error) {
    toast(error.message, 'bad', 6000)
  } finally {
    saving.value = false
  }
}


function pickFile() {
  if (!bases.value.length) {
    toast('请先创建一个知识库', 'warn')
    openBaseModal()
    return
  }
  fileInput.value?.click()
}
async function uploadFile(event) {
  const file = event.target.files?.[0]
  event.target.value = ''
  if (!file) return
  const baseId = activeBaseId.value || bases.value[0]?.id
  if (!baseId) {
    toast('请先选择一个知识库', 'warn')
    return
  }
  loading.value = true
  try {
    const res = await api.addKnowledgeDocFile(baseId, file)
    toast('文件已导入', 'good')
    await refresh()
    if (trees[baseId]) await loadTree(baseId)
    if (res?.id) openDoc(res.id)
  } catch (error) {
    toast(error.message, 'bad', 7000)
  } finally {
    loading.value = false
  }
}

function onKnowledgeVisible() {
  if (document.visibilityState === 'visible' && !loading.value) {
    refresh()
    if (nav.value === 'html') loadHtmlPages()
  }
}

watch(
  () => route.name,
  (name, prev) => {
    if (name === prev) return
    if (name === 'knowledge' || name === 'knowledge-html') applyRoute()
  }
)

let htmlPollTimer = null

onMounted(async () => {
  await refresh()
  await applyRoute()
  document.addEventListener('visibilitychange', onKnowledgeVisible)
  window.addEventListener('focus', onKnowledgeVisible)
  htmlPollTimer = setInterval(() => {
    if (route.name === 'knowledge-html' && nav.value === 'html' && document.visibilityState === 'visible' && !htmlLoading.value) {
      loadHtmlPages(htmlPage.value, { silent: true })
    }
  }, 5000)
})

onBeforeUnmount(() => {
  document.removeEventListener('visibilitychange', onKnowledgeVisible)
  window.removeEventListener('focus', onKnowledgeVisible)
  if (htmlPollTimer) clearInterval(htmlPollTimer)
  htmlPollTimer = null
})
</script>

<template>
  <div class="kb" :class="{ 'side-collapsed': sideCollapsed, 'doc-mode': nav === 'doc' }">
    <div v-if="sidebarOpen" class="kb-scrim" @click="closeSidebar"></div>

    <aside class="kb-side" :class="{ open: sidebarOpen }">
      <div class="side-head">
        <div class="side-brand">
          <span class="side-logo"><Icon name="book" :size="20" /></span>
          <div class="side-brand-text">
            <b>知识库</b>
          </div>
        </div>
        <button class="icon-btn side-close" title="收起目录" @click="closeSidebar"><Icon name="close" :size="16" /></button>
      </div>

      <div class="side-scroll">
        <div class="side-search">
          <Icon name="search" :size="15" />
          <input v-model="baseQuery" placeholder="筛选知识库" />
          <button v-if="baseQuery" class="clear-mini" @click="baseQuery = ''"><Icon name="close" :size="12" /></button>
        </div>

        <div class="side-group">
          <div class="side-group-head">
            <span>默认知识库</span>
            <button class="mini-add" title="新建默认知识库" @click="openCreateDoc('')"><Icon name="plus" :size="13" /></button>
          </div>
          <button class="folder-row all" @click="enterBase('')">
            <Icon name="file" :size="13" /> 未归属具体知识库的文档
            <span class="folder-count">{{ stats.standalone || 0 }}</span>
          </button>
          <button class="folder-row all html-entry" :class="{ active: nav === 'html' }" @click="openHtmlPages">
            <Icon name="code" :size="13" /> HTML页面
            <span class="folder-count">{{ htmlTotal || '—' }}</span>
          </button>
        </div>

        <div class="side-group">
          <div class="side-group-head">
            <span>知识库</span>
            <button class="mini-add" title="新建知识库" @click="openBaseModal()"><Icon name="plus" :size="13" /></button>
          </div>
          <div class="base-list">
            <div v-for="b in filteredBases" :key="b.id" class="base-entry">
              <div
                class="base-row"
                :class="{
                  active: activeBaseId === b.id && nav === 'base' && activeFolderId === null,
                  dragging: baseDrag === b.id,
                  'drop-before': baseDrop.id === b.id && baseDrop.zone === 'before',
                  'drop-after': baseDrop.id === b.id && baseDrop.zone === 'after'
                }"
                draggable="true"
                @dragstart.stop="onBaseDragStart($event, b)"
                @dragend="resetBaseDrag"
                @dragover.prevent.stop="onBaseDragOver($event, b)"
                @dragleave.stop="onBaseDragLeave(b)"
                @drop.prevent.stop="onBaseDrop($event, b)"
              >
                <span class="base-grip" title="拖动调整知识库排序">⋮⋮</span>
                <button class="base-main" @click="enterBase(b.id)">
                  <span class="base-dot" :style="{ background: baseColor(b) }"></span>
                  <span class="base-name">{{ b.name }}</span>
                  <span class="base-count">{{ b.doc_count }}</span>
                </button>
                <button class="base-add" title="新建页面" @click.stop="openCreateDoc(b.id)"><Icon name="plus" :size="13" /></button>
                <button class="base-caret" :class="{ open: openBases.has(b.id) }" @click.stop="toggleBase(b.id)">
                  <Icon name="chevron-down" :size="12" />
                </button>
              </div>
              <div
                v-if="openBases.has(b.id)"
                class="folder-tree"
                @dragover.prevent="dropState.root = b.id; dropState.id = ''"
                @dragleave.self="dropState.root = ''"
                @drop.prevent="onRootDrop($event, b.id)"
              >
                <button
                  class="folder-row all"
                  :class="{ active: activeBaseId === b.id && nav === 'base' && activeFolderId === null, 'drop-root': dropState.root === b.id }"
                  @click="enterBase(b.id)"
                  @dragover.prevent.stop="dropState.root = b.id; dropState.id = ''"
                  @drop.prevent.stop="onRootDrop($event, b.id)"
                >
                  <Icon name="layers" :size="13" /> 全部文档
                  <span class="folder-count">{{ b.doc_count }}</span>
                </button>
                <div
                  v-for="row in treeRowsFor(b.id)"
                  :key="`${row.type}:${row.id}`"
                  class="tree-row"
                  :class="{
                    active: row.type === 'folder'
                      ? (activeBaseId === b.id && nav === 'base' && activeFolderId === row.id)
                      : (doc && doc.id === row.id && nav === 'doc'),
                    dragging: dragState.active && dragState.id === row.id,
                    'drop-before': dropState.id === row.id && dropState.zone === 'before',
                    'drop-after': dropState.id === row.id && dropState.zone === 'after',
                    'drop-inside': dropState.id === row.id && dropState.zone === 'inside'
                  }"
                  :style="{ paddingLeft: `${12 + row.depth * 14}px` }"
                  :draggable="renaming.id !== row.id"
                  @dragstart="onTreeDragStart($event, row, b.id)"
                  @dragend="resetDrag"
                  @dragover.prevent.stop="onTreeDragOver($event, row)"
                  @dragleave.stop="onTreeDragLeave(row)"
                  @drop.prevent.stop="onTreeDrop($event, row, b.id)"
                  @click="row.type === 'folder' ? openFolder(b.id, row.id) : openDoc(row.id)"
                  @contextmenu.prevent.stop="openRowMenu($event, row, b.id)"
                >
                  <button
                    v-if="row.type === 'folder' || (row.type === 'doc' && row.hasChildren)"
                    class="tree-caret"
                    :class="{ open: expandedNodes.has(row.id) }"
                    @click.stop="toggleFolderTree(row.id)"
                  >
                    <Icon name="chevron-right" :size="12" />
                  </button>
                  <span v-else class="tree-caret-spacer"></span>
                  <Icon :name="row.type === 'folder' ? 'folder' : 'document'" :size="13" class="tree-icon" />
                  <input
                    v-if="renaming.id === row.id"
                    v-model="renaming.value"
                    class="tree-rename"
                    @click.stop
                    @keydown.enter.prevent="commitRename"
                    @keydown.esc.prevent="cancelRename"
                    @blur="commitRename"
                  />
                  <span v-else class="tree-label">{{ row.type === 'folder' ? row.folder.name : row.doc.title }}</span>
                  <span v-if="row.type === 'doc' && row.doc.pinned" class="tree-pin"><Icon name="pin" :size="11" /></span>
                  <span class="tree-actions" @click.stop>
                    <button class="tree-act" :title="row.type === 'doc' ? '新建子页面' : '新建文档'" @click.stop="quickCreateChild(row, b.id)"><Icon name="plus" :size="12" /></button>
                    <button class="tree-act" title="更多" @click.stop="openRowMenu($event, row, b.id)"><Icon name="more" :size="13" /></button>
                  </span>
                </div>
                <div v-if="!treeRowsFor(b.id).length" class="folder-empty">暂无文档</div>
              </div>
            </div>
            <div v-if="!filteredBases.length" class="side-empty">暂无知识库</div>
          </div>
        </div>
      </div>
    </aside>

    <section class="kb-body">
      <header class="kb-toolbar" :class="{ 'is-home': nav === 'home' }">
        <button class="icon-btn menu-btn" title="菜单" @click="sidebarOpen = true"><Icon name="menu" :size="17" /></button>
        <button v-if="sideCollapsed" class="icon-btn side-open-btn" title="展开知识树" @click="expandSidebar"><Icon name="panel" :size="17" /></button>
        <div v-if="nav !== 'home'" class="crumbs">
          <template v-for="(crumb, index) in crumbs" :key="index">
            <span class="crumb-sep" v-if="index">/</span>
            <span class="crumb" :class="{ last: index === crumbs.length - 1 }">{{ crumb }}</span>
          </template>
        </div>
        <template v-if="nav !== 'home'">
          <div class="tool-search">
            <Icon name="search" :size="15" />
            <input
              v-model="query"
              placeholder="搜索全部知识库…"
              @input="onQueryInput"
              @keydown.enter="doSearch"
            />
            <button v-if="query" class="clear-mini" @click="resetSearch"><Icon name="close" :size="12" /></button>
          </div>
          <div class="tool-actions">
            <button class="btn ghost sm hide-sm" :disabled="loading" @click="pickFile"><Icon name="upload" :size="14" /> 导入</button>
            <button class="btn primary sm" @click="openCreateDoc()"><Icon name="plus" :size="14" /> 新建</button>
          </div>
        </template>
      </header>

      <div ref="scrollRef" class="kb-scroll">
        <!-- ============ HOME ============ -->
        <div v-if="nav === 'home'" class="home">
          <section class="hero">
            <div class="hero-bg" aria-hidden="true"></div>
            <div class="hero-head">
              <div class="hero-brand">
                <span class="hero-logo"><Icon name="book" :size="22" /></span>
                <div class="hero-brand-text">
                  <h1>豪源知识库</h1>
                  <p>让知识沉淀，让团队随取随用 · 集中管理文档、手册与经验，支持智能检索与 AI 问答。</p>
                </div>
              </div>
              <div class="hero-actions">
                <button class="btn primary sm" @click="openCreateDoc()"><Icon name="plus" :size="14" /> 新建文档</button>
                <button class="btn ghost sm" @click="openCreateDoc('')"><Icon name="file" :size="14" /> 默认知识库</button>
                <button class="btn ghost sm" @click="openHtmlPages"><Icon name="code" :size="14" /> HTML页面</button>
                <button class="btn ghost sm" @click="openBaseModal()"><Icon name="database" :size="14" /> 创建知识库</button>
                <button class="btn ghost sm" :disabled="loading" @click="pickFile"><Icon name="upload" :size="14" /> 导入</button>
              </div>
            </div>

            <form class="hero-search" @submit.prevent="doSearch">
              <Icon name="search" :size="18" />
              <input v-model="query" placeholder="搜索文档、手册、经验…" @input="onQueryInput" />
              <button type="submit" class="hero-search-btn"><Icon name="arrow-right" :size="15" /> 搜索</button>
            </form>

            <div class="hero-foot">
              <div class="hero-quick">
                <span>试试：</span>
                <button v-for="s in suggestions" :key="s" @click="quickSearch(s)">{{ s }}</button>
              </div>
              <div class="hero-stats">
                <span><b>{{ fmtNum(stats.bases) }}</b> 知识库</span>
                <span><b>{{ fmtNum(stats.docs) }}</b> 文档</span>
                <span><b>{{ fmtNum(stats.chars) }}</b> 字</span>
                <span><b>{{ fmtNum(stats.views) }}</b> 阅读</span>
              </div>
            </div>
          </section>

          <section class="panel-block">
            <div class="section-head">
              <h2><Icon name="database" :size="16" /> 我的知识库</h2>
              <button class="link-btn" @click="openBaseModal()"><Icon name="plus" :size="14" /> 新建</button>
            </div>
            <div class="base-grid">
              <article v-for="b in bases" :key="b.id" class="base-card" @click="enterBase(b.id)">
                <span class="base-card-glow" :style="{ background: gradient(baseColor(b)) }"></span>
                <div class="base-card-top">
                  <span class="base-avatar" :style="{ background: gradient(baseColor(b)) }">{{ initial(b.name) }}</span>
                  <div class="base-card-id">
                    <b>{{ b.name }}</b>
                    <span>{{ b.doc_count }} 篇 · {{ timeAgo(b.updated_at) }}</span>
                  </div>
                </div>
                <p class="base-desc">{{ b.description || '暂无描述，点击进入整理文档' }}</p>
                <div class="base-card-foot" @click.stop>
                  <button class="link-btn" @click="enterBase(b.id)">打开 <Icon name="arrow-right" :size="12" /></button>
                  <div class="row-actions">
                    <button class="icon-btn" title="编辑" @click="openBaseModal(b)"><Icon name="edit" :size="14" /></button>
                    <button class="icon-btn danger" title="删除" @click="askDeleteBase(b)"><Icon name="trash" :size="14" /></button>
                  </div>
                </div>
              </article>
              <button class="base-card create" @click="openBaseModal()">
                <span class="base-avatar ghost"><Icon name="plus" :size="20" /></span>
                <div class="base-card-id"><b>新建知识库</b><span>按主题组织资料</span></div>
              </button>
            </div>
          </section>

          <div class="home-cols">
            <section class="panel-block">
              <div class="section-head">
                <h2><Icon name="clock" :size="16" /> 最近更新</h2>
                <button class="link-btn" @click="openLibrary">全部 <Icon name="arrow-right" :size="12" /></button>
              </div>
              <div v-if="stats.recent && stats.recent.length" class="doc-rows">
                <button v-for="item in stats.recent" :key="item.id" class="doc-row" @click="openDoc(item.id)">
                  <span class="doc-ico" :class="{ pin: item.pinned }"><Icon :name="item.pinned ? 'pin' : 'file'" :size="15" /></span>
                  <span class="doc-row-main">
                    <b>{{ item.title }}</b>
                    <small>{{ item.base_name || '默认知识库' }} · {{ timeAgo(item.updated_at) }}</small>
                  </span>
                  <span v-if="item.starred" class="star-on"><Icon name="star" :size="13" /></span>
                  <Icon name="chevron-right" :size="14" class="doc-row-arrow" />
                </button>
              </div>
              <div v-else class="empty-inline">
                <Icon name="file" :size="24" />
                <b>还没有文档</b>
                <p>新建一篇，或导入 txt / md / pdf / docx。</p>
                <button class="btn primary sm" @click="openCreateDoc()"><Icon name="plus" :size="14" /> 新建文档</button>
              </div>
            </section>

            <section class="panel-block">
              <div class="section-head">
                <h2><Icon name="star" :size="16" /> 我的收藏</h2>
                <button class="link-btn" @click="openStarred">全部 <Icon name="arrow-right" :size="12" /></button>
              </div>
              <div v-if="stats.favorites && stats.favorites.length" class="doc-rows">
                <button v-for="item in stats.favorites" :key="item.id" class="doc-row" @click="openDoc(item.id)">
                  <span class="doc-ico star"><Icon name="star" :size="14" /></span>
                  <span class="doc-row-main">
                    <b>{{ item.title }}</b>
                    <small>{{ item.base_name || '默认知识库' }} · {{ timeAgo(item.updated_at) }}</small>
                  </span>
                  <Icon name="chevron-right" :size="14" class="doc-row-arrow" />
                </button>
              </div>
              <div v-else class="empty-inline">
                <Icon name="star" :size="24" />
                <b>暂无收藏</b>
                <p>在文档右上角点击收藏，方便随时取用。</p>
              </div>
            </section>
          </div>

          <section v-if="stats.tags && stats.tags.length" class="panel-block">
            <div class="section-head"><h2><Icon name="tag" :size="16" /> 标签云</h2></div>
            <div class="tag-cloud big">
              <button v-for="tg in stats.tags" :key="tg.name" @click="openTag(tg.name)">
                #{{ tg.name }}<em>{{ tg.count }}</em>
              </button>
            </div>
          </section>
        </div>



        <!-- ============ SEARCH ============ -->
        <div v-else-if="nav === 'search'" class="list-view">
          <div class="section-head">
            <h2><Icon name="search" :size="16" /> “{{ lastQuery }}” 的搜索结果</h2>
            <span class="result-count">{{ resultTotal }} 条 · {{ resultTook }}ms</span>
          </div>
          <div v-if="searching && !results.length" class="loading-block"><span class="spin"><Icon name="refresh" :size="20" /></span> 正在检索…</div>
          <div v-else-if="!results.length" class="empty-inline large">
            <Icon name="search" :size="30" />
            <b>没有找到相关内容</b>
            <p>换个关键词，或到知识库中补充资料。</p>
            <button class="btn primary sm" @click="openCreateDoc()"><Icon name="plus" :size="14" /> 新建文档</button>
          </div>
          <div v-else class="result-list">
            <article v-for="hit in results" :key="hit.id" class="result" @click="openDoc(hit.id)">
              <div class="result-top">
                <span class="doc-ico" :class="{ pin: hit.pinned }"><Icon :name="hit.pinned ? 'pin' : 'file'" :size="15" /></span>
                <button class="result-title" @click.stop="openDoc(hit.id)">{{ hit.title }}</button>
                <span class="score">{{ hit.score }}</span>
              </div>
              <p class="result-snippet" v-html="highlight(hit.snippet, resultTerms)"></p>
              <div class="result-foot">
                <span class="base-pill"><span class="cdot" :style="{ background: baseColorBy(hit.base_id, hit.base_name) }"></span>{{ hit.base_name || '默认知识库' }}</span>
                <span class="meta-item"><Icon name="clock" :size="12" /> {{ timeAgo(hit.updated_at) }}</span>
                <span v-for="tag in (hit.tags || []).slice(0, 3)" :key="tag" class="tag">#{{ tag }}</span>
              </div>
            </article>
          </div>
        </div>

        <!-- ============ STARRED / TAGS LISTS ============ -->
        <div v-else-if="nav === 'starred' || nav === 'tags' || nav === 'library'" class="list-view">
          <div class="section-head">
            <h2 v-if="nav === 'library'"><Icon name="layers" :size="16" /> 全部文档</h2>
            <h2 v-else-if="nav === 'starred'"><Icon name="star" :size="16" /> 我的收藏</h2>
            <h2 v-else><Icon name="tag" :size="16" /> {{ activeTag ? `#${activeTag}` : '全部标签' }}</h2>
            <span v-if="nav === 'starred' || nav === 'library'" class="result-count">{{ globalTotal }} 篇</span>
          </div>

          <div v-if="nav === 'tags' && !activeTag" class="tag-cloud panel-cloud">
            <button v-for="tg in stats.tags" :key="tg.name" @click="openTag(tg.name)">#{{ tg.name }}<em>{{ tg.count }}</em></button>
          </div>

          <template v-if="nav === 'starred' || nav === 'library' || activeTag">
            <div v-if="globalLoading" class="loading-block"><span class="spin"><Icon name="refresh" :size="20" /></span> 正在加载…</div>
            <div v-else-if="!globalDocs.length" class="empty-inline large">
              <Icon :name="nav === 'starred' ? 'star' : nav === 'library' ? 'file' : 'tag'" :size="30" />
              <b>{{ nav === 'starred' ? '还没有收藏' : nav === 'library' ? '还没有文档' : '该标签下暂无文档' }}</b>
              <p>{{ nav === 'starred' ? '在文档中点击收藏，方便随时取用。' : nav === 'library' ? '新建文档或导入文件，开始积累知识。' : '给文档添加标签后会自动汇总到这里。' }}</p>
            </div>
            <div v-else class="doc-grid">
              <article v-for="item in globalDocs" :key="item.id" class="doc-card grid" @click="openDoc(item.id)">
                <span class="doc-card-ico" :class="{ pin: item.pinned }"><Icon :name="item.pinned ? 'pin' : 'file'" :size="16" /></span>
                <div class="doc-card-body">
                  <div class="doc-card-title">
                    <b>{{ item.title }}</b>
                    <span v-if="item.starred" class="star-on"><Icon name="star" :size="12" /></span>
                  </div>
                  <p class="doc-card-desc">{{ item.summary || '—' }}</p>
                  <div class="doc-card-meta">
                    <span class="meta-item"><Icon name="database" :size="11" /> {{ item.base_name || '默认知识库' }}</span>
                    <span class="meta-item"><Icon name="clock" :size="11" /> {{ timeAgo(item.updated_at) }}</span>
                  </div>
                </div>
                <div class="doc-card-actions" @click.stop>
                  <button v-if="nav === 'starred'" class="icon-btn" title="取消收藏" @click="toggleStarDoc(item.id)"><Icon name="star" :size="14" class="star-on-icon" /></button>
                </div>
              </article>
            </div>
          </template>
        </div>

        <!-- ============ HTML PAGES ============ -->
        <div v-else-if="nav === 'html'" class="list-view html-view">
          <div class="section-head">
            <h2><Icon name="code" :size="16" /> HTML页面</h2>
            <span class="result-count">{{ htmlTotal }} 个页面</span>
          </div>
          <div class="html-toolbar">
            <div class="html-search">
              <Icon name="search" :size="15" />
              <input v-model="htmlQuery" placeholder="搜索 HTML 页面标题或描述…" @input="onHtmlQueryInput" @keydown.enter.prevent="loadHtmlPages(1)" />
              <button v-if="htmlQuery" class="clear-mini" @click="resetHtmlSearch"><Icon name="close" :size="12" /></button>
            </div>
            <select v-model.number="htmlPageSize" class="html-size" @change="loadHtmlPages(1)">
              <option :value="12">12 / 页</option>
              <option :value="24">24 / 页</option>
              <option :value="48">48 / 页</option>
            </select>
            <button type="button" class="btn ghost sm html-dir-btn" title="打开 HTML 源文件所在目录" @click="openHtmlSourcesDir">
              <Icon name="folder" :size="14" /> 打开源文件路径
            </button>
          </div>
          <div v-if="htmlLoading" class="loading-block"><span class="spin"><Icon name="refresh" :size="20" /></span> 正在加载 HTML 页面…</div>
          <div v-else-if="!htmlPages.length" class="empty-inline large">
            <Icon name="code" :size="30" />
            <b>还没有 HTML 页面</b>
            <p>在 AI 对话框输入 #，选择「HTML页面」，让 AI 生成精美页面；生成后会自动出现在这里并归属到知识库。</p>
          </div>
          <div v-else class="html-grid">
            <article v-for="item in htmlPages" :key="item.id" class="html-card" :class="{ deleted: item.exists === false }" @click="openHtmlPage(item)">
              <span class="html-card-ico"><Icon name="code" :size="18" /></span>
              <div class="html-card-body">
                <div class="html-card-title">
                  <b>{{ item.title }}</b>
                  <span v-if="item.exists === false" class="html-deleted-pill">源文件已删除</span>
                  <template v-else>
                    <button type="button" class="html-locate-btn" title="打开源文件位置" @click.stop="openHtmlLocation(item)">
                      <Icon name="folder" :size="12" /> 源文件
                    </button>
                    <span class="html-open-pill">打开 <Icon name="arrow-right" :size="11" /></span>
                  </template>
                  <button type="button" class="html-delete-btn" title="删除 HTML 页面" @click.stop="askDeleteHtml(item)">
                    <Icon name="trash" :size="12" />
                  </button>
                </div>
                <p class="html-card-desc">{{ item.description || 'AI 生成的独立 HTML 页面' }}</p>
                <div class="doc-card-meta">
                  <span class="meta-item"><Icon name="database" :size="11" /> {{ item.base_name || '默认知识库' }}</span>
                  <span class="meta-item"><Icon name="clock" :size="11" /> {{ timeAgo(item.updated_at || item.created_at) }}</span>
                  <span class="meta-item">{{ fmtSize(item.size) }}</span>
                </div>
              </div>
            </article>
          </div>
          <div v-if="!htmlLoading && htmlPages.length" class="html-pager">
            <span class="pager-info">第 {{ htmlPage }} / {{ htmlTotalPages }} 页 · 共 {{ htmlTotal }} 个页面</span>
            <div class="pager-btns">
              <button type="button" class="pager-btn" :disabled="htmlPage <= 1" @click="htmlGoPage(htmlPage - 1)">上一页</button>
              <template v-for="(item, index) in htmlPageList" :key="`${item}-${index}`">
                <span v-if="item === '…'" class="pager-ellipsis">…</span>
                <button
                  v-else
                  type="button"
                  class="pager-btn num"
                  :class="{ active: item === htmlPage }"
                  @click="htmlGoPage(item)"
                >
                  {{ item }}
                </button>
              </template>
              <button type="button" class="pager-btn" :disabled="htmlPage >= htmlTotalPages" @click="htmlGoPage(htmlPage + 1)">下一页</button>
            </div>
            <div class="pager-jump">
              <span>跳至</span>
              <input v-model="htmlJump" inputmode="numeric" placeholder="页码" @keydown.enter.prevent="htmlJumpTo" />
              <button type="button" class="pager-btn" @click="htmlJumpTo">前往</button>
            </div>
          </div>
        </div>
      </div>

    </section>

    <div v-if="rowMenu.open" class="tree-menu-scrim" @click="closeRowMenu" @contextmenu.prevent="closeRowMenu"></div>
    <div v-if="rowMenu.open" class="tree-menu" :style="{ left: `${rowMenu.x}px`, top: `${rowMenu.y}px` }" @click.stop>
      <button @click="quickCreateChild(rowMenu.row, rowMenu.baseId)">
        <Icon name="plus" :size="14" /> {{ rowMenu.kind === 'doc' ? '新建子页面' : '新建文档' }}
      </button>
      <button @click="renameFromMenu"><Icon name="edit" :size="14" /> 重命名</button>
      <button v-if="rowMenu.kind === 'doc'" @click="duplicateFromMenu"><Icon name="copy" :size="14" /> 复制</button>
      <button v-if="rowMenu.kind === 'doc'" @click="starFromMenu">
        <Icon name="star" :size="14" /> {{ rowMenu.row?.doc?.starred ? '取消收藏' : '收藏' }}
      </button>
      <span class="more-sep"></span>
      <button class="danger" @click="deleteFromMenu"><Icon name="trash" :size="14" /> 删除</button>
    </div>


    <!-- ============ CREATE DOC MODAL ============ -->
    <div v-if="createModal.open" class="overlay" @click.self="createModal.open = false">
      <div class="modal sm">
        <div class="modal-head">
          <h3><Icon name="file" :size="16" /> 新建文档</h3>
          <button class="icon-x" @click="createModal.open = false"><Icon name="close" :size="16" /></button>
        </div>
        <div class="modal-body">
          <p class="create-tip">选择新文档的归属位置</p>
          <div class="create-choices">
            <button
              type="button"
              class="create-choice"
              :class="{ active: createModal.baseId === '' }"
              @click="createModal.baseId = ''"
            >
              <span class="choice-radio" :class="{ on: createModal.baseId === '' }"></span>
              <span class="choice-main">
                <b>默认知识库</b>
                <small>默认收纳未归属具体知识库的文档，可随时移动到其他知识库</small>
              </span>
              <em>默认</em>
            </button>
            <button
              v-for="b in bases"
              :key="b.id"
              type="button"
              class="create-choice"
              :class="{ active: createModal.baseId === b.id }"
              @click="createModal.baseId = b.id"
            >
              <span class="choice-radio" :class="{ on: createModal.baseId === b.id }"></span>
              <span class="choice-dot" :style="{ background: baseColor(b) }"></span>
              <span class="choice-main">
                <b>{{ b.name }}</b>
                <small>{{ b.doc_count }} 篇文档{{ b.description ? ` · ${b.description}` : '' }}</small>
              </span>
            </button>
          </div>
        </div>
        <div class="modal-foot">
          <button class="btn ghost" @click="createModal.open = false">取消</button>
          <button class="btn primary" :disabled="createModal.saving" @click="confirmCreateDoc">
            <Icon name="plus" :size="14" /> {{ createModal.saving ? '创建中…' : '创建' }}
          </button>
        </div>
      </div>
    </div>

    <!-- ============ BASE MODAL ============ -->
    <div v-if="baseModal" class="overlay" @click.self="baseModal = false">
      <div class="modal sm">
        <div class="modal-head">
          <h3><Icon name="database" :size="16" /> {{ baseForm.id ? '编辑知识库' : '新建知识库' }}</h3>
          <button class="icon-x" @click="baseModal = false"><Icon name="close" :size="16" /></button>
        </div>
        <div class="modal-body">
          <label class="field"><span>名称</span><input v-model="baseForm.name" placeholder="例如：产品知识库" /></label>
          <label class="field"><span>描述</span><textarea v-model="baseForm.description" rows="2" placeholder="这个知识库收录什么内容…"></textarea></label>
          <label class="field">
            <span>主题色</span>
            <div class="swatches">
              <button v-for="c in palette" :key="c" class="swatch" :class="{ active: baseForm.color === c }" :style="{ background: c }" @click="baseForm.color = c"></button>
            </div>
          </label>
        </div>
        <div class="modal-foot">
          <button v-if="baseForm.id" class="btn danger ghost" @click="askDeleteBase(baseForm)">删除</button>
          <span class="sp"></span>
          <button class="btn ghost" @click="baseModal = false">取消</button>
          <button class="btn primary" :disabled="saving" @click="saveBase"><Icon name="save" :size="14" /> 保存</button>
        </div>
      </div>
    </div>

    <!-- ============ FOLDER MODAL ============ -->
    <div v-if="folderModal" class="overlay" @click.self="folderModal = false">
      <div class="modal sm">
        <div class="modal-head">
          <h3><Icon name="folder" :size="16" /> {{ folderForm.id ? '编辑文件夹' : '新建文件夹' }}</h3>
          <button class="icon-x" @click="folderModal = false"><Icon name="close" :size="16" /></button>
        </div>
        <div class="modal-body">
          <label class="field"><span>文件夹名称</span><input v-model="folderForm.name" placeholder="例如：产品文档" @keydown.enter="saveFolder" /></label>
        </div>
        <div class="modal-foot">
          <button class="btn ghost" @click="folderModal = false">取消</button>
          <button class="btn primary" :disabled="saving" @click="saveFolder"><Icon name="save" :size="14" /> 保存</button>
        </div>
      </div>
    </div>


    <!-- ============ CONFIRM ============ -->
    <div v-if="confirm.open" class="overlay" @click.self="confirm.open = false">
      <div class="modal sm">
        <div class="modal-head">
          <h3><span class="warn-dot"><Icon name="alert" :size="15" /></span>确认删除</h3>
          <button class="icon-x" @click="confirm.open = false"><Icon name="close" :size="16" /></button>
        </div>
        <div class="modal-body">
          <p v-if="confirm.kind === 'base'" class="confirm-text">删除知识库「{{ confirm.title }}」及其全部 {{ baseDocCount(confirm.id) }} 篇文档？此操作不可撤销。</p>
          <p v-else-if="confirm.kind === 'folder'" class="confirm-text">删除文件夹「{{ confirm.title }}」？其中的文档会移到根目录。</p>
          <p v-else-if="confirm.kind === 'html'" class="confirm-text">
            确定删除 HTML 页面「{{ confirm.title }}」吗？
            <template v-if="confirm.extra">当前源文件已不存在，将删除该链接记录。</template>
            <template v-else>将同时删除 HTML 源文件和知识库中的链接记录，此操作不可恢复。</template>
          </p>
          <p v-else class="confirm-text">
            删除文档「{{ confirm.title }}」？<template v-if="confirm.extra">该文档包含 {{ confirm.extra }} 个子文档，将一并移入回收站；</template>删除后可在知识库回收站中恢复。
          </p>
        </div>
        <div class="modal-foot">
          <button class="btn ghost" @click="confirm.open = false">取消</button>
          <button class="btn danger solid" @click="confirmDelete"><Icon name="trash" :size="14" /> 删除</button>
        </div>
      </div>
    </div>

    <input
      ref="fileInput"
      type="file"
      hidden
      accept=".txt,.md,.markdown,.pdf,.docx,.html,.htm,.json,.csv,.log,.xml,.yaml,.yml,text/*,application/pdf"
      @change="uploadFile"
    />
  </div>
</template>

<style scoped>
.kb {
  flex: 1;
  min-height: 0;
  display: grid;
  grid-template-columns: 286px minmax(0, 1fr);
  height: 100%;
  background: radial-gradient(1200px 600px at 82% -10%, color-mix(in srgb, var(--brand) 10%, transparent), transparent 60%);
}
.kb.doc-mode {
  --brand: #3370ff;
  --brand-2: #3b82f6;
  --brand-soft: rgba(51, 112, 255, .1);
  --brand-line: rgba(51, 112, 255, .32);
  background: var(--surface);
}
.kb.doc-mode .kb-side { background: var(--surface-2); border-right: 1px solid var(--line); backdrop-filter: none; }
.kb.doc-mode .kb-scroll { background: var(--surface); }
.kb.doc-mode .reader-bar { background: var(--surface); backdrop-filter: none; border-bottom: 1px solid var(--line); }
.kb.doc-mode .reader-head { border-bottom: none; padding-bottom: 8px; margin-bottom: 6px; }
.kb.doc-mode .reader-title,
.kb.doc-mode .doc-title-input { font-size: 32px; letter-spacing: -.02em; }
.kb.doc-mode .reader-grid { grid-template-columns: minmax(0, 820px) 210px; gap: 36px; }
.kb.doc-mode .reader-grid.no-toc { grid-template-columns: minmax(0, 820px); }
.kb.doc-mode .reader-card { padding-top: 0; }
.kb.doc-mode .doc-editor.markdown-body { font-size: 16px; line-height: 1.75; }
.kb.doc-mode .doc-editor.markdown-body :deep(h1) { font-size: 28px; }
.kb.doc-mode .doc-editor.markdown-body :deep(h2) { font-size: 22px; }
.kb.doc-mode .doc-editor.markdown-body :deep(h3) { font-size: 18px; }
.kb.doc-mode .doc-toolbar { position: static; top: auto; border: none; background: transparent; padding: 2px 0 8px; margin-bottom: 10px; backdrop-filter: none; }
.kb.doc-mode .doc-toolbar button { color: var(--muted); }
.kb.doc-mode .doc-toolbar button:hover { background: var(--surface-2); color: var(--ink); }
.kb.doc-mode .doc-toolbar .tb-setting { color: var(--muted); }
.kb.doc-mode .toc { top: 66px; }
.kb.doc-mode .toc-title { text-transform: none; letter-spacing: .02em; font-size: 12px; }
.kb.doc-mode .doc-editor ::selection { background: rgba(51, 112, 255, .18); }
.kb.doc-mode .share-btn { background: #3370ff; box-shadow: 0 2px 8px rgba(51, 112, 255, .24); }
.kb.doc-mode .share-btn:hover { filter: brightness(1.05); }

/* ---------- Sidebar ---------- */
.kb-side {
  display: flex;
  flex-direction: column;
  min-height: 0;
  border-right: 1px solid var(--line);
  background: color-mix(in srgb, var(--surface) 74%, transparent);
  backdrop-filter: blur(18px);
}
.side-head { display: flex; align-items: center; justify-content: space-between; gap: 10px; padding: 16px 16px 12px; }
.side-brand { display: flex; align-items: center; gap: 10px; min-width: 0; }
.side-logo { width: 36px; height: 36px; border-radius: 11px; display: grid; place-items: center; color: #fff; background: var(--brand-gradient-vivid); box-shadow: 0 8px 20px color-mix(in srgb, var(--brand) 34%, transparent); flex-shrink: 0; }
.side-brand-text { min-width: 0; line-height: 1.25; }
.side-brand-text b { display: block; font-size: 14.5px; letter-spacing: .01em; }
.side-brand-text span { display: block; font-size: 10.5px; color: var(--muted); letter-spacing: .08em; text-transform: uppercase; }
.side-close { display: none; }
.side-scroll { flex: 1; min-height: 0; overflow-y: auto; padding: 4px 12px 16px; }

.side-search { display: flex; align-items: center; gap: 8px; padding: 8px 11px; border: 1px solid var(--line); border-radius: 10px; background: var(--surface-2); color: var(--muted); margin-bottom: 10px; }
.side-search:focus-within { border-color: var(--brand-line); box-shadow: 0 0 0 3px var(--brand-soft); }
.side-search input { flex: 1; min-width: 0; border: none; background: transparent; color: var(--ink); font-size: 12.5px; }
.side-search input:focus { outline: none; }
.clear-mini { border: none; background: transparent; color: var(--muted); cursor: pointer; display: grid; place-items: center; width: 20px; height: 20px; border-radius: 6px; }
.clear-mini:hover { background: var(--surface-3); color: var(--ink); }
.side-nav button.active { background: var(--brand-soft); color: var(--brand); font-weight: 600; }

.kb-side, .kb-toolbar, .hero-brand-text h1, .section-head { user-select: none; -webkit-user-select: none; }
.side-group { margin-top: 6px; }
.side-group-head { display: flex; align-items: center; justify-content: space-between; padding: 0 8px; margin: 12px 0 6px; font-size: 10.5px; letter-spacing: .12em; text-transform: uppercase; color: var(--faint); font-weight: 650; }
.mini-add { border: none; background: transparent; color: var(--muted); cursor: pointer; display: grid; place-items: center; width: 20px; height: 20px; border-radius: 6px; }
.mini-add:hover { background: var(--surface-3); color: var(--brand); }
.base-list { display: flex; flex-direction: column; gap: 2px; }
.base-entry { min-width: 0; }
.base-row { position: relative; }
.base-grip { flex: 0 0 auto; width: 14px; color: var(--faint); font-size: 11px; line-height: 1; letter-spacing: -2px; cursor: grab; opacity: .45; user-select: none; transition: opacity .12s, color .12s; }
.base-row:hover .base-grip { opacity: 1; color: var(--ink-2); }
.base-row:active .base-grip { cursor: grabbing; }
.base-row.dragging { opacity: .45; }
.base-row.drop-before::before,
.base-row.drop-after::after { content: ""; position: absolute; left: 8px; right: 8px; height: 2px; border-radius: 2px; background: var(--brand); pointer-events: none; z-index: 2; }
.base-row.drop-before::before { top: -1px; }
.base-row.drop-after::after { bottom: -1px; }
.base-row { display: flex; align-items: center; border-radius: 9px; transition: .14s; }
.base-row:hover { background: var(--surface-2); }
.base-row.active { background: var(--brand-soft); }
.base-main { display: flex; align-items: center; gap: 9px; flex: 1; min-width: 0; border: none; background: transparent; color: var(--ink-2); padding: 8px 6px 8px 10px; font-size: 13px; cursor: pointer; text-align: left; font-family: inherit; }
.base-row.active .base-main { color: var(--brand); font-weight: 600; }
.base-dot { width: 9px; height: 9px; border-radius: 3px; flex-shrink: 0; }
.base-name { flex: 1; min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.base-count { font-size: 10.5px; color: var(--muted); background: var(--surface-3); padding: 1px 7px; border-radius: 99px; }
.base-caret { border: none; background: transparent; color: var(--faint); cursor: pointer; width: 26px; height: 30px; display: grid; place-items: center; border-radius: 7px; }
.base-add { border: none; background: transparent; color: var(--faint); cursor: pointer; width: 24px; height: 28px; display: grid; place-items: center; border-radius: 6px; opacity: 0; transition: .12s; }
.base-row:hover .base-add { opacity: 1; }
.base-add:hover { background: var(--surface-3); color: var(--brand); }
.base-caret svg { transition: transform .18s; }
.base-caret.open svg { transform: rotate(180deg); }
.base-caret:hover { background: var(--surface-3); color: var(--ink); }
.folder-tree { padding: 2px 0 6px; display: flex; flex-direction: column; gap: 1px; }
.folder-row { display: flex; align-items: center; gap: 8px; border: none; background: transparent; color: var(--muted); padding: 6px 10px; border-radius: 7px; font-size: 12.5px; cursor: pointer; text-align: left; font-family: inherit; width: 100%; transition: .12s; }
.folder-row:hover { background: var(--surface-2); color: var(--ink); }
.folder-row.active { background: var(--surface-3); color: var(--brand); }
.folder-row svg { flex-shrink: 0; }
.folder-count { font-size: 10px; color: var(--faint); }
.folder-empty { font-size: 11.5px; color: var(--faint); padding: 4px 10px 4px 30px; }
.folder-row.drop-root { background: var(--brand-soft); color: var(--brand); box-shadow: inset 0 0 0 1px var(--brand-line); }
.tree-row { position: relative; display: flex; align-items: center; gap: 6px; padding: 6px 8px 6px 10px; border-radius: 7px; color: var(--muted); font-size: 12.5px; cursor: grab; user-select: none; transition: background .12s, color .12s; }
.tree-row:hover { background: var(--surface-2); color: var(--ink); }
.tree-row.active { background: var(--surface-3); color: var(--brand); font-weight: 600; }
.tree-row.dragging { opacity: .4; }
.tree-row.drop-inside { background: var(--brand-soft); color: var(--brand); box-shadow: inset 0 0 0 1px var(--brand-line); }
.tree-row.drop-before::before, .tree-row.drop-after::after { content: ''; position: absolute; left: 10px; right: 10px; height: 2px; background: var(--brand); border-radius: 2px; box-shadow: 0 0 6px var(--brand); }
.tree-row.drop-before::before { top: -1px; }
.tree-row.drop-after::after { bottom: -1px; }
.tree-caret { flex-shrink: 0; width: 18px; height: 20px; border: none; background: transparent; color: var(--faint); cursor: pointer; display: grid; place-items: center; border-radius: 5px; padding: 0; }
.tree-caret svg { transition: transform .16s; }
.tree-caret.open svg { transform: rotate(90deg); }
.tree-caret:hover { background: var(--surface-3); color: var(--ink); }
.tree-caret-spacer { width: 18px; flex-shrink: 0; }
.tree-icon { flex-shrink: 0; }
.tree-label { flex: 1; min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.tree-pin { color: var(--brand); display: inline-flex; flex-shrink: 0; }
.tree-actions { position: absolute; right: 6px; top: 50%; transform: translateY(-50%); display: inline-flex; align-items: center; gap: 1px; opacity: 0; transition: opacity .12s; padding-left: 12px; border-radius: 6px; background: linear-gradient(90deg, transparent, var(--surface-2) 30%); }
.tree-row:hover .tree-actions, .tree-row.active .tree-actions { opacity: 1; }
.tree-row.active .tree-actions { background: linear-gradient(90deg, transparent, var(--surface-3) 30%); }
.tree-act { width: 20px; height: 20px; border: none; background: transparent; color: var(--muted); cursor: pointer; display: grid; place-items: center; border-radius: 5px; padding: 0; }
.tree-act:hover { background: var(--surface-3); color: var(--brand); }
.tree-rename { flex: 1; min-width: 0; border: 1px solid var(--brand); border-radius: 6px; background: var(--surface); color: var(--ink); font-size: 12.5px; font-family: inherit; padding: 2px 6px; outline: none; box-shadow: 0 0 0 3px var(--brand-soft); }
.side-empty { font-size: 12px; color: var(--faint); padding: 12px; text-align: center; }

.tree-menu-scrim { position: fixed; inset: 0; z-index: 110; }
.tree-menu { position: fixed; z-index: 111; width: 196px; display: flex; flex-direction: column; gap: 1px; padding: 6px; border: 1px solid var(--line); border-radius: 10px; background: var(--surface); box-shadow: var(--shadow-soft); }
.tree-menu button { display: flex; align-items: center; gap: 9px; width: 100%; border: none; background: transparent; color: var(--ink-2); text-align: left; padding: 8px 10px; border-radius: 7px; font-size: 12.5px; font-family: inherit; cursor: pointer; }
.tree-menu button:hover { background: var(--surface-2); color: var(--ink); }
.tree-menu button.danger { color: var(--bad); }
.tree-menu button.danger:hover { background: var(--bad-soft); }

.kb-scrim { display: none; }

/* ---------- Body / toolbar ---------- */
.kb-body { display: flex; flex-direction: column; min-width: 0; min-height: 0; }
.kb-toolbar { display: flex; align-items: center; gap: 12px; padding: 11px 20px; border-bottom: 1px solid var(--line); background: color-mix(in srgb, var(--surface) 72%, transparent); backdrop-filter: blur(14px); flex-shrink: 0; }
.kb-toolbar.is-home { border-bottom: none; background: transparent; backdrop-filter: none; padding-top: 8px; padding-bottom: 0; }
.kb-toolbar .menu-btn { display: none; }
.kb-toolbar .side-open-btn { display: none; }
.crumbs { display: flex; align-items: center; gap: 6px; min-width: 0; flex-shrink: 1; }
.crumb { font-size: 13px; color: var(--muted); max-width: 180px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.crumb.last { color: var(--ink); font-weight: 600; max-width: 320px; }
.crumb-sep { color: var(--faint); font-size: 12px; }
.tool-search { flex: 1; max-width: 460px; margin: 0 auto; display: flex; align-items: center; gap: 9px; padding: 7px 12px; border: 1px solid var(--line); border-radius: 999px; background: var(--surface-2); color: var(--muted); }
.tool-search:focus-within { border-color: var(--brand-line); box-shadow: 0 0 0 3px var(--brand-soft); }
.tool-search input { flex: 1; min-width: 0; border: none; background: transparent; color: var(--ink); font-size: 13px; }
.tool-search input:focus { outline: none; }
.tool-actions { display: flex; gap: 8px; flex-shrink: 0; }

.kb-scroll { flex: 1; min-height: 0; overflow-y: auto; padding: 22px 26px 80px; }

/* ---------- Buttons ---------- */
.btn { display: inline-flex; align-items: center; justify-content: center; gap: 6px; border: 1px solid var(--line); background: var(--surface-2); color: var(--ink); padding: 8px 14px; border-radius: 9px; cursor: pointer; font-size: 13px; font-weight: 550; transition: .16s; white-space: nowrap; font-family: inherit; }
.btn:hover:not(:disabled) { border-color: var(--brand-line); color: var(--brand); }
.btn.sm { padding: 6px 12px; font-size: 12.5px; }
.btn.primary { background: var(--brand-gradient, var(--brand)); border-color: transparent; color: #fff; box-shadow: 0 6px 16px color-mix(in srgb, var(--brand) 24%, transparent); }
.btn.primary:hover:not(:disabled) { filter: brightness(1.06); color: #fff; }
.btn.ghost { background: transparent; }
.btn.danger { color: var(--bad); }
.btn.danger:hover:not(:disabled) { border-color: var(--bad); color: var(--bad); }
.btn.danger.solid { background: var(--bad); border-color: var(--bad); color: #fff; }
.btn:disabled { opacity: .5; cursor: default; }
.icon-btn { border: none; background: transparent; color: var(--muted); cursor: pointer; width: 32px; height: 32px; border-radius: 9px; display: grid; place-items: center; transition: .14s; flex-shrink: 0; }
.icon-btn:hover { background: var(--surface-3); color: var(--ink); }
.icon-btn.danger:hover { background: var(--bad-soft); color: var(--bad); }
.icon-btn.active-star { color: var(--warn); }
.link-btn { display: inline-flex; align-items: center; gap: 5px; border: none; background: transparent; color: var(--brand); font-size: 12.5px; font-weight: 550; cursor: pointer; padding: 4px 6px; border-radius: 7px; font-family: inherit; white-space: nowrap; }
.link-btn:hover { background: var(--brand-soft); }
.link-btn.danger-link { color: var(--bad); }
.link-btn.danger-link:hover { background: var(--bad-soft); }
.pill-btn.danger:hover { border-color: var(--bad); color: var(--bad); background: var(--bad-soft); }

/* ---------- Home ---------- */
.home { display: flex; flex-direction: column; gap: 16px; max-width: 1200px; margin: 0 auto; }
.hero { position: relative; overflow: hidden; border: 1px solid var(--line); border-radius: 20px; padding: 20px 24px; background: linear-gradient(135deg, color-mix(in srgb, var(--brand) 11%, var(--surface)), var(--surface) 58%); display: flex; flex-direction: column; gap: 14px; }
.hero-bg { position: absolute; inset: -70% -6% auto auto; width: 420px; height: 420px; background: var(--brand-gradient-vivid); filter: blur(100px); opacity: .16; pointer-events: none; }
.hero-head { position: relative; display: flex; align-items: flex-start; justify-content: space-between; gap: 16px; flex-wrap: nowrap; }
.hero-brand { display: flex; align-items: center; gap: 12px; min-width: 0; flex: 1 1 auto; }
.hero-logo { width: 44px; height: 44px; border-radius: 13px; display: grid; place-items: center; background: var(--brand-gradient, var(--brand)); color: #fff; box-shadow: 0 8px 20px color-mix(in srgb, var(--brand) 30%, transparent); flex-shrink: 0; }
.hero-brand-text { min-width: 0; }
.hero-brand-text h1 { margin: 0; font-size: clamp(20px, 2.2vw, 25px); line-height: 1.18; letter-spacing: -.03em; }
.hero-brand-text p { margin: 4px 0 0; color: var(--muted); font-size: 12.5px; line-height: 1.5; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
.hero-actions { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; flex-shrink: 0; }

.hero-search { position: relative; display: flex; align-items: center; gap: 10px; padding: 6px 6px 6px 15px; border: 1px solid var(--line-strong); border-radius: 999px; background: var(--surface); box-shadow: var(--shadow-card); width: 100%; max-width: 720px; }
.hero-search:focus-within { border-color: var(--brand); box-shadow: 0 0 0 4px var(--brand-soft); }
.hero-search > svg { color: var(--muted); flex-shrink: 0; }
.hero-search input { flex: 1; min-width: 0; border: none; background: transparent; color: var(--ink); font-size: 14.5px; padding: 8px 0; }
.hero-search input:focus { outline: none; }
.hero-search-btn { display: inline-flex; align-items: center; gap: 6px; border: none; background: var(--brand-gradient, var(--brand)); color: #fff; padding: 9px 18px; border-radius: 999px; font-size: 13px; font-weight: 600; cursor: pointer; font-family: inherit; flex-shrink: 0; }
.hero-search-btn:hover { filter: brightness(1.07); }

.hero-foot { position: relative; display: flex; align-items: center; justify-content: space-between; gap: 12px; flex-wrap: wrap; }
.hero-quick { display: flex; flex-wrap: wrap; align-items: center; gap: 7px; font-size: 12px; color: var(--muted); }
.hero-quick button { border: 1px solid var(--line); background: color-mix(in srgb, var(--surface) 62%, transparent); color: var(--ink-2); padding: 4px 11px; border-radius: 999px; font-size: 12px; cursor: pointer; font-family: inherit; }
.hero-quick button:hover { border-color: var(--brand-line); color: var(--brand); }
.hero-stats { display: flex; align-items: center; gap: 6px; flex-wrap: wrap; }
.hero-stats span { display: inline-flex; align-items: baseline; gap: 4px; padding: 3px 10px; border-radius: 999px; border: 1px solid var(--line); background: color-mix(in srgb, var(--surface) 62%, transparent); font-size: 11.5px; color: var(--muted); }
.hero-stats b { font-size: 12px; color: var(--ink); font-weight: 700; }

.panel-block { border: 1px solid var(--line); border-radius: 18px; background: var(--surface); padding: 18px 20px; }
.section-head { display: flex; align-items: center; justify-content: space-between; gap: 10px; margin-bottom: 14px; }
.section-head h2 { display: flex; align-items: center; gap: 8px; margin: 0; font-size: 14.5px; letter-spacing: -.01em; white-space: nowrap; }
.section-head h2 svg { color: var(--brand); }
.result-count { font-size: 12px; color: var(--muted); }

.base-grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(240px, 1fr)); gap: 12px; }
.base-card { position: relative; overflow: hidden; display: flex; flex-direction: column; gap: 10px; padding: 16px; border: 1px solid var(--line); border-radius: 14px; background: var(--surface-2); cursor: pointer; text-align: left; color: var(--ink); transition: transform .16s, border-color .16s, box-shadow .16s; }
.base-card:hover { transform: translateY(-2px); border-color: var(--brand-line); box-shadow: var(--shadow-card); }
.base-card-glow { position: absolute; top: -40px; right: -30px; width: 120px; height: 120px; border-radius: 50%; filter: blur(38px); opacity: .22; pointer-events: none; }
.base-card-top { display: flex; align-items: center; gap: 11px; position: relative; }
.base-avatar { width: 40px; height: 40px; border-radius: 12px; display: grid; place-items: center; color: #fff; font-weight: 700; font-size: 16px; flex-shrink: 0; box-shadow: inset 0 0 0 1px rgba(255,255,255,.2); }
.base-avatar.lg { width: 56px; height: 56px; font-size: 22px; border-radius: 16px; }
.base-avatar.ghost { background: var(--surface-3); color: var(--muted); box-shadow: none; }
.base-card-id { flex: 1; min-width: 0; display: flex; flex-direction: column; line-height: 1.35; }
.base-card-id b { font-size: 13.5px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.base-card-id span { font-size: 11.5px; color: var(--muted); }
.base-desc { margin: 0; color: var(--muted); font-size: 12px; line-height: 1.55; display: -webkit-box; -webkit-line-clamp: 2; -webkit-box-orient: vertical; overflow: hidden; min-height: 18px; }
.base-card-foot { display: flex; align-items: center; justify-content: space-between; gap: 8px; margin-top: auto; position: relative; }
.base-card.create { flex-direction: row; align-items: center; border-style: dashed; background: transparent; min-height: 96px; }
.base-card.create:hover { background: var(--surface-2); }

.home-cols { display: grid; grid-template-columns: 1fr 1fr; gap: 20px; align-items: start; }

.doc-rows { display: flex; flex-direction: column; gap: 3px; }
.doc-row { display: flex; align-items: center; gap: 11px; padding: 9px; border: none; background: transparent; border-radius: 10px; cursor: pointer; text-align: left; font-family: inherit; color: var(--ink); transition: background .14s; width: 100%; }
.doc-row:hover { background: var(--surface-2); }
.doc-ico { width: 34px; height: 34px; border-radius: 10px; display: grid; place-items: center; background: var(--surface-3); color: var(--muted); flex-shrink: 0; }
.doc-ico.pin { background: var(--brand-soft); color: var(--brand); }
.doc-ico.star { background: var(--warn-soft); color: var(--warn); }
.doc-row-main { flex: 1; min-width: 0; display: flex; flex-direction: column; line-height: 1.35; }
.doc-row-main b { font-size: 13px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.doc-row-main small { font-size: 11.5px; color: var(--muted); }
.doc-row-arrow { color: var(--faint); flex-shrink: 0; }
.star-on { color: var(--warn); display: inline-grid; place-items: center; }
.star-on-icon { color: var(--warn); }

.tag-cloud { display: flex; flex-wrap: wrap; gap: 8px; }
.tag-cloud button { display: inline-flex; align-items: center; gap: 6px; border: 1px solid var(--line); background: var(--surface-2); color: var(--ink-2); padding: 6px 12px; border-radius: 999px; font-size: 12px; cursor: pointer; font-family: inherit; transition: .14s; }
.tag-cloud button:hover { border-color: var(--brand-line); color: var(--brand); background: var(--brand-soft); }
.tag-cloud em { font-style: normal; font-size: 10.5px; color: var(--faint); }
.panel-cloud { padding: 18px; border: 1px solid var(--line); border-radius: 16px; background: var(--surface); }
.filter-tabs button.active { background: var(--brand-soft); border-color: var(--brand-line); color: var(--brand); font-weight: 600; }
.view-toggle button.active { background: var(--surface); color: var(--brand); box-shadow: var(--shadow-card); }
.folder-note .sp { flex: 1; }
.doc-list .doc-card { border: none; border-radius: 0; padding: 11px 14px; align-items: center; background: transparent; }
.doc-list .doc-card + .doc-card { border-top: 1px solid var(--line); }
.doc-list .doc-card:hover { background: var(--surface-2); transform: none; box-shadow: none; }
.doc-list .doc-card-ico { width: 30px; height: 30px; border-radius: 8px; }
.doc-list .doc-card-body { gap: 2px; }
.doc-list .doc-card-title b { font-size: 13.5px; }
.doc-list .doc-card-desc { display: none; }
.doc-list .doc-card-meta { gap: 10px; }
.doc-list .doc-card-actions { opacity: 0; transition: opacity .14s; }
.doc-list .doc-card:hover .doc-card-actions { opacity: 1; }
.doc-grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(280px, 1fr)); gap: 12px; }
.doc-card { display: flex; align-items: flex-start; gap: 12px; padding: 14px 16px; border: 1px solid var(--line); border-radius: 12px; background: var(--surface); cursor: pointer; transition: .16s; }
.doc-card:hover { border-color: var(--brand-line); box-shadow: var(--shadow-card); transform: translateY(-1px); }
.doc-card.grid { flex-direction: column; align-items: stretch; gap: 10px; min-height: 150px; position: relative; }
.doc-card.grid .doc-card-actions { position: absolute; top: 8px; right: 8px; opacity: 0; transition: opacity .14s; }
.doc-card.grid:hover .doc-card-actions { opacity: 1; }
.doc-card-ico { width: 36px; height: 36px; border-radius: 10px; display: grid; place-items: center; background: var(--surface-3); color: var(--muted); flex-shrink: 0; }
.doc-card-ico.pin { background: var(--brand-soft); color: var(--brand); }
.doc-card-body { flex: 1; min-width: 0; display: flex; flex-direction: column; gap: 5px; }
.doc-card-title { display: flex; align-items: center; gap: 7px; }
.doc-card-title b { font-size: 13.5px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.doc-card-desc { margin: 0; color: var(--muted); font-size: 12px; line-height: 1.5; display: -webkit-box; -webkit-line-clamp: 2; -webkit-box-orient: vertical; overflow: hidden; }
.doc-card.grid .doc-card-desc { -webkit-line-clamp: 3; min-height: 36px; }
.doc-card-meta { display: flex; flex-wrap: wrap; align-items: center; gap: 8px; }
.doc-card-actions { display: flex; gap: 2px; flex-shrink: 0; }
.meta-item { display: inline-flex; align-items: center; gap: 4px; font-size: 11px; color: var(--muted); }
.tag { font-size: 11px; color: var(--brand); background: var(--brand-soft); padding: 1px 8px; border-radius: 999px; }
button.tag { border: none; cursor: pointer; font-family: inherit; }
.more-pop button.danger { color: var(--bad); }
.more-pop button.danger:hover { background: var(--bad-soft); }
.more-sep { height: 1px; background: var(--line); margin: 4px 2px; }
.base-pill { display: inline-flex; align-items: center; gap: 6px; font-size: 11.5px; color: var(--ink-2); background: var(--surface-2); border: 1px solid var(--line); padding: 3px 10px; border-radius: 999px; cursor: pointer; font-family: inherit; }
.base-pill:hover { border-color: var(--brand-line); color: var(--brand); }
.cdot { width: 8px; height: 8px; border-radius: 50%; flex-shrink: 0; }
.doc-save-state.saving { color: var(--brand); }
.reader-foot .sp { flex: 1; }
.toc-item.active { color: var(--brand); border-left-color: var(--brand); background: var(--brand-soft); font-weight: 600; }

/* ---------- Search / lists ---------- */
.list-view { max-width: 940px; margin: 0 auto; display: flex; flex-direction: column; gap: 14px; }
.result-list { display: flex; flex-direction: column; gap: 12px; }
.result { border: 1px solid var(--line); border-radius: 16px; background: var(--surface); padding: 16px 18px; cursor: pointer; transition: border-color .16s, box-shadow .16s; }
.result:hover { border-color: var(--brand-line); box-shadow: var(--shadow-card); }
.result-top { display: flex; align-items: center; gap: 10px; }
.result-title { flex: 1; min-width: 0; border: none; background: transparent; color: var(--ink); font-size: 15.5px; font-weight: 650; text-align: left; cursor: pointer; padding: 0; letter-spacing: -.01em; font-family: inherit; }
.result-title:hover { color: var(--brand); }
.score { font-size: 11px; color: var(--faint); font-variant-numeric: tabular-nums; }
.result-snippet { margin: 10px 0 12px; color: var(--ink-2); font-size: 13px; line-height: 1.65; }
.result-snippet :deep(mark) { background: color-mix(in srgb, var(--warn) 34%, transparent); color: var(--ink); border-radius: 3px; padding: 0 2px; }
.result-foot { display: flex; align-items: center; gap: 12px; flex-wrap: wrap; }

/* ---------- Misc ---------- */
.empty-inline { display: flex; flex-direction: column; align-items: center; gap: 8px; padding: 36px 16px; text-align: center; color: var(--muted); }
.empty-inline.large { padding: 64px 18px; border: 1px dashed var(--line); border-radius: 18px; background: color-mix(in srgb, var(--surface) 50%, transparent); }
.empty-inline svg { color: var(--faint); }
.empty-inline b { color: var(--ink); font-size: 14px; }
.empty-inline p { margin: 0 0 6px; font-size: 12.5px; max-width: 360px; }
.loading-block { display: flex; align-items: center; justify-content: center; gap: 10px; padding: 50px; color: var(--muted); font-size: 13px; }
.spin { display: inline-grid; place-items: center; animation: kb-spin 1s linear infinite; color: var(--brand); }
@keyframes kb-spin { to { transform: rotate(360deg); } }
.sp { flex: 1; }

/* ---------- Modals ---------- */
.overlay { position: fixed; inset: 0; background: rgba(0,0,0,.55); backdrop-filter: blur(3px); display: grid; place-items: center; z-index: 120; padding: 16px; }
.modal { width: min(600px, 100%); max-height: 90vh; display: flex; flex-direction: column; background: var(--surface); border: 1px solid var(--line); border-radius: 20px; box-shadow: var(--shadow-soft); overflow: hidden; }
.modal.sm { width: min(460px, 100%); }
.create-tip { margin: 0 0 10px; font-size: 12.5px; color: var(--muted); }
.create-choices { display: flex; flex-direction: column; gap: 8px; max-height: 320px; overflow-y: auto; }
.create-choice { display: flex; align-items: center; gap: 10px; width: 100%; padding: 10px 12px; border: 1px solid var(--line); border-radius: 11px; background: var(--surface-2); color: var(--ink); text-align: left; cursor: pointer; transition: border-color .14s, background .14s, box-shadow .14s; }
.create-choice:hover { border-color: var(--brand-line); }
.create-choice.active { border-color: var(--brand); background: var(--brand-soft); box-shadow: 0 0 0 2px color-mix(in srgb, var(--brand) 14%, transparent); }
.choice-radio { width: 16px; height: 16px; flex: 0 0 16px; border: 2px solid var(--line); border-radius: 50%; display: grid; place-items: center; }
.choice-radio.on { border-color: var(--brand); }
.choice-radio.on::after { content: ""; width: 8px; height: 8px; border-radius: 50%; background: var(--brand); }
.choice-dot { width: 10px; height: 10px; flex: 0 0 10px; border-radius: 3px; }
.choice-main { flex: 1; min-width: 0; display: flex; flex-direction: column; gap: 2px; }
.choice-main b { font-size: 13.5px; font-weight: 600; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.choice-main small { font-size: 11.5px; color: var(--muted); overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.create-choice em { flex: 0 0 auto; font-style: normal; font-size: 11px; color: var(--brand); padding: 1px 7px; border-radius: 99px; background: var(--brand-soft); }
.modal-head { display: flex; align-items: center; justify-content: space-between; gap: 10px; padding: 15px 20px; border-bottom: 1px solid var(--line); flex-shrink: 0; }
.modal-head h3 { margin: 0; font-size: 15px; display: flex; align-items: center; gap: 8px; }
.icon-x { border: none; background: transparent; color: var(--muted); cursor: pointer; width: 30px; height: 30px; border-radius: 8px; display: grid; place-items: center; }
.icon-x:hover { background: var(--surface-2); color: var(--ink); }
.warn-dot { display: inline-grid; place-items: center; width: 26px; height: 26px; border-radius: 8px; background: var(--bad-soft); color: var(--bad); }
.modal-body { padding: 18px 20px; overflow: auto; }
.confirm-text { margin: 0; font-size: 13.5px; line-height: 1.6; color: var(--ink); }
.modal-foot { display: flex; align-items: center; gap: 10px; padding: 13px 20px; border-top: 1px solid var(--line); background: var(--surface-2); flex-shrink: 0; }
.modal-foot .sp { flex: 1; }
.segmented.mini button.active { background: var(--brand-gradient, var(--brand)); color: #fff; }
.ec-status.saving { color: var(--brand); border-color: var(--brand-line); background: var(--brand-soft); }
.slash-item:hover, .slash-item.active { background: var(--brand-soft); }
.outline-toggle.active { color: var(--brand); background: var(--brand-soft); }
.version-item.active { background: var(--brand-soft); border-color: var(--brand-line); }

/* Form fields */
.field { display: block; margin-bottom: 14px; }
.field > span { display: block; font-size: 12px; color: var(--muted); margin-bottom: 6px; }
.field input, .field textarea, .field select { width: 100%; background: var(--surface-2); border: 1px solid var(--line); color: var(--ink); padding: 10px 12px; border-radius: 8px; font-size: 13.5px; font-family: inherit; }
.field input:focus, .field textarea:focus { outline: none; border-color: var(--brand); box-shadow: 0 0 0 3px var(--brand-soft); }
.swatches { display: flex; flex-wrap: wrap; gap: 8px; }
.swatch { width: 30px; height: 30px; border-radius: 9px; border: 2px solid transparent; cursor: pointer; transition: transform .12s; }
.swatch:hover { transform: scale(1.08); }
.swatch.active { border-color: var(--ink); box-shadow: 0 0 0 2px var(--surface), 0 0 0 4px var(--brand-line); }

/* ---------- Desktop: left tree, collapsible ---------- */
@media (min-width: 961px) {
  .kb { grid-template-columns: 280px minmax(0, 1fr); }
  .side-close { display: grid; }
  .kb-toolbar .side-open-btn { display: grid; }
  .kb.side-collapsed { grid-template-columns: minmax(0, 1fr); }
  .kb.side-collapsed .kb-side { display: none; }
}

/* ---------- Responsive ---------- */
@media (max-width: 1120px) {
  .editor-outline { display: none; }
  .reader-grid { grid-template-columns: minmax(0, 1fr) 190px; gap: 28px; }
  .reader-card { padding: 4px 0 32px; }
  .kb.doc-mode .reader-grid { grid-template-columns: minmax(0, 1fr) 180px; gap: 24px; }
}
@media (max-width: 960px) {
  .kb { grid-template-columns: minmax(0, 1fr); }
  .kb.doc-mode .reader-grid, .kb.doc-mode .reader-grid.no-toc { grid-template-columns: minmax(0, 1fr); }
  .kb-side { position: fixed; inset: 0 auto 0 0; width: 290px; z-index: 80; transform: translateX(-100%); transition: transform .24s ease; box-shadow: var(--shadow-soft); }
  .kb-side.open { transform: translateX(0); }
  .side-close { display: grid; }
  .kb-scrim { display: block; position: fixed; inset: 0; z-index: 79; background: rgba(0,0,0,.4); backdrop-filter: blur(2px); }
  .kb-toolbar .menu-btn { display: grid; }
  .kb-toolbar .side-open-btn { display: none; }
  .tree-actions, .base-add { opacity: 1; }
  .home-cols { grid-template-columns: 1fr; }
}
@media (max-width: 720px) {
  .kb-toolbar { padding: 10px 14px; gap: 8px; flex-wrap: wrap; }
  .crumbs { order: 3; width: 100%; }
  .tool-search { order: 2; max-width: none; }
  .crumb { max-width: 40vw; }
  .crumb.last { max-width: 60vw; }
  .kb-scroll { padding: 16px 14px 72px; }
  .hero { padding: 16px; border-radius: 16px; gap: 12px; }
  .hero-head { gap: 12px; flex-wrap: wrap; }
  .hero-brand { flex: 1 1 100%; }
  .hero-brand-text h1 { font-size: 20px; }
  .hero-brand-text p { font-size: 12px; white-space: normal; overflow: visible; }
  .hero-logo { width: 38px; height: 38px; border-radius: 11px; }
  .hero-actions { width: 100%; flex-wrap: nowrap; }
  .hero-actions .btn { flex: 1; min-width: 0; }
  .hero-search { flex-wrap: nowrap; border-radius: 999px; padding: 6px 6px 6px 14px; max-width: none; }
  .hero-search input { flex-basis: auto; font-size: 14px; }
  .hero-search-btn { flex: 0 0 auto; padding: 9px 14px; }
  .hero-foot { flex-direction: column; align-items: stretch; gap: 8px; }
  .hero-quick { flex-wrap: nowrap; overflow-x: auto; padding-bottom: 2px; scrollbar-width: none; }
  .hero-quick::-webkit-scrollbar { display: none; }
  .hero-quick span { display: none; }
  .hero-quick button { flex-shrink: 0; }
  .hero-stats { width: 100%; }
  .base-grid { grid-template-columns: 1fr; }
  .base-banner-actions .btn { flex: 1; }
  .doc-grid { grid-template-columns: 1fr; }
  .doc-card.grid .doc-card-actions { opacity: 1; }
  .doc-list .doc-card-actions { opacity: 1; }
  .modal-foot { flex-wrap: wrap; }
  .modal-foot .btn { flex: 1; }
  .modal-foot .sp { display: none; }
  .hide-sm { display: none; }
}
@media (max-width: 460px) {
  .hero-quick span { display: none; }
  .home-cols { gap: 14px; }
  .panel-block { padding: 15px; }
}
.html-entry.active { color: var(--brand); background: var(--brand-soft); border-color: var(--brand-line); }
.html-toolbar { display: flex; align-items: center; gap: 10px; margin: 12px 0 14px; flex-wrap: wrap; }
.html-search { flex: 1; min-width: 220px; display: flex; align-items: center; gap: 8px; height: 36px; padding: 0 10px; border: 1px solid var(--line); border-radius: 10px; background: var(--surface-2); color: var(--muted); }
.html-search:focus-within { border-color: var(--brand-line); box-shadow: 0 0 0 3px var(--brand-soft); }
.html-search input { flex: 1; min-width: 0; border: none; outline: none; background: transparent; color: var(--ink); font: inherit; font-size: 13px; }
.html-size { height: 36px; padding: 0 10px; border: 1px solid var(--line); border-radius: 10px; background: var(--surface-2); color: var(--ink); font: inherit; font-size: 12.5px; cursor: pointer; }
.html-grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(280px, 1fr)); gap: 14px; }
.html-card { display: flex; align-items: flex-start; gap: 12px; padding: 15px; border: 1px solid var(--line); border-radius: 14px; background: var(--surface); cursor: pointer; transition: transform .15s ease, border-color .15s ease, box-shadow .15s ease; }
.html-card:hover { transform: translateY(-2px); border-color: var(--brand-line); box-shadow: 0 12px 28px color-mix(in srgb, var(--brand) 12%, transparent); }
.html-card.deleted { opacity: .78; border-style: dashed; cursor: not-allowed; }
.html-card.deleted:hover { transform: none; border-color: var(--line); box-shadow: none; }
.html-card.deleted .html-card-ico { background: color-mix(in srgb, var(--danger, #ef4444) 12%, transparent); color: var(--danger, #ef4444); }
.html-card.deleted .html-card-title b { color: var(--muted); text-decoration: line-through; }
.html-deleted-pill { display: inline-flex; align-items: center; flex: 0 0 auto; padding: 2px 8px; border-radius: 999px; background: color-mix(in srgb, var(--danger, #ef4444) 12%, transparent); color: var(--danger, #ef4444); border: 1px solid color-mix(in srgb, var(--danger, #ef4444) 30%, transparent); font-size: 10.5px; font-weight: 600; }
.html-card-ico { flex: 0 0 38px; width: 38px; height: 38px; display: grid; place-items: center; border-radius: 11px; background: color-mix(in srgb, #f59e0b 16%, transparent); color: #b45309; }
.html-card-body { flex: 1; min-width: 0; display: flex; flex-direction: column; gap: 6px; }
.html-card-title { display: flex; align-items: center; gap: 8px; }
.html-card-title b { flex: 1; min-width: 0; font-size: 14px; color: var(--ink); overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.html-open-pill { display: inline-flex; align-items: center; gap: 3px; flex: 0 0 auto; padding: 2px 7px; border-radius: 999px; background: var(--brand-soft); color: var(--brand); font-size: 10.5px; font-weight: 600; }
.html-locate-btn { display: inline-flex; align-items: center; gap: 3px; flex: 0 0 auto; height: 22px; padding: 0 7px; border: 1px solid var(--line); border-radius: 7px; background: var(--surface-2); color: var(--muted); font: inherit; font-size: 10.5px; cursor: pointer; }
.html-locate-btn:hover { color: var(--brand); border-color: var(--brand-line); background: var(--brand-soft); }
.html-delete-btn { display: inline-grid; place-items: center; flex: 0 0 auto; width: 22px; height: 22px; border: 1px solid var(--line); border-radius: 7px; background: var(--surface-2); color: var(--muted); cursor: pointer; transition: .14s ease; }
.html-delete-btn:hover { color: var(--danger, #ef4444); border-color: color-mix(in srgb, var(--danger, #ef4444) 36%, transparent); background: color-mix(in srgb, var(--danger, #ef4444) 10%, transparent); }
.html-dir-btn { height: 36px; border-radius: 10px; white-space: nowrap; }
.html-card-desc { margin: 0; font-size: 12px; line-height: 1.55; color: var(--muted); display: -webkit-box; -webkit-line-clamp: 2; -webkit-box-orient: vertical; overflow: hidden; min-height: 37px; }
.html-pager { display: flex; align-items: center; justify-content: space-between; gap: 12px; flex-wrap: wrap; margin-top: 20px; padding: 12px 4px 4px; border-top: 1px solid var(--line); }
.pager-info { font-size: 12px; color: var(--muted); }
.pager-btns { display: inline-flex; align-items: center; gap: 5px; flex-wrap: wrap; }
.pager-btn { height: 30px; min-width: 30px; padding: 0 10px; border: 1px solid var(--line); border-radius: 8px; background: var(--surface-2); color: var(--ink-2); font: inherit; font-size: 12px; cursor: pointer; transition: .14s ease; }
.pager-btn:hover:not(:disabled) { border-color: var(--brand-line); color: var(--brand); }
.pager-btn:disabled { opacity: .45; cursor: not-allowed; }
.pager-btn.num { padding: 0 8px; }
.pager-btn.active { background: var(--brand); border-color: var(--brand); color: #fff; font-weight: 600; }
.pager-ellipsis { padding: 0 2px; color: var(--faint); font-size: 12px; }
.pager-jump { display: inline-flex; align-items: center; gap: 6px; font-size: 12px; color: var(--muted); }
.pager-jump input { width: 58px; height: 30px; padding: 0 8px; border: 1px solid var(--line); border-radius: 8px; background: var(--surface-2); color: var(--ink); font: inherit; font-size: 12px; outline: none; text-align: center; }
.pager-jump input:focus { border-color: var(--brand-line); box-shadow: 0 0 0 3px var(--brand-soft); }
@media (max-width: 720px) {
  .html-grid { grid-template-columns: 1fr; }
  .html-pager { justify-content: center; }
}
</style>
