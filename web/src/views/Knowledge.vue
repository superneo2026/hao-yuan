<script setup>
import { computed, nextTick, onBeforeUnmount, onMounted, reactive, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { marked } from 'marked'
import DOMPurify from 'dompurify'
import { api } from '../api/client'
import { toast } from '../stores/app'
import { t } from '../i18n'
import Icon from '../components/Icon.vue'

marked.setOptions({ gfm: true, breaks: true })

const route = useRoute()
const router = useRouter()

const palette = ['#7c6cff', '#3dd6f5', '#3ad9a2', '#f2b968', '#f47787', '#ff78be', '#5f9cf0', '#b18cff']

const emptyStats = {
  bases: 0, folders: 0, docs: 0, chars: 0, pinned: 0, starred: 0, views: 0,
  recent: [], favorites: [], viewed: [], top_bases: [], tags: []
}

const templates = [
  {
    id: 'blank', label: '空白文档', icon: 'file', desc: '从零开始撰写',
    title: '', content: ''
  },
  {
    id: 'guide', label: '操作指南', icon: 'compass', desc: '步骤化的使用说明',
    title: '操作指南',
    content: '# 操作指南\n\n## 适用场景\n\n描述这份指南解决的问题。\n\n## 前置条件\n\n- 条件一\n- 条件二\n\n## 操作步骤\n\n1. 第一步\n2. 第二步\n3. 第三步\n\n## 常见问题\n\n> 遇到问题时在这里补充。\n'
  },
  {
    id: 'faq', label: '常见问题', icon: 'message', desc: '问答式知识沉淀',
    title: '常见问题',
    content: '# 常见问题\n\n## Q1：这里写问题？\n\n在这里写答案。\n\n## Q2：这里写问题？\n\n在这里写答案。\n'
  },
  {
    id: 'onboarding', label: '新人入职', icon: 'user', desc: '团队入门手册',
    title: '新人入职指引',
    content: '# 新人入职指引\n\n欢迎加入团队！这份文档帮助你快速上手。\n\n## 第一天\n\n- [ ] 领取账号\n- [ ] 加入项目群\n\n## 第一周\n\n- [ ] 熟悉项目结构\n- [ ] 阅读核心文档\n'
  },
  {
    id: 'prd', label: '产品需求', icon: 'layers', desc: '结构化的需求文档',
    title: '产品需求文档',
    content: '# 产品需求文档\n\n## 背景\n\n## 目标\n\n## 用户故事\n\n作为用户，我希望……以便……\n\n## 功能范围\n\n## 验收标准\n\n- [ ] 标准一\n- [ ] 标准二\n'
  }
]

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

const activeBaseId = ref('')
const activeFolderId = ref(null)
const activeTag = ref('')

const baseDocs = ref([])
const baseDocsTotal = ref(0)
const baseDocsLoading = ref(false)
const docQuery = ref('')
const baseView = ref('list')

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

const doc = ref(null)
const docLoading = ref(false)
const related = ref([])
const docToc = ref([])
const activeTocId = ref('')
const versions = ref([])
const versionOpen = ref(false)
const previewVersion = ref(null)

const editorOpen = ref(false)
const editorMode = ref('create')
const editorView = ref('split')
const editorOutline = ref(true)
const editorFolders = ref([])
const saving = ref(false)
const autosaveAt = ref('')
const lastSaved = reactive({ content: '', title: '' })
const slashOpen = ref(false)
const slashQuery = ref('')
const slashIndex = ref(0)
const contentRef = ref(null)
const form = reactive({ id: '', base_id: '', folder_id: '', parent_doc_id: '', title: '', content: '', tags: '', pinned: false, starred: false })
let autosaveTimer = null

const slashCommands = [
  { id: 'h1', label: '标题 1', desc: '章节大标题', icon: 'document' },
  { id: 'h2', label: '标题 2', desc: '小节标题', icon: 'document' },
  { id: 'h3', label: '标题 3', desc: '更小的标题', icon: 'document' },
  { id: 'bullet', label: '无序列表', desc: '项目符号列表', icon: 'list' },
  { id: 'number', label: '有序列表', desc: '数字编号列表', icon: 'list' },
  { id: 'todo', label: '任务清单', desc: '可勾选待办', icon: 'check' },
  { id: 'quote', label: '引用', desc: '引用一段话', icon: 'message' },
  { id: 'code', label: '代码块', desc: '插入代码片段', icon: 'code' },
  { id: 'table', label: '表格', desc: '插入 2 列表格', icon: 'grid' },
  { id: 'divider', label: '分割线', desc: '分隔内容区块', icon: 'minimize' },
  { id: 'link', label: '链接', desc: '插入超链接', icon: 'link' }
]
const filteredSlash = computed(() => {
  const q = slashQuery.value.trim().toLowerCase()
  if (!q) return slashCommands
  return slashCommands.filter(
    (cmd) => cmd.label.toLowerCase().includes(q) || cmd.id.includes(q) || cmd.desc.toLowerCase().includes(q)
  )
})
const editorToc = computed(() => buildToc(form.content || ''))
const editorBaseName = computed(() => bases.value.find((b) => b.id === form.base_id)?.name || '知识库')

const baseModal = ref(false)
const baseForm = reactive({ id: '', name: '', description: '', color: palette[0] })
const folderModal = ref(false)
const folderForm = reactive({ id: '', base_id: '', parent_id: '', name: '' })
const confirm = reactive({ open: false, kind: '', id: '', title: '', extra: null })
const fileInput = ref(null)
const scrollRef = ref(null)
const rowMenu = reactive({ open: false, x: 0, y: 0, kind: '', id: '', baseId: '', row: null })
const renaming = reactive({ id: '', kind: '', baseId: '', value: '' })
const docEditorRef = ref(null)
const docTitleRef = ref(null)
const inline = reactive({ id: '', title: '', content: '', dirty: false, saving: false, savedAt: '' })
let inlineSaveTimer = null
let inlineSaveChain = Promise.resolve()
let tocRefreshTimer = null
const docSettingsOpen = ref(false)
const docSettings = reactive({ id: '', tags: '', pinned: false, starred: false, folder_id: '' })

let searchTimer = null
let docsTimer = null
let searchSeq = 0
let tocObserver = null
let routeSyncing = false
let applyingRoute = false

const currentBase = computed(() => bases.value.find((b) => b.id === activeBaseId.value) || null)
const currentTree = computed(() => trees[activeBaseId.value] || { folders: [], docs: [] })
const currentFolder = computed(() => (currentTree.value.folders || []).find((f) => f.id === activeFolderId.value) || null)

const filteredBases = computed(() => {
  const q = baseQuery.value.trim().toLowerCase()
  if (!q) return bases.value
  return bases.value.filter(
    (b) => (b.name || '').toLowerCase().includes(q) || (b.description || '').toLowerCase().includes(q)
  )
})

const visibleBaseDocs = computed(() => {
  const list = baseDocs.value || []
  if (activeFolderId.value === null) return list
  return list.filter((d) => (d.folder_id || '') === activeFolderId.value)
})

const suggestions = computed(() => {
  const items = bases.value.slice(0, 3).map((b) => b.name)
  items.push('产品说明', '操作手册', '常见问题')
  return [...new Set(items)].slice(0, 6)
})

const docHtml = computed(() => renderMarkdown(doc.value?.content || ''))
const previewHtml = computed(() => renderMarkdown(form.content || ''))
const editorFolderOptions = computed(() => flattenFolders(editorFolders.value))
const hasToc = computed(() => docToc.value.length > 1)
const docChildren = computed(() => {
  const current = doc.value
  if (!current?.id) return []
  const tree = trees[current.base_id]
  if (!tree) return []
  return (tree.docs || [])
    .filter((item) => (item.parent_doc_id || '') === current.id)
    .sort(docSort)
})
const docBreadcrumb = computed(() => {
  const current = doc.value
  if (!current?.id) return []
  const map = new Map(((trees[current.base_id] || {}).docs || []).map((item) => [item.id, item]))
  const chain = []
  const guard = new Set([current.id])
  let parentId = current.parent_doc_id || ''
  while (parentId && map.has(parentId) && !guard.has(parentId)) {
    const parent = map.get(parentId)
    chain.unshift(parent)
    guard.add(parentId)
    parentId = parent.parent_doc_id || ''
  }
  chain.push(current)
  return chain
})

const crumbs = computed(() => {
  if (nav.value === 'base' && currentBase.value) {
    const parts = [currentBase.value.name]
    if (currentFolder.value) parts.push(currentFolder.value.name)
    return parts
  }
  if (nav.value === 'doc' && doc.value) {
    const parts = [doc.value.base_name || '知识库']
    if (doc.value.folder_name) parts.push(doc.value.folder_name)
    parts.push(doc.value.title)
    return parts
  }
  if (nav.value === 'starred') return ['我的收藏']
  if (nav.value === 'library') return ['全部文档']
  if (nav.value === 'tags') return activeTag.value ? ['标签', activeTag.value] : ['标签']
  if (nav.value === 'search') return ['检索结果']
  return ['知识库']
})

function knowledgeLocation() {
  if (nav.value === 'doc' && doc.value?.id) {
    return { name: 'knowledge-doc', params: { docId: String(doc.value.id) } }
  }
  if (nav.value === 'base' && activeBaseId.value) {
    return {
      name: 'knowledge-base',
      params: { baseId: String(activeBaseId.value) },
      query: activeFolderId.value ? { folder: String(activeFolderId.value) } : {}
    }
  }
  return { name: 'knowledge' }
}

function sameKnowledgeLocation(location) {
  if (route.name !== location.name) return false
  if (location.name === 'knowledge-base') {
    if (String(route.params.baseId || '') !== String(location.params.baseId || '')) return false
    return String(route.query.folder || '') === String(location.query?.folder || '')
  }
  if (location.name === 'knowledge-doc') {
    return String(route.params.docId || '') === String(location.params.docId || '')
  }
  return true
}

function syncUrl() {
  const location = knowledgeLocation()
  if (sameKnowledgeLocation(location)) return
  routeSyncing = true
  const method = applyingRoute ? 'replace' : 'push'
  router[method](location).catch(() => {}).finally(() => { routeSyncing = false })
}

async function applyRoute() {
  applyingRoute = true
  try {
    if (route.name === 'knowledge-doc' && route.params.docId) {
      const id = String(route.params.docId)
      if (nav.value === 'doc' && doc.value?.id === id) return
      await openDoc(id)
      return
    }
    if (route.name === 'knowledge-base' && route.params.baseId) {
      const id = String(route.params.baseId)
      const folder = typeof route.query.folder === 'string' && route.query.folder ? route.query.folder : null
      if (!bases.value.some((b) => b.id === id)) {
        goHome()
        return
      }
      await openBase(id, folder)
      const first = visibleBaseDocs.value[0]
      if (first) await openDoc(first.id)
      return
    }
    const legacyDoc = typeof route.query.doc === 'string' ? route.query.doc : ''
    if (legacyDoc) {
      await openDoc(legacyDoc)
      return
    }
    if (nav.value === 'doc' || nav.value === 'base') goHome()
  } finally {
    applyingRoute = false
  }
}

function absoluteLink(location) {
  return `${window.location.origin}${window.location.pathname}${router.resolve(location).href}`
}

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
function baseName(id) {
  return bases.value.find((b) => b.id === id)?.name || '全部'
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
function wordCount(text) {
  return (text || '').replace(/\s+/g, '').length
}
function readingMinutes(text) {
  return Math.max(1, Math.round(wordCount(text) / 400))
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
function renderMarkdown(text) {
  let html = ''
  try {
    html = marked.parse(text || '')
  } catch {
    html = ''
  }
  const clean = DOMPurify.sanitize(html, { ADD_ATTR: ['id', 'target', 'rel'] })
  let index = 0
  return clean.replace(/<h([1-4])([^>]*)>/g, (match, level, attrs) => {
    if (/\bid=/.test(attrs)) return match
    const id = `sec-${index++}`
    return `<h${level}${attrs} id="${id}">`
  })
}
function buildToc(text) {
  const lines = (text || '').split('\n')
  const out = []
  let inCode = false
  let index = 0
  for (let lineNo = 0; lineNo < lines.length; lineNo += 1) {
    const line = lines[lineNo]
    if (/^\s*```/.test(line)) {
      inCode = !inCode
      continue
    }
    if (inCode) continue
    const m = /^(#{1,4})\s+(.+?)\s*#*\s*$/.exec(line)
    if (m) {
      out.push({ level: m[1].length, text: m[2].replace(/[*_`~]/g, ''), id: `sec-${index}`, line: lineNo })
      index += 1
    }
  }
  return out
}
const BLOCK_TAGS = new Set(['div', 'p', 'ul', 'ol', 'li', 'h1', 'h2', 'h3', 'h4', 'h5', 'h6', 'blockquote', 'pre', 'table', 'hr', 'figure'])

