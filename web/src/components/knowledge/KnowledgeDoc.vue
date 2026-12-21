<script setup>
import { computed, nextTick, onBeforeUnmount, onMounted, reactive, ref, watch } from 'vue'
import { useRouter } from 'vue-router'
import { absoluteUrl, api, knowledgeHtmlPageUrl } from '../../api/client'
import { openHtmlPreview } from '../../composables/useHtmlPreview'
import { state as appState, toast } from '../../stores/app'
import { useKnowledge } from '../../knowledge/store.js'
import { TEMPLATES } from '../../knowledge/templates.js'
import { extractHeadings, blocksPlainText, documentToStandaloneHtml, wordCount, parseBlocks } from '../../knowledge/markdown.js'
import { defaultFlowGraph } from '../../knowledge/flow/schema.js'
import { defaultMindmap } from '../../knowledge/mindmap/schema.js'
import { baseColor, countDescendants, docPath, docSort, downloadText, fmtDate, fmtDateTime, initial, copyText, readingMinutes } from '../../knowledge/utils.js'
import BlockEditor from '../BlockEditor.vue'
import KbIcon from '../KbIcon.vue'
import KnowledgeHeader from './KnowledgeHeader.vue'
import KModal from './KModal.vue'
import ShareModal from './ShareModal.vue'
import DocInfoModal from './DocInfoModal.vue'
import HistoryModal from './HistoryModal.vue'
import MoveModal from './MoveModal.vue'
import ConfirmModal from './ConfirmModal.vue'
import TemplateModal from './TemplateModal.vue'
import AiPanel from './AiPanel.vue'
import CommentsPanel from './CommentsPanel.vue'
import FindBar from './FindBar.vue'
import PresentationMode from './PresentationMode.vue'

const props = defineProps({
  docId: { type: String, required: true },
  panelOpen: { type: Boolean, default: true }
})

const emit = defineEmits(['meta', 'headings', 'active-heading', 'toggle-panel'])

const router = useRouter()
const { state, loadTree, treeOf, baseOf, revealDoc, createDoc, toggleStar, togglePin, trashDoc } = useKnowledge()

const editorRef = ref(null)
const scroller = ref(null)
const titleRef = ref(null)
const findRef = ref(null)
const importInput = ref(null)
const docImportInput = ref(null)

const doc = ref(null)
const loading = ref(false)
const missing = ref(false)
const mode = ref('read')
const title = ref('')
const content = ref('')
const blocks = ref([])
const dirty = ref(false)
const saving = ref(false)
const savedAt = ref('')
const lastSaved = ref('')
const comments = ref([])
const headings = ref([])
const activeHeading = ref('')

const shareOpen = ref(false)
const infoOpen = ref(false)
const historyOpen = ref(false)
const moveOpen = ref(false)
const deleteOpen = ref(false)
const deleting = ref(false)
const templateOpen = ref(false)
const presentOpen = ref(false)
const mentionsOpen = ref(false)
const aiOpen = ref(false)
const commentsOpen = ref(false)
const commentsResolved = ref(false)
const findOpen = ref(false)
const templateBlockId = ref('')
const templateQuery = ref('')
const templatesHidden = ref(false)
const aiSelection = ref('')
const aiSource = ref('')
const commentQuote = ref('')
const find = reactive({ query: '', replace: '', matches: [], index: -1 })
const titleToolbar = reactive({ open: false, x: 0, y: 0 })

let saveTimer = null
let titleTimer = null
let savingPromise = null
let pendingSave = false
let scrollFrame = 0
const AUTOSAVE_DELAY = 700
const TITLE_AUTOSAVE_DELAY = 600

const userName = computed(() => appState.auth?.username || '本地用户')
const settings = computed(() => doc.value?.settings || {})
const isHtmlDoc = computed(
  () => !!doc.value && (doc.value.doc_type === 'html_page' || settings.value.kind === 'html_page' || !!doc.value.html_page)
)
const htmlPageUrl = computed(() => {
  if (!doc.value) return ''
  if (doc.value.html_page?.id) return knowledgeHtmlPageUrl(doc.value.html_page, 'view')
  if (doc.value.html_page_id) return knowledgeHtmlPageUrl(doc.value.html_page_id, 'view')
  return ''
})
const htmlPageAbsoluteUrl = computed(() => absoluteUrl(htmlPageUrl.value))
function openHtmlPage() {
  if (!htmlPageAbsoluteUrl.value) return
  openHtmlPreview(htmlPageAbsoluteUrl.value, doc.value?.title || '')
  router.push(appState.currentId ? `/s/${encodeURIComponent(appState.currentId)}` : '/')
}
const base = computed(() => (doc.value ? baseOf(doc.value.base_id) : null))
const tree = computed(() => (doc.value ? treeOf(doc.value.base_id) : { folders: [], docs: [] }))
const subpages = computed(() => (tree.value.docs || []).filter((item) => (item.parent_doc_id || '') === doc.value?.id).sort(docSort))
const deleteSubCount = computed(() => (doc.value ? countDescendants(tree.value, doc.value.id) : 0))
const ancestors = computed(() => (doc.value ? docPath(tree.value, doc.value.id).slice(0, -1) : []))
const isEmpty = computed(() => blocks.value.length === 1 && blocks.value[0].type === 'p' && !(blocks.value[0].text || '').trim())
const wordTotal = computed(() => wordCount(blocksPlainText(blocks.value)))
const minutes = computed(() => readingMinutes(blocksPlainText(blocks.value)))
const shareLink = computed(() => `${window.location.origin}${window.location.pathname}#/knowledge/doc/${encodeURIComponent(props.docId)}`)
const liked = computed(() => !!settings.value.liked)
const likes = computed(() => Number(settings.value.likes) || 0)
const canEdit = computed(() => (settings.value.permission || 'edit') === 'edit')
const allowComment = computed(() => settings.value.allowComment !== false)
const titleAlign = computed(() => ['left', 'center', 'right'].includes(settings.value.titleAlign) ? settings.value.titleAlign : 'center')

const crumbs = computed(() => {
  const list = [{ label: '知识库', action: 'open-knowledge' }]
  if (base.value) list.push({ label: base.value.name, action: 'open-base', payload: base.value.id })
  for (const item of ancestors.value) list.push({ label: item.title || '无标题页面', action: 'open-doc', payload: item.id })
  list.push({ label: title.value || '无标题页面' })
  return list
})

const subline = computed(() => {
  if (!doc.value) return ''
  const parts = [`最近修改: ${fmtDateTime(doc.value.updated_at)}`]
  if (saving.value) parts.push('保存中…')
  else if (dirty.value) parts.push('自动保存中…')
  else if (savedAt.value) parts.push(`已自动保存 ${savedAt.value}`)
  else parts.push('已保存到本地')
  return parts.join(' · ')
})

const templateCards = computed(() => {
  const keyword = templateQuery.value.trim().toLowerCase()
  const list = keyword ? TEMPLATES.filter((item) => item.label.toLowerCase().includes(keyword) || item.desc.toLowerCase().includes(keyword)) : TEMPLATES
  return list.slice(0, 4)
})

