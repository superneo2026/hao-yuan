import { BlockEditorCore } from './editorCore.js'
import { TEXT_TYPES, LIST_TYPES, HEADING_TYPES, makeBlock, parseBlocks, inlineToHtml, htmlToInline, elementToInline, htmlToMarkdown } from './markdown.js'
import { domLength, offsetAt, textBefore, textAfter, caretRectOf } from './dom.js'

export class BlockEditor extends BlockEditorCore {
  constructor(root, options = {}) {
    super(root, options)
    this.dropTarget = null
    this.handlers = {
      keydown: (event) => this.onKeyDown(event),
      input: (event) => this.onInput(event),
      change: (event) => this.onInput(event),
      paste: (event) => this.onPaste(event),
      click: (event) => this.onClick(event),
      dragstart: (event) => this.onDragStart(event),
      dragover: (event) => this.onDragOver(event),
      drop: (event) => this.onDrop(event),
      dragend: () => this.clearDrag(),
      selectionchange: () => this.scheduleSelection()
    }
    for (const [type, handler] of Object.entries(this.handlers)) {
      if (type === 'selectionchange') document.addEventListener(type, handler)
      else this.root.addEventListener(type, handler)
    }
  }

  destroy() {
    this.destroyed = true
    clearTimeout(this.saveTimer)
    for (const timer of this.syncTimers.values()) clearTimeout(timer)
    for (const [type, handler] of Object.entries(this.handlers)) {
      if (type === 'selectionchange') document.removeEventListener(type, handler)
      else this.root.removeEventListener(type, handler)
    }
    this.clearHighlights()
    this.root.innerHTML = ''
    this.root.__kbEditor = null
  }

  onInput(event) {
    const blockEl = event.target.closest?.('.kb-block')
    if (!blockEl || !this.root.contains(blockEl)) return
    const entry = blockEl.__kb
    if (!entry) return
    this.readBlock(blockEl.dataset.id)
    const isText = event.target.classList?.contains('kb-text')
    this.changed(isText ? event.target : null)
    if (event.type === 'input' && isText) this.detectSlash()
  }

  onClick(event) {
    const target = event.target
    if (!this.editable) {
      this.lastPoint = { x: event.clientX, y: event.clientY }
      if (!target.closest?.('a')) this.opts.onRequestEdit()
      return
    }
    if (target === this.root) {
      this.selectBlock('')
      this.closeMenus()
      const last = this.blocks[this.blocks.length - 1]
      if (!last) return
      if (!this.focusBlock(last.id, 'end')) this.insertBlockAfter(last.id, makeBlock('p'))
      return
    }
    const blockEl = target.closest?.('.kb-block')
    if (!blockEl) return
    const id = blockEl.dataset.id
    const add = target.closest('.kb-gutter-add')
    if (add) {
      this.openInsertMenu(id, add.getBoundingClientRect())
      return
    }
    const handle = target.closest('.kb-gutter-handle')
    if (handle) {
      this.opts.onBlockMenu({ rect: handle.getBoundingClientRect(), blockId: id })
      return
    }
    if (target.closest('a')) return
    if (target.closest('.kb-text, td, th, input, textarea, select, button, .kb-inline-form')) {
      if (this.selectedBlockId && this.selectedBlockId !== id) this.selectBlock('')
      return
    }
    this.selectBlock(id)
  }

