<script setup>
import { computed, nextTick, onBeforeUnmount, onMounted, reactive, ref, watch } from 'vue'
import { BlockEditor } from '../knowledge/blockEditor.js'
import { TURN_INTO_ITEMS, TURN_LABELS, TEXT_COLORS, BACKGROUND_COLORS, filterInsertGroups, resolveInsertItem } from '../knowledge/blocks.js'
import { extractHeadings, parseBlocks, makeBlock } from '../knowledge/markdown.js'
import KbIcon from './KbIcon.vue'
import '../knowledge/editor.css'

const props = defineProps({
  modelValue: { type: String, default: '' },
  editable: { type: Boolean, default: true },
  comments: { type: Array, default: () => [] },
  subpages: { type: Array, default: () => [] },
  placeholder: { type: String, default: '' },
  upload: { type: Function, default: null },
  loadSync: { type: Function, default: null },
  saveSync: { type: Function, default: null },
  canEdit: { type: Boolean, default: true },
  allowComment: { type: Boolean, default: true }
})

const emit = defineEmits([
  'update:modelValue',
  'change',
  'request-edit',
  'open-doc',
  'create-subpage',
  'heading-click',
  'comment-click',
  'save',
  'ai',
  'comment',
  'template'
])

const root = ref(null)
const fileInput = ref(null)
const ready = ref(false)
let editor = null
let pendingEdit = null
let pendingUpload = { blockId: '', replace: false }

const slash = reactive({ open: false, mode: 'slash', query: '', index: 0, x: 0, y: 0, blockId: '' })
const toolbar = reactive({ open: false, x: 0, y: 0, blockType: 'p', blockId: '', text: '', bold: false, italic: false, underline: false, strike: false, color: '' })
const blockMenu = reactive({ open: false, x: 0, y: 0, blockId: '' })
const openMenu = ref('')
const linkDialog = reactive({ open: false, mode: 'block', url: '', title: '', blockId: '', selection: null })
const tableHover = reactive({ rows: 2, cols: 2 })
const isMobile = ref(false)

const menuGroups = computed(() => (slash.open ? filterInsertGroups(slash.mode === 'slash' ? slash.query : '') : []))
const menuItems = computed(() => menuGroups.value.flatMap((group) => group.items))
const turnGroups = computed(() => {
  const groups = []
  for (const item of TURN_INTO_ITEMS) {
    const title = item.group || ''
    let group = groups.find((entry) => entry.title === title)
    if (!group) {
      group = { title, items: [] }
      groups.push(group)
    }
    group.items.push(item)
  }
  return groups
})
const listItems = [
  { id: 'ordered', label: '有序列表', icon: 'ordered' },
  { id: 'bullet', label: '无序列表', icon: 'bullet' },
  { id: 'todo', label: '任务', icon: 'todo' },
  { id: 'indent', label: '增加缩进', icon: 'indent' },
  { id: 'outdent', label: '减少缩进', icon: 'arrow-left' }
]
const blockMenuItems = [
  { id: 'duplicate', label: '复制', icon: 'copy' },
  { id: 'up', label: '上移', icon: 'arrow-up' },
  { id: 'down', label: '下移', icon: 'arrow-down' },
  { id: 'delete', label: '删除', icon: 'trash', danger: true }
]

function viewport() {
  return { w: window.innerWidth || 1280, h: window.innerHeight || 800 }
}

function clampMenu(rect, width, height, gap = 6) {
  const { w, h } = viewport()
  let x = rect.left
  let y = rect.bottom + gap
  if (y + height > h - 8) y = Math.max(8, rect.top - height - gap)
  if (x + width > w - 8) x = Math.max(8, w - width - 8)
  return { x: Math.max(8, x), y: Math.max(8, y) }
}

