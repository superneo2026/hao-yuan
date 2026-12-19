import { MINDMAP_DEFAULT_COLOR, normalizeMindmap } from './schema.js'

const MARGIN = 36

function charUnits(ch) {
  return /[\u2e80-\u9fff\uff00-\uffef]/.test(ch) ? 2 : 1
}

export function wrapMindText(text, maxUnits = 26) {
  const lines = []
  for (const paragraph of String(text || '').replace(/\r/g, '').split('\n')) {
    if (!paragraph) {
      lines.push('')
      continue
    }
    let current = ''
    let units = 0
    for (const ch of paragraph) {
      const weight = charUnits(ch)
      if (units + weight > maxUnits && current) {
        lines.push(current)
        current = ch
        units = weight
      } else {
        current += ch
        units += weight
      }
    }
    if (current) lines.push(current)
  }
  return lines.length ? lines : ['']
}

export function measureMindNode(node, depth = 0, note = '') {
  const text = String(node?.text || '主题')
  const lines = wrapMindText(text, depth === 0 ? 22 : 26)
  const units = Math.max(...lines.map((line) => Array.from(line).reduce((sum, ch) => sum + charUnits(ch), 0)), 4)
  const width = Math.max(depth === 0 ? 110 : 86, Math.min(240, Math.round(units * 7.2 + (depth === 0 ? 44 : 30))))
  let height = lines.length * (depth === 0 ? 22 : 19) + (depth === 0 ? 22 : 16)
  if (note) height += 18
  return { lines, width, height }
}