  onKeyDown(event) {
    if (!this.editable) return
    const target = event.target
    const blockEl = target.closest?.('.kb-block')
    if (!blockEl || !this.root.contains(blockEl)) return
    const entry = blockEl.__kb
    const block = entry.block
    const inText = target.classList.contains('kb-text')
    const meta = event.metaKey || event.ctrlKey
    const key = event.key

    if (this.menu && ['ArrowUp', 'ArrowDown', 'Enter', 'Tab', 'Escape'].includes(key)) {
      if (this.opts.onMenuKey(event)) {
        event.preventDefault()
        return
      }
    }
    if (key === 'Escape') {
      this.closeMenus()
      this.selectBlock('')
      return
    }
    if (meta && !event.altKey) {
      const lower = key.toLowerCase()
      if (lower === 'z') {
        event.preventDefault()
        event.stopPropagation()
        if (event.shiftKey) this.redo()
        else this.undo()
        return
      }
      if (lower === 'y') {
        event.preventDefault()
        event.stopPropagation()
        this.redo()
        return
      }
      if (lower === 's') {
        event.preventDefault()
        event.stopPropagation()
        this.opts.onSave()
        return
      }
      if (inText || target.closest('td, th')) {
        if (lower === 'b') {
          event.preventDefault()
          event.stopPropagation()
          this.exec('bold')
          return
        }
        if (lower === 'i') {
          event.preventDefault()
          event.stopPropagation()
          this.exec('italic')
          return
        }
        if (lower === 'u') {
          event.preventDefault()
          event.stopPropagation()
          this.exec('underline')
          return
        }
        if (lower === 'e') {
          event.preventDefault()
          event.stopPropagation()
          this.exec('code')
          return
        }
        if (lower === 'k') {
          event.preventDefault()
          event.stopPropagation()
          this.opts.onLink()
          return
        }
      }
    }
    if (this.selectedBlockId && (key === 'Backspace' || key === 'Delete')) {
      event.preventDefault()
      this.removeBlock(this.selectedBlockId)
      return
    }
    if (!inText) return
    if (key === 'Enter') return this.handleEnter(event, entry)
    if (key === 'Backspace') return this.handleBackspace(event, entry)
    if (key === 'Delete') return this.handleDelete(event, entry)
    if (key === 'Tab') return this.handleTab(event, entry)
    if (key === ' ') return this.handleSpace(event, entry)
    if (key.startsWith('Arrow')) return this.handleArrow(event, entry)
    return undefined
  }

  caret() {
    const sel = window.getSelection()
    if (!sel.rangeCount) return null
    const range = sel.getRangeAt(0)
    return {
      node: range.startContainer,
      offset: range.startOffset,
      endNode: range.endContainer,
      endOffset: range.endOffset,
      collapsed: range.collapsed
    }
  }