const slashStyle = computed(() => (isMobile.value ? {} : { left: `${slash.x}px`, top: `${slash.y}px` }))
const toolbarStyle = computed(() => ({ left: `${toolbar.x}px`, top: `${toolbar.y}px` }))
const dropdownStyle = computed(() => {
  if (isMobile.value) return {}
  const { w, h } = viewport()
  const width = openMenu.value === 'color' ? 262 : 208
  const height = openMenu.value === 'color' ? 300 : openMenu.value === 'table' ? 210 : 380
  let x = toolbar.x
  let y = toolbar.y + 44
  if (y + height > h - 8) y = Math.max(8, toolbar.y - height - 8)
  if (x + width > w - 8) x = Math.max(8, w - width - 8)
  return { left: `${x}px`, top: `${y}px` }
})
const blockMenuStyle = computed(() => (isMobile.value ? {} : { left: `${blockMenu.x}px`, top: `${blockMenu.y}px` }))
const linkStyle = computed(() => (isMobile.value ? {} : { left: `${linkDialog.x}px`, top: `${linkDialog.y}px` }))

function syncMobile() {
  isMobile.value = window.innerWidth <= 720
}

function onSlash(payload) {
  if (!payload.open) {
    if (slash.mode === 'slash') slash.open = false
    return
  }
  slash.mode = 'slash'
  slash.query = payload.query || ''
  slash.blockId = payload.blockId || ''
  slash.index = 0
  const pos = clampMenu(payload.rect, 300, 430)
  slash.x = pos.x
  slash.y = pos.y
  slash.open = true
}

function onInsert(payload) {
  if (!payload.open) {
    if (slash.mode === 'insert') slash.open = false
    return
  }
  slash.mode = 'insert'
  slash.query = ''
  slash.blockId = payload.blockId || ''
  slash.index = 0
  const pos = clampMenu(payload.rect, 300, 430)
  slash.x = pos.x
  slash.y = pos.y
  slash.open = true
}

function onBlockMenu(payload) {
  const pos = clampMenu(payload.rect, 200, 320)
  blockMenu.x = pos.x
  blockMenu.y = pos.y
  blockMenu.blockId = payload.blockId
  blockMenu.open = true
}

function onMenuKey(event) {
  if (!slash.open) return false
  const items = menuItems.value
  if (event.key === 'Escape') {
    slash.open = false
    editor.closeMenus()
    return true
  }
  if (!items.length) return false
  if (event.key === 'ArrowDown') {
    slash.index = (slash.index + 1) % items.length
    return true
  }
  if (event.key === 'ArrowUp') {
    slash.index = (slash.index - 1 + items.length) % items.length
    return true
  }
  if (event.key === 'Enter' || event.key === 'Tab') {
    applyItem(items[Math.min(slash.index, items.length - 1)])
    return true
  }
  return false
}

function applyItem(item) {
  if (!editor || !item) return
  slash.open = false
  if (item.action === 'link') {
    openLinkDialog('block', slash.blockId)
    return
  }
  editor.applyInsert(resolveInsertItem(item))
}

function onSelection(info) {
  if (!info) {
    toolbar.open = false
    openMenu.value = ''
    return
  }
  toolbar.blockType = info.blockType
  toolbar.blockId = info.blockId
  toolbar.text = info.text
  toolbar.bold = !!info.marks?.bold
  toolbar.italic = !!info.marks?.italic
  toolbar.underline = !!info.marks?.underline
  toolbar.strike = !!info.marks?.strike
  toolbar.color = info.marks?.color || ''
  const { w } = viewport()
  const width = Math.min(600, w - 16)
  const x = Math.max(8, Math.min(w - width - 8, info.rect.left + info.rect.width / 2 - width / 2))
  const above = info.rect.top - 50
  const y = above < 62 ? Math.min((window.innerHeight || 800) - 52, info.rect.bottom + 10) : above
  toolbar.x = x
  toolbar.y = Math.max(8, y)
  toolbar.open = true
}

function ensureEdit(task) {
  if (!editor || !props.canEdit || typeof task !== 'function') return
  if (props.editable) {
    task()
    return
  }
  pendingEdit = { selection: editor.captureSelection(), task }
  emit('request-edit')
}

function toggleMenu(name) {
  openMenu.value = openMenu.value === name ? '' : name
}

function exec(command, value) {
  if (!editor) return
  toolbar.open = false
  openMenu.value = ''
  ensureEdit(() => editor.exec(command, value))
}

