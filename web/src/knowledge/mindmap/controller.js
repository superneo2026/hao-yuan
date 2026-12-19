import { el } from '../dom.js'
import {
  MINDMAP_COLORS,
  MINDMAP_DIRECTIONS,
  MINDMAP_DEFAULT_COLOR,
  cloneMindmap,
  createMindNode,
  defaultMindmap,
  findMindNode,
  mindmapNodeCount,
  normalizeMindmap,
  serializeMindmap,
  walkMindmap
} from './schema.js'
import { edgePathBetween, layoutMindmap } from './layout.js'
import { mindmapToStaticSvg } from './static.js'
import './mindmap.css'

const MAX_NODES = 600

function isDarkMode() {
  return document.documentElement.dataset.theme === 'dark'
}

function svgIcon(name) {
  const icons = {
    child: '<svg viewBox="0 0 20 20" width="14" height="14" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round"><rect x="2.5" y="7.5" width="6" height="5" rx="1.2"/><path d="M8.5 10h3M11.5 10V4.5h5M11.5 10v5.5h5"/></svg>',
    sibling: '<svg viewBox="0 0 20 20" width="14" height="14" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round"><rect x="2.5" y="7.5" width="6" height="5" rx="1.2"/><path d="M8.5 10h4M12.5 5.5v9"/></svg>',
    collapse: '<svg viewBox="0 0 20 20" width="14" height="14" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round"><path d="M5 8l5 4 5-4"/></svg>',
    trash: '<svg viewBox="0 0 20 20" width="14" height="14" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"><path d="M4 6h12M8 6V4h4v2M6 6l.7 10h6.6L14 6M8.5 9v4.5M11.5 9v4.5"/></svg>',
    undo: '<svg viewBox="0 0 20 20" width="14" height="14" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round"><path d="M7 5 3.5 8.5 7 12"/><path d="M4 8.5h7.2a4.3 4.3 0 0 1 0 8.6H8.5"/></svg>',
    redo: '<svg viewBox="0 0 20 20" width="14" height="14" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round"><path d="m13 5 3.5 3.5L13 12"/><path d="M16 8.5H8.8a4.3 4.3 0 0 0 0 8.6h2.7"/></svg>',
    fit: '<svg viewBox="0 0 20 20" width="14" height="14" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"><path d="M3 7V3h4M13 3h4v4M17 13v4h-4M7 17H3v-4"/></svg>',
    full: '<svg viewBox="0 0 20 20" width="14" height="14" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"><path d="M3 7V3h4M13 3h4v4M17 13v4h-4M7 17H3v-4"/><path d="m8 8-3-3M12 8l3-3M12 12l3 3M8 12l-3 3"/></svg>',
    download: '<svg viewBox="0 0 20 20" width="14" height="14" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round"><path d="M10 3v9m0 0 3.2-3.2M10 12 6.8 8.8M4 15.5h12"/></svg>',
    plus: '<svg viewBox="0 0 20 20" width="14" height="14" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round"><path d="M10 4v12M4 10h12"/></svg>',
    minus: '<svg viewBox="0 0 20 20" width="14" height="14" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round"><path d="M4 10h12"/></svg>',
    history: '<svg viewBox="0 0 20 20" width="14" height="14" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"><path d="M3.2 10a6.8 6.8 0 1 0 2.2-5L3 7.5"/><path d="M3 3v4.5h4.5"/><path d="M10 6.3V10l2.6 1.6"/></svg>',
    close: '<svg viewBox="0 0 20 20" width="14" height="14" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round"><path d="M5 5l10 10M15 5L5 15"/></svg>'
  }
  return icons[name] || ''
}

function button(content, className = 'mm-btn', attrs = {}) {
  const node = document.createElement('button')
  node.type = 'button'
  node.className = className
  for (const [key, value] of Object.entries(attrs)) {
    if (value === undefined || value === null) continue
    if (key === 'html') node.innerHTML = value
    else if (key === 'text') node.textContent = value
    else if (key === 'disabled') node.disabled = !!value
    else node.setAttribute(key, value)
  }
  if (content) node.innerHTML = content
  return node
}

function clamp(value, min, max) {
  return Math.max(min, Math.min(max, value))
}

export class MindMapController {
  constructor({ container, mindmap, editable = true, onChange = null, onRequestEdit = null, historyKey = '' }) {
    this.container = container
    this.editable = !!editable
    this.onChange = onChange
    this.onRequestEdit = onRequestEdit
    this.historyKey = historyKey || ''
    this.mindmap = normalizeMindmap(mindmap) || defaultMindmap()
    this.lastSerialized = serializeMindmap(this.mindmap)
    this.history = []
    this.future = []
    this.historyModal = null
    this.historyList = null
    this.historyOpen = false
    this.selectedId = this.mindmap.root.id
    this.editingId = ''
    this.view = { x: 0, y: 0, scale: 1 }
    this.root = null
    this.toolbar = null
    this.inspector = null
    this.inspectorInput = null
    this.inspectorNote = null
    this.directionSelect = null
    this.swatches = null
    this.stage = null
    this.world = null
    this.edgeLayer = null
    this.nodeLayer = null
    this.status = null
    this.zoomLabel = null
    this.exitFullscreenBtn = null
    this.resetPosBtn = null
    this.fullscreenKeyHandler = null
    this.buttons = {}
    this.pan = null
    this.nodeDrag = null
    this.editingInput = null
    this.textTimer = null
    this.noteTimer = null
    this.resizeFrame = 0
    this.resizeObserver = null
    this.themeObserver = null
    this.fullscreen = false
    this.destroyed = false
    this.fitTimer = null
  }

  mount() {
    if (this.destroyed || this.root) return
    this.buildDom()
    this.loadPersistedHistory()
    this.bindStageEvents()
    this.observeResize()
    this.render()
    this.updateToolbar()
    clearTimeout(this.fitTimer)
    setTimeout(() => {
      if (this.destroyed) return
      this.fitView()
      this.updateToolbar()
    }, 70)
  }

