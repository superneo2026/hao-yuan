import {
  TEXT_TYPES,
  LIST_TYPES,
  makeBlock,
  newId,
  newSyncId,
  cloneBlocks,
  parseBlocks,
  serializeBlocks,
  inlineToHtml,
  elementToInline
} from './markdown.js'
import { el, domLength, domText, positionAt, offsetAt, caretRectOf, autoGrow, ICON_PLUS, ICON_GRIP } from './dom.js'
import { createView } from './views.js'

export { newSyncId }

export class BlockEditorCore {
  constructor(root, options = {}) {
    this.root = root
    this.opts = {
      editable: true,
      placeholder: '输入“/”快速插入内容，或点击左侧 ＋ 新建内容',
      onChange: () => {},
      onSelection: () => {},
      onSlash: () => {},
      onInsert: () => {},
      onBlockMenu: () => {},
      onMenuKey: () => false,
      onRequestEdit: () => {},
      onLink: () => {},
      onSave: () => {},
      onOpenDoc: () => {},
      onCreateSubpage: () => {},
      onHeadingClick: () => {},
      onCommentClick: () => {},
      onInsertAction: () => {},
      onUpload: null,
      loadSync: null,
      saveSync: null,
      getSubpages: () => [],
      getHeadings: () => [],
      ...options
    }
    this.blocks = []
    this.els = new Map()
    this.present = { blocks: [], caret: null }
    this.past = []
    this.future = []
    this.menu = null
    this.selectedBlockId = ''
    this.dragId = ''
    this.saveTimer = null
    this.selectionFrame = 0
    this.syncTimers = new Map()
    this.destroyed = false
    this.root.classList.add('kb-editor')
    this.root.classList.toggle('kb-readonly', !this.editable)
    this.root.__kbEditor = this
  }

  get editable() {
    return !!this.opts.editable
  }

  setEditable(value) {
    this.opts.editable = !!value
    this.root.classList.toggle('kb-readonly', !value)
    const caret = this.getCaret()
    this.render(this.blocks, caret)
    if (!value || !this.lastPoint || !document.caretRangeFromPoint) return
    const range = document.caretRangeFromPoint(this.lastPoint.x, this.lastPoint.y)
    const textEl = range?.startContainer?.parentElement?.closest?.('.kb-text')
    if (!range || !textEl || !this.root.contains(textEl)) return
    const sel = window.getSelection()
    sel.removeAllRanges()
    sel.addRange(range)
    textEl.focus({ preventScroll: true })
  }

  getMarkdown() {
    return serializeBlocks(this.blocks)
  }

  getBlocks() {
    return this.blocks
  }

  setMarkdown(markdown, { resetHistory = false } = {}) {
    this.setBlocks(parseBlocks(markdown), { resetHistory })
  }

  setBlocks(blocks, { resetHistory = false, caret = null } = {}) {
    this.blocks = cloneBlocks(blocks && blocks.length ? blocks : [makeBlock('p')])
    this.render(this.blocks, caret)
    if (resetHistory) {
      this.past = []
      this.future = []
      this.present = this.snapshot()
    } else {
      this.save()
    }
    this.emitChange()
  }

  render(blocks, caret = null) {
    for (const node of this.els.values()) {
      try {
        node?.__kb?.view?.destroy?.()
      } catch {
        /* ignore cleanup failures */
      }
    }
    this.root.innerHTML = ''
    this.els.clear()
    this.selectedBlockId = ''
    for (const block of blocks) {
      const node = this.buildBlockEl(block)
      this.els.set(block.id, node)
      this.root.appendChild(node)
    }
    this.afterRender()
    if (caret && caret.blockId && this.els.has(caret.blockId)) this.placeCaret(caret)
  }

  afterRender() {
    this.updateNumbers()
    this.updateEmpty()
    this.root.querySelectorAll('textarea.kb-auto').forEach(autoGrow)
    this.refreshDynamic()
  }

  buildBlockEl(block) {
    const wrap = el('div', `kb-block kb-block-${block.type}`)
    wrap.dataset.id = block.id
    wrap.dataset.type = block.type
    if (block.indent) wrap.style.setProperty('--kb-indent', String(block.indent))
    const gutter = el('div', 'kb-gutter')
    const add = el('button', 'kb-gutter-btn kb-gutter-add', { type: 'button', title: '添加内容', html: ICON_PLUS })
    const handle = el('button', 'kb-gutter-btn kb-gutter-handle', {
      type: 'button',
      title: '拖动排序，点击打开菜单',
      html: ICON_GRIP,
      draggable: 'true'
    })
    gutter.append(add, handle)
    const body = el('div', 'kb-body')
    const view = createView(block, this)
    body.append(view.body)
    wrap.append(gutter, body)
    wrap.__kb = { block, view }
    if (!this.editable) wrap.classList.add('kb-readonly')
    return wrap
  }

