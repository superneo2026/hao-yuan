import { marked } from 'marked'
import DOMPurify from 'dompurify'
import { defaultFlowGraph, flowPlainText, normalizeGraph, serializeFlow } from './flow/schema.js'
import { flowToStaticSvg } from './flow/static.js'
import { defaultMindmap, mindmapPlainText, normalizeMindmap, serializeMindmap } from './mindmap/schema.js'
import { mindmapToStaticSvg } from './mindmap/static.js'

marked.setOptions({ gfm: true, breaks: true })

export const HEADING_TYPES = new Set(['h1', 'h2', 'h3', 'h4', 'h5', 'h6'])
export const LIST_TYPES = new Set(['bullet', 'ordered', 'todo'])
export const TEXT_TYPES = new Set(['p', 'h1', 'h2', 'h3', 'h4', 'h5', 'h6', 'bullet', 'ordered', 'todo', 'quote', 'callout', 'sync'])
export const CALLOUT_EMOJIS = ['💡', '📌', '⚠️', '✅', '🔥', '📣', '❗', '🧭', '🛠️', '📝']
export const CALLOUT_COLORS = ['blue', 'green', 'yellow', 'red', 'purple', 'gray']
export const STATUS_OPTIONS = ['未开始', '进行中', '已完成', '已阻塞']
export const BITABLE_VIEWS = ['table', 'board', 'gantt', 'gallery']

let seq = 0
export function newId() {
  seq += 1
  return `b${Date.now().toString(36)}${seq.toString(36)}`
}

export function newSyncId() {
  const hex = () => Math.floor(Math.random() * 0x100000000).toString(16).padStart(8, '0')
  return `syn_${hex()}${hex().slice(0, 4)}`
}

export function makeBitable() {
  return {
    view: 'table',
    records: [
      { id: 'r1', title: '示例任务', status: '进行中', owner: '', start: '', end: '', tag: '', note: '' }
    ]
  }
}

export function makeBlock(type = 'p', attrs = {}) {
  const base = { id: newId(), type }
  if (TEXT_TYPES.has(type)) {
    const block = { ...base, text: '' }
    if (LIST_TYPES.has(type)) block.indent = 0
    if (type === 'todo') block.checked = false
    if (type === 'callout') {
      block.emoji = CALLOUT_EMOJIS[0]
      block.color = 'blue'
    }
    if (type === 'sync') block.syncId = ''
    return { ...block, ...attrs }
  }
  switch (type) {
    case 'code':
      return { ...base, text: '', lang: '', ...attrs }
    case 'divider':
      return { ...base, ...attrs }
    case 'table':
      return { ...base, rows: [['', ''], ['', '']], ...attrs }
    case 'image':
      return { ...base, src: '', alt: '', width: 100, ...attrs }
    case 'file':
      return { ...base, name: '', url: '', size: 0, mime: '', ...attrs }
    case 'link':
      return { ...base, title: '', url: '', ...attrs }
    case 'columns':
      return { ...base, columns: ['', ''], ...attrs }
    case 'button':
      return { ...base, label: '', url: '', ...attrs }
    case 'formula':
      return { ...base, text: '', ...attrs }
    case 'subpages':
    case 'toc':
      return { ...base, ...attrs }
    case 'bitable':
      return { ...base, data: makeBitable(), ...attrs }
    case 'flow':
      return { ...base, graph: defaultFlowGraph(), legacy: false, raw: '', ...attrs }
    case 'mindmap':
      return { ...base, mindmap: defaultMindmap(), ...attrs }
    default:
      return { ...base, text: '', ...attrs }
  }
}

export function cloneBlocks(blocks) {
  return JSON.parse(JSON.stringify(blocks || []))
}

function splitRow(line) {
  let text = String(line || '').trim()
  if (text.startsWith('|')) text = text.slice(1)
  if (text.endsWith('|') && !text.endsWith('\\|')) text = text.slice(0, -1)
  const cells = []
  let current = ''
  for (let i = 0; i < text.length; i += 1) {
    const ch = text[i]
    if (ch === '\\' && text[i + 1] === '|') {
      current += '|'
      i += 1
      continue
    }
    if (ch === '|') {
      cells.push(current.trim())
      current = ''
      continue
    }
    current += ch
  }
  cells.push(current.trim())
  return cells
}