function turnInto(type) {
  if (!editor) return
  toolbar.open = false
  openMenu.value = ''
  ensureEdit(() => editor.turnInto(type))
}

function applyListAction(id) {
  if (!editor) return
  const blockId = toolbar.blockId
  toolbar.open = false
  openMenu.value = ''
  if (id === 'indent') ensureEdit(() => editor.indentBlock(blockId, 1))
  else if (id === 'outdent') ensureEdit(() => editor.indentBlock(blockId, -1))
  else ensureEdit(() => editor.turnInto(id))
}

function applyColor(color, background = false) {
  if (!editor) return
  if (!background) toolbar.color = color
  const value = background && !color ? 'rgba(0,0,0,0)' : color
  openMenu.value = ''
  toolbar.open = false
  ensureEdit(() => editor.exec(background ? 'hiliteColor' : 'foreColor', value))
}

function insertTable(rows, cols) {
  if (!editor) return
  const blockId = toolbar.blockId || editor.activeBlockId()
  const table = makeBlock('table', { rows: Array.from({ length: rows }, () => Array(cols).fill('')) })
  toolbar.open = false
  openMenu.value = ''
  ensureEdit(() => editor.insertBlockAfter(blockId, table))
}

function openLinkDialog(mode, blockId = '') {
  const sel = window.getSelection()
  const rect = sel.rangeCount ? sel.getRangeAt(0).getBoundingClientRect() : null
  linkDialog.mode = mode
  linkDialog.url = ''
  linkDialog.title = ''
  linkDialog.blockId = blockId || toolbar.blockId
  linkDialog.selection = editor?.captureSelection ? editor.captureSelection() : null
  if (mode === 'inline' && rect) {
    const pos = clampMenu(rect, 320, 150)
    linkDialog.x = pos.x
    linkDialog.y = pos.y
  } else {
    const { w, h } = viewport()
    linkDialog.x = Math.max(8, Math.min(w - 336, toolbar.x || w / 2 - 160))
    linkDialog.y = Math.max(8, Math.min(h - 200, (toolbar.y || h / 2) + 8))
  }
  slash.open = false
  openMenu.value = ''
  toolbar.open = false
  linkDialog.open = true
}

function confirmLink() {
  if (!editor) return
  const url = linkDialog.url.trim()
  if (!url) {
    linkDialog.open = false
    return
  }
  if (linkDialog.mode === 'inline') {
    const selection = linkDialog.selection
    linkDialog.open = false
    ensureEdit(() => {
      editor.restoreSelection(selection)
      editor.exec('link', url)
    })
    return
  }
  linkDialog.open = false
  ensureEdit(() => editor.applyInsert({ type: 'link', attrs: { title: linkDialog.title.trim() || url, url } }, { kind: 'insert', blockId: linkDialog.blockId }))
}

function askAi() {
  if (!editor) return
  const info = editor.getSelection()
  toolbar.open = false
  openMenu.value = ''
  emit('ai', { text: info ? info.text : '', blockId: toolbar.blockId, source: 'toolbar' })
}

function addComment() {
  if (!editor) return
  const info = editor.getSelection()
  if (!info) return
  toolbar.open = false
  openMenu.value = ''
  emit('comment', { text: info.text, blockId: info.blockId })
}

function runBlockAction(id) {
  if (!editor) return
  const blockId = blockMenu.blockId
  blockMenu.open = false
  if (id === 'duplicate') editor.duplicateBlock(blockId)
  else if (id === 'delete') editor.removeBlock(blockId)
  else if (id === 'up') editor.moveBlock(blockId, Math.max(0, editor.indexOf(blockId) - 1))
  else if (id === 'down') editor.moveBlock(blockId, editor.indexOf(blockId) + 1)
  else if (id.startsWith('turn:')) editor.setBlockType(blockId, id.slice(5))
}

function onInsertAction(action, context) {
  if (action === 'upload-image' || action === 'upload-file') {
    pendingUpload = { blockId: context.blockId, replace: !!context.replace }
    if (fileInput.value) {
      fileInput.value.accept = action === 'upload-image' ? 'image/*' : ''
      fileInput.value.value = ''
      fileInput.value.click()
    }
    return
  }
  if (action === 'template') {
    emit('template', { blockId: context.blockId })
    return
  }
  emit('insert-action', action, context)
}

