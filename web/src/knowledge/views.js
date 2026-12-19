import {
  CALLOUT_EMOJIS,
  CALLOUT_COLORS,
  STATUS_OPTIONS,
  BITABLE_VIEWS,
  newId,
  newSyncId,
  inlineToHtml,
  elementToInline,
  markdownToHtml,
  bitableToHtml,
  formatSize
} from './markdown.js'
import { defaultFlowGraph } from './flow/schema.js'
import { defaultMindmap } from './mindmap/schema.js'
import { el, autoGrow, ICON_PLUS, ICON_FILE, ICON_LINK, ICON_SYNC, ICON_PAGE } from './dom.js'
import { knowledgeAssetUrl } from '../api/client.js'

const CODE_LANGS = ['', 'javascript', 'js', 'typescript', 'ts', 'jsx', 'tsx', 'python', 'py', 'java', 'go', 'rust', 'c', 'cpp', 'c++', 'csharp', 'cs', 'php', 'ruby', 'swift', 'kotlin', 'sql', 'bash', 'sh', 'shell', 'powershell', 'json', 'yaml', 'yml', 'xml', 'html', 'vue', 'css', 'scss', 'markdown', 'md', 'diff', 'text']
const VIEW_LABELS = { table: '表格', board: '看板', gantt: '甘特图', gallery: '画册' }

function blockHistoryKey(kind, block, editor) {
  const match = /#\/knowledge\/doc\/([^/?#]+)/.exec(window.location.hash || '')
  const docId = match ? decodeURIComponent(match[1]) : 'local'
  const index = typeof editor?.indexOf === 'function' ? editor.indexOf(block.id) : -1
  return `haoyuan:kb-history:${kind}:${docId}:${index}`
}

function fillLanguages(select, current) {
  const langs = CODE_LANGS.includes(current) || !current ? CODE_LANGS : [...CODE_LANGS, current]
  for (const lang of langs) {
    const option = el('option', '', { value: lang })
    option.textContent = lang || '纯文本'
    select.append(option)
  }
  select.value = current || ''
}

export function decorateImages(root) {
  for (const img of root.querySelectorAll('img')) {
    const raw = img.getAttribute('data-kb-src') || img.getAttribute('src') || ''
    if (!raw || img.getAttribute('data-kb-src') === raw) continue
    img.setAttribute('data-kb-src', raw)
    img.setAttribute('src', knowledgeAssetUrl(raw))
  }
}

let katexLoader = null
let katexInstance = null

function loadKatex() {
  if (!katexLoader) {
    katexLoader = Promise.all([import('katex'), import('katex/dist/katex.min.css')]).then(([module]) => {
      katexInstance = module.default || module
      return katexInstance
    })
  }
  return katexLoader
}

export function renderFormula(target, latex) {
  const source = String(latex || '').trim()
  if (!source) {
    target.innerHTML = '<span class="kb-formula-empty">输入 LaTeX 公式，例如 E = mc^2</span>'
    return
  }
  const paint = (katex) => {
    try {
      target.innerHTML = katex.renderToString(source, { throwOnError: false, displayMode: true, output: 'html' })
    } catch {
      target.textContent = source
    }
  }
  if (katexInstance) {
    paint(katexInstance)
    return
  }
  target.textContent = source
  loadKatex()
    .then((katex) => {
      if (target.isConnected) paint(katex)
    })
    .catch(() => {})
}

function textView(block, editor, { placeholder, className = '' } = {}) {
  const body = el('div', `kb-text-wrap ${className}`.trim())
  const textEl = el('div', 'kb-text', {
    contenteditable: editor.editable ? 'true' : 'false',
    spellcheck: 'false',
    'data-placeholder': placeholder ?? (editor.blocks[0] && editor.blocks[0].id === block.id ? editor.opts.placeholder : '')
  })
  textEl.innerHTML = inlineToHtml(block.text)
  decorateImages(textEl)
  body.append(textEl)
  return {
    body,
    textEl,
    read: () => {
      block.text = elementToInline(textEl)
    },
    sync: () => {
      textEl.innerHTML = inlineToHtml(block.text)
      decorateImages(textEl)
    }
  }
}