function inlineToMd(node) {
  if (!node) return ''
  if (node.nodeType === 3) return (node.nodeValue || '').replace(/\u00a0/g, ' ')
  if (node.nodeType !== 1) return ''
  const tag = node.tagName.toLowerCase()
  const inner = Array.from(node.childNodes).map(inlineToMd).join('')
  if (tag === 'br') return '\n'
  if (tag === 'strong' || tag === 'b') return inner.trim() ? `**${inner}**` : inner
  if (tag === 'em' || tag === 'i') return inner.trim() ? `*${inner}*` : inner
  if (tag === 's' || tag === 'del' || tag === 'strike') return inner.trim() ? `~~${inner}~~` : inner
  if (tag === 'code') return inner ? `\`${inner.replace(/`/g, '\\`')}\`` : ''
  if (tag === 'a') {
    const href = node.getAttribute('href') || ''
    return href ? `[${inner || href}](${href})` : inner
  }
  if (tag === 'img') {
    const src = node.getAttribute('src') || ''
    return src ? `![${node.getAttribute('alt') || ''}](${src})` : ''
  }
  return inner
}

function blockChildrenMd(nodes, depth = 0) {
  return Array.from(nodes || []).map((node) => blockNodeMd(node, depth)).join('')
}

function blockNodeMd(node, depth = 0) {
  if (!node) return ''
  if (node.nodeType === 3) {
    const text = (node.nodeValue || '').replace(/\u00a0/g, ' ').replace(/\s+/g, ' ')
    return text.trim() ? `${text.trim()}\n\n` : ''
  }
  if (node.nodeType !== 1) return ''
  const tag = node.tagName.toLowerCase()
  const inline = () => Array.from(node.childNodes).map(inlineToMd).join('').trim()
  const hasBlockChild = () => Array.from(node.children).some((child) => BLOCK_TAGS.has(child.tagName.toLowerCase()))
  if (/^h[1-6]$/.test(tag)) {
    const text = inline()
    return text ? `${'#'.repeat(Math.min(6, Number(tag[1])))} ${text}\n\n` : ''
  }
  if (tag === 'p') {
    const text = inline()
    return text ? `${text}\n\n` : ''
  }
  if (tag === 'div' || tag === 'section' || tag === 'article') {
    if (hasBlockChild()) return blockChildrenMd(node.childNodes, depth)
    const text = inline()
    return text ? `${text}\n\n` : ''
  }
  if (tag === 'br') return '\n'
  if (tag === 'ul' || tag === 'ol') {
    const lines = []
    Array.from(node.children).forEach((li, index) => {
      if (li.tagName.toLowerCase() !== 'li') return
      const bullet = tag === 'ol' ? `${index + 1}. ` : '- '
      const inner = blockChildrenMd(li.childNodes, depth + 1).trim()
      const parts = inner.split('\n').filter(Boolean)
      if (!parts.length) {
        lines.push(bullet.trimEnd())
        return
      }
      lines.push(`${bullet}${parts[0]}`)
      for (const extra of parts.slice(1)) lines.push(`  ${extra}`)
    })
    return lines.length ? `${lines.join('\n')}\n\n` : ''
  }
  if (tag === 'li') {
    const text = blockChildrenMd(node.childNodes, depth).trim()
    return text ? `- ${text}\n` : ''
  }
  if (tag === 'blockquote') {
    const inner = blockChildrenMd(node.childNodes, depth).trim()
    if (!inner) return ''
    return `${inner.split('\n').map((line) => `> ${line}`).join('\n')}\n\n`
  }
  if (tag === 'pre') {
    const code = (node.textContent || '').replace(/\n+$/, '')
    const lang = node.getAttribute('data-lang') || ''
    return `\`\`\`${lang}\n${code}\n\`\`\`\n\n`
  }
  if (tag === 'hr') return '---\n\n'
  if (tag === 'table') return `${tableToMd(node)}\n\n`
  if (hasBlockChild()) return blockChildrenMd(node.childNodes, depth)
  const text = inline()
  return text ? `${text}\n\n` : ''
}

function tableToMd(table) {
  const rows = Array.from(table.querySelectorAll('tr'))
  if (!rows.length) return ''
  const cells = rows.map((tr) =>
    Array.from(tr.children).map((cell) =>
      Array.from(cell.childNodes).map(inlineToMd).join('').trim().replace(/\|/g, '\\|').replace(/\n+/g, ' ')
    )
  )
  const width = Math.max(...cells.map((row) => row.length))
  const normalized = cells.map((row) => {
    const next = [...row]
    while (next.length < width) next.push('')
    return next
  })
  const [head, ...body] = normalized
  return [head, head.map(() => '---'), ...body]
    .map((row) => `| ${row.join(' | ')} |`)
    .join('\n')
}

