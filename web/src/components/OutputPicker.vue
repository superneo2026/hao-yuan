<script setup>
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { api } from '../api/client'
import { t } from '../i18n'
import Icon from './Icon.vue'

const props = defineProps({
  initial: { type: Object, default: () => ({}) },
  bottom: { type: Number, default: 128 }
})
const emit = defineEmits(['confirm', 'close'])

const mode = ref(props.initial?.mode === 'html' || props.initial?.mode === 'kb' ? props.initial.mode : 'kb')
let submitted = false
const baseId = ref(props.initial?.base_id || '')
const parentDocId = ref(props.initial?.parent_doc_id || '')
const title = ref(props.initial?.title || '')
const bases = ref([])
const docs = ref([])
const loadingBases = ref(false)
const loadingDocs = ref(false)

const MODES = [
  {
    id: 'kb',
    icon: 'book',
    label: '知识库文档',
    desc: 'AI 回复同步写入知识库文档，可选择归属知识库与父文档',
    tip: '输出为文档'
  },
  {
    id: 'html',
    icon: 'code',
    label: 'HTML页面',
    desc: 'AI 输出精美 HTML 页面，保存为独立页面文件并在知识库生成链接记录',
    tip: '输出为页面'
  }
]

const currentMode = computed(() => MODES.find((item) => item.id === mode.value) || null)
const baseLabel = computed(() => {
  if (!baseId.value) return '默认知识库'
  return bases.value.find((item) => item.id === baseId.value)?.name || baseId.value
})

const docChoices = computed(() => {
  const list = docs.value || []
  const map = new Map(list.map((item) => [item.id, item]))
  const depthOf = (item) => {
    let depth = 0
    let parent = item.parent_doc_id || ''
    const seen = new Set()
    while (parent && map.has(parent) && !seen.has(parent) && depth < 8) {
      seen.add(parent)
      depth += 1
      parent = map.get(parent).parent_doc_id || ''
    }
    return depth
  }
  const order = (a, b) => (a.sort || 0) - (b.sort || 0) || String(a.title || '').localeCompare(String(b.title || ''))
  const out = []
  const walk = (parentId, depth) => {
    const children = list
      .filter((item) => (item.parent_doc_id || '') === parentId && (item.doc_type || '') !== 'html_page')
      .sort(order)
    for (const item of children) {
      out.push({ id: item.id, title: item.title || '未命名文档', depth, doc: item })
      walk(item.id, depth + 1)
    }
  }
  // Root documents include docs without parent; their depth is computed for folder-nested docs too.
  const roots = list.filter((item) => !(item.parent_doc_id || '') && (item.doc_type || '') !== 'html_page').sort(order)
  for (const item of roots) {
    const meta = { id: item.id, title: item.title || '未命名文档', depth: depthOf(item), doc: item }
    out.push(meta)
    walk(item.id, meta.depth + 1)
  }
  const seen = new Set()
  return out.filter((item) => {
    if (seen.has(item.id)) return false
    seen.add(item.id)
    return true
  })
})

async function loadBases() {
  loadingBases.value = true
  try {
    const res = await api.knowledgeBases()
    bases.value = res.bases || []
  } catch {
    bases.value = []
  } finally {
    loadingBases.value = false
  }
}

async function loadDocs() {
  loadingDocs.value = true
  try {
    const target = baseId.value || 'kb_default'
    const res = await api.knowledgeTree(target)
    docs.value = res.docs || []
  } catch {
    docs.value = []
  } finally {
    loadingDocs.value = false
  }
}

watch(baseId, () => {
  parentDocId.value = ''
  loadDocs()
})

function chooseMode(id) {
  mode.value = id
}

function toggleMode() {
  mode.value = mode.value === 'kb' ? 'html' : 'kb'
}

function submit() {
  if (submitted || !mode.value) return
  submitted = true
  emit('confirm', {
    mode: mode.value,
    base_id: baseId.value || '',
    parent_doc_id: parentDocId.value || '',
    title: title.value.trim()
  })
}

