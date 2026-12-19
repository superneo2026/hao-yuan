export const FLOW_VERSION = 1

export const FLOW_NODE_TYPES = [
  { type: 'start', label: '开始', defaultText: '开始', width: 112, height: 44, group: 'flow' },
  { type: 'process', label: '处理', defaultText: '处理步骤', width: 160, height: 52, group: 'flow' },
  { type: 'decision', label: '判断', defaultText: '条件判断', width: 152, height: 86, group: 'flow' },
  { type: 'io', label: '输入/输出', defaultText: '输入 / 输出', width: 160, height: 52, group: 'flow' },
  { type: 'document', label: '文档', defaultText: '文档', width: 156, height: 60, group: 'flow' },
  { type: 'multidoc', label: '多文档', defaultText: '多文档', width: 156, height: 66, group: 'flow' },
  { type: 'database', label: '数据库', defaultText: '数据库', width: 140, height: 64, group: 'flow' },
  { type: 'preparation', label: '准备', defaultText: '准备步骤', width: 156, height: 58, group: 'flow' },
  { type: 'manual', label: '人工操作', defaultText: '人工操作', width: 156, height: 54, group: 'flow' },
  { type: 'manualinput', label: '手动输入', defaultText: '手动输入', width: 156, height: 54, group: 'flow' },
  { type: 'delay', label: '延迟', defaultText: '延迟等待', width: 156, height: 54, group: 'flow' },
  { type: 'offpage', label: '跨页连接', defaultText: '跨页连接', width: 120, height: 62, group: 'flow' },
  { type: 'connector', label: '连接点', defaultText: 'A', width: 56, height: 56, group: 'flow' },
  { type: 'subprocess', label: '子流程', defaultText: '子流程', width: 160, height: 56, group: 'flow' },
  { type: 'note', label: '备注', defaultText: '备注说明', width: 156, height: 64, group: 'flow' },
  { type: 'end', label: '结束', defaultText: '结束', width: 112, height: 44, group: 'flow' }
]

const NODE_META = new Map(FLOW_NODE_TYPES.map((item) => [item.type, item]))
const NODE_ALIAS = {
  rect: 'process',
  rectangle: 'process',
  rounded: 'process',
  diamond: 'decision',
  circle: 'start',
  ellipse: 'start',
  pill: 'start',
  html: 'process',
  text: 'note',
  comment: 'note',
  data: 'io',
  hexagon: 'preparation',
  trapezoid: 'manual',
  predefined: 'subprocess',
  terminator: 'start',
  documentdata: 'document'
}
const EDGE_TYPES = new Set(['line', 'polyline', 'bezier'])
const NODE_STYLE_KEYS = ['fill', 'stroke', 'strokeWidth', 'strokeDasharray', 'color', 'fontSize', 'fontWeight', 'radius', 'opacity']
const EDGE_STYLE_KEYS = ['stroke', 'strokeWidth', 'strokeDasharray', 'color', 'fontSize', 'fontWeight', 'opacity']
const TEXT_STYLE_KEYS = ['color', 'fontSize', 'fontWeight', 'fontFamily', 'lineHeight']
const COLOR_KEYS = ['fill', 'stroke', 'color']

let seq = 0

function nextId(prefix) {
  seq += 1
  return `${prefix}_${Date.now().toString(36)}${seq.toString(36)}`
}

function num(value, fallback) {
  const n = Number(value)
  return Number.isFinite(n) ? n : fallback
}

function textOf(value) {
  if (value && typeof value === 'object') return String(value.value ?? value.text ?? '')
  return String(value ?? '')
}

function pickStyle(style, keys) {
  const out = {}
  if (!style || typeof style !== 'object') return out
  for (const key of keys) {
    if (style[key] === undefined || style[key] === null || style[key] === '') continue
    out[key] = style[key]
  }
  return out
}

function cleanNodeStyle(style) {
  const out = pickStyle(style, NODE_STYLE_KEYS)
  for (const key of COLOR_KEYS) {
    if (typeof out[key] === 'string' && !/^#[0-9a-f]{3,8}$/i.test(out[key]) && !/^rgba?\(/i.test(out[key])) {
      delete out[key]
    }
  }
  return out
}

function cleanEdgeStyle(style) {
  const out = pickStyle(style, EDGE_STYLE_KEYS)
  for (const key of COLOR_KEYS) {
    if (typeof out[key] === 'string' && !/^#[0-9a-f]{3,8}$/i.test(out[key]) && !/^rgba?\(/i.test(out[key])) {
      delete out[key]
    }
  }
  return out
}

function cleanTextStyle(style) {
  return pickStyle(style, TEXT_STYLE_KEYS)
}

export function nodeMeta(type) {
  return NODE_META.get(type) || NODE_META.get('process')
}

