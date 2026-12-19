import { normalizeGraph, nodeMeta } from './schema.js'

const FONT = '-apple-system,BlinkMacSystemFont,"PingFang SC","Microsoft YaHei",sans-serif'

const DEFAULT_COLORS = {
  start: { fill: '#e7f8f0', stroke: '#0e9d6d', color: '#086746' },
  end: { fill: '#fdecec', stroke: '#e5484d', color: '#9b1c20' },
  process: { fill: '#ffffff', stroke: '#5f54e8', color: '#1d2250' },
  decision: { fill: '#fff6df', stroke: '#d97706', color: '#7a4300' },
  io: { fill: '#eaf4ff', stroke: '#2581e8', color: '#164a86' },
  document: { fill: '#f2f7ff', stroke: '#3b82f6', color: '#1e3a8a' },
  multidoc: { fill: '#eef5ff', stroke: '#3b82f6', color: '#1e3a8a' },
  database: { fill: '#eef1ff', stroke: '#6358e8', color: '#2f2890' },
  preparation: { fill: '#f1fbf7', stroke: '#0d9488', color: '#115e59' },
  manual: { fill: '#fff7ed', stroke: '#ea8a24', color: '#7c2d12' },
  manualinput: { fill: '#fff7ed', stroke: '#ea8a24', color: '#7c2d12' },
  delay: { fill: '#f5f3ff', stroke: '#7c3aed', color: '#4c1d95' },
  offpage: { fill: '#f0f9ff', stroke: '#0284c7', color: '#075985' },
  connector: { fill: '#ffffff', stroke: '#5f54e8', color: '#2f2890' },
  note: { fill: '#fffbe4', stroke: '#c9a227', color: '#6b5310' },
  subprocess: { fill: '#f4f6fb', stroke: '#58657d', color: '#293247' }
}

