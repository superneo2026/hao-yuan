import { layoutMindmap, edgePathBetween } from './layout.js'
import { MINDMAP_DEFAULT_COLOR } from './schema.js'

const FONT = '-apple-system,BlinkMacSystemFont,"PingFang SC","Microsoft YaHei",sans-serif'

function escapeHtml(value) {
  return String(value ?? '').replace(/[&<>"']/g, (ch) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' })[ch])
}

function parseHex(color) {
  const raw = String(color || '').trim()
  let match = /^#([0-9a-f]{3})$/i.exec(raw)
  if (match) return match[1].split('').map((ch) => parseInt(ch + ch, 16))
  match = /^#([0-9a-f]{6})$/i.exec(raw)
  if (match) return [0, 2, 4].map((offset) => parseInt(match[1].slice(offset, offset + 2), 16))
  return null
}

export function mixColor(color, target = '#ffffff', amount = 0.88) {
  const base = parseHex(color)
  if (!base) return '#f5f7ff'
  const t = parseHex(target) || [255, 255, 255]
  const out = base.map((value, index) => Math.round(value * (1 - amount) + t[index] * amount))
  return `#${out.map((value) => value.toString(16).padStart(2, '0')).join('')}`
}

export function mindmapToStaticSvg(input, { background = 'transparent' } = {}) {
  const layout = layoutMindmap(input)
  if (!layout.nodes.length) {
    return '<div class="kb-mindmap-empty">空思维导图</div>'
  }
  const { nodes, edges, direction } = layout
  const bounds = layout.bounds || { minX: 0, minY: 0, maxX: layout.width, maxY: layout.height }
  const vbX = bounds.minX
  const vbY = bounds.minY
  const width = Math.max(1, bounds.maxX - bounds.minX)
  const height = Math.max(1, bounds.maxY - bounds.minY)
  const byId = new Map(nodes.map((item) => [item.id, item]))
  const edgeSvg = edges
    .map((edge) => {
      const parent = byId.get(edge.from)
      const child = byId.get(edge.to)
      if (!parent || !child) return ''
      const d = edgePathBetween(parent, child, direction)
      const strokeWidth = parent.depth === 0 ? 2.2 : 1.8
      return `<path d="${d}" fill="none" stroke="${escapeHtml(edge.color || MINDMAP_DEFAULT_COLOR)}" stroke-width="${strokeWidth}" stroke-linecap="round" opacity=".85"/>`
    })
    .join('')
  const nodeSvg = nodes
    .map((item) => {
      const node = item.node
      const color = item.color || MINDMAP_DEFAULT_COLOR
      const isRoot = item.depth === 0
      const left = item.x - item.width / 2
      const top = item.y - item.height / 2
      const fill = isRoot ? color : item.depth === 1 ? mixColor(color, '#ffffff', 0.88) : '#ffffff'
      const stroke = isRoot ? color : item.depth === 1 ? color : mixColor(color, '#ffffff', 0.45)
      const strokeWidth = isRoot ? 1.6 : 1.5
      const textColor = isRoot ? '#ffffff' : '#1f2329'
      const fontSize = isRoot ? 14 : item.depth === 1 ? 13 : 12.5
      const fontWeight = isRoot ? 650 : item.depth === 1 ? 600 : 500
      const lineHeight = fontSize + 5
      const hasNote = !!node.note
      const textBlockHeight = item.lines.length * lineHeight + (hasNote ? 17 : 0)
      const startY = item.y - textBlockHeight / 2 + fontSize
      const lines = item.lines
        .map(
          (line, index) =>
            `<text x="${item.x}" y="${(startY + index * lineHeight).toFixed(1)}" text-anchor="middle" font-size="${fontSize}" font-weight="${fontWeight}" fill="${escapeHtml(textColor)}" font-family='${FONT}'>${escapeHtml(line)}</text>`
        )
        .join('')
      const note = hasNote
        ? `<text x="${item.x}" y="${(startY + item.lines.length * lineHeight + 2).toFixed(1)}" text-anchor="middle" font-size="11" fill="${escapeHtml(isRoot ? '#ffffff' : '#7b8496')}" opacity=".85" font-family='${FONT}'>${escapeHtml(node.note)}</text>`
        : ''
      let badge = ''
      if (item.collapsed) {
        const count = (node.children || []).length
        const bx = direction === 'tree' ? item.x + item.width / 2 : item.x + item.width / 2
        const by = direction === 'tree' ? item.y + item.height / 2 : item.y
        badge = `<g><circle cx="${bx}" cy="${by}" r="9" fill="${escapeHtml(color)}"/><text x="${bx}" y="${(by + 3.5).toFixed(1)}" text-anchor="middle" font-size="10" font-weight="600" fill="#ffffff" font-family='${FONT}'>${count}</text></g>`
      }
      return `<g class="mm-svg-node"><rect x="${left}" y="${top}" width="${item.width}" height="${item.height}" rx="${isRoot ? 12 : 9}" ry="${isRoot ? 12 : 9}" fill="${escapeHtml(fill)}" stroke="${escapeHtml(stroke)}" stroke-width="${strokeWidth}"/>${lines}${note}${badge}</g>`
    })
    .join('')
  const bg = background && background !== 'transparent' ? `<rect x="${vbX}" y="${vbY}" width="${width}" height="${height}" fill="${escapeHtml(background)}"/>` : ''
  return `<svg class="kb-mindmap-svg" xmlns="http://www.w3.org/2000/svg" viewBox="${vbX} ${vbY} ${width} ${height}" width="${width}" height="${height}">${bg}${edgeSvg}${nodeSvg}</svg>`
}