export function isFlowNodeType(type) {
  return NODE_META.has(type)
}

export function createFlowNode(type = 'process', x = 200, y = 120, attrs = {}) {
  const kind = isFlowNodeType(type) ? type : 'process'
  const meta = nodeMeta(kind)
  return normalizeNode({
    id: attrs.id || nextId('n'),
    type: kind,
    x,
    y,
    text: attrs.text ?? meta.defaultText,
    width: attrs.width ?? meta.width,
    height: attrs.height ?? meta.height,
    style: attrs.style,
    textStyle: attrs.textStyle
  }, 0)
}

export function createFlowEdge(sourceNodeId, targetNodeId, attrs = {}) {
  return normalizeEdge({
    id: attrs.id || nextId('e'),
    type: EDGE_TYPES.has(attrs.type) ? attrs.type : 'polyline',
    sourceNodeId,
    targetNodeId,
    text: attrs.text ?? '',
    style: attrs.style,
    textStyle: attrs.textStyle
  }, 0)
}

function normalizeNode(raw, index) {
  const source = raw && typeof raw === 'object' ? raw : {}
  const props = source.properties && typeof source.properties === 'object' ? source.properties : {}
  let type = String(source.type || 'process')
  if (NODE_ALIAS[type]) type = NODE_ALIAS[type]
  if (!isFlowNodeType(type)) type = 'process'
  const meta = nodeMeta(type)
  const diamondWidth = type === 'decision' && props.rx != null ? num(props.rx, 0) * 2 : 0
  const diamondHeight = type === 'decision' && props.ry != null ? num(props.ry, 0) * 2 : 0
  const width = Math.max(40, diamondWidth || num(source.width ?? props.width, meta.width))
  const height = Math.max(32, diamondHeight || num(source.height ?? props.height, meta.height))
  return {
    id: String(source.id || nextId('n')),
    type,
    x: Math.round(num(source.x, 160 + index * 40)),
    y: Math.round(num(source.y, 100 + index * 30)),
    text: textOf(source.text),
    width: Math.round(width),
    height: Math.round(height),
    style: cleanNodeStyle(source.style || props.style),
    textStyle: cleanTextStyle(source.textStyle || props.textStyle)
  }
}

function normalizeEdge(raw, index) {
  const source = raw && typeof raw === 'object' ? raw : {}
  const props = source.properties && typeof source.properties === 'object' ? source.properties : {}
  const type = EDGE_TYPES.has(source.type) ? source.type : 'polyline'
  return {
    id: String(source.id || nextId('e')),
    type,
    sourceNodeId: String(source.sourceNodeId ?? source.source ?? source.sourceId ?? ''),
    targetNodeId: String(source.targetNodeId ?? source.target ?? source.targetId ?? ''),
    text: textOf(source.text),
    style: cleanEdgeStyle(source.style || props.style),
    textStyle: cleanTextStyle(source.textStyle || props.textStyle)
  }
}

function normalizeViewport(raw) {
  if (!raw || typeof raw !== 'object') return null
  const zoom = num(raw.zoom, 0)
  const x = num(raw.x, 0)
  const y = num(raw.y, 0)
  if (zoom <= 0) return null
  return { zoom, x, y }
}

export function normalizeGraph(input) {
  let data = input
  if (typeof data === 'string') {
    try {
      data = JSON.parse(data)
    } catch {
      data = null
    }
  }
  if (!data || typeof data !== 'object') return null
  const rawNodes = Array.isArray(data.nodes) ? data.nodes : []
  if (!rawNodes.length && !Array.isArray(data.edges)) return null
  const nodes = []
  const ids = new Set()
  rawNodes.forEach((raw, index) => {
    const node = normalizeNode(raw, index)
    let id = node.id
    while (ids.has(id)) {
      id = nextId('n')
      node.id = id
    }
    ids.add(node.id)
    nodes.push(node)
  })
  const edges = []
  const edgeIds = new Set()
  ;(Array.isArray(data.edges) ? data.edges : []).forEach((raw, index) => {
    const edge = normalizeEdge(raw, index)
    if (!ids.has(edge.sourceNodeId) || !ids.has(edge.targetNodeId)) return
    if (edge.sourceNodeId === edge.targetNodeId) return
    while (edgeIds.has(edge.id)) edge.id = nextId('e')
    edgeIds.add(edge.id)
    edges.push(edge)
  })
  const graph = { version: FLOW_VERSION, nodes, edges }
  const viewport = normalizeViewport(data.viewport)
  if (viewport) graph.viewport = viewport
  return graph
}

export function emptyFlowGraph() {
  return { version: FLOW_VERSION, nodes: [], edges: [] }
}

