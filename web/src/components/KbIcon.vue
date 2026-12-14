<script setup>
import { computed } from 'vue'
import { GLYPHS, TEXT_GLYPHS } from '../knowledge/glyphs.js'

const props = defineProps({
  name: { type: String, default: 'circle' },
  size: { type: [Number, String], default: 18 },
  stroke: { type: [Number, String], default: 1.7 }
})

const text = computed(() => TEXT_GLYPHS[props.name] || '')
const svg = computed(() => GLYPHS[props.name] || GLYPHS.circle)
const px = computed(() => (typeof props.size === 'number' ? `${props.size}px` : props.size))
</script>

<template>
  <span v-if="text" class="kb-glyph-text" :style="{ fontSize: px }">{{ text }}</span>
  <svg
    v-else
    class="kb-glyph"
    :width="px"
    :height="px"
    viewBox="0 0 24 24"
    fill="none"
    stroke="currentColor"
    :stroke-width="stroke"
    stroke-linecap="round"
    stroke-linejoin="round"
    aria-hidden="true"
    v-html="svg"
  />
</template>

<style scoped>
.kb-glyph { flex-shrink: 0; display: block; }
.kb-glyph-text { font-weight: 600; line-height: 1; letter-spacing: -.02em; font-family: var(--font-sans); }
</style>
