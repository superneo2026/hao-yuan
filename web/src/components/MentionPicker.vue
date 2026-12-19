<script setup>
import { computed, nextTick, onMounted, ref, watch } from 'vue'
import { t } from '../i18n'
import Icon from './Icon.vue'

const props = defineProps({
  options: { type: Array, default: () => [] },
  selected: { type: Array, default: () => [] },
  loading: { type: Boolean, default: false },
  bottom: { type: Number, default: 128 }
})
const emit = defineEmits(['toggle', 'close'])

const CATS = [
  { id: 'doc', icon: 'book', key: 'mention.catDoc', fallback: '文档' },
  { id: 'skill', icon: 'sparkles', key: 'mention.catSkill', fallback: '技能' },
  { id: 'connector', icon: 'puzzle', key: 'mention.catConnector', fallback: '连接器' },
  { id: 'html', icon: 'code', key: 'mention.catHtml', fallback: 'HTML页面' },
  { id: 'role', icon: 'user', key: 'mention.catRole', fallback: '角色' },
  { id: 'team', icon: 'network', key: 'mention.catTeam', fallback: '团队' }
]

const query = ref('')
const activeKind = ref('all')
const active = ref(0)
const armed = ref(false)
const search = ref(null)
const listEl = ref(null)
const visibleCount = ref({})
const PAGE_SIZE = 5
const PAGE_STEP = 10

const selectedSet = computed(() => new Set(props.selected || []))
const count = computed(() => (props.selected || []).length)

const catLabel = (cat) => t(cat.key, {}, cat.fallback)
const catById = (id) => CATS.find((cat) => cat.id === id) || CATS[0]

const matchText = (item, term) => {
  if (!term) return true
  if (item.kind === 'doc' || item.kind === 'html') return `${item.label || ''} ${item.sub || ''}`.toLowerCase().includes(term)
  return `${item.label || ''} ${item.sub || ''} ${item.name || ''}`.toLowerCase().includes(term)
}

const groups = computed(() => {
  const term = query.value.trim().toLowerCase()
  return CATS.filter((cat) => activeKind.value === 'all' || cat.id === activeKind.value)
    .map((cat) => {
      const all = props.options.filter((item) => item.kind === cat.id && matchText(item, term))
      const limit = visibleCount.value[cat.id] || PAGE_SIZE
      const items = all.slice(0, limit)
      return {
        cat,
        items,
        total: all.length,
        hasMore: all.length > items.length
      }
    })
    .filter((group) => group.total)
})

const flat = computed(() => groups.value.flatMap((group) => group.items))
const activeOption = computed(() => flat.value[active.value] || null)

const totalSelectedLabel = computed(() =>
  count.value ? t('mention.selected', { n: count.value }, `已选 ${count.value}`) : ''
)

function toggle(option) {
  emit('toggle', option)
}

function expandGroup(kind) {
  const current = visibleCount.value[kind] || PAGE_SIZE
  visibleCount.value = { ...visibleCount.value, [kind]: current + PAGE_STEP }
}

function pickOption(option) {
  armed.value = false
  toggle(option)
}

function subOf(item) {
  if (item.sub) return item.sub
  if (item.kind === 'team' && item.memberCount) {
    return t('mention.teamMembers', { n: item.memberCount }, `${item.memberCount} 位成员`)
  }
  return ''
}

function statusOf(item) {
  if (item.kind === 'skill' && item.enabled === false) return t('mention.disabled', {}, '已停用')
  if (item.kind === 'connector') {
    if (!item.configured) return t('mention.notConnected', {}, '未连接')
    if (!item.enabled) return t('mention.disabled', {}, '已停用')
  }
  return ''
}

function move(step) {
  if (!flat.value.length) return
  armed.value = false
  active.value = (active.value + step + flat.value.length) % flat.value.length
  scrollActive()
}

function cycleKind(step) {
  const index = activeKind.value === 'all' ? 0 : CATS.findIndex((cat) => cat.id === activeKind.value) + 1
  const next = (index + step + (CATS.length + 1)) % (CATS.length + 1)
  activeKind.value = next === 0 ? 'all' : CATS[next - 1].id
}

