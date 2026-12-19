export const PALETTE = ['#7c6cff', '#3dd6f5', '#3ad9a2', '#f2b968', '#f47787', '#ff78be', '#5f9cf0', '#b18cff']

export function baseColor(base) {
  if (!base) return PALETTE[0]
  if (base.color) return base.color
  const seed = base.id || base.name || ''
  let hash = 0
  for (let i = 0; i < seed.length; i += 1) hash = (hash * 31 + seed.charCodeAt(i)) | 0
  return PALETTE[Math.abs(hash) % PALETTE.length]
}

export function baseColorBy(bases, id, name) {
  return baseColor((bases || []).find((item) => item.id === id) || { id, name })
}

export function gradient(color) {
  return `linear-gradient(135deg, ${color}, color-mix(in srgb, ${color} 55%, #ffffff))`
}

export function initial(name) {
  return (name || '?').trim().slice(0, 1).toUpperCase()
}

export function fmtNum(value) {
  const n = Number(value) || 0
  if (n >= 1000000) return `${(n / 1000000).toFixed(1)}M`
  if (n >= 1000) return `${(n / 1000).toFixed(1)}k`
  return String(n)
}

export function fmtDate(value) {
  if (!value) return '—'
  const date = new Date(value)
  if (Number.isNaN(date.getTime())) return String(value).slice(0, 10)
  return `${date.getMonth() + 1}月${date.getDate()}日`
}

export function fmtDateTime(value) {
  if (!value) return '—'
  const date = new Date(value)
  if (Number.isNaN(date.getTime())) return String(value).slice(0, 16)
  const pad = (n) => String(n).padStart(2, '0')
  return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())} ${pad(date.getHours())}:${pad(date.getMinutes())}`
}

export function timeAgo(value) {
  if (!value) return '—'
  const then = new Date(value).getTime()
  if (Number.isNaN(then)) return fmtDate(value)
  const diff = Date.now() - then
  if (diff < 60000) return '刚刚'
  if (diff < 3600000) return `${Math.floor(diff / 60000)} 分钟前`
  if (diff < 86400000) return `${Math.floor(diff / 3600000)} 小时前`
  if (diff < 86400000 * 7) return `${Math.floor(diff / 86400000)} 天前`
  return fmtDate(value)
}

export function wordCount(text) {
  return (text || '').replace(/\s+/g, '').length
}

export function readingMinutes(text) {
  return Math.max(1, Math.round(wordCount(text) / 400))
}

export function folderSort(a, b) {
  return (a.sort || 0) - (b.sort || 0) || String(a.name || '').localeCompare(String(b.name || ''))
}

export function docSort(a, b) {
  return (a.sort || 0) - (b.sort || 0) || new Date(b.updated_at || 0) - new Date(a.updated_at || 0)
}

export function flattenFolders(folders) {
  const out = []
  const walk = (parentId, depth) => {
    for (const folder of (folders || []).filter((item) => (item.parent_id || '') === parentId)) {
      out.push({ ...folder, depth })
      walk(folder.id, depth + 1)
    }
  }
  walk('', 0)
  return out
}

export function buildTreeRows(tree, expanded, { showFolders = true } = {}) {
  if (!tree) return []
  const folders = tree.folders || []
  const docs = tree.docs || []
  const rows = []
  const childDocsOf = (kind, id) =>
    docs
      .filter((doc) => {
        const parentDoc = doc.parent_doc_id || ''
        if (kind === 'doc') return parentDoc === id
        if (parentDoc) return false
        if (kind === 'all') return true
        const folder = doc.folder_id || ''
        return kind === 'root' ? folder === '' : folder === id
      })
      .sort(docSort)
  const pushDoc = (item, depth) => {
    const hasChildren = docs.some((doc) => (doc.parent_doc_id || '') === item.id)
    const open = !!expanded[item.id]
    rows.push({ type: 'doc', id: item.id, depth, doc: item, open, hasChildren })
    if (open) for (const child of childDocsOf('doc', item.id)) pushDoc(child, depth + 1)
  }
  const walkFolder = (parentId, depth) => {
    if (showFolders) {
      for (const folder of folders.filter((item) => (item.parent_id || '') === parentId).sort(folderSort)) {
        const open = !!expanded[folder.id]
        rows.push({ type: 'folder', id: folder.id, depth, folder, open })
        if (open) walkFolder(folder.id, depth + 1)
      }
    }
    const source = showFolders ? parentId : ''
    for (const item of childDocsOf(source ? 'folder' : showFolders ? 'root' : 'all', source)) pushDoc(item, depth)
  }
  walkFolder('', 0)
  return rows
}

export function countDescendants(tree, docId) {
  if (!tree || !docId) return 0
  const children = new Map()
  for (const doc of tree.docs || []) {
    const parent = doc.parent_doc_id || ''
    if (!parent) continue
    if (!children.has(parent)) children.set(parent, [])
    children.get(parent).push(doc.id)
  }
  let count = 0
  const seen = new Set([docId])
  const stack = [docId]
  while (stack.length) {
    const current = stack.pop()
    for (const child of children.get(current) || []) {
      if (seen.has(child)) continue
      seen.add(child)
      count += 1
      stack.push(child)
    }
  }
  return count
}

export function docPath(tree, docId) {
  if (!tree || !docId) return []
  const map = new Map((tree.docs || []).map((item) => [item.id, item]))
  const chain = []
  const guard = new Set()
  let current = map.get(docId)
  while (current && !guard.has(current.id)) {
    chain.unshift(current)
    guard.add(current.id)
    current = current.parent_doc_id ? map.get(current.parent_doc_id) : null
  }
  return chain
}

export function downloadBlob(blob, filename) {
  const url = URL.createObjectURL(blob)
  const link = document.createElement('a')
  link.href = url
  link.download = filename
  document.body.appendChild(link)
  link.click()
  link.remove()
  URL.revokeObjectURL(url)
}

export function downloadText(text, filename, mime = 'text/plain;charset=utf-8') {
  downloadBlob(new Blob([text], { type: mime }), filename)
}

export async function copyText(text) {
  try {
    await navigator.clipboard.writeText(text)
    return true
  } catch {
    return false
  }
}
