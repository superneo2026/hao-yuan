<script setup>
import { computed, onBeforeUnmount, onMounted, ref } from 'vue'
import { pwa } from '../pwa'
import Icon from './Icon.vue'

const THRESHOLD = 64
const MAX_DISTANCE = 108
const SKIP_SELECTOR = [
  'input',
  'textarea',
  'select',
  '[contenteditable="true"]',
  '.overlay',
  '.modal',
  '.sup-dock',
  '.notes-drawer',
  '.notes-backdrop',
  '.sidebar',
  '.right-panel',
  '.right-backdrop',
  '.command-palette',
  '.palette',
  '[role="dialog"]',
  '[data-no-pull]'
].join(', ')

const pullDistance = ref(0)
const refreshing = ref(false)
const ready = computed(() => pullDistance.value >= THRESHOLD)

let gesture = null
let refreshTimer = null

const indicatorStyle = computed(() => ({
  transform: `translate(-50%, ${-52 + pullDistance.value}px)`,
  opacity: pullDistance.value > 0 ? 1 : 0
}))

function findScrollable(node) {
  let el = node
  while (el && el !== document.body && el !== document.documentElement) {
    const style = getComputedStyle(el)
    if (/(auto|scroll|overlay)/.test(style.overflowY) && el.scrollHeight > el.clientHeight + 1) {
      return el
    }
    el = el.parentElement
  }
  return null
}

function atTop(scroller) {
  if (scroller) return scroller.scrollTop <= 0
  return (window.scrollY || 0) <= 0
}

function reset() {
  gesture = null
  pullDistance.value = 0
}

function onTouchStart(event) {
  if (!pwa.mobile || refreshing.value) return
  if (event.touches.length !== 1) return
  const target = event.target
  if (!(target instanceof Element)) return
  if (target.closest(SKIP_SELECTOR)) return
  const scroller = findScrollable(target)
  if (!atTop(scroller)) return
  gesture = {
    startX: event.touches[0].clientX,
    startY: event.touches[0].clientY,
    scroller,
    pulling: false
  }
}

function onTouchMove(event) {
  if (!gesture || refreshing.value) return
  if (event.touches.length !== 1) {
    reset()
    return
  }
  const touch = event.touches[0]
  const dx = touch.clientX - gesture.startX
  const dy = touch.clientY - gesture.startY

  if (!gesture.pulling) {
    if (dy <= 0) {
      reset()
      return
    }
    if (Math.abs(dx) > Math.abs(dy) || Math.abs(dx) > 24) {
      reset()
      return
    }
    if (dy < 8) return
    if (!atTop(gesture.scroller)) {
      reset()
      return
    }
    gesture.pulling = true
  }

  if (!atTop(gesture.scroller)) {
    reset()
    return
  }

  if (event.cancelable) event.preventDefault()
  pullDistance.value = Math.min(MAX_DISTANCE, Math.max(0, (dy - 8) * 0.6))
}

function onTouchEnd() {
  if (!gesture) {
    if (!refreshing.value) pullDistance.value = 0
    return
  }
  const shouldRefresh = gesture.pulling && pullDistance.value >= THRESHOLD
  gesture = null
  if (!shouldRefresh) {
    pullDistance.value = 0
    return
  }
  refreshing.value = true
  pullDistance.value = THRESHOLD
  refreshTimer = window.setTimeout(() => {
    window.location.reload()
  }, 220)
}

function onTouchCancel() {
  if (refreshing.value) return
  reset()
}

onMounted(() => {
  window.addEventListener('touchstart', onTouchStart, { passive: true })
  window.addEventListener('touchmove', onTouchMove, { passive: false })
  window.addEventListener('touchend', onTouchEnd, { passive: true })
  window.addEventListener('touchcancel', onTouchCancel, { passive: true })
})

onBeforeUnmount(() => {
  window.removeEventListener('touchstart', onTouchStart)
  window.removeEventListener('touchmove', onTouchMove)
  window.removeEventListener('touchend', onTouchEnd)
  window.removeEventListener('touchcancel', onTouchCancel)
  if (refreshTimer) clearTimeout(refreshTimer)
})
</script>

<template>
  <div
    v-show="pullDistance > 0 || refreshing"
    class="pull-indicator"
    :class="{ ready, refreshing }"
    :style="indicatorStyle"
    aria-hidden="true"
  >
    <Icon :name="refreshing ? 'refresh' : 'chevron-down'" :size="17" />
  </div>
</template>

<style scoped>
.pull-indicator {
  position: fixed;
  top: max(8px, env(safe-area-inset-top));
  left: 50%;
  z-index: 140;
  width: 38px;
  height: 38px;
  display: grid;
  place-items: center;
  border-radius: 50%;
  color: var(--brand);
  background: color-mix(in srgb, var(--surface) 92%, transparent);
  border: 1px solid var(--line-strong);
  box-shadow: var(--shadow-card);
  backdrop-filter: blur(12px);
  pointer-events: none;
  transition: opacity .14s var(--ease);
}
.pull-indicator svg {
  transition: transform .18s var(--ease);
}
.pull-indicator.ready svg {
  transform: rotate(180deg);
}
.pull-indicator.refreshing svg {
  animation: ptr-spin .8s linear infinite;
}
@keyframes ptr-spin {
  to { transform: rotate(360deg); }
}
</style>