  handleEnter(event, entry) {
    const block = entry.block
    const textEl = entry.view.textEl
    if (event.shiftKey) return
    let caret = this.caret()
    if (!caret) return
    if (!caret.collapsed) {
      document.execCommand('delete')
      caret = this.caret()
      if (!caret) return
    }
    const before = textBefore(textEl, caret.node, caret.offset)
    const after = textAfter(textEl, caret.endNode, caret.endOffset)
    if (block.type === 'p' && !after.trim()) {
      const fence = /^```([\w+#.-]*)$/.exec(before)
      if (fence) {
        event.preventDefault()
        this.replaceBlock(block.id, makeBlock('code', { lang: fence[1] }))
        return
      }
      if (/^(-{3,}|\*{3,}|_{3,})$/.test(before)) {
        event.preventDefault()
        this.replaceBlock(block.id, makeBlock('divider'))
        return
      }
    }
    if (block.type === 'callout') {
      const line = before.slice(before.lastIndexOf('\n') + 1)
      if (!after.trim() && !line.trim()) {
        event.preventDefault()
        this.insertBlockAfter(block.id, makeBlock('p'))
      }
      return
    }
    event.preventDefault()
    if ((LIST_TYPES.has(block.type) || block.type === 'quote') && !before.trim() && !after.trim()) {
      this.setBlockType(block.id, 'p')
      return
    }
    this.flushSave()
    const tail = document.createRange()
    tail.selectNodeContents(textEl)
    tail.setStart(caret.endNode, caret.endOffset)
    const holder = document.createElement('div')
    holder.appendChild(tail.extractContents())
    const tailText = htmlToInline(holder.innerHTML)
    textEl.normalize()
    block.text = elementToInline(textEl)
    const nextType = HEADING_TYPES.has(block.type) || block.type === 'sync' ? 'p' : block.type
    const next = makeBlock(nextType, { text: tailText })
    if (LIST_TYPES.has(nextType)) next.indent = block.indent || 0
    this.insertBlockAfter(block.id, next)
    this.focusBlock(next.id, 'start')
  }

  handleBackspace(event, entry) {
    const block = entry.block
    const textEl = entry.view.textEl
    const caret = this.caret()
    if (!caret || !caret.collapsed) return
    if (offsetAt(textEl, caret.node, caret.offset) !== 0) return
    event.preventDefault()
    if (block.type !== 'p') {
      this.setBlockType(block.id, 'p')
      return
    }
    const index = this.indexOf(block.id)
    if (index <= 0) return
    const previous = this.blocks[index - 1]
    const previousEl = this.textElOf(previous.id)
    if (previousEl) {
      if (previous.type !== 'p') {
        this.setBlockType(block.id, previous.type, { indent: previous.indent || 0 })
        return
      }
      this.flushSave()
      const junction = domLength(previousEl)
      while (textEl.firstChild) previousEl.appendChild(textEl.firstChild)
      previousEl.normalize()
      previous.text = elementToInline(previousEl)
      this.removeBlock(block.id, { focus: false })
      this.placeOffset(previousEl, Math.min(junction, domLength(previousEl)))
      this.changed()
      return
    }
    this.selectBlock(previous.id)
  }

  handleDelete(event, entry) {
    const block = entry.block
    const textEl = entry.view.textEl
    const caret = this.caret()
    if (!caret || !caret.collapsed) return
    if (offsetAt(textEl, caret.endNode, caret.endOffset) !== domLength(textEl)) return
    event.preventDefault()
    const next = this.blocks[this.indexOf(block.id) + 1]
    if (!next) return
    const nextEl = this.textElOf(next.id)
    if (!nextEl) {
      this.selectBlock(next.id)
      return
    }
    this.flushSave()
    while (nextEl.firstChild) textEl.appendChild(nextEl.firstChild)
    textEl.normalize()
    block.text = elementToInline(textEl)
    this.removeBlock(next.id, { focus: false })
    this.changed()
  }

  handleTab(event, entry) {
    const block = entry.block
    if (!LIST_TYPES.has(block.type)) {
      event.preventDefault()
      return
    }
    event.preventDefault()
    this.indentBlock(block.id, event.shiftKey ? -1 : 1)
  }

  handleSpace(event, entry) {
    const block = entry.block
    if (block.type !== 'p') return
    const caret = this.caret()
    if (!caret || !caret.collapsed) return
    const before = textBefore(entry.view.textEl, caret.node, caret.offset)
    const match = /^(#{1,6}|[-*+]|\d+[.)]|\[\s?\]|>)$/.exec(before)
    if (!match) return
    event.preventDefault()
    const marker = match[1]
    let type = 'bullet'
    if (marker[0] === '#') type = `h${marker.length}`
    else if (/^\d/.test(marker)) type = 'ordered'
    else if (marker[0] === '[') type = 'todo'
    else if (marker === '>') type = 'quote'
    this.setBlockType(block.id, type, { text: '' })
  }

  handleArrow(event, entry) {
    const textEl = entry.view.textEl
    const caret = this.caret()
    if (!caret) return
    const length = domLength(textEl)
    const start = offsetAt(textEl, caret.node, caret.offset)
    const end = offsetAt(textEl, caret.endNode, caret.endOffset)
    const extend = event.shiftKey
    if (event.key === 'ArrowLeft' && start === 0 && caret.collapsed) {
      event.preventDefault()
      if (extend) this.extendSelection(entry.block.id, -1, 'end')
      else this.focusNeighbor(entry.block.id, -1, 'end')
      return
    }
    if (event.key === 'ArrowRight' && end === length && caret.collapsed) {
      event.preventDefault()
      if (extend) this.extendSelection(entry.block.id, 1, 'start')
      else this.focusNeighbor(entry.block.id, 1, 'start')
      return
    }
    if (event.key !== 'ArrowUp' && event.key !== 'ArrowDown') return
    if (extend && !caret.collapsed) {
      const current = this.locate(caret.endNode)
      if (current && current.blockId !== entry.block.id) {
        event.preventDefault()
        this.extendSelection(current.blockId, event.key === 'ArrowDown' ? 1 : -1, event.key === 'ArrowDown' ? 'start' : 'end')
        return
      }
    }
    if (!caret.collapsed) return
    const rect = caretRectOf(textEl)
    const box = textEl.getBoundingClientRect()
    if (event.key === 'ArrowUp' && rect.top - box.top < 8) {
      event.preventDefault()
      if (extend) this.extendSelection(entry.block.id, -1, 'end')
      else this.focusNeighbor(entry.block.id, -1, 'end')
    } else if (event.key === 'ArrowDown' && box.bottom - rect.bottom < 8) {
      event.preventDefault()
      if (extend) this.extendSelection(entry.block.id, 1, 'start')
      else this.focusNeighbor(entry.block.id, 1, 'start')
    }
  }

  extendSelection(id, direction, at) {
    const sel = window.getSelection()
    if (!sel.rangeCount) return
    const range = sel.getRangeAt(0)
    const anchor = direction > 0
      ? { node: range.startContainer, offset: range.startOffset }
      : { node: range.endContainer, offset: range.endOffset }
    if (!this.focusNeighbor(id, direction, at)) return
    const moved = sel.getRangeAt(0)
    const focus = { node: moved.startContainer, offset: moved.startOffset }
    if (!anchor.node.isConnected) return
    const fresh = document.createRange()
    try {
      if (direction > 0) {
        fresh.setStart(anchor.node, anchor.offset)
        fresh.setEnd(focus.node, focus.offset)
      } else {
        fresh.setStart(focus.node, focus.offset)
        fresh.setEnd(anchor.node, anchor.offset)
      }
    } catch {
      return
    }
    sel.removeAllRanges()
    sel.addRange(fresh)
  }

  detectSlash() {
    if (!this.editable) return
    const sel = window.getSelection()
    if (!sel.rangeCount) {
      this.closeMenus()
      return
    }
    const range = sel.getRangeAt(0)
    if (!range.collapsed) {
      this.closeMenus()
      return
    }
    const found = this.locate(range.startContainer)
    if (!found || found.kind !== 'text') {
      this.closeMenus()
      return
    }
    const block = this.blockById(found.blockId)
    if (!block || !TEXT_TYPES.has(block.type)) {
      this.closeMenus()
      return
    }
    const textEl = found.el
    const before = textBefore(textEl, range.startContainer, range.startOffset)
    const line = before.slice(before.lastIndexOf('\n') + 1)
    const match = /(?:^|\s)\/([^\s/]*)$/.exec(line)
    if (!match) {
      this.closeMenus()
      return
    }
    const total = offsetAt(textEl, range.startContainer, range.startOffset)
    this.menu = { kind: 'slash', blockId: found.blockId, start: total - match[1].length - 1, end: total, query: match[1] }
    this.opts.onSlash({ open: true, query: match[1], rect: caretRectOf(textEl), blockId: found.blockId })
  }

  pasteBlocks(markdown) {
    const blocks = parseBlocks(markdown)
    const id = this.activeBlockId()
    const block = this.blockById(id)
    const textEl = this.textElOf(id)
    if (!block || !textEl) {
      this.insertBlocksAfter(id, blocks)
      return
    }
    const sel = window.getSelection()
    const range = sel.rangeCount ? sel.getRangeAt(0) : null
    let afterText = ''
    if (range && textEl.contains(range.startContainer)) {
      const tail = document.createRange()
      tail.selectNodeContents(textEl)
      tail.setStart(range.endContainer, range.endOffset)
      const holder = document.createElement('div')
      holder.appendChild(tail.extractContents())
      afterText = htmlToInline(holder.innerHTML)
      textEl.normalize()
    }
    const beforeText = elementToInline(textEl)
    const list = []
    if (beforeText.trim()) list.push(makeBlock(block.type, { text: beforeText, indent: block.indent || 0 }))
    list.push(...blocks)
    if (afterText.trim()) list.push(makeBlock('p', { text: afterText }))
    if (!list.length) list.push(makeBlock('p'))
    const index = this.indexOf(id)
    this.flushSave()
    this.blocks.splice(index, 1)
    this.unmountBlock(id)
    list.forEach((item, offset) => {
      this.blocks.splice(index + offset, 0, item)
      this.mountBlock(item, index + offset)
    })
    this.afterRender()
    this.changed()
    this.focusBlock(list[list.length - 1].id, 'end')
  }

  onPaste(event) {
    if (!this.editable) return
    const target = event.target
    if (target.tagName === 'TEXTAREA' || target.tagName === 'INPUT') return
    const clipboard = event.clipboardData
    if (!clipboard) return
    const files = Array.from(clipboard.files || [])
    if (files.length && this.opts.onUpload) {
      event.preventDefault()
      this.uploadFiles(files, this.activeBlockId())
      return
    }
    const text = clipboard.getData('text/plain') || ''
    const html = clipboard.getData('text/html') || ''
    if (!text && !html) return
    event.preventDefault()
    if (!target.classList.contains('kb-text') && !target.closest('td, th')) return
    let markdown = text
    if (html && /<(h[1-6]|ul|ol|table|blockquote|pre|p|div)\b/i.test(html)) markdown = htmlToMarkdown(html) || text
    const blockLike = /\n/.test(markdown) || /^\s*(#{1,6}\s|[-*+]\s|\d+[.)]\s|>\s|```|:::)/m.test(markdown)
    if (blockLike) {
      this.pasteBlocks(markdown)
      return
    }
    document.execCommand('insertHTML', false, inlineToHtml(markdown))
    this.readBlock(this.activeBlockId())
    this.changed()
  }