  buildDom() {
    this.root = el('div', `mm-block ${this.editable ? 'is-edit' : 'is-read'}`)
    this.root.setAttribute('data-mindmap-block', '1')
    this.root.tabIndex = this.editable ? 0 : -1
    if (this.editable) {
      this.toolbar = el('div', 'mm-toolbar')
      const tools = el('div', 'mm-tools')
      const addTool = (key, icon, label, title) => {
        const btn = button(`${svgIcon(icon)}<span>${label}</span>`, 'mm-btn mm-tool-btn', { title, 'data-tool': key })
        tools.appendChild(btn)
        this.buttons[key] = btn
        return btn
      }
      addTool('child', 'child', '子主题', '添加子主题 (Tab)').addEventListener('click', () => this.addChild())
      addTool('sibling', 'sibling', '同级主题', '添加同级主题 (Enter)').addEventListener('click', () => this.addSibling())
      addTool('collapse', 'collapse', '折叠', '折叠 / 展开选中分支').addEventListener('click', () => this.toggleCollapse())
      this.buttons.delete = addTool('delete', 'trash', '删除', '删除选中主题 (Delete)')
      this.buttons.delete.classList.add('mm-danger-btn')
      this.buttons.delete.addEventListener('click', () => this.deleteSelected())

      const actions = el('div', 'mm-actions')
      const addAction = (key, icon, title, text = '', labeled = false) => {
        const cls = labeled ? 'mm-btn mm-text-btn' : 'mm-btn mm-icon-btn'
        const btn = button(`${icon ? svgIcon(icon) : ''}${text ? `<span>${text}</span>` : ''}`, cls, { title, 'data-tool': key })
        actions.appendChild(btn)
        this.buttons[key] = btn
        return btn
      }
      addAction('undo', 'undo', '撤销 (Ctrl+Z)', '撤销', true).addEventListener('click', () => this.undo())
      addAction('redo', 'redo', '重做 (Ctrl+Shift+Z)', '重做', true).addEventListener('click', () => this.redo())
      addAction('history', 'history', '历史回滚', '历史', true).addEventListener('click', () => this.openHistory())
      addAction('fit', 'fit', '适应画布').addEventListener('click', () => this.fitView())
      addAction('fullscreen', 'full', '全屏编辑').addEventListener('click', () => this.toggleFullscreen())
      addAction('svg', 'download', '导出 SVG', 'SVG').addEventListener('click', () => this.exportImage('svg'))
      addAction('png', 'download', '导出 PNG', 'PNG').addEventListener('click', () => this.exportImage('png'))
      this.toolbar.append(tools, actions)

      this.inspector = el('div', 'mm-inspector')
      const label = el('span', 'mm-inspector-label', { text: '主题' })
      this.inspectorInput = el('input', 'mm-inspector-input', { type: 'text', placeholder: '输入主题文字' })
      this.inspectorNote = el('input', 'mm-inspector-note', { type: 'text', placeholder: '备注（可选）' })
      this.directionSelect = el('select', 'mm-inspector-select', { title: '导图布局' })
      for (const direction of MINDMAP_DIRECTIONS) {
        const option = el('option', '', { value: direction.id, text: direction.label })
        this.directionSelect.appendChild(option)
      }
      this.swatches = el('div', 'mm-swatches')
      for (const preset of MINDMAP_COLORS) {
        const swatch = button('', 'mm-swatch', {
          title: preset.name,
          'aria-label': preset.name,
          'data-color': preset.value
        })
        if (preset.value) swatch.style.background = preset.value
        else swatch.classList.add('mm-swatch-default')
        this.swatches.appendChild(swatch)
      }
      this.inspector.append(label, this.inspectorInput, this.inspectorNote, this.directionSelect, this.swatches)

      this.inspectorInput.addEventListener('keydown', (event) => {
        event.stopPropagation()
        if (event.key === 'Enter') {
          event.preventDefault()
          this.flushInspectorText()
          this.inspectorInput.blur()
        } else if (event.key === 'Escape') {
          event.preventDefault()
          this.updateInspector()
          this.inspectorInput.blur()
        }
      })
      this.inspectorInput.addEventListener('input', () => {
        if (!this.selectedId) return
        clearTimeout(this.textTimer)
        this.textTimer = setTimeout(() => this.flushInspectorText(), 180)
      })
      this.inspectorInput.addEventListener('blur', () => this.flushInspectorText())
      this.inspectorNote.addEventListener('keydown', (event) => {
        event.stopPropagation()
        if (event.key === 'Enter') {
          event.preventDefault()
          this.flushInspectorNote()
          this.inspectorNote.blur()
        }
      })
      this.inspectorNote.addEventListener('input', () => {
        if (!this.selectedId) return
        clearTimeout(this.noteTimer)
        this.noteTimer = setTimeout(() => this.flushInspectorNote(), 220)
      })
      this.inspectorNote.addEventListener('blur', () => this.flushInspectorNote())
      this.directionSelect.addEventListener('change', () => this.setDirection(this.directionSelect.value))
      this.swatches.addEventListener('click', (event) => {
        const swatch = event.target.closest('[data-color]')
        if (!swatch) return
        this.setSelectedColor(swatch.dataset.color || '')
      })
      this.root.append(this.toolbar, this.inspector)
    }

    this.stage = el('div', 'mm-stage')
    this.world = el('div', 'mm-world')
    const edgeSvg = document.createElementNS('http://www.w3.org/2000/svg', 'svg')
    edgeSvg.setAttribute('class', 'mm-edges')
    edgeSvg.setAttribute('aria-hidden', 'true')
    this.edgeLayer = edgeSvg
    this.nodeLayer = el('div', 'mm-nodes')
    this.world.append(edgeSvg, this.nodeLayer)
    this.stage.appendChild(this.world)

    this.status = el('div', 'mm-status')
    this.stage.appendChild(this.status)

    this.resetPosBtn = button('恢复默认位置', 'mm-reset-positions', {
      title: '清除手动拖动位置，恢复自动布局',
      'aria-label': '恢复默认位置'
    })
    this.resetPosBtn.hidden = true
    this.resetPosBtn.addEventListener('click', (event) => {
      event.preventDefault()
      event.stopPropagation()
      this.resetPositions()
    })
    this.stage.appendChild(this.resetPosBtn)

    const zoomBar = el('div', 'mm-zoom')
    const zoomOut = button(svgIcon('minus'), 'mm-zoom-btn', { title: '缩小' })
    this.zoomLabel = button('100%', 'mm-zoom-label', { title: '重置缩放' })
    const zoomIn = button(svgIcon('plus'), 'mm-zoom-btn', { title: '放大' })
    const fitBtn = button(svgIcon('fit'), 'mm-zoom-btn', { title: '适应画布' })
    const fullBtn = button(svgIcon('full'), 'mm-zoom-btn', { title: '全屏' })
    zoomOut.addEventListener('click', () => this.zoomBy(0.9))
    zoomIn.addEventListener('click', () => this.zoomBy(1.1))
    this.zoomLabel.addEventListener('click', () => this.resetZoom())
    fitBtn.addEventListener('click', () => this.fitView())
    fullBtn.addEventListener('click', () => this.toggleFullscreen())
    zoomBar.append(zoomOut, this.zoomLabel, zoomIn, fitBtn, fullBtn)
    this.stage.appendChild(zoomBar)
    this.root.appendChild(this.stage)
    this.exitFullscreenBtn = button(`${svgIcon('close')}<span>退出最大化</span>`, 'mm-exit-fullscreen', {
      title: '退出最大化 (Esc)',
      'aria-label': '退出最大化'
    })
    this.exitFullscreenBtn.addEventListener('click', (event) => {
      event.preventDefault()
      event.stopPropagation()
      if (this.fullscreen) this.toggleFullscreen(false)
    })
    this.root.appendChild(this.exitFullscreenBtn)
    this.container.appendChild(this.root)

    this.root.addEventListener('keydown', (event) => this.onRootKeyDown(event))
    this.root.addEventListener('click', (event) => event.stopPropagation())
    this.root.addEventListener('dblclick', (event) => {
      if (event.target.closest('.mm-toolbar, .mm-inspector, .mm-zoom, .mm-exit-fullscreen, .mm-history-modal, input, textarea, select, button')) return
      const nodeTarget = event.target.closest('.mm-node')
      if (!this.editable) {
        if (nodeTarget) {
          event.preventDefault()
          event.stopPropagation()
          this.onRequestEdit?.()
          return
        }
        if (!this.fullscreen) {
          event.preventDefault()
          event.stopPropagation()
          this.toggleFullscreen()
        }
        return
      }
      if (nodeTarget) return
      if (!this.fullscreen) {
        event.preventDefault()
        event.stopPropagation()
        this.toggleFullscreen()
      }
    })
    this.nodeLayer.addEventListener('click', (event) => this.onNodeClick(event))
    this.nodeLayer.addEventListener('dblclick', (event) => this.onNodeDblClick(event))
    this.nodeLayer.addEventListener('pointerdown', (event) => this.onNodePointerDown(event))
  }