function htmlToMarkdown(html) {
  const holder = document.createElement('div')
  holder.innerHTML = html || ''
  const markdown = blockChildrenMd(holder.childNodes)
    .replace(/[ \t]+\n/g, '\n')
    .replace(/\n{3,}/g, '\n\n')
    .trim()
  return markdown ? `${markdown}\n` : ''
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
function treeFoldersFor(baseId) {
  const tree = trees[baseId]
  if (!tree) return []
  return flattenFolders(tree.folders || [])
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
      if (doc.value?.id === id) doc.value.title = value
      const item = baseDocs.value.find((d) => d.id === id) || globalDocs.value.find((d) => d.id === id)
      if (item) item.title = value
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
      if (nav.value === 'base' && activeBaseId.value === baseId) await loadBaseDocs()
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
    if (baseId) {
      await loadTree(baseId)
      if (nav.value === 'base' && activeBaseId.value === baseId) await loadBaseDocs()
    }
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
  closeRowMenu()
  if (!row) return
  if (row.type === 'doc') askDeleteDoc({ id: row.id, title: row.doc?.title })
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
    trees[baseId] = await api.knowledgeTree(baseId)
  } catch {
    trees[baseId] = { folders: [], docs: [] }
  }
  if (baseId === activeBaseId.value && activeFolderId.value) {
    revealFolder(baseId, activeFolderId.value)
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

function goHome() {
  flushInlineSave()
  nav.value = 'home'
  activeBaseId.value = ''
  activeFolderId.value = null
  sidebarOpen.value = false
  if (scrollRef.value) scrollRef.value.scrollTop = 0
  syncUrl()
}

async function openBase(id, folderId = null) {
  flushInlineSave()
  activeBaseId.value = id
  activeFolderId.value = folderId
  nav.value = 'base'
  docQuery.value = ''
  sidebarOpen.value = false
  openBases.add(id)
  if (!trees[id]) await loadTree(id)
  if (folderId) revealFolder(id, folderId)
  await loadBaseDocs()
  if (scrollRef.value) scrollRef.value.scrollTop = 0
  syncUrl()
}

async function openFolder(baseId, folderId) {
  await openBase(baseId, folderId)
}

function enterBase(id) {
  const target = { name: 'knowledge-base', params: { baseId: String(id) } }
  const onBase = route.name === 'knowledge-base' && String(route.params.baseId || '') === String(id) && !route.query.folder
  if (onBase) applyRoute()
  else router.push(target)
}

function selectFolder(folderId) {
  activeFolderId.value = folderId
  syncUrl()
}

async function loadBaseDocs() {
  if (!activeBaseId.value) {
    baseDocs.value = []
    baseDocsTotal.value = 0
    return
  }
  baseDocsLoading.value = true
  try {
    const res = await api.knowledgeDocs(activeBaseId.value, { q: docQuery.value.trim(), limit: 500 })
    baseDocs.value = res.docs || []
    baseDocsTotal.value = res.total || baseDocs.value.length
  } catch {
    baseDocs.value = []
    baseDocsTotal.value = 0
  } finally {
    baseDocsLoading.value = false
  }
}
function onDocQuery() {
  clearTimeout(docsTimer)
  docsTimer = setTimeout(loadBaseDocs, 260)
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
  flushInlineSave()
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
  syncUrl()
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
  flushInlineSave()
  nav.value = 'starred'
  activeBaseId.value = ''
  sidebarOpen.value = false
  await loadGlobal({ starred: true })
  if (scrollRef.value) scrollRef.value.scrollTop = 0
  syncUrl()
}
async function openLibrary() {
  flushInlineSave()
  nav.value = 'library'
  activeBaseId.value = ''
  activeTag.value = ''
  sidebarOpen.value = false
  await loadGlobal({})
  if (scrollRef.value) scrollRef.value.scrollTop = 0
  syncUrl()
}
function goTags() {
  flushInlineSave()
  nav.value = 'tags'
  activeTag.value = ''
  sidebarOpen.value = false
  syncUrl()
}
async function openTag(tag) {
  flushInlineSave()
  nav.value = 'tags'
  activeTag.value = tag
  sidebarOpen.value = false
  await loadGlobal({ tag })
  if (scrollRef.value) scrollRef.value.scrollTop = 0
  syncUrl()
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

async function openDoc(id) {
  if (inline.id && inline.dirty) await flushInlineSave()
  nav.value = 'doc'
  sidebarOpen.value = false
  docLoading.value = true
  previewVersion.value = null
  activeTocId.value = ''
  try {
    doc.value = await api.knowledgeDoc(id)
    docToc.value = buildToc(doc.value?.content || '')
    if (doc.value?.base_id) {
      openBases.add(doc.value.base_id)
      if (!trees[doc.value.base_id]) await loadTree(doc.value.base_id)
      revealDoc(doc.value.base_id, doc.value.id)
    }
    if (scrollRef.value) scrollRef.value.scrollTop = 0
    api.viewKnowledgeDoc(id).catch(() => {})
    api.relatedKnowledgeDocs(id).then((res) => { related.value = res.docs || [] }).catch(() => { related.value = [] })
    syncUrl()
  } catch (error) {
    toast(error.message, 'bad', 5000)
    goHome()
  } finally {
    docLoading.value = false
  }
  await nextTick()
  mountInlineDoc(doc.value)
  await nextTick()
  resizeDocTitle()
  setupTocObserver()
}

function mountInlineDoc(data) {
  inline.id = data?.id || ''
  inline.title = data?.title || ''
  inline.content = data?.content || ''
  inline.dirty = false
  inline.saving = false
  inline.savedAt = ''
  clearTimeout(inlineSaveTimer)
  if (docTitleRef.value) {
    docTitleRef.value.value = inline.title
    resizeDocTitle()
  }
  if (docEditorRef.value) {
    docEditorRef.value.innerHTML = renderMarkdown(inline.content)
    assignHeadingIds()
  }
}

function assignHeadingIds() {
  const editor = docEditorRef.value
  if (!editor) return
  editor.querySelectorAll('h1, h2, h3, h4').forEach((heading, index) => {
    heading.id = `sec-${index}`
  })
}

function resizeDocTitle() {
  const title = docTitleRef.value
  if (!title) return
  title.style.height = 'auto'
  title.style.height = `${Math.max(44, title.scrollHeight)}px`
}

function updateDocTitleEverywhere(id, title) {
  if (!id || !title) return
  for (const key of Object.keys(trees)) {
    const item = (trees[key].docs || []).find((entry) => entry.id === id)
    if (item) item.title = title
  }
  const inBase = baseDocs.value.find((entry) => entry.id === id)
  if (inBase) inBase.title = title
  const inGlobal = globalDocs.value.find((entry) => entry.id === id)
  if (inGlobal) inGlobal.title = title
}

function markInlineDirty() {
  if (!inline.id) return
  inline.dirty = true
  clearTimeout(inlineSaveTimer)
  inlineSaveTimer = setTimeout(saveInlineDoc, 1000)
}

function onInlineTitleInput() {
  inline.title = (docTitleRef.value?.value || '').replace(/\n+/g, ' ').slice(0, 200)
  if (doc.value?.id === inline.id) doc.value.title = inline.title || '无标题页面'
  resizeDocTitle()
  markInlineDirty()
}

function onTitleKeydown(event) {
  if (event.key === 'Enter') {
    event.preventDefault()
    docEditorRef.value?.focus()
  }
}

function onInlineInput() {
  const editor = docEditorRef.value
  if (!editor) return
  assignHeadingIds()
  const markdown = htmlToMarkdown(editor.innerHTML)
  inline.content = markdown
  if (doc.value?.id === inline.id) doc.value.content = markdown
  docToc.value = buildToc(markdown)
  markInlineDirty()
  clearTimeout(tocRefreshTimer)
  tocRefreshTimer = setTimeout(() => {
    setupTocObserver()
  }, 400)
}

function onInlinePaste(event) {
  event.preventDefault()
  const text = (event.clipboardData || window.clipboardData)?.getData('text/plain') || ''
  if (text) document.execCommand('insertText', false, text)
}

function onInlineKeydown(event) {
  const meta = event.metaKey || event.ctrlKey
  if (!meta) return
  const key = event.key.toLowerCase()
  if (key === 's') {
    event.preventDefault()
    saveInlineDoc()
  } else if (key === 'b') {
    event.preventDefault()
    applyInlineCommand('bold')
  } else if (key === 'i') {
    event.preventDefault()
    applyInlineCommand('italic')
  }
}

function applyInlineCommand(command, value = null) {
  const editor = docEditorRef.value
  if (!editor) return
  editor.focus()
  try {
    document.execCommand(command, false, value)
  } catch {
    /* command unsupported */
  }
  onInlineInput()
}

function wrapInlineCode() {
  const editor = docEditorRef.value
  if (!editor) return
  editor.focus()
  const selection = window.getSelection()
  if (!selection || !selection.rangeCount || selection.isCollapsed) return
  const range = selection.getRangeAt(0)
  const code = document.createElement('code')
  try {
    code.appendChild(range.extractContents())
    range.insertNode(code)
    selection.removeAllRanges()
    const next = document.createRange()
    next.selectNodeContents(code)
    selection.addRange(next)
  } catch {
    return
  }
  onInlineInput()
}

function insertInlineBlock(type) {
  const editor = docEditorRef.value
  if (!editor) return
  editor.focus()
  const html =
    type === 'table'
      ? '<table><thead><tr><th>列 1</th><th>列 2</th></tr></thead><tbody><tr><td>内容</td><td>内容</td></tr></tbody></table><p><br></p>'
      : type === 'hr'
        ? '<hr><p><br></p>'
        : '<pre><code>代码</code></pre><p><br></p>'
  try {
    document.execCommand('insertHTML', false, html)
  } catch {
    /* command unsupported */
  }
  onInlineInput()
}

function saveInlineDoc() {
  if (!inline.id || !inline.dirty) return inlineSaveChain
  clearTimeout(inlineSaveTimer)
  const snapshot = { id: inline.id, title: (inline.title || '').trim(), content: inline.content || '' }
  inline.dirty = false
  inline.saving = true
  inlineSaveChain = inlineSaveChain.then(async () => {
    try {
      const saved = await api.updateKnowledgeDoc(snapshot.id, {
        title: snapshot.title,
        content: snapshot.content
      })
      const title = saved?.title || snapshot.title || '未命名文档'
      updateDocTitleEverywhere(snapshot.id, title)
      if (inline.id === snapshot.id) {
        inline.savedAt = new Date().toLocaleTimeString(undefined, { hour: '2-digit', minute: '2-digit', hour12: false })
        if (doc.value?.id === snapshot.id) {
          doc.value.title = title
          doc.value.updated_at = new Date().toISOString()
        }
      }
    } catch (error) {
      if (inline.id === snapshot.id) inline.dirty = true
      toast(error.message || '保存失败', 'bad', 5000)
    } finally {
      inline.saving = false
    }
  })
  return inlineSaveChain
}

function flushInlineSave() {
  if (!inline.id || !inline.dirty) return inlineSaveChain
  clearTimeout(inlineSaveTimer)
  return saveInlineDoc()
}

function openDocSettings() {
  if (!doc.value?.id) return
  docSettings.id = doc.value.id
  docSettings.tags = (doc.value.tags || []).join(', ')
  docSettings.pinned = !!doc.value.pinned
  docSettings.starred = !!doc.value.starred
  docSettings.folder_id = doc.value.folder_id || ''
  loadEditorFolders(doc.value.base_id)
  docSettingsOpen.value = true
}

async function saveDocSettings() {
  if (!docSettings.id) return
  try {
    await flushInlineSave()
    const baseId = doc.value?.base_id
    await api.updateKnowledgeDoc(docSettings.id, {
      tags: docSettings.tags,
      pinned: docSettings.pinned,
      starred: docSettings.starred,
      folder_id: docSettings.folder_id || ''
    })
    docSettingsOpen.value = false
    toast('页面设置已保存', 'good')
    if (baseId) await loadTree(baseId)
    await openDoc(docSettings.id)
    await refresh()
  } catch (error) {
    toast(error.message, 'bad', 5000)
  }
}

function setupTocObserver() {
  if (tocObserver) tocObserver.disconnect()
  if (!hasToc.value) return
  const root = scrollRef.value
  if (!root) return
  const headings = docToc.value.map((item) => document.getElementById(item.id)).filter(Boolean)
  if (!headings.length || typeof IntersectionObserver === 'undefined') return
  tocObserver = new IntersectionObserver(
    (entries) => {
      const visible = entries.filter((e) => e.isIntersecting)
      if (visible.length) activeTocId.value = visible[0].target.id
    },
    { root, rootMargin: '-12% 0px -70% 0px', threshold: 0 }
  )
  headings.forEach((heading) => tocObserver.observe(heading))
}
function scrollToHeading(id) {
  const el = document.getElementById(id)
  if (el) el.scrollIntoView({ behavior: 'smooth', block: 'start' })
  activeTocId.value = id
}

async function openCreateDoc(baseId, options = {}) {
  if (!bases.value.length) {
    toast('请先创建一个知识库', 'warn')
    openBaseModal()
    return
  }
  const opts = options && typeof options === 'object' ? options : {}
  const targetBase = opts.baseId || baseId || activeBaseId.value || bases.value[0].id
  const fallbackFolder = activeBaseId.value === targetBase ? activeFolderId.value || '' : ''
  const folderId = opts.folderId !== undefined ? opts.folderId : fallbackFolder
  const parentDocId = opts.parentDocId || ''
  closeRowMenu()
  try {
    await flushInlineSave()
    const saved = await api.addKnowledgeDocText(targetBase, {
      title: '',
      content: '',
      tags: '',
      folder_id: folderId,
      parent_doc_id: parentDocId
    })
    if (!saved?.id) throw new Error('创建失败')
    if (parentDocId) expandedNodes.add(parentDocId)
    if (folderId) expandedNodes.add(folderId)
    await refresh()
    await loadTree(targetBase)
    await openDoc(saved.id)
    await nextTick()
    docTitleRef.value?.focus()
    docTitleRef.value?.select?.()
  } catch (error) {
    toast(error.message || '创建失败', 'bad', 5000)
  }
}
async function openEditDoc(target) {
  const id = typeof target === 'string' ? target : target?.id
  if (!id) return
  try {
    const data = target?.content && target?.base_id ? target : await api.knowledgeDoc(id)
    editorMode.value = 'edit'
    editorView.value = 'split'
    form.id = data.id
    form.base_id = data.base_id
    form.folder_id = data.folder_id || ''
    form.title = data.title
    form.content = data.content
    form.tags = (data.tags || []).join(', ')
    form.pinned = Boolean(data.pinned)
    form.starred = Boolean(data.starred)
    lastSaved.content = data.content || ''
    lastSaved.title = data.title || ''
    autosaveAt.value = ''
    slashOpen.value = false
    clearTimeout(autosaveTimer)
    await loadEditorFolders(form.base_id)
    editorOpen.value = true
  } catch (error) {
    toast(error.message, 'bad', 5000)
  }
}
async function loadEditorFolders(baseId) {
  if (!baseId) {
    editorFolders.value = []
    return
  }
  try {
    const res = await api.knowledgeFolders(baseId)
    editorFolders.value = res.folders || []
  } catch {
    editorFolders.value = []
  }
}
async function onEditorBaseChange() {
  form.folder_id = ''
  await loadEditorFolders(form.base_id)
}
function applyTemplate(item) {
  form.title = item.title
  form.content = item.content
  if (item.id !== 'blank') editorView.value = 'split'
  scheduleAutosave()
}
async function saveDoc() {
  if (!form.base_id) {
    toast('请选择知识库', 'bad')
    return
  }
  if (!form.content.trim()) {
    toast('内容不能为空', 'bad')
    return
  }
  clearTimeout(autosaveTimer)
  saving.value = true
  const payload = {
    title: form.title.trim(),
    content: form.content,
    tags: form.tags,
    pinned: form.pinned,
    starred: form.starred,
    folder_id: form.folder_id || ''
  }
  if (editorMode.value !== 'edit' && form.parent_doc_id) payload.parent_doc_id = form.parent_doc_id
  try {
    if (editorMode.value === 'edit') {
      await api.updateKnowledgeDoc(form.id, { ...payload, base_id: form.base_id })
      toast('已保存', 'good')
    } else {
      const saved = await api.addKnowledgeDocText(form.base_id, payload)
      editorMode.value = 'edit'
      form.id = saved?.id || form.id
      toast('文档已创建', 'good')
    }
    if (form.parent_doc_id) expandedNodes.add(form.parent_doc_id)
    if (form.folder_id) expandedNodes.add(form.folder_id)
    lastSaved.content = form.content
    lastSaved.title = form.title.trim() || '未命名文档'
    autosaveAt.value = new Date().toLocaleTimeString()
    slashOpen.value = false
    await refresh()
    if (trees[form.base_id]) await loadTree(form.base_id)
    if (nav.value === 'base' && activeBaseId.value === form.base_id) await loadBaseDocs()
    if (nav.value === 'starred') await loadGlobal({ starred: true })
    if (nav.value === 'library') await loadGlobal({})
    if (nav.value === 'tags' && activeTag.value) await loadGlobal({ tag: activeTag.value })
    if (searched.value && query.value.trim()) await doSearch()
  } catch (error) {
    toast(error.message, 'bad', 6000)
  } finally {
    saving.value = false
  }
}
function applyMd(before, after = '', placeholder = '文本') {
  const ta = contentRef.value
  if (!ta) return
  const start = ta.selectionStart
  const end = ta.selectionEnd
  const value = form.content
  const selected = value.slice(start, end) || placeholder
  form.content = value.slice(0, start) + before + selected + after + value.slice(end)
  scheduleAutosave()
  nextTick(() => {
    ta.focus()
    const pos = start + before.length + selected.length
    ta.setSelectionRange(pos, pos)
  })
}
function applyLine(prefix) {
  const ta = contentRef.value
  if (!ta) return
  const start = ta.selectionStart
  const end = ta.selectionEnd
  const value = form.content
  const lineStart = value.lastIndexOf('\n', start - 1) + 1
  form.content = value.slice(0, lineStart) + prefix + value.slice(lineStart)
  scheduleAutosave()
  nextTick(() => {
    ta.focus()
    ta.setSelectionRange(start + prefix.length, end + prefix.length)
  })
}

function scheduleAutosave() {
  if (editorMode.value !== 'edit' || !editorOpen.value) return
  clearTimeout(autosaveTimer)
  autosaveTimer = setTimeout(runAutosave, 1500)
}
async function runAutosave() {
  if (!editorOpen.value || editorMode.value !== 'edit' || saving.value) return
  if (!form.content.trim()) return
  const title = form.title.trim() || '未命名文档'
  if (form.content === lastSaved.content && title === lastSaved.title) return
  saving.value = true
  try {
    await api.updateKnowledgeDoc(form.id, {
      title: form.title.trim(),
      content: form.content,
      tags: form.tags,
      pinned: form.pinned,
      starred: form.starred,
      folder_id: form.folder_id || '',
      base_id: form.base_id
    })
    lastSaved.content = form.content
    lastSaved.title = title
    autosaveAt.value = new Date().toLocaleTimeString()
    if (trees[form.base_id]) await loadTree(form.base_id)
  } catch {
    /* 自动保存失败时保留手动保存 */
  } finally {
    saving.value = false
  }
}
async function closeEditor() {
  clearTimeout(autosaveTimer)
  if (editorMode.value === 'edit') {
    await runAutosave()
  } else if (form.content.trim()) {
    await saveDoc()
  }
  const id = form.id
  slashOpen.value = false
  editorOpen.value = false
  if (id && nav.value === 'doc' && doc.value && doc.value.id === id) await openDoc(id)
}
function detectSlash() {
  const ta = contentRef.value
  if (!ta) return
  const value = form.content
  const pos = ta.selectionStart
  const lineStart = value.lastIndexOf('\n', pos - 1) + 1
  const before = value.slice(lineStart, pos)
  const match = /^\s*\/([\w\u4e00-\u9fa5]*)$/.exec(before)
  if (match) {
    slashOpen.value = true
    slashQuery.value = match[1]
    slashIndex.value = 0
  } else {
    slashOpen.value = false
  }
}
function onEditorInput() {
  scheduleAutosave()
  detectSlash()
}
function replaceLineWith(text, cursorOffset = null) {
  const ta = contentRef.value
  if (!ta) return
  const value = form.content
  const pos = ta.selectionStart
  const lineStart = value.lastIndexOf('\n', pos - 1) + 1
  form.content = value.slice(0, lineStart) + text + value.slice(pos)
  const cursor = lineStart + (cursorOffset == null ? text.length : cursorOffset)
  scheduleAutosave()
  nextTick(() => {
    ta.focus()
    ta.setSelectionRange(cursor, cursor)
  })
}
function runSlash(command) {
  slashOpen.value = false
  const id = command?.id
  if (id === 'h1') return replaceLineWith('# ')
  if (id === 'h2') return replaceLineWith('## ')
  if (id === 'h3') return replaceLineWith('### ')
  if (id === 'bullet') return replaceLineWith('- ')
  if (id === 'number') return replaceLineWith('1. ')
  if (id === 'todo') return replaceLineWith('- [ ] ')
  if (id === 'quote') return replaceLineWith('> ')
  if (id === 'code') return replaceLineWith('```\n\n```\n\n', 4)
  if (id === 'table') return replaceLineWith('| 列1 | 列2 |\n| --- | --- |\n| 内容 | 内容 |\n\n')
  if (id === 'divider') return replaceLineWith('---\n\n')
  if (id === 'link') return replaceLineWith('[](https://)', 1)
}
function onEditorKeydown(event) {
  if (slashOpen.value && filteredSlash.value.length) {
    if (event.key === 'ArrowDown') {
      event.preventDefault()
      slashIndex.value = (slashIndex.value + 1) % filteredSlash.value.length
      return
    }
    if (event.key === 'ArrowUp') {
      event.preventDefault()
      slashIndex.value = (slashIndex.value - 1 + filteredSlash.value.length) % filteredSlash.value.length
      return
    }
    if (event.key === 'Enter' || event.key === 'Tab') {
      event.preventDefault()
      runSlash(filteredSlash.value[slashIndex.value])
      return
    }
    if (event.key === 'Escape') {
      slashOpen.value = false
      return
    }
  }
  const meta = event.metaKey || event.ctrlKey
  if (meta && event.key.toLowerCase() === 's') {
    event.preventDefault()
    saveDoc()
    return
  }
  if (meta && event.key.toLowerCase() === 'b') {
    event.preventDefault()
    applyMd('**', '**')
    return
  }
  if (meta && event.key.toLowerCase() === 'i') {
    event.preventDefault()
    applyMd('*', '*')
    return
  }
  if (meta && event.key.toLowerCase() === 'k') {
    event.preventDefault()
    applyMd('[', '](https://)', '链接文字')
    return
  }
  const ta = event.target
  if (event.key === 'Enter' && !event.shiftKey && !meta) {
    const value = form.content
    const pos = ta.selectionStart
    const lineStart = value.lastIndexOf('\n', pos - 1) + 1
    const line = value.slice(lineStart, pos)
    const match = /^(\s*)(\[[ xX]\]|[-*+]|\d+\.)\s/.exec(line)
    if (match) {
      event.preventDefault()
      const rest = line.slice(match[0].length).trim()
      if (!rest) {
        form.content = value.slice(0, lineStart) + value.slice(pos)
        nextTick(() => {
          ta.focus()
          ta.setSelectionRange(lineStart, lineStart)
        })
        scheduleAutosave()
        return
      }
      let marker = match[2]
      if (/^\d+\.$/.test(marker)) marker = `${parseInt(marker, 10) + 1}.`
      const insert = `\n${match[1]}${marker} `
      form.content = value.slice(0, pos) + insert + value.slice(pos)
      const cursor = pos + insert.length
      nextTick(() => {
        ta.focus()
        ta.setSelectionRange(cursor, cursor)
      })
      scheduleAutosave()
      return
    }
  }
  if (event.key === 'Tab') {
    const value = form.content
    const pos = ta.selectionStart
    const lineStart = value.lastIndexOf('\n', pos - 1) + 1
    const lineEnd = value.indexOf('\n', pos)
    const end = lineEnd === -1 ? value.length : lineEnd
    const block = value.slice(lineStart, end)
    if (/^\s*([-*+]|\d+\.)\s/.test(block)) {
      event.preventDefault()
      if (event.shiftKey) {
        form.content = value.slice(0, lineStart) + block.replace(/^ {1,2}/, '') + value.slice(end)
      } else {
        form.content = value.slice(0, lineStart) + '  ' + value.slice(lineStart)
      }
      scheduleAutosave()
      nextTick(() => ta.focus())
    }
  }
}
function scrollToEditorHeading(item) {
  const ta = contentRef.value
  if (!ta) return
  const lines = form.content.split('\n')
  const offset = lines.slice(0, item.line || 0).join('\n').length + (item.line ? 1 : 0)
  ta.focus()
  ta.setSelectionRange(offset, offset)
  ta.scrollTop = Math.max(0, (item.line || 0) * 23 - ta.clientHeight / 3)
}

watch(
  () => [form.title, form.tags, form.pinned, form.starred, form.folder_id],
  () => scheduleAutosave()
)

async function toggleStarDoc(id) {
  try {
    const res = await api.starKnowledgeDoc(id)
    if (doc.value && doc.value.id === id) doc.value.starred = res.starred
    const item = baseDocs.value.find((d) => d.id === id) || globalDocs.value.find((d) => d.id === id)
    if (item) item.starred = res.starred
    toast(res.starred ? '已加入收藏' : '已取消收藏', 'good', 1800)
    await loadStats()
    if (nav.value === 'starred') await loadGlobal({ starred: true })
    else if (nav.value === 'library') await loadGlobal({})
    else if (nav.value === 'tags' && activeTag.value) await loadGlobal({ tag: activeTag.value })
  } catch (error) {
    toast(error.message, 'bad', 5000)
  }
}
async function copyDoc(id) {
  try {
    await flushInlineSave()
    const res = await api.duplicateKnowledgeDoc(id)
    toast('已复制为副本', 'good')
    await refresh()
    if (activeBaseId.value) {
      await loadTree(activeBaseId.value)
      if (nav.value === 'base') await loadBaseDocs()
    }
    if (res?.id) await openDoc(res.id)
  } catch (error) {
    toast(error.message, 'bad', 6000)
  }
}
async function downloadDoc(target) {
  const id = typeof target === 'string' ? target : target?.id
  try {
    await flushInlineSave()
    const { blob, filename } = await api.downloadKnowledgeDoc(id)
    const url = URL.createObjectURL(blob)
    const link = document.createElement('a')
    link.href = url
    link.download = filename || 'document.md'
    document.body.appendChild(link)
    link.click()
    link.remove()
    URL.revokeObjectURL(url)
  } catch (error) {
    toast(error.message || '导出失败', 'bad', 5000)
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
async function copyLink(id) {
  await copyText(absoluteLink({ name: 'knowledge-doc', params: { docId: String(id) } }))
}
async function copyBaseLink(id) {
  await copyText(absoluteLink({ name: 'knowledge-base', params: { baseId: String(id) } }))
}

function closeMenu(event) {
  const menu = event.currentTarget.closest('details')
  if (menu) menu.open = false
}

function askDeleteDoc(target) {
  confirm.open = true
  confirm.kind = 'doc'
  confirm.id = target.id
  confirm.title = target.title || '未命名文档'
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
    } else {
      await api.deleteKnowledgeDoc(id)
      if (doc.value && doc.value.id === id) goHome()
      if (form.id === id) editorOpen.value = false
      toast('文档已删除', 'good')
    }
    confirm.open = false
    await refresh()
    if (activeBaseId.value) {
      await loadTree(activeBaseId.value)
      if (nav.value === 'base') await loadBaseDocs()
    }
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
      await openBase(created.id)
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

async function openVersions() {
  if (!doc.value) return
  try {
    await flushInlineSave()
    const res = await api.knowledgeDocVersions(doc.value.id)
    versions.value = res.versions || []
    versionOpen.value = true
  } catch (error) {
    toast(error.message, 'bad', 5000)
  }
}
async function viewVersion(version) {
  try {
    previewVersion.value = await api.knowledgeDocVersion(doc.value.id, version.id)
  } catch (error) {
    toast(error.message, 'bad', 5000)
  }
}
async function restoreVersion(version) {
  try {
    inline.dirty = false
    clearTimeout(inlineSaveTimer)
    await api.restoreKnowledgeDocVersion(doc.value.id, version.id)
    toast('已恢复所选版本', 'good')
    versionOpen.value = false
    previewVersion.value = null
    await openDoc(doc.value.id)
    await refresh()
  } catch (error) {
    toast(error.message, 'bad', 6000)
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
    if (nav.value === 'base' && activeBaseId.value === baseId) await loadBaseDocs()
    if (res?.id) await openDoc(res.id)
  } catch (error) {
    toast(error.message, 'bad', 7000)
  } finally {
    loading.value = false
  }
}

watch(
  () => route.fullPath,
  () => {
    if (routeSyncing) return
    applyRoute()
  }
)

onMounted(async () => {
  await refresh()
  await applyRoute()
})

onBeforeUnmount(() => {
  clearTimeout(inlineSaveTimer)
  if (inline.id && inline.dirty) saveInlineDoc()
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
            <span>知识库</span>
            <button class="mini-add" title="新建知识库" @click="openBaseModal()"><Icon name="plus" :size="13" /></button>
          </div>
          <div class="base-list">
            <div v-for="b in filteredBases" :key="b.id" class="base-entry">
              <div class="base-row" :class="{ active: activeBaseId === b.id && nav === 'base' && activeFolderId === null }">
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
                  @click="openBase(b.id, null)"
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
      <header v-if="!editorOpen && nav !== 'doc'" class="kb-toolbar">
        <button class="icon-btn menu-btn" title="菜单" @click="sidebarOpen = true"><Icon name="menu" :size="17" /></button>
        <button v-if="sideCollapsed" class="icon-btn side-open-btn" title="展开知识树" @click="expandSidebar"><Icon name="panel" :size="17" /></button>
        <div class="crumbs">
          <template v-for="(crumb, index) in crumbs" :key="index">
            <span class="crumb-sep" v-if="index">/</span>
            <span class="crumb" :class="{ last: index === crumbs.length - 1 }">{{ crumb }}</span>
          </template>
        </div>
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
      </header>

      <div v-if="!editorOpen" ref="scrollRef" class="kb-scroll">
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
                <button class="btn ghost sm" @click="openBaseModal()"><Icon name="database" :size="14" /> 创建知识库</button>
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
                    <small>{{ item.base_name || '未分组' }} · {{ timeAgo(item.updated_at) }}</small>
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
                    <small>{{ item.base_name || '未分组' }} · {{ timeAgo(item.updated_at) }}</small>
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

        <!-- ============ BASE ============ -->
        <div v-else-if="nav === 'base'" class="base-view">
          <template v-if="currentBase">
            <section class="base-banner" :style="{ '--tint': baseColor(currentBase) }">
              <span class="base-banner-glow" :style="{ background: gradient(baseColor(currentBase)) }"></span>
              <div class="base-banner-main">
                <span class="base-avatar lg" :style="{ background: gradient(baseColor(currentBase)) }">{{ initial(currentBase.name) }}</span>
                <div class="base-banner-id">
                  <h1>{{ currentBase.name }}</h1>
                  <p>{{ currentBase.description || '暂无描述' }}</p>
                  <div class="base-banner-meta">
                    <span><Icon name="file" :size="13" /> {{ currentBase.doc_count }} 篇文档</span>
                    <span><Icon name="folder" :size="13" /> {{ currentTree.folders.length }} 个文件夹</span>
                    <span><Icon name="clock" :size="13" /> 更新于 {{ timeAgo(currentBase.updated_at) }}</span>
                  </div>
                </div>
              </div>
              <div class="base-banner-actions">
                <button class="btn primary sm" @click="openCreateDoc(currentBase.id)"><Icon name="plus" :size="14" /> 新建文档</button>
                <button class="btn ghost sm" @click="copyBaseLink(currentBase.id)"><Icon name="link" :size="14" /> 复制链接</button>
                <button class="icon-btn banner-icon" title="编辑知识库" @click="openBaseModal(currentBase)"><Icon name="edit" :size="16" /></button>
                <button class="icon-btn banner-icon" title="新建文件夹" @click="openFolderModal()"><Icon name="folder" :size="16" /></button>
                <button class="icon-btn banner-icon" title="导入文档" @click="pickFile"><Icon name="upload" :size="16" /></button>
              </div>
            </section>

            <div class="base-toolbar">
              <div class="filter-tabs">
                <button :class="{ active: activeFolderId === null }" @click="selectFolder(null)">
                  <Icon name="layers" :size="14" /> 全部
                </button>
                <button
                  v-for="f in flattenFolders(currentTree.folders)"
                  :key="f.id"
                  :class="{ active: activeFolderId === f.id }"
                  :style="{ paddingLeft: activeFolderId === f.id ? undefined : undefined }"
                  @click="selectFolder(f.id)"
                >
                  <Icon name="folder" :size="13" /> {{ f.name }}
                </button>
              </div>
              <div class="base-toolbar-right">
                <div class="search-sm">
                  <Icon name="search" :size="14" />
                  <input v-model="docQuery" placeholder="在知识库中搜索" @input="onDocQuery" />
                  <button v-if="docQuery" class="clear-mini" @click="docQuery = ''; loadBaseDocs()"><Icon name="close" :size="12" /></button>
                </div>
                <div class="view-toggle">
                  <button :class="{ active: baseView === 'list' }" title="列表" @click="baseView = 'list'"><Icon name="list" :size="15" /></button>
                  <button :class="{ active: baseView === 'grid' }" title="卡片" @click="baseView = 'grid'"><Icon name="grid" :size="15" /></button>
                </div>
              </div>
            </div>

            <div v-if="activeFolderId !== null && currentFolder" class="folder-note">
              <Icon name="folder" :size="14" />
              <span>文件夹「{{ currentFolder.name }}」</span>
              <button class="link-btn" @click="openFolderModal(currentFolder)"><Icon name="edit" :size="12" /> 重命名</button>
              <button class="link-btn danger-link" @click="askDeleteFolder(currentFolder)"><Icon name="trash" :size="12" /> 删除</button>
            </div>

            <div v-if="baseDocsLoading" class="loading-block"><span class="spin"><Icon name="refresh" :size="20" /></span> 正在加载…</div>

            <div v-else-if="visibleBaseDocs.length" :class="baseView === 'grid' ? 'doc-grid' : 'doc-list'">
              <article v-for="item in visibleBaseDocs" :key="item.id" class="doc-card" :class="{ grid: baseView === 'grid' }" @click="openDoc(item.id)">
                <span class="doc-card-ico" :class="{ pin: item.pinned }"><Icon :name="item.pinned ? 'pin' : 'file'" :size="16" /></span>
                <div class="doc-card-body">
                  <div class="doc-card-title">
                    <b>{{ item.title }}</b>
                    <span v-if="item.starred" class="star-on"><Icon name="star" :size="12" /></span>
                  </div>
                  <p class="doc-card-desc">{{ item.summary || '—' }}</p>
                  <div class="doc-card-meta">
                    <span v-for="tag in item.tags.slice(0, 3)" :key="tag" class="tag">#{{ tag }}</span>
                    <span class="meta-item"><Icon name="clock" :size="11" /> {{ timeAgo(item.updated_at) }}</span>
                    <span class="meta-item"><Icon name="eye" :size="11" /> {{ item.views || 0 }}</span>
                  </div>
                </div>
                <div class="doc-card-actions" @click.stop>
                  <button class="icon-btn" :title="item.starred ? '取消收藏' : '收藏'" @click="toggleStarDoc(item.id)">
                    <Icon name="star" :size="14" :class="{ 'star-on-icon': item.starred }" />
                  </button>
                  <button class="icon-btn danger" title="删除" @click="askDeleteDoc(item)"><Icon name="trash" :size="14" /></button>
                </div>
              </article>
            </div>

            <div v-else class="empty-inline large">
              <Icon name="file" :size="30" />
              <b>{{ docQuery ? '没有匹配的文档' : '这个知识库还是空的' }}</b>
              <p>{{ docQuery ? '换个关键词试试。' : '新建文档或导入文件，开始积累知识。' }}</p>
              <button class="btn primary sm" @click="openCreateDoc(currentBase.id)"><Icon name="plus" :size="14" /> 新建文档</button>
            </div>
          </template>
          <div v-else class="empty-inline large">
            <Icon name="database" :size="30" />
            <b>先创建一个知识库</b>
            <p>知识库用于按主题组织文档，便于检索与分享。</p>
            <button class="btn primary sm" @click="openBaseModal()">新建知识库</button>
          </div>
        </div>

        <!-- ============ DOC READER ============ -->
        <div v-else-if="nav === 'doc'" class="reader">
          <div v-if="docLoading" class="loading-block"><span class="spin"><Icon name="refresh" :size="20" /></span> 正在打开文档…</div>
          <template v-else-if="doc">
            <div class="reader-bar">
              <div class="reader-bar-left">
                <button class="icon-btn reader-menu" title="知识库目录" @click="toggleKnowledgeSidebar"><Icon name="menu" :size="17" /></button>
                <button class="icon-btn back-btn" title="返回知识库" @click="doc.base_id ? openBase(doc.base_id, doc.folder_id || null) : goHome()">
                  <Icon name="chevron-left" :size="18" />
                </button>
                <nav class="reader-crumbs">
                  <button class="rc-link" @click="doc.base_id ? openBase(doc.base_id) : goHome()">{{ doc.base_name || '知识库' }}</button>
                  <template v-for="(crumb, index) in docBreadcrumb" :key="crumb.id">
                    <Icon name="chevron-right" :size="12" class="rc-sep" />
                    <button v-if="index < docBreadcrumb.length - 1" class="rc-link" @click="openDoc(crumb.id)">{{ crumb.title }}</button>
                    <span v-else class="rc-title">{{ crumb.title }}</span>
                  </template>
                </nav>
              </div>
              <div class="reader-bar-actions">
                <span class="doc-save-state" :class="{ saving: inline.saving }">{{ inline.saving ? '保存中…' : inline.dirty ? '未保存' : inline.savedAt ? `已保存 ${inline.savedAt}` : '' }}</span>
                <button class="icon-btn" :class="{ 'active-star': doc.starred }" :title="doc.starred ? '取消收藏' : '收藏'" @click="toggleStarDoc(doc.id)">
                  <Icon name="star" :size="17" />
                </button>
                <button class="btn primary sm share-btn" @click="copyLink(doc.id)"><Icon name="link" :size="14" /> 分享</button>
                <details class="more-menu">
                  <summary class="icon-btn" title="更多"><Icon name="more" :size="18" /></summary>
                  <div class="more-pop" @click="closeMenu">
                    <button @click="openCreateDoc(doc.base_id, { parentDocId: doc.id, folderId: doc.folder_id || '' })"><Icon name="plus" :size="14" /> 新建子页面</button>
                    <button @click="openDocSettings"><Icon name="settings" :size="14" /> 页面设置</button>
                    <span class="more-sep"></span>
                    <button @click="downloadDoc(doc)"><Icon name="download" :size="14" /> 导出 Markdown</button>
                    <button @click="copyDoc(doc.id)"><Icon name="copy" :size="14" /> 复制文档</button>
                    <button @click="openVersions"><Icon name="rotate-ccw" :size="14" /> 历史版本</button>
                    <span class="more-sep"></span>
                    <button class="danger" @click="askDeleteDoc(doc)"><Icon name="trash" :size="14" /> 删除文档</button>
                  </div>
                </details>
              </div>
            </div>

            <div class="reader-grid" :class="{ 'no-toc': !hasToc }">
              <article class="reader-card">
                <div class="reader-head">
                  <textarea
                    ref="docTitleRef"
                    v-model="inline.title"
                    class="doc-title-input"
                    rows="1"
                    placeholder="无标题页面"
                    @input="onInlineTitleInput"
                    @keydown="onTitleKeydown"
                    @blur="flushInlineSave"
                  ></textarea>
                  <div class="reader-meta">
                    <span>最后更新于 {{ timeAgo(doc.updated_at) }}</span>
                    <span>{{ doc.views || 0 }} 次阅读</span>
                    <span>{{ fmtNum(wordCount(doc.content)) }} 字</span>
                    <span>约 {{ readingMinutes(doc.content) }} 分钟</span>
                  </div>
                  <div class="reader-tags">
                    <button v-for="tag in doc.tags" :key="tag" class="tag" @click="openTag(tag)">#{{ tag }}</button>
                    <button class="tag-add" @click="openDocSettings"><Icon name="plus" :size="11" /> 标签</button>
                  </div>
                </div>

                <div class="doc-toolbar">
                  <button title="标题 1" @mousedown.prevent="applyInlineCommand('formatBlock', 'h1')">H1</button>
                  <button title="标题 2" @mousedown.prevent="applyInlineCommand('formatBlock', 'h2')">H2</button>
                  <button title="标题 3" @mousedown.prevent="applyInlineCommand('formatBlock', 'h3')">H3</button>
                  <span class="tb-sep"></span>
                  <button title="加粗" @mousedown.prevent="applyInlineCommand('bold')"><b>B</b></button>
                  <button title="斜体" @mousedown.prevent="applyInlineCommand('italic')"><i>I</i></button>
                  <button title="删除线" @mousedown.prevent="applyInlineCommand('strikeThrough')"><s>S</s></button>
                  <span class="tb-sep"></span>
                  <button title="无序列表" @mousedown.prevent="applyInlineCommand('insertUnorderedList')"><Icon name="list" :size="14" /></button>
                  <button title="有序列表" @mousedown.prevent="applyInlineCommand('insertOrderedList')">1.</button>
                  <button title="引用" @mousedown.prevent="applyInlineCommand('formatBlock', 'blockquote')"><Icon name="message" :size="14" /></button>
                  <button title="行内代码" @mousedown.prevent="wrapInlineCode">&lt;/&gt;</button>
                  <span class="tb-sep"></span>
                  <button title="代码块" @mousedown.prevent="insertInlineBlock('code')">```</button>
                  <button title="表格" @mousedown.prevent="insertInlineBlock('table')"><Icon name="grid" :size="14" /></button>
                  <button title="分割线" @mousedown.prevent="insertInlineBlock('hr')">—</button>
                  <span class="sp"></span>
                  <button class="tb-setting" title="页面设置" @mousedown.prevent="openDocSettings"><Icon name="settings" :size="14" /> 设置</button>
                </div>

                <div
                  ref="docEditorRef"
                  class="doc-editor markdown-body"
                  contenteditable="true"
                  spellcheck="false"
                  data-placeholder="开始输入，选中文字可使用上方格式，或直接粘贴内容…"
                  @input="onInlineInput"
                  @paste="onInlinePaste"
                  @keydown="onInlineKeydown"
                  @blur="flushInlineSave"
                ></div>

                <div class="reader-foot">
                  <span class="muted">创建于 {{ fmtDate(doc.created_at) }}</span>
                  <span class="sp"></span>
                  <button v-if="doc.base_id" class="pill-btn" @click="openBase(doc.base_id)"><Icon name="book" :size="13" /> 所在知识库</button>
                </div>

                <section class="subpages">
                  <div class="section-head">
                    <h2><Icon name="layers" :size="16" /> 子页面 <span v-if="docChildren.length" class="subpages-count">{{ docChildren.length }}</span></h2>
                    <button class="link-btn" @click="openCreateDoc(doc.base_id, { parentDocId: doc.id, folderId: doc.folder_id || '' })"><Icon name="plus" :size="13" /> 新建子页面</button>
                  </div>
                  <div v-if="docChildren.length" class="subpages-grid">
                    <button v-for="child in docChildren" :key="child.id" class="subpage-card" @click="openDoc(child.id)">
                      <span class="subpage-ico"><Icon name="document" :size="15" /></span>
                      <span class="subpage-main">
                        <b>{{ child.title }}</b>
                        <small>{{ timeAgo(child.updated_at) }}</small>
                      </span>
                      <Icon name="arrow-right" :size="14" class="subpage-arrow" />
                    </button>
                  </div>
                  <p v-else class="subpages-empty">还没有子页面，把相关内容拆成子页面，结构更清晰。</p>
                </section>

                <section v-if="related.length" class="related">
                  <div class="section-head"><h2><Icon name="compass" :size="16" /> 相关文档</h2></div>
                  <div class="related-grid">
                    <button v-for="item in related" :key="item.id" class="related-card" @click="openDoc(item.id)">
                      <span class="related-ico"><Icon name="file" :size="15" /></span>
                      <span class="related-main">
                        <b>{{ item.title }}</b>
                        <small>{{ item.base_name || '未分组' }} · {{ timeAgo(item.updated_at) }}</small>
                      </span>
                      <Icon name="arrow-right" :size="14" />
                    </button>
                  </div>
                </section>
              </article>

              <aside v-if="hasToc" class="toc">
                <div class="toc-title"><Icon name="list" :size="14" /> 目录</div>
                <nav class="toc-list">
                  <button
                    v-for="item in docToc"
                    :key="item.id"
                    class="toc-item"
                    :class="{ active: activeTocId === item.id, sub: item.level >= 3 }"
                    @click="scrollToHeading(item.id)"
                  >{{ item.text }}</button>
                </nav>
              </aside>
            </div>
          </template>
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
                <span class="base-pill"><span class="cdot" :style="{ background: baseColorBy(hit.base_id, hit.base_name) }"></span>{{ hit.base_name || '未分组' }}</span>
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
                    <span class="meta-item"><Icon name="database" :size="11" /> {{ item.base_name || '未分组' }}</span>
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
      </div>

      <!-- ============ EDITOR PAGE ============ -->
      <div v-if="editorOpen" class="editor-page">
      <div class="editor-shell">
        <header class="editor-head">
          <button class="icon-btn editor-back" title="返回知识库" @click="closeEditor"><Icon name="chevron-left" :size="18" /></button>
          <div class="editor-crumbs">
            <span class="ec-base">{{ editorBaseName }}</span>
            <Icon name="chevron-right" :size="12" />
            <span class="ec-title truncate">{{ form.title || '无标题文档' }}</span>
            <span class="ec-status" :class="{ saving }">{{ saving ? '保存中…' : autosaveAt ? `已自动保存 ${autosaveAt}` : '未保存' }}</span>
          </div>
          <div class="editor-head-actions">
            <div class="segmented mini">
              <button :class="{ active: editorView === 'write' }" @click="editorView = 'write'"><Icon name="edit" :size="13" /> 编写</button>
              <button :class="{ active: editorView === 'split' }" @click="editorView = 'split'"><Icon name="panel" :size="13" /> 分栏</button>
              <button :class="{ active: editorView === 'preview' }" @click="editorView = 'preview'"><Icon name="eye" :size="13" /> 预览</button>
            </div>
            <button
              class="icon-btn outline-toggle"
              :class="{ active: editorOutline }"
              title="大纲"
              @click="editorOutline = !editorOutline"
            ><Icon name="list" :size="16" /></button>
            <button class="btn primary sm" :disabled="saving" @click="saveDoc"><Icon name="save" :size="14" /> {{ saving ? '保存中…' : '保存' }}</button>
            <button class="icon-btn editor-close" title="返回知识库" @click="closeEditor"><Icon name="close" :size="17" /></button>
          </div>
        </header>

        <div class="editor-main">
          <div class="editor-canvas">
        <div class="editor-top">
          <input v-model="form.title" class="title-input" placeholder="无标题文档" />
          <div class="editor-meta-row">
            <label class="mini-field">
              <span>知识库</span>
              <select v-model="form.base_id" @change="onEditorBaseChange">
                <option v-for="b in bases" :key="b.id" :value="b.id">{{ b.name }}</option>
              </select>
            </label>
            <label class="mini-field">
              <span>文件夹</span>
              <select v-model="form.folder_id">
                <option value="">/ 根目录</option>
                <option v-for="f in editorFolderOptions" :key="f.id" :value="f.id">{{ '　'.repeat(f.depth) }}{{ f.name }}</option>
              </select>
            </label>
            <label class="mini-field grow">
              <span>标签</span>
              <input v-model="form.tags" placeholder="用逗号分隔，如：指南, 新手指引" />
            </label>
            <label class="checkbox"><input v-model="form.pinned" type="checkbox" /> 置顶</label>
            <label class="checkbox"><input v-model="form.starred" type="checkbox" /> 收藏</label>
          </div>
          <div v-if="editorMode === 'create'" class="template-row">
            <span class="template-label">模板：</span>
            <button v-for="tpl in templates" :key="tpl.id" class="template-chip" @click="applyTemplate(tpl)">
              <Icon :name="tpl.icon" :size="13" /> {{ tpl.label }}
            </button>
          </div>
        </div>

        <div class="editor-area" :class="editorView">
          <div v-show="editorView !== 'preview'" class="editor-pane">
            <div class="md-toolbar">
              <button title="标题 1" @click="applyLine('# ')">H1</button>
              <button title="标题 2" @click="applyLine('## ')">H2</button>
              <button title="标题 3" @click="applyLine('### ')">H3</button>
              <span class="tb-sep"></span>
              <button title="加粗" @click="applyMd('**', '**')"><b>B</b></button>
              <button title="斜体" @click="applyMd('*', '*')"><i>I</i></button>
              <button title="删除线" @click="applyMd('~~', '~~')"><s>S</s></button>
              <span class="tb-sep"></span>
              <button title="引用" @click="applyLine('> ')"><Icon name="message" :size="14" /></button>
              <button title="无序列表" @click="applyLine('- ')"><Icon name="list" :size="14" /></button>
              <button title="有序列表" @click="applyLine('1. ')">1.</button>
              <button title="任务清单" @click="applyLine('- [ ] ')"><Icon name="check" :size="14" /></button>
              <span class="tb-sep"></span>
              <button title="行内代码" @click="applyMd('`', '`')"><Icon name="code" :size="14" /></button>
              <button title="代码块" @click="applyMd('\n```\n', '\n```\n', '代码')">```</button>
              <button title="链接" @click="applyMd('[', '](https://)', '链接文字')"><Icon name="link" :size="14" /></button>
              <button title="表格" @click="applyMd('\n| 列1 | 列2 |\n| --- | --- |\n| 内容 | 内容 |\n\n', '')"><Icon name="grid" :size="14" /></button>
              <button title="分割线" @click="applyMd('\n---\n', '')">—</button>
              <span class="sp"></span>
              <span class="tb-count">{{ fmtNum(wordCount(form.content)) }} 字 · 约 {{ readingMinutes(form.content) }} 分钟</span>
            </div>
            <textarea
              ref="contentRef"
              v-model="form.content"
              class="content-input"
              placeholder="开始撰写…输入 / 可快速插入标题、列表、代码块与表格；支持 Markdown 与常用快捷键。"
              @input="onEditorInput"
              @keydown="onEditorKeydown"
              @click="detectSlash"
              @blur="slashOpen = false"
            ></textarea>
            <div v-if="slashOpen && filteredSlash.length" class="slash-menu">
              <div class="slash-head">插入内容 <span v-if="slashQuery">/{{ slashQuery }}</span></div>
              <button
                v-for="(cmd, i) in filteredSlash"
                :key="cmd.id"
                class="slash-item"
                :class="{ active: i === slashIndex }"
                @mousedown.prevent="runSlash(cmd)"
                @mouseenter="slashIndex = i"
              >
                <span class="slash-ico"><Icon :name="cmd.icon" :size="15" /></span>
                <span class="slash-text"><b>{{ cmd.label }}</b><em>{{ cmd.desc }}</em></span>
              </button>
            </div>
          </div>
          <div v-show="editorView !== 'write'" class="preview-pane">
            <div class="preview markdown-body" v-html="previewHtml || '<p class=&quot;preview-empty&quot;>预览区 — 开始输入后在此实时查看效果</p>'"></div>
          </div>
          <aside v-if="editorOutline && editorToc.length > 1" class="editor-outline">
            <div class="editor-outline-title"><Icon name="list" :size="13" /> 大纲</div>
            <button
              v-for="item in editorToc"
              :key="item.id"
              class="editor-outline-item"
              :style="{ paddingLeft: `${8 + (item.level - 1) * 10}px` }"
              @click="scrollToEditorHeading(item)"
            >{{ item.text }}</button>
          </aside>
        </div>
          </div>
        </div>

        <footer class="editor-foot">
          <button v-if="editorMode === 'edit'" class="btn danger ghost sm" @click="askDeleteDoc({ id: form.id, title: form.title })"><Icon name="trash" :size="14" /> 删除</button>
          <span class="sp"></span>
          <span class="save-hint">
            <template v-if="saving">保存中…</template>
            <template v-else-if="autosaveAt">已自动保存 · {{ autosaveAt }}</template>
            <template v-else>内容保存在本机 SQLite</template>
          </span>
          <button class="btn ghost sm" @click="closeEditor">返回知识库</button>
        </footer>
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

    <!-- ============ DOC SETTINGS ============ -->
    <div v-if="docSettingsOpen" class="overlay" @click.self="docSettingsOpen = false">
      <div class="modal sm">
        <div class="modal-head">
          <h3><Icon name="settings" :size="16" /> 页面设置</h3>
          <button class="icon-x" @click="docSettingsOpen = false"><Icon name="close" :size="16" /></button>
        </div>
        <div class="modal-body">
          <label class="field"><span>标签</span><input v-model="docSettings.tags" placeholder="用逗号分隔，如：指南, 新版" /></label>
          <label class="field">
            <span>所属文件夹</span>
            <select v-model="docSettings.folder_id">
              <option value="">/ 根目录</option>
              <option v-for="f in editorFolderOptions" :key="f.id" :value="f.id">{{ '　'.repeat(f.depth) }}{{ f.name }}</option>
            </select>
          </label>
          <label class="checkbox"><input v-model="docSettings.pinned" type="checkbox" /> 置顶</label>
          <label class="checkbox"><input v-model="docSettings.starred" type="checkbox" /> 收藏</label>
        </div>
        <div class="modal-foot">
          <button class="btn ghost" @click="docSettingsOpen = false">取消</button>
          <button class="btn primary" @click="saveDocSettings"><Icon name="save" :size="14" /> 保存</button>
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

    <!-- ============ VERSION HISTORY ============ -->
    <div v-if="versionOpen" class="overlay" @click.self="versionOpen = false; previewVersion = null">
      <div class="modal version-modal">
        <div class="modal-head">
          <h3><Icon name="rotate-ccw" :size="16" /> 历史版本</h3>
          <button class="icon-x" @click="versionOpen = false; previewVersion = null"><Icon name="close" :size="16" /></button>
        </div>
        <div class="version-body">
          <div class="version-list">
            <button
              v-for="version in versions"
              :key="version.id"
              class="version-item"
              :class="{ active: previewVersion && previewVersion.id === version.id }"
              @click="viewVersion(version)"
            >
              <span class="version-dot"></span>
              <span class="version-main">
                <b>{{ version.title || '未命名' }}</b>
                <small>{{ fmtDate(version.created_at) }} · {{ fmtNum(version.size) }} 字</small>
              </span>
            </button>
            <div v-if="!versions.length" class="empty-inline"><Icon name="rotate-ccw" :size="22" /><b>暂无历史版本</b><p>编辑并保存后会自动生成版本快照。</p></div>
          </div>
          <div class="version-preview">
            <template v-if="previewVersion">
              <div class="version-preview-head">
                <b>{{ previewVersion.title }}</b>
                <button class="btn primary sm" @click="restoreVersion(previewVersion)"><Icon name="rotate-ccw" :size="13" /> 恢复此版本</button>
              </div>
              <div class="version-preview-body markdown-body" v-html="renderMarkdown(previewVersion.content)"></div>
            </template>
            <div v-else class="version-placeholder"><Icon name="eye" :size="26" /><p>选择左侧版本查看内容</p></div>
          </div>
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
          <p v-else class="confirm-text">删除文档「{{ confirm.title }}」？此操作不可撤销。</p>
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

.side-cta { width: 100%; display: flex; align-items: center; gap: 8px; border: 1px dashed var(--brand-line); background: var(--brand-soft); color: var(--brand); padding: 9px 12px; border-radius: 10px; font-size: 12.5px; font-weight: 600; cursor: pointer; font-family: inherit; transition: .15s; }
.side-cta:hover { background: color-mix(in srgb, var(--brand) 18%, transparent); border-style: solid; }

.side-nav { display: flex; flex-direction: column; gap: 2px; margin: 12px 0; }
.side-nav button { display: flex; align-items: center; gap: 10px; width: 100%; border: none; background: transparent; color: var(--ink-2); padding: 9px 10px; border-radius: 9px; font-size: 13px; cursor: pointer; font-family: inherit; text-align: left; transition: .14s; }
.side-nav button:hover { background: var(--surface-2); color: var(--ink); }
.side-nav button.active { background: var(--brand-soft); color: var(--brand); font-weight: 600; }
.nav-count { margin-left: auto; font-size: 10.5px; padding: 1px 7px; border-radius: 99px; background: var(--surface-3); color: var(--muted); }

.side-group { margin-top: 6px; }
.side-group-head { display: flex; align-items: center; justify-content: space-between; padding: 0 8px; margin: 12px 0 6px; font-size: 10.5px; letter-spacing: .12em; text-transform: uppercase; color: var(--faint); font-weight: 650; }
.mini-add { border: none; background: transparent; color: var(--muted); cursor: pointer; display: grid; place-items: center; width: 20px; height: 20px; border-radius: 6px; }
.mini-add:hover { background: var(--surface-3); color: var(--brand); }
.base-list { display: flex; flex-direction: column; gap: 2px; }
.base-entry { min-width: 0; }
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
.folder-name { flex: 1; min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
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

.side-tags { display: flex; flex-wrap: wrap; gap: 6px; padding: 0 4px; }
.side-tags button { display: inline-flex; align-items: center; gap: 5px; border: 1px solid var(--line); background: var(--surface-2); color: var(--ink-2); padding: 3px 9px; border-radius: 999px; font-size: 11.5px; cursor: pointer; font-family: inherit; }
.side-tags button:hover { border-color: var(--brand-line); color: var(--brand); }
.side-tags em { font-style: normal; font-size: 10px; color: var(--faint); }

.kb-scrim { display: none; }

/* ---------- Body / toolbar ---------- */
.kb-body { display: flex; flex-direction: column; min-width: 0; min-height: 0; }
.kb-toolbar { display: flex; align-items: center; gap: 12px; padding: 11px 20px; border-bottom: 1px solid var(--line); background: color-mix(in srgb, var(--surface) 72%, transparent); backdrop-filter: blur(14px); flex-shrink: 0; }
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
.pill-btn { display: inline-flex; align-items: center; gap: 5px; border: 1px solid var(--line); background: var(--surface-2); color: var(--ink-2); cursor: pointer; padding: 5px 12px; border-radius: 999px; font-size: 12px; font-weight: 550; font-family: inherit; transition: .14s; }
.pill-btn.danger:hover { border-color: var(--bad); color: var(--bad); background: var(--bad-soft); }
.prop-btn { border: 1px solid var(--line); background: var(--surface-2); color: var(--ink-2); cursor: pointer; padding: 6px 10px; border-radius: 8px; font-size: 12px; font-family: inherit; }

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

/* ---------- Base view ---------- */
.base-view { max-width: 1200px; margin: 0 auto; display: flex; flex-direction: column; gap: 16px; }
.base-banner { position: relative; overflow: hidden; border: 1px solid var(--line); border-radius: 14px; padding: 18px 20px; background: color-mix(in srgb, var(--tint) 6%, var(--surface)); display: flex; align-items: center; justify-content: space-between; gap: 20px; flex-wrap: wrap; }
.base-banner-glow { position: absolute; top: -90px; right: -50px; width: 220px; height: 220px; border-radius: 50%; filter: blur(80px); opacity: .12; pointer-events: none; }
.base-banner-main { display: flex; align-items: center; gap: 14px; min-width: 0; position: relative; }
.base-banner-id { min-width: 0; }
.base-banner-id h1 { margin: 0 0 4px; font-size: 21px; letter-spacing: -.025em; }
.base-banner-id p { margin: 0 0 8px; color: var(--muted); font-size: 12.5px; max-width: 560px; }
.base-banner-meta { display: flex; flex-wrap: wrap; gap: 14px; font-size: 11.5px; color: var(--muted); }
.base-banner-meta span { display: inline-flex; align-items: center; gap: 5px; }
.base-banner-actions { display: flex; align-items: center; flex-wrap: wrap; gap: 8px; position: relative; }
.banner-icon { border: 1px solid var(--line); background: var(--surface-2); width: 34px; height: 34px; border-radius: 9px; }
.banner-icon:hover { border-color: var(--brand-line); color: var(--brand); }

.base-toolbar { display: flex; align-items: center; justify-content: space-between; gap: 14px; flex-wrap: wrap; }
.filter-tabs { display: flex; gap: 6px; overflow-x: auto; padding-bottom: 2px; flex: 1; min-width: 0; }
.filter-tabs button { display: inline-flex; align-items: center; gap: 5px; border: 1px solid var(--line); background: var(--surface-2); color: var(--muted); padding: 6px 12px; border-radius: 999px; font-size: 12px; cursor: pointer; white-space: nowrap; font-family: inherit; transition: .14s; }
.filter-tabs button:hover { color: var(--ink); border-color: var(--brand-line); }
.filter-tabs button.active { background: var(--brand-soft); border-color: var(--brand-line); color: var(--brand); font-weight: 600; }
.base-toolbar-right { display: flex; align-items: center; gap: 10px; }
.search-sm { display: flex; align-items: center; gap: 8px; padding: 7px 12px; border: 1px solid var(--line); border-radius: 999px; background: var(--surface-2); color: var(--muted); width: 240px; }
.search-sm:focus-within { border-color: var(--brand-line); box-shadow: 0 0 0 3px var(--brand-soft); }
.search-sm input { flex: 1; min-width: 0; border: none; background: transparent; color: var(--ink); font-size: 12.5px; }
.search-sm input:focus { outline: none; }
.view-toggle { display: inline-flex; gap: 2px; padding: 3px; border: 1px solid var(--line); border-radius: 9px; background: var(--surface-2); }
.view-toggle button { border: none; background: transparent; color: var(--muted); width: 30px; height: 28px; border-radius: 6px; display: grid; place-items: center; cursor: pointer; }
.view-toggle button.active { background: var(--surface); color: var(--brand); box-shadow: var(--shadow-card); }
.folder-note { display: flex; align-items: center; gap: 8px; font-size: 12.5px; color: var(--ink-2); padding: 8px 14px; border: 1px solid var(--line); border-radius: 10px; background: var(--surface-2); }
.folder-note svg { color: var(--brand); }
.folder-note .sp { flex: 1; }

.doc-list { display: flex; flex-direction: column; border: 1px solid var(--line); border-radius: 12px; background: var(--surface); overflow: hidden; }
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

/* ---------- Reader ---------- */
.reader { max-width: 1180px; margin: 0 auto; }
.reader-bar { position: sticky; top: 0; z-index: 6; display: flex; align-items: center; justify-content: space-between; gap: 12px; padding: 10px 0 12px; margin-bottom: 10px; flex-wrap: wrap; background: color-mix(in srgb, var(--bg) 88%, transparent); backdrop-filter: blur(12px); border-bottom: 1px solid var(--line); }
.reader-bar-left { display: flex; align-items: center; gap: 10px; min-width: 0; flex: 1; }
.back-btn { width: 32px; height: 32px; display: grid; place-items: center; border: 1px solid var(--line); background: var(--surface-2); color: var(--ink-2); border-radius: 9px; cursor: pointer; flex-shrink: 0; }
.back-btn:hover { border-color: var(--brand-line); color: var(--brand); }
.reader-crumbs { display: flex; align-items: center; gap: 7px; min-width: 0; font-size: 12.5px; color: var(--faint); }
.rc-link { border: none; background: transparent; color: var(--muted); font-family: inherit; font-size: 12.5px; cursor: pointer; padding: 2px 4px; border-radius: 6px; max-width: 180px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.rc-link:hover { color: var(--brand); background: var(--brand-soft); }
.rc-sep { flex-shrink: 0; }
.rc-title { color: var(--ink); font-weight: 600; max-width: 420px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.reader-bar-actions { display: flex; align-items: center; gap: 4px; flex-shrink: 0; }
.more-menu { position: relative; }
.more-menu > summary { list-style: none; cursor: pointer; }
.more-menu > summary::-webkit-details-marker { display: none; }
.more-menu[open] > summary { color: var(--brand); background: var(--brand-soft); }
.more-pop { position: absolute; right: 0; top: calc(100% + 6px); z-index: 30; min-width: 172px; display: flex; flex-direction: column; gap: 1px; padding: 6px; border: 1px solid var(--line); border-radius: 10px; background: var(--surface); box-shadow: var(--shadow-soft); }
.more-pop button { display: flex; align-items: center; gap: 9px; width: 100%; border: none; background: transparent; color: var(--ink-2); padding: 8px 10px; border-radius: 7px; font-size: 12.5px; font-family: inherit; text-align: left; cursor: pointer; }
.more-pop button:hover { background: var(--surface-2); color: var(--ink); }
.more-pop button.danger { color: var(--bad); }
.more-pop button.danger:hover { background: var(--bad-soft); }
.more-sep { height: 1px; background: var(--line); margin: 4px 2px; }
.reader-grid { display: grid; grid-template-columns: minmax(0, 1fr) 200px; gap: 32px; justify-content: center; align-items: start; }
.reader-grid.no-toc { grid-template-columns: minmax(0, 860px); }
.reader-card { min-width: 0; padding: 6px 0 40px; }
.reader-head { padding-bottom: 18px; border-bottom: 1px solid var(--line); margin-bottom: 26px; }
.base-pill { display: inline-flex; align-items: center; gap: 6px; font-size: 11.5px; color: var(--ink-2); background: var(--surface-2); border: 1px solid var(--line); padding: 3px 10px; border-radius: 999px; cursor: pointer; font-family: inherit; }
.base-pill:hover { border-color: var(--brand-line); color: var(--brand); }
.cdot { width: 8px; height: 8px; border-radius: 50%; flex-shrink: 0; }
.folder-pill { display: inline-flex; align-items: center; gap: 5px; font-size: 11.5px; color: var(--muted); padding: 3px 10px; border-radius: 999px; border: 1px solid var(--line); }
.reader-title { margin: 0 0 12px; font-size: clamp(28px, 3vw, 36px); line-height: 1.2; letter-spacing: -.03em; font-weight: 700; }
.doc-title-input { display: block; width: 100%; margin: 0 0 12px; padding: 0; border: none; background: transparent; color: var(--ink); font-family: inherit; font-size: clamp(28px, 3vw, 36px); font-weight: 700; line-height: 1.2; letter-spacing: -.03em; resize: none; overflow: hidden; outline: none; min-height: 44px; }
.doc-title-input::placeholder { color: var(--faint); }
.doc-title-input:focus { outline: none; }
.doc-save-state { font-size: 11.5px; color: var(--faint); margin-right: 4px; white-space: nowrap; }
.doc-save-state.saving { color: var(--brand); }
.tag-add { display: inline-flex; align-items: center; gap: 3px; font-size: 11px; color: var(--muted); background: transparent; border: 1px dashed var(--line-strong); padding: 1px 8px; border-radius: 999px; cursor: pointer; font-family: inherit; }
.tag-add:hover { border-color: var(--brand-line); color: var(--brand); background: var(--brand-soft); }
.doc-toolbar { display: flex; align-items: center; gap: 2px; flex-wrap: wrap; padding: 6px 8px; margin-bottom: 18px; border: 1px solid var(--line); border-radius: 10px; background: color-mix(in srgb, var(--surface) 76%, transparent); position: sticky; top: 52px; z-index: 4; backdrop-filter: blur(10px); }
.doc-toolbar button { min-width: 28px; height: 26px; border: none; background: transparent; color: var(--ink-2); border-radius: 6px; cursor: pointer; font-family: inherit; font-size: 12px; display: inline-flex; align-items: center; justify-content: center; padding: 0 6px; }
.doc-toolbar button:hover { background: var(--surface-3); color: var(--brand); }
.doc-toolbar .tb-sep { width: 1px; height: 16px; background: var(--line); margin: 0 4px; }
.doc-toolbar .tb-setting { margin-left: auto; color: var(--muted); gap: 5px; }
.doc-editor { min-height: 320px; outline: none; padding: 2px 0 24px; caret-color: var(--brand); }
.doc-editor.markdown-body { font-size: 15px; line-height: 1.82; }
.doc-editor:empty::before { content: attr(data-placeholder); color: var(--faint); pointer-events: none; }
.doc-editor h1, .doc-editor h2, .doc-editor h3, .doc-editor h4 { scroll-margin-top: 90px; }
.reader-meta { display: flex; flex-wrap: wrap; align-items: center; font-size: 12.5px; color: var(--muted); }
.reader-meta span + span::before { content: '·'; margin: 0 10px; color: var(--faint); }
.reader-tags { display: flex; flex-wrap: wrap; gap: 7px; margin-top: 14px; }
.reader-body { min-height: 120px; }
.reader-body.markdown-body { font-size: 15px; line-height: 1.82; }
.reader-foot { display: flex; align-items: center; gap: 10px; margin-top: 40px; padding-top: 16px; border-top: 1px solid var(--line); }
.reader-foot .sp { flex: 1; }
.subpages { margin-top: 32px; }
.subpages-count { font-size: 11px; color: var(--muted); background: var(--surface-3); padding: 1px 7px; border-radius: 99px; }
.subpages-grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(220px, 1fr)); gap: 10px; }
.subpage-card { display: flex; align-items: center; gap: 10px; padding: 12px 14px; border: 1px solid var(--line); border-radius: 10px; background: var(--surface-2); cursor: pointer; text-align: left; color: var(--ink); font-family: inherit; transition: .14s; }
.subpage-card:hover { border-color: var(--brand-line); background: var(--surface); }
.subpage-ico { width: 30px; height: 30px; border-radius: 8px; display: grid; place-items: center; background: var(--surface-3); color: var(--muted); flex-shrink: 0; }
.subpage-main { flex: 1; min-width: 0; display: flex; flex-direction: column; line-height: 1.35; }
.subpage-main b { font-size: 12.5px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.subpage-main small { font-size: 11px; color: var(--muted); }
.subpage-arrow { color: var(--faint); flex-shrink: 0; }
.subpages-empty { margin: 0; font-size: 12px; color: var(--muted); padding: 12px 14px; border: 1px dashed var(--line); border-radius: 10px; }

.related { margin-top: 36px; }
.related-grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(240px, 1fr)); gap: 10px; }
.related-card { display: flex; align-items: center; gap: 10px; padding: 12px 14px; border: 1px solid var(--line); border-radius: 10px; background: var(--surface-2); cursor: pointer; font-family: inherit; text-align: left; color: var(--ink); transition: .14s; }
.related-card:hover { border-color: var(--brand-line); background: var(--surface); }
.related-ico { width: 30px; height: 30px; border-radius: 8px; display: grid; place-items: center; background: var(--surface-3); color: var(--muted); flex-shrink: 0; }
.related-main { flex: 1; min-width: 0; display: flex; flex-direction: column; line-height: 1.35; }
.related-main b { font-size: 12.5px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.related-main small { font-size: 11px; color: var(--muted); }

.toc { position: sticky; top: 64px; }
.toc-title { display: flex; align-items: center; gap: 6px; font-size: 11px; letter-spacing: .1em; text-transform: uppercase; color: var(--faint); font-weight: 650; margin-bottom: 10px; }
.toc-list { display: flex; flex-direction: column; gap: 1px; border-left: 1px solid var(--line); }
.toc-item { border: none; background: transparent; color: var(--muted); text-align: left; padding: 6px 10px; font-size: 12.5px; cursor: pointer; border-left: 2px solid transparent; margin-left: -1px; font-family: inherit; line-height: 1.4; border-radius: 0 7px 7px 0; transition: .12s; }
.toc-item:hover { color: var(--ink); background: var(--surface-2); }
.toc-item.active { color: var(--brand); border-left-color: var(--brand); background: var(--brand-soft); font-weight: 600; }
.toc-item.sub { padding-left: 22px; font-size: 12px; }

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
.muted { color: var(--muted); font-size: 12px; }

/* ---------- Modals ---------- */
.overlay { position: fixed; inset: 0; background: rgba(0,0,0,.55); backdrop-filter: blur(3px); display: grid; place-items: center; z-index: 120; padding: 16px; }
.modal { width: min(600px, 100%); max-height: 90vh; display: flex; flex-direction: column; background: var(--surface); border: 1px solid var(--line); border-radius: 20px; box-shadow: var(--shadow-soft); overflow: hidden; }
.modal.sm { width: min(460px, 100%); }
.editor-modal { width: min(1120px, 100%); height: min(90vh, 860px); }
.version-modal { width: min(940px, 100%); height: min(84vh, 700px); }
.modal-head { display: flex; align-items: center; justify-content: space-between; gap: 10px; padding: 15px 20px; border-bottom: 1px solid var(--line); flex-shrink: 0; }
.modal-head h3 { margin: 0; font-size: 15px; display: flex; align-items: center; gap: 8px; }
.modal-head-actions { display: flex; align-items: center; gap: 10px; }
.icon-x { border: none; background: transparent; color: var(--muted); cursor: pointer; width: 30px; height: 30px; border-radius: 8px; display: grid; place-items: center; }
.icon-x:hover { background: var(--surface-2); color: var(--ink); }
.warn-dot { display: inline-grid; place-items: center; width: 26px; height: 26px; border-radius: 8px; background: var(--bad-soft); color: var(--bad); }
.modal-body { padding: 18px 20px; overflow: auto; }
.confirm-text { margin: 0; font-size: 13.5px; line-height: 1.6; color: var(--ink); }
.modal-foot { display: flex; align-items: center; gap: 10px; padding: 13px 20px; border-top: 1px solid var(--line); background: var(--surface-2); flex-shrink: 0; }
.modal-foot .sp { flex: 1; }
.save-hint { font-size: 11.5px; color: var(--muted); }

.segmented { display: inline-flex; gap: 3px; padding: 3px; border: 1px solid var(--line); border-radius: 999px; background: var(--surface-2); }
.segmented.mini button { display: inline-flex; align-items: center; gap: 5px; border: none; background: transparent; color: var(--muted); padding: 5px 11px; border-radius: 999px; cursor: pointer; font-size: 12px; font-weight: 550; font-family: inherit; transition: .16s; }
.segmented.mini button.active { background: var(--brand-gradient, var(--brand)); color: #fff; }

/* Editor page */
.editor-page { flex: 1; min-height: 0; display: flex; flex-direction: column; background: var(--bg); overflow: hidden; }
.editor-shell { flex: 1; min-height: 0; display: flex; flex-direction: column; background: radial-gradient(1100px 520px at 82% -12%, color-mix(in srgb, var(--brand) 10%, transparent), transparent 60%); }
.editor-head { display: flex; align-items: center; gap: 12px; padding: 10px 18px; border-bottom: 1px solid var(--line); background: color-mix(in srgb, var(--surface) 86%, transparent); backdrop-filter: blur(14px); flex-shrink: 0; }
.editor-back { flex-shrink: 0; }
.editor-crumbs { display: flex; align-items: center; gap: 7px; min-width: 0; flex: 1; color: var(--faint); }
.ec-base { font-size: 12.5px; color: var(--muted); white-space: nowrap; }
.ec-title { font-size: 13.5px; font-weight: 600; color: var(--ink); max-width: 340px; }
.ec-status { font-size: 11px; color: var(--faint); border: 1px solid var(--line); border-radius: 999px; padding: 2px 9px; white-space: nowrap; }
.ec-status.saving { color: var(--brand); border-color: var(--brand-line); background: var(--brand-soft); }
.editor-head-actions { display: flex; align-items: center; gap: 8px; flex-shrink: 0; }
.editor-main { flex: 1; min-height: 0; display: flex; justify-content: center; padding: 22px 26px 0; overflow: hidden; }
.editor-canvas { width: min(1180px, 100%); display: flex; flex-direction: column; min-height: 0; background: var(--surface); border: 1px solid var(--line); border-bottom: none; border-radius: 18px 18px 0 0; box-shadow: var(--shadow-soft); overflow: hidden; }
.editor-foot { display: flex; align-items: center; gap: 10px; padding: 10px 96px 10px 20px; border-top: 1px solid var(--line); background: var(--surface); flex-shrink: 0; }
.editor-page .editor-top { padding: 26px 34px 0; }
.editor-page .title-input { font-size: clamp(24px, 2.3vw, 32px); padding-bottom: 12px; }
.editor-page .editor-area { margin-top: 16px; }
.editor-page .md-toolbar { padding: 8px 26px; }
.editor-page .content-input { padding: 18px 34px; }
.editor-page .preview { padding: 10px 34px 44px; }
.editor-page .editor-outline { width: 210px; }

/* Editor (legacy modal internals) */
.editor-top { padding: 16px 20px 0; flex-shrink: 0; }
.title-input { width: 100%; border: none; background: transparent; color: var(--ink); font-size: 22px; font-weight: 680; letter-spacing: -.02em; padding: 2px 0 10px; }
.title-input:focus { outline: none; }
.editor-meta-row { display: flex; align-items: flex-end; gap: 12px; flex-wrap: wrap; }
.mini-field { display: flex; flex-direction: column; gap: 4px; }
.mini-field > span { font-size: 10.5px; color: var(--muted); letter-spacing: .04em; }
.mini-field.grow { flex: 1; min-width: 180px; }
.mini-field select, .mini-field input { background: var(--surface-2); border: 1px solid var(--line); color: var(--ink); padding: 7px 10px; border-radius: 8px; font-size: 12.5px; font-family: inherit; }
.mini-field select:focus, .mini-field input:focus { outline: none; border-color: var(--brand); box-shadow: 0 0 0 3px var(--brand-soft); }
.checkbox { display: inline-flex; align-items: center; gap: 6px; font-size: 12.5px; color: var(--muted); cursor: pointer; white-space: nowrap; padding-bottom: 7px; }
.checkbox input { accent-color: var(--brand); }
.template-row { display: flex; align-items: center; flex-wrap: wrap; gap: 7px; margin: 12px 0 2px; }
.template-label { font-size: 11.5px; color: var(--muted); }
.template-chip { display: inline-flex; align-items: center; gap: 5px; border: 1px solid var(--line); background: var(--surface-2); color: var(--ink-2); padding: 4px 10px; border-radius: 999px; font-size: 11.5px; cursor: pointer; font-family: inherit; }
.template-chip:hover { border-color: var(--brand-line); color: var(--brand); background: var(--brand-soft); }

.editor-area { flex: 1; min-height: 0; display: flex; gap: 0; margin-top: 12px; border-top: 1px solid var(--line); }
.editor-pane { flex: 1; min-width: 0; display: flex; flex-direction: column; position: relative; }
.preview-pane { flex: 1; min-width: 0; overflow: auto; border-left: 1px solid var(--line); }
.slash-menu { position: absolute; left: 14px; bottom: 14px; z-index: 6; width: min(300px, 82%); max-height: 264px; overflow: auto; background: var(--elevated, var(--surface)); border: 1px solid var(--line); border-radius: 12px; box-shadow: var(--shadow-soft); padding: 6px; }
.slash-head { font-size: 10.5px; text-transform: uppercase; letter-spacing: .1em; color: var(--faint); padding: 6px 10px; }
.slash-head span { color: var(--brand); }
.slash-item { display: flex; align-items: center; gap: 10px; width: 100%; border: none; background: transparent; color: var(--ink); padding: 7px 10px; border-radius: 8px; cursor: pointer; text-align: left; font-family: inherit; }
.slash-item:hover, .slash-item.active { background: var(--brand-soft); }
.slash-ico { width: 28px; height: 28px; border-radius: 7px; background: var(--surface-2); display: grid; place-items: center; color: var(--brand); flex-shrink: 0; }
.slash-text { display: flex; flex-direction: column; line-height: 1.3; min-width: 0; }
.slash-text b { font-size: 12.5px; }
.slash-text em { font-style: normal; font-size: 11px; color: var(--muted); }
.editor-outline { width: 190px; flex-shrink: 0; border-left: 1px solid var(--line); overflow: auto; padding: 12px 8px; }
.editor-outline-title { display: flex; align-items: center; gap: 6px; font-size: 10.5px; letter-spacing: .1em; text-transform: uppercase; color: var(--faint); font-weight: 650; padding: 0 8px 8px; }
.editor-outline-item { display: block; width: 100%; border: none; background: transparent; color: var(--muted); text-align: left; font-family: inherit; font-size: 12px; line-height: 1.4; padding: 5px 8px; border-radius: 6px; cursor: pointer; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.editor-outline-item:hover { background: var(--surface-2); color: var(--ink); }
.outline-toggle.active { color: var(--brand); background: var(--brand-soft); }
.editor-area.write .preview-pane { display: none; }
.editor-area.preview .editor-pane { display: none; }
.editor-area .preview-pane { display: flex; }
.md-toolbar { display: flex; align-items: center; gap: 2px; padding: 8px 12px; border-bottom: 1px solid var(--line); flex-wrap: wrap; }
.md-toolbar button { min-width: 30px; height: 28px; border: none; background: transparent; color: var(--ink-2); border-radius: 6px; cursor: pointer; font-size: 12px; font-family: inherit; display: inline-flex; align-items: center; justify-content: center; padding: 0 6px; }
.md-toolbar button:hover { background: var(--surface-3); color: var(--brand); }
.tb-sep { width: 1px; height: 16px; background: var(--line); margin: 0 4px; }
.tb-count { font-size: 11px; color: var(--faint); }
.content-input { flex: 1; width: 100%; min-height: 0; resize: none; border: none; background: transparent; color: var(--ink); padding: 16px 20px; font-size: 14px; line-height: 1.75; font-family: var(--font-mono); }
.content-input:focus { outline: none; }
.preview { padding: 8px 26px 40px; }
.preview-empty { color: var(--muted); }

/* Markdown */
.markdown-body { color: var(--ink); font-size: 14.5px; line-height: 1.78; word-break: break-word; }
.markdown-body :deep(h1), .markdown-body :deep(h2), .markdown-body :deep(h3), .markdown-body :deep(h4) { margin: 1.3em 0 .55em; line-height: 1.3; letter-spacing: -.015em; scroll-margin-top: 20px; }
.markdown-body :deep(h1) { font-size: 26px; }
.markdown-body :deep(h2) { font-size: 21px; padding-bottom: .3em; border-bottom: 1px solid var(--line); }
.markdown-body :deep(h3) { font-size: 17.5px; }
.markdown-body :deep(h4) { font-size: 15px; }
.markdown-body :deep(p) { margin: .7em 0; }
.markdown-body :deep(ul), .markdown-body :deep(ol) { padding-left: 1.5em; margin: .6em 0; }
.markdown-body :deep(li) { margin: .3em 0; }
.markdown-body :deep(a) { color: var(--brand); }
.markdown-body :deep(code) { font-family: var(--font-mono); font-size: .88em; background: var(--surface-3); padding: 1px 6px; border-radius: 5px; }
.markdown-body :deep(pre) { background: var(--code-bg); color: #e6edf7; padding: 15px 17px; border-radius: 11px; overflow: auto; margin: 1em 0; }
.markdown-body :deep(pre code) { background: transparent; padding: 0; color: inherit; }
.markdown-body :deep(blockquote) { margin: .9em 0; padding: 6px 16px; border-left: 3px solid var(--brand-line); color: var(--muted); background: var(--surface-2); border-radius: 0 8px 8px 0; }
.markdown-body :deep(table) { border-collapse: collapse; width: 100%; margin: 1em 0; font-size: 13px; }
.markdown-body :deep(th), .markdown-body :deep(td) { border: 1px solid var(--line); padding: 8px 12px; text-align: left; }
.markdown-body :deep(th) { background: var(--surface-2); font-weight: 650; }
.markdown-body :deep(img) { max-width: 100%; border-radius: 10px; }
.markdown-body :deep(hr) { border: none; border-top: 1px solid var(--line); margin: 1.6em 0; }
.markdown-body :deep(task-list) { list-style: none; }

/* Version modal */
.version-body { flex: 1; min-height: 0; display: grid; grid-template-columns: 280px minmax(0, 1fr); }
.version-list { border-right: 1px solid var(--line); overflow-y: auto; padding: 12px; display: flex; flex-direction: column; gap: 4px; }
.version-item { display: flex; align-items: center; gap: 10px; border: 1px solid transparent; background: transparent; padding: 10px 12px; border-radius: 10px; cursor: pointer; text-align: left; font-family: inherit; color: var(--ink); }
.version-item:hover { background: var(--surface-2); }
.version-item.active { background: var(--brand-soft); border-color: var(--brand-line); }
.version-dot { width: 8px; height: 8px; border-radius: 50%; background: var(--brand); flex-shrink: 0; }
.version-main { flex: 1; min-width: 0; display: flex; flex-direction: column; line-height: 1.35; }
.version-main b { font-size: 12.5px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.version-main small { font-size: 11px; color: var(--muted); }
.version-preview { overflow-y: auto; padding: 20px 24px; }
.version-preview-head { display: flex; align-items: center; justify-content: space-between; gap: 12px; padding-bottom: 14px; margin-bottom: 16px; border-bottom: 1px solid var(--line); }
.version-preview-head b { font-size: 15px; }
.version-placeholder { display: flex; flex-direction: column; align-items: center; justify-content: center; gap: 10px; height: 100%; color: var(--muted); font-size: 13px; }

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
  .reader-grid, .reader-grid.no-toc { grid-template-columns: minmax(0, 860px); }
  .toc { display: none; }
  .reader-card { padding: 0 0 28px; }
  .editor-main { padding: 0; }
  .editor-canvas { border-radius: 0; border-left: none; border-right: none; }
  .ec-base, .ec-status { display: none; }
  .ec-title { max-width: 170px; }
  .editor-head .segmented.mini { display: none; }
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
  .doc-toolbar { position: static; top: auto; }
  .doc-title-input { font-size: 26px; }
  .base-grid { grid-template-columns: 1fr; }
  .base-banner { padding: 20px; }
  .base-banner-id h1 { font-size: 20px; }
  .base-banner-actions { width: 100%; }
  .base-banner-actions .btn { flex: 1; }
  .base-toolbar { gap: 10px; }
  .base-toolbar-right { width: 100%; }
  .search-sm { flex: 1; width: auto; }
  .doc-grid { grid-template-columns: 1fr; }
  .doc-card.grid .doc-card-actions { opacity: 1; }
  .doc-list .doc-card-actions { opacity: 1; }
  .reader-bar-actions { width: 100%; justify-content: flex-start; }
  .reader-title { font-size: 26px; }
  .reader-meta { gap: 0; }
  .rc-title { max-width: 52vw; }
  .editor-modal { height: 94vh; width: 100%; }
  .editor-head { padding: 8px 12px; gap: 8px; }
  .editor-head-actions { gap: 6px; }
  .editor-page .editor-top { padding: 18px 18px 0; }
  .editor-page .md-toolbar { padding: 8px 14px; }
  .editor-page .content-input { padding: 16px 18px; }
  .editor-page .preview { padding: 8px 18px 32px; }
  .editor-area.split { flex-direction: column; }
  .editor-area.split .preview-pane { border-left: none; border-top: 1px solid var(--line); }
  .version-body { grid-template-columns: 1fr; }
  .version-list { border-right: none; border-bottom: 1px solid var(--line); max-height: 40%; }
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
</style>