export function defaultFlowGraph() {
  const start = createFlowNode('start', 280, 64, { id: 'n_start', text: '开始' })
  const process = createFlowNode('process', 280, 176, { id: 'n_process', text: '处理步骤' })
  const end = createFlowNode('end', 280, 292, { id: 'n_end', text: '结束' })
  return {
    version: FLOW_VERSION,
    nodes: [start, process, end],
    edges: [
      createFlowEdge(start.id, process.id, { id: 'e_start_process' }),
      createFlowEdge(process.id, end.id, { id: 'e_process_end' })
    ]
  }
}

export function cloneFlowGraph(graph) {
  return normalizeGraph(JSON.parse(JSON.stringify(graph || emptyFlowGraph()))) || emptyFlowGraph()
}

export function graphToLogicFlow(graph) {
  const normalized = normalizeGraph(graph) || emptyFlowGraph()
  return {
    nodes: normalized.nodes.map((node) => ({
      id: node.id,
      type: node.type,
      x: node.x,
      y: node.y,
      text: node.text,
      properties: {
        width: node.width,
        height: node.height,
        style: node.style || {},
        textStyle: node.textStyle || {}
      }
    })),
    edges: normalized.edges.map((edge) => ({
      id: edge.id,
      type: edge.type,
      sourceNodeId: edge.sourceNodeId,
      targetNodeId: edge.targetNodeId,
      text: edge.text,
      properties: {
        style: edge.style || {},
        textStyle: edge.textStyle || {}
      }
    }))
  }
}

export function logicFlowToGraph(raw) {
  const data = raw && typeof raw === 'object' ? raw : {}
  const nodes = (data.nodes || []).map((node) => normalizeNode(node, 0))
  const edges = (data.edges || []).map((edge) => normalizeEdge(edge, 0))
  const graph = { version: FLOW_VERSION, nodes, edges }
  return graph
}

export function serializeFlow(graph) {
  const normalized = normalizeGraph(graph)
  if (!normalized) return JSON.stringify(emptyFlowGraph())
  return JSON.stringify(normalized)
}

export function flowPlainText(graph) {
  const normalized = normalizeGraph(graph)
  if (!normalized) return ''
  const labelOf = new Map()
  const parts = ['【流程图】', '节点：']
  if (!normalized.nodes.length) parts.push('- （无节点）')
  for (const node of normalized.nodes) {
    const label = node.text || '未命名节点'
    labelOf.set(node.id, label)
    const meta = nodeMeta(node.type)
    parts.push(`- ${label}（类型：${meta.label}）`)
  }
  parts.push('连线：')
  if (!normalized.edges.length) parts.push('- （无连线）')
  for (const edge of normalized.edges) {
    const from = labelOf.get(edge.sourceNodeId) || edge.sourceNodeId
    const to = labelOf.get(edge.targetNodeId) || edge.targetNodeId
    parts.push(edge.text ? `- ${from} --[${edge.text}]--> ${to}` : `- ${from} --> ${to}`)
  }
  return parts.join('\n')
}

export function flowNodeCount(graph) {
  const normalized = normalizeGraph(graph)
  return normalized ? normalized.nodes.length : 0
}

export function addNodeToGraph(graph, type, point = null, attrs = {}) {
  const next = cloneFlowGraph(graph || emptyFlowGraph())
  const meta = nodeMeta(type)
  let x = num(point?.x, 280)
  let y = num(point?.y, 180)
  if (!point) {
    const index = next.nodes.length
    x = 280 + (index % 3) * 40
    y = 120 + (index % 5) * 32
  }
  const node = createFlowNode(type, x, y, { text: attrs.text ?? meta.defaultText })
  next.nodes.push(node)
  return { graph: next, node }
}

export const FLOW_COLOR_PRESETS = [
  { name: '默认', fill: '', stroke: '', color: '' },
  { name: '品牌紫', fill: '#eeeaff', stroke: '#5f54e8', color: '#2f2890' },
  { name: '天蓝', fill: '#eaf4ff', stroke: '#2581e8', color: '#164a86' },
  { name: '青蓝', fill: '#e6f7fb', stroke: '#0ea5c9', color: '#0b5f76' },
  { name: '绿色', fill: '#e7f8f0', stroke: '#0e9d6d', color: '#086746' },
  { name: '黄色', fill: '#fff6df', stroke: '#d99a06', color: '#7a5200' },
  { name: '橙色', fill: '#fff4e0', stroke: '#d97706', color: '#8a4b00' },
  { name: '红色', fill: '#fdecec', stroke: '#e5484d', color: '#9b1c20' },
  { name: '粉色', fill: '#fdeaf4', stroke: '#d6409f', color: '#8a1b60' },
  { name: '灰色', fill: '#f3f5f9', stroke: '#9aa4b5', color: '#4b5563' }
]