  blockById(id) {
    return this.blocks.find((block) => block.id === id) || null
  }

  indexOf(id) {
    return this.blocks.findIndex((block) => block.id === id)
  }

  textElOf(id) {
    return this.els.get(id)?.__kb?.view?.textEl || null
  }

  readBlock(id) {
    const node = this.els.get(id)
    if (!node) return
    const view = node.__kb.view
    view.read()
    if (view.onRead) view.onRead()
  }

  locate(node) {
    let current = node
    while (current && current !== this.root) {
      if (current.nodeType === 1 && current.classList && current.classList.contains('kb-block')) {
        const blockEl = current
        const textEl = blockEl.__kb?.view?.textEl || null
        if (textEl && textEl.contains(node)) return { blockId: blockEl.dataset.id, el: textEl, kind: 'text' }
        const element = node.nodeType === 1 ? node : node.parentElement
        const cell = element?.closest?.('td, th')
        if (cell && blockEl.contains(cell)) return { blockId: blockEl.dataset.id, el: cell, kind: 'cell' }
        return { blockId: blockEl.dataset.id, el: textEl || blockEl, kind: 'other' }
      }
      current = current.parentNode
    }
    return null
  }

  activeEditable() {
    const sel = window.getSelection()
    if (sel.rangeCount && this.root.contains(sel.anchorNode)) {
      const found = this.locate(sel.getRangeAt(0).startContainer)
      if (found && (found.kind === 'text' || found.kind === 'cell')) return found
    }
    return null
  }

  getCaret() {
    const sel = window.getSelection()
    if (!sel.rangeCount) return null
    const range = sel.getRangeAt(0)
    const start = this.locate(range.startContainer)
    if (!start || start.kind === 'other') return null
    const end = this.locate(range.endContainer)
    return {
      blockId: start.blockId,
      start: offsetAt(start.el, range.startContainer, range.startOffset),
      end: end && end.blockId === start.blockId && end.el === start.el ? offsetAt(end.el, range.endContainer, range.endOffset) : offsetAt(start.el, range.startContainer, range.startOffset)
    }
  }

  placeOffset(root, start, end = start) {
    const a = positionAt(root, start)
    const b = positionAt(root, end)
    const range = document.createRange()
    range.setStart(a.node, a.offset)
    range.setEnd(b.node, b.offset)
    const sel = window.getSelection()
    sel.removeAllRanges()
    sel.addRange(range)
    if (root.focus) root.focus({ preventScroll: true })
  }

  placeCaret(caret) {
    const textEl = this.textElOf(caret.blockId)
    if (!textEl) return false
    this.placeOffset(textEl, caret.start, caret.end)
    return true
  }

  focusBlock(id, at = 'end') {
    const textEl = this.textElOf(id)
    if (!textEl) {
      const node = this.els.get(id)
      if (node) node.scrollIntoView({ block: 'nearest' })
      return false
    }
    this.placeOffset(textEl, at === 'start' ? 0 : domLength(textEl))
    return true
  }

  focusNeighbor(id, direction, at) {
    let index = this.indexOf(id) + direction
    const source = this.textElOf(id)
    const sourceRect = source ? caretRectOf(source) : null
    while (index >= 0 && index < this.blocks.length) {
      const candidate = this.blocks[index]
      const textEl = this.textElOf(candidate.id)
      if (textEl) {
        const rect = textEl.getBoundingClientRect()
        let placed = false
        if (sourceRect && document.caretRangeFromPoint) {
          const y = direction < 0 ? rect.bottom - 4 : rect.top + 4
          const range = document.caretRangeFromPoint(sourceRect.left, y)
          if (range && textEl.contains(range.startContainer)) {
            const sel = window.getSelection()
            sel.removeAllRanges()
            sel.addRange(range)
            textEl.focus({ preventScroll: true })
            placed = true
          }
        }
        if (!placed) this.placeOffset(textEl, at === 'start' ? 0 : domLength(textEl))
        return true
      }
      index += direction
    }
    if (direction < 0) {
      const first = this.blocks[0]
      if (first && first.id !== id && !this.textElOf(first.id)) this.selectBlock(first.id)
    }
    return false
  }

