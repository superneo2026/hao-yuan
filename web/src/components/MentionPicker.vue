<script setup>
import { computed, nextTick, onMounted, ref, watch } from 'vue'
import Icon from './Icon.vue'

const props = defineProps({
  kind: { type: String, default: 'role' },
  options: { type: Array, default: () => [] },
  selected: { type: Array, default: () => [] },
  loading: { type: Boolean, default: false },
  bottom: { type: Number, default: 128 }
})
const emit = defineEmits(['toggle', 'close'])

const query = ref('')
const active = ref(0)
const armed = ref(false)
const search = ref(null)
const listEl = ref(null)

const filtered = computed(() => {
  const term = query.value.trim().toLowerCase()
  if (!term) return props.options
  return props.options.filter((item) => {
    const hay = `${item.label || ''} ${item.sub || ''}`.toLowerCase()
    return hay.includes(term)
  })
})

const selectedSet = computed(() => new Set(props.selected || []))
const count = computed(() => (props.selected || []).length)
const title = computed(() => (props.kind === 'doc' ? '引用文档' : '选择角色'))
const placeholder = computed(() =>
  props.kind === 'doc' ? '搜索文档标题 / 知识库 / 标签…' : '搜索角色名称 / 简介…'
)

watch(filtered, () => {
  if (active.value >= filtered.value.length) active.value = 0
  armed.value = false
})

watch(query, () => {
  armed.value = false
  active.value = 0
})

function pick(option) {
  emit('toggle', option)
}

function onKeydown(event) {
  if (event.key === 'Escape') {
    event.preventDefault()
    emit('close')
    return
  }
  if (!filtered.value.length) return
  if (event.key === 'ArrowDown') {
    event.preventDefault()
    active.value = (active.value + 1) % filtered.value.length
    armed.value = false
    scrollActive()
  } else if (event.key === 'ArrowUp') {
    event.preventDefault()
    active.value = (active.value - 1 + filtered.value.length) % filtered.value.length
    armed.value = false
    scrollActive()
  } else if (event.key === 'Enter') {
    event.preventDefault()
    const option = filtered.value[active.value]
    if (!option) return
    if (armed.value || selectedSet.value.has(option.key)) {
      emit('close')
      return
    }
    pick(option)
    armed.value = true
  }
}

function scrollActive() {
  nextTick(() => {
    const el = listEl.value?.querySelector('.mention-opt.active')
    if (el && el.scrollIntoView) el.scrollIntoView({ block: 'nearest' })
  })
}

onMounted(() => {
  nextTick(() => search.value?.focus())
})

defineExpose({ focus: () => search.value?.focus() })
</script>

<template>
  <div class="mention-backdrop" @click="$emit('close')"></div>
  <div class="mention-menu" :style="{ bottom: bottom + 'px' }" @click.stop>
    <div class="mention-head">
      <span class="mention-title">
        <Icon :name="kind === 'doc' ? 'book' : 'user'" :size="14" />
        {{ title }}
      </span>
      <span class="mention-count">{{ count ? `已选 ${count}` : '' }}</span>
      <button type="button" class="mention-close" @click="$emit('close')"><Icon name="close" :size="13" /></button>
    </div>
    <label class="mention-search">
      <Icon name="search" :size="13" />
      <input ref="search" v-model="query" :placeholder="placeholder" @keydown="onKeydown" />
    </label>
    <div ref="listEl" class="mention-list">
      <div v-if="loading" class="mention-empty"><span class="spinner" style="width: 14px; height: 14px" /> 加载中…</div>
      <div v-else-if="!filtered.length" class="mention-empty">
        {{ kind === 'doc' ? '没有匹配的文档' : '没有匹配的角色' }}
      </div>
      <button
        v-for="(option, index) in filtered"
        :key="option.key"
        type="button"
        class="mention-opt"
        :class="{ active: index === active, picked: selectedSet.has(option.key) }"
        @mouseenter="active = index"
        @click="pick(option)"
      >
        <span class="mention-avatar">
          <Icon :name="kind === 'doc' ? 'book' : 'user'" :size="13" />
        </span>
        <span class="mention-body">
          <span class="mention-label">{{ option.label }}</span>
          <span v-if="option.sub" class="mention-sub">{{ option.sub }}</span>
        </span>
        <Icon v-if="selectedSet.has(option.key)" name="check" :size="14" class="mention-check" />
      </button>
    </div>
    <div class="mention-foot">
      <span class="mention-tip">↑↓ 选择 · Enter 勾选 · 再按 Enter 完成 · Esc 关闭</span>
      <button type="button" class="mention-done" @click="$emit('close')">完成</button>
    </div>
  </div>
