import dagre from 'dagre'
import { cloneFlowGraph, normalizeGraph } from './schema.js'

export function autoLayout(graph, { direction = 'TB' } = {}) {
  const next = cloneFlowGraph(graph)
  if (!next.nodes.length) return next
  const g = new dagre.graphlib.Graph()
  g.setGraph({ rankdir: direction, nodesep: 56, ranksep: 72, marginx: 24, marginy: 24 })
  g.setDefaultEdgeLabel(() => ({}))
  for (const node of next.nodes) {
    g.setNode(node.id, { width: node.width, height: node.height })
  }
  for (const edge of next.edges) {
    if (edge.sourceNodeId && edge.targetNodeId) g.setEdge(edge.sourceNodeId, edge.targetNodeId)
  }
  try {
    dagre.layout(g)
  } catch {
    return next
  }
  let minX = Infinity
  let minY = Infinity
  let maxX = -Infinity
  let maxY = -Infinity
  for (const node of next.nodes) {
    const pos = g.node(node.id)
    if (!pos) continue
    node.x = Math.round(pos.x)
    node.y = Math.round(pos.y)
    minX = Math.min(minX, node.x - node.width / 2)
    minY = Math.min(minY, node.y - node.height / 2)
    maxX = Math.max(maxX, node.x + node.width / 2)
    maxY = Math.max(maxY, node.y + node.height / 2)
  }
  if (Number.isFinite(minX) && Number.isFinite(minY)) {
    const contentW = maxX - minX
    const contentH = maxY - minY
    const offsetX = Math.max(0, (360 - contentW) / 2) - minX
    const offsetY = 28 - minY
    for (const node of next.nodes) {
      node.x = Math.round(node.x + offsetX)
      node.y = Math.round(node.y + offsetY)
    }
  }
  delete next.viewport
  return normalizeGraph(next) || next
}