  snapshot() {
    return { blocks: cloneBlocks(this.blocks), caret: this.getCaret() }
  }

  save() {
    const now = this.snapshot()
    if (JSON.stringify(now.blocks) === JSON.stringify(this.present.blocks)) {
      this.present.caret = now.caret
      return
    }
    this.past.push(this.present)
    if (this.past.length > 160) this.past.shift()
    this.present = now
    this.future = []
  }

  flushSave() {
    clearTimeout(this.saveTimer)
    this.saveTimer = null
    this.save()
  }

  scheduleSave() {
    clearTimeout(this.saveTimer)
    this.saveTimer = setTimeout(() => {
      this.saveTimer = null
      this.save()
    }, 700)
  }

  canUndo() {
    return this.past.length > 0
  }

  canRedo() {
    return this.future.length > 0
  }

  undo() {
    this.flushSave()
    if (!this.past.length) return false
    this.future.push(this.snapshot())
    this.present = this.past.pop()
    this.restore(this.present)
    return true
  }

  redo() {
    this.flushSave()
    if (!this.future.length) return false
    this.past.push(this.snapshot())
    this.present = this.future.pop()
    this.restore(this.present)
    return true
  }

  restore(state) {
    this.blocks = cloneBlocks(state.blocks)
    const caret = state.caret && this.blocks.some((block) => block.id === state.caret.blockId) ? state.caret : null
    this.render(this.blocks, caret)
    if (!caret) {
      const textEl = this.root.querySelector('.kb-text')
      if (textEl) textEl.focus({ preventScroll: true })
    }
    this.emitChange()
  }

  emitChange() {
    this.opts.onChange(serializeBlocks(this.blocks), this.blocks)
  }

  changed(textEl = null) {
    if (textEl) {
      textEl.classList.toggle('kb-is-empty', !textEl.textContent && !textEl.querySelector('img'))
      this.updateDocEmpty()
    } else {
      this.updateNumbers()
      this.updateEmpty()
    }
    this.scheduleSave()
    this.emitChange()
  }

  updateDocEmpty() {
    const first = this.blocks[0]
    this.root.classList.toggle('kb-doc-empty', !!first && first.type === 'p' && !(first.text || '').trim() && this.blocks.length === 1)
  }

  updateNumbers() {
    let counter = 0
    let indent = -1
    for (const block of this.blocks) {
      const node = this.els.get(block.id)
      if (!node) continue
      if (block.type === 'ordered') {
        const current = block.indent || 0
        counter = current === indent ? counter + 1 : 1
        indent = current
        const mark = node.querySelector('.kb-mark')
        if (mark) mark.textContent = `${counter}.`
      } else {
        counter = 0
        indent = -1
      }
    }
  }

  updateEmpty() {
    for (const block of this.blocks) {
      const textEl = this.els.get(block.id)?.__kb?.view?.textEl
      if (!textEl) continue
      textEl.classList.toggle('kb-is-empty', !textEl.textContent && !textEl.querySelector('img'))
    }
    this.updateDocEmpty()
  }

  refreshDynamic() {
    for (const block of this.blocks) {
      const node = this.els.get(block.id)
      if (node?.__kb?.view?.dynamic) node.__kb.view.sync()
    }
  }

  selectBlock(id) {
    if (this.selectedBlockId && this.els.has(this.selectedBlockId)) this.els.get(this.selectedBlockId).classList.remove('kb-selected')
    this.selectedBlockId = id || ''
    if (!id) return
    const node = this.els.get(id)
    if (!node) return
    node.classList.add('kb-selected')
    const sel = window.getSelection()
    if (sel.rangeCount && this.root.contains(sel.anchorNode)) sel.removeAllRanges()
  }

  mountBlock(block, index) {
    const node = this.buildBlockEl(block)
    this.els.set(block.id, node)
    const reference = this.root.children[index] || null
    this.root.insertBefore(node, reference)
    return node
  }

  unmountBlock(id) {
    const node = this.els.get(id)
    try {
      node?.__kb?.view?.destroy?.()
    } catch {
      /* ignore cleanup failures */
    }
    if (node) node.remove()
    this.els.delete(id)
    if (this.selectedBlockId === id) this.selectedBlockId = ''
  }