function onKeydown(event) {
  if (event.key === 'Escape') {
    event.preventDefault()
    emit('close')
    return
  }
  if (event.key === 'ArrowLeft' || event.key === 'ArrowRight') {
    event.preventDefault()
    event.stopPropagation()
    toggleMode()
    return
  }
  if (event.key === 'Enter' && !event.isComposing && event.keyCode !== 229) {
    event.preventDefault()
    event.stopPropagation()
    submit()
  }
}

onMounted(() => {
  loadBases()
  loadDocs()
  window.addEventListener('keydown', onKeydown)
})

onBeforeUnmount(() => {
  window.removeEventListener('keydown', onKeydown)
})
</script>

<template>
  <div class="out-backdrop" @click="$emit('close')"></div>
  <div class="out-menu" :style="{ bottom: bottom + 'px' }" @click.stop>
    <div class="out-head">
      <span class="out-title">
        <Icon name="file" :size="14" />
        {{ t('output.title', {}, '# 输出到文件或页面') }}
      </span>
      <button type="button" class="out-close" @click="$emit('close')"><Icon name="close" :size="13" /></button>
    </div>
    <div class="out-hint">{{ t('output.hint', {}, '选择 AI 回复的输出方式：写入知识库文档，或生成精美的独立 HTML 页面。← / → 切换，Enter 确认。') }}</div>

    <div class="out-modes">
      <button
        v-for="item in MODES"
        :key="item.id"
        type="button"
        class="out-mode"
        :class="[item.id, { active: mode === item.id }]"
        @click="chooseMode(item.id)"
      >
        <span class="out-mode-ico"><Icon :name="item.icon" :size="16" /></span>
        <span class="out-mode-main">
          <b>{{ item.label }}</b>
          <small>{{ item.desc }}</small>
        </span>
        <span class="out-mode-check"><Icon v-if="mode === item.id" name="check" :size="14" /></span>
      </button>
    </div>

    <div v-if="mode" class="out-config">
      <label class="out-field">
        <span>{{ t('output.base', {}, '归属知识库') }}</span>
        <select v-model="baseId" :disabled="loadingBases">
          <option value="">{{ t('output.defaultBase', {}, '默认知识库') }}</option>
          <option v-for="b in bases" :key="b.id" :value="b.id">{{ b.name }}</option>
        </select>
      </label>
      <label class="out-field">
        <span>{{ t('output.parentDoc', {}, '从属文档（可选）') }}</span>
        <select v-model="parentDocId" :disabled="loadingDocs">
          <option value="">{{ t('output.noParentDoc', {}, '不指定（放在知识库根目录）') }}</option>
          <option v-for="item in docChoices" :key="item.id" :value="item.id">
            {{ `${'　'.repeat(item.depth)}${item.title}` }}
          </option>
        </select>
      </label>
      <label class="out-field">
        <span>{{ mode === 'html' ? t('output.htmlTitle', {}, '页面标题（可选）') : t('output.docTitle', {}, '文档标题（可选）') }}</span>
        <input v-model="title" maxlength="120" :placeholder="t('output.autoTitle', {}, '留空将自动生成标题')" />
      </label>
      <div class="out-summary">
        <span v-if="mode === 'html'">
          {{ t('output.htmlSummary', { base: baseLabel }, '页面将保存为独立 HTML 文件，并在「{base}」生成一条链接记录；可在知识库「HTML页面」中查看。') }}
        </span>
        <span v-else>
          {{ t('output.kbSummary', { base: baseLabel }, 'AI 回复完成后会自动写入「{base}」。') }}
        </span>
      </div>
    </div>

    <div class="out-foot">
      <button type="button" class="out-cancel" @click="$emit('close')">{{ t('common.cancel', {}, '取消') }}</button>
      <button type="button" class="out-done" :disabled="!mode" @click="submit">
        <Icon name="check" :size="13" />
        {{ mode ? t('output.use', {}, '使用此输出') : t('output.pickMode', {}, '请选择输出方式') }}
      </button>
    </div>
  </div>
</template>

