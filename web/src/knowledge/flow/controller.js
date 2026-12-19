import LogicFlow from '@logicflow/core'
import '@logicflow/core/lib/style/index.css'
import { Snapshot } from '@logicflow/extension/es/tools/snapshot'
import { MiniMap } from '@logicflow/extension/es/components/mini-map'
import '@logicflow/extension/lib/style/index.css'
import { el } from '../dom.js'
import {
  FLOW_COLOR_PRESETS,
  FLOW_NODE_TYPES,
  cloneFlowGraph,
  createFlowEdge,
  createFlowNode,
  defaultFlowGraph,
  graphToLogicFlow,
  logicFlowToGraph,
  nodeMeta,
  normalizeGraph,
  serializeFlow
} from './schema.js'
import { graphTheme, registerFlowNodes } from './nodes.js'
import { autoLayout } from './layout.js'
import { FLOW_TEMPLATES, FLOW_TEMPLATE_CATEGORIES, flowTemplateGraph } from './templates.js'
import { flowToStaticSvg } from './static.js'
import './flow.css'

const MAX_NODES = 200

function isDarkMode() {
  return document.documentElement.dataset.theme === 'dark'
}

function svgIcon(name) {
  const icons = {
    layout: '<svg viewBox="0 0 20 20" width="14" height="14" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"><rect x="7" y="2.5" width="6" height="4" rx="1"/><rect x="2.5" y="13.5" width="6" height="4" rx="1"/><rect x="11.5" y="13.5" width="6" height="4" rx="1"/><path d="M10 6.5v3M10 9.5H5.5v4M10 9.5h4.5v4"/></svg>',
    undo: '<svg viewBox="0 0 20 20" width="14" height="14" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round"><path d="M7 5 3.5 8.5 7 12"/><path d="M4 8.5h7.2a4.3 4.3 0 0 1 0 8.6H8.5"/></svg>',
    redo: '<svg viewBox="0 0 20 20" width="14" height="14" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round"><path d="m13 5 3.5 3.5L13 12"/><path d="M16 8.5H8.8a4.3 4.3 0 0 0 0 8.6h2.7"/></svg>',
    fit: '<svg viewBox="0 0 20 20" width="14" height="14" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"><path d="M3 7V3h4M13 3h4v4M17 13v4h-4M7 17H3v-4"/></svg>',
    full: '<svg viewBox="0 0 20 20" width="14" height="14" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"><path d="M3 7V3h4M13 3h4v4M17 13v4h-4M7 17H3v-4"/><path d="m8 8-3-3M12 8l3-3M12 12l3 3M8 12l-3 3"/></svg>',
    map: '<svg viewBox="0 0 20 20" width="14" height="14" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"><rect x="2.5" y="4" width="15" height="12" rx="2"/><rect x="11" y="10.5" width="4.5" height="3" rx=".6" fill="currentColor" stroke="none"/></svg>',
    download: '<svg viewBox="0 0 20 20" width="14" height="14" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round"><path d="M10 3v9m0 0 3.2-3.2M10 12 6.8 8.8M4 15.5h12"/></svg>',
    trash: '<svg viewBox="0 0 20 20" width="14" height="14" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"><path d="M4 6h12M8 6V4h4v2M6 6l.7 10h6.6L14 6M8.5 9v4.5M11.5 9v4.5"/></svg>',
    plus: '<svg viewBox="0 0 20 20" width="14" height="14" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round"><path d="M10 4v12M4 10h12"/></svg>',
    minus: '<svg viewBox="0 0 20 20" width="14" height="14" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round"><path d="M4 10h12"/></svg>',
    templates: '<svg viewBox="0 0 20 20" width="14" height="14" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"><rect x="2.5" y="3" width="6.5" height="5.5" rx="1"/><rect x="11" y="3" width="6.5" height="5.5" rx="1"/><rect x="2.5" y="11.5" width="6.5" height="5.5" rx="1"/><rect x="11" y="11.5" width="6.5" height="5.5" rx="1"/></svg>',
    dash: '<svg viewBox="0 0 20 20" width="14" height="14" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round"><path d="M3 10h3M8 10h4M14 10h3"/></svg>',
    history: '<svg viewBox="0 0 20 20" width="14" height="14" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"><path d="M3.2 10a6.8 6.8 0 1 0 2.2-5L3 7.5"/><path d="M3 3v4.5h4.5"/><path d="M10 6.3V10l2.6 1.6"/></svg>',
    close: '<svg viewBox="0 0 20 20" width="14" height="14" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round"><path d="M5 5l10 10M15 5L5 15"/></svg>'
  }
  return icons[name] || ''
}

function button(content, className = 'flow-btn', attrs = {}) {
  const node = document.createElement('button')
  node.type = 'button'
  node.className = className
  for (const [key, value] of Object.entries(attrs)) {
    if (value === undefined || value === null) continue
    if (key === 'html') node.innerHTML = value
    else if (key === 'text') node.textContent = value
    else node.setAttribute(key, value)
  }
  if (content) node.innerHTML = content
  return node
}

export class FlowController {
  constructor({ container, graph, editable = true, onChange = null, onRequestEdit = null, historyKey = '' }) {
    this.container = container
    this.editable = !!editable
    this.onChange = onChange
    this.onRequestEdit = onRequestEdit
    this.historyKey = historyKey || ''
    this.graph = normalizeGraph(graph) || defaultFlowGraph()
    this.lastSerialized = serializeFlow(this.graph)
    this.history = []
    this.future = []
    this.historyModal = null
    this.historyList = null
    this.historyOpen = false
    this.lf = null
    this.root = null
    this.toolbar = null
    this.inspector = null
    this.inspectorInput = null
    this.inspectorSwatches = null
    this.inspectorLabel = null
    this.inspectorDelete = null
    this.inspectorType = null
    this.inspectorDash = null
    this.templateModal = null
    this.templateGrid = null
    this.templateCats = null
    this.templateSearch = null
    this.templateHint = null
    this.templateApply = null
    this.templateState = { category: 'all', query: '', selectedId: '' }
    this.templateOpen = false
    this.stage = null
    this.canvas = null
    this.quickLayer = null
    this.exitFullscreenBtn = null
    this.fullscreenKeyHandler = null
    this.status = null
    this.zoomLabel = null
    this.selected = null
    this.suppress = false
    this.destroyed = false
    this.syncTimer = null
    this.textTimer = null
    this.resizeFrame = 0
    this.resizeObserver = null
    this.themeObserver = null
    this.miniMapVisible = false
    this.fullscreen = false
    this.rootListeners = []
  }

  mount() {
    if (this.destroyed || this.lf) return
    this.buildDom()
    this.initLogicFlow()
    this.loadPersistedHistory()
    this.observeTheme()
    this.observeResize()
    this.updateStatus()
    this.updateHistoryButtons()
  }