const TABLE_DELIM_RE = /^\s*\|?\s*:?-{1,}:?\s*(\|\s*:?-{1,}:?\s*)*\|?\s*$/
const FENCE_RE = /^(\s*)(`{3,}|~{3,})\s*([\w+#.-]*)\s*$/
const CONTAINER_RE = /^\s*:::\s*([a-z]+)[ \t]*(.*)$/i
const CONTAINER_END_RE = /^\s*:::\s*$/
const HEADING_RE = /^\s{0,3}(#{1,6})\s+(.*?)\s*#*\s*$/
const TODO_RE = /^(\s*)([-*+])\s+\[([ xX])\]\s?(.*)$/
const BULLET_RE = /^(\s*)([-*+])\s+(.*)$/
const ORDERED_RE = /^(\s*)(\d+)[.)]\s+(.*)$/
const QUOTE_RE = /^\s*>\s?(.*)$/
const DIVIDER_RE = /^\s*(\*{3,}|-{3,}|_{3,})\s*$/
const IMAGE_RE = /^\s*!\[([^\]]*)\]\(([^)\s]+)(?:\s+"[^"]*")?\)\s*$/
const FORMULA_RE = /^\$\$\s*$/
const FORMULA_INLINE_RE = /^\$\$(.+?)\$\$\s*$/
const EMPTY_PARAGRAPH = '<br>'
const EMPTY_PARAGRAPH_RE = /^\s*(?:<br\s*\/?>|&nbsp;|\u00a0)\s*$/i

function startsBlock(line) {
  return (
    EMPTY_PARAGRAPH_RE.test(line) ||
    CONTAINER_RE.test(line) ||
    FENCE_RE.test(line) ||
    FORMULA_RE.test(line) ||
    FORMULA_INLINE_RE.test(line) ||
    HEADING_RE.test(line) ||
    TODO_RE.test(line) ||
    BULLET_RE.test(line) ||
    ORDERED_RE.test(line) ||
    QUOTE_RE.test(line) ||
    DIVIDER_RE.test(line) ||
    IMAGE_RE.test(line) ||
    /^\s*\|/.test(line)
  )
}

function indentOf(spaces) {
  return Math.max(0, Math.min(3, Math.floor(String(spaces || '').replace(/\t/g, '  ').length / 2)))
}

function splitParams(value) {
  return String(value || '')
    .split('|')
    .map((item) => item.trim())
}

function containerBlock(type, param, inner) {
  switch (type) {
    case 'callout': {
      const parts = param.split(/\s+/).filter(Boolean)
      const emoji = parts[0] || CALLOUT_EMOJIS[0]
      const color = CALLOUT_COLORS.includes(parts[1]) ? parts[1] : 'blue'
      return makeBlock('callout', { text: inner, emoji, color })
    }
    case 'columns': {
      const groups = [[]]
      for (const line of inner.split('\n')) {
        if (/^\s*===\s*$/.test(line)) groups.push([])
        else groups[groups.length - 1].push(line)
      }
      const columns = groups.map((group) => group.join('\n').trim())
      while (columns.length < 2) columns.push('')
      return makeBlock('columns', { columns: columns.slice(0, 3) })
    }
    case 'sync': {
      const id = param.trim()
      return makeBlock('sync', { syncId: /^syn_[0-9a-f]{12}$/.test(id) ? id : '', text: inner })
    }
    case 'button': {
      const [label = '', url = ''] = splitParams(param)
      return makeBlock('button', { label, url })
    }
    case 'link': {
      const [title = '', url = ''] = splitParams(param)
      return makeBlock('link', { title, url })
    }
    case 'file': {
      const [name = '', url = '', size = '0', mime = ''] = splitParams(param)
      return makeBlock('file', { name, url, size: Number(size) || 0, mime })
    }
    case 'subpages':
      return makeBlock('subpages')
    case 'toc':
      return makeBlock('toc')
    case 'flow': {
      const graph = normalizeGraph(inner)
      if (graph) return makeBlock('flow', { graph, legacy: false, raw: '' })
      return makeBlock('flow', { graph: null, legacy: true, raw: inner })
    }
    case 'mindmap': {
      const mindmap = normalizeMindmap(inner)
      return makeBlock('mindmap', { mindmap: mindmap || defaultMindmap() })
    }
    case 'bitable': {
      let data = makeBitable()
      try {
        const parsed = JSON.parse(inner)
        if (parsed && typeof parsed === 'object' && Array.isArray(parsed.records)) data = parsed
      } catch {
        data = makeBitable()
      }
      return makeBlock('bitable', { data })
    }
    default:
      return null
  }
}

export function parseBlocks(markdown) {
  const lines = String(markdown || '').replace(/\r\n?/g, '\n').split('\n')
  const blocks = []
  let i = 0
  while (i < lines.length) {
    const line = lines[i]
    if (!line.trim()) {
      i += 1
      continue
    }
    if (EMPTY_PARAGRAPH_RE.test(line)) {
      blocks.push(makeBlock('p'))
      i += 1
      continue
    }
    let match = CONTAINER_RE.exec(line)
    if (match) {
      const type = match[1].toLowerCase()
      const param = match[2] || ''
      let end = i + 1
      while (end < lines.length && !CONTAINER_END_RE.test(lines[end])) end += 1
      if (end < lines.length) {
        const block = containerBlock(type, param, lines.slice(i + 1, end).join('\n').trim())
        if (block) {
          blocks.push(block)
          i = end + 1
          continue
        }
      }
    }
    match = FENCE_RE.exec(line)
    if (match) {
      const fence = match[2]
      const lang = match[3] || ''
      const body = []
      let end = i + 1
      while (end < lines.length && !new RegExp(`^\\s*${fence[0]}{${fence.length},}\\s*$`).test(lines[end])) {
        body.push(lines[end])
        end += 1
      }
      blocks.push(makeBlock('code', { text: body.join('\n'), lang }))
      i = end < lines.length ? end + 1 : end
      continue
    }
    if (FORMULA_RE.test(line)) {
      const body = []
      let end = i + 1
      while (end < lines.length && !FORMULA_RE.test(lines[end])) {
        body.push(lines[end])
        end += 1
      }
      blocks.push(makeBlock('formula', { text: body.join('\n').trim() }))
      i = end < lines.length ? end + 1 : end
      continue
    }
    match = FORMULA_INLINE_RE.exec(line)
    if (match) {
      blocks.push(makeBlock('formula', { text: match[1].trim() }))
      i += 1
      continue
    }
    match = HEADING_RE.exec(line)
    if (match) {
      blocks.push(makeBlock(`h${match[1].length}`, { text: match[2] }))
      i += 1
      continue
    }
    if (/^\s*\|/.test(line) && i + 1 < lines.length && TABLE_DELIM_RE.test(lines[i + 1])) {
      const rows = [splitRow(line)]
      let end = i + 2
      while (end < lines.length && /^\s*\|/.test(lines[end])) {
        rows.push(splitRow(lines[end]))
        end += 1
      }
      const width = Math.max(1, ...rows.map((row) => row.length))
      blocks.push(makeBlock('table', { rows: rows.map((row) => row.concat(Array(width - row.length).fill(''))) }))
      i = end
      continue
    }
    match = TODO_RE.exec(line)
    if (match) {
      blocks.push(makeBlock('todo', { text: match[4], checked: match[3].toLowerCase() === 'x', indent: indentOf(match[1]) }))
      i += 1
      continue
    }
    match = BULLET_RE.exec(line)
    if (match) {
      blocks.push(makeBlock('bullet', { text: match[3], indent: indentOf(match[1]) }))
      i += 1
      continue
    }
    match = ORDERED_RE.exec(line)
    if (match) {
      blocks.push(makeBlock('ordered', { text: match[3], indent: indentOf(match[1]) }))
      i += 1
      continue
    }
    if (QUOTE_RE.test(line)) {
      const body = []
      while (i < lines.length && QUOTE_RE.test(lines[i])) {
        body.push(QUOTE_RE.exec(lines[i])[1])
        i += 1
      }
      blocks.push(makeBlock('quote', { text: body.join('\n') }))
      continue
    }
    if (DIVIDER_RE.test(line)) {
      blocks.push(makeBlock('divider'))
      i += 1
      continue
    }
    match = IMAGE_RE.exec(line)
    if (match) {
      blocks.push(makeBlock('image', { alt: match[1], src: match[2] }))
      i += 1
      continue
    }
    const body = []
    while (i < lines.length && lines[i].trim() && !startsBlock(lines[i])) {
      body.push(lines[i])
      i += 1
    }
    if (!body.length) {
      body.push(lines[i])
      i += 1
    }
    blocks.push(makeBlock('p', { text: body.join('\n').trim() }))
  }
  return blocks.length ? blocks : [makeBlock('p')]
}

function escapeBlockStart(line) {
  return line.replace(/^(\s*)(#{1,6}(?=\s)|[-*+](?=\s)|\d+[.)](?=\s)|>|:::|\||```|~~~|\$\$|(-{3,})|(\*{3,})|(_{3,}))/, (all, space, marker) => `${space}\\${marker}`)
}