export function layoutMindmap(input) {
  const map = normalizeMindmap(input)
  if (!map) return { nodes: [], edges: [], width: 320, height: 180, direction: 'right' }
  const direction = map.direction || 'right'
  const nodes = []
  const edges = []
  const byId = new Map()
  const maxWidthByDepth = []
  const maxHeightByDepth = []

  const build = (node, depth, parentId, inheritedColor, offsetX = 0, offsetY = 0) => {
    const color = node.color || inheritedColor || MINDMAP_DEFAULT_COLOR
    const metrics = measureMindNode(node, depth, node.note)
    const totalOffsetX = offsetX + (Number(node.dx) || 0)
    const totalOffsetY = offsetY + (Number(node.dy) || 0)
    const item = {
      id: node.id,
      node,
      depth,
      parentId,
      width: metrics.width,
      height: metrics.height,
      lines: metrics.lines,
      color,
      collapsed: !!node.collapsed && (node.children || []).length > 0,
      childIds: [],
      subSize: 0,
      offsetX: totalOffsetX,
      offsetY: totalOffsetY
    }
    nodes.push(item)
    byId.set(item.id, item)
    maxWidthByDepth[depth] = Math.max(maxWidthByDepth[depth] || 0, item.width)
    maxHeightByDepth[depth] = Math.max(maxHeightByDepth[depth] || 0, item.height)
    if (parentId) edges.push({ from: parentId, to: item.id, color })
    if (!item.collapsed) {
      for (const child of node.children || []) {
        const childItem = build(child, depth + 1, item.id, color, totalOffsetX, totalOffsetY)
        item.childIds.push(childItem.id)
      }
    }
    if (direction === 'tree') {
      const total = item.childIds.reduce((sum, id) => sum + byId.get(id).subSize, 0) + Math.max(0, item.childIds.length - 1) * 22
      item.subSize = Math.max(item.width, total)
    } else {
      const total = item.childIds.reduce((sum, id) => sum + byId.get(id).subSize, 0) + Math.max(0, item.childIds.length - 1) * 18
      item.subSize = Math.max(item.height, total)
    }
    return item
  }

  build(map.root, 0, '', MINDMAP_DEFAULT_COLOR)

  if (direction === 'tree') {
    const gapX = 26
    const gapY = 58
    const depthY = []
    let cursor = 0
    for (let depth = 0; depth < maxHeightByDepth.length; depth += 1) {
      depthY[depth] = cursor
      cursor += maxHeightByDepth[depth] + gapY
    }
    const place = (item, left) => {
      item.x = left + item.subSize / 2
      item.y = depthY[item.depth] + maxHeightByDepth[item.depth] / 2
      if (!item.childIds.length) return
      const childItems = item.childIds.map((id) => byId.get(id))
      const total = childItems.reduce((sum, child) => sum + child.subSize, 0) + (childItems.length - 1) * gapX
      let childLeft = left + (item.subSize - total) / 2
      for (const child of childItems) {
        place(child, childLeft)
        childLeft += child.subSize + gapX
      }
    }
    place(byId.get(map.root.id), 0)
  } else {
    const gapX = 64
    const gapY = 18
    const depthX = []
    let cursor = 0
    for (let depth = 0; depth < maxWidthByDepth.length; depth += 1) {
      depthX[depth] = cursor
      cursor += maxWidthByDepth[depth] + gapX
    }
    const place = (item, top) => {
      item.x = depthX[item.depth] + maxWidthByDepth[item.depth] / 2
      item.y = top + item.subSize / 2
      if (!item.childIds.length) return
      const childItems = item.childIds.map((id) => byId.get(id))
      const total = childItems.reduce((sum, child) => sum + child.subSize, 0) + (childItems.length - 1) * gapY
      let childTop = top + (item.subSize - total) / 2
      for (const child of childItems) {
        place(child, childTop)
        childTop += child.subSize + gapY
      }
    }
    place(byId.get(map.root.id), 0)
  }

  let minX = Infinity
  let minY = Infinity
  let maxX = -Infinity
  let maxY = -Infinity
  for (const item of nodes) {
    minX = Math.min(minX, item.x - item.width / 2)
    minY = Math.min(minY, item.y - item.height / 2)
    maxX = Math.max(maxX, item.x + item.width / 2)
    maxY = Math.max(maxY, item.y + item.height / 2)
  }
  const dx = MARGIN - minX
  const dy = MARGIN - minY
  for (const item of nodes) {
    item.x = Math.round(item.x + dx + (item.offsetX || 0))
    item.y = Math.round(item.y + dy + (item.offsetY || 0))
  }

  let finalMinX = Infinity
  let finalMinY = Infinity
  let finalMaxX = -Infinity
  let finalMaxY = -Infinity
  for (const item of nodes) {
    finalMinX = Math.min(finalMinX, item.x - item.width / 2)
    finalMinY = Math.min(finalMinY, item.y - item.height / 2)
    finalMaxX = Math.max(finalMaxX, item.x + item.width / 2)
    finalMaxY = Math.max(finalMaxY, item.y + item.height / 2)
  }
  const bounds = {
    minX: Math.round(finalMinX - MARGIN),
    minY: Math.round(finalMinY - MARGIN),
    maxX: Math.round(finalMaxX + MARGIN),
    maxY: Math.round(finalMaxY + MARGIN)
  }
  return {
    direction,
    nodes,
    edges,
    bounds,
    width: Math.max(240, bounds.maxX - bounds.minX),
    height: Math.max(140, bounds.maxY - bounds.minY)
  }
}

export function edgePathBetween(parent, child, direction = 'right') {
  if (direction === 'tree') {
    const x1 = parent.x
    const y1 = parent.y + parent.height / 2
    const x2 = child.x
    const y2 = child.y - child.height / 2
    const dy = Math.max(22, Math.abs(y2 - y1) * 0.5)
    return `M ${x1} ${y1} C ${x1} ${y1 + dy}, ${x2} ${y2 - dy}, ${x2} ${y2}`
  }
  const x1 = parent.x + parent.width / 2
  const y1 = parent.y
  const x2 = child.x - child.width / 2
  const y2 = child.y
  const dx = Math.max(24, Math.abs(x2 - x1) * 0.5)
  return `M ${x1} ${y1} C ${x1 + dx} ${y1}, ${x2 - dx} ${y2}, ${x2} ${y2}`
}