  bindStageEvents() {
    this.stage.addEventListener('pointerdown', (event) => {
      if (event.button !== 0) return
      if (event.target.closest('.mm-node, button, input, select, .mm-collapse-badge')) return
      this.root.focus({ preventScroll: true })
      this.pan = {
        pointerId: event.pointerId,
        startX: event.clientX,
        startY: event.clientY,
        originX: this.view.x,
        originY: this.view.y
      }
      try {
        this.stage.setPointerCapture(event.pointerId)
      } catch {
        /* capture is best effort */
      }
      this.stage.classList.add('is-panning')
      event.preventDefault()
    })
    this.stage.addEventListener('pointermove', (event) => {
      if (this.nodeDrag) {
        if (this.nodeDrag.pointerId !== event.pointerId) return
        const drag = this.nodeDrag
        const dxScreen = event.clientX - drag.startX
        const dyScreen = event.clientY - drag.startY
        if (!drag.moved && Math.hypot(dxScreen, dyScreen) < 3) return
        if (!drag.moved) {
          drag.moved = true
          this.stage.classList.add('is-node-dragging')
          try {
            this.stage.setPointerCapture(event.pointerId)
            drag.captured = true
          } catch {
            /* capture is best effort */
          }
        }
        event.preventDefault()
        const scale = drag.scale || this.view.scale || 1
        const nextDx = Math.round(drag.originDx + dxScreen / scale)
        const nextDy = Math.round(drag.originDy + dyScreen / scale)
        if (nextDx) drag.node.dx = nextDx
        else delete drag.node.dx
        if (nextDy) drag.node.dy = nextDy
        else delete drag.node.dy
        this.render()
        return
      }
      if (!this.pan || this.pan.pointerId !== event.pointerId) return
      this.view.x = this.pan.originX + (event.clientX - this.pan.startX)
      this.view.y = this.pan.originY + (event.clientY - this.pan.startY)
      this.applyTransform()
    })
    const endPan = (event) => {
      if (!this.pan || (event && this.pan.pointerId !== event.pointerId)) return
      try {
        this.stage.releasePointerCapture(this.pan.pointerId)
      } catch {
        /* ignore */
      }
      this.pan = null
      this.stage.classList.remove('is-panning')
    }
    const endNodeDrag = (event) => {
      if (!this.nodeDrag || (event && this.nodeDrag.pointerId !== event.pointerId)) return
      const drag = this.nodeDrag
      this.nodeDrag = null
      this.stage.classList.remove('is-node-dragging')
      if (drag.captured) {
        try {
          this.stage.releasePointerCapture(drag.pointerId)
        } catch {
          /* ignore */
        }
      }
      if (!drag.moved) return
      this.selectedId = drag.id
      this.commitChange(drag.before)
    }
    this.stage.addEventListener('pointerup', (event) => {
      endNodeDrag(event)
      endPan(event)
    })
    this.stage.addEventListener('pointercancel', (event) => {
      endNodeDrag(event)
      endPan(event)
    })
    this.stage.addEventListener(
      'wheel',
      (event) => {
        if (!event.ctrlKey && !event.metaKey) return
        event.preventDefault()
        const rect = this.stage.getBoundingClientRect()
        const px = event.clientX - rect.left
        const py = event.clientY - rect.top
        const factor = event.deltaY < 0 ? 1.1 : 0.9
        this.zoomAt(factor, px, py)
      },
      { passive: false }
    )
  }

  observeResize() {
    if (typeof ResizeObserver === 'undefined') return
    this.resizeObserver = new ResizeObserver(() => {
      if (this.destroyed || this.resizeFrame) return
      this.resizeFrame = requestAnimationFrame(() => {
        this.resizeFrame = 0
        if (this.destroyed) return
        this.applyTransform()
      })
    })
    this.resizeObserver.observe(this.stage)
  }

  onNodeClick(event) {
    const badge = event.target.closest('.mm-collapse-badge')
    if (badge) {
      event.stopPropagation()
      const nodeEl = badge.closest('.mm-node')
      if (nodeEl) this.toggleCollapse(nodeEl.dataset.id)
      return
    }
    const nodeEl = event.target.closest('.mm-node')
    if (!nodeEl || !this.nodeLayer.contains(nodeEl)) return
    if (this.editable) {
      event.stopPropagation()
      this.root.focus({ preventScroll: true })
      this.select(nodeEl.dataset.id)
    } else {
      event.preventDefault()
      event.stopPropagation()
      this.onRequestEdit?.()
    }
  }