function escapeTextLines(text) {
  return String(text || '')
    .split('\n')
    .map(escapeBlockStart)
    .join('\n')
}

function tableCell(text) {
  return String(text || '').replace(/\|/g, '\\|').replace(/\n/g, '<br>')
}

function serializeBlock(block) {
  const type = block.type
  const text = String(block.text || '')
  if (type === 'p') return text.trim() ? escapeTextLines(text) : null
  if (HEADING_TYPES.has(type)) return text.trim() ? `${'#'.repeat(Number(type[1]))} ${escapeTextLines(text)}` : null
  if (type === 'bullet') return text.trim() ? `${'   '.repeat(block.indent || 0)}- ${escapeTextLines(text)}` : null
  if (type === 'ordered') return text.trim() ? `${'   '.repeat(block.indent || 0)}1. ${escapeTextLines(text)}` : null
  if (type === 'todo') return text.trim() || block.checked ? `${'   '.repeat(block.indent || 0)}- [${block.checked ? 'x' : ' '}] ${escapeTextLines(text)}` : null
  if (type === 'quote') {
    if (!text.trim()) return null
    return text.split('\n').map((line) => `> ${escapeTextLines(line)}`).join('\n')
  }
  if (type === 'code') {
    const fence = text.includes('```') ? '````' : '```'
    return `${fence}${block.lang || ''}\n${text}\n${fence}`
  }
  if (type === 'divider') return '---'
  if (type === 'table') {
    const rows = (block.rows || []).filter((row) => Array.isArray(row))
    if (!rows.length) return null
    const width = Math.max(1, ...rows.map((row) => row.length))
    const normalized = rows.map((row) => row.concat(Array(width - row.length).fill('')).map(tableCell))
    const [head, ...body] = normalized
    return [head, head.map(() => '---'), ...body].map((row) => `| ${row.join(' | ')} |`).join('\n')
  }
  if (type === 'image') return block.src ? `![${block.alt || ''}](${block.src})` : null
  if (type === 'callout') {
    if (!text.trim()) return null
    return `::: callout ${block.emoji || CALLOUT_EMOJIS[0]} ${block.color || 'blue'}\n${escapeTextLines(text)}\n:::`
  }
  if (type === 'columns') {
    const columns = (block.columns || []).map((column) => escapeTextLines(String(column || '').trim()))
    if (!columns.some(Boolean)) return null
    return `::: columns\n${columns.join('\n===\n')}\n:::`
  }
  if (type === 'sync') {
    if (!block.syncId) return text.trim() ? escapeTextLines(text) : null
    return `::: sync ${block.syncId}\n${escapeTextLines(text)}\n:::`
  }
  if (type === 'button') return block.label || block.url ? `::: button ${block.label || ''} | ${block.url || ''}` : null
  if (type === 'link') return block.url ? `::: link ${block.title || ''} | ${block.url}` : null
  if (type === 'file') {
    return block.url ? `::: file ${block.name || ''} | ${block.url} | ${Number(block.size) || 0} | ${block.mime || ''}` : null
  }
  if (type === 'subpages') return '::: subpages'
  if (type === 'toc') return '::: toc'
  if (type === 'flow') {
    if (block.graph && Array.isArray(block.graph.nodes)) {
      return `::: flow\n${serializeFlow(block.graph)}\n:::`
    }
    if (block.legacy || block.raw) {
      return `::: flow\n${String(block.raw || block.text || '').trim()}\n:::`
    }
    return null
  }
  if (type === 'mindmap') {
    if (block.mindmap) return `::: mindmap\n${serializeMindmap(block.mindmap)}\n:::`
    return null
  }
  if (type === 'formula') return text.trim() ? `$$\n${text.trim()}\n$$` : null
  if (type === 'bitable') return `::: bitable\n${JSON.stringify(block.data || makeBitable())}\n:::`
  return text.trim() ? escapeTextLines(text) : null
}

