export function el(tag, className, props) {
  const node = document.createElement(tag)
  if (className) node.className = className
  if (props) {
    for (const [key, value] of Object.entries(props)) {
      if (value === undefined || value === null) continue
      if (key === 'text') node.textContent = value
      else if (key === 'html') node.innerHTML = value
      else node.setAttribute(key, value)
    }
  }
  return node
}

export function eachUnit(root, fn) {
  const visit = (node) => {
    if (node.nodeType === 3) {
      fn(node, node.nodeValue.length)
      return
    }
    if (node.nodeName === 'BR') {
      fn(node, 1)
      return
    }
    for (const child of Array.from(node.childNodes)) visit(child)
  }
  visit(root)
}

export function domLength(root) {
  let total = 0
  eachUnit(root, (node, length) => {
    total += length
  })
  return total
}

export function domText(root) {
  let text = ''
  eachUnit(root, (node) => {
    text += node.nodeType === 3 ? node.nodeValue : '\n'
  })
  return text
}

export function positionAt(root, target) {
  let remaining = Math.max(0, target)
  let result = null
  eachUnit(root, (node, length) => {
    if (result) return
    if (remaining <= length) {
      if (node.nodeType === 3) {
        result = { node, offset: remaining }
      } else {
        const parent = node.parentNode
        const index = Array.prototype.indexOf.call(parent.childNodes, node)
        result = { node: parent, offset: index + (remaining ? 1 : 0) }
      }
      return
    }
    remaining -= length
  })
  if (result) return result
  const last = root.lastChild
  if (last && last.nodeType === 3) return { node: last, offset: last.nodeValue.length }
  return { node: root, offset: root.childNodes.length }
}

export function offsetAt(root, node, offset) {
  let total = 0
  let done = false
  const visit = (current) => {
    if (done) return
    if (current === node) {
      if (current.nodeType === 3) total += offset
      else {
        for (let i = 0; i < offset && i < current.childNodes.length; i += 1) total += domLength(current.childNodes[i])
      }
      done = true
      return
    }
    if (current.nodeType === 3) {
      total += current.nodeValue.length
      return
    }
    if (current.nodeName === 'BR') {
      total += 1
      return
    }
    for (const child of Array.from(current.childNodes)) visit(child)
  }
  visit(root)
  return total
}

export function rangeText(range) {
  const holder = document.createElement('div')
  holder.appendChild(range.cloneContents())
  return domText(holder)
}

export function textBefore(root, node, offset) {
  const range = document.createRange()
  range.setStart(root, 0)
  range.setEnd(node, offset)
  return rangeText(range)
}

export function textAfter(root, node, offset) {
  const range = document.createRange()
  range.setStart(node, offset)
  range.setEnd(root, root.childNodes.length)
  return rangeText(range)
}

export function caretRectOf(textEl) {
  const sel = window.getSelection()
  if (!sel.rangeCount) return textEl.getBoundingClientRect()
  const range = sel.getRangeAt(0).cloneRange()
  let rect = range.getBoundingClientRect()
  if (!rect || (!rect.height && !rect.width)) {
    const container = range.startContainer
    if (container.nodeType === 3 && range.startOffset > 0) {
      const probe = document.createRange()
      probe.setStart(container, range.startOffset - 1)
      probe.setEnd(container, range.startOffset)
      rect = probe.getBoundingClientRect()
    } else if (container.nodeType === 3 && container.nodeValue.length) {
      const probe = document.createRange()
      probe.setStart(container, 0)
      probe.setEnd(container, 1)
      rect = probe.getBoundingClientRect()
    }
  }
  if (!rect || (!rect.height && !rect.width)) return textEl.getBoundingClientRect()
  return rect
}

export function autoGrow(textarea) {
  textarea.style.height = 'auto'
  textarea.style.height = `${Math.max(40, textarea.scrollHeight)}px`
}

export const ICON_PLUS = '<svg viewBox="0 0 16 16" width="14" height="14" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round"><path d="M8 3v10M3 8h10"/></svg>'
export const ICON_GRIP = '<svg viewBox="0 0 16 16" width="14" height="14" fill="currentColor"><circle cx="6" cy="4" r="1.2"/><circle cx="10" cy="4" r="1.2"/><circle cx="6" cy="8" r="1.2"/><circle cx="10" cy="8" r="1.2"/><circle cx="6" cy="12" r="1.2"/><circle cx="10" cy="12" r="1.2"/></svg>'
export const ICON_FILE = '<svg viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round"><path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z"/><path d="M14 2v6h6"/></svg>'
export const ICON_LINK = '<svg viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round"><path d="M10 13a5 5 0 0 0 7.1.4l2.1-2.1a5 5 0 0 0-7.1-7.1L10.9 5.4"/><path d="M14 11a5 5 0 0 0-7.1-.4l-2.1 2.1a5 5 0 0 0 7.1 7.1l1.3-1.3"/></svg>'
export const ICON_SYNC = '<svg viewBox="0 0 24 24" width="14" height="14" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M20 11a8 8 0 0 0-14.7-4.3L3 9"/><path d="M3 4v5h5"/><path d="M4 13a8 8 0 0 0 14.7 4.3L21 15"/><path d="M21 20v-5h-5"/></svg>'
export const ICON_PAGE = '<svg viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round"><path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z"/><path d="M14 2v6h6"/><path d="M8 13h8M8 17h5"/></svg>'