  onNodeDblClick(event) {
    const nodeEl = event.target.closest('.mm-node')
    if (!nodeEl || event.target.closest('input')) return
    if (!this.editable) {
      event.preventDefault()
      event.stopPropagation()
      this.onRequestEdit?.()
      return
    }
    event.stopPropagation()
    this.startEdit(nodeEl.dataset.id)
  }

  onNodePointerDown(event) {
    if (!this.editable || this.editingId || event.button !== 0) return
    if (event.target.closest('input, textarea, select, button, .mm-collapse-badge, .mm-quick-btn')) return
    const nodeEl = event.target.closest('.mm-node')
    if (!nodeEl || !this.nodeLayer.contains(nodeEl)) return
    const id = nodeEl.dataset.id
    const info = findMindNode(this.mindmap.root, id)
    if (!info) return
    this.root.focus({ preventScroll: true })
    if (this.selectedId !== id) this.select(id)
    const node = info.node
    this.nodeDrag = {
      pointerId: event.pointerId,
      id,
      node,
      startX: event.clientX,
      startY: event.clientY,
      originDx: Number(node.dx) || 0,
      originDy: Number(node.dy) || 0,
      scale: this.view.scale || 1,
      before: serializeMindmap(this.mindmap),
      moved: false,
      captured: false
    }
  }

  resetPositions() {
    if (!this.editable) return
    const before = serializeMindmap(this.mindmap)
    let changed = false
    const layout = layoutMindmap(this.mindmap)
    const posById = new Map(layout.nodes.map((item) => [item.id, item]))
    const direction = layout.direction || this.mindmap.direction || 'right'
    const reorderByVisual = (node) => {
      const children = Array.isArray(node.children) ? node.children : []
      if (children.length > 1) {
        const ordered = children
          .map((child, index) => ({ child, index, pos: posById.get(child.id) }))
          .sort((a, b) => {
            if (!a.pos || !b.pos) return a.index - b.index
            const av = direction === 'tree' ? a.pos.x : a.pos.y
            const bv = direction === 'tree' ? b.pos.x : b.pos.y
            if (Math.abs(av - bv) > 1) return av - bv
            return a.index - b.index
          })
          .map((item) => item.child)
        if (ordered.some((child, index) => child !== children[index])) {
          node.children = ordered
          changed = true
        }
      }
      for (const child of node.children || []) reorderByVisual(child)
    }
    reorderByVisual(this.mindmap.root)
    walkMindmap(this.mindmap.root, (node) => {
      if (node.dx || node.dy) {
        delete node.dx
        delete node.dy
        changed = true
      }
    })
    if (!changed) return
    this.commitChange(before)
    setTimeout(() => {
      if (!this.destroyed) this.fitView()
    }, 30)
    this.flashStatus('已恢复默认位置，并保留当前排序')
  }

  onRootKeyDown(event) {
    if (!this.editable) return
    const target = event.target
    const typing = !!target.closest?.('input, textarea, select')
    const meta = event.metaKey || event.ctrlKey
    const key = event.key
    if (key === 'Escape' && this.historyOpen && !typing) {
      event.preventDefault()
      event.stopPropagation()
      this.closeHistory()
      return
    }
    if (typing) {
      if (meta && key.toLowerCase() === 's') return
      if (key === 'Escape') {
        event.preventDefault()
        target.blur()
      }
      event.stopPropagation()
      return
    }
    if (this.editingId) {
      event.stopPropagation()
      return
    }
    if (meta && key.toLowerCase() === 'z') {
      event.preventDefault()
      event.stopPropagation()
      if (event.shiftKey) this.redo()
      else this.undo()
      return
    }
    if (meta && key.toLowerCase() === 'y') {
      event.preventDefault()
      event.stopPropagation()
      this.redo()
      return
    }
    if (key === 'Tab') {
      event.preventDefault()
      event.stopPropagation()
      this.addChild()
      return
    }
    if (key === 'Enter') {
      event.preventDefault()
      event.stopPropagation()
      this.addSibling()
      return
    }
    if (key === 'Delete' || key === 'Backspace') {
      event.preventDefault()
      event.stopPropagation()
      this.deleteSelected()
      return
    }
    if (key === 'F2') {
      event.preventDefault()
      event.stopPropagation()
      if (this.selectedId) this.startEdit(this.selectedId)
      return
    }
    if (key === ' ') {
      event.preventDefault()
      event.stopPropagation()
      this.toggleCollapse()
    }
  }

  selectedInfo() {
    return findMindNode(this.mindmap.root, this.selectedId)
  }

  ensureSelection() {
    if (!findMindNode(this.mindmap.root, this.selectedId)) {
      this.selectedId = this.mindmap.root.id
    }
    return this.selectedInfo()
  }

  select(id) {
    if (!id || this.editingId) return
    if (!findMindNode(this.mindmap.root, id)) return
    if (this.selectedId !== id) this.selectedId = id
    this.updateSelectionClasses()
    this.syncQuickButtons()
    this.updateInspector()
    this.updateToolbar()
  }

  updateSelectionClasses() {
    if (!this.nodeLayer) return
    for (const node of this.nodeLayer.querySelectorAll('.mm-node')) {
      node.classList.toggle('is-selected', node.dataset.id === this.selectedId)
    }
  }

  syncQuickButtons() {
    if (!this.nodeLayer) return
    for (const btn of Array.from(this.nodeLayer.querySelectorAll('.mm-quick-btn'))) btn.remove()
    if (!this.editable || this.editingId || !this.selectedId) return
    const info = findMindNode(this.mindmap.root, this.selectedId)
    if (!info) return
    let selectedEl = null
    for (const nodeEl of this.nodeLayer.querySelectorAll('.mm-node')) {
      if (nodeEl.dataset.id === this.selectedId) {
        selectedEl = nodeEl
        break
      }
    }
    if (!selectedEl) return
    const childBtn = button(svgIcon('plus'), 'mm-quick-btn mm-quick-child', { title: '添加子主题', 'aria-label': '添加子主题', 'data-quick': 'child' })
    childBtn.addEventListener('click', (event) => {
      event.preventDefault()
      event.stopPropagation()
      this.addChild()
    })
    childBtn.addEventListener('dblclick', (event) => event.stopPropagation())
    selectedEl.appendChild(childBtn)
    if (info.parent) {
      const tree = this.layout?.direction === 'tree'
      const beforeBtn = button(svgIcon('plus'), 'mm-quick-btn mm-quick-sibling mm-quick-sibling-before', {
        title: tree ? '在左侧添加同级主题' : '在上方添加同级主题',
        'aria-label': tree ? '在左侧添加同级主题' : '在上方添加同级主题',
        'data-quick': 'sibling-before'
      })
      beforeBtn.addEventListener('click', (event) => {
        event.preventDefault()
        event.stopPropagation()
        this.addSibling('before')
      })
      beforeBtn.addEventListener('dblclick', (event) => event.stopPropagation())
      const afterBtn = button(svgIcon('plus'), 'mm-quick-btn mm-quick-sibling mm-quick-sibling-after', {
        title: tree ? '在右侧添加同级主题' : '在下方添加同级主题',
        'aria-label': tree ? '在右侧添加同级主题' : '在下方添加同级主题',
        'data-quick': 'sibling-after'
      })
      afterBtn.addEventListener('click', (event) => {
        event.preventDefault()
        event.stopPropagation()
        this.addSibling('after')
      })
      afterBtn.addEventListener('dblclick', (event) => event.stopPropagation())
      selectedEl.appendChild(beforeBtn)
      selectedEl.appendChild(afterBtn)
    }
  }