function listView(block, editor) {
  const view = textView(block, editor, { placeholder: '', className: 'kb-list-text' })
  const wrap = el('div', `kb-list kb-list-${block.type}`)
  const mark = el('span', 'kb-mark')
  if (block.type === 'todo') {
    const box = el('input', 'kb-check', { type: 'checkbox', contenteditable: 'false' })
    box.checked = !!block.checked
    box.addEventListener('change', () => {
      block.checked = box.checked
      wrap.classList.toggle('kb-done', block.checked)
      editor.changed()
    })
    mark.append(box)
  } else {
    mark.textContent = block.type === 'bullet' ? '•' : '1.'
  }
  wrap.append(mark, view.body)
  wrap.classList.toggle('kb-done', !!block.checked)
  view.body = wrap
  return view
}

function quoteView(block, editor) {
  const view = textView(block, editor, { placeholder: '输入引用内容', className: 'kb-quote-text' })
  const wrap = el('div', 'kb-quote')
  wrap.append(view.body)
  view.body = wrap
  return view
}

function calloutView(block, editor) {
  const view = textView(block, editor, { placeholder: '输入高亮内容', className: 'kb-callout-text' })
  const wrap = el('div', `kb-callout kb-callout-${block.color || 'blue'}`)
  const emoji = el('button', 'kb-callout-emoji', { type: 'button', title: '切换图标', contenteditable: 'false' })
  emoji.textContent = block.emoji || CALLOUT_EMOJIS[0]
  emoji.addEventListener('click', () => {
    const index = CALLOUT_EMOJIS.indexOf(block.emoji)
    block.emoji = CALLOUT_EMOJIS[(index + 1) % CALLOUT_EMOJIS.length]
    emoji.textContent = block.emoji
    editor.changed()
  })
  const color = el('button', 'kb-callout-color', { type: 'button', title: '切换颜色', contenteditable: 'false' })
  color.addEventListener('click', () => {
    const index = CALLOUT_COLORS.indexOf(block.color)
    block.color = CALLOUT_COLORS[(index + 1) % CALLOUT_COLORS.length]
    wrap.className = `kb-callout kb-callout-${block.color}`
    editor.changed()
  })
  const main = el('div', 'kb-callout-main')
  main.append(view.body)
  const tools = el('div', 'kb-callout-tools')
  tools.append(emoji, color)
  wrap.append(tools, main)
  view.body = wrap
  return view
}

function syncView(block, editor) {
  const view = textView(block, editor, { placeholder: '输入同步内容', className: 'kb-sync-text' })
  const wrap = el('div', 'kb-sync')
  const badge = el('span', 'kb-sync-badge', { html: `${ICON_SYNC}<span>同步块</span>` })
  wrap.append(badge, view.body)
  view.body = wrap
  if (!block.syncId) block.syncId = newSyncId()
  if (editor.opts.loadSync && !block.text && !block.__loaded) {
    block.__loaded = true
    Promise.resolve(editor.opts.loadSync(block.syncId))
      .then((text) => {
        if (typeof text !== 'string' || !text || block.text) return
        block.text = text
        view.sync()
        editor.changed()
      })
      .catch(() => {})
  }
  view.onRead = () => {
    if (!editor.opts.saveSync || !block.syncId) return
    clearTimeout(editor.syncTimers.get(block.id))
    editor.syncTimers.set(
      block.id,
      setTimeout(() => {
        Promise.resolve(editor.opts.saveSync(block.syncId, block.text)).catch(() => {})
      }, 700)
    )
  }
  return view
}

