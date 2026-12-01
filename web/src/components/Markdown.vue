<script setup>
import { nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { marked } from 'marked'
import DOMPurify from 'dompurify'
import { i18n, t } from '../i18n'
import { resolveMessageLinks } from '../utils/links'

const props = defineProps({
  content: { type: String, default: '' },
  streaming: { type: Boolean, default: false }
})

const root = ref(null)

function render(value) {
  const raw = marked.parse(resolveMessageLinks(value), { gfm: true, breaks: true, async: false })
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
      if (link.getAttribute('href')?.startsWith('http')) {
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