  render() {
    if (this.destroyed || !this.nodeLayer) return
    this.ensureSelection()
    const layout = layoutMindmap(this.mindmap)
    this.layout = layout
    this.root.classList.toggle('is-tree-layout', layout.direction === 'tree')
    const manualPositions = layout.nodes.some((item) => item.node && (item.node.dx || item.node.dy))
    if (this.resetPosBtn) this.resetPosBtn.hidden = !(this.editable && manualPositions)
    this.world.style.width = `${layout.width}px`
    this.world.style.height = `${layout.height}px`
    this.edgeLayer.setAttribute('width', String(layout.width))
    this.edgeLayer.setAttribute('height', String(layout.height))
    this.edgeLayer.setAttribute('viewBox', `0 0 ${layout.width} ${layout.height}`)
    const byId = new Map(layout.nodes.map((item) => [item.id, item]))
    this.edgeLayer.innerHTML = layout.edges
      .map((edge) => {
        const parent = byId.get(edge.from)
        const child = byId.get(edge.to)
        if (!parent || !child) return ''
        const d = edgePathBetween(parent, child, layout.direction)
        const width = parent.depth === 0 ? 2.3 : 1.8
        return `<path d="${d}" fill="none" stroke="${edge.color || MINDMAP_DEFAULT_COLOR}" stroke-width="${width}" stroke-linecap="round" opacity=".86"/>`
      })
      .join('')

    this.nodeLayer.innerHTML = ''
    this.editingInput = null
    for (const item of layout.nodes) {
      const node = item.node
      const isRoot = item.depth === 0
      const nodeEl = el('div', `mm-node${isRoot ? ' is-root' : ''}${item.depth === 1 ? ' is-branch' : ''}${item.collapsed ? ' is-collapsed' : ''}${item.id === this.selectedId ? ' is-selected' : ''}`)
      nodeEl.dataset.id = item.id
      nodeEl.style.left = `${item.x - item.width / 2}px`
      nodeEl.style.top = `${item.y - item.height / 2}px`
      nodeEl.style.width = `${item.width}px`
      nodeEl.style.height = `${item.height}px`
      nodeEl.style.setProperty('--mm-c', item.color || MINDMAP_DEFAULT_COLOR)
      if (this.editingId === item.id) {
        const input = el('input', 'mm-edit', { type: 'text' })
        input.value = node.text
        input.addEventListener('keydown', (event) => {
          event.stopPropagation()
          if (event.key === 'Enter') {
            event.preventDefault()
            this.commitEdit(input.value)
          } else if (event.key === 'Escape') {
            event.preventDefault()
            this.cancelEdit()
          }
        })
        input.addEventListener('input', (event) => event.stopPropagation())
        input.addEventListener('blur', () => {
          if (this.editingId === item.id) this.commitEdit(input.value)
        })
        nodeEl.appendChild(input)
        this.editingInput = input
      } else {
        const textEl = el('div', 'mm-node-text')
        item.lines.forEach((line, index) => {
          if (index) textEl.appendChild(el('br'))
          textEl.appendChild(document.createTextNode(line))
        })
        nodeEl.appendChild(textEl)
        if (node.note) nodeEl.appendChild(el('div', 'mm-node-note', { text: node.note }))
      }
      if (item.collapsed) {
        const count = (node.children || []).length
        const badge = el('span', 'mm-collapse-badge', { text: `+${count}`, title: '展开分支' })
        nodeEl.appendChild(badge)
      }
      this.nodeLayer.appendChild(nodeEl)
    }
    this.syncQuickButtons()
    if (this.editingInput) {
      const input = this.editingInput
      setTimeout(() => {
        if (input.isConnected) {
          input.focus()
          input.select()
        }
      }, 0)
    }
    this.applyTransform()
    this.updateInspector()
    this.updateStatus()
  }

  applyTransform() {
    if (!this.world) return
    this.world.style.transform = `translate(${Math.round(this.view.x)}px, ${Math.round(this.view.y)}px) scale(${Math.round(this.view.scale * 1000) / 1000})`
    if (this.zoomLabel) this.zoomLabel.textContent = `${Math.round(this.view.scale * 100)}%`
  }

  fitView() {
    if (!this.stage || !this.layout) return
    const w = Math.max(240, this.stage.clientWidth || 600)
    const h = Math.max(180, this.stage.clientHeight || 360)
    const pad = 34
    const bounds = this.layout.bounds || { minX: 0, minY: 0, maxX: this.layout.width, maxY: this.layout.height }
    const spanW = Math.max(1, bounds.maxX - bounds.minX)
    const spanH = Math.max(1, bounds.maxY - bounds.minY)
    const scale = clamp(Math.min((w - pad * 2) / spanW, (h - pad * 2) / spanH), 0.35, 1.2)
    this.view.scale = scale
    this.view.x = Math.round((w - spanW * scale) / 2 - bounds.minX * scale)
    this.view.y = Math.round((h - spanH * scale) / 2 - bounds.minY * scale)
    this.applyTransform()
  }

  resetZoom() {
    const w = this.stage?.clientWidth || 600
    const h = this.stage?.clientHeight || 360
    const ws = (w / 2 - this.view.x) / this.view.scale
    const wy = (h / 2 - this.view.y) / this.view.scale
    this.view.scale = 1
    this.view.x = Math.round(w / 2 - ws)
    this.view.y = Math.round(h / 2 - wy)
    this.applyTransform()
  }