function codeView(block, editor) {
  const body = el('div', 'kb-code')
  const head = el('div', 'kb-code-head')
  const select = el('select', 'kb-code-lang', { title: '语言' })
  fillLanguages(select, block.lang || '')
  select.addEventListener('change', () => {
    block.lang = select.value
    editor.changed()
  })
  const copy = el('button', 'kb-code-copy', { type: 'button' })
  copy.textContent = '复制'
  copy.addEventListener('click', () => {
    const done = () => {
      copy.textContent = '已复制'
      setTimeout(() => {
        copy.textContent = '复制'
      }, 1400)
    }
    if (navigator.clipboard?.writeText) navigator.clipboard.writeText(block.text || '').then(done).catch(() => {})
  })
  head.append(select, copy)
  if (editor.editable) {
    const area = el('textarea', 'kb-code-text kb-auto', { spellcheck: 'false', placeholder: '输入代码' })
    area.value = block.text || ''
    area.addEventListener('input', () => autoGrow(area))
    area.addEventListener('keydown', (event) => {
      if (event.key !== 'Tab') return
      event.preventDefault()
      const start = area.selectionStart
      area.setRangeText('  ', start, area.selectionEnd, 'end')
      block.text = area.value
      editor.changed()
    })
    body.append(head, area)
    return {
      body,
      read: () => {
        block.text = area.value
      },
      sync: () => {
        area.value = block.text || ''
        select.value = block.lang || ''
        autoGrow(area)
      }
    }
  }
  const pre = el('pre', 'kb-code-pre')
  const code = el('code')
  code.textContent = block.text || ''
  pre.append(code)
  body.append(head, pre)
  return {
    body,
    read: () => {},
    sync: () => {
      code.textContent = block.text || ''
      select.value = block.lang || ''
    }
  }
}

function dividerView() {
  const body = el('div', 'kb-divider')
  body.append(el('hr'))
  return { body, read: () => {}, sync: () => {} }
}

function tableView(block, editor) {
  const body = el('div', 'kb-table-wrap')
  const table = el('table', 'kb-table')
  const tbody = el('tbody')
  const read = () => {
    block.rows = Array.from(tbody.querySelectorAll('tr')).map((row) => Array.from(row.children).map((cell) => elementToInline(cell)))
  }
  const build = () => {
    tbody.innerHTML = ''
    ;(block.rows || []).forEach((row, r) => {
      const tr = el('tr')
      row.forEach((value, c) => {
        const cell = el(r === 0 ? 'th' : 'td', '', {
          contenteditable: editor.editable ? 'true' : 'false',
          spellcheck: 'false',
          'data-r': String(r),
          'data-c': String(c)
        })
        cell.innerHTML = inlineToHtml(value)
        tr.append(cell)
      })
      tbody.append(tr)
    })
  }
  build()
  table.append(tbody)
  body.append(table)
  if (editor.editable) {
    const tools = el('div', 'kb-table-tools')
    const actions = [
      ['行 +', 'row'],
      ['列 +', 'col'],
      ['删行', 'del-row'],
      ['删列', 'del-col'],
      ['删除表格', 'remove']
    ]
    for (const [label, action] of actions) {
      const button = el('button', '', { type: 'button' })
      button.textContent = label
      button.addEventListener('mousedown', (event) => event.preventDefault())
      button.addEventListener('click', () => {
        if (action === 'remove') editor.removeBlock(block.id)
        else editor.tableAction(block, action)
      })
      tools.append(button)
    }
    body.append(tools)
    body.addEventListener('keydown', (event) => {
      const cell = event.target.closest('td, th')
      if (!cell) return
      if (event.key === 'Tab') {
        event.preventDefault()
        const cells = Array.from(tbody.querySelectorAll('td, th'))
        const index = cells.indexOf(cell)
        const next = cells[index + (event.shiftKey ? -1 : 1)]
        if (next) editor.placeOffset(next, 0)
        else if (!event.shiftKey) {
          editor.tableAction(block, 'row')
          const fresh = Array.from(tbody.querySelectorAll('td, th'))
          const target = fresh[Math.min(index + 1, fresh.length - 1)]
          if (target) editor.placeOffset(target, 0)
        }
      } else if (event.key === 'Enter' && !event.shiftKey) {
        event.preventDefault()
        const r = Number(cell.dataset.r)
        const c = Number(cell.dataset.c)
        const below = tbody.querySelector(`tr:nth-child(${r + 2}) > :nth-child(${c + 1})`)
        if (below) {
          editor.placeOffset(below, 0)
          return
        }
        editor.tableAction(block, 'row')
        const rows = tbody.querySelectorAll('tr')
        const target = rows[rows.length - 1]?.children[c]
        if (target) editor.placeOffset(target, 0)
      }
    })
  }
  return {
    body,
    read,
    sync: build,
    activeCell: () => {
      const active = document.activeElement
      if (!active || !tbody.contains(active)) return null
      return { r: Number(active.dataset.r), c: Number(active.dataset.c) }
    }
  }
}