<style scoped>
.out-backdrop { position: fixed; inset: 0; z-index: 70; background: rgba(0, 0, 0, .16); backdrop-filter: blur(1px); }
.out-menu {
  position: fixed;
  left: 50%;
  transform: translateX(-50%);
  z-index: 71;
  width: 540px;
  max-width: calc(100vw - 24px);
  max-height: min(72vh, 640px);
  max-height: min(72dvh, 640px);
  display: flex;
  flex-direction: column;
  background: var(--surface);
  border: 1px solid var(--line-strong, var(--line));
  border-radius: 16px;
  box-shadow: 0 24px 60px rgba(0, 0, 0, .38), 0 0 0 1px color-mix(in srgb, var(--brand) 8%, transparent);
  overflow: auto;
}
.out-head { flex: 0 0 auto; display: flex; align-items: center; gap: 8px; padding: 12px 14px 6px; }
.out-title { display: inline-flex; align-items: center; gap: 6px; font-size: 13px; font-weight: 650; color: var(--ink); }
.out-close { margin-left: auto; display: grid; place-items: center; width: 24px; height: 24px; border: none; border-radius: 7px; background: transparent; color: var(--muted); cursor: pointer; }
.out-close:hover { background: var(--surface-2); color: var(--ink); }
.out-hint { padding: 0 14px 10px; font-size: 12px; color: var(--muted); line-height: 1.5; }
.out-modes { display: grid; grid-template-columns: 1fr 1fr; gap: 8px; padding: 0 14px 10px; }
.out-mode {
  display: flex; align-items: flex-start; gap: 9px; text-align: left; padding: 11px 11px;
  border: 1px solid var(--line); border-radius: 12px; background: var(--surface-2); color: var(--ink);
  cursor: pointer; transition: .14s ease;
}
.out-mode:hover { border-color: color-mix(in srgb, var(--brand) 45%, var(--line)); }
.out-mode.active { border-color: var(--brand-line); background: var(--brand-soft); box-shadow: 0 0 0 2px var(--brand-soft); }
.out-mode-ico { flex: 0 0 30px; width: 30px; height: 30px; display: grid; place-items: center; border-radius: 9px; background: color-mix(in srgb, var(--brand) 12%, transparent); color: var(--brand); }
.out-mode.html .out-mode-ico { background: color-mix(in srgb, #f59e0b 16%, transparent); color: #c47a0b; }
.out-mode-main { flex: 1; min-width: 0; display: flex; flex-direction: column; gap: 3px; }
.out-mode-main b { font-size: 12.8px; }
.out-mode-main small { font-size: 11px; color: var(--muted); line-height: 1.45; }
.out-mode-check { flex: 0 0 16px; width: 16px; height: 16px; display: grid; place-items: center; color: var(--brand); }
.out-config { border-top: 1px solid var(--line); padding: 12px 14px 4px; display: flex; flex-direction: column; gap: 9px; }
.out-field { display: flex; flex-direction: column; gap: 5px; font-size: 11.5px; color: var(--muted); }
.out-field select, .out-field input {
  height: 34px; padding: 0 10px; border: 1px solid var(--line); border-radius: 9px;
  background: var(--surface-2); color: var(--ink); font: inherit; font-size: 12.5px; outline: none;
}
.out-field select:focus, .out-field input:focus { border-color: color-mix(in srgb, var(--brand) 55%, var(--line)); box-shadow: 0 0 0 3px var(--brand-soft); }
.out-summary { font-size: 11.5px; color: var(--muted); line-height: 1.55; padding: 2px 0 6px; }
.out-foot { flex: 0 0 auto; display: flex; align-items: center; justify-content: flex-end; gap: 8px; padding: 10px 14px 12px; border-top: 1px solid var(--line); position: sticky; bottom: 0; background: var(--surface); }
.out-cancel { height: 32px; padding: 0 12px; border: 1px solid var(--line); border-radius: 9px; background: transparent; color: var(--muted); font-size: 12px; cursor: pointer; }
.out-cancel:hover { color: var(--ink); border-color: var(--line-strong); }
.out-done { display: inline-flex; align-items: center; gap: 5px; height: 32px; padding: 0 14px; border: none; border-radius: 9px; background: var(--brand); color: #fff; font-size: 12px; font-weight: 600; cursor: pointer; }
.out-done:disabled { opacity: .55; cursor: not-allowed; }
@media (max-width: 560px) {
  .out-modes { grid-template-columns: 1fr; }
}
</style>