  insertBlockAt(index, block, { focus = true } = {}) {
    this.flushSave()
    const position = Math.max(0, Math.min(index, this.blocks.length))
    this.blocks.splice(position, 0, block)
    this.mountBlock(block, position)
    this.afterRender()
    this.changed()
    if (!focus) return block
    if (!this.focusBlock(block.id, 'start')) {
      const next = this.blocks[position + 1]
      if (next) this.focusBlock(next.id, 'start')
    }
    return block
  }

  insertBlockAfter(id, block, options) {
    const index = this.indexOf(id)
    return this.insertBlockAt(index < 0 ? this.blocks.length : index + 1, block, options)
  }

  insertBlocksAfter(id, blocks) {
    if (!blocks.length) return
    this.flushSave()
    let index = this.indexOf(id)
    index = index < 0 ? this.blocks.length : index + 1
    blocks.forEach((block, offset) => {
      this.blocks.splice(index + offset, 0, block)
      this.mountBlock(block, index + offset)
    })
    this.afterRender()
    this.changed()
    const last = blocks[blocks.length - 1]
    if (!this.focusBlock(last.id, 'end')) {
      const next = this.blocks[this.indexOf(last.id) + 1]
      if (next) this.focusBlock(next.id, 'start')
    }
  }

  removeBlock(id, { focus = true } = {}) {
    const index = this.indexOf(id)
    if (index < 0) return
    this.flushSave()
    this.blocks.splice(index, 1)
    this.unmountBlock(id)
    if (!this.blocks.length) {
      const blank = makeBlock('p')
      this.blocks.push(blank)
      this.mountBlock(blank, 0)
    }
    this.afterRender()
    this.changed()
    if (!focus) return
    const target = this.blocks[Math.max(0, index - 1)]
    if (target) this.focusBlock(target.id, 'end')
  }

  replaceBlock(id, block, { focus = true, at = 'start' } = {}) {
    const index = this.indexOf(id)
    if (index < 0) return null
    this.flushSave()
    this.blocks[index] = block
    this.unmountBlock(id)
    this.mountBlock(block, index)
    this.afterRender()
    this.changed()
    if (!focus) return block
    if (!this.focusBlock(block.id, at)) {
      const next = this.blocks[index + 1]
      if (next) this.focusBlock(next.id, 'start')
      else this.insertBlockAfter(block.id, makeBlock('p'))
    }
    return block
  }

  setBlockType(id, type, attrs = {}) {
    const block = this.blockById(id)
    if (!block) return null
    const text = block.text ?? ''
    const next = makeBlock(type, { ...attrs })
    if (TEXT_TYPES.has(type)) next.text = attrs.text ?? text
    if (LIST_TYPES.has(type) && attrs.indent === undefined) next.indent = block.indent || 0
    const caret = this.getCaret()
    const keep = caret && caret.blockId === id ? caret.start : null
    this.replaceBlock(id, next, { focus: false })
    if (TEXT_TYPES.has(type)) {
      const textEl = this.textElOf(next.id)
      if (textEl) this.placeOffset(textEl, keep === null ? domLength(textEl) : Math.min(keep, domLength(textEl)))
    } else {
      const following = this.blocks[this.indexOf(next.id) + 1]
      if (following) this.focusBlock(following.id, 'start')
      else this.insertBlockAfter(next.id, makeBlock('p'))
    }
    return next
  }

  moveBlock(id, toIndex) {
    const from = this.indexOf(id)
    if (from < 0) return
    this.flushSave()
    const [block] = this.blocks.splice(from, 1)
    const target = Math.max(0, Math.min(toIndex, this.blocks.length))
    this.blocks.splice(target, 0, block)
    const node = this.els.get(id)
    const reference = this.root.children[target] || null
    if (node) this.root.insertBefore(node, reference)
    this.afterRender()
    this.changed()
    if (!this.focusBlock(id, 'end')) this.selectBlock(id)
  }

  duplicateBlock(id) {
    const block = this.blockById(id)
    if (!block) return
    const copy = cloneBlocks([block])[0]
    copy.id = newId()
    this.insertBlockAfter(id, copy, { focus: false })
  }

  indentBlock(id, delta) {
    const block = this.blockById(id)
    if (!block || !LIST_TYPES.has(block.type)) return
    const next = Math.max(0, Math.min(3, (block.indent || 0) + delta))
    if (next === (block.indent || 0)) return
    block.indent = next
    const node = this.els.get(id)
    if (node) node.style.setProperty('--kb-indent', String(next))
    this.updateNumbers()
    this.changed()
  }