export function serializeBlocks(blocks) {
  const out = []
  let previous = null
  let hasContent = false
  for (const block of blocks || []) {
    let text = serializeBlock(block)
    if (text === null && block && block.type === 'p' && !String(block.text || '').trim()) {
      text = EMPTY_PARAGRAPH
    }
    if (text === null) continue
    if (text !== EMPTY_PARAGRAPH) hasContent = true
    const join = previous && LIST_TYPES.has(block.type) && previous.type === block.type
    if (out.length && !join) out.push('')
    out.push(text)
    previous = block
  }
  if (!hasContent) return ''
  return `${out.join('\n')}\n`
}

export function blocksToMarkdown(blocks) {
  return serializeBlocks(blocks)
}

export function escapeHtml(text) {
  return String(text ?? '').replace(/[&<>"']/g, (ch) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' })[ch])
}

const SANITIZE_CONFIG = {
  ADD_TAGS: ['u', 'mark', 'font', 'br', 'input'],
  ADD_ATTR: ['style', 'color', 'target', 'rel', 'data-kb', 'checked', 'type', 'disabled', 'colspan', 'rowspan']
}

export function sanitize(html) {
  return DOMPurify.sanitize(html, SANITIZE_CONFIG)
}

export function inlineToHtml(text) {
  const source = String(text || '')
  if (!source) return ''
  let html = ''
  try {
    html = marked.parseInline(source)
  } catch {
    html = escapeHtml(source)
  }
  return sanitize(html)
}

export function markdownToHtml(text) {
  let html = ''
  try {
    html = marked.parse(String(text || ''))
  } catch {
    html = ''
  }
  return sanitize(html)
}

function escapeInline(text) {
  return String(text || '')
    .replace(/[\\`*_~\[\]]/g, (ch) => `\\${ch}`)
    .replace(/<(?=[a-zA-Z/])/g, '\\<')
}

function colorOf(style, prop) {
  const match = new RegExp(`(?:^|;)\\s*${prop}\\s*:\\s*([^;]+)`, 'i').exec(style || '')
  if (!match) return ''
  const value = match[1].trim()
  if (/^transparent$/i.test(value)) return ''
  if (/^#[0-9a-f]{3,8}$/i.test(value)) return value.toLowerCase()
  const rgba = /^rgba?\(\s*(\d+)[,\s]+(\d+)[,\s]+(\d+)(?:[,\s/]+([0-9.]+))?\s*\)/i.exec(value)
  if (rgba) {
    if (rgba[4] !== undefined && Number(rgba[4]) === 0) return ''
    return `#${[rgba[1], rgba[2], rgba[3]].map((part) => Number(part).toString(16).padStart(2, '0')).join('')}`
  }
  return ''
}

function styleWrapper(tag, node, inner) {
  const style = (node.getAttribute && node.getAttribute('style')) || ''
  const color = colorOf(style, 'color')
  const background = colorOf(style, 'background-color') || colorOf(style, 'background')
  const bold = /font-weight\s*:\s*(bold|[6-9]00)/i.test(style)
  const italic = /font-style\s*:\s*italic/i.test(style)
  const strike = /text-decoration[^;]*line-through/i.test(style)
  const underline = /text-decoration[^;]*underline/i.test(style)
  let out = inner
  if (bold && out.trim()) out = `**${out}**`
  if (italic && out.trim()) out = `*${out}*`
  if (strike && out.trim()) out = `~~${out}~~`
  if (underline && out.trim()) out = `<u>${out}</u>`
  const parts = []
  if (color) parts.push(`color:${color}`)
  if (background) parts.push(`background-color:${background}`)
  const name = tag === 'font' ? 'span' : tag
  return parts.length ? `<${name} style="${parts.join(';')}">${out}</${name}>` : out
}

function styleColors(node) {
  const style = (node.getAttribute && node.getAttribute('style')) || ''
  const parts = []
  const color = colorOf(style, 'color')
  const background = colorOf(style, 'background-color') || colorOf(style, 'background')
  if (color) parts.push(`color:${color}`)
  if (background) parts.push(`background-color:${background}`)
  return parts
}

function paint(text, node) {
  const parts = styleColors(node)
  return parts.length && text.trim() ? `<span style="${parts.join(';')}">${text}</span>` : text
}

export function nodeToInline(node) {
  if (!node) return ''
  if (node.nodeType === 3) return escapeInline((node.nodeValue || '').replace(/\u00a0/g, ' '))
  if (node.nodeType !== 1) return ''
  const tag = node.tagName.toLowerCase()
  if (tag === 'br') return '\n'
  const inner = Array.from(node.childNodes).map(nodeToInline).join('')
  if (node.classList && node.classList.contains('kb-comment-mark')) return inner
  switch (tag) {
    case 'b':
    case 'strong':
      return inner.trim() ? `**${paint(inner, node)}**` : inner
    case 'i':
    case 'em':
      return inner.trim() ? `*${paint(inner, node)}*` : inner
    case 's':
    case 'del':
    case 'strike':
      return inner.trim() ? `~~${paint(inner, node)}~~` : inner
    case 'u':
      return inner.trim() ? `<u>${paint(inner, node)}</u>` : inner
    case 'code':
      return inner ? `\`${inner.replace(/`/g, '\\`')}\`` : ''
    case 'a': {
      const href = node.getAttribute('href') || ''
      if (!href || !inner.trim()) return inner
      return `[${paint(inner, node)}](${href})`
    }
    case 'img': {
      const src = node.getAttribute('data-kb-src') || node.getAttribute('src') || ''
      return src ? `![${node.getAttribute('alt') || ''}](${src})` : ''
    }
    case 'span':
    case 'mark':
    case 'font':
      return inner ? styleWrapper(tag, node, inner) : ''
    default:
      return inner
  }
}

export function htmlToInline(html) {
  const holder = document.createElement('div')
  holder.innerHTML = html || ''
  return Array.from(holder.childNodes).map(nodeToInline).join('')
}

export function elementToInline(element) {
  if (!element) return ''
  return Array.from(element.childNodes).map(nodeToInline).join('').replace(/[ \t]+\n/g, '\n')
}

const BLOCK_TAGS = new Set(['div', 'p', 'ul', 'ol', 'li', 'h1', 'h2', 'h3', 'h4', 'h5', 'h6', 'blockquote', 'pre', 'table', 'hr', 'figure', 'section', 'article', 'header', 'footer', 'main', 'aside'])

function blockChildrenMd(nodes) {
  return Array.from(nodes || []).map((node) => blockNodeMd(node)).join('')
}

function blockNodeMd(node) {
  if (!node) return ''
  if (node.nodeType === 3) {
    const text = (node.nodeValue || '').replace(/\u00a0/g, ' ').replace(/\s+/g, ' ')
    return text.trim() ? `${escapeInline(text.trim())}\n\n` : ''
  }
  if (node.nodeType !== 1) return ''
  const tag = node.tagName.toLowerCase()
  const inline = () => Array.from(node.childNodes).map(nodeToInline).join('').trim()
  const hasBlockChild = () => Array.from(node.children).some((child) => BLOCK_TAGS.has(child.tagName.toLowerCase()))
  if (/^h[1-6]$/.test(tag)) {
    const text = inline()
    return text ? `${'#'.repeat(Number(tag[1]))} ${text}\n\n` : ''
  }
  if (tag === 'p') {
    const text = inline()
    return text ? `${text}\n\n` : ''
  }
  if (tag === 'br') return '\n'
  if (tag === 'ul' || tag === 'ol') {
    const lines = []
    Array.from(node.children).forEach((li, index) => {
      if (li.tagName.toLowerCase() !== 'li') return
      const marker = tag === 'ol' ? `${index + 1}. ` : '- '
      const parts = blockChildrenMd(li.childNodes).trim().split('\n').filter(Boolean)
      if (!parts.length) {
        lines.push(marker.trimEnd())
        return
      }
      lines.push(`${marker}${parts[0]}`)
      for (const extra of parts.slice(1)) lines.push(`  ${extra}`)
    })
    return lines.length ? `${lines.join('\n')}\n\n` : ''
  }
  if (tag === 'li') {
    const text = blockChildrenMd(node.childNodes).trim()
    return text ? `- ${text}\n` : ''
  }
  if (tag === 'blockquote') {
    const inner = blockChildrenMd(node.childNodes).trim()
    return inner ? `${inner.split('\n').map((line) => `> ${line}`).join('\n')}\n\n` : ''
  }
  if (tag === 'pre') {
    const code = (node.textContent || '').replace(/\n+$/, '')
    return `\`\`\`\n${code}\n\`\`\`\n\n`
  }
  if (tag === 'hr') return '---\n\n'
  if (tag === 'table') return `${tableToMd(node)}\n\n`
  if (hasBlockChild()) return blockChildrenMd(node.childNodes)
  const text = inline()
  return text ? `${text}\n\n` : ''
}

function tableToMd(table) {
  const rows = Array.from(table.querySelectorAll('tr'))
  if (!rows.length) return ''
  const cells = rows.map((tr) =>
    Array.from(tr.children).map((cell) => Array.from(cell.childNodes).map(nodeToInline).join('').trim().replace(/\|/g, '\\|').replace(/\n+/g, ' '))
  )
  const width = Math.max(...cells.map((row) => row.length))
  const normalized = cells.map((row) => row.concat(Array(width - row.length).fill('')))
  const [head, ...body] = normalized
  return [head, head.map(() => '---'), ...body].map((row) => `| ${row.join(' | ')} |`).join('\n')
}

export function htmlToMarkdown(html) {
  const holder = document.createElement('div')
  holder.innerHTML = sanitize(html || '')
  return blockChildrenMd(holder.childNodes).replace(/[ \t]+\n/g, '\n').replace(/\n{3,}/g, '\n\n').trim()
}

export function blockPlainText(block) {
  if (!block) return ''
  if (TEXT_TYPES.has(block.type) || block.type === 'code' || block.type === 'formula') {
    return String(block.text || '').replace(/[*_`~<>\[\]()]/g, '')
  }
  if (block.type === 'flow') return flowPlainText(block.graph) || String(block.text || '')
  if (block.type === 'mindmap') return mindmapPlainText(block.mindmap)
  if (block.type === 'table') return (block.rows || []).map((row) => row.join(' ')).join(' ')
  if (block.type === 'columns') return (block.columns || []).join(' ')
  if (block.type === 'bitable') return (block.data?.records || []).map((record) => `${record.title || ''} ${record.owner || ''} ${record.note || ''}`).join(' ')
  if (block.type === 'link') return `${block.title || ''} ${block.url || ''}`
  if (block.type === 'button') return `${block.label || ''} ${block.url || ''}`
  if (block.type === 'file') return block.name || ''
  if (block.type === 'image') return block.alt || ''
  return ''
}

export function blocksPlainText(blocks) {
  return (blocks || []).map(blockPlainText).filter(Boolean).join('\n')
}

export function wordCount(text) {
  return String(text || '').replace(/\s+/g, '').length
}

export function extractHeadings(blocks) {
  const out = []
  for (const block of blocks || []) {
    if (!HEADING_TYPES.has(block.type)) continue
    const text = blockPlainText(block).trim()
    if (!text) continue
    out.push({ id: block.id, level: Number(block.type[1]), text })
  }
  return out
}

export function parseFlow(text) {
  const nodes = []
  const edges = []
  const index = new Map()
  const ensure = (label) => {
    const name = label.trim()
    if (!name) return null
    if (!index.has(name)) {
      index.set(name, nodes.length)
      nodes.push({ id: nodes.length, label: name, level: 0 })
    }
    return index.get(name)
  }
  for (const raw of String(text || '').split('\n')) {
    const line = raw.trim()
    if (!line || line.startsWith('#')) continue
    const parts = line.split(/\s*(?:->|→|=>)\s*/).filter(Boolean)
    if (parts.length < 2) {
      ensure(line)
      continue
    }
    for (let i = 0; i < parts.length - 1; i += 1) {
      const from = ensure(parts[i])
      const to = ensure(parts[i + 1])
      if (from === null || to === null) continue
      edges.push({ from, to })
    }
  }
  const order = nodes.map((node) => node.id)
  const incoming = new Map(nodes.map((node) => [node.id, 0]))
  for (const edge of edges) incoming.set(edge.to, (incoming.get(edge.to) || 0) + 1)
  let frontier = order.filter((id) => (incoming.get(id) || 0) === 0)
  const seen = new Set()
  let level = 0
  while (frontier.length && level < 24) {
    const next = []
    for (const id of frontier) {
      if (seen.has(id)) continue
      seen.add(id)
      nodes[id].level = level
      for (const edge of edges) {
        if (edge.from !== id) continue
        incoming.set(edge.to, (incoming.get(edge.to) || 1) - 1)
        if ((incoming.get(edge.to) || 0) <= 0) next.push(edge.to)
      }
    }
    frontier = next
    level += 1
  }
  for (const node of nodes) {
    if (!seen.has(node.id)) node.level = level
  }
  return { nodes, edges }
}

export function flowToSvg(text) {
  const { nodes, edges } = parseFlow(text)
  if (!nodes.length) return '<div class="kb-flow-empty">输入「A -&gt; B -&gt; C」开始绘制流程图</div>'
  const layers = new Map()
  for (const node of nodes) {
    if (!layers.has(node.level)) layers.set(node.level, [])
    layers.get(node.level).push(node)
  }
  const boxW = 150
  const boxH = 52
  const gapX = 44
  const gapY = 66
  const pad = 24
  const widthOf = (count) => count * boxW + (count - 1) * gapX
  const maxCount = Math.max(1, ...Array.from(layers.values()).map((layer) => layer.length))
  const width = Math.max(widthOf(maxCount) + pad * 2, 320)
  const height = layers.size * boxH + (layers.size - 1) * gapY + pad * 2
  const pos = new Map()
  let row = 0
  for (const level of Array.from(layers.keys()).sort((a, b) => a - b)) {
    const layer = layers.get(level)
    const rowWidth = widthOf(layer.length)
    const startX = (width - rowWidth) / 2
    layer.forEach((node, column) => {
      pos.set(node.id, { x: startX + column * (boxW + gapX), y: pad + row * (boxH + gapY) })
    })
    row += 1
  }
  const paths = edges
    .map((edge) => {
      const a = pos.get(edge.from)
      const b = pos.get(edge.to)
      if (!a || !b) return ''
      const x1 = a.x + boxW / 2
      const y1 = a.y + boxH
      const x2 = b.x + boxW / 2
      const y2 = b.y
      if (Math.abs(a.y - b.y) < 1) {
        const left = a.x < b.x ? a.x + boxW : a.x
        const right = a.x < b.x ? b.x : b.x + boxW
        const y = a.y + boxH / 2
        return `<path d="M${left} ${y} L${right} ${y}" class="kb-flow-edge" marker-end="url(#kb-flow-arrow)"/>`
      }
      const mid = (y1 + y2) / 2
      return `<path d="M${x1} ${y1} C${x1} ${mid} ${x2} ${mid} ${x2} ${y2}" class="kb-flow-edge" marker-end="url(#kb-flow-arrow)"/>`
    })
    .join('')
  const boxes = nodes
    .map((node) => {
      const p = pos.get(node.id)
      const label = escapeHtml(node.label.length > 12 ? `${node.label.slice(0, 11)}…` : node.label)
      return `<g transform="translate(${p.x} ${p.y})"><rect width="${boxW}" height="${boxH}" rx="10" class="kb-flow-node"/><text x="${boxW / 2}" y="${boxH / 2 + 5}" text-anchor="middle" class="kb-flow-label">${label}</text></g>`
    })
    .join('')
  return `<svg class="kb-flow-svg" viewBox="0 0 ${width} ${height}" width="${width}" height="${height}" xmlns="http://www.w3.org/2000/svg"><defs><marker id="kb-flow-arrow" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse"><path d="M0 0 L10 5 L0 10 z" class="kb-flow-arrow"/></marker></defs>${paths}${boxes}</svg>`
}

export function bitableToHtml(block) {
  const data = block.data || makeBitable()
  const records = Array.isArray(data.records) ? data.records : []
  if (data.view === 'board') {
    const columns = STATUS_OPTIONS.map((status) => {
      const items = records.filter((record) => (record.status || '未开始') === status)
      const cards = items
        .map((record) => `<div class="kb-bd-card"><b>${escapeHtml(record.title || '未命名')}</b><span>${escapeHtml(record.owner || '')}${record.end ? ` · ${escapeHtml(record.end)}` : ''}</span></div>`)
        .join('')
      return `<div class="kb-bd-col"><div class="kb-bd-col-head">${status}<em>${items.length}</em></div>${cards || '<div class="kb-bd-empty">暂无</div>'}</div>`
    })
    return `<div class="kb-bd-board">${columns.join('')}</div>`
  }
  if (data.view === 'gallery') {
    const cards = records
      .map((record) => `<div class="kb-bd-gallery-card"><b>${escapeHtml(record.title || '未命名')}</b><span class="kb-bd-tag">${escapeHtml(record.status || '未开始')}</span><p>${escapeHtml(record.note || '')}</p><small>${escapeHtml(record.owner || '')}${record.end ? ` · 截止 ${escapeHtml(record.end)}` : ''}</small></div>`)
      .join('')
    return `<div class="kb-bd-gallery">${cards || '<div class="kb-bd-empty">暂无记录</div>'}</div>`
  }
  if (data.view === 'gantt') {
    const dated = records.filter((record) => record.start || record.end)
    if (!dated.length) return '<div class="kb-bd-empty">填写开始/结束日期后显示甘特图</div>'
    const stamps = dated.flatMap((record) => [record.start, record.end].filter(Boolean).map((value) => new Date(value).getTime()))
    const min = Math.min(...stamps)
    const max = Math.max(...stamps)
    const span = Math.max(1, max - min)
    const rows = dated
      .map((record) => {
        const start = record.start ? new Date(record.start).getTime() : min
        const end = record.end ? new Date(record.end).getTime() : start
        const left = ((start - min) / span) * 100
        const width = Math.max(4, ((end - start) / span) * 100)
        return `<div class="kb-bd-gantt-row"><span class="kb-bd-gantt-name">${escapeHtml(record.title || '未命名')}</span><div class="kb-bd-gantt-track"><i style="left:${left}%;width:${width}%"></i></div></div>`
      })
      .join('')
    return `<div class="kb-bd-gantt">${rows}</div>`
  }
  const head = '<tr><th>标题</th><th>状态</th><th>负责人</th><th>开始</th><th>结束</th><th>标签</th><th>备注</th></tr>'
  const body = records
    .map(
      (record) =>
        `<tr><td>${escapeHtml(record.title || '')}</td><td>${escapeHtml(record.status || '')}</td><td>${escapeHtml(record.owner || '')}</td><td>${escapeHtml(record.start || '')}</td><td>${escapeHtml(record.end || '')}</td><td>${escapeHtml(record.tag || '')}</td><td>${escapeHtml(record.note || '')}</td></tr>`
    )
    .join('')
  return `<table class="kb-bd-table"><thead>${head}</thead><tbody>${body || '<tr><td colspan="7">暂无记录</td></tr>'}</tbody></table>`
}

export function blocksToHtml(blocks) {
  const out = []
  let orderedCounter = 0
  let orderedIndent = 0
  for (const block of blocks || []) {
    const type = block.type
    const text = inlineToHtml(block.text || '')
    if (type !== 'ordered') orderedCounter = 0
    switch (type) {
      case 'p':
        if (block.text && block.text.trim()) out.push(`<p>${text}</p>`)
        break
      case 'h1':
      case 'h2':
      case 'h3':
      case 'h4':
      case 'h5':
      case 'h6':
        if (block.text && block.text.trim()) out.push(`<${type}>${text}</${type}>`)
        break
      case 'bullet':
        out.push(`<div class="kb-li" style="margin-left:${(block.indent || 0) * 24}px"><span class="kb-li-mark">•</span><span>${text}</span></div>`)
        break
      case 'ordered':
        orderedCounter = orderedIndent === (block.indent || 0) ? orderedCounter + 1 : 1
        orderedIndent = block.indent || 0
        out.push(`<div class="kb-li" style="margin-left:${(block.indent || 0) * 24}px"><span class="kb-li-mark">${orderedCounter}.</span><span>${text}</span></div>`)
        break
      case 'todo':
        out.push(
          `<div class="kb-li kb-todo${block.checked ? ' done' : ''}" style="margin-left:${(block.indent || 0) * 24}px"><span class="kb-li-mark">${block.checked ? '☑' : '☐'}</span><span>${text}</span></div>`
        )
        break
      case 'quote':
        out.push(`<blockquote>${text}</blockquote>`)
        break
      case 'code':
        out.push(`<pre data-lang="${escapeHtml(block.lang || '')}"><code>${escapeHtml(block.text || '')}</code></pre>`)
        break
      case 'divider':
        out.push('<hr>')
        break
      case 'table': {
        const rows = block.rows || []
        if (!rows.length) break
        const [head, ...body] = rows
        out.push(
          `<table><thead><tr>${head.map((cell) => `<th>${inlineToHtml(cell)}</th>`).join('')}</tr></thead><tbody>${body
            .map((row) => `<tr>${row.map((cell) => `<td>${inlineToHtml(cell)}</td>`).join('')}</tr>`)
            .join('')}</tbody></table>`
        )
        break
      }
      case 'image':
        if (block.src) out.push(`<figure class="kb-figure"><img src="${escapeHtml(block.src)}" alt="${escapeHtml(block.alt || '')}" style="width:${Number(block.width) || 100}%"><figcaption>${escapeHtml(block.alt || '')}</figcaption></figure>`)
        break
      case 'callout':
        out.push(`<div class="kb-callout kb-callout-${escapeHtml(block.color || 'blue')}"><span class="kb-callout-emoji">${escapeHtml(block.emoji || '💡')}</span><div>${text}</div></div>`)
        break
      case 'columns':
        out.push(`<div class="kb-columns">${(block.columns || []).map((column) => `<div class="kb-column">${markdownToHtml(column)}</div>`).join('')}</div>`)
        break
      case 'sync':
        out.push(`<div class="kb-sync"><span class="kb-sync-badge">同步块</span><div>${text}</div></div>`)
        break
      case 'button':
        out.push(`<a class="kb-button-block" href="${escapeHtml(block.url || '#')}" target="_blank" rel="noopener">${escapeHtml(block.label || '按钮')}</a>`)
        break
      case 'link':
        out.push(
          `<a class="kb-link-card" href="${escapeHtml(block.url || '#')}" target="_blank" rel="noopener"><b>${escapeHtml(block.title || block.url || '')}</b><span>${escapeHtml(block.url || '')}</span></a>`
        )
        break
      case 'file':
        out.push(
          `<a class="kb-file-card" href="${escapeHtml(block.url || '#')}" target="_blank" rel="noopener"><b>${escapeHtml(block.name || '附件')}</b><span>${formatSize(block.size)}</span></a>`
        )
        break
      case 'formula':
        out.push(`<div class="kb-formula" data-latex="${escapeHtml(block.text || '')}">${escapeHtml(block.text || '')}</div>`)
        break
      case 'subpages':
        out.push('<div class="kb-subpages-placeholder">子页面列表</div>')
        break
      case 'toc':
        out.push('<div class="kb-toc-placeholder">目录</div>')
        break
      case 'flow':
        out.push(`<div class="kb-flow">${block.graph ? flowToStaticSvg(block.graph) : '<div class="kb-flow-empty">旧版流程图已停用，请重新插入流程图</div>'}</div>`)
        break
      case 'mindmap':
        out.push(`<div class="kb-mindmap">${mindmapToStaticSvg(block.mindmap)}</div>`)
        break
      case 'bitable':
        out.push(`<div class="kb-bitable">${bitableToHtml(block)}</div>`)
        break
      default:
        if (block.text) out.push(`<p>${text}</p>`)
    }
  }
  return out.join('\n')
}

export function formatSize(bytes) {
  const value = Number(bytes) || 0
  if (value < 1024) return `${value} B`
  if (value < 1024 * 1024) return `${(value / 1024).toFixed(1)} KB`
  return `${(value / 1024 / 1024).toFixed(1)} MB`
}

export function documentToStandaloneHtml(title, blocks) {
  const body = blocksToHtml(blocks)
  return `<!doctype html><html lang="zh-CN"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>${escapeHtml(title || '未命名文档')}</title><style>
body{margin:0;padding:48px 24px;background:#fff;color:#1f2329;font:16px/1.75 -apple-system,"PingFang SC","Microsoft YaHei",sans-serif}
main{max-width:780px;margin:0 auto}
h1{font-size:32px;line-height:1.3;margin:0 0 24px}
h2{font-size:24px;margin:28px 0 12px}
h3{font-size:19px;margin:24px 0 10px}
p{margin:.7em 0}
img{max-width:100%;border-radius:10px}
figure{margin:1em 0;text-align:center}figcaption{font-size:12px;color:#8f959e;margin-top:6px}
blockquote{margin:1em 0;padding:6px 16px;border-left:3px solid #3370ff;background:#f5f6f7;color:#646a73}
pre{background:#10141c;color:#e6edf7;padding:14px 16px;border-radius:10px;overflow:auto}
code{font-family:Consolas,monospace;font-size:.9em}
table{border-collapse:collapse;width:100%;margin:1em 0}
th,td{border:1px solid #dee0e3;padding:8px 12px;text-align:left}
th{background:#f5f6f7}
hr{border:none;border-top:1px solid #dee0e3;margin:1.6em 0}
.kb-li{display:flex;gap:8px;margin:.3em 0}.kb-li-mark{min-width:18px;color:#646a73}
.kb-todo.done span:last-child{color:#8f959e;text-decoration:line-through}
.kb-callout{display:flex;gap:10px;padding:12px 14px;border-radius:10px;background:#e1eaff;margin:1em 0}
.kb-callout-green{background:#e3f9e9}.kb-callout-yellow{background:#fff4d6}.kb-callout-red{background:#fdecee}.kb-callout-purple{background:#efe6ff}.kb-callout-gray{background:#f2f3f5}
.kb-columns{display:flex;gap:16px}.kb-column{flex:1;min-width:0}
.kb-link-card,.kb-file-card{display:flex;flex-direction:column;gap:4px;padding:12px 14px;border:1px solid #dee0e3;border-radius:10px;text-decoration:none;color:#1f2329;margin:1em 0}
.kb-link-card span,.kb-file-card span{font-size:12px;color:#8f959e}
.kb-button-block{display:inline-block;padding:8px 18px;border-radius:8px;background:#3370ff;color:#fff;text-decoration:none}
.kb-sync{border:1px dashed #3370ff;border-radius:10px;padding:10px 14px;margin:1em 0}.kb-sync-badge{font-size:11px;color:#3370ff}
.kb-flow-svg,.kb-mindmap-svg{max-width:100%;height:auto}
.kb-bd-table{font-size:13px}.kb-bd-board{display:flex;gap:12px;overflow:auto}.kb-bd-col{min-width:180px;flex:1;background:#f5f6f7;border-radius:10px;padding:10px}.kb-bd-card{background:#fff;border-radius:8px;padding:10px;margin-top:8px;display:flex;flex-direction:column;gap:4px;font-size:13px}
.kb-bd-gallery{display:grid;grid-template-columns:repeat(auto-fill,minmax(180px,1fr));gap:12px}.kb-bd-gallery-card{border:1px solid #dee0e3;border-radius:10px;padding:12px;display:flex;flex-direction:column;gap:6px}
.kb-bd-gantt-row{display:flex;align-items:center;gap:12px;margin:6px 0}.kb-bd-gantt-name{width:140px;font-size:13px}.kb-bd-gantt-track{flex:1;height:10px;background:#f2f3f5;border-radius:6px;position:relative}.kb-bd-gantt-track i{position:absolute;top:0;bottom:0;background:#3370ff;border-radius:6px}
</style></head><body><main><h1>${escapeHtml(title || '未命名文档')}</h1>${body}</main></body></html>`
}