  buildDom() {
    this.root = el('div', `flow-block ${this.editable ? 'is-edit' : 'is-read'}`)
    this.root.setAttribute('data-flow-block', '1')

    if (this.editable) {
      this.toolbar = el('div', 'flow-sidebar')
      const head = el('div', 'flow-side-head')
      head.append(el('b', 'flow-side-heading', { text: '流程图编辑' }))
      const sideScroll = el('div', 'flow-side-scroll')

      const searchWrap = el('div', 'flow-side-search-wrap')
      this.paletteSearch = el('input', 'flow-side-search', { type: 'search', placeholder: '搜索图形' })
      this.paletteSearch.addEventListener('input', () => this.filterPalette())
      this.paletteSearch.addEventListener('keydown', (event) => event.stopPropagation())
      searchWrap.appendChild(this.paletteSearch)
      sideScroll.appendChild(searchWrap)

      const keywords = {
        start: 'start begin 开始 起点',
        end: 'end finish 结束 终点',
        process: 'process step 处理 步骤 矩形',
        decision: 'decision diamond 判断 菱形 条件',
        io: 'io input output data 输入 输出 数据',
        document: 'document 文档 文件',
        multidoc: 'multidoc 多文档 文件',
        database: 'database db 数据库 存储',
        preparation: 'preparation hexagon 准备 六边形',
        manual: 'manual 人工 操作',
        manualinput: 'manualinput 手动 输入',
        delay: 'delay 延迟 等待',
        offpage: 'offpage 跨页 连接',
        connector: 'connector circle 连接点 圆形',
        subprocess: 'subprocess 子流程 预定义',
        note: 'note comment 备注 注释'
      }
      const paletteSection = el('div', 'flow-side-section')
      paletteSection.appendChild(el('div', 'flow-side-title', { text: '图形' }))
      const palette = el('div', 'flow-shape-grid')
      for (const item of FLOW_NODE_TYPES) {
        const btn = button(
          `<i class="flow-shape flow-shape-${item.type}"></i><span>${item.label}</span>`,
          'flow-btn flow-add-btn flow-side-tile',
          {
            title: `添加${item.label}节点`,
            'data-add': item.type,
            'data-keywords': `${item.label} ${item.type} ${keywords[item.type] || ''}`
          }
        )
        palette.appendChild(btn)
      }
      this.paletteEmpty = el('div', 'flow-palette-empty', { text: '没有匹配的图形' })
      this.paletteEmpty.hidden = true
      paletteSection.append(palette, this.paletteEmpty)
      sideScroll.appendChild(paletteSection)

      const actionSection = el('div', 'flow-side-section')
      actionSection.appendChild(el('div', 'flow-side-title', { text: '操作' }))
      const actions = el('div', 'flow-action-grid')
      const addAction = (key, html, title, text = '') => {
        const btn = button(`${html || ''}<span>${text}</span>`, 'flow-btn flow-act-btn', { title, 'data-act': key })
        actions.appendChild(btn)
        return btn
      }
      this.templateBtn = addAction('template', svgIcon('templates'), '模板库', '模板')
      this.historyBtn = addAction('history', svgIcon('history'), '历史回滚', '历史')
      this.layoutBtn = addAction('layout', svgIcon('layout'), '自动布局', '布局')
      this.undoBtn = addAction('undo', svgIcon('undo'), '撤销 (Ctrl+Z)', '撤销')
      this.redoBtn = addAction('redo', svgIcon('redo'), '重做 (Ctrl+Shift+Z)', '重做')
      addAction('fit', svgIcon('fit'), '适应画布', '适配')
      this.miniMapBtn = addAction('minimap', svgIcon('map'), '小地图', '小地图')
      this.fullscreenBtn = addAction('fullscreen', svgIcon('full'), '最大化编辑', '最大化')
      this.exportPngBtn = addAction('png', svgIcon('download'), '导出 PNG', 'PNG')
      this.exportSvgBtn = addAction('svg', svgIcon('download'), '导出 SVG', 'SVG')
      actionSection.appendChild(actions)
      sideScroll.appendChild(actionSection)
      this.toolbar.append(head, sideScroll)

      this.inspector = el('div', 'flow-inspector')
      this.inspector.hidden = true
      this.inspectorLabel = el('span', 'flow-inspector-label', { text: '节点' })
      this.inspectorInput = el('input', 'flow-inspector-input', { type: 'text', placeholder: '输入文字内容' })
      this.inspectorType = el('select', 'flow-inspector-select', { title: '连线类型' })
      for (const [value, label] of [['polyline', '折线'], ['line', '直线'], ['bezier', '曲线']]) {
        const option = el('option', '', { value, text: label })
        this.inspectorType.appendChild(option)
      }
      this.inspectorType.addEventListener('change', () => {
        if (!this.selected || this.selected.type !== 'edge' || !this.lf) return
        const nextType = this.inspectorType.value
        try {
          if (typeof this.lf.changeEdgeType === 'function') this.lf.changeEdgeType(this.selected.id, nextType)
          this.scheduleSync()
        } catch {
          /* type switch is best effort */
        }
        this.inspectorType.blur()
      })
      this.inspectorDash = button(`${svgIcon('dash')}<span>虚线</span>`, 'flow-btn flow-dash-btn', { title: '切换虚线 / 实线', 'data-act': 'dash' })
      this.inspectorSwatches = el('div', 'flow-swatches')
      this.inspectorDelete = button(`${svgIcon('trash')}<span>删除</span>`, 'flow-btn flow-danger-btn', { title: '删除选中元素' })
      this.inspector.append(this.inspectorLabel, this.inspectorInput, this.inspectorType, this.inspectorDash, this.inspectorSwatches, this.inspectorDelete)
      this.inspectorInput.addEventListener('input', () => {
        if (!this.selected || !this.lf) return
        clearTimeout(this.textTimer)
        this.textTimer = setTimeout(() => {
          if (this.destroyed || !this.selected || !this.lf) return
          this.lf.updateText(this.selected.id, this.inspectorInput.value)
          this.scheduleSync()
        }, 140)
      })
      this.inspectorInput.addEventListener('keydown', (event) => {
        event.stopPropagation()
        if (event.key === 'Enter') {
          event.preventDefault()
          this.inspectorInput.blur()
        }
      })
      this.inspectorDash.addEventListener('click', () => this.toggleDash())
      this.inspectorSwatches.addEventListener('click', (event) => {
        const swatch = event.target.closest('[data-preset]')
        if (!swatch) return
        const preset = FLOW_COLOR_PRESETS.find((item) => item.name === swatch.dataset.preset)
        if (preset) this.applyPreset(preset)
      })
      this.inspectorDelete.addEventListener('click', () => this.deleteSelection())
      this.root.appendChild(this.toolbar)
      this.editorBody = el('div', 'flow-editor-body')
      this.editorBody.appendChild(this.inspector)
    }

    this.stage = el('div', 'flow-stage')
    this.canvas = el('div', 'flow-canvas')
    this.stage.appendChild(this.canvas)

    this.status = el('div', 'flow-status')
    this.stage.appendChild(this.status)

    const zoomBar = el('div', 'flow-zoom')
    const zoomOut = button(svgIcon('minus'), 'flow-zoom-btn', { title: '缩小' })
    this.zoomLabel = button('100%', 'flow-zoom-label', { title: '重置缩放' })
    const zoomIn = button(svgIcon('plus'), 'flow-zoom-btn', { title: '放大' })
    const fitBtn = button(svgIcon('fit'), 'flow-zoom-btn', { title: '适应画布' })
    const fullBtn = button(svgIcon('full'), 'flow-zoom-btn', { title: '全屏' })
    zoomOut.dataset.zoom = 'out'
    zoomIn.dataset.zoom = 'in'
    this.zoomLabel.dataset.zoom = 'reset'
    fitBtn.dataset.zoom = 'fit'
    fullBtn.dataset.zoom = 'full'
    zoomBar.append(zoomOut, this.zoomLabel, zoomIn, fitBtn, fullBtn)
    this.stage.appendChild(zoomBar)
    if (this.editable) {
      this.quickLayer = el('div', 'flow-quick-layer')
      this.quickLayer.hidden = true
      const labels = { top: '在上方新增并连线', right: '在右侧新增并连线', bottom: '在下方新增并连线', left: '在左侧新增并连线' }
      for (const dir of ['top', 'right', 'bottom', 'left']) {
        const btn = button(svgIcon('plus'), `flow-quick-btn flow-quick-${dir}`, {
          title: labels[dir],
          'aria-label': labels[dir],
          'data-dir': dir
        })
        btn.addEventListener('click', (event) => {
          event.preventDefault()
          event.stopPropagation()
          this.quickAdd(dir)
        })
        btn.addEventListener('dblclick', (event) => event.stopPropagation())
        this.quickLayer.appendChild(btn)
      }
      this.stage.appendChild(this.quickLayer)
    }
    if (!this.editorBody) this.editorBody = el('div', 'flow-editor-body')
    this.editorBody.appendChild(this.stage)
    this.root.appendChild(this.editorBody)
    if (this.editable) this.buildTemplateModal()
    this.exitFullscreenBtn = button(`${svgIcon('close')}<span>退出最大化</span>`, 'flow-exit-fullscreen', {
      title: '退出最大化 (Esc)',
      'aria-label': '退出最大化'
    })
    this.exitFullscreenBtn.addEventListener('click', (event) => {
      event.preventDefault()
      event.stopPropagation()
      if (this.fullscreen) this.toggleFullscreen()
    })
    this.root.appendChild(this.exitFullscreenBtn)
    this.container.appendChild(this.root)

    this.root.addEventListener('click', (event) => this.onRootClick(event))
    this.root.addEventListener('keydown', (event) => this.onRootKeyDown(event))
    this.root.addEventListener('keydown', (event) => this.onTextEditKeyDown(event), true)
    this.root.addEventListener('focusout', (event) => this.onTextEditBlur(event), true)
    this.root.addEventListener('dblclick', (event) => {
      if (event.target.closest('.flow-sidebar, .flow-toolbar, .flow-inspector, .flow-template-modal, .flow-history-modal, .flow-zoom, .flow-exit-fullscreen, input, textarea, select, button')) return
      const contentTarget = event.target.closest('.lf-node, .lf-edge')
      if (!this.editable) {
        if (contentTarget) {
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
      if (contentTarget || event.target.closest('.lf-text-input, .lf-edge-text-input')) return
      if (!this.fullscreen) {
        event.preventDefault()
        event.stopPropagation()
        this.toggleFullscreen()
      }
    })
  }

  initLogicFlow() {
    const dark = isDarkMode()
    this.lf = new LogicFlow({
      container: this.canvas,
      grid: this.editable
        ? { size: 12, visible: true, type: 'dot', config: { color: dark ? '#2a3348' : '#dbe2ef', thickness: 1 } }
        : false,
      background: { backgroundColor: 'transparent' },
      keyboard: { enabled: this.editable },
      history: false,
      edgeType: 'polyline',
      adjustEdge: this.editable,
      adjustEdgeStartAndEnd: this.editable,
      allowRotate: false,
      allowResize: this.editable,
      nodeTextEdit: this.editable,
      edgeTextEdit: this.editable,
      textEdit: this.editable,
      stopScrollGraph: false,
      stopZoomGraph: false,
      stopMoveGraph: false,
      isSilentMode: !this.editable,
      snapline: this.editable,
      animation: false,
      plugins: [Snapshot, MiniMap],
      pluginsOptions: {
        miniMap: {
          width: 160,
          height: 104,
          showEdge: true,
          isShowHeader: false,
          isShowCloseIcon: false,
          rightPosition: 12,
          topPosition: 12
        }
      }
    })
    registerFlowNodes(this.lf)
    this.applyTheme()
    this.suppress = true
    this.lf.render(graphToLogicFlow(this.graph))
    this.bindFlowEvents()
    setTimeout(() => {
      if (this.destroyed || !this.lf) return
      this.suppress = false
      this.resizeCanvas(false)
      this.fitView()
      this.updateStatus()
      this.updateHistoryButtons()
    }, 60)
  }

  bindFlowEvents() {
    const lf = this.lf
    const schedule = () => this.scheduleSync()
    lf.on('graph:updated', () => {
      schedule()
      this.updateQuickAdd()
    })
    lf.on('graph:transform', () => this.updateQuickAdd())
    lf.on('text:update', schedule)
    lf.on('label:update', schedule)
    lf.on('node:add,node:delete,node:drop,edge:add,edge:delete,edge:adjust', () => {
      schedule()
      this.updateQuickAdd()
    })
    if (this.editable) {
      lf.on('node:click', ({ data }) => {
        this.selectElement('node', data.id)
      })
      lf.on('edge:click', ({ data }) => {
        this.selectElement('edge', data.id)
      })
      lf.on('blank:click', () => this.clearSelection())
      lf.on('node:properties-change', schedule)
    }
  }

  filterPalette() {
    if (!this.toolbar) return
    const query = String(this.paletteSearch?.value || '').trim().toLowerCase()
    let visible = 0
    for (const btn of this.toolbar.querySelectorAll('[data-add]')) {
      const haystack = String(btn.dataset.keywords || '').toLowerCase()
      const match = !query || haystack.includes(query)
      btn.hidden = !match
      if (match) visible += 1
    }
    if (this.paletteEmpty) this.paletteEmpty.hidden = visible > 0
  }

  onRootClick(event) {
    event.stopPropagation()
    const addTarget = event.target.closest('[data-add]')
    if (addTarget) {
      this.addNode(addTarget.dataset.add)
      return
    }
    const actTarget = event.target.closest('[data-act]')
    if (actTarget) {
      this.handleAction(actTarget.dataset.act)
      return
    }
    const zoomTarget = event.target.closest('[data-zoom]')
    if (zoomTarget) {
      this.handleZoom(zoomTarget.dataset.zoom)
      return
    }
    if (!this.editable && event.target.closest('.lf-node, .lf-edge')) {
      event.preventDefault()
      this.onRequestEdit?.()
    }
  }

  onTextEditKeyDown(event) {
    const input = event.target?.closest?.('.lf-text-input, .lf-edge-text-input')
    if (!input || !this.editable) return
    if (event.key === 'Enter' && !event.shiftKey) {
      event.preventDefault()
      event.stopPropagation()
      this.commitLogicText(input, true)
      return
    }
    if (event.key === 'Escape') {
      event.preventDefault()
      event.stopPropagation()
      this.commitLogicText(input, true)
    }
  }

  onTextEditBlur(event) {
    const input = event.target?.closest?.('.lf-text-input, .lf-edge-text-input')
    if (!input || !this.editable || this.destroyed) return
    this.commitLogicText(input, false)
  }

  commitLogicText(input, close) {
    if (!input || !this.lf) return
    const value = String(input.innerText || input.textContent || '').replace(/\r?\n+$/, '')
    let id = ''
    try {
      id = this.lf.graphModel?.textEditElement?.id || ''
    } catch {
      id = ''
    }
    if (!id && this.selected) id = this.selected.id
    if (id) {
      try {
        this.lf.updateText(id, value)
        this.scheduleSync()
      } catch {
        /* ignore text commit race */
      }
    }
    if (close) {
      try {
        this.lf.graphModel?.textEditElement?.setElementState?.(1)
      } catch {
        /* ignore */
      }
      try {
        input.blur()
      } catch {
        /* ignore */
      }
    }
  }

  onRootKeyDown(event) {
    if (event.key === 'Escape' && this.historyOpen) {
      event.preventDefault()
      event.stopPropagation()
      this.closeHistory()
      return
    }
    if (event.key === 'Escape' && this.templateOpen) {
      event.preventDefault()
      event.stopPropagation()
      this.closeTemplates()
      return
    }
    if (!this.editable) return
    const target = event.target
    const typing = target.closest?.('input, textarea, [contenteditable="true"], .lf-text-input')
    const meta = event.metaKey || event.ctrlKey
    if (meta && event.key.toLowerCase() === 'z') {
      if (typing) return
      event.preventDefault()
      event.stopPropagation()
      if (event.shiftKey) this.redo()
      else this.undo()
      return
    }
    if (meta && event.key.toLowerCase() === 'y') {
      if (typing) return
      event.preventDefault()
      event.stopPropagation()
      this.redo()
      return
    }
    if (meta && event.key.toLowerCase() === 's') {
      event.preventDefault()
      event.stopPropagation()
      this.flushSync()
      return
    }
    if ((event.key === 'Delete' || event.key === 'Backspace') && !typing) {
      if (this.selected) {
        event.preventDefault()
        event.stopPropagation()
        this.deleteSelection()
      }
    }
  }

  handleAction(action) {
    if (action === 'template') {
      if (this.historyOpen) this.closeHistory()
      this.openTemplates()
    } else if (action === 'history') this.openHistory()
    else if (action === 'layout') this.runAutoLayout()
    else if (action === 'undo') this.undo()
    else if (action === 'redo') this.redo()
    else if (action === 'fit') this.fitView()
    else if (action === 'minimap') this.toggleMiniMap()
    else if (action === 'fullscreen') this.toggleFullscreen()
    else if (action === 'png') this.exportImage('png')
    else if (action === 'svg') this.exportImage('svg')
  }

  buildTemplateModal() {
    const modal = el('div', 'flow-template-modal')
    modal.hidden = true
    const panel = el('div', 'flow-template-panel')
    const header = el('div', 'flow-template-head')
    const title = el('b', 'flow-template-title', { text: '模板库' })
    const searchWrap = el('div', 'flow-template-search')
    this.templateSearch = el('input', '', { type: 'search', placeholder: '搜索模板' })
    searchWrap.append(this.templateSearch)
    const closeBtn = button(svgIcon('close'), 'flow-btn flow-template-close', { title: '关闭模板库', 'aria-label': '关闭模板库' })
    header.append(title, searchWrap, closeBtn)

    const body = el('div', 'flow-template-body')
    this.templateCats = el('div', 'flow-template-cats')
    this.templateGrid = el('div', 'flow-template-grid')
    body.append(this.templateCats, this.templateGrid)

    const foot = el('div', 'flow-template-foot')
    this.templateHint = el('span', 'flow-template-hint', { text: '选择一个模板后点击应用' })
    this.templateApply = button('应用模板', 'flow-btn flow-template-apply', { type: 'button' })
    this.templateApply.disabled = true
    foot.append(this.templateHint, this.templateApply)
    panel.append(header, body, foot)
    modal.appendChild(panel)
    this.root.appendChild(modal)
    this.templateModal = modal

    closeBtn.addEventListener('click', () => this.closeTemplates())
    modal.addEventListener('click', (event) => {
      if (event.target === modal) this.closeTemplates()
    })
    this.templateSearch.addEventListener('input', () => {
      this.templateState.query = this.templateSearch.value || ''
      this.renderTemplateGrid()
    })
    this.templateSearch.addEventListener('keydown', (event) => event.stopPropagation())
    this.templateCats.addEventListener('click', (event) => {
      const item = event.target.closest('[data-cat]')
      if (!item) return
      this.templateState.category = item.dataset.cat
      this.renderTemplateGrid()
    })
    this.templateGrid.addEventListener('click', (event) => {
      const card = event.target.closest('[data-template]')
      if (!card) return
      this.templateState.selectedId = card.dataset.template
      this.renderTemplateGrid()
    })
    this.templateGrid.addEventListener('dblclick', (event) => {
      const card = event.target.closest('[data-template]')
      if (!card) return
      this.applyTemplate(card.dataset.template)
    })
    this.templateApply.addEventListener('click', () => {
      if (this.templateState.selectedId) this.applyTemplate(this.templateState.selectedId)
    })
  }

  openTemplates() {
    if (!this.templateModal) return
    this.templateOpen = true
    this.templateModal.hidden = false
    this.templateBtn?.classList.add('active')
    this.templateState.query = ''
    if (this.templateSearch) this.templateSearch.value = ''
    this.renderTemplateGrid()
    this.updateQuickAdd()
    setTimeout(() => this.templateSearch?.focus(), 20)
  }

  closeTemplates() {
    if (!this.templateModal) return
    this.templateOpen = false
    this.templateModal.hidden = true
    this.templateBtn?.classList.remove('active')
    this.updateQuickAdd()
  }

  renderTemplateGrid() {
    if (!this.templateCats || !this.templateGrid) return
    const { category, query, selectedId } = this.templateState
    this.templateCats.innerHTML = ''
    for (const cat of FLOW_TEMPLATE_CATEGORIES) {
      const active = cat.id === category
      const btn = button(cat.label, `flow-template-cat${active ? ' active' : ''}`, {
        type: 'button',
        'data-cat': cat.id
      })
      this.templateCats.appendChild(btn)
    }
    const needle = (query || '').trim().toLowerCase()
    const list = FLOW_TEMPLATES.filter((tpl) => {
      const catOk = category === 'all' || (tpl.category || []).includes(category)
      const queryOk = !needle || `${tpl.label} ${tpl.description}`.toLowerCase().includes(needle)
      return catOk && queryOk
    })
    this.templateGrid.innerHTML = ''
    if (!list.length) {
      this.templateGrid.appendChild(el('div', 'flow-template-empty', { text: '没有找到匹配的模板' }))
    }
    for (const tpl of list) {
      const card = button('', `flow-template-card${selectedId === tpl.id ? ' active' : ''}`, {
        type: 'button',
        'data-template': tpl.id,
        title: tpl.description
      })
      const preview = el('div', 'flow-template-preview', {
        html: flowToStaticSvg(tpl.graph())
      })
      const label = el('div', 'flow-template-name', { text: tpl.label })
      const desc = el('div', 'flow-template-desc', { text: tpl.description })
      card.append(preview, label, desc)
      this.templateGrid.appendChild(card)
    }
    const selected = FLOW_TEMPLATES.find((tpl) => tpl.id === selectedId)
    if (this.templateApply) this.templateApply.disabled = !selected
    if (this.templateHint) {
      const current = this.currentGraph()
      const warn = current && current.nodes.length > 3 ? ' · 应用后将替换当前画布内容' : ''
      this.templateHint.textContent = selected
        ? `已选择「${selected.label}」${warn}`
        : `选择一个模板后点击应用${warn}`
    }
  }

  applyTemplate(id) {
    if (!this.lf) return
    const template = FLOW_TEMPLATES.find((item) => item.id === id)
    if (!template) return
    const next = normalizeGraph(flowTemplateGraph(id))
    if (!next) return
    this.suppress = true
    try {
      this.lf.clearSelectElements?.()
      this.lf.render(graphToLogicFlow(next))
    } finally {
      setTimeout(() => {
        if (this.destroyed || !this.lf) return
        this.suppress = false
        this.resizeCanvas(false)
        this.fitView()
        this.updateStatus()
        this.updateHistoryButtons()
        this.pushGraph(next)
        this.updateQuickAdd()
      }, 60)
    }
    this.clearSelection()
    this.closeTemplates()
    this.flashStatus(`已应用模板：${template.label}`)
  }

  handleZoom(action) {
    if (!this.lf) return
    if (action === 'in') this.lf.zoom(true)
    else if (action === 'out') this.lf.zoom(false)
    else if (action === 'reset') this.lf.resetZoom()
    else if (action === 'fit') this.fitView()
    else if (action === 'full') this.toggleFullscreen()
    this.updateZoomLabel()
  }

  updateZoomLabel() {
    if (!this.zoomLabel || !this.lf) return
    try {
      const transform = this.lf.getTransform()
      const scale = Number(transform?.SCALE_X ?? transform?.SCALE_Y ?? 1)
      this.zoomLabel.textContent = `${Math.round(scale * 100)}%`
    } catch {
      this.zoomLabel.textContent = '100%'
    }
  }

  observeTheme() {
    if (typeof MutationObserver === 'undefined') return
    this.themeObserver = new MutationObserver(() => {
      if (this.destroyed || !this.lf) return
      this.applyTheme()
    })
    this.themeObserver.observe(document.documentElement, { attributes: true, attributeFilter: ['data-theme'] })
  }

  applyTheme() {
    if (!this.lf) return
    const mode = isDarkMode() ? 'dark' : 'light'
    try {
      this.lf.setTheme(graphTheme(mode), mode === 'dark' ? 'dark' : 'default')
    } catch {
      /* theme refresh is best effort */
    }
  }

  observeResize() {
    if (typeof ResizeObserver === 'undefined') return
    this.resizeObserver = new ResizeObserver(() => {
      if (this.destroyed || this.resizeFrame) return
      this.resizeFrame = requestAnimationFrame(() => {
        this.resizeFrame = 0
        if (this.destroyed || !this.lf) return
        this.resizeCanvas(false)
      })
    })
    this.resizeObserver.observe(this.stage)
  }

  resizeCanvas(fit = false) {
    if (!this.lf || !this.stage) return
    const w = Math.max(280, Math.round(this.stage.clientWidth))
    const h = Math.max(220, Math.round(this.stage.clientHeight))
    try {
      this.lf.resize(w, h)
      if (fit) this.lf.fitView(20, 20)
      this.updateZoomLabel()
      this.updateQuickAdd()
    } catch {
      /* ignore resize races */
    }
  }

  fitView() {
    if (!this.lf) return
    try {
      this.lf.fitView(16, 16)
      this.updateZoomLabel()
      this.updateQuickAdd()
      this.rescheduleUpdateZoom()
    } catch {
      /* ignore */
    }
  }

  rescheduleUpdateZoom() {
    clearTimeout(this.zoomTimer)
    this.zoomTimer = setTimeout(() => this.updateZoomLabel(), 60)
  }

  toggleMiniMap() {
    const mini = this.lf?.extension?.miniMap
    if (!mini) return
    if (this.miniMapVisible) {
      mini.hide?.()
      this.miniMapVisible = false
      this.miniMapBtn?.classList.remove('active')
    } else {
      mini.show?.(undefined, undefined)
      this.miniMapVisible = true
      this.miniMapBtn?.classList.add('active')
    }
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
      document.body.classList.add('flow-fullscreen-open')
      if (!this.fullscreenKeyHandler) {
        this.fullscreenKeyHandler = (event) => {
          if (!this.fullscreen || this.templateOpen || this.historyOpen) return
          if (event.target.closest?.('input, textarea, select, [contenteditable="true"], .lf-text-input, .lf-edge-text-input')) return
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
      document.body.classList.remove('flow-fullscreen-open')
      if (this.fullscreenKeyHandler) {
        window.removeEventListener('keydown', this.fullscreenKeyHandler, true)
        this.fullscreenKeyHandler = null
      }
      if (this.homeParent) {
        const nextSibling = this.homeNext && this.homeNext.parentNode === this.homeParent ? this.homeNext : null
        this.homeParent.insertBefore(this.root, nextSibling)
      }
    }
    this.fullscreenBtn?.classList.toggle('active', this.fullscreen)
    if (this.fullscreenBtn) this.fullscreenBtn.title = this.fullscreen ? '退出最大化' : '最大化编辑'
    setTimeout(() => {
      if (this.destroyed || !this.lf) return
      this.resizeCanvas(false)
      this.fitView()
      this.updateQuickAdd()
    }, 80)
  }

  addNode(type) {
    if (!this.editable || !this.lf) return
    const current = this.currentGraph()
    if (current.nodes.length >= MAX_NODES) {
      this.flashStatus(`节点数量已达上限 ${MAX_NODES}`)
      return
    }
    const rect = this.stage.getBoundingClientRect()
    let point = { x: 300, y: 160 }
    try {
      const pos = this.lf.getPointByClient(rect.left + rect.width / 2, rect.top + rect.height / 2)
      if (pos?.canvasOverlayPosition) point = pos.canvasOverlayPosition
    } catch {
      /* fallback */
    }
    const offset = (current.nodes.length % 5) * 16
    const node = createFlowNode(type, Math.round(point.x + offset), Math.round(point.y + offset))
    const data = graphToLogicFlow({ version: 1, nodes: [node], edges: [] }).nodes[0]
    try {
      this.lf.clearSelectElements?.()
      const model = this.lf.addNode(data)
      const id = model?.id || node.id
      this.lf.graphModel?.selectNodeById?.(id)
      this.selected = { type: 'node', id }
      this.updateInspector()
      this.updateQuickAdd()
      this.updateStatus()
      this.scheduleSync()
    } catch {
      /* ignore add race */
    }
  }

  quickAdd(direction) {
    if (!this.editable || !this.lf || !this.selected || this.selected.type !== 'node') return
    const current = this.currentGraph()
    if (current.nodes.length >= MAX_NODES) {
      this.flashStatus(`节点数量已达上限 ${MAX_NODES}`)
      return
    }
    const source = current.nodes.find((node) => node.id === this.selected.id)
    if (!source) return
    let sourceModel = null
    try {
      sourceModel = this.lf.getNodeModelById?.(source.id)
    } catch {
      sourceModel = null
    }
    const sourceWidth = Number(sourceModel?.width ?? source.width) || 160
    const sourceHeight = Number(sourceModel?.height ?? source.height) || 52
    const type = source.type || 'process'
    const meta = nodeMeta(type)
    const nodeW = Number(meta.width) || 160
    const nodeH = Number(meta.height) || 52
    const gap = 76
    let x = source.x
    let y = source.y
    if (direction === 'top') y = source.y - sourceHeight / 2 - gap - nodeH / 2
    else if (direction === 'bottom') y = source.y + sourceHeight / 2 + gap + nodeH / 2
    else if (direction === 'left') x = source.x - sourceWidth / 2 - gap - nodeW / 2
    else x = source.x + sourceWidth / 2 + gap + nodeW / 2
    const node = createFlowNode(type, Math.round(x), Math.round(y))
    const nodeData = graphToLogicFlow({ version: 1, nodes: [node], edges: [] }).nodes[0]
    try {
      this.lf.clearSelectElements?.()
      const model = this.lf.addNode(nodeData)
      const newId = model?.id || node.id
      const edge = createFlowEdge(source.id, newId, { type: 'polyline' })
      this.lf.addEdge({
        id: edge.id,
        type: edge.type,
        sourceNodeId: source.id,
        targetNodeId: newId,
        text: '',
        properties: { style: {}, textStyle: {} }
      })
      this.selected = { type: 'node', id: newId }
      this.lf.graphModel?.selectNodeById?.(newId)
      this.updateInspector()
      this.updateQuickAdd()
      this.updateStatus()
      this.scheduleSync()
      setTimeout(() => {
        if (this.destroyed || !this.lf || !this.selected || this.selected.id !== newId) return
        try {
          this.lf.editText(newId)
          setTimeout(() => {
            if (this.destroyed || !this.root) return
            const input = this.root.querySelector('.lf-text-input')
            if (!input) return
            const range = document.createRange()
            range.selectNodeContents(input)
            const sel = window.getSelection()
            sel?.removeAllRanges()
            sel?.addRange(range)
          }, 25)
        } catch {
          /* text edit is best effort */
        }
      }, 40)
    } catch (error) {
      console.warn('[flow] quick add failed', error)
      this.flashStatus('新增节点失败')
    }
  }

  updateQuickAdd() {
    if (!this.quickLayer) return
    if (!this.editable || this.templateOpen || !this.lf || !this.selected || this.selected.type !== 'node') {
      this.quickLayer.hidden = true
      return
    }
    let model = null
    try {
      model = this.lf.getNodeModelById?.(this.selected.id)
    } catch {
      model = null
    }
    if (!model) {
      this.quickLayer.hidden = true
      return
    }
    let transformModel = null
    try {
      transformModel = this.lf.graphModel?.transformModel
    } catch {
      transformModel = null
    }
    const toHtml = (point) => {
      try {
        if (transformModel?.CanvasPointToHtmlPoint) {
          const converted = transformModel.CanvasPointToHtmlPoint(point)
          return [Number(converted?.[0] ?? 0), Number(converted?.[1] ?? 0)]
        }
      } catch {
        /* fallback below */
      }
      const t = this.lf.getTransform?.() || {}
      const sx = Number(t.SCALE_X ?? t.SCALE_Y ?? 1) || 1
      return [point[0] * sx + Number(t.TRANSLATE_X || 0), point[1] * sx + Number(t.TRANSLATE_Y || 0)]
    }
    const x = Number(model.x) || 0
    const y = Number(model.y) || 0
    const w = Number(model.width) || 160
    const h = Number(model.height) || 52
    const points = {
      top: [x, y - h / 2],
      right: [x + w / 2, y],
      bottom: [x, y + h / 2],
      left: [x - w / 2, y]
    }
    const outward = 17
    for (const dir of ['top', 'right', 'bottom', 'left']) {
      let [px, py] = toHtml(points[dir])
      if (dir === 'top') py -= outward
      else if (dir === 'bottom') py += outward
      else if (dir === 'left') px -= outward
      else px += outward
      const btn = this.quickLayer.querySelector(`[data-dir="${dir}"]`)
      if (!btn) continue
      btn.style.left = `${Math.round(px)}px`
      btn.style.top = `${Math.round(py)}px`
    }
    this.quickLayer.hidden = false
  }

  selectElement(type, id) {
    this.selected = id ? { type, id } : null
    this.updateInspector()
    this.updateQuickAdd()
  }

  clearSelection() {
    if (!this.selected) return
    this.selected = null
    this.updateInspector()
    this.updateQuickAdd()
  }

  updateInspector() {
    if (!this.inspector) return
    if (!this.selected) {
      this.inspector.hidden = true
      return
    }
    const model = this.selected.type === 'node'
      ? this.lf?.getNodeModelById?.(this.selected.id)
      : this.lf?.getEdgeModelById?.(this.selected.id)
    if (!model) {
      this.selected = null
      this.inspector.hidden = true
      return
    }
    const value = typeof model.text === 'object' ? model.text?.value || '' : model.text || ''
    this.inspector.hidden = false
    this.inspectorLabel.textContent = this.selected.type === 'node' ? '节点' : '连线'
    this.inspectorInput.value = value
    this.inspectorInput.placeholder = this.selected.type === 'node' ? '输入节点文字' : '输入连线标签，如：是 / 否'
    if (this.inspectorType) {
      this.inspectorType.hidden = this.selected.type !== 'edge'
      this.inspectorType.value = model.type || 'polyline'
    }
    if (this.inspectorDash) {
      const dashed = !!model.properties?.style?.strokeDasharray
      this.inspectorDash.classList.toggle('active', dashed)
    }
    this.renderSwatches()
  }

  toggleDash() {
    if (!this.selected || !this.lf) return
    const id = this.selected.id
    const model = this.selected.type === 'node'
      ? this.lf.getNodeModelById?.(id)
      : this.lf.getEdgeModelById?.(id)
    if (!model) return
    const current = model.properties?.style || {}
    const dashed = !current.strokeDasharray
    const style = { ...current, strokeDasharray: dashed ? '6,4' : '' }
    try {
      model.setProperties({ style })
    } catch {
      /* ignore style race */
    }
    this.inspectorDash.classList.toggle('active', dashed)
    this.scheduleSync()
  }

  renderSwatches() {
    if (!this.inspectorSwatches) return
    this.inspectorSwatches.innerHTML = ''
    for (const preset of FLOW_COLOR_PRESETS) {
      const btn = button('', 'flow-swatch', {
        title: preset.name,
        'aria-label': preset.name,
        'data-preset': preset.name
      })
      if (preset.fill) btn.style.background = preset.fill
      else btn.classList.add('flow-swatch-default')
      if (preset.stroke) btn.style.borderColor = preset.stroke
      else btn.style.borderColor = 'var(--line-strong)'
      if (this.selected?.type === 'edge' && preset.stroke) {
        btn.style.background = preset.stroke
      }
      this.inspectorSwatches.appendChild(btn)
    }
  }

  applyPreset(preset) {
    if (!this.selected || !preset) return
    const id = this.selected.id
    const node = this.selected.type === 'node'
    const model = node ? this.lf?.getNodeModelById?.(id) : this.lf?.getEdgeModelById?.(id)
    if (!model) return
    const current = model.properties?.style || {}
    if (node) {
      const style = { ...current, fill: preset.fill || '', stroke: preset.stroke || '', color: preset.color || '' }
      const textStyle = { ...(model.properties?.textStyle || {}), color: preset.color || '' }
      try {
        model.setProperties({ style, textStyle })
      } catch {
        /* ignore style race */
      }
    } else {
      const stroke = preset.stroke || preset.color || ''
      const style = { ...current, stroke, color: preset.color || '' }
      const textStyle = { ...(model.properties?.textStyle || {}), color: preset.color || '' }
      try {
        model.setProperties({ style, textStyle })
      } catch {
        /* ignore style race */
      }
    }
    this.updateInspector()
    this.scheduleSync()
  }

  deleteSelection() {
    if (!this.selected || !this.lf) return
    const id = this.selected.id
    try {
      this.lf.deleteElement(id)
    } catch {
      /* ignore */
    }
    this.clearSelection()
    this.scheduleSync()
  }

  runAutoLayout() {
    if (!this.lf) return
    const next = autoLayout(this.currentGraph())
    this.suppress = true
    try {
      this.lf.clearSelectElements?.()
      this.lf.render(graphToLogicFlow(next))
    } finally {
      setTimeout(() => {
        if (this.destroyed || !this.lf) return
        this.suppress = false
        this.fitView()
        this.updateStatus()
        this.updateHistoryButtons()
        this.pushGraph(next)
        this.updateQuickAdd()
      }, 60)
      this.clearSelection()
    }
  }

  async exportImage(fileType = 'png') {
    if (!this.lf || typeof this.lf.getSnapshotBlob !== 'function') return
    try {
      this.flashStatus('正在导出…')
      const bg = isDarkMode() ? '#11141d' : '#ffffff'
      const res = await this.lf.getSnapshotBlob(bg, fileType, { padding: 32 })
      let data = res?.data ?? res
      let href = ''
      let revoke = false
      if (typeof data === 'string') {
        if (data.startsWith('data:') || data.startsWith('blob:')) href = data
        else if (data.trimStart().startsWith('<svg')) {
          const blob = new Blob([data], { type: 'image/svg+xml;charset=utf-8' })
          href = URL.createObjectURL(blob)
          revoke = true
        } else {
          href = `data:image/${fileType};base64,${data}`
        }
      } else if (data instanceof Blob) {
        href = URL.createObjectURL(data)
        revoke = true
      }
      if (!href) throw new Error('empty snapshot')
      const link = document.createElement('a')
      link.href = href
      link.download = `流程图-${new Date().toISOString().slice(0, 19).replace(/[:T]/g, '-')}.${fileType}`
      document.body.appendChild(link)
      link.click()
      link.remove()
      if (revoke) setTimeout(() => URL.revokeObjectURL(href), 1200)
      this.flashStatus('已导出')
    } catch (error) {
      console.warn('[flow] export failed', error)
      this.flashStatus('导出失败')
    }
  }

  currentGraph() {
    if (!this.lf) return cloneFlowGraph(this.graph)
    try {
      const raw = this.lf.getGraphRawData()
      return logicFlowToGraph(raw)
    } catch {
      return cloneFlowGraph(this.graph)
    }
  }

  scheduleSync() {
    if (!this.editable || this.suppress || this.destroyed) return
    clearTimeout(this.syncTimer)
    this.syncTimer = setTimeout(() => {
      if (this.destroyed || this.suppress) return
      this.pushGraph(this.currentGraph())
      this.updateStatus()
      this.updateZoomLabel()
    }, 360)
  }

  flushSync() {
    if (!this.editable || this.suppress || this.destroyed) return
    clearTimeout(this.syncTimer)
    this.pushGraph(this.currentGraph())
    this.updateStatus()
  }

  pushGraph(graph) {
    const normalized = normalizeGraph(graph) || this.graph
    const serialized = serializeFlow(normalized)
    this.graph = normalized
    if (serialized === this.lastSerialized) return
    this.history.push({ state: this.lastSerialized, at: Date.now() })
    if (this.history.length > 30) this.history.shift()
    this.future = []
    this.lastSerialized = serialized
    this.persistHistory()
    this.updateHistoryButtons()
    if (this.historyOpen) this.renderHistoryList()
    this.onChange?.(cloneFlowGraph(normalized))
  }

  persistHistory() {
    if (!this.historyKey) return
    try {
      const payload = {
        current: this.lastSerialized,
        past: this.history.slice(-30),
        future: this.future.slice(-30)
      }
      localStorage.setItem(this.historyKey, JSON.stringify(payload))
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
          .filter((entry) => entry && typeof entry.state === 'string' && normalizeGraph(entry.state))
          .map((entry) => ({ state: entry.state, at: Number(entry.at) || Date.now() }))
          .slice(-30)
      this.history = clean(data.past)
      this.future = clean(data.future)
    } catch {
      /* ignore invalid persisted history */
    }
  }

  restoreSnapshot(state) {
    const normalized = normalizeGraph(state)
    if (!normalized) return false
    this.graph = normalized
    this.lastSerialized = serializeFlow(normalized)
    if (this.lf) {
      this.suppress = true
      try {
        this.lf.clearSelectElements?.()
        this.lf.render(graphToLogicFlow(normalized))
        this.clearSelection()
      } finally {
        setTimeout(() => {
          if (this.destroyed || !this.lf) return
          this.suppress = false
          this.resizeCanvas(false)
          this.fitView()
          this.updateStatus()
          this.updateHistoryButtons()
          this.updateQuickAdd()
        }, 60)
      }
    }
    this.persistHistory()
    this.updateHistoryButtons()
    this.onChange?.(cloneFlowGraph(normalized))
    return true
  }

  undo() {
    if (!this.history.length) return
    const entry = this.history.pop()
    this.future.push({ state: this.lastSerialized, at: Date.now() })
    if (this.future.length > 30) this.future.shift()
    this.restoreSnapshot(entry.state)
  }

  redo() {
    if (!this.future.length) return
    const entry = this.future.pop()
    this.history.push({ state: this.lastSerialized, at: Date.now() })
    if (this.history.length > 30) this.history.shift()
    this.restoreSnapshot(entry.state)
  }

  rollbackTo(state) {
    if (!state || state === this.lastSerialized) return
    const all = [...this.history, { state: this.lastSerialized, at: Date.now() }]
    const index = all.findIndex((entry) => entry.state === state)
    if (index < 0) return
    this.future = all.slice(index + 1).reverse()
    this.history = all.slice(0, index)
    this.restoreSnapshot(state)
    this.closeHistory()
    this.flashStatus('已回滚到历史版本')
  }

  buildHistoryModal() {
    const modal = el('div', 'flow-template-modal flow-history-modal')
    modal.hidden = true
    const panel = el('div', 'flow-template-panel flow-history-panel')
    const header = el('div', 'flow-template-head')
    const title = el('b', 'flow-template-title', { text: '历史回滚' })
    const closeBtn = button(svgIcon('close'), 'flow-btn flow-template-close', { title: '关闭历史记录', 'aria-label': '关闭历史记录' })
    header.append(title, el('div', 'flow-template-search'), closeBtn)
    this.historyList = el('div', 'flow-history-list')
    const foot = el('div', 'flow-template-foot')
    foot.append(el('span', 'flow-template-hint', { text: '回滚后可继续撤销或重做；本地最多保留 30 个历史版本' }))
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
    if (this.templateOpen) this.closeTemplates()
    if (!this.historyModal) this.buildHistoryModal()
    this.historyOpen = true
    this.historyModal.hidden = false
    this.historyBtn?.classList.add('active')
    this.renderHistoryList()
    this.updateQuickAdd()
  }

  closeHistory() {
    if (!this.historyModal) return
    this.historyOpen = false
    this.historyModal.hidden = true
    this.historyBtn?.classList.remove('active')
    this.updateQuickAdd()
  }

  renderHistoryList() {
    if (!this.historyList) return
    this.historyList.innerHTML = ''
    const current = this.graph || { nodes: [], edges: [] }
    const currentRow = el('div', 'flow-history-item is-current')
    const currentMain = el('div', 'flow-history-main')
    currentMain.append(el('b', '', { text: '当前版本' }))
    currentMain.append(el('small', '', { text: `${current.nodes?.length || 0} 个节点 · ${current.edges?.length || 0} 条连线` }))
    currentRow.append(el('span', 'flow-history-dot'), currentMain, el('span', 'flow-history-tag', { text: '当前' }))
    this.historyList.appendChild(currentRow)
    const entries = this.history.map((entry, index) => ({ ...entry, index })).reverse()
    if (!entries.length) {
      this.historyList.appendChild(el('div', 'flow-history-empty', { text: '暂无更早的历史版本，编辑后会自动记录' }))
      return
    }
    for (const entry of entries) {
      const graph = normalizeGraph(entry.state) || { nodes: [], edges: [] }
      const time = new Date(entry.at || Date.now()).toLocaleTimeString('zh-CN', { hour: '2-digit', minute: '2-digit', second: '2-digit', hour12: false })
      const row = button('', 'flow-history-item', { type: 'button', 'data-history-index': String(entry.index), title: '点击回滚到此版本' })
      const main = el('div', 'flow-history-main')
      main.append(el('b', '', { text: `${this.history.length - entry.index} 步前` }))
      main.append(el('small', '', { text: `${time} · ${graph.nodes?.length || 0} 个节点 · ${graph.edges?.length || 0} 条连线` }))
      row.append(el('span', 'flow-history-dot'), main, el('span', 'flow-history-tag', { text: '回滚' }))
      this.historyList.appendChild(row)
    }
  }

  setGraph(graph, { editable } = {}) {
    if (this.destroyed) return
    const normalized = normalizeGraph(graph)
    if (!normalized) return
    if (typeof editable === 'boolean' && editable !== this.editable) {
      this.editable = editable
      this.root?.classList.toggle('is-edit', editable)
      this.root?.classList.toggle('is-read', !editable)
      try {
        this.lf?.updateEditConfig({ isSilentMode: !editable, history: false, nodeTextEdit: editable, edgeTextEdit: editable })
      } catch {
        /* ignore */
      }
    }
    const serialized = serializeFlow(normalized)
    if (serialized === this.lastSerialized) return
    this.graph = normalized
    this.lastSerialized = serialized
    this.history = []
    this.future = []
    this.persistHistory()
    if (!this.lf) return
    this.suppress = true
    try {
      this.lf.render(graphToLogicFlow(normalized))
      this.clearSelection()
    } finally {
      setTimeout(() => {
        if (this.destroyed || !this.lf) return
        this.suppress = false
        this.resizeCanvas(false)
        this.updateStatus()
        this.updateHistoryButtons()
        this.updateQuickAdd()
      }, 50)
    }
  }

  updateStatus() {
    if (!this.status) return
    const graph = this.graph || { nodes: [], edges: [] }
    const hint = this.editable ? ' · 悬停节点边缘拖出连线 · 双击编辑文字' : ''
    this.status.textContent = `${graph.nodes?.length || 0} 个节点 · ${graph.edges?.length || 0} 条连线${hint}`
  }

  flashStatus(text) {
    if (!this.status) return
    if (this._statusBefore === undefined) this._statusBefore = this.status.textContent
    this.status.textContent = text
    clearTimeout(this.statusTimer)
    this.statusTimer = setTimeout(() => {
      this._statusBefore = undefined
      this.updateStatus()
    }, 1600)
  }

  updateHistoryButtons() {
    if (this.undoBtn) this.undoBtn.disabled = !this.history.length
    if (this.redoBtn) this.redoBtn.disabled = !this.future.length
  }

  destroy() {
    if (this.destroyed) return
    this.destroyed = true
    clearTimeout(this.syncTimer)
    clearTimeout(this.textTimer)
    clearTimeout(this.statusTimer)
    clearTimeout(this.zoomTimer)
    if (this.resizeFrame) cancelAnimationFrame(this.resizeFrame)
    this.resizeObserver?.disconnect()
    this.themeObserver?.disconnect()
    if (this.fullscreenKeyHandler) {
      window.removeEventListener('keydown', this.fullscreenKeyHandler, true)
      this.fullscreenKeyHandler = null
    }
    if (this.fullscreen) document.body.classList.remove('flow-fullscreen-open')
    try {
      this.lf?.destroy?.()
    } catch {
      /* ignore */
    }
    this.lf = null
    this.root?.remove()
    this.root = null
  }
}