const mentions = computed(() => {
  const names = new Set(settings.value.collaborators || [])
  for (const comment of comments.value) {
    if (comment.author) names.add(comment.author)
    for (const reply of comment.replies || []) if (reply.author) names.add(reply.author)
  }
  const text = blocksPlainText(blocks.value)
  for (const match of text.matchAll(/@([\w\u4e00-\u9fa5.-]{1,20})/g)) names.add(match[1])
  if (doc.value?.owner) names.add(doc.value.owner)
  if (doc.value?.last_editor) names.add(doc.value.last_editor)
  return Array.from(names)
})

function resizeTitle() {
  const node = titleRef.value
  if (!node) return
  node.style.height = 'auto'
  node.style.height = `${Math.max(44, node.scrollHeight)}px`
}

function titleSelection() {
  const node = titleRef.value
  if (!node) return ''
  const start = Number(node.selectionStart) || 0
  const end = Number(node.selectionEnd) || 0
  return end > start ? (node.value || '').slice(start, end) : ''
}

function onTitleSelect() {
  const node = titleRef.value
  if (!node || !titleSelection()) {
    titleToolbar.open = false
    return
  }
  const rect = node.getBoundingClientRect()
  const width = 292
  const w = window.innerWidth || 1280
  titleToolbar.x = Math.max(8, Math.min(w - width - 8, rect.left + rect.width / 2 - width / 2))
  const above = rect.top - 46
  titleToolbar.y = Math.max(8, above < 62 ? rect.bottom + 8 : above)
  titleToolbar.open = true
}

function onTitleBlur() {
  if (dirty.value) save({ silent: true })
  titleToolbar.open = false
}

function setTitleAlign(align) {
  titleToolbar.open = false
  updateSettings({ titleAlign: align })
}

function askAiTitle() {
  const text = titleSelection() || title.value || ''
  titleToolbar.open = false
  openAi({ text, source: 'title' })
}

async function copyTitleSelection() {
  const text = titleSelection() || title.value || ''
  titleToolbar.open = false
  toast((await copyText(text)) ? '已复制' : '复制失败', 'good', 1500)
}

function clock() {
  return new Date().toLocaleTimeString('zh-CN', { hour: '2-digit', minute: '2-digit', hour12: false })
}

function modeStorageKey(id) {
  return `haoyuan:kb-mode:${id}`
}

function storedMode(id) {
  try {
    return id && sessionStorage.getItem(modeStorageKey(id)) === 'edit' ? 'edit' : 'read'
  } catch {
    return 'read'
  }
}

function rememberMode(id, value) {
  try {
    if (!id) return
    if (value === 'edit') sessionStorage.setItem(modeStorageKey(id), 'edit')
    else sessionStorage.removeItem(modeStorageKey(id))
  } catch {
    /* storage may be unavailable */
  }
}

async function load(id) {
  if (!id) return
  loading.value = true
  missing.value = false
  clearTimeout(saveTimer)
  clearTimeout(titleTimer)
  try {
    const data = await api.knowledgeDoc(id)
    doc.value = data
    title.value = data.title === '未命名文档' ? '' : data.title || ''
    content.value = data.content || ''
    lastSaved.value = content.value
    dirty.value = false
    savedAt.value = ''
    const canEditDoc = ((data.settings || {}).permission || 'edit') === 'edit'
    mode.value = canEditDoc && storedMode(id) === 'edit' ? 'edit' : 'read'
    await loadTree(data.base_id)
    revealDoc(data.base_id, data.id)
    api.viewKnowledgeDoc(id).catch(() => {})
    loadComments()
    await nextTick()
    editorRef.value?.editor?.setMarkdown(content.value, { resetHistory: true })
    resizeTitle()
    await nextTick()
    syncHeadings()
    emit('meta', { title: title.value || '无标题页面', baseId: data.base_id })
  } catch (error) {
    missing.value = true
    doc.value = null
  } finally {
    loading.value = false
  }
}

async function loadComments() {
  try {
    const res = await api.knowledgeComments(props.docId)
    comments.value = res.comments || []
  } catch {
    comments.value = []
  }
}

function syncHeadings() {
  const editor = editorRef.value?.editor
  const list = extractHeadings(editor ? editor.blocks : blocks.value)
  headings.value = list
  emit('headings', list)
}

function isDirtyNow(markdown = null) {
  const current = markdown ?? (editorRef.value?.getMarkdown() ?? content.value)
  const currentTitle = title.value.trim()
  const savedTitle = doc.value?.title === '未命名文档' ? '' : doc.value?.title || ''
  return current !== lastSaved.value || currentTitle !== savedTitle
}

function scheduleSave(delay = AUTOSAVE_DELAY) {
  clearTimeout(saveTimer)
  saveTimer = setTimeout(() => {
    saveTimer = null
    save({ silent: true })
  }, delay)
}

function onEditorChange({ markdown, blocks: next }) {
  content.value = markdown
  blocks.value = next
  dirty.value = isDirtyNow(markdown)
  syncHeadings()
  if (dirty.value) {
    if (saving.value) pendingSave = true
    scheduleSave()
  } else {
    clearTimeout(saveTimer)
    saveTimer = null
  }
}

function onTitleInput() {
  resizeTitle()
  dirty.value = true
  emit('meta', { title: title.value || '无标题页面', baseId: doc.value?.base_id })
  clearTimeout(titleTimer)
  if (saving.value) pendingSave = true
  titleTimer = setTimeout(() => {
    titleTimer = null
    save({ silent: true })
  }, TITLE_AUTOSAVE_DELAY)
}

async function save({ silent = false } = {}) {
  if (!doc.value) return
  if (saving.value) {
    pendingSave = true
    return savingPromise
  }
  clearTimeout(saveTimer)
  saveTimer = null
  clearTimeout(titleTimer)
  titleTimer = null
  const markdown = editorRef.value?.getMarkdown() ?? content.value
  const savedTitle = title.value.trim()
  saving.value = true
  let ok = false
  savingPromise = (async () => {
    try {
      const res = await api.updateKnowledgeDoc(doc.value.id, { title: savedTitle, content: markdown, editor: userName.value })
      const now = new Date().toISOString()
      doc.value = { ...doc.value, title: res.title, updated_at: now, last_editor: userName.value }
      lastSaved.value = markdown
      savedAt.value = clock()
      const item = (tree.value.docs || []).find((entry) => entry.id === doc.value.id)
      if (item) {
        item.title = res.title
        item.updated_at = now
      }
      dirty.value = isDirtyNow()
      ok = true
      if (!silent) toast('已保存', 'good', 1400)
    } catch (error) {
      dirty.value = true
      toast(error.message || '保存失败', 'bad', 4000)
    } finally {
      saving.value = false
      if (ok && (dirty.value || pendingSave)) {
        pendingSave = false
        scheduleSave(200)
      } else {
        pendingSave = false
      }
    }
  })()
  await savingPromise
  savingPromise = null
}