function imageView(block, editor) {
  const body = el('figure', 'kb-image')
  const img = el('img', '', { src: knowledgeAssetUrl(block.src || ''), alt: block.alt || '', draggable: 'false' })
  const applyWidth = () => {
    const width = Number(block.width) || 0
    img.style.width = width > 0 && width < 100 ? `${width}%` : 'auto'
  }
  applyWidth()
  img.addEventListener('click', (event) => {
    if (!editor.editable) return
    event.stopPropagation()
    editor.selectBlock(block.id)
  })
  const caption = el('figcaption', 'kb-image-caption', {
    contenteditable: editor.editable ? 'true' : 'false',
    spellcheck: 'false',
    'data-placeholder': '添加图片说明'
  })
  caption.textContent = block.alt || ''
  caption.addEventListener('input', () => {
    block.alt = caption.textContent.trim()
    img.alt = block.alt
  })
  body.append(img, caption)
  if (editor.editable) {
    const tools = el('div', 'kb-image-tools')
    for (const width of [25, 50, 75, 100]) {
      const button = el('button', '', { type: 'button' })
      button.textContent = `${width}%`
      button.addEventListener('mousedown', (event) => event.preventDefault())
      button.addEventListener('click', () => {
        block.width = width
        applyWidth()
        editor.changed()
      })
      tools.append(button)
    }
    const replace = el('button', '', { type: 'button' })
    replace.textContent = '更换'
    replace.addEventListener('mousedown', (event) => event.preventDefault())
    replace.addEventListener('click', () => editor.opts.onInsertAction('upload-image', { blockId: block.id, replace: true }))
    tools.append(replace)
    body.append(tools)
  }
  return {
    body,
    read: () => {},
    sync: () => {
      img.src = knowledgeAssetUrl(block.src || '')
      img.alt = block.alt || ''
      caption.textContent = block.alt || ''
      applyWidth()
    }
  }
}

function inlineForm(fields) {
  const form = el('div', 'kb-inline-form')
  const inputs = {}
  for (const [key, label, placeholder] of fields) {
    const wrap = el('label', 'kb-inline-field')
    const span = el('span')
    span.textContent = label
    const input = el('input', '', { type: 'text', placeholder })
    wrap.append(span, input)
    form.append(wrap)
    inputs[key] = input
  }
  return { form, inputs }
}

function fileView(block, editor) {
  const body = el('div', 'kb-file')
  const card = el('a', 'kb-file-card', { href: block.url || '#', target: '_blank', rel: 'noopener' })
  const icon = el('span', 'kb-file-icon', { html: ICON_FILE })
  const main = el('span', 'kb-file-main')
  const name = el('b')
  const meta = el('small')
  const paint = () => {
    name.textContent = block.name || '附件'
    card.href = knowledgeAssetUrl(block.url || '') || '#'
    meta.textContent = `${formatSize(block.size)}${block.mime ? ` · ${block.mime.split('/')[1] || block.mime}` : ''}`
  }
  paint()
  main.append(name, meta)
  card.append(icon, main)
  body.append(card)
  const { form, inputs } = inlineForm([
    ['name', '名称', '附件名称'],
    ['url', '链接', 'https://']
  ])
  inputs.name.value = block.name || ''
  inputs.url.value = block.url || ''
  if (editor.editable) body.append(form)
  return {
    body,
    read: () => {
      if (!editor.editable) return
      block.name = inputs.name.value.trim()
      block.url = inputs.url.value.trim()
      paint()
    },
    sync: () => {
      inputs.name.value = block.name || ''
      inputs.url.value = block.url || ''
      paint()
    }
  }
}

function linkView(block, editor) {
  const body = el('div', 'kb-link')
  const card = el('a', 'kb-link-card', { href: block.url || '#', target: '_blank', rel: 'noopener' })
  const icon = el('span', 'kb-link-icon', { html: ICON_LINK })
  const main = el('span', 'kb-link-main')
  const title = el('b')
  const url = el('small')
  const paint = () => {
    title.textContent = block.title || block.url || '链接'
    url.textContent = block.url || ''
    card.href = block.url || '#'
  }
  paint()
  main.append(title, url)
  card.append(icon, main)
  body.append(card)
  const { form, inputs } = inlineForm([
    ['title', '标题', '链接标题'],
    ['url', '链接', 'https://']
  ])
  inputs.title.value = block.title || ''
  inputs.url.value = block.url || ''
  if (editor.editable) body.append(form)
  return {
    body,
    read: () => {
      if (!editor.editable) return
      block.title = inputs.title.value.trim()
      block.url = inputs.url.value.trim()
      paint()
    },
    sync: () => {
      inputs.title.value = block.title || ''
      inputs.url.value = block.url || ''
      paint()
    }
  }
}