  onDragStart(event) {
    const handle = event.target.closest?.('.kb-gutter-handle')
    if (!handle) return
    const blockEl = handle.closest('.kb-block')
    this.dragId = blockEl.dataset.id
    blockEl.classList.add('kb-dragging')
    event.dataTransfer.effectAllowed = 'move'
    event.dataTransfer.setData('text/plain', this.dragId)
  }

  onDragOver(event) {
    if (this.dragId) {
      const blockEl = event.target.closest?.('.kb-block')
      if (!blockEl || blockEl.dataset.id === this.dragId) return
      event.preventDefault()
      const rect = blockEl.getBoundingClientRect()
      const after = event.clientY > rect.top + rect.height / 2
      this.clearDropMarks()
      blockEl.classList.add(after ? 'kb-drop-after' : 'kb-drop-before')
      this.dropTarget = { id: blockEl.dataset.id, after }
      return
    }
    if (event.dataTransfer?.types && Array.from(event.dataTransfer.types).includes('Files')) event.preventDefault()
  }

  onDrop(event) {
    if (this.dragId) {
      event.preventDefault()
      const target = this.dropTarget
      const dragId = this.dragId
      this.clearDrag()
      if (!target) return
      const from = this.indexOf(dragId)
      let to = this.indexOf(target.id) + (target.after ? 1 : 0)
      if (from < to) to -= 1
      if (from >= 0 && from !== to) this.moveBlock(dragId, to)
      return
    }
    const files = Array.from(event.dataTransfer?.files || [])
    if (files.length && this.opts.onUpload) {
      event.preventDefault()
      const blockEl = event.target.closest?.('.kb-block')
      this.uploadFiles(files, blockEl ? blockEl.dataset.id : this.activeBlockId())
    }
  }

  clearDropMarks() {
    for (const node of Array.from(this.root.querySelectorAll('.kb-drop-before, .kb-drop-after'))) {
      node.classList.remove('kb-drop-before', 'kb-drop-after')
    }
  }

  clearDrag() {
    this.clearDropMarks()
    for (const node of Array.from(this.root.querySelectorAll('.kb-dragging'))) node.classList.remove('kb-dragging')
    this.dragId = ''
    this.dropTarget = null
  }
}