async function setMode(next) {
  if (next === mode.value) return
  if (next === 'read') {
    if (saving.value && savingPromise) await savingPromise
    if (dirty.value) await save({ silent: true })
  }
  mode.value = next
  rememberMode(doc.value?.id || props.docId, next)
}

async function updateSettings(patch) {
  if (!doc.value) return
  const merged = { ...settings.value, ...patch }
  doc.value = { ...doc.value, settings: merged }
  try {
    await api.updateKnowledgeDoc(doc.value.id, { settings: merged })
  } catch (error) {
    toast(error.message || '设置保存失败', 'bad', 4000)
  }
  if (patch.widgets) syncWidgets(patch.widgets)
}

function syncWidgets(widgets) {
  const editor = editorRef.value?.editor
  if (!editor) return
  const existing = editor.blocks.filter((block) => block.type === 'toc')
  if (widgets.toc && !existing.length) {
    editor.insertBlockAt(0, parseBlocks('::: toc')[0], { focus: false })
  } else if (!widgets.toc && existing.length) {
    existing.forEach((block) => editor.removeBlock(block.id, { focus: false }))
  }
}

async function toggleLike() {
  if (liked.value) await updateSettings({ liked: false, likes: Math.max(0, likes.value - 1) })
  else await updateSettings({ liked: true, likes: likes.value + 1 })
}

async function toggleTemplate() {
  if (!doc.value) return
  const next = !doc.value.is_template
  try {
    await api.updateKnowledgeDoc(doc.value.id, { is_template: next })
    doc.value = { ...doc.value, is_template: next }
    toast(next ? '已转换为模板' : '已取消模板', 'good', 1600)
  } catch (error) {
    toast(error.message || '操作失败', 'bad', 4000)
  }
}

function toggleShortcut() {
  try {
    const key = 'hy.kb.shortcuts'
    const list = JSON.parse(localStorage.getItem(key) || '[]')
    const next = list.includes(props.docId) ? list.filter((item) => item !== props.docId) : [...list, props.docId]
    localStorage.setItem(key, JSON.stringify(next))
    toast(next.includes(props.docId) ? '已添加到快捷方式' : '已从快捷方式移除', 'good', 1600)
  } catch {
    toast('操作失败', 'bad', 2000)
  }
}

async function pin() {
  if (!doc.value) return
  const next = await togglePin(doc.value.id, doc.value.base_id)
  doc.value = { ...doc.value, pinned: next }
}

async function star() {
  if (!doc.value) return
  const res = await toggleStar(doc.value.id)
  doc.value = { ...doc.value, starred: res.starred }
}

async function duplicate() {
  if (!doc.value) return
  try {
    const res = await api.duplicateKnowledgeDoc(doc.value.id)
    await loadTree(doc.value.base_id, true)
    toast('已创建副本', 'good', 1600)
    if (res?.id) router.push({ name: 'knowledge-doc', params: { docId: res.id } })
  } catch (error) {
    toast(error.message || '复制失败', 'bad', 4000)
  }
}

async function openBase(id) {
  if (id === '' || id === null || id === undefined) {
    router.push({ name: 'knowledge-standalone' })
    return
  }
  router.push({ name: 'knowledge-base', params: { baseId: id } })
}

function remove() {
  if (!doc.value) return
  deleteOpen.value = true
}

async function confirmDeleteDoc() {
  if (!doc.value || deleting.value) return
  deleting.value = true
  const baseId = doc.value.base_id || ''
  try {
    await trashDoc(doc.value.id, baseId)
    deleteOpen.value = false
    if (baseId) router.push({ name: 'knowledge-base', params: { baseId } })
    else router.push({ name: 'knowledge-standalone' })
  } catch (error) {
    toast(error.message || '删除失败', 'bad', 4000)
  } finally {
    deleting.value = false
  }
}