</template>

<style scoped>
.mention-backdrop { position: fixed; inset: 0; z-index: 70; background: rgba(0, 0, 0, .18); backdrop-filter: blur(1px); }
.mention-menu {
  position: fixed;
  left: 50%;
  transform: translateX(-50%);
  z-index: 71;
  width: 440px;
  max-width: calc(100vw - 24px);
  max-height: min(62vh, 520px);
  display: flex;
  flex-direction: column;
  background: var(--surface);
  border: 1px solid var(--line-strong, var(--line));
  border-radius: 16px;
  box-shadow: 0 24px 60px rgba(0, 0, 0, .38), 0 0 0 1px color-mix(in srgb, var(--brand) 8%, transparent);
  overflow: hidden;
}
.mention-head { display: flex; align-items: center; gap: 8px; padding: 12px 14px 8px; }
.mention-title { display: inline-flex; align-items: center; gap: 6px; font-size: 13px; font-weight: 650; color: var(--ink); }
.mention-count { margin-left: auto; font-size: 11px; color: var(--brand); font-weight: 600; }
.mention-close { display: grid; place-items: center; width: 24px; height: 24px; border: none; border-radius: 7px; background: transparent; color: var(--muted); cursor: pointer; }
.mention-close:hover { background: var(--surface-2); color: var(--ink); }
.mention-search { display: flex; align-items: center; gap: 7px; margin: 0 14px 8px; padding: 0 10px; height: 34px; border: 1px solid var(--line); border-radius: 10px; background: var(--surface-2); color: var(--muted); }
.mention-search:focus-within { border-color: color-mix(in srgb, var(--brand) 55%, var(--line)); box-shadow: 0 0 0 3px var(--brand-soft); }
.mention-search input { flex: 1; min-width: 0; border: none; outline: none; background: transparent; color: var(--ink); font: inherit; font-size: 12.5px; }
.mention-search input::placeholder { color: var(--faint); }
.mention-list { flex: 1; min-height: 0; overflow-y: auto; padding: 2px 8px 8px; }
.mention-empty { display: flex; align-items: center; justify-content: center; gap: 8px; padding: 28px 0; color: var(--muted); font-size: 12px; }
.mention-opt { display: flex; align-items: center; gap: 9px; width: 100%; text-align: left; padding: 9px 10px; border: none; border-radius: 10px; background: transparent; color: var(--ink-2, var(--ink)); cursor: pointer; transition: .14s var(--ease, ease); }
.mention-opt:hover, .mention-opt.active { background: var(--surface-2); }
.mention-opt.picked { background: var(--brand-soft); }
.mention-avatar { display: grid; place-items: center; width: 26px; height: 26px; flex: 0 0 26px; border-radius: 8px; background: color-mix(in srgb, var(--brand) 14%, var(--surface-3, var(--surface-2))); color: var(--brand); }
.mention-body { flex: 1; min-width: 0; display: flex; flex-direction: column; gap: 1px; }
.mention-label { font-size: 13px; color: var(--ink); white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
.mention-sub { font-size: 11px; color: var(--muted); white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
.mention-check { flex: 0 0 auto; color: var(--brand); }
.mention-foot { display: flex; align-items: center; gap: 8px; padding: 9px 14px; border-top: 1px solid var(--line); background: color-mix(in srgb, var(--surface-2) 60%, transparent); }
.mention-tip { font-size: 10.5px; color: var(--faint); }
.mention-done { margin-left: auto; height: 28px; padding: 0 14px; border: none; border-radius: 8px; background: var(--brand-gradient-vivid, var(--brand)); color: #fff; font: inherit; font-size: 12px; font-weight: 600; cursor: pointer; }
.mention-done:hover { filter: brightness(1.06); }
@media (max-width: 560px) {
  .mention-menu { width: calc(100vw - 20px); border-radius: 14px; }
  .mention-tip { display: none; }
}
</style>
