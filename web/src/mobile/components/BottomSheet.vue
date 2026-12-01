<script setup>
import { onBeforeUnmount, onMounted } from 'vue'
import Icon from '../../components/Icon.vue'

const props = defineProps({
  title: { type: String, default: '' },
  subtitle: { type: String, default: '' },
  full: { type: Boolean, default: false }
})
const emit = defineEmits(['close'])

function onKey(event) {
  if (event.key === 'Escape') emit('close')
}

onMounted(() => {
  document.documentElement.style.overflow = 'hidden'
  window.addEventListener('keydown', onKey)
})
onBeforeUnmount(() => {
  document.documentElement.style.overflow = ''
  window.removeEventListener('keydown', onKey)
})
</script>

<template>
  <Teleport to="body">
    <div class="sheet-overlay" @click.self="emit('close')">
      <section class="sheet" :class="{ full }" role="dialog" aria-modal="true">
        <span class="sheet-grip" aria-hidden="true" />
        <header v-if="title || subtitle" class="sheet-head">
          <div class="sheet-copy">
            <b v-if="title">{{ title }}</b>
            <span v-if="subtitle">{{ subtitle }}</span>
          </div>
          <button class="icon-btn sheet-close" type="button" @click="emit('close')" aria-label="Close">
            <Icon name="close" :size="17" />
          </button>
        </header>
        <div class="sheet-body">
          <slot />
        </div>
        <footer v-if="$slots.footer" class="sheet-foot">
          <slot name="footer" />
        </footer>
      </section>
    </div>
  </Teleport>
</template>

<style scoped>
.sheet-overlay {
  position: fixed;
  inset: 0;
  z-index: 150;
  display: flex;
  align-items: flex-end;
  justify-content: center;
  background: rgba(4, 6, 10, .5);
  backdrop-filter: blur(4px);
  animation: sheet-fade .16s var(--ease);
}
.sheet {
  width: 100%;
  max-width: 560px;
  max-height: min(88dvh, 920px);
  display: flex;
  flex-direction: column;
  background: var(--surface);
  border: 1px solid var(--line-strong);
  border-bottom: 0;
  border-radius: 24px 24px 0 0;
  box-shadow: 0 -18px 60px rgba(0, 0, 0, .32);
  padding-bottom: env(safe-area-inset-bottom, 0px);
  animation: sheet-up .22s var(--ease);
  overflow: hidden;
}
.sheet.full { height: 88dvh; }
.sheet-grip {
  width: 42px;
  height: 5px;
  flex: 0 0 5px;
  margin: 9px auto 4px;
  border-radius: 99px;
  background: var(--line-strong);
  opacity: .75;
}
.sheet-head {
  display: flex;
  align-items: flex-start;
  gap: 10px;
  padding: 8px 18px 12px;
  border-bottom: 1px solid var(--line);
}
.sheet-copy { display: flex; flex-direction: column; gap: 2px; min-width: 0; flex: 1; }
.sheet-copy b { font-size: 16px; letter-spacing: -.02em; }
.sheet-copy span { color: var(--muted); font-size: 11.5px; line-height: 1.45; }
.sheet-close { flex: 0 0 34px; width: 34px; height: 34px; }
.sheet-body { flex: 1; min-height: 0; overflow-y: auto; overscroll-behavior: contain; padding: 14px 18px calc(18px + env(safe-area-inset-bottom, 0px)); -webkit-overflow-scrolling: touch; }
.sheet-foot { display: flex; gap: 8px; padding: 10px 18px calc(12px + env(safe-area-inset-bottom, 0px)); border-top: 1px solid var(--line); background: var(--surface-2); }
.sheet-foot :deep(.btn) { flex: 1; min-height: 42px; justify-content: center; border-radius: 12px; }
@keyframes sheet-fade { from { opacity: 0 } to { opacity: 1 } }
@keyframes sheet-up { from { transform: translateY(18px); opacity: .7 } to { transform: translateY(0); opacity: 1 } }
</style>