function onKeydown(event) {
  if (event.key === 'Escape') {
    event.preventDefault()
    emit('close')
    return
  }
  if (event.key === 'ArrowDown') {
    event.preventDefault()
    move(1)
  } else if (event.key === 'ArrowUp') {
    event.preventDefault()
    move(-1)
  } else if (event.key === 'ArrowRight') {
    event.preventDefault()
    cycleKind(1)
  } else if (event.key === 'ArrowLeft') {
    event.preventDefault()
    cycleKind(-1)
  } else if (event.key === 'Enter') {
    event.preventDefault()
    const option = activeOption.value
    if (!option) return
    // 第一次 Enter 选中并回到可继续输入的状态，第二次 Enter（或已选中时）确认并关闭。
    if (armed.value || selectedSet.value.has(option.key)) {
      emit('close')
      return
    }
    toggle(option)
    armed.value = true
  }
}

function scrollActive() {
  nextTick(() => {
    const el = listEl.value?.querySelector('.mention-opt.active')
    if (el && el.scrollIntoView) el.scrollIntoView({ block: 'nearest' })
  })
}

watch(flat, () => {
  if (active.value >= flat.value.length) active.value = 0
  armed.value = false
})
watch(query, () => {
  active.value = 0
  armed.value = false
  visibleCount.value = {}
})
watch(activeKind, () => {
  active.value = 0
  armed.value = false
  visibleCount.value = {}
})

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
        <Icon name="layers" :size="14" />
        {{ t('mention.title', {}, '引用文档、技能、连接器、HTML页面、角色或团队') }}
      </span>
      <span class="mention-count">{{ totalSelectedLabel }}</span>
      <button type="button" class="mention-close" @click="$emit('close')"><Icon name="close" :size="13" /></button>
    </div>
    <label class="mention-search">
      <Icon name="search" :size="13" />
      <input
        ref="search"
        v-model="query"
        :placeholder="t('mention.search', {}, '搜索文档、技能、连接器、HTML页面、角色、团队…')"
        @keydown="onKeydown"
      />
    </label>
    <div class="mention-cats">
      <button
        type="button"
        class="mention-cat"
        :class="{ active: activeKind === 'all' }"
        @click="activeKind = 'all'"
      >
        {{ t('mention.catAll', {}, '全部') }}
      </button>
      <button
        v-for="cat in CATS"
        :key="cat.id"
        type="button"
        class="mention-cat"
        :class="{ active: activeKind === cat.id }"
        @click="activeKind = cat.id"
      >
        <Icon :name="cat.icon" :size="12" />
        {{ catLabel(cat) }}
      </button>
    </div>
    <div ref="listEl" class="mention-list">
      <div v-if="loading" class="mention-empty"><span class="spinner" style="width: 14px; height: 14px" /> {{ t('mention.loading', {}, '加载中…') }}</div>
      <div v-else-if="!flat.length" class="mention-empty">
        {{ query ? t('mention.noMatch', {}, '没有匹配的内容') : t('mention.empty', {}, '暂无可引用的内容') }}
      </div>
      <template v-for="group in groups" :key="group.cat.id">
        <div class="mention-group">
          <Icon :name="group.cat.icon" :size="11" />
          {{ catLabel(group.cat) }}
          <span class="mention-group-count">{{ group.total }}</span>
        </div>
        <button
          v-for="option in group.items"
          :key="option.key"
          type="button"
          class="mention-opt"
          :class="[`kind-${option.kind}`, { active: activeOption?.key === option.key, picked: selectedSet.has(option.key) }]"
          @mouseenter="active = flat.indexOf(option)"
          @click="pickOption(option)"
        >
          <span class="mention-avatar">
            <Icon :name="catById(option.kind).icon" :size="13" />
          </span>
          <span class="mention-body">
            <span class="mention-label">{{ option.label }}</span>
            <span v-if="subOf(option)" class="mention-sub">{{ subOf(option) }}</span>
          </span>
          <span v-if="statusOf(option)" class="mention-status">{{ statusOf(option) }}</span>
          <Icon v-if="selectedSet.has(option.key)" name="check" :size="14" class="mention-check" />
        </button>
        <button v-if="group.hasMore" type="button" class="mention-more" @click="expandGroup(group.cat.id)">
          <Icon name="chevron-down" :size="12" />
          {{ t('mention.more', { n: group.total - group.items.length }, `更多（还有 ${group.total - group.items.length} 项）`) }}
        </button>
      </template>
    </div>
    <div class="mention-foot">
      <span class="mention-tip">{{ t('mention.hint', {}, '↑↓ 选择 · ←→ 切换分类 · Enter 勾选 · Esc 关闭') }}</span>
      <button type="button" class="mention-done" @click="$emit('close')">{{ t('mention.done', {}, '完成') }}</button>
    </div>
  </div>