  zoomBy(factor) {
    const w = this.stage?.clientWidth || 600
    const h = this.stage?.clientHeight || 360
    this.zoomAt(factor, w / 2, h / 2)
  }

  zoomAt(factor, px, py) {
    const oldScale = this.view.scale
    const nextScale = clamp(oldScale * factor, 0.3, 2.4)
    if (nextScale === oldScale) return
    const wx = (px - this.view.x) / oldScale
    const wy = (py - this.view.y) / oldScale
    this.view.scale = nextScale
    this.view.x = px - wx * nextScale
    this.view.y = py - wy * nextScale
    this.applyTransform()
  }

  toggleFullscreen(force = null) {
    if (!this.root) return
    const next = typeof force === 'boolean' ? force : !this.fullscreen
    if (next === this.fullscreen) return
    if (next) {
      this.homeParent = this.root.parentNode
      this.homeNext = this.root.nextSibling
      this.fullscreen = true
      this.root.classList.add('is-fullscreen')
      document.body.appendChild(this.root)
      document.body.classList.add('mm-fullscreen-open')
      if (!this.fullscreenKeyHandler) {
        this.fullscreenKeyHandler = (event) => {
          if (!this.fullscreen || this.historyOpen) return
          if (event.target.closest?.('input, textarea, select, [contenteditable="true"], .mm-edit')) return
          if (event.key === 'Escape') {
            event.preventDefault()
            event.stopPropagation()
            this.toggleFullscreen(false)
          }
        }
        window.addEventListener('keydown', this.fullscreenKeyHandler, true)
      }
    } else {
      this.fullscreen = false
      this.root.classList.remove('is-fullscreen')
      document.body.classList.remove('mm-fullscreen-open')
      if (this.fullscreenKeyHandler) {
        window.removeEventListener('keydown', this.fullscreenKeyHandler, true)
        this.fullscreenKeyHandler = null
      }
      if (this.homeParent) {
        const nextSibling = this.homeNext && this.homeNext.parentNode === this.homeParent ? this.homeNext : null
        this.homeParent.insertBefore(this.root, nextSibling)
      }
    }
    this.buttons.fullscreen?.classList.toggle('active', this.fullscreen)
    if (this.buttons.fullscreen) this.buttons.fullscreen.title = this.fullscreen ? '退出最大化' : '最大化编辑'
    setTimeout(() => {
      if (this.destroyed) return
      this.fitView()
    }, 80)
  }

  startEdit(id = this.selectedId) {
    if (!this.editable || !id) return
    const info = findMindNode(this.mindmap.root, id)
    if (!info) return
    this.selectedId = id
    this.editingId = id
    this.render()
  }

  commitEdit(value) {
    const id = this.editingId
    if (!id) return
    this.editingId = ''
    const info = findMindNode(this.mindmap.root, id)
    if (!info) {
      this.render()
      return
    }
    const next = String(value ?? '').trim() || info.node.text || '主题'
    if (next === info.node.text) {
      this.render()
      return
    }
    const before = serializeMindmap(this.mindmap)
    info.node.text = next
    this.commitChange(before)
  }

  cancelEdit() {
    if (!this.editingId) return
    this.editingId = ''
    this.render()
  }

  flushInspectorText() {
    clearTimeout(this.textTimer)
    if (!this.inspectorInput || !this.selectedId) return
    const info = findMindNode(this.mindmap.root, this.selectedId)
    if (!info) return
    const next = String(this.inspectorInput.value || '').trim() || info.node.text || '主题'
    if (next === info.node.text) return
    const before = serializeMindmap(this.mindmap)
    info.node.text = next
    this.commitChange(before)
  }

  flushInspectorNote() {
    clearTimeout(this.noteTimer)
    if (!this.inspectorNote || !this.selectedId) return
    const info = findMindNode(this.mindmap.root, this.selectedId)
    if (!info) return
    const next = String(this.inspectorNote.value || '').trim()
    if (next === (info.node.note || '')) return
    const before = serializeMindmap(this.mindmap)
    info.node.note = next
    this.commitChange(before)
  }

  mutate(fn) {
    const before = serializeMindmap(this.mindmap)
    const result = fn()
    if (result === false) return false
    this.commitChange(before)
    return true
  }

  commitChange(beforeSerialized) {
    const normalized = normalizeMindmap(this.mindmap) || this.mindmap
    this.mindmap = normalized
    const serialized = serializeMindmap(this.mindmap)
    const changed = serialized !== beforeSerialized
    if (changed) {
      this.history.push({ state: beforeSerialized, at: Date.now() })
      if (this.history.length > 40) this.history.shift()
      this.future = []
      this.lastSerialized = serialized
      this.persistHistory()
    }
    this.ensureSelection()
    this.render()
    this.updateToolbar()
    if (this.historyOpen) this.renderHistoryList()
    if (changed) this.onChange?.(cloneMindmap(this.mindmap))
  }

  persistHistory() {
    if (!this.historyKey) return
    try {
      localStorage.setItem(
        this.historyKey,
        JSON.stringify({
          current: this.lastSerialized,
          past: this.history.slice(-40),
          future: this.future.slice(-40)
        })
      )
    } catch {
      /* storage may be full or unavailable */
    }
  }

  loadPersistedHistory() {
    if (!this.historyKey) return
    try {
      const raw = localStorage.getItem(this.historyKey)
      if (!raw) return
      const data = JSON.parse(raw)
      if (!data || typeof data !== 'object' || data.current !== this.lastSerialized) {
        localStorage.removeItem(this.historyKey)
        return
      }
      const clean = (list) =>
        (Array.isArray(list) ? list : [])
          .filter((entry) => entry && typeof entry.state === 'string' && normalizeMindmap(entry.state))
          .map((entry) => ({ state: entry.state, at: Number(entry.at) || Date.now() }))
          .slice(-40)
      this.history = clean(data.past)
      this.future = clean(data.future)
    } catch {
      /* ignore invalid persisted history */
    }
  }

  applySnapshot(state) {
    const restored = normalizeMindmap(state)
    if (!restored) return false
    this.editingId = ''
    this.mindmap = restored
    this.lastSerialized = serializeMindmap(restored)
    this.ensureSelection()
    this.render()
    this.updateToolbar()
    this.persistHistory()
    if (this.historyOpen) this.renderHistoryList()
    this.onChange?.(cloneMindmap(this.mindmap))
    return true
  }

  undo() {
    if (!this.history.length) return
    const entry = this.history.pop()
    this.future.push({ state: serializeMindmap(this.mindmap), at: Date.now() })
    if (this.future.length > 40) this.future.shift()
    this.applySnapshot(entry.state)
  }