function escapeHtml(value) {
  return String(value ?? '').replace(/[&<>"']/g, (ch) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' })[ch])
}

function docPath(left, top, width, height, wave) {
  const right = left + width
  const bottom = top + height - wave
  return `M ${left} ${top} L ${right} ${top} L ${right} ${bottom} C ${right - width * 0.25} ${bottom + wave * 0.8}, ${left + width * 0.25} ${bottom + wave * 0.8}, ${left} ${bottom} Z`
}

function wrapLines(text, width, fontSize) {
  const source = String(text || '').replace(/\r/g, '')
  const maxChars = Math.max(4, Math.floor((width - 18) / (fontSize * 0.92)))
  const lines = []
  for (const paragraph of source.split('\n')) {
    if (!paragraph) {
      lines.push('')
      continue
    }
    let current = ''
    let units = 0
    for (const ch of paragraph) {
      const weight = /[\u2e80-\u9fff\uff00-\uffef]/.test(ch) ? 1.9 : 1
      if (units + weight > maxChars * 1.8 && current) {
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

function textSvg(node, lines, fontSize, color, weight) {
  const lineHeight = fontSize + 5
  const startY = node.y - ((lines.length - 1) * lineHeight) / 2 + fontSize * 0.35
  return lines
    .map(
      (line, index) =>
        `<text x="${node.x}" y="${(startY + index * lineHeight).toFixed(1)}" text-anchor="middle" font-size="${fontSize}" font-weight="${weight}" fill="${escapeHtml(color)}" font-family='${FONT}'>${escapeHtml(line)}</text>`
    )
    .join('')
}

function nodeSvg(node) {
  const { x, y, width, height, type, text } = node
  const left = x - width / 2
  const top = y - height / 2
  const palette = DEFAULT_COLORS[type] || DEFAULT_COLORS.process
  const style = node.style || {}
  const fill = style.fill || palette.fill
  const stroke = style.stroke || palette.stroke
  const strokeWidth = Number(style.strokeWidth) || 1.6
  const opacity = style.opacity !== undefined ? ` opacity="${escapeHtml(style.opacity)}"` : ''
  const dash = style.strokeDasharray ? ` stroke-dasharray="${escapeHtml(style.strokeDasharray)}"` : ''
  const attrs = `fill="${escapeHtml(fill)}" stroke="${escapeHtml(stroke)}" stroke-width="${strokeWidth}"${dash}${opacity}`
  let shape = ''
  if (type === 'decision') {
    const points = `${x},${top} ${left + width},${y} ${x},${top + height} ${left},${y}`
    shape = `<polygon points="${points}" ${attrs}/>`
  } else if (type === 'io') {
    const skew = width * 0.14
    const points = `${left + skew},${top} ${left + width},${top} ${left + width - skew},${top + height} ${left},${top + height}`
    shape = `<polygon points="${points}" ${attrs}/>`
  } else if (type === 'preparation') {
    const points = `${left + width * 0.18},${top} ${left + width * 0.82},${top} ${left + width},${y} ${left + width * 0.82},${top + height} ${left + width * 0.18},${top + height} ${left},${y}`
    shape = `<polygon points="${points}" ${attrs}/>`
  } else if (type === 'manual') {
    const points = `${left + width * 0.12},${top} ${left + width * 0.88},${top} ${left + width},${top + height} ${left},${top + height}`
    shape = `<polygon points="${points}" ${attrs}/>`
  } else if (type === 'manualinput') {
    const points = `${left},${top + height * 0.3} ${left + width},${top} ${left + width},${top + height} ${left},${top + height}`
    shape = `<polygon points="${points}" ${attrs}/>`
  } else if (type === 'offpage') {
    const points = `${left},${top} ${left + width},${top} ${left + width},${top + height * 0.68} ${x},${top + height} ${left},${top + height * 0.68}`
    shape = `<polygon points="${points}" ${attrs}/>`
  } else if (type === 'document') {
    const wave = Math.min(12, height * 0.18)
    shape = `<path d="${docPath(left, top, width, height, wave)}" ${attrs}/>`
  } else if (type === 'multidoc') {
    const wave = Math.min(10, height * 0.15)
    const inset = 9
    shape =
      `<path d="${docPath(left + inset * 1.6, top, width - inset, height - inset, wave)}" fill="${escapeHtml(fill)}" stroke="${escapeHtml(stroke)}" stroke-width="1.3" opacity=".62"/>` +
      `<path d="${docPath(left + inset * 0.8, top + inset * 0.5, width - inset, height - inset, wave)}" fill="${escapeHtml(fill)}" stroke="${escapeHtml(stroke)}" stroke-width="1.4" opacity=".8"/>` +
      `<path d="${docPath(left, top + inset, width - inset, height - inset, wave)}" ${attrs}/>`
  } else if (type === 'delay') {
    const cx = left + width * 0.45
    const r = height / 2
    const d = `M ${left} ${top} L ${cx} ${top} A ${r} ${r} 0 0 1 ${cx} ${top + height} L ${left} ${top + height} Z`
    shape = `<path d="${d}" ${attrs}/>`
  } else if (type === 'database') {
    const ry = Math.min(10, height / 6)
    const bottom = top + height
    const right = left + width
    const d = `M ${left} ${top + ry} C ${left} ${top - ry * 0.7}, ${right} ${top - ry * 0.7}, ${right} ${top + ry} L ${right} ${bottom - ry} C ${right} ${bottom + ry * 0.7}, ${left} ${bottom + ry * 0.7}, ${left} ${bottom - ry} Z`
    shape = `<path d="${d}" ${attrs}/><ellipse cx="${x}" cy="${top + ry}" rx="${width / 2}" ry="${ry * 0.72}" fill="none" stroke="${escapeHtml(stroke)}" stroke-width="${strokeWidth}"/>`
  } else if (type === 'connector') {
    shape = `<ellipse cx="${x}" cy="${y}" rx="${width / 2}" ry="${height / 2}" ${attrs}/>`
  } else if (type === 'start' || type === 'end') {
    const r = Math.min(height / 2, 22)
    shape = `<rect x="${left}" y="${top}" width="${width}" height="${height}" rx="${r}" ry="${r}" ${attrs}/>`
  } else if (type === 'note') {
    shape = `<rect x="${left}" y="${top}" width="${width}" height="${height}" rx="8" ry="8" ${attrs} stroke-dasharray="5,4"/>`
  } else if (type === 'subprocess') {
    shape =
      `<rect x="${left}" y="${top}" width="${width}" height="${height}" rx="6" ry="6" ${attrs}/>` +
      `<line x1="${left + 10}" y1="${top + 2}" x2="${left + 10}" y2="${top + height - 2}" stroke="${escapeHtml(stroke)}" stroke-width="${strokeWidth}"/>` +
      `<line x1="${left + width - 10}" y1="${top + 2}" x2="${left + width - 10}" y2="${top + height - 2}" stroke="${escapeHtml(stroke)}" stroke-width="${strokeWidth}"/>`
  } else {
    const radius = type === 'connector' ? Math.min(width, height) / 2 : 10
    shape = `<rect x="${left}" y="${top}" width="${width}" height="${height}" rx="${radius}" ry="${radius}" ${attrs}/>`
  }
  const fontSize = Number(node.textStyle?.fontSize) || (type === 'decision' ? 12.5 : 13)
  const textColor = node.textStyle?.color || style.color || palette.color
  const lines = wrapLines(text || nodeMeta(type).defaultText, width, fontSize)
  return `<g class="flow-node flow-node-${escapeHtml(type)}">${shape}${textSvg(node, lines, fontSize, textColor, Number(node.textStyle?.fontWeight) || 500)}</g>`
}

function edgeGeometry(a, b, type) {
  const dx = b.x - a.x
  const dy = b.y - a.y
  if (type === 'bezier') {
    const horizontal = Math.abs(dx) >= Math.abs(dy)
    let p0
    let p1
    let p3
    let p2
    if (horizontal) {
      const dir = dx >= 0 ? 1 : -1
      p0 = { x: a.x + (dir * a.width) / 2, y: a.y }
      p3 = { x: b.x - (dir * b.width) / 2, y: b.y }
      const mx = (p0.x + p3.x) / 2
      p1 = { x: mx, y: p0.y }
      p2 = { x: mx, y: p3.y }
    } else {
      const dir = dy >= 0 ? 1 : -1
      p0 = { x: a.x, y: a.y + (dir * a.height) / 2 }
      p3 = { x: b.x, y: b.y - (dir * b.height) / 2 }
      const my = (p0.y + p3.y) / 2
      p1 = { x: p0.x, y: my }
      p2 = { x: p3.x, y: my }
    }
    return {
      d: `M ${p0.x} ${p0.y} C ${p1.x} ${p1.y}, ${p2.x} ${p2.y}, ${p3.x} ${p3.y}`,
      points: [p0, p1, p2, p3],
      labelAt: { x: (p0.x + p3.x) / 2, y: (p0.y + p3.y) / 2 },
      endDir: { x: p3.x - p2.x, y: p3.y - p2.y }
    }
  }
  if (type === 'line') {
    const p0 = { x: a.x, y: a.y }
    const p1 = { x: b.x, y: b.y }
    return {
      d: `M ${p0.x} ${p0.y} L ${p1.x} ${p1.y}`,
      points: [p0, p1],
      labelAt: { x: (p0.x + p1.x) / 2, y: (p0.y + p1.y) / 2 },
      endDir: { x: p1.x - p0.x, y: p1.y - p0.y }
    }
  }
  const horizontal = Math.abs(dx) > Math.abs(dy) * 1.15
  let points
  if (horizontal) {
    const dir = dx >= 0 ? 1 : -1
    const x0 = a.x + (dir * a.width) / 2
    const x1 = b.x - (dir * b.width) / 2
    if (Math.abs(dy) < 4) {
      points = [{ x: x0, y: a.y }, { x: x1, y: b.y }]
    } else {
      const midX = (x0 + x1) / 2
      points = [
        { x: x0, y: a.y },
        { x: midX, y: a.y },
        { x: midX, y: b.y },
        { x: x1, y: b.y }
      ]
    }
  } else {
    const dir = dy >= 0 ? 1 : -1
    const y0 = a.y + (dir * a.height) / 2
    const y1 = b.y - (dir * b.height) / 2
    if (Math.abs(dx) < 4) {
      points = [{ x: a.x, y: y0 }, { x: b.x, y: y1 }]
    } else {
      const midY = (y0 + y1) / 2
      points = [
        { x: a.x, y: y0 },
        { x: a.x, y: midY },
        { x: b.x, y: midY },
        { x: b.x, y: y1 }
      ]
    }
  }
  const d = points.map((point, index) => `${index ? 'L' : 'M'} ${point.x} ${point.y}`).join(' ')
  const last = points[points.length - 1]
  const prev = points[points.length - 2] || points[0]
  const mid = points[Math.floor(points.length / 2)]
  const labelAt = points.length === 2
    ? { x: (points[0].x + points[1].x) / 2, y: (points[0].y + points[1].y) / 2 }
    : mid
  return { d, points, labelAt, endDir: { x: last.x - prev.x, y: last.y - prev.y } }
}

function arrowHead(end, dir, color) {
  const length = Math.hypot(dir.x, dir.y) || 1
  const ux = dir.x / length
  const uy = dir.y / length
  const size = 8
  const half = 4.2
  const bx = end.x - ux * size
  const by = end.y - uy * size
  const p1 = `${end.x},${end.y}`
  const p2 = `${bx - uy * half},${by + ux * half}`
  const p3 = `${bx + uy * half},${by - ux * half}`
  return `<polygon points="${p1} ${p2} ${p3}" fill="${escapeHtml(color)}"/>`
}

function edgeSvg(edge, nodeMap) {
  const a = nodeMap.get(edge.sourceNodeId)
  const b = nodeMap.get(edge.targetNodeId)
  if (!a || !b) return ''
  const style = edge.style || {}
  const stroke = style.stroke || style.color || '#5c667a'
  const strokeWidth = Number(style.strokeWidth) || 1.8
  const dash = style.strokeDasharray ? ` stroke-dasharray="${escapeHtml(style.strokeDasharray)}"` : ''
  const opacity = style.opacity !== undefined ? ` opacity="${escapeHtml(style.opacity)}"` : ''
  const geometry = edgeGeometry(a, b, edge.type)
  let label = ''
  if (edge.text) {
    const text = String(edge.text)
    const charUnits = Array.from(text).reduce((sum, ch) => sum + (/[\u2e80-\u9fff]/.test(ch) ? 1.8 : 1), 0)
    const w = Math.max(28, charUnits * 11 + 14)
    const x = geometry.labelAt.x
    const y = geometry.labelAt.y
    label = `<g><rect x="${(x - w / 2).toFixed(1)}" y="${(y - 10).toFixed(1)}" width="${w.toFixed(1)}" height="20" rx="6" fill="#ffffff" fill-opacity=".92"/><text x="${x.toFixed(1)}" y="${(y + 4).toFixed(1)}" text-anchor="middle" font-size="12" fill="${escapeHtml(edge.textStyle?.color || '#3c465c')}" font-family='${FONT}'>${escapeHtml(text)}</text></g>`
  }
  const end = geometry.points[geometry.points.length - 1]
  return `<g class="flow-edge">${`<path d="${geometry.d}" fill="none" stroke="${escapeHtml(stroke)}" stroke-width="${strokeWidth}"${dash}${opacity}/>`}${arrowHead(end, geometry.endDir, stroke)}${label}</g>`
}

export function flowToStaticSvg(input, { background = 'transparent' } = {}) {
  const graph = normalizeGraph(input)
  if (!graph || !graph.nodes.length) {
    return '<div class="kb-flow-empty">空流程图</div>'
  }
  const nodeMap = new Map(graph.nodes.map((node) => [node.id, node]))
  let minX = Infinity
  let minY = Infinity
  let maxX = -Infinity
  let maxY = -Infinity
  for (const node of graph.nodes) {
    minX = Math.min(minX, node.x - node.width / 2 - 60)
    minY = Math.min(minY, node.y - node.height / 2 - 40)
    maxX = Math.max(maxX, node.x + node.width / 2 + 60)
    maxY = Math.max(maxY, node.y + node.height / 2 + 40)
  }
  const width = Math.max(320, Math.round(maxX - minX))
  const height = Math.max(180, Math.round(maxY - minY))
  const shift = `translate(${Math.round(-minX)} ${Math.round(-minY)})`
  const edges = graph.edges.map((edge) => edgeSvg(edge, nodeMap)).join('')
  const nodes = graph.nodes.map(nodeSvg).join('')
  const bg = background && background !== 'transparent' ? `<rect width="${width}" height="${height}" fill="${escapeHtml(background)}"/>` : ''
  return `<svg class="kb-flow-svg" xmlns="http://www.w3.org/2000/svg" viewBox="0 0 ${width} ${height}" width="${width}" height="${height}">${bg}<g transform="${shift}">${edges}${nodes}</g></svg>`
}