</template>

<style scoped>
.mention-backdrop { position: fixed; inset: 0; z-index: 70; background: rgba(0, 0, 0, .16); backdrop-filter: blur(1px); }
.mention-menu {
  position: fixed;
  left: 50%;
  transform: translateX(-50%);
  z-index: 71;
  width: 520px;
  max-width: calc(100vw - 24px);
  max-height: min(64vh, 560px);
  max-height: min(64dvh, 560px);
  display: flex;
  flex-direction: column;
  background: var(--surface);
  border: 1px solid var(--line-strong, var(--line));
  border-radius: 16px;
  box-shadow: 0 24px 60px rgba(0, 0, 0, .38), 0 0 0 1px color-mix(in srgb, var(--brand) 8%, transparent);
  overflow: hidden;
}
.mention-head { flex: 0 0 auto; display: flex; align-items: center; gap: 8px; padding: 12px 14px 8px; }
.mention-title { display: inline-flex; align-items: center; gap: 6px; font-size: 13px; font-weight: 650; color: var(--ink); min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.mention-count { margin-left: auto; font-size: 11px; color: var(--brand); font-weight: 600; white-space: nowrap; }
.mention-close { display: grid; place-items: center; width: 24px; height: 24px; flex: 0 0 24px; border: none; border-radius: 7px; background: transparent; color: var(--muted); cursor: pointer; }
.mention-close:hover { background: var(--surface-2); color: var(--ink); }
.mention-search { flex: 0 0 auto; display: flex; align-items: center; gap: 7px; margin: 0 14px 9px; padding: 0 10px; height: 36px; border: 1px solid var(--line); border-radius: 10px; background: var(--surface-2); color: var(--muted); }
.mention-search:focus-within { border-color: color-mix(in srgb, var(--brand) 55%, var(--line)); box-shadow: 0 0 0 3px var(--brand-soft); }
.mention-search input { flex: 1; min-width: 0; border: none; outline: none; background: transparent; color: var(--ink); font: inherit; font-size: 12.5px; }
.mention-search input::placeholder { color: var(--faint); }
.mention-cats {
  flex: 0 0 auto;
  display: flex;
  gap: 6px;
  padding: 0 14px 9px;
  overflow-x: auto;
  overflow-y: hidden;
  scrollbar-width: none;
  -webkit-overflow-scrolling: touch;
  border-bottom: 1px solid var(--line);
  margin-bottom: 2px;
}
.mention-cats::-webkit-scrollbar { display: none; }
.mention-cat { display: inline-flex; align-items: center; justify-content: center; gap: 4px; height: 26px; padding: 0 10px; border: 1px solid var(--line); border-radius: 999px; background: var(--surface-2); color: var(--muted); font-size: 11.5px; white-space: nowrap; flex: 0 0 auto; cursor: pointer; transition: .14s var(--ease, ease); }
.mention-cat:hover { color: var(--ink); border-color: var(--line-strong); }
.mention-cat.active { color: var(--brand); border-color: var(--brand-line); background: var(--brand-soft); font-weight: 600; }
.mention-list { flex: 1 1 auto; min-height: 0; overflow-y: auto; padding: 4px 8px 8px; -webkit-overflow-scrolling: touch; }
.mention-empty { display: flex; align-items: center; justify-content: center; gap: 8px; padding: 30px 0; color: var(--muted); font-size: 12px; }
.mention-group { display: flex; align-items: center; gap: 5px; padding: 10px 8px 4px; color: var(--faint); font-size: 10.5px; font-weight: 650; letter-spacing: .03em; text-transform: uppercase; }
.mention-group-count { margin-left: 2px; opacity: .7; }
.mention-opt { display: flex; align-items: center; gap: 9px; width: 100%; text-align: left; padding: 8px 10px; border: none; border-radius: 10px; background: transparent; color: var(--ink-2, var(--ink)); cursor: pointer; transition: .14s var(--ease, ease); }
.mention-opt:hover, .mention-opt.active { background: var(--surface-2); }
.mention-opt.picked { background: var(--brand-soft); }
.mention-avatar { display: grid; place-items: center; width: 26px; height: 26px; flex: 0 0 26px; border-radius: 8px; background: color-mix(in srgb, var(--brand) 14%, var(--surface-3, var(--surface-2))); color: var(--brand); }
.mention-opt.kind-doc .mention-avatar { color: var(--accent, #38bdf8); background: color-mix(in srgb, var(--accent, #38bdf8) 14%, var(--surface-2)); }
.mention-opt.kind-skill .mention-avatar { color: var(--brand-2, #a78bfa); background: color-mix(in srgb, var(--brand-2, #a78bfa) 14%, var(--surface-2)); }
.mention-opt.kind-connector .mention-avatar { color: var(--warn, #f59e0b); background: color-mix(in srgb, var(--warn, #f59e0b) 14%, var(--surface-2)); }
.mention-body { flex: 1; min-width: 0; display: flex; flex-direction: column; gap: 1px; }
.mention-label { font-size: 13px; color: var(--ink); white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
.mention-sub { font-size: 11px; color: var(--muted); white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
.mention-status { flex: 0 0 auto; font-size: 10px; color: var(--muted); padding: 1px 6px; border-radius: 999px; border: 1px solid var(--line); background: var(--surface-2); }
.mention-check { flex: 0 0 auto; color: var(--brand); }
.mention-more { display: flex; align-items: center; justify-content: center; gap: 5px; width: calc(100% - 12px); margin: 2px 6px 4px; padding: 6px 10px; border: 1px dashed var(--line); border-radius: 8px; background: transparent; color: var(--brand); font: inherit; font-size: 11.5px; cursor: pointer; transition: background .14s, border-color .14s; }
.mention-more:hover { background: var(--brand-soft); border-color: var(--brand-line); }
.mention-foot { flex: 0 0 auto; display: flex; align-items: center; gap: 8px; padding: 9px 14px; border-top: 1px solid var(--line); background: color-mix(in srgb, var(--surface-2) 60%, transparent); }
.mention-tip { font-size: 10.5px; color: var(--faint); white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
.mention-done { margin-left: auto; height: 28px; padding: 0 14px; border: none; border-radius: 8px; background: var(--brand-gradient-vivid, var(--brand)); color: #fff; font: inherit; font-size: 12px; font-weight: 600; cursor: pointer; flex: 0 0 auto; }
.mention-done:hover { filter: brightness(1.06); }
@media (max-width: 560px) {
  .mention-menu {
    width: calc(100vw - 16px);
    max-height: min(74vh, 640px);
    max-height: min(74dvh, 640px);
    border-radius: 14px;
  }
  .mention-head { padding: 12px 12px 8px; }
  .mention-title { font-size: 12.5px; }
  .mention-search { margin: 0 12px 9px; height: 38px; }
  .mention-cats { flex-wrap: wrap; overflow: visible; padding: 0 12px 9px; row-gap: 6px; }
  .mention-cat { height: 28px; padding: 0 11px; font-size: 12px; }
  .mention-list { padding: 4px 6px 8px; }
  .mention-opt { padding: 8px; }
  .mention-tip { display: none; }
  .mention-foot { padding: 9px 12px; }
  .mention-done { height: 32px; padding: 0 18px; }
}
@media (max-width: 380px) {
  .mention-cat { padding: 0 9px; font-size: 11px; }
  .mention-status { display: none; }
}
</style>