function download(kind) {
  if (!doc.value) return
  const editor = editorRef.value?.editor
  const list = editor ? editor.blocks : blocks.value
  const name = (title.value || '未命名页面').replace(/[\\/:*?"<>|]+/g, '_')
  const markdown = editor ? editor.getMarkdown() : content.value
  if (kind === 'markdown') downloadText(markdown, `${name}.md`, 'text/markdown;charset=utf-8')
  else if (kind === 'html') downloadText(documentToStandaloneHtml(title.value || '未命名页面', list), `${name}.html`, 'text/html;charset=utf-8')
  else if (kind === 'text') downloadText(blocksPlainText(list), `${name}.txt`)
  else if (kind === 'word') {
    const html = `<html xmlns:o="urn:schemas-microsoft-com:office:office" xmlns:w="urn:schemas-microsoft-com:office:word" xmlns="http://www.w3.org/TR/REC-html40"><head><meta charset="utf-8"><title>${title.value || '未命名页面'}</title></head><body>${documentToStandaloneHtml(title.value || '未命名页面', list).replace(/^[\s\S]*<body>/, '').replace(/<\/body>[\s\S]*$/, '')}</body></html>`
    downloadText(html, `${name}.doc`, 'application/msword')
  } else if (kind === 'pdf') printDoc()
}

function printDoc() {
  const previous = document.title
  const docTitle = title.value || '未命名页面'
  const restore = () => {
    document.title = previous
  }
  document.title = docTitle
  window.addEventListener('afterprint', restore, { once: true })
  setTimeout(() => {
    window.print()
    setTimeout(restore, 1500)
  }, 30)
}

async function copyMarkdown() {
  const markdown = editorRef.value?.getMarkdown() ?? content.value
  const text = settings.value.copySource !== false ? `${markdown}\n\n—— 来自豪源知识库《${title.value || '无标题页面'}》` : markdown
  toast((await copyText(text)) ? '已复制全文 Markdown' : '复制失败', 'good', 1800)
}

async function translateDoc() {
  if (!doc.value) return
  const source = blocksPlainText(editorRef.value?.editor?.blocks || blocks.value)
  if (!source.trim()) {
    toast('文档内容为空', 'warn', 1800)
    return
  }
  toast('正在翻译…', 'info', 2000)
  try {
    const res = await api.knowledgeAi({ doc_id: doc.value.id, action: 'translate', selection: source.slice(0, 6000), language: '英语' })
    const created = await createDoc(doc.value.base_id, {
      title: `${title.value || '无标题页面'} (English)`,
      content: res.text || '',
      folder_id: doc.value.folder_id || '',
      parent_doc_id: doc.value.parent_doc_id || ''
    })
    if (created?.id) router.push({ name: 'knowledge-doc', params: { docId: created.id } })
  } catch (error) {
    toast(error.message || '翻译失败', 'bad', 4000)
  }
}

async function saveVersion() {
  if (!doc.value) return
  try {
    await save({ silent: true })
    await api.saveKnowledgeVersion(doc.value.id, { label: `${clock()} 手动保存`, author: userName.value })
    doc.value = { ...doc.value, version_count: (doc.value.version_count || 0) + 1 }
    toast('已另存为版本', 'good', 1600)
  } catch (error) {
    toast(error.message || '保存失败', 'bad', 4000)
  }
}

function goBack() {
  if (window.history.length > 1) {
    router.back()
    return
  }
  const baseId = doc.value?.base_id || ''
  if (baseId) router.push({ name: 'knowledge-base', params: { baseId } })
  else router.push({ name: 'knowledge-standalone' })
}

function applyTemplate(item) {
  templateOpen.value = false
  editorRef.value?.applyTemplate(item.content || '', templateBlockId.value)
  templateBlockId.value = ''
  if (mode.value !== 'edit') mode.value = 'edit'
}

function onTemplateRequest(payload) {
  templateBlockId.value = payload.blockId || ''
  templateOpen.value = true
}

function openAi(payload = {}) {
  aiSelection.value = payload.text || ''
  aiSource.value = payload.source || ''
  aiOpen.value = true
}

function openComment(payload) {
  commentQuote.value = payload.text || ''
  commentsResolved.value = false
  commentsOpen.value = true
}

function openFind() {
  findOpen.value = true
  findRef.value?.focus()
}

function closeFind() {
  findOpen.value = false
  find.query = ''
  find.replace = ''
  find.matches = []
  find.index = -1
  editorRef.value?.clearHighlights()
}

function refreshFind() {
  const matches = editorRef.value?.findMatches(find.query) || []
  find.matches = matches
  find.index = matches.length ? 0 : -1
  editorRef.value?.highlightMatches(matches, find.index)
  if (matches.length) editorRef.value?.revealMatch(matches[0])
}

function stepFind(delta) {
  if (!find.matches.length) return
  find.index = (find.index + delta + find.matches.length) % find.matches.length
  editorRef.value?.highlightMatches(find.matches, find.index)
  editorRef.value?.revealMatch(find.matches[find.index])
}

function replaceCurrent() {
  if (!find.matches.length || find.index < 0) return
  editorRef.value?.replaceMatch(find.matches[find.index], find.replace)
  refreshFind()
}

function replaceAll() {
  if (!find.matches.length) return
  const list = [...find.matches].reverse()
  for (const match of list) editorRef.value?.replaceMatch(match, find.replace)
  refreshFind()
  toast(`已替换 ${list.length} 处`, 'good', 1600)
}

function onScroll() {
  cancelAnimationFrame(scrollFrame)
  scrollFrame = requestAnimationFrame(() => {
    const editor = editorRef.value?.editor
    const box = scroller.value
    if (!editor || !box) return
    const top = box.getBoundingClientRect().top + 110
    let current = ''
    for (const heading of headings.value) {
      const node = editor.els.get(heading.id)
      if (!node) continue
      if (node.getBoundingClientRect().top <= top) current = heading.id
      else break
    }
    if (current !== activeHeading.value) {
      activeHeading.value = current
      emit('active-heading', current)
    }
  })
}

function scrollToHeading(id) {
  editorRef.value?.scrollToBlock(id)
  activeHeading.value = id
  emit('active-heading', id)
}

function focusEditor() {
  if (mode.value !== 'edit') mode.value = 'edit'
  nextTick(() => editorRef.value?.focus())
}

async function upload(file) {
  const asset = await api.uploadKnowledgeAsset(file)
  return asset
}

function loadSync(id) {
  return api.knowledgeSync(id).then((res) => res.content || '')
}

function saveSync(id, text) {
  return api.saveKnowledgeSync(id, text)
}

async function onImportFile(event) {
  const file = event.target.files?.[0]
  event.target.value = ''
  if (!file) return
  try {
    const text = await file.text()
    if (isEmpty.value) editorRef.value?.editor?.setBlocks(parseBlocks(text))
    else editorRef.value?.insertBelow(text)
    toast('已导入内容', 'good', 1600)
  } catch (error) {
    toast(error.message || '导入失败', 'bad', 4000)
  }
}

async function createSubpage() {
  if (!doc.value) return
  try {
    const created = await createDoc(doc.value.base_id, { parent_doc_id: doc.value.id, folder_id: doc.value.folder_id || '' })
    if (created?.id) router.push({ name: 'knowledge-doc', params: { docId: created.id } })
  } catch (error) {
    toast(error.message || '创建失败', 'bad', 4000)
  }
}

async function onCreate(kind) {
  if (!doc.value) return
  if (kind === 'template') {
    templateBlockId.value = ''
    templateOpen.value = true
    return
  }
  if (kind === 'import') {
    docImportInput.value?.click()
    return
  }
  if (kind === 'image') {
    const editor = editorRef.value?.editor
    if (editor) editor.opts.onInsertAction('upload-image', { blockId: editor.activeBlockId() })
    return
  }
  const bitable = { view: 'table', records: [{ id: 'r1', title: '示例任务', status: '未开始', owner: '', start: '', end: '', tag: '', note: '' }] }
  const presets = {
    doc: { title: '', content: '' },
    table: { title: '数据表格', content: '# 数据表格\n\n| 列 1 | 列 2 | 列 3 |\n| --- | --- | --- |\n|  |  |  |\n|  |  |  |\n' },
    bitable: { title: '多维表格', content: `# 多维表格\n\n::: bitable\n${JSON.stringify(bitable)}\n:::\n` },
    flow: { title: '流程图', content: `# 流程图\n\n::: flow\n${JSON.stringify(defaultFlowGraph())}\n:::\n` },
    mindmap: { title: '思维导图', content: `# 思维导图\n\n::: mindmap\n${JSON.stringify(defaultMindmap())}\n:::\n` }
  }
  try {
    const created = await createDoc(doc.value.base_id, { ...(presets[kind] || presets.doc), folder_id: doc.value.folder_id || '' })
    if (created?.id) router.push({ name: 'knowledge-doc', params: { docId: created.id } })
  } catch (error) {
    toast(error.message || '创建失败', 'bad', 4000)
  }
}

async function onDocImportFile(event) {
  const file = event.target.files?.[0]
  event.target.value = ''
  if (!file || !doc.value) return
  try {
    const created = await api.addKnowledgeDocFile(doc.value.base_id, file)
    await loadTree(doc.value.base_id, true)
    toast('文件已导入为新文档', 'good', 1800)
    if (created?.id) router.push({ name: 'knowledge-doc', params: { docId: created.id } })
  } catch (error) {
    toast(error.message || '导入失败', 'bad', 5000)
  }
}

function onBeforeUnload() {
  if (dirty.value) save({ silent: true })
}

function onVisibilityChange() {
  if (document.visibilityState === 'hidden' && dirty.value) save({ silent: true })
}

function onGlobalKey(event) {
  const meta = event.metaKey || event.ctrlKey
  if (meta && event.key.toLowerCase() === 'f' && !event.shiftKey) {
    event.preventDefault()
    openFind()
  }
}

watch(
  () => props.docId,
  async (id) => {
    closeFind()
    aiOpen.value = false
    commentsOpen.value = false
    titleToolbar.open = false
    if (dirty.value) await save({ silent: true })
    load(id)
  },
  { immediate: true }
)

watch(
  () => find.query,
  () => {
    if (findOpen.value) refreshFind()
  }
)

onMounted(() => {
  window.addEventListener('keydown', onGlobalKey)
  window.addEventListener('beforeunload', onBeforeUnload)
  window.addEventListener('pagehide', onBeforeUnload)
  document.addEventListener('visibilitychange', onVisibilityChange)
})

onBeforeUnmount(() => {
  window.removeEventListener('keydown', onGlobalKey)
  window.removeEventListener('beforeunload', onBeforeUnload)
  window.removeEventListener('pagehide', onBeforeUnload)
  document.removeEventListener('visibilitychange', onVisibilityChange)
  clearTimeout(saveTimer)
  clearTimeout(titleTimer)
  cancelAnimationFrame(scrollFrame)
  if (dirty.value) save({ silent: true })
})

defineExpose({
  load,
  save,
  setMode,
  scrollToHeading,
  get doc() {
    return doc.value
  },
  get headings() {
    return headings.value
  },
  get activeHeading() {
    return activeHeading.value
  }
})
</script>

<template>
  <div class="kdoc-shell">
    <KnowledgeHeader
      :crumbs="crumbs"
      :title="title"
      :subline="subline"
      :mode="mode"
      :panel-open="panelOpen"
      :pinned="!!doc?.pinned"
      :starred="!!doc?.starred"
      :is-template="!!doc?.is_template"
      :settings="settings"
      :user="userName"
      :can-edit="canEdit"
      @toggle-panel="emit('toggle-panel')"
      @go-home="router.push('/')"
      @open-knowledge="router.push('/knowledge')"
      @open-base="openBase"
      @open-doc="(id) => router.push({ name: 'knowledge-doc', params: { docId: id } })"
      @share="shareOpen = true"
      @set-mode="setMode"
      @present="presentOpen = true"
      @search="findOpen ? closeFind() : openFind()"
      @create="onCreate"
      @ai="openAi({ text: editorRef?.getSelection()?.text || '', source: 'header' })"
      @pin="pin"
      @star="star"
      @find="openFind"
      @move="moveOpen = true"
      @duplicate="duplicate"
      @download="download"
      @translate="translateDoc"
      @print="printDoc"
      @save-version="saveVersion"
      @back="goBack"
      @info="infoOpen = true"
      @mentions="mentionsOpen = true"
      @history="historyOpen = true"
      @comments="commentsResolved = true; commentsOpen = true"
      @delete="remove"
      @update-settings="updateSettings"
      @template-toggle="toggleTemplate"
      @widget="(id) => id === 'shortcut' && toggleShortcut()"
      @copy-markdown="copyMarkdown"
      @import="importInput?.click()"
    />

    <div class="kdoc" :class="[`kdoc-${settings.width || 'wide'}`, `kdoc-font-${settings.fontSize || 'md'}`]">
    <div v-if="findOpen" class="kdoc-find">
      <FindBar
        ref="findRef"
        v-model:query="find.query"
        v-model:replace-text="find.replace"
        :count="find.matches.length"
        :index="find.index"
        @next="stepFind(1)"
        @prev="stepFind(-1)"
        @replace="replaceCurrent"
        @replace-all="replaceAll"
        @close="closeFind"
      />
    </div>

    <div class="kdoc-body">
    <div ref="scroller" class="kdoc-scroll" @scroll="onScroll">
      <div class="kdoc-canvas">
        <div v-if="loading" class="kdoc-loading"><span class="kspin"></span> 正在打开文档…</div>
        <template v-else-if="doc">
          <div v-if="isHtmlDoc" class="kdoc-html-page">
            <div class="kdoc-html-badge"><KbIcon name="doc" :size="14" /> HTML页面 · 链接记录</div>
            <h1 class="kdoc-html-title">{{ title || doc.title || 'HTML页面' }}</h1>
            <p class="kdoc-html-desc">{{ doc.html_page?.description || doc.summary || '该知识库记录指向一个独立的 HTML 页面文件，源数据为 HTML 页面代码。' }}</p>
            <div class="kdoc-html-meta">
              <span>知识库：{{ doc.base_name || '默认知识库' }}</span>
              <span v-if="doc.html_page?.size">大小：{{ Math.max(1, Math.round((doc.html_page.size || 0) / 1024 * 10) / 10) }} KB</span>
              <span>创建于：{{ fmtDateTime(doc.created_at) }}</span>
            </div>
            <div class="kdoc-html-actions">
              <button type="button" class="kbtn primary" @click="openHtmlPage">
                <KbIcon name="chevron-right" :size="14" /> 新窗口打开页面
              </button>
              <button type="button" class="kbtn" @click="copyText(htmlPageAbsoluteUrl).then((ok) => toast(ok ? '页面链接已复制' : '复制失败', 'good', 1600))">
                <KbIcon name="link" :size="14" /> 复制页面链接
              </button>
            </div>
            <iframe v-if="htmlPageUrl" :src="htmlPageUrl" class="kdoc-html-frame" title="HTML页面预览"></iframe>
          </div>
          <template v-else>
          <div v-if="settings.watermark" class="kdoc-watermark" aria-hidden="true">豪源 · {{ userName }}</div>

          <textarea
            ref="titleRef"
            v-model="title"
            class="kdoc-title"
            rows="1"
            placeholder="无标题页面"
            :readonly="mode === 'read'"
            :style="{ textAlign: titleAlign }"
            @input="onTitleInput"
            @keydown.enter.prevent="focusEditor"
            @focus="mode === 'read' && canEdit ? setMode('edit') : undefined"
            @select="onTitleSelect"
            @mouseup="onTitleSelect"
            @keyup="onTitleSelect"
            @blur="onTitleBlur"
          ></textarea>

          <div v-if="titleToolbar.open" class="ktb" :style="{ left: `${titleToolbar.x}px`, top: `${titleToolbar.y}px` }" @mousedown.prevent>
            <button type="button" class="ktb-ai" @click="askAiTitle">
              <span class="ktb-ai-dot"><KbIcon name="ai" :size="13" /></span>
              <span>问问 豪源</span>
            </button>
            <span class="ktb-sep"></span>
            <button type="button" class="ktb-btn" :class="{ active: titleAlign === 'left' }" title="左对齐" @click="setTitleAlign('left')"><KbIcon name="align-left" :size="16" /></button>
            <button type="button" class="ktb-btn" :class="{ active: titleAlign === 'center' }" title="居中对齐" @click="setTitleAlign('center')"><KbIcon name="align-center" :size="16" /></button>
            <button type="button" class="ktb-btn" :class="{ active: titleAlign === 'right' }" title="右对齐" @click="setTitleAlign('right')"><KbIcon name="align-right" :size="16" /></button>
            <span class="ktb-sep"></span>
            <button type="button" class="ktb-btn" title="复制标题" @click="copyTitleSelection"><KbIcon name="copy" :size="16" /></button>
          </div>

          <div class="kdoc-meta">
            <span class="kdoc-avatar" :style="{ background: baseColor(base) }">{{ initial(userName) }}</span>
            <b>{{ doc.last_editor || doc.owner || '本地用户' }}</b>
            <span class="kdoc-meta-sep"></span>
            <span>{{ fmtDate(doc.updated_at) }}修改</span>
            <span v-if="settings.widgets?.wordCount" class="kdoc-meta-extra">{{ wordTotal }} 字 · 约 {{ minutes }} 分钟</span>
            <span v-if="doc.is_template" class="kdoc-chip">模板</span>
            <span v-if="!canEdit" class="kdoc-chip">只读</span>
          </div>

          <div v-if="doc.tags && doc.tags.length" class="kdoc-tags">
            <span v-for="tag in doc.tags" :key="tag" class="kdoc-tag">#{{ tag }}</span>
          </div>

          <div v-if="settings.widgets?.info" class="kdoc-info">
            <span>创建于 {{ fmtDateTime(doc.created_at) }}</span>
            <span>所有者 {{ doc.owner || '本地用户' }}</span>
            <span>{{ doc.views || 0 }} 次阅读</span>
            <span>{{ doc.version_count || 0 }} 个版本</span>
          </div>

          <BlockEditor
            ref="editorRef"
            v-model="content"
            :editable="mode === 'edit' && canEdit"
            :can-edit="canEdit"
            :allow-comment="allowComment"
            :comments="comments"
            :subpages="subpages"
            :upload="upload"
            :load-sync="loadSync"
            :save-sync="saveSync"
            placeholder="输入“/”快速插入内容，或点击左侧 ＋ 新建子页面列表"
            @change="onEditorChange"
            @request-edit="canEdit && setMode('edit')"
            @open-doc="(id) => router.push({ name: 'knowledge-doc', params: { docId: id } })"
            @create-subpage="createSubpage"
            @heading-click="scrollToHeading"
            @comment-click="commentsOpen = true"
            @save="save()"
            @ai="openAi"
            @comment="openComment"
            @template="onTemplateRequest"
          />

          <div v-if="isEmpty && !templatesHidden" class="kdoc-templates">
            <div class="kdoc-templates-head">
              <div class="kdoc-templates-search">
                <KbIcon name="search" :size="14" />
                <input v-model="templateQuery" placeholder="输入关键词搜索模板" />
              </div>
              <button type="button" class="kdoc-templates-hide" @click="templatesHidden = true">隐藏</button>
            </div>
            <div class="kdoc-templates-cards">
              <button v-for="item in templateCards" :key="item.id" type="button" class="kdoc-tpl" @click="applyTemplate(item)">
                <span class="kdoc-tpl-title">{{ item.label }}</span>
                <span class="kdoc-tpl-art" :style="{ background: `linear-gradient(160deg, ${item.tint}, #ffffff)` }">
                  <span class="kdoc-tpl-icon" :style="{ background: item.accent }"><KbIcon :name="item.icon" :size="16" /></span>
                  <i></i><i></i><i></i>
                </span>
              </button>
              <button type="button" class="kdoc-tpl more" @click="templateOpen = true">
                <span class="kdoc-tpl-more-icon"><KbIcon name="chevron-right" :size="16" /></span>
                <span class="kdoc-tpl-more-text">更多模板</span>
              </button>
            </div>
          </div>
          <button v-else-if="isEmpty" type="button" class="kdoc-templates-show" @click="templatesHidden = false">显示模板</button>

          <div v-if="subpages.length" class="kdoc-subpages">
            <div class="kdoc-subpages-title">子页面</div>
            <button
              v-for="item in subpages"
              :key="item.id"
              type="button"
              class="kdoc-subpage"
              @click="router.push({ name: 'knowledge-doc', params: { docId: item.id } })"
            >
              <KbIcon name="doc" :size="16" />
              <span>{{ item.title || '无标题页面' }}</span>
              <KbIcon name="chevron-right" :size="13" class="kdoc-subpage-arrow" />
            </button>
          </div>

          <div class="kdoc-end">
            <button v-if="settings.widgets?.likes" type="button" class="kdoc-like" :class="{ on: liked }" @click="toggleLike">
              <KbIcon name="like" :size="15" />
              <span>{{ likes || '点赞' }}</span>
            </button>
            <span class="sp"></span>
            <span class="kdoc-words">{{ wordTotal }} 字</span>
          </div>
          </template>
        </template>
        <div v-else class="kempty kdoc-missing">
          <KbIcon name="doc" :size="30" />
          <b>文档不存在或已被删除</b>
          <button type="button" class="kbtn" @click="router.push('/knowledge')">返回知识库</button>
        </div>
      </div>
    </div>

    <AiPanel
      v-if="aiOpen"
      :doc-id="docId"
      :doc-title="title || '无标题页面'"
      :selection="aiSelection"
      :selection-source="aiSource"
      @close="aiOpen = false"
      @replace="(text) => editorRef?.replaceSelection(text)"
      @insert="(text) => editorRef?.insertBelow(text)"
      @copy="(text) => copyText(text).then((ok) => toast(ok ? '已复制' : '复制失败', 'good', 1500))"
    />

    <CommentsPanel
      v-if="commentsOpen"
      :doc-id="docId"
      :author="userName"
      :quote="commentQuote"
      :show-resolved="commentsResolved"
      @close="commentsOpen = false"
      @changed="(list) => (comments = list)"
    />

    <div class="kdoc-float" :class="{ shifted: aiOpen || commentsOpen }">
      <button type="button" title="复制链接" @click="copyText(shareLink).then((ok) => toast(ok ? '链接已复制' : '复制失败', 'good', 1600))"><KbIcon name="link" :size="16" /></button>
      <button type="button" title="字数统计" @click="infoOpen = true"><KbIcon name="info" :size="16" /></button>
    </div>
    </div>

    <ShareModal
      v-if="shareOpen"
      :link="shareLink"
      :title="title || '无标题页面'"
      :settings="settings"
      @close="shareOpen = false"
      @update-settings="updateSettings"
      @copy="(link) => copyText(link).then((ok) => toast(ok ? '链接已复制' : '复制失败', 'good', 1600))"
    />

    <DocInfoModal
      v-if="infoOpen"
      :doc="doc"
      :path="[base?.name, ...ancestors.map((item) => item.title), title || '无标题页面'].filter(Boolean)"
      :version-count="doc?.version_count || 0"
      :comment-count="comments.length"
      :word-total="wordTotal"
      @close="infoOpen = false"
    />

    <HistoryModal
      v-if="historyOpen"
      :doc-id="docId"
      :doc-title="title"
      :author="userName"
      @close="historyOpen = false"
      @restored="load(docId)"
    />

    <MoveModal v-if="moveOpen" :doc="doc" @close="moveOpen = false" @moved="load(docId)" />

    <ConfirmModal
      v-if="deleteOpen && doc"
      title="移入回收站"
      :message="`确定删除「${title || '无标题页面'}」吗？`"
      :warn="deleteSubCount ? `该文档包含 ${deleteSubCount} 个子文档，将一并移入回收站。` : ''"
      confirm-text="删除"
      :busy="deleting"
      @close="deleteOpen = false"
      @confirm="confirmDeleteDoc"
    >
      删除后可在回收站中恢复。
    </ConfirmModal>

    <TemplateModal v-if="templateOpen" @close="templateOpen = false" @pick="applyTemplate" />

    <PresentationMode v-if="presentOpen" :title="title || '无标题页面'" :blocks="blocks" @close="presentOpen = false" />

    <KModal v-if="mentionsOpen" title="提及的人" icon="mention" width="420px" @close="mentionsOpen = false">
      <div v-if="mentions.length" class="klist">
        <div v-for="name in mentions" :key="name" class="klist-item">
          <span class="kdoc-avatar">{{ initial(name) }}</span>
          <span class="sp">{{ name }}</span>
        </div>
      </div>
      <div v-else class="kempty">
        <KbIcon name="mention" :size="24" />
        <b>还没有提及任何人</b>
        <span>在正文中输入 @姓名，或在评论中参与讨论</span>
      </div>
    </KModal>

    <input ref="importInput" type="file" hidden accept=".md,.markdown,.txt" @change="onImportFile" />
    <input ref="docImportInput" type="file" hidden accept=".txt,.md,.markdown,.pdf,.docx,.html,.htm,.json,.csv,.log,.xml,.yaml,.yml,text/*,application/pdf" @change="onDocImportFile" />
    </div>
  </div>
</template>

<style scoped>
.kdoc-shell { flex: 1; min-width: 0; min-height: 0; display: flex; flex-direction: column; background: var(--kb-bg); }
.kdoc { position: relative; flex: 1; min-width: 0; min-height: 0; display: flex; flex-direction: column; background: var(--kb-bg); color: var(--kb-ink); }
.kdoc-body { position: relative; flex: 1; min-width: 0; min-height: 0; display: flex; }
.kdoc-body :deep(.kpanel) { position: relative; flex: 0 0 min(380px, 100%); top: auto; right: auto; bottom: auto; z-index: 1; }
.kdoc-scroll { flex: 1; min-width: 0; min-height: 0; overflow-y: auto; scroll-behavior: smooth; }
.kdoc-canvas { position: relative; width: 100%; margin: 0 auto; padding: 56px 72px 96px; }
.kdoc-default .kdoc-canvas { max-width: 920px; }
.kdoc-wide .kdoc-canvas { max-width: 1180px; }
.kdoc-full .kdoc-canvas { max-width: none; padding-left: 96px; padding-right: 96px; }
.kdoc-font-sm .kdoc-canvas { font-size: 14.5px; }
.kdoc-font-lg .kdoc-canvas { font-size: 17.5px; }
.kdoc-loading { display: flex; align-items: center; justify-content: center; gap: 10px; padding: 80px 0; color: var(--kb-faint); font-size: 13.5px; }
.kdoc-watermark { position: absolute; inset: 0; pointer-events: none; z-index: 0; opacity: .05; font-size: 22px; font-weight: 700; background-image: repeating-linear-gradient(-28deg, transparent 0 120px, currentColor 120px 121px); }
.kdoc-title {
  position: relative;
  z-index: 1;
  display: block;
  width: 100%;
  margin: 0 0 14px;
  padding: 0;
  border: none;
  outline: none;
  resize: none;
  overflow: hidden;
  background: transparent;
  color: var(--kb-ink);
  font-family: inherit;
  font-size: 34px;
  font-weight: 700;
  line-height: 1.3;
  letter-spacing: -.015em;
}
.kdoc-title::placeholder { color: var(--kb-faint); opacity: .7; }
.kdoc-title[readonly] { cursor: default; }
.ktb {
  position: fixed;
  z-index: 1400;
  display: flex;
  align-items: center;
  gap: 2px;
  max-width: calc(100vw - 16px);
  padding: 5px 6px;
  border: 1px solid var(--kb-line);
  border-radius: 11px;
  background: var(--kb-bg);
  box-shadow: var(--kb-shadow-lg);
  color: var(--kb-ink);
  animation: kb-pop .1s ease-out;
}
.ktb-btn {
  flex: 0 0 auto;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 30px;
  height: 30px;
  border: none;
  border-radius: 7px;
  background: transparent;
  color: var(--kb-ink-2);
  cursor: pointer;
}
.ktb-btn:hover { background: var(--kb-hover); color: var(--kb-blue); }
.ktb-btn.active { background: var(--kb-blue-soft); color: var(--kb-blue); }
.ktb-sep { flex: 0 0 1px; width: 1px; height: 16px; margin: 0 3px; background: var(--kb-line); }
.ktb-ai {
  flex: 0 0 auto;
  display: inline-flex;
  align-items: center;
  gap: 6px;
  height: 30px;
  padding: 0 10px 0 6px;
  border: none;
  border-radius: 8px;
  background: linear-gradient(135deg, var(--kb-ai-1), var(--kb-ai-2));
  color: #fff;
  font-size: 12.5px;
  font-weight: 600;
  cursor: pointer;
  white-space: nowrap;
}
.ktb-ai:hover { filter: brightness(1.08); }
.ktb-ai-dot { width: 18px; height: 18px; display: grid; place-items: center; border-radius: 50%; background: rgba(255, 255, 255, .22); }
.kdoc-meta { position: relative; z-index: 1; display: flex; align-items: center; justify-content: center; flex-wrap: wrap; gap: 8px; margin-bottom: 10px; font-size: 13px; color: var(--kb-muted); }
.kdoc-meta b { font-weight: 500; color: var(--kb-ink-2); }
.kdoc-meta-sep { width: 1px; height: 12px; background: var(--kb-line); }
.kdoc-meta-extra { color: var(--kb-faint); }
.kdoc-avatar { width: 22px; height: 22px; flex: 0 0 22px; display: grid; place-items: center; border-radius: 50%; background: var(--kb-blue); color: #fff; font-size: 11px; font-weight: 700; }
.kdoc-chip { padding: 1px 8px; border-radius: 99px; background: var(--kb-blue-soft); color: var(--kb-blue); font-size: 11.5px; }
.kdoc-tags { position: relative; z-index: 1; display: flex; justify-content: center; flex-wrap: wrap; gap: 6px; margin-bottom: 12px; }
.kdoc-tag { font-size: 12px; color: var(--kb-blue); background: var(--kb-blue-soft); padding: 1px 9px; border-radius: 99px; }
.kdoc-info { position: relative; z-index: 1; display: flex; justify-content: center; flex-wrap: wrap; gap: 14px; margin: 0 0 14px; padding: 8px 12px; border-radius: 9px; background: var(--kb-bg-2); font-size: 12px; color: var(--kb-faint); }
.kdoc-canvas :deep(.kb-editor) { position: relative; z-index: 1; margin-top: 18px; }

.kdoc-templates { margin-top: 34px; padding-top: 18px; border-top: 1px solid var(--kb-line-soft); }
.kdoc-templates-head { display: flex; align-items: center; justify-content: space-between; gap: 12px; margin-bottom: 12px; }
.kdoc-templates-search { display: flex; align-items: center; gap: 7px; width: 260px; max-width: 70%; height: 34px; padding: 0 11px; border: 1px solid var(--kb-line); border-radius: 9px; color: var(--kb-faint); }
.kdoc-templates-search:focus-within { border-color: var(--kb-blue); box-shadow: 0 0 0 3px var(--kb-blue-soft); }
.kdoc-templates-search input { flex: 1; min-width: 0; border: none; background: transparent; color: var(--kb-ink); font-size: 13px; outline: none; }
.kdoc-templates-hide { border: none; background: transparent; color: var(--kb-muted); font-size: 13px; cursor: pointer; padding: 4px 8px; border-radius: 7px; }
.kdoc-templates-hide:hover { background: var(--kb-hover); color: var(--kb-ink); }
.kdoc-templates-show { align-self: flex-start; margin-top: 22px; border: none; background: transparent; color: var(--kb-faint); font-size: 12.5px; cursor: pointer; padding: 4px 8px; border-radius: 7px; }
.kdoc-templates-show:hover { background: var(--kb-hover); color: var(--kb-blue); }
.kdoc-templates-cards { display: flex; gap: 12px; overflow-x: auto; padding-bottom: 6px; scrollbar-width: thin; }
.kdoc-tpl { flex: 0 0 168px; display: flex; flex-direction: column; gap: 8px; padding: 11px; border: 1px solid var(--kb-line); border-radius: 12px; background: var(--kb-bg); color: var(--kb-ink); text-align: left; cursor: pointer; transition: transform .14s, border-color .14s, box-shadow .14s; }
.kdoc-tpl:hover { transform: translateY(-2px); border-color: var(--kb-blue-line); box-shadow: 0 8px 22px rgba(31, 35, 41, .08); }
.kdoc-tpl-title { font-size: 13.5px; font-weight: 600; }
.kdoc-tpl-art { display: flex; flex-direction: column; gap: 5px; height: 84px; padding: 10px; border-radius: 8px; }
.kdoc-tpl-icon { width: 26px; height: 26px; display: grid; place-items: center; border-radius: 8px; color: #fff; margin-bottom: 2px; }
.kdoc-tpl-art i { display: block; height: 5px; border-radius: 3px; background: rgba(31, 35, 41, .12); }
.kdoc-tpl-art i:nth-of-type(2) { width: 80%; }
.kdoc-tpl-art i:nth-of-type(3) { width: 56%; }
.kdoc-tpl.more { align-items: center; justify-content: center; gap: 10px; min-height: 148px; color: var(--kb-muted); }
.kdoc-tpl-more-icon { width: 32px; height: 32px; display: grid; place-items: center; border-radius: 50%; background: var(--kb-blue); color: #fff; }
.kdoc-tpl-more-text { font-size: 13px; }

.kdoc-subpages { margin-top: 30px; padding-top: 16px; border-top: 1px solid var(--kb-line-soft); }
.kdoc-subpages-title { font-size: 12.5px; color: var(--kb-faint); margin-bottom: 6px; }
.kdoc-subpage { display: flex; align-items: center; gap: 8px; width: 100%; padding: 8px 10px; border: none; border-radius: 8px; background: transparent; color: var(--kb-ink); font-size: 14.5px; text-align: left; cursor: pointer; }
.kdoc-subpage:hover { background: var(--kb-hover); }
.kdoc-subpage span { flex: 1; min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.kdoc-subpage-arrow { color: var(--kb-faint); }

.kdoc-end { display: flex; align-items: center; gap: 10px; margin-top: 72px; padding-top: 14px; border-top: 1px solid var(--kb-line-soft); font-size: 12px; color: var(--kb-faint); }
.kdoc-end .sp { flex: 1; }
.kdoc-like { display: inline-flex; align-items: center; gap: 5px; height: 28px; padding: 0 11px; border: 1px solid var(--kb-line); border-radius: 99px; background: var(--kb-bg); color: var(--kb-muted); font-size: 12.5px; cursor: pointer; }
.kdoc-like:hover { border-color: var(--kb-blue-line); color: var(--kb-blue); }
.kdoc-like.on { border-color: var(--kb-blue); background: var(--kb-blue-soft); color: var(--kb-blue); }
.kdoc-words { font-variant-numeric: tabular-nums; }
.kdoc-missing { padding: 90px 16px; }

.kdoc-float { position: absolute; right: 22px; bottom: 22px; z-index: 20; display: flex; flex-direction: column; gap: 8px; transition: right .18s ease; }
.kdoc-float.shifted { right: 402px; }
.kdoc-float button { width: 36px; height: 36px; display: grid; place-items: center; border: 1px solid var(--kb-line); border-radius: 50%; background: var(--kb-bg); color: var(--kb-muted); cursor: pointer; box-shadow: 0 2px 10px rgba(31, 35, 41, .08); transition: color .14s, border-color .14s, transform .12s; }
.kdoc-float button:hover { color: var(--kb-blue); border-color: var(--kb-blue-line); transform: translateY(-1px); }
.kdoc-find { position: absolute; inset: 0; pointer-events: none; z-index: 30; }
.kdoc-find > :deep(*) { pointer-events: auto; }

@media (max-width: 1100px) {
  .kdoc-canvas { padding: 44px 48px 80px; }
  .kdoc-full .kdoc-canvas { padding-left: 56px; padding-right: 56px; }
}
@media (max-width: 720px) {
  .kdoc-body :deep(.kpanel) { position: absolute; inset: 0; flex: none; width: 100%; }
  .kdoc-canvas,
  .kdoc-full .kdoc-canvas { padding: 26px 18px 84px; }
  .kdoc-title { font-size: 26px; }
  .kdoc-meta { justify-content: flex-start; }
  .kdoc-tags,
  .kdoc-info { justify-content: flex-start; }
  .kdoc-canvas :deep(.kb-gutter) { left: -22px; }
  .kdoc-float { right: 12px; bottom: 14px; flex-direction: row; }
  .kdoc-float.shifted { display: none; }
  .kdoc-templates-cards { gap: 10px; }
  .kdoc-tpl { flex-basis: 148px; }
  .kdoc-end { margin-top: 52px; }
}
.kdoc-html-page { display: flex; flex-direction: column; gap: 12px; }
.kdoc-html-badge { display: inline-flex; align-items: center; gap: 6px; align-self: flex-start; padding: 4px 10px; border-radius: 999px; background: color-mix(in srgb, #f59e0b 14%, transparent); color: #b45309; font-size: 12px; font-weight: 600; }
.kdoc-html-title { margin: 0; font-size: 32px; letter-spacing: -.02em; color: var(--kb-ink); }
.kdoc-html-desc { margin: 0; font-size: 14px; line-height: 1.65; color: var(--kb-muted); max-width: 760px; }
.kdoc-html-meta { display: flex; flex-wrap: wrap; gap: 14px; font-size: 12px; color: var(--kb-faint); }
.kdoc-html-actions { display: flex; flex-wrap: wrap; gap: 8px; margin: 4px 0 6px; }
.kdoc-html-frame { width: 100%; height: min(72vh, 760px); border: 1px solid var(--kb-line); border-radius: 14px; background: #fff; box-shadow: 0 12px 32px rgba(15, 23, 42, .08); }
</style>