  toggleTodo(id) {
    const block = this.blockById(id)
    if (!block || block.type !== 'todo') return
    block.checked = !block.checked
    const node = this.els.get(id)
    if (node) {
      const box = node.querySelector('.kb-check')
      if (box) box.checked = block.checked
      node.querySelector('.kb-list')?.classList.toggle('kb-done', block.checked)
    }
    this.changed()
  }

  tableAction(block, action) {
    const rows = block.rows || []
    if (!rows.length) return
    const width = rows[0].length
    const view = this.els.get(block.id)?.__kb.view
    const active = view?.activeCell ? view.activeCell() : null
    if (action === 'row') rows.push(Array(width).fill(''))
    else if (action === 'col') rows.forEach((row) => row.push(''))
    else if (action === 'del-row') {
      if (rows.length <= 1) return
      rows.splice(active ? active.r : rows.length - 1, 1)
    } else if (action === 'del-col') {
      if (width <= 1) return
      const index = active ? active.c : width - 1
      rows.forEach((row) => row.splice(index, 1))
    }
    view?.sync()
    this.changed()
  }

  selectedBlockIds() {
    const sel = window.getSelection()
    if (!sel.rangeCount || !this.root.contains(sel.anchorNode)) return this.selectedBlockId ? [this.selectedBlockId] : []
    const range = sel.getRangeAt(0)
    const start = this.locate(range.startContainer)
    const end = this.locate(range.endContainer)
    if (!start || !end) return this.selectedBlockId ? [this.selectedBlockId] : []
    const from = this.indexOf(start.blockId)
    const to = this.indexOf(end.blockId)
    if (from < 0 || to < 0) return []
    return this.blocks.slice(Math.min(from, to), Math.max(from, to) + 1).map((block) => block.id)
  }

  activeBlockId() {
    const sel = window.getSelection()
    if (sel.rangeCount && this.root.contains(sel.anchorNode)) {
      const found = this.locate(sel.getRangeAt(0).startContainer)
      if (found) return found.blockId
    }
    const active = document.activeElement
    if (active && this.root.contains(active)) {
      const blockEl = active.closest?.('.kb-block')
      if (blockEl) return blockEl.dataset.id
    }
    return this.selectedBlockId || (this.blocks[0] ? this.blocks[0].id : '')
  }

  getSelection() {
    const sel = window.getSelection()
    if (!sel.rangeCount) return null
    const range = sel.getRangeAt(0)
    if (!this.root.contains(range.startContainer)) return null
    const located = this.locateRangeEnds(range)
    if (!located) return null
    const { start, end, startOk, same } = located
    const text = range.toString()
    if (!text.trim()) return null
    const block = this.blockById(start.blockId)
    return {
      text,
      rect: range.getBoundingClientRect(),
      blockId: start.blockId,
      blockType: block ? block.type : 'p',
      multi: !!end && end.blockId !== start.blockId,
      start: startOk ? offsetAt(start.el, range.startContainer, range.startOffset) : 0,
      end: same ? offsetAt(end.el, range.endContainer, range.endOffset) : domLength(start.el),
      marks: this.selectionMarks()
    }
  }

  locateRangeEnds(range) {
    let start = this.locate(range.startContainer)
    let end = this.locate(range.endContainer)
    const startOk = !!start && start.kind !== 'other'
    const endOk = !!end && end.kind !== 'other'
    if (!startOk && !endOk) return null
    if (!startOk) start = end
    if (!endOk) end = null
    return { start, end, startOk, same: !!end && end.blockId === start.blockId && end.el === start.el }
  }

