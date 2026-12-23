<script setup>
import { computed, useId } from 'vue'

const props = defineProps({
  size: { type: [Number, String], default: 42 },
  title: { type: String, default: '' }
})

const uid = useId().replace(/[^a-zA-Z0-9_-]/g, '')
const gem = `hy-gem-${uid}`
const shine = `hy-shine-${uid}`
const deep = `hy-deep-${uid}`
const letter = `hy-letter-${uid}`
const px = computed(() => (typeof props.size === 'number' ? `${props.size}px` : props.size))
</script>

<template>
  <svg
    class="brand-logo"
    :width="px"
    :height="px"
    viewBox="0 0 64 64"
    xmlns="http://www.w3.org/2000/svg"
    :role="title ? 'img' : undefined"
    :aria-label="title || undefined"
    :aria-hidden="title ? undefined : 'true'"
  >
    <defs>
      <linearGradient :id="gem" x1="10" y1="7" x2="54" y2="58" gradientUnits="userSpaceOnUse">
        <stop offset="0" stop-color="#9b8eff" />
        <stop offset=".42" stop-color="#6a5df0" />
        <stop offset="1" stop-color="#0ea5c9" />
      </linearGradient>
      <linearGradient :id="shine" x1="32" y1="4" x2="32" y2="33" gradientUnits="userSpaceOnUse">
        <stop offset="0" stop-color="#fff" stop-opacity=".55" />
        <stop offset="1" stop-color="#fff" stop-opacity=".04" />
      </linearGradient>
      <linearGradient :id="deep" x1="32" y1="32" x2="32" y2="60" gradientUnits="userSpaceOnUse">
        <stop offset="0" stop-color="#04263f" stop-opacity="0" />
        <stop offset="1" stop-color="#04263f" stop-opacity=".36" />
      </linearGradient>
      <linearGradient :id="letter" x1="32" y1="17" x2="32" y2="47" gradientUnits="userSpaceOnUse">
        <stop offset="0" stop-color="#fff" />
        <stop offset=".55" stop-color="#f4f8ff" />
        <stop offset="1" stop-color="#dce7ff" />
      </linearGradient>
    </defs>
    <path d="M32 3.5 58.5 24a4 4 0 0 1 1.1 4.6L34.6 57.4a3.1 3.1 0 0 1-5.2 0L4.4 28.6A4 4 0 0 1 5.5 24L32 3.5Z" :fill="`url(#${gem})`" />
    <path d="M32 3.5 5.5 24a4 4 0 0 0-1.1 4.6L29.4 57.4a3.1 3.1 0 0 0 2.6 1.1Z" :fill="`url(#${shine})`" />
    <path d="M32 3.5 58.5 24a4 4 0 0 1 1.1 4.6L34.6 57.4a3.1 3.1 0 0 1-2.6 1.1V32L32 3.5Z" fill="#fff" opacity=".07" />
    <path d="M32 32 4.4 28.6 29.4 57.4a3.1 3.1 0 0 0 2.6 1.1Z" fill="#fff" opacity=".1" />
    <path d="M32 32 59.6 28.6 34.6 57.4a3.1 3.1 0 0 1-2.6 1.1Z" :fill="`url(#${deep})`" />
    <path d="M32 3.5V32M5.5 24.6h53" fill="none" stroke="#fff" stroke-opacity=".26" stroke-width=".9" />
    <path d="M32 3.5 58.5 24a4 4 0 0 1 1.1 4.6L34.6 57.4a3.1 3.1 0 0 1-5.2 0L4.4 28.6A4 4 0 0 1 5.5 24L32 3.5Z" fill="none" stroke="#fff" stroke-opacity=".42" stroke-width="1.2" />
    <path d="M24.7 17.8h2.6l1.3 1.3v25.8l-1.3 1.3h-2.6l-1.3-1.3V19.1zM36.7 17.8h2.6l1.3 1.3v25.8l-1.3 1.3h-2.6l-1.3-1.3V19.1zM28 29.5h8v5h-8z" fill="#0b2f5a" fill-opacity=".22" transform="translate(.7 .9)" />
    <path d="M24.7 17.8h2.6l1.3 1.3v25.8l-1.3 1.3h-2.6l-1.3-1.3V19.1zM36.7 17.8h2.6l1.3 1.3v25.8l-1.3 1.3h-2.6l-1.3-1.3V19.1zM28 29.5h8v5h-8z" :fill="`url(#${letter})`" />
  </svg>
</template>

<style scoped>
.brand-logo { display: block; flex-shrink: 0; }
</style>