function buttonView(block, editor) {
  const body = el('div', 'kb-button-block')
  const link = el('a', 'kb-button-link', { href: block.url || '#', target: '_blank', rel: 'noopener' })
  const paint = () => {
    link.textContent = block.label || '按钮'
    link.href = block.url || '#'
  }
  paint()
  body.append(link)
  const { form, inputs } = inlineForm([
    ['label', '文字', '按钮文字'],
    ['url', '链接', 'https://']
  ])
  inputs.label.value = block.label || ''
  inputs.url.value = block.url || ''
  if (editor.editable) body.append(form)
  return {
    body,
    read: () => {
      if (!editor.editable) return
      block.label = inputs.label.value.trim()
      block.url = inputs.url.value.trim()
      paint()
    },
    sync: () => {
      inputs.label.value = block.label || ''
      inputs.url.value = block.url || ''
      paint()
    }
  }
}

function columnsView(block, editor) {
  const body = el('div', 'kb-columns')
  const areas = []
  const build = () => {
    body.innerHTML = ''
    areas.length = 0
    ;(block.columns || ['', '']).forEach((value, index) => {
      const column = el('div', 'kb-column')
      if (editor.editable) {
        const area = el('textarea', 'kb-column-text kb-auto', { spellcheck: 'false', placeholder: `第 ${index + 1} 栏内容（支持 Markdown）` })
        area.value = value || ''
        area.addEventListener('input', () => autoGrow(area))
        areas.push(area)
        column.append(area)
      } else {
        const content = el('div', 'kb-column-body')
        content.innerHTML = markdownToHtml(value || '')
        column.append(content)
      }
      body.append(column)
    })
  }
  build()
  return {
    body,
    read: () => {
      if (!editor.editable) return
      block.columns = areas.map((area) => area.value)
    },
    sync: build
  }
}

function formulaView(block, editor) {
  const body = el('div', 'kb-formula')
  const render = el('div', 'kb-formula-render')
  renderFormula(render, block.text)
  if (editor.editable) {
    const area = el('textarea', 'kb-formula-input kb-auto', { spellcheck: 'false', placeholder: '输入 LaTeX 公式，例如 \\frac{a}{b}' })
    area.value = block.text || ''
    area.addEventListener('input', () => {
      autoGrow(area)
      renderFormula(render, area.value)
    })
    body.append(area, render)
    return {
      body,
      read: () => {
        block.text = area.value
      },
      sync: () => {
        area.value = block.text || ''
        renderFormula(render, block.text)
        autoGrow(area)
      }
    }
  }
  body.append(render)
  return { body, read: () => {}, sync: () => renderFormula(render, block.text) }
}

function subpagesView(block, editor) {
  const body = el('div', 'kb-subpages')
  const render = () => {
    body.innerHTML = ''
    const list = editor.opts.getSubpages() || []
    if (!list.length) {
      const empty = el('div', 'kb-subpages-empty')
      empty.textContent = '还没有子页面'
      body.append(empty)
    }
    for (const item of list) {
      const row = el('button', 'kb-subpage-row', { type: 'button' })
      const icon = el('span', 'kb-subpage-icon', { html: ICON_PAGE })
      const title = el('span', 'kb-subpage-title')
      title.textContent = item.title || '未命名页面'
      row.append(icon, title)
      row.addEventListener('click', () => editor.opts.onOpenDoc(item.id))
      body.append(row)
    }
    if (editor.editable) {
      const add = el('button', 'kb-subpage-add', { type: 'button' })
      add.innerHTML = `${ICON_PLUS}<span>新建子页面</span>`
      add.addEventListener('click', () => editor.opts.onCreateSubpage(block.id))
      body.append(add)
    }
  }
  render()
  return { body, read: () => {}, sync: render, dynamic: true }
}