  redo() {
    if (!this.future.length) return
    const entry = this.future.pop()
    this.history.push({ state: serializeMindmap(this.mindmap), at: Date.now() })
    if (this.history.length > 40) this.history.shift()
    this.applySnapshot(entry.state)
  }

  rollbackTo(state) {
    if (!state || state === this.lastSerialized) return
    const all = [...this.history, { state: this.lastSerialized, at: Date.now() }]
    const index = all.findIndex((entry) => entry.state === state)
    if (index < 0) return
    this.future = all.slice(index + 1).reverse()
    this.history = all.slice(0, index)
    this.applySnapshot(state)
    this.closeHistory()
    this.flashStatus('已回滚到历史版本')
  }

  buildHistoryModal() {
    const modal = el('div', 'mm-history-modal')
    modal.hidden = true
    const panel = el('div', 'mm-history-panel')
    const header = el('div', 'mm-history-head')
    header.append(el('b', 'mm-history-title', { text: '历史回滚' }))
    const closeBtn = button(svgIcon('close'), 'mm-btn mm-history-close', { title: '关闭历史记录', 'aria-label': '关闭历史记录' })
    header.appendChild(closeBtn)
    this.historyList = el('div', 'mm-history-list')
    const foot = el('div', 'mm-history-foot', { text: '回滚后可继续撤销或重做；本地最多保留 40 个历史版本' })
    panel.append(header, this.historyList, foot)
    modal.appendChild(panel)
    this.root.appendChild(modal)
    this.historyModal = modal
    closeBtn.addEventListener('click', () => this.closeHistory())
    modal.addEventListener('click', (event) => {
      if (event.target === modal) this.closeHistory()
    })
    this.historyList.addEventListener('click', (event) => {
      const item = event.target.closest('[data-history-index]')
      if (!item) return
      const entry = this.history[Number(item.dataset.historyIndex)]
      if (entry) this.rollbackTo(entry.state)
    })
  }

  openHistory() {
    if (!this.editable) return
    if (!this.historyModal) this.buildHistoryModal()
    this.historyOpen = true
    this.historyModal.hidden = false
    this.buttons.history?.classList.add('active')
    this.renderHistoryList()
  }

  closeHistory() {
    if (!this.historyModal) return
    this.historyOpen = false
    this.historyModal.hidden = true
    this.buttons.history?.classList.remove('active')
  }

  renderHistoryList() {
    if (!this.historyList) return
    this.historyList.innerHTML = ''
    const currentRow = el('div', 'mm-history-item is-current')
    const currentMain = el('div', 'mm-history-main')
    currentMain.append(el('b', '', { text: '当前版本' }))
    currentMain.append(el('small', '', { text: `${mindmapNodeCount(this.mindmap)} 个主题` }))
    currentRow.append(el('span', 'mm-history-dot'), currentMain, el('span', 'mm-history-tag', { text: '当前' }))
    this.historyList.appendChild(currentRow)
    const entries = this.history.map((entry, index) => ({ ...entry, index })).reverse()
    if (!entries.length) {
      this.historyList.appendChild(el('div', 'mm-history-empty', { text: '暂无更早的历史版本，编辑后会自动记录' }))
      return
    }
    for (const entry of entries) {
      const restored = normalizeMindmap(entry.state)
      const time = new Date(entry.at || Date.now()).toLocaleTimeString('zh-CN', { hour: '2-digit', minute: '2-digit', second: '2-digit', hour12: false })
      const row = button('', 'mm-history-item', { type: 'button', 'data-history-index': String(entry.index), title: '点击回滚到此版本' })
      const main = el('div', 'mm-history-main')
      main.append(el('b', '', { text: `${this.history.length - entry.index} 步前` }))
      main.append(el('small', '', { text: `${time} · ${restored ? mindmapNodeCount(restored) : 0} 个主题` }))
      row.append(el('span', 'mm-history-dot'), main, el('span', 'mm-history-tag', { text: '回滚' }))
      this.historyList.appendChild(row)
    }
  }

  addChild() {
    if (!this.editable) return
    const info = this.ensureSelection()
    if (!info) return
    if (mindmapNodeCount(this.mindmap) >= MAX_NODES) {
      this.flashStatus(`主题数量已达上限 ${MAX_NODES}`)
      return
    }
    const fresh = createMindNode('子主题')
    const addedId = fresh.id
    const ok = this.mutate(() => {
      info.node.collapsed = false
      info.node.children = Array.isArray(info.node.children) ? info.node.children : []
      info.node.children.push(fresh)
    })
    if (!ok) return
    this.selectedId = addedId
    this.render()
    this.startEdit(addedId)
  }

  addSibling(position = 'after') {
    if (!this.editable) return
    const info = this.ensureSelection()
    if (!info) return
    if (!info.parent) {
      this.addChild()
      return
    }
    if (mindmapNodeCount(this.mindmap) >= MAX_NODES) {
      this.flashStatus(`主题数量已达上限 ${MAX_NODES}`)
      return
    }
    const fresh = createMindNode('新主题')
    const addedId = fresh.id
    const ok = this.mutate(() => {
      const siblings = info.parent.children
      const index = siblings.findIndex((item) => item.id === info.node.id)
      const before = position === 'before'
      let insertAt
      if (index < 0) insertAt = before ? 0 : siblings.length
      else insertAt = before ? index : index + 1
      siblings.splice(insertAt, 0, fresh)
    })
    if (!ok) return
    this.selectedId = addedId
    this.render()
    this.startEdit(addedId)
  }

  deleteSelected() {
    if (!this.editable) return
    const info = this.ensureSelection()
    if (!info || !info.parent) {
      this.flashStatus('根主题不可删除')
      return
    }
    const parentId = info.parent.id
    const ok = this.mutate(() => {
      const siblings = info.parent.children
      const index = siblings.findIndex((item) => item.id === info.node.id)
      if (index < 0) return false
      siblings.splice(index, 1)
    })
    if (!ok) return
    this.selectedId = parentId
    this.render()
    this.updateToolbar()
  }

  toggleCollapse(id = this.selectedId) {
    if (!this.editable || !id) return
    const info = findMindNode(this.mindmap.root, id)
    if (!info || !(info.node.children || []).length) return
    this.mutate(() => {
      info.node.collapsed = !info.node.collapsed
    })
  }

