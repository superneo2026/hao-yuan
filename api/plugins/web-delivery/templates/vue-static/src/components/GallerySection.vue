<script setup>
import { computed, onBeforeUnmount, onMounted, ref } from 'vue'

const props = defineProps({
  items: { type: Array, default: () => [] }
})
const activeIndex = ref(0)
const lightboxOpen = ref(false)
const activeItem = computed(() => props.items[activeIndex.value] || null)

function select(index) {
  activeIndex.value = (index + props.items.length) % props.items.length
}
function openLightbox(index = activeIndex.value) {
  select(index)
  lightboxOpen.value = true
}
function closeLightbox() {
  lightboxOpen.value = false
}
function onKey(event) {
  if (!lightboxOpen.value) return
  if (event.key === 'Escape') closeLightbox()
  if (event.key === 'ArrowRight') select(activeIndex.value + 1)
  if (event.key === 'ArrowLeft') select(activeIndex.value - 1)
}
onMounted(() => window.addEventListener('keydown', onKey))
onBeforeUnmount(() => window.removeEventListener('keydown', onKey))
</script>

<template>
  <section class="gallery" aria-label="Product showcase">
    <div class="gallery-tabs" role="tablist">
      <button
        v-for="(item, index) in items"
        :key="item.title || index"
        type="button"
        role="tab"
        :aria-selected="index === activeIndex"
        :class="{ active: index === activeIndex }"
        @click="select(index)"
      >
        {{ item.title }}
      </button>
    </div>
    <figure v-if="activeItem" class="gallery-stage">
      <img
        :src="activeItem.src"
        :alt="activeItem.alt || activeItem.title || ''"
        loading="lazy"
        decoding="async"
        @click="openLightbox()"
      />
      <figcaption>{{ activeItem.description || activeItem.title }}</figcaption>
    </figure>
    <div v-if="lightboxOpen && activeItem" class="lightbox" role="dialog" aria-modal="true" @click.self="closeLightbox">
      <button type="button" class="lightbox-close" aria-label="Close" @click="closeLightbox">×</button>
      <button type="button" class="lightbox-prev" aria-label="Previous" @click="select(activeIndex - 1)">‹</button>
      <img :src="activeItem.src" :alt="activeItem.alt || activeItem.title || ''" />
      <button type="button" class="lightbox-next" aria-label="Next" @click="select(activeIndex + 1)">›</button>
    </div>
  </section>
</template>

<style scoped>
.gallery-tabs { display: flex; flex-wrap: wrap; gap: 8px; justify-content: center; margin-bottom: 18px; }
.gallery-tabs button { min-height: 40px; padding: 8px 16px; border-radius: 999px; border: 1px solid var(--line, #e2e8f0); background: #fff; cursor: pointer; }
.gallery-tabs button.active { color: #fff; background: var(--brand, #2563eb); border-color: transparent; }
.gallery-stage { margin: 0; display: grid; gap: 10px; place-items: center; }
.gallery-stage img { width: 100%; max-height: 560px; object-fit: contain; border-radius: 16px; cursor: zoom-in; }
.lightbox { position: fixed; inset: 0; z-index: 80; display: grid; place-items: center; grid-template-columns: auto 1fr auto; gap: 16px; padding: 24px; background: rgba(15, 23, 42, .86); }
.lightbox img { max-width: 100%; max-height: 84vh; object-fit: contain; border-radius: 12px; }
.lightbox-close, .lightbox-prev, .lightbox-next { width: 44px; height: 44px; border-radius: 999px; border: 0; background: rgba(255, 255, 255, .16); color: #fff; font-size: 24px; cursor: pointer; }
.lightbox-close { position: absolute; top: 18px; right: 18px; }
</style>