function tocView(block, editor) {
  const body = el('div', 'kb-toc')
  const render = () => {
    body.innerHTML = ''
    const headings = editor.opts.getHeadings() || []
    if (!headings.length) {
      const empty = el('div', 'kb-toc-empty')
      empty.textContent = '添加标题后自动生成目录'
      body.append(empty)
      return
    }
    for (const heading of headings) {
      const item = el('button', `kb-toc-item kb-toc-level-${heading.level}`, { type: 'button' })
      item.textContent = heading.text
      item.addEventListener('click', () => editor.opts.onHeadingClick(heading.id))
      body.append(item)
    }
  }
  render()
  return { body, read: () => {}, sync: render, dynamic: true }
}

function bitableView(block, editor) {
  const body = el('div', 'kb-bitable')
  if (!block.data || typeof block.data !== 'object') block.data = { view: 'table', records: [] }
  const data = block.data
  if (!Array.isArray(data.records)) data.records = []
  const render = () => {
    body.innerHTML = ''
    const head = el('div', 'kb-bd-head')
    const tabs = el('div', 'kb-bd-tabs')
    for (const view of BITABLE_VIEWS) {
      const tab = el('button', view === data.view ? 'active' : '', { type: 'button' })
      tab.textContent = VIEW_LABELS[view]
      tab.addEventListener('click', () => {
        data.view = view
        render()
        editor.changed()
      })
      tabs.append(tab)
    }
    head.append(tabs)
    if (editor.editable && data.view === 'table') {
      const add = el('button', 'kb-bd-add', { type: 'button' })
      add.textContent = '添加记录'
      add.addEventListener('click', () => {
        data.records.push({ id: newId(), title: '', status: STATUS_OPTIONS[0], owner: '', start: '', end: '', tag: '', note: '' })
        render()
        editor.changed()
      })
      head.append(add)
    }
    body.append(head)
    if (data.view !== 'table' || !editor.editable) {
      const content = el('div', 'kb-bd-content')
      content.innerHTML = bitableToHtml(block)
      body.append(content)
      return
    }
    const table = el('table', 'kb-bd-edit')
    const thead = el('thead')
    const headRow = el('tr')
    for (const label of ['标题', '状态', '负责人', '开始', '结束', '标签', '备注', '']) {
      const th = el('th')
      th.textContent = label
      headRow.append(th)
    }
    thead.append(headRow)
    const tbody = el('tbody')
    data.records.forEach((record, index) => {
      const tr = el('tr')
      const make = (key, type = 'text', options = null) => {
        const td = el('td')
        let input
        if (options) {
          input = el('select')
          for (const option of options) {
            const opt = el('option', '', { value: option })
            opt.textContent = option
            input.append(opt)
          }
          input.value = record[key] || options[0]
        } else {
          input = el('input', '', { type, value: record[key] || '' })
        }
        input.addEventListener('input', () => {
          record[key] = input.value
        })
        td.append(input)
        tr.append(td)
      }
      make('title')
      make('status', 'text', STATUS_OPTIONS)
      make('owner')
      make('start', 'date')
      make('end', 'date')
      make('tag')
      make('note')
      const actions = el('td')
      const remove = el('button', 'kb-bd-remove', { type: 'button', title: '删除记录' })
      remove.textContent = '×'
      remove.addEventListener('click', () => {
        data.records.splice(index, 1)
        render()
        editor.changed()
      })
      actions.append(remove)
      tr.append(actions)
      tbody.append(tr)
    })
    table.append(thead, tbody)
    body.append(table)
  }
  render()
  return { body, read: () => {}, sync: render }
}

