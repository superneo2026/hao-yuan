export const MINDMAP_VERSION = 1

export const MINDMAP_DIRECTIONS = [
  { id: 'right', label: '向右思维导图' },
  { id: 'tree', label: '向下组织架构' }
]

export const MINDMAP_COLORS = [
  { name: '默认蓝', value: '' },
  { name: '品牌紫', value: '#5f54e8' },
  { name: '天蓝', value: '#2581e8' },
  { name: '青色', value: '#0ea5a5' },
  { name: '绿色', value: '#0e9d6d' },
  { name: '黄色', value: '#d99a06' },
  { name: '橙色', value: '#e8730c' },
  { name: '红色', value: '#e5484d' },
  { name: '粉色', value: '#d6409f' },
  { name: '灰色', value: '#7b879c' }
]

export const MINDMAP_DEFAULT_COLOR = '#3370ff'

let seq = 0

function nextId() {
  seq += 1
  return `mm_${Date.now().toString(36)}${seq.toString(36)}`
}

function cleanColor(value) {
  const raw = String(value || '').trim()
  if (/^#[0-9a-f]{3,8}$/i.test(raw) || /^rgba?\(/i.test(raw)) return raw
  return ''
}

function cleanText(value) {
  if (value && typeof value === 'object') value = value.value ?? value.text ?? ''
  return String(value ?? '').trim()
}

function cleanNode(raw, depth, state) {
  const source = raw && typeof raw === 'object' ? raw : {}
  if (depth > 12 || state.count >= 600) return null
  let id = String(source.id || nextId())
  while (state.ids.has(id)) id = nextId()
  state.ids.add(id)
  state.count += 1
  const node = {
    id,
    text: cleanText(source.text ?? source.title ?? '') || '主题',
    note: cleanText(source.note ?? source.desc ?? ''),
    color: cleanColor(source.color),
    collapsed: !!source.collapsed,
    children: []
  }
  const children = Array.isArray(source.children) ? source.children : []
  for (const child of children) {
    const next = cleanNode(child, depth + 1, state)
    if (next) node.children.push(next)
  }
  const dx = Number(source.dx)
  const dy = Number(source.dy)
  if (Number.isFinite(dx) && Math.abs(dx) > 0.01) node.dx = Math.round(dx)
  if (Number.isFinite(dy) && Math.abs(dy) > 0.01) node.dy = Math.round(dy)
  return node
}

function parseOutline(text) {
  const lines = String(text || '').replace(/\r\n?/g, '\n').split('\n')
  const root = { id: nextId(), text: '', note: '', color: '', collapsed: false, children: [] }
  const stack = []
  for (const rawLine of lines) {
    if (!rawLine.trim()) continue
    const expanded = rawLine.replace(/\t/g, '  ')
    const indent = expanded.match(/^ */)[0].length
    let label = expanded.trim()
    label = label.replace(/^#{1,6}\s*/, '').replace(/^[-*+]\s+/, '').replace(/^\d+[.)]\s+/, '').trim()
    if (!label) continue
    if (!stack.length) {
      if (!root.text) {
        root.text = label
        stack.push({ depth: 0, node: root })
      }
      continue
    }
    const depth = Math.max(1, Math.floor(indent / 2) || 1)
    while (stack.length > 1 && stack[stack.length - 1].depth >= depth) stack.pop()
    const parent = stack[stack.length - 1]?.node || root
    const node = { id: nextId(), text: label, note: '', color: '', collapsed: false, children: [] }
    parent.children.push(node)
    stack.push({ depth, node })
  }
  return root.text ? root : null
}

export function createMindNode(text = '主题', attrs = {}) {
  return cleanNode(
    {
      id: attrs.id || nextId(),
      text: attrs.text ?? text,
      note: attrs.note || '',
      color: attrs.color || '',
      collapsed: !!attrs.collapsed,
      children: attrs.children || []
    },
    0,
    { ids: new Set(), count: 0 }
  )
}

export function normalizeMindmap(input) {
  let data = input
  if (typeof data === 'string') {
    const text = data.trim()
    if (!text) return null
    try {
      data = JSON.parse(text)
    } catch {
      const root = parseOutline(text)
      return root ? { version: MINDMAP_VERSION, direction: 'right', root } : null
    }
  }
  if (!data || typeof data !== 'object') return null
  const rootRaw = data.root && typeof data.root === 'object' ? data.root : null
  if (!rootRaw) return null
  const root = cleanNode(rootRaw, 0, { ids: new Set(), count: 0 })
  if (!root) return null
  const direction = MINDMAP_DIRECTIONS.some((item) => item.id === data.direction) ? data.direction : 'right'
  return { version: MINDMAP_VERSION, direction, root }
}

export function defaultMindmap() {
  return normalizeMindmap({
    version: MINDMAP_VERSION,
    direction: 'right',
    root: {
      id: 'mm_root',
      text: '中心主题',
      color: '',
      children: [
        {
          id: 'mm_a',
          text: '分支主题 1',
          color: '',
          children: [
            { id: 'mm_a1', text: '子主题 1', color: '' },
            { id: 'mm_a2', text: '子主题 2', color: '' }
          ]
        },
        { id: 'mm_b', text: '分支主题 2', color: '' },
        {
          id: 'mm_c',
          text: '分支主题 3',
          color: '',
          children: [{ id: 'mm_c1', text: '子主题 3', color: '' }]
        }
      ]
    }
  })
}

export function cloneMindmap(map) {
  const normalized = normalizeMindmap(map || defaultMindmap())
  return JSON.parse(JSON.stringify(normalized || defaultMindmap()))
}

export function serializeMindmap(map) {
  const normalized = normalizeMindmap(map)
  return JSON.stringify(normalized || defaultMindmap())
}

export function walkMindmap(root, visit, depth = 0, parent = null) {
  if (!root || typeof root !== 'object') return
  visit(root, depth, parent)
  for (const child of root.children || []) walkMindmap(child, visit, depth + 1, root)
}

export function findMindNode(root, id) {
  let found = null
  walkMindmap(root, (node, depth, parent) => {
    if (!found && node.id === id) found = { node, depth, parent }
  })
  return found
}

export function mindmapNodeCount(map) {
  const normalized = normalizeMindmap(map)
  if (!normalized) return 0
  let count = 0
  walkMindmap(normalized.root, () => {
    count += 1
  })
  return count
}

export function mindmapPlainText(map) {
  const normalized = normalizeMindmap(map)
  if (!normalized) return ''
  const lines = ['【思维导图】（缩进表示层级从属关系）']
  walkMindmap(normalized.root, (node, depth) => {
    const note = node.note ? `（备注：${node.note}）` : ''
    lines.push(`${'  '.repeat(depth)}- ${node.text || '未命名主题'}${note}`)
  })
  return lines.join('\n')
}