  setDirection(direction) {
    if (!this.editable) return
    if (!MINDMAP_DIRECTIONS.some((item) => item.id === direction)) return
    if (this.mindmap.direction === direction) return
    this.mutate(() => {
      this.mindmap.direction = direction
    })
    setTimeout(() => {
      if (!this.destroyed) this.fitView()
    }, 20)
  }

  setSelectedColor(color) {
    if (!this.editable) return
    const info = this.ensureSelection()
    if (!info) return
    if ((info.node.color || '') === (color || '')) return
    this.mutate(() => {
      info.node.color = color || ''
    })
  }

  updateInspector() {
    if (!this.inspector) return
    const info = findMindNode(this.mindmap.root, this.selectedId)
    const node = info?.node
    if (this.inspectorInput && document.activeElement !== this.inspectorInput) {
      this.inspectorInput.value = node?.text || ''
    }
    if (this.inspectorNote && document.activeElement !== this.inspectorNote) {
      this.inspectorNote.value = node?.note || ''
    }
    if (this.directionSelect) this.directionSelect.value = this.mindmap.direction || 'right'
    if (this.swatches) {
      const current = node?.color || ''
      for (const swatch of this.swatches.querySelectorAll('[data-color]')) {
        swatch.classList.toggle('active', (swatch.dataset.color || '') === current)
      }
    }
  }

  updateToolbar() {
    if (!this.toolbar || !this.buttons || !this.inspector) return
    const info = findMindNode(this.mindmap.root, this.selectedId)
    const hasChildren = !!(info?.node?.children || []).length
    if (this.buttons.delete) this.buttons.delete.disabled = !info?.parent
    if (this.buttons.collapse) {
      this.buttons.collapse.disabled = !hasChildren
      const collapsed = !!info?.node?.collapsed
      this.buttons.collapse.classList.toggle('active', collapsed)
      const span = this.buttons.collapse.querySelector('span')
      if (span) span.textContent = collapsed ? '展开' : '折叠'
    }
    if (this.buttons.undo) this.buttons.undo.disabled = !this.history.length
    if (this.buttons.redo) this.buttons.redo.disabled = !this.future.length
    const root = this.root
    if (root) root.classList.toggle('is-editing-node', !!this.editingId)
  }

  updateStatus() {
    if (!this.status) return
    const count = mindmapNodeCount(this.mindmap)
    const hint = this.editable ? ' · 双击编辑 · 拖动主题调整位置 · Tab 子主题 · Enter 同级' : ''
    this.status.textContent = `${count} 个主题${hint}`
  }

  flashStatus(text) {
    if (!this.status) return
    if (this._statusBefore === undefined) this._statusBefore = this.status.textContent
    this.status.textContent = text
    clearTimeout(this.statusTimer)
    this.statusTimer = setTimeout(() => {
      this._statusBefore = undefined
      this.updateStatus()
    }, 1800)
  }

  async exportImage(fileType = 'png') {
    try {
      const bg = isDarkMode() ? '#11141d' : '#ffffff'
      const svg = mindmapToStaticSvg(this.mindmap, { background: bg })
      if (fileType === 'svg') {
        this.downloadBlob(new Blob([svg], { type: 'image/svg+xml;charset=utf-8' }), `思维导图-${this.stamp()}.svg`)
        this.flashStatus('已导出 SVG')
        return
      }
      this.flashStatus('正在导出…')
      const blob = await this.svgToPngBlob(svg)
      this.downloadBlob(blob, `思维导图-${this.stamp()}.png`)
      this.flashStatus('已导出 PNG')
    } catch (error) {
      console.warn('[mindmap] export failed', error)
      this.flashStatus('导出失败')
    }
  }

  stamp() {
    return new Date().toISOString().slice(0, 19).replace(/[:T]/g, '-')
  }

  downloadBlob(blob, filename) {
    const href = URL.createObjectURL(blob)
    const link = document.createElement('a')
    link.href = href
    link.download = filename
    document.body.appendChild(link)
    link.click()
    link.remove()
    setTimeout(() => URL.revokeObjectURL(href), 1200)
  }

  svgToPngBlob(svg) {
    return new Promise((resolve, reject) => {
      const layout = this.layout || layoutMindmap(this.mindmap)
      const scale = 2
      const image = new Image()
      const url = URL.createObjectURL(new Blob([svg], { type: 'image/svg+xml;charset=utf-8' }))
      image.onload = () => {
        try {
          const canvas = document.createElement('canvas')
          canvas.width = Math.max(1, Math.round(layout.width * scale))
          canvas.height = Math.max(1, Math.round(layout.height * scale))
          const ctx = canvas.getContext('2d')
          ctx.scale(scale, scale)
          ctx.drawImage(image, 0, 0, layout.width, layout.height)
          URL.revokeObjectURL(url)
          canvas.toBlob((blob) => {
            if (blob) resolve(blob)
            else reject(new Error('empty png'))
          }, 'image/png')
        } catch (error) {
          URL.revokeObjectURL(url)
          reject(error)
        }
      }
      image.onerror = () => {
        URL.revokeObjectURL(url)
        reject(new Error('svg load failed'))
      }
      image.src = url
    })
  }

  setMindmap(map, { editable } = {}) {
    if (this.destroyed) return
    if (typeof editable === 'boolean' && editable !== this.editable) {
      this.editable = editable
      this.root?.classList.toggle('is-edit', editable)
      this.root?.classList.toggle('is-read', !editable)
    }
    const normalized = normalizeMindmap(map)
    if (!normalized) return
    const serialized = serializeMindmap(normalized)
    if (serialized === this.lastSerialized) return
    this.mindmap = normalized
    this.lastSerialized = serialized
    this.history = []
    this.future = []
    this.persistHistory()
    this.editingId = ''
    this.ensureSelection()
    this.render()
    this.updateToolbar()
    setTimeout(() => {
      if (!this.destroyed) this.fitView()
    }, 30)
  }

  destroy() {
    if (this.destroyed) return
    this.destroyed = true
    clearTimeout(this.fitTimer)
    clearTimeout(this.textTimer)
    clearTimeout(this.noteTimer)
    clearTimeout(this.statusTimer)
    if (this.resizeFrame) cancelAnimationFrame(this.resizeFrame)
    this.resizeObserver?.disconnect()
    this.themeObserver?.disconnect()
    if (this.fullscreenKeyHandler) {
      window.removeEventListener('keydown', this.fullscreenKeyHandler, true)
      this.fullscreenKeyHandler = null
    }
    if (this.fullscreen) document.body.classList.remove('mm-fullscreen-open')
    this.root?.remove()
    this.root = null
  }
}