function flowView(block, editor) {
  const body = el('div', 'kb-flow kb-flow-block')
  let controller = null
  let destroyed = false

  const renderLegacy = () => {
    body.innerHTML = ''
    body.classList.add('kb-flow-legacy-wrap')
    const card = el('div', 'kb-flow-legacy')
    const icon = el('div', 'kb-flow-legacy-icon')
    icon.textContent = '!'
    const copy = el('div', 'kb-flow-legacy-copy')
    const title = el('b')
    title.textContent = '旧版流程图已停用'
    const desc = el('span')
    desc.textContent = '当前流程图使用新版交互画布，旧版文本内容不再支持。可重新创建并替换此块。'
    copy.append(title, desc)
    const create = el('button', 'kb-flow-legacy-btn', { type: 'button' })
    create.textContent = '新建新版流程图'
    create.addEventListener('click', () => {
      block.graph = defaultFlowGraph()
      block.legacy = false
      block.raw = ''
      body.classList.remove('kb-flow-legacy-wrap')
      mountController()
      editor.changed()
    })
    card.append(icon, copy, create)
    body.append(card)
  }

  const mountController = async () => {
    if (destroyed || !block.graph) return
    body.innerHTML = ''
    const host = el('div', 'kb-flow-host')
    const loading = el('div', 'kb-flow-loading')
    loading.textContent = '正在加载流程图…'
    body.append(loading)
    try {
      const module = await import('./flow/controller.js')
      if (destroyed) return
      loading.remove()
      body.append(host)
      controller = new module.FlowController({
        container: host,
        graph: block.graph,
        editable: !!editor.editable,
        historyKey: blockHistoryKey('flow', block, editor),
        onChange: (graph) => {
          block.graph = graph
          block.legacy = false
          block.raw = ''
          editor.changed()
        },
        onRequestEdit: () => {
          if (!editor.editable && typeof editor.opts.onRequestEdit === 'function') editor.opts.onRequestEdit()
        }
      })
      controller.mount()
    } catch (error) {
      console.warn('[flow] failed to load editor', error)
      loading.className = 'kb-flow-error'
      loading.textContent = '流程图组件加载失败'
    }
  }

  if (block.graph) mountController()
  else renderLegacy()

  return {
    body,
    textEl: null,
    read: () => {},
    sync: () => {
      if (controller) controller.setGraph(block.graph, { editable: !!editor.editable })
      else if (block.graph) mountController()
      else renderLegacy()
    },
    destroy: () => {
      destroyed = true
      controller?.destroy?.()
      controller = null
    }
  }
}

function mindmapView(block, editor) {
  const body = el('div', 'kb-mindmap kb-mindmap-block')
  let controller = null
  let destroyed = false

  if (!block.mindmap) block.mindmap = defaultMindmap()

  const mountController = async () => {
    if (destroyed || !block.mindmap) return
    body.innerHTML = ''
    const host = el('div', 'mm-host')
    const loading = el('div', 'kb-flow-loading')
    loading.textContent = '正在加载思维导图…'
    body.append(loading)
    try {
      const module = await import('./mindmap/controller.js')
      if (destroyed) return
      loading.remove()
      body.append(host)
      controller = new module.MindMapController({
        container: host,
        mindmap: block.mindmap,
        editable: !!editor.editable,
        historyKey: blockHistoryKey('mindmap', block, editor),
        onChange: (mindmap) => {
          block.mindmap = mindmap
          editor.changed()
        },
        onRequestEdit: () => {
          if (!editor.editable && typeof editor.opts.onRequestEdit === 'function') editor.opts.onRequestEdit()
        }
      })
      controller.mount()
    } catch (error) {
      console.warn('[mindmap] failed to load editor', error)
      loading.className = 'kb-flow-error'
      loading.textContent = '思维导图组件加载失败'
    }
  }

  mountController()

  return {
    body,
    textEl: null,
    read: () => {},
    sync: () => {
      if (controller) controller.setMindmap(block.mindmap, { editable: !!editor.editable })
      else mountController()
    },
    destroy: () => {
      destroyed = true
      controller?.destroy?.()
      controller = null
    }
  }
}

const VIEWS = {
  bullet: listView,
  ordered: listView,
  todo: listView,
  quote: quoteView,
  callout: calloutView,
  sync: syncView,
  code: codeView,
  divider: dividerView,
  table: tableView,
  image: imageView,
  file: fileView,
  link: linkView,
  button: buttonView,
  columns: columnsView,
  formula: formulaView,
  subpages: subpagesView,
  toc: tocView,
  bitable: bitableView,
  flow: flowView,
  mindmap: mindmapView
}

export function createView(block, editor) {
  const view = VIEWS[block.type] || textView
  return view(block, editor)
}
