<script setup>
import { computed } from 'vue'
import { t } from '../i18n'

const props = defineProps({
  page: { type: Number, default: 1 },
  pages: { type: Number, default: 1 },
  total: { type: Number, default: 0 },
  pageSize: { type: Number, default: 0 },
  sizes: { type: Array, default: () => [] }
})

const emit = defineEmits(['update:page', 'change-size'])

const safePages = computed(() => Math.max(1, Number(props.pages) || 1))
const safePage = computed(() => Math.min(Math.max(1, Number(props.page) || 1), safePages.value))

function go(page) {
  const next = Math.min(Math.max(1, Number(page) || 1), safePages.value)
  if (next !== safePage.value) emit('update:page', next)
}

function changeSize(event) {
  emit('change-size', Number(event.target.value))
}
</script>

<template>
  <div v-if="total > 0" class="evo-pager">
    <span class="pager-info">{{ t('evolution.pageInfo', { page: safePage, pages: safePages, total }, `第 ${safePage} / ${safePages} 页 · 共 ${total} 条`) }}</span>
    <span class="pager-spacer"></span>
    <select v-if="sizes.length" class="pager-size" :value="pageSize" @change="changeSize">
      <option v-for="size in sizes" :key="size" :value="size">{{ t('evolution.perPage', { n: size }, `${size} 条/页`) }}</option>
    </select>
    <div class="pager-btns">
      <button type="button" class="pager-btn" :disabled="safePage <= 1" @click="go(safePage - 1)">{{ t('evolution.prevPage', {}, '上一页') }}</button>
      <button type="button" class="pager-btn" :disabled="safePage >= safePages" @click="go(safePage + 1)">{{ t('evolution.nextPage', {}, '下一页') }}</button>
    </div>
  </div>
</template>

<style scoped>
.evo-pager { display: flex; align-items: center; gap: 7px; flex-wrap: wrap; margin-top: 10px; padding-top: 9px; border-top: 1px solid var(--line); }
.pager-info { font-size: 10.5px; color: var(--muted); }
.pager-spacer { flex: 1; }
.pager-size { height: 26px; padding: 0 6px; border: 1px solid var(--line); border-radius: 7px; background: var(--surface); color: var(--ink-2); font: inherit; font-size: 10.5px; cursor: pointer; }
.pager-btns { display: inline-flex; align-items: center; gap: 5px; }
.pager-btn { height: 26px; padding: 0 9px; border: 1px solid var(--line); border-radius: 7px; background: var(--surface); color: var(--ink-2); font: inherit; font-size: 10.5px; cursor: pointer; transition: .14s ease; }
.pager-btn:hover:not(:disabled) { border-color: color-mix(in srgb, var(--brand) 35%, var(--line)); color: var(--brand); }
.pager-btn:disabled { opacity: .45; cursor: not-allowed; }
</style>
