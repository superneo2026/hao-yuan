<script setup>
import { nextTick, onMounted, ref } from 'vue'
import KbIcon from '../KbIcon.vue'

const props = defineProps({
  query: { type: String, default: '' },
  replaceText: { type: String, default: '' },
  count: { type: Number, default: 0 },
  index: { type: Number, default: -1 }
})

const emit = defineEmits(['update:query', 'update:replaceText', 'next', 'prev', 'replace', 'replace-all', 'close'])
const findInput = ref(null)

function focus() {
  nextTick(() => findInput.value?.focus())
}

defineExpose({ focus })

onMounted(focus)
</script>

<template>
  <div class="kfind">
    <div class="kfind-row">
      <span class="kfind-icon"><KbIcon name="search" :size="15" /></span>
      <input
        ref="findInput"
        :value="query"
        class="kfind-input"
        placeholder="查找"
        @input="emit('update:query', $event.target.value)"
        @keydown.enter.prevent="emit('next')"
        @keydown.shift.enter.prevent="emit('prev')"
        @keydown.esc.prevent="emit('close')"
      />
      <span class="kfind-count">{{ query ? (count ? `${index + 1}/${count}` : '无结果') : '' }}</span>
      <button type="button" class="kfind-btn" title="上一个 Shift+Enter" @click="emit('prev')"><KbIcon name="arrow-up" :size="14" /></button>
      <button type="button" class="kfind-btn" title="下一个 Enter" @click="emit('next')"><KbIcon name="arrow-down" :size="14" /></button>
      <button type="button" class="kfind-btn" title="关闭 Esc" @click="emit('close')"><KbIcon name="close" :size="14" /></button>
    </div>
    <div class="kfind-row">
      <span class="kfind-icon"><KbIcon name="find-replace" :size="15" /></span>
      <input
        :value="replaceText"
        class="kfind-input"
        placeholder="替换为"
        @input="emit('update:replaceText', $event.target.value)"
        @keydown.enter.prevent="emit('replace')"
        @keydown.esc.prevent="emit('close')"
      />
      <button type="button" class="kfind-text" :disabled="!count" @click="emit('replace')">替换</button>
      <button type="button" class="kfind-text" :disabled="!count" @click="emit('replace-all')">全部替换</button>
    </div>
  </div>
</template>

<style scoped>
.kfind {
  position: absolute;
  top: 66px;
  right: 22px;
  z-index: 45;
  width: 348px;
  max-width: calc(100% - 24px);
  padding: 8px;
  border: 1px solid var(--kb-line);
  border-radius: 12px;
  background: var(--kb-bg);
  box-shadow: var(--kb-shadow-lg);
  display: flex;
  flex-direction: column;
  gap: 6px;
  animation: kfind-in .14s ease-out;
}
@keyframes kfind-in {
  from { opacity: 0; transform: translateY(-6px); }
  to { opacity: 1; transform: none; }
}
.kfind-row { display: flex; align-items: center; gap: 4px; height: 34px; padding: 0 4px 0 8px; border-radius: 9px; background: var(--kb-bg-2); }
.kfind-icon { color: var(--kb-faint); display: grid; place-items: center; }
.kfind-input { flex: 1; min-width: 0; border: none; background: transparent; color: var(--kb-ink); font-size: 13.5px; outline: none; }
.kfind-count { font-size: 12px; color: var(--kb-faint); font-variant-numeric: tabular-nums; padding: 0 4px; white-space: nowrap; }
.kfind-btn { width: 26px; height: 26px; display: grid; place-items: center; border: none; border-radius: 6px; background: transparent; color: var(--kb-muted); cursor: pointer; }
.kfind-btn:hover { background: var(--kb-hover); color: var(--kb-ink); }
.kfind-text { height: 26px; padding: 0 9px; border: none; border-radius: 6px; background: transparent; color: var(--kb-blue); font-size: 12.5px; cursor: pointer; white-space: nowrap; }
.kfind-text:hover:not(:disabled) { background: var(--kb-blue-soft); }
.kfind-text:disabled { color: var(--kb-faint); cursor: not-allowed; }
@media (max-width: 720px) {
  .kfind { right: 12px; left: 12px; width: auto; top: 58px; }
}
</style>