  selectionMarks() {
    const marks = { bold: false, italic: false, underline: false, strike: false, color: '' }
    try {
      marks.bold = document.queryCommandState('bold')
      marks.italic = document.queryCommandState('italic')
      marks.underline = document.queryCommandState('underline')
      marks.strike = document.queryCommandState('strikeThrough')
    } catch {
      /* query is best-effort */
    }
    try {
      const value = String(document.queryCommandValue('foreColor') || '')
      const match = /^rgba?\(\s*(\d+)[,\s]+(\d+)[,\s]+(\d+)(?:[,\s/]+([0-9.]+))?/i.exec(value)
      if (match && (match[4] === undefined || Number(match[4]) > 0)) {
        marks.color = `#${[match[1], match[2], match[3]].map((part) => Number(part).toString(16).padStart(2, '0')).join('')}`
      }
    } catch {
      /* query is best-effort */
    }
    return marks
  }

  captureSelection() {
    const sel = window.getSelection()
    if (!sel.rangeCount) return null
    const range = sel.getRangeAt(0)
    if (!this.root.contains(range.startContainer)) return null
    const located = this.locateRangeEnds(range)
    if (!located) return null
    const { start, end, startOk, same } = located
    return {
      blockIds: this.selectedBlockIds(),
      blockId: start.blockId,
      kind: start.kind,
      start: startOk ? offsetAt(start.el, range.startContainer, range.startOffset) : 0,
      end: same ? offsetAt(end.el, range.endContainer, range.endOffset) : domLength(start.el)
    }
  }

  restoreSelection(selection) {
    if (!selection) return false
    const textEl = this.textElOf(selection.blockId)
    const ids = (selection.blockIds || []).filter((id) => this.textElOf(id))
    if (ids.length > 1) {
      const firstText = this.textElOf(ids[0])
      const lastText = this.textElOf(ids[ids.length - 1])
      const a = positionAt(firstText, selection.start)
      const b = positionAt(lastText, domLength(lastText))
      const range = document.createRange()
      range.setStart(a.node, a.offset)
      range.setEnd(b.node, b.offset)
      const sel = window.getSelection()
      sel.removeAllRanges()
      sel.addRange(range)
      lastText.focus({ preventScroll: true })
      return true
    }
    if (!textEl) return false
    const cell = selection.kind === 'cell' ? textEl.closest('.kb-block')?.querySelector('td, th') : null
    if (cell) {
      this.placeOffset(cell, selection.start, selection.end)
      return true
    }
    this.placeOffset(textEl, selection.start, selection.end)
    return true
  }

  scheduleSelection() {
    if (this.destroyed) return
    cancelAnimationFrame(this.selectionFrame)
    this.selectionFrame = requestAnimationFrame(() => {
      if (this.destroyed) return
      this.opts.onSelection(this.getSelection())
    })
  }

  exec(command, value = null) {
    if (!this.editable) return
    let found = this.activeEditable()
    if (!found) {
      const id = this.activeBlockId()
      const textEl = this.textElOf(id)
      if (!textEl) return
      this.placeOffset(textEl, domLength(textEl))
      found = { blockId: id, el: textEl, kind: 'text' }
    }
    const sel = window.getSelection()
    if (!sel.rangeCount) return
    const range = sel.getRangeAt(0)
    found.el.focus({ preventScroll: true })
    try {
      if (command === 'code' || command === 'link') {
        if (range.collapsed) return
        const node = document.createElement(command === 'code' ? 'code' : 'a')
        if (command === 'link') {
          node.setAttribute('href', value || 'https://')
          node.setAttribute('target', '_blank')
          node.setAttribute('rel', 'noopener')
        }
        node.appendChild(range.extractContents())
        range.insertNode(node)
        const next = document.createRange()
        next.selectNodeContents(node)
        sel.removeAllRanges()
        sel.addRange(next)
      } else {
        document.execCommand('styleWithCSS', false, command === 'foreColor' || command === 'hiliteColor')
        document.execCommand(command, false, value)
      }
    } catch {
      return
    }
    this.readBlock(found.blockId)
    this.changed()
  }

  turnInto(type) {
    const ids = this.selectedBlockIds()
    if (!ids.length) return
    this.flushSave()
    const caret = this.getCaret()
    for (const id of ids) {
      const block = this.blockById(id)
      if (!block) continue
      if (!TEXT_TYPES.has(block.type)) {
        if (TEXT_TYPES.has(type)) continue
        const fresh = makeBlock(type)
        const index = this.indexOf(id)
        this.blocks[index] = fresh
        this.unmountBlock(id)
        this.mountBlock(fresh, index)
        continue
      }
      const next = makeBlock(type, { text: block.text })
      if (LIST_TYPES.has(type)) next.indent = block.indent || 0
      const index = this.indexOf(id)
      this.blocks[index] = next
      this.unmountBlock(id)
      this.mountBlock(next, index)
    }
    this.afterRender()
    this.changed()
    if (caret && this.textElOf(caret.blockId)) this.placeCaret(caret)
    else {
      const first = this.blockById(ids[0])
      if (first) this.focusBlock(first.id, 'end')
    }
  }

  replaceRange(textEl, start, end, text) {
    const a = positionAt(textEl, start)
    const b = positionAt(textEl, end)
    const range = document.createRange()
    range.setStart(a.node, a.offset)
    range.setEnd(b.node, b.offset)
    range.deleteContents()
    if (text) {
      const node = document.createTextNode(text)
      range.insertNode(node)
      const sel = window.getSelection()
      const next = document.createRange()
      next.setStartAfter(node)
      next.collapse(true)
      sel.removeAllRanges()
      sel.addRange(next)
    }
    textEl.normalize()
  }

  replaceSelection(text) {
    const sel = window.getSelection()
    if (!sel.rangeCount || !this.root.contains(sel.anchorNode)) return false
    const range = sel.getRangeAt(0)
    const start = this.locate(range.startContainer)
    const end = this.locate(range.endContainer)
    if (!start || !end) return false
    this.flushSave()
    const blockLike = /^\s*(#{1,6}\s|[-*+]\s|\d+[.)]\s|>\s|```|:::)/m.test(text)
    if (start.blockId === end.blockId && !text.includes('\n') && !blockLike) {
      range.deleteContents()
      const holder = document.createElement('div')
      holder.innerHTML = inlineToHtml(text)
      const fragment = document.createDocumentFragment()
      while (holder.firstChild) fragment.appendChild(holder.firstChild)
      const last = fragment.lastChild
      range.insertNode(fragment)
      if (last) {
        const next = document.createRange()
        next.setStartAfter(last)
        next.collapse(true)
        sel.removeAllRanges()
        sel.addRange(next)
      }
      this.readBlock(start.blockId)
      this.changed()
      return true
    }
    const ids = this.selectedBlockIds()
    if (!ids.length) return false
    const blocks = parseBlocks(text)
    const firstIndex = this.indexOf(ids[0])
    for (const id of ids) {
      const index = this.indexOf(id)
      if (index >= 0) this.blocks.splice(index, 1)
      this.unmountBlock(id)
    }
    blocks.forEach((block, offset) => {
      this.blocks.splice(firstIndex + offset, 0, block)
      this.mountBlock(block, firstIndex + offset)
    })
    this.afterRender()
    this.changed()
    this.focusBlock(blocks[blocks.length - 1].id, 'end')
    return true
  }

  insertBelow(text) {
    this.insertBlocksAfter(this.activeBlockId(), parseBlocks(text))
  }

  applyInsert(item, anchor = null) {
    const menu = this.menu || anchor
    this.menu = null
    const blockId = menu ? menu.blockId : this.activeBlockId()
    const block = this.blockById(blockId)
    if (menu && menu.kind === 'slash') {
      const textEl = this.textElOf(blockId)
      if (textEl) {
        this.replaceRange(textEl, menu.start, menu.end, '')
        this.readBlock(blockId)
      }
    }
    this.opts.onSlash({ open: false })
    this.opts.onInsert({ open: false })
    if (!item) {
      this.changed()
      return null
    }
    if (item.action) {
      this.changed()
      this.opts.onInsertAction(item.action, { blockId })
      return null
    }
    const attrs = item.attrs ? { ...item.attrs } : {}
    if (item.type === 'sync' && !attrs.syncId) attrs.syncId = newSyncId()
    if (block && block.type === 'p' && !(block.text || '').trim()) {
      return this.replaceBlock(blockId, makeBlock(item.type, attrs), { at: 'start' })
    }
    const next = makeBlock(item.type, attrs)
    this.insertBlockAfter(blockId, next)
    if (!this.focusBlock(next.id, 'start')) {
      const following = this.blocks[this.indexOf(next.id) + 1]
      if (following) this.focusBlock(following.id, 'start')
    }
    return next
  }

  openInsertMenu(blockId, rect) {
    this.menu = { kind: 'insert', blockId }
    this.opts.onInsert({ open: true, rect, blockId })
  }

  closeMenus() {
    if (!this.menu) return
    this.menu = null
    this.opts.onSlash({ open: false })
    this.opts.onInsert({ open: false })
  }

  async uploadFiles(files, afterId) {
    if (!this.opts.onUpload) return
    let anchor = afterId || this.activeBlockId()
    for (const file of files) {
      const placeholder = makeBlock('p', { text: `正在上传 ${file.name}…` })
      this.insertBlockAfter(anchor, placeholder, { focus: false })
      try {
        const asset = await this.opts.onUpload(file)
        const block = file.type.startsWith('image/')
          ? makeBlock('image', { src: asset.url, alt: asset.name || file.name })
          : makeBlock('file', { name: asset.name || file.name, url: asset.url, size: asset.size || file.size, mime: asset.mime || file.type })
        this.replaceBlock(placeholder.id, block, { focus: false })
        anchor = block.id
      } catch (error) {
        this.replaceBlock(placeholder.id, makeBlock('p', { text: `上传失败：${error?.message || '未知错误'}` }), { focus: false })
      }
    }
    const last = this.blockById(anchor)
    if (last && !this.textElOf(last.id)) {
      const next = this.blocks[this.indexOf(anchor) + 1]
      if (next) this.focusBlock(next.id, 'start')
      else this.insertBlockAfter(anchor, makeBlock('p'))
    }
  }

  applyComments(comments) {
    const active = document.activeElement
    const activeText = active && active.closest ? active.closest('.kb-text') : null
    for (const node of Array.from(this.root.querySelectorAll('.kb-comment-mark'))) {
      if (activeText && activeText.contains(node)) continue
      const parent = node.parentNode
      while (node.firstChild) parent.insertBefore(node.firstChild, node)
      parent.removeChild(node)
      parent.normalize()
    }
    for (const comment of comments || []) {
      if (comment.resolved || !comment.quote) continue
      const textEl = Array.from(this.root.querySelectorAll('.kb-text')).find((node) => domText(node).includes(comment.quote))
      if (!textEl || textEl === activeText) continue
      const index = domText(textEl).indexOf(comment.quote)
      const a = positionAt(textEl, index)
      const b = positionAt(textEl, index + comment.quote.length)
      const range = document.createRange()
      range.setStart(a.node, a.offset)
      range.setEnd(b.node, b.offset)
      const mark = document.createElement('span')
      mark.className = 'kb-comment-mark'
      mark.dataset.commentId = comment.id
      try {
        range.surroundContents(mark)
      } catch {
        continue
      }
      mark.addEventListener('click', () => this.opts.onCommentClick(comment.id))
    }
  }

  findMatches(query, { caseSensitive = false } = {}) {
    const out = []
    if (!query) return out
    const needle = caseSensitive ? query : query.toLowerCase()
    for (const block of this.blocks) {
      const textEl = this.textElOf(block.id)
      if (!textEl) continue
      const raw = domText(textEl)
      const text = caseSensitive ? raw : raw.toLowerCase()
      let index = text.indexOf(needle)
      while (index >= 0) {
        out.push({ blockId: block.id, start: index, end: index + query.length })
        index = text.indexOf(needle, index + Math.max(1, needle.length))
      }
    }
    return out
  }

  rangeOf(match) {
    const textEl = this.textElOf(match.blockId)
    if (!textEl) return null
    const a = positionAt(textEl, match.start)
    const b = positionAt(textEl, match.end)
    const range = document.createRange()
    range.setStart(a.node, a.offset)
    range.setEnd(b.node, b.offset)
    return range
  }

  highlightMatches(matches, activeIndex = -1) {
    if (typeof Highlight === 'undefined' || !window.CSS?.highlights) return false
    const all = matches.map((match) => this.rangeOf(match)).filter(Boolean)
    CSS.highlights.set('kb-find', new Highlight(...all))
    const active = matches[activeIndex] ? this.rangeOf(matches[activeIndex]) : null
    if (active) CSS.highlights.set('kb-find-active', new Highlight(active))
    else CSS.highlights.delete('kb-find-active')
    return true
  }

  clearHighlights() {
    if (!window.CSS?.highlights) return
    CSS.highlights.delete('kb-find')
    CSS.highlights.delete('kb-find-active')
  }

  revealMatch(match) {
    const range = this.rangeOf(match)
    if (!range) return
    const rect = range.getBoundingClientRect()
    const scroller = this.root.closest('.kws-scroll') || this.root.parentElement
    if (scroller && rect.top < scroller.getBoundingClientRect().top + 40) {
      scroller.scrollTop -= scroller.getBoundingClientRect().top + 80 - rect.top
    } else if (scroller && rect.bottom > scroller.getBoundingClientRect().bottom - 40) {
      scroller.scrollTop += rect.bottom - scroller.getBoundingClientRect().bottom + 80
    }
  }

  replaceMatch(match, text) {
    const textEl = this.textElOf(match.blockId)
    if (!textEl) return
    this.replaceRange(textEl, match.start, match.end, text)
    this.readBlock(match.blockId)
    this.changed()
  }
}
