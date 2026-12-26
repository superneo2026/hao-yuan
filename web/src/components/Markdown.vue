<script setup>
import { nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { marked } from 'marked'
import DOMPurify from 'dompurify'
import { i18n, t } from '../i18n'
import { resolveMessageLinks, sanitizeHttpUrl } from '../utils/links'

marked.use({
  walkTokens(token) {
    if (token.type === 'link' && token.href && /^https?:/i.test(String(token.href))) {
      const clean = sanitizeHttpUrl(token.href)
      if (!clean) {
        token.type = 'text'
        token.text = token.raw || token.text || ''
        delete token.href
        delete token.tokens
        return
      }
      token.href = clean
      if (token.text && /^https?:/i.test(token.text)) token.text = clean
    }
  }
})

const props = defineProps({
  content: { type: String, default: '' },
  streaming: { type: Boolean, default: false }
})

const root = ref(null)

// Collapse legacy/textual pseudo tool calls ("[Tool call: name]" + raw JSON)
// so they never render as broken Markdown fragments in the chat.
function stripTextToolCalls(input) {
  const source = String(input || '')
  const marker = /\[\s*tool\s*call\s*:\s*([A-Za-z_][\w.-]*)\s*\]/gi
  if (!marker.test(source)) return source
  marker.lastIndex = 0
  let out = ''
  let cursor = 0
  let match
  while ((match = marker.exec(source))) {
    if (match.index < cursor) continue
    out += source.slice(cursor, match.index)
    const name = match[1]
    let index = marker.lastIndex
    while (index < source.length && /\s/.test(source[index])) index += 1
    let end = -1
    if (source[index] === '{') {
      let depth = 0
      let inString = false
      let escaped = false
      for (let i = index; i < source.length; i += 1) {
        const ch = source[i]
        if (inString) {
          if (escaped) escaped = false
          else if (ch === '\\') escaped = true
          else if (ch === '"') inString = false
          continue
        }
        if (ch === '"') inString = true
        else if (ch === '{') depth += 1
        else if (ch === '}') {
          depth -= 1
          if (depth === 0) {
            end = i + 1
            break
          }
        }
      }
    }
    if (end > 0) {
      out += `\n\n> 工具调用：\`${name}\`（原始参数已折叠）\n\n`
      cursor = end
      marker.lastIndex = end
      continue
    }
    if (source[index] !== '{') {
      // Ordinary prose that only mentions the marker syntax: keep as-is.
      out += match[0]
      cursor = marker.lastIndex
      continue
    }
    // Malformed/truncated JSON block: hide the remainder up to the next marker.
    const rest = source.slice(marker.lastIndex)
    const next = rest.search(/\[\s*tool\s*call\s*:/i)
    cursor = next >= 0 ? marker.lastIndex + next : source.length
    marker.lastIndex = cursor
    out += `\n\n> 工具调用：\`${name}\`（格式不完整，已隐藏）\n\n`
  }
  out += source.slice(cursor)
  return out
}

function render(value) {
  const cleaned = stripTextToolCalls(resolveMessageLinks(value))
  const raw = marked.parse(cleaned, { gfm: true, breaks: true, async: false })
  return DOMPurify.sanitize(raw, { ADD_ATTR: ['target', 'rel'] })
}

const html = ref(render(props.content))
let frame = 0
let pending = props.content

function decorate() {
  nextTick(() => {
    const el = root.value
    if (!el) return
    el.querySelectorAll('a[href]').forEach((link) => {
      const href = link.getAttribute('href') || ''
      if (/^https?:/i.test(href)) {
        const clean = sanitizeHttpUrl(href)
        if (!clean) {
          const span = document.createElement('span')
          span.textContent = link.textContent
          link.replaceWith(span)
          return
        }
        link.setAttribute('href', clean)
        const label = (link.textContent || '').trim()
        if (/^https?:/i.test(label) && label !== clean) link.textContent = clean
        link.setAttribute('target', '_blank')
        link.setAttribute('rel', 'noopener noreferrer')
      }
    })
    el.querySelectorAll('pre').forEach((pre) => {
      if (pre.querySelector('.code-copy')) return
      const button = document.createElement('button')
      button.className = 'code-copy'
      button.type = 'button'
      button.textContent = t('markdown.copy')
      button.addEventListener('click', async () => {
        const code = pre.querySelector('code')?.innerText ?? pre.innerText
        try {
          await navigator.clipboard.writeText(code)
          button.textContent = t('markdown.copied')
          setTimeout(() => { button.textContent = t('markdown.copy') }, 1200)
        } catch {
          button.textContent = t('markdown.failed')
        }
      })
      pre.appendChild(button)
    })
  })
}

function apply(value) {
  html.value = render(value)
  decorate()
}

function schedule(value) {
  pending = value
  if (frame) return
  frame = requestAnimationFrame(() => {
    frame = 0
    apply(pending)
  })
}

watch(
  () => props.content,
  (value) => {
    if (props.streaming) {
      schedule(value)
      return
    }
    if (frame) {
      cancelAnimationFrame(frame)
      frame = 0
    }
    apply(value)
  }
)

watch(
  () => i18n.locale,
  () => {
    if (frame) cancelAnimationFrame(frame)
    frame = 0
    apply(props.content)
  }
)

onMounted(decorate)
onBeforeUnmount(() => {
  if (frame) cancelAnimationFrame(frame)
})
</script>

<template>
  <div ref="root" class="markdown" :class="{ 'is-streaming': streaming }" v-html="html" />
</template>