async function onFileChange(event) {
  const files = Array.from(event.target.files || [])
  event.target.value = ''
  if (!editor || !files.length) return
  if (pendingUpload.replace && props.upload) {
    try {
      const asset = await props.upload(files[0])
      const block = editor.blockById(pendingUpload.blockId)
      if (block && block.type === 'image') {
        block.src = asset.url
        editor.els.get(block.id)?.__kb.view.sync()
        editor.changed()
      }
    } catch {
      /* upload errors surface through the uploader */
    }
    return
  }
  editor.uploadFiles(files, pendingUpload.blockId)
}

function onFocusOut(event) {
  if (!editor) return
  const next = event.relatedTarget
  if (next && root.value.contains(next)) return
  setTimeout(() => editor?.applyComments(props.comments), 0)
}

function onGlobalKey(event) {
  if (event.key === 'Escape') {
    openMenu.value = ''
    toolbar.open = false
    blockMenu.open = false
    linkDialog.open = false
    if (slash.open) {
      slash.open = false
      editor?.closeMenus()
    }
    return
  }
  if (!editor || !props.editable || !(event.metaKey || event.ctrlKey) || event.altKey) return
  const target = event.target
  if (root.value.contains(target)) return
  if (target instanceof Element && target.closest('input, textarea, select, [contenteditable="true"], [contenteditable="plaintext-only"]')) return
  const key = event.key.toLowerCase()
  if (key === 'z') {
    event.preventDefault()
    if (event.shiftKey) editor.redo()
    else editor.undo()
  } else if (key === 'y') {
    event.preventDefault()
    editor.redo()
  } else if (key === 's') {
    event.preventDefault()
    emit('save')
  }
}

function onDocumentPointerDown(event) {
  const target = event.target
  if (target.closest?.('.kb-menu, .kb-toolbar, .kb-popover')) return
  if (slash.open) {
    slash.open = false
    editor?.closeMenus()
  }
  if (blockMenu.open) blockMenu.open = false
}

function applyTemplate(markdown, blockId = '') {
  if (!editor) return
  const blocks = parseBlocks(markdown)
  const first = editor.blocks[0]
  const empty = editor.blocks.length === 1 && first && first.type === 'p' && !(first.text || '').trim()
  if (empty) {
    editor.setBlocks(blocks)
    return
  }
  editor.insertBlocksAfter(blockId || editor.activeBlockId(), blocks)
}

function focus() {
  const id = editor?.activeBlockId()
  if (id) editor.focusBlock(id, 'end')
}

defineExpose({
  get editor() {
    return editor
  },
  focus,
  applyTemplate,
  insertItem: (item) => editor?.applyInsert(resolveInsertItem(item)),
  undo: () => editor?.undo(),
  redo: () => editor?.redo(),
  setMarkdown: (markdown) => editor?.setMarkdown(markdown),
  getMarkdown: () => editor?.getMarkdown() || '',
  getSelection: () => editor?.getSelection() || null,
  replaceSelection: (text) => editor?.replaceSelection(text),
  insertBelow: (text) => editor?.insertBelow(text),
  findMatches: (query, options) => editor?.findMatches(query, options) || [],
  highlightMatches: (matches, index) => editor?.highlightMatches(matches, index),
  clearHighlights: () => editor?.clearHighlights(),
  revealMatch: (match) => editor?.revealMatch(match),
  replaceMatch: (match, text) => editor?.replaceMatch(match, text),
  scrollToBlock: (id) => editor?.els.get(id)?.scrollIntoView({ behavior: 'smooth', block: 'start' })
})

