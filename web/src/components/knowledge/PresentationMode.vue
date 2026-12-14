<script setup>
import { computed, onBeforeUnmount, onMounted, ref } from 'vue'
import { blocksToHtml, HEADING_TYPES } from '../../knowledge/markdown.js'
import KbIcon from '../KbIcon.vue'

const props = defineProps({
  title: { type: String, default: '' },
  blocks: { type: Array, default: () => [] }
})

const emit = defineEmits(['close'])

const root = ref(null)
const index = ref(0)

const slides = computed(() => {
  const list = []
  let current = null
  for (const block of props.blocks) {
    const isSlide = block.type === 'h1' || block.type === 'h2'
    if (isSlide || !current) {
      current = { title: isSlide ? block.text : props.title || '演示', heading: isSlide ? block : null, blocks: [] }
      list.push(current)
      if (isSlide) continue
    }
    current.blocks.push(block)
  }
  return list.length ? list : [{ title: props.title || '演示', heading: null, blocks: [] }]
})

const slide = computed(() => slides.value[Math.min(index.value, slides.value.length - 1)])
const bodyHtml = computed(() => blocksToHtml(slide.value.blocks.filter((block) => !(HEADING_TYPES.has(block.type) && block === slide.value.heading))))

function go(delta) {
  index.value = Math.max(0, Math.min(slides.value.length - 1, index.value + delta))
}

function onKey(event) {
  if (event.key === 'Escape') emit('close')
  else if (['ArrowRight', 'ArrowDown', ' ', 'PageDown', 'Enter'].includes(event.key)) {
    event.preventDefault()
    go(1)
  } else if (['ArrowLeft', 'ArrowUp', 'PageUp', 'Backspace'].includes(event.key)) {
    event.preventDefault()
    go(-1)
  } else if (event.key === 'Home') index.value = 0
  else if (event.key === 'End') index.value = slides.value.length - 1
}

function onClick(event) {
  const rect = root.value.getBoundingClientRect()
  go(event.clientX - rect.left > rect.width / 2 ? 1 : -1)
}

onMounted(() => {
  window.addEventListener('keydown', onKey)
  root.value?.requestFullscreen?.().catch(() => {})
})

onBeforeUnmount(() => {
  window.removeEventListener('keydown', onKey)
  if (document.fullscreenElement) document.exitFullscreen?.().catch(() => {})
})
</script>

<template>
  <Teleport to="body">
    <div ref="root" class="kpresent" @click="onClick">
      <div class="kpresent-top">
        <span class="kpresent-brand"><KbIcon name="presentation" :size="15" /> 演示模式</span>
        <span class="kpresent-count">{{ index + 1 }} / {{ slides.length }}</span>
        <button type="button" class="kpresent-close" @click.stop="emit('close')"><KbIcon name="close" :size="16" /> 退出</button>
      </div>
      <div class="kpresent-stage">
        <div class="kpresent-slide">
          <h1 v-if="slide.title">{{ slide.title }}</h1>
          <div class="kpresent-body" v-html="bodyHtml"></div>
        </div>
      </div>
      <div class="kpresent-dots">
        <button
          v-for="(item, i) in slides"
          :key="i"
          type="button"
          :class="{ on: i === index }"
          @click.stop="index = i"
        ></button>
      </div>
    </div>
  </Teleport>
</template>

<style scoped>
.kpresent {
  position: fixed;
  inset: 0;
  z-index: 2000;
  display: flex;
  flex-direction: column;
  background: #0f1115;
  color: #f2f4f7;
  cursor: pointer;
  user-select: none;
}
.kpresent-top { display: flex; align-items: center; gap: 14px; padding: 14px 20px; font-size: 13px; color: #9aa0a8; }
.kpresent-brand { display: inline-flex; align-items: center; gap: 6px; }
.kpresent-count { flex: 1; text-align: center; font-variant-numeric: tabular-nums; }
.kpresent-close { display: inline-flex; align-items: center; gap: 5px; border: 1px solid rgba(255, 255, 255, .16); background: transparent; color: #cfd3d9; height: 30px; padding: 0 12px; border-radius: 8px; font-size: 12.5px; cursor: pointer; }
.kpresent-close:hover { background: rgba(255, 255, 255, .08); color: #fff; }
.kpresent-stage { flex: 1; min-height: 0; display: grid; place-items: center; padding: 0 6vw 24px; overflow: auto; }
.kpresent-slide { width: min(1040px, 100%); animation: kpresent-in .26s ease-out; }
@keyframes kpresent-in {
  from { opacity: 0; transform: translateY(14px); }
  to { opacity: 1; transform: none; }
}
.kpresent-slide h1 { margin: 0 0 28px; font-size: clamp(30px, 4.4vw, 54px); line-height: 1.2; letter-spacing: -.02em; }
.kpresent-body { font-size: clamp(17px, 1.9vw, 23px); line-height: 1.8; color: #dfe3e8; }
.kpresent-body :deep(p) { margin: .6em 0; }
.kpresent-body :deep(h2) { font-size: 1.25em; margin: 1em 0 .4em; }
.kpresent-body :deep(h3) { font-size: 1.1em; margin: .9em 0 .3em; }
.kpresent-body :deep(img) { max-width: 100%; border-radius: 12px; }
.kpresent-body :deep(pre) { background: rgba(255, 255, 255, .07); padding: 16px 18px; border-radius: 12px; overflow: auto; font-size: .78em; }
.kpresent-body :deep(blockquote) { margin: 1em 0; padding: 6px 18px; border-left: 4px solid #3370ff; background: rgba(255, 255, 255, .05); border-radius: 0 10px 10px 0; }
.kpresent-body :deep(table) { border-collapse: collapse; width: 100%; font-size: .82em; }
.kpresent-body :deep(th),
.kpresent-body :deep(td) { border: 1px solid rgba(255, 255, 255, .18); padding: 9px 13px; }
.kpresent-body :deep(.kb-li) { display: flex; gap: 10px; margin: .35em 0; }
.kpresent-body :deep(.kb-li-mark) { min-width: 26px; color: #9aa0a8; }
.kpresent-body :deep(.kb-callout) { background: rgba(51, 112, 255, .18); border-color: rgba(51, 112, 255, .3); }
.kpresent-body :deep(.kb-flow-node) { fill: #1c2027; stroke: #cfd3d9; }
.kpresent-body :deep(.kb-flow-label) { fill: #f2f4f7; }
.kpresent-body :deep(.kb-flow-edge) { stroke: #cfd3d9; }
.kpresent-body :deep(.kb-flow-arrow) { fill: #cfd3d9; }
.kpresent-dots { display: flex; justify-content: center; gap: 8px; padding: 0 0 22px; }
.kpresent-dots button { width: 8px; height: 8px; border: none; border-radius: 50%; background: rgba(255, 255, 255, .22); cursor: pointer; padding: 0; transition: transform .14s, background .14s; }
.kpresent-dots button.on { background: #3370ff; transform: scale(1.3); }
</style>