onMounted(() => {
  syncMobile()
  window.addEventListener('resize', syncMobile)
  window.addEventListener('keydown', onGlobalKey)
  document.addEventListener('pointerdown', onDocumentPointerDown, true)
  root.value.addEventListener('focusout', onFocusOut)
  editor = new BlockEditor(root.value, {
    editable: props.editable,
    placeholder: props.placeholder || undefined,
    onUpload: props.upload,
    loadSync: props.loadSync,
    saveSync: props.saveSync,
    getSubpages: () => props.subpages || [],
    getHeadings: () => extractHeadings(editor.blocks),
    onChange: (markdown, blocks) => {
      emit('update:modelValue', markdown)
      emit('change', { markdown, blocks })
    },
    onSelection,
    onSlash,
    onInsert,
    onBlockMenu,
    onMenuKey,
    onRequestEdit: () => emit('request-edit'),
    onLink: () => openLinkDialog('inline'),
    onSave: () => emit('save'),
    onOpenDoc: (id) => emit('open-doc', id),
    onCreateSubpage: (blockId) => emit('create-subpage', blockId),
    onHeadingClick: (id) => emit('heading-click', id),
    onCommentClick: (id) => emit('comment-click', id),
    onInsertAction
  })
  editor.setMarkdown(props.modelValue, { resetHistory: true })
  editor.applyComments(props.comments)
  ready.value = true
})

onBeforeUnmount(() => {
  window.removeEventListener('resize', syncMobile)
  window.removeEventListener('keydown', onGlobalKey)
  document.removeEventListener('pointerdown', onDocumentPointerDown, true)
  root.value?.removeEventListener('focusout', onFocusOut)
  editor?.destroy()
  editor = null
})

watch(
  () => props.modelValue,
  (value) => {
    if (!editor || value === editor.getMarkdown()) return
    editor.setMarkdown(value)
  }
)

watch(
  () => props.editable,
  async (value) => {
    if (!editor) return
    editor.setEditable(value)
    toolbar.open = false
    slash.open = false
    if (!value) {
      pendingEdit = null
      return
    }
    if (!pendingEdit) return
    const job = pendingEdit
    pendingEdit = null
    await nextTick()
    editor.restoreSelection(job.selection)
    job.task()
  }
)

watch(
  () => props.canEdit,
  (value) => {
    if (!value) toolbar.open = false
  }
)

watch(
  () => props.comments,
  (value) => {
    if (!editor) return
    nextTick(() => editor.applyComments(value))
  },
  { deep: true }
)

watch(
  () => props.subpages,
  () => {
    editor?.refreshDynamic()
  },
  { deep: true }
)
</script>

<template>
  <div class="kb-editor-shell">
    <div ref="root" class="kb-editor-root"></div>

    <Teleport to="body">
      <div v-if="slash.open" class="kb-menu kb-insert-menu" :class="{ 'kb-sheet': isMobile }" :style="slashStyle" @mousedown.prevent>
        <div v-if="slash.mode === 'slash'" class="kb-menu-search">
          <KbIcon name="search" :size="14" />
          <span>{{ slash.query || '输入关键词搜索' }}</span>
        </div>
        <template v-if="menuGroups.length">
          <div v-for="group in menuGroups" :key="group.title" class="kb-menu-group">
            <div class="kb-menu-title">{{ group.title }}</div>
            <button
              v-for="item in group.items"
              :key="item.id"
              type="button"
              class="kb-menu-item"
              :class="{ active: item.flatIndex === slash.index }"
              @mouseenter="slash.index = item.flatIndex"
              @click="applyItem(item)"
            >
              <span class="kb-menu-icon"><KbIcon :name="item.icon" :size="18" /></span>
              <span class="kb-menu-label">{{ item.label }}</span>
            </button>
          </div>
        </template>
        <div v-else class="kb-menu-empty">没有匹配的内容</div>
      </div>

      <div v-if="toolbar.open" class="kb-toolbar" :style="toolbarStyle" @mousedown.prevent>
        <button type="button" class="kb-tb-ai" @click="askAi">
          <span class="kb-ai-dot"><KbIcon name="ai" :size="13" /></span>
          <span>问问 豪源</span>
        </button>
        <template v-if="canEdit">
          <span class="kb-tb-sep"></span>
          <button type="button" class="kb-tb-btn kb-tb-drop" :class="{ active: openMenu === 'heading' }" @click="toggleMenu('heading')">
            <span>{{ TURN_LABELS[toolbar.blockType] || '正文' }}</span>
            <KbIcon name="chevron-down" :size="12" />
          </button>
          <button type="button" class="kb-tb-btn kb-tb-drop" :class="{ active: openMenu === 'list' }" @click="toggleMenu('list')">
            <KbIcon name="bullet" :size="16" />
            <KbIcon name="chevron-down" :size="12" />
          </button>
          <span class="kb-tb-sep"></span>
          <button type="button" class="kb-tb-btn" :class="{ active: toolbar.bold }" title="加粗 Ctrl+B" @click="exec('bold')"><KbIcon name="bold" :size="16" /></button>
          <button type="button" class="kb-tb-btn" :class="{ active: toolbar.strike }" title="删除线" @click="exec('strikeThrough')"><KbIcon name="strike" :size="16" /></button>
          <button type="button" class="kb-tb-btn" :class="{ active: toolbar.italic }" title="斜体 Ctrl+I" @click="exec('italic')"><KbIcon name="italic" :size="16" /></button>
          <button type="button" class="kb-tb-btn" :class="{ active: toolbar.underline }" title="下划线 Ctrl+U" @click="exec('underline')"><KbIcon name="underline" :size="16" /></button>
          <span class="kb-tb-sep"></span>
          <button type="button" class="kb-tb-btn" title="链接 Ctrl+K" @click="openLinkDialog('inline')"><KbIcon name="link" :size="16" /></button>
          <button type="button" class="kb-tb-btn" title="行内代码 Ctrl+E" @click="exec('code')"><KbIcon name="code" :size="16" /></button>
          <button
            type="button"
            class="kb-tb-btn kb-tb-drop kb-tb-color"
            :class="{ active: openMenu === 'color' }"
            title="文字颜色与背景色"
            @click="toggleMenu('color')"
          >
            <span class="kb-tb-a" :style="{ color: toolbar.color || 'var(--kb-ink)' }">A<i :style="{ background: toolbar.color || 'var(--kb-ink)' }"></i></span>
            <KbIcon name="chevron-down" :size="12" />
          </button>
          <span class="kb-tb-sep"></span>
          <button type="button" class="kb-tb-btn" :class="{ active: openMenu === 'table' }" title="插入表格" @click="toggleMenu('table')"><KbIcon name="table" :size="16" /></button>
          <button type="button" class="kb-tb-btn" title="增加缩进" @click="applyListAction('indent')"><KbIcon name="indent" :size="16" /></button>
        </template>
        <span v-if="canEdit || allowComment" class="kb-tb-sep"></span>
        <button v-if="allowComment" type="button" class="kb-tb-btn" title="添加评论" @click="addComment"><KbIcon name="comment" :size="16" /></button>
      </div>

      <div v-if="toolbar.open && openMenu === 'heading'" class="kb-menu kb-turn-menu" :class="{ 'kb-sheet': isMobile }" :style="dropdownStyle" @mousedown.prevent>
        <div v-for="group in turnGroups" :key="group.title || 'main'" class="kb-menu-group">
          <div v-if="group.title" class="kb-menu-title">{{ group.title }}</div>
          <button
            v-for="item in group.items"
            :key="item.id"
            type="button"
            class="kb-menu-item"
            :class="{ active: toolbar.blockType === item.id }"
            @click="turnInto(item.id)"
          >
            <span class="kb-menu-icon"><KbIcon :name="item.icon" :size="18" /></span>
            <span class="kb-menu-label">{{ item.label }}</span>
            <KbIcon v-if="toolbar.blockType === item.id" name="check" :size="14" class="kb-menu-check" />
          </button>
        </div>
      </div>

      <div v-if="toolbar.open && openMenu === 'list'" class="kb-menu kb-turn-menu kb-turn-small" :class="{ 'kb-sheet': isMobile }" :style="dropdownStyle" @mousedown.prevent>
        <button v-for="item in listItems" :key="item.id" type="button" class="kb-menu-item" @click="applyListAction(item.id)">
          <span class="kb-menu-icon"><KbIcon :name="item.icon" :size="18" /></span>
          <span class="kb-menu-label">{{ item.label }}</span>
        </button>
      </div>

      <div v-if="toolbar.open && openMenu === 'color'" class="kb-menu kb-color-menu" :class="{ 'kb-sheet': isMobile }" :style="dropdownStyle" @mousedown.prevent>
        <div class="kb-menu-title">字体颜色</div>
        <div class="kb-color-row">
          <button
            v-for="item in TEXT_COLORS"
            :key="item.value"
            type="button"
            class="kb-color-a"
            :class="{ active: (toolbar.color || '').toLowerCase() === item.value }"
            :title="item.label"
            :style="{ color: item.value }"
            @click="applyColor(item.value)"
          >
            <span>A</span>
            <i :style="{ background: item.value }"></i>
          </button>
        </div>
        <div class="kb-menu-title">背景颜色</div>
        <div class="kb-color-grid">
          <button
            v-for="item in BACKGROUND_COLORS"
            :key="item.value || 'none'"
            type="button"
            class="kb-color-bg"
            :class="{ none: !item.value }"
            :title="item.label"
            :style="item.value ? { background: item.value } : null"
            @click="applyColor(item.value, true)"
          ></button>
        </div>
        <div class="kb-color-foot">
          <button type="button" class="kb-color-reset" @click="exec('removeFormat')">恢复默认</button>
        </div>
      </div>

      <div v-if="toolbar.open && openMenu === 'table'" class="kb-menu kb-table-picker" :class="{ 'kb-sheet': isMobile }" :style="dropdownStyle" @mousedown.prevent>
        <div class="kb-menu-title">插入 {{ tableHover.rows }} × {{ tableHover.cols }} 表格</div>
        <div class="kb-grid-picker">
          <button
            v-for="cell in 36"
            :key="cell"
            type="button"
            class="kb-grid-cell"
            :class="{ on: Math.floor((cell - 1) / 6) < tableHover.rows && ((cell - 1) % 6) < tableHover.cols }"
            @mouseenter="tableHover.rows = Math.floor((cell - 1) / 6) + 1; tableHover.cols = ((cell - 1) % 6) + 1"
            @click="insertTable(tableHover.rows, tableHover.cols)"
          ></button>
        </div>
      </div>

      <div v-if="blockMenu.open" class="kb-menu kb-block-menu" :class="{ 'kb-sheet': isMobile }" :style="blockMenuStyle" @mousedown.prevent>
        <div class="kb-menu-title">转换为</div>
        <div class="kb-turn-grid">
          <button
            v-for="item in TURN_INTO_ITEMS.slice(0, 10)"
            :key="item.id"
            type="button"
            class="kb-turn-chip"
            @click="runBlockAction(`turn:${item.id}`)"
          >
            <KbIcon :name="item.icon" :size="16" />
            <span>{{ item.label }}</span>
          </button>
        </div>
        <div class="kb-menu-sep"></div>
        <button
          v-for="item in blockMenuItems"
          :key="item.id"
          type="button"
          class="kb-menu-item"
          :class="{ danger: item.danger }"
          @click="runBlockAction(item.id)"
        >
          <span class="kb-menu-icon"><KbIcon :name="item.icon" :size="18" /></span>
          <span class="kb-menu-label">{{ item.label }}</span>
        </button>
      </div>

      <div v-if="linkDialog.open" class="kb-popover kb-link-dialog" :class="{ 'kb-sheet': isMobile }" :style="linkStyle">
        <div class="kb-popover-title">{{ linkDialog.mode === 'inline' ? '添加链接' : '插入链接卡片' }}</div>
        <input v-if="linkDialog.mode === 'block'" v-model="linkDialog.title" class="kb-input" placeholder="标题（可选）" @keydown.enter.prevent="confirmLink" />
        <input v-model="linkDialog.url" class="kb-input" placeholder="https://" @keydown.enter.prevent="confirmLink" />
        <div class="kb-popover-actions">
          <button type="button" class="kb-btn" @click="linkDialog.open = false">取消</button>
          <button type="button" class="kb-btn primary" @click="confirmLink">确定</button>
        </div>
      </div>
    </Teleport>

    <input ref="fileInput" type="file" hidden multiple @change="onFileChange" />
  </div>
</template>
