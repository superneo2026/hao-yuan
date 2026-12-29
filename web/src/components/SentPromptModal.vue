<script setup>
import { computed, onMounted, ref } from 'vue'
import { api, chatImageUrl } from '../api/client'
import { t } from '../i18n'
import Icon from './Icon.vue'
import Modal from './Modal.vue'

const props = defineProps({
  content: { type: String, default: '' },
  meta: { type: Object, default: () => ({}) }
})
const emit = defineEmits(['close'])

const docData = ref({})
const expanded = ref({})
const showRaw = ref(false)
const loading = ref(false)
const copied = ref(false)
let copiedTimer = null

const docs = computed(() => props.meta?.doc_mentions || [])
const htmlPages = computed(() => props.meta?.html_mentions || [])
const outputTarget = computed(() => {
  const target = props.meta?.output_target
  return target && (target.mode === 'kb' || target.mode === 'html') ? target : null
})
const outputTargetLabel = computed(() => {
  const target = outputTarget.value
  if (!target) return ''
  const base = target.mode === 'html' ? '# 输出到 HTML 页面' : '# 输出到知识库文档'
  return target.title ? `${base} · ${target.title}` : base
})
const roles = computed(() => props.meta?.agent_mentions || [])
const teams = computed(() => props.meta?.team_mentions || [])
const skills = computed(() => props.meta?.skill_mentions || [])
const connectors = computed(() => props.meta?.connector_mentions || [])
const images = computed(() => props.meta?.images || [])

const summaryParts = computed(() =>
  [
    { key: 'doc', icon: 'book', n: docs.value.length, label: t('mention.catDoc', {}, '文档') },
    { key: 'role', icon: 'user', n: roles.value.length, label: t('mention.catRole', {}, '角色') },
    { key: 'team', icon: 'network', n: teams.value.length, label: t('mention.catTeam', {}, '团队') },
    { key: 'skill', icon: 'sparkles', n: skills.value.length, label: t('mention.catSkill', {}, '技能') },
    { key: 'connector', icon: 'puzzle', n: connectors.value.length, label: t('mention.catConnector', {}, '连接器') }
  ].filter((part) => part.n > 0)
)

const others = computed(() => [
  ...roles.value.map((item) => ({ key: `role:${item.name}`, kind: 'role', icon: 'user', label: item.label || item.name })),
  ...teams.value.map((item) => ({ key: `team:${item.name}`, kind: 'team', icon: 'network', label: item.label || item.name })),
  ...skills.value.map((item) => ({ key: `skill:${item.name}`, kind: 'skill', icon: 'sparkles', label: item.label || item.name })),
  ...connectors.value.map((item) => ({ key: `connector:${item.name}`, kind: 'connector', icon: 'puzzle', label: item.label || item.name }))
])

const budgetShare = computed(() =>
  Math.min(12000, Math.max(1500, Math.floor(24000 / Math.max(1, docs.value.length))))
)

function docState(doc) {
  return docData.value[doc.id] || {}
}

function docTitle(doc) {
  return docState(doc).title || doc.title || doc.id
}

function docBase(doc) {
  return docState(doc).base_name || doc.base_name || ''
}

function docContent(doc) {
  return docState(doc).content || ''
}

function excerpt(doc) {
  const content = docContent(doc)
  const limit = 480
  return content.length > limit ? `${content.slice(0, limit).trimEnd()}…` : content
}

function toggleDoc(id) {
  expanded.value = { ...expanded.value, [id]: !expanded.value[id] }
}

function truncate(content) {
  const limit = budgetShare.value
  return content.length > limit ? `${content.slice(0, limit).trimEnd()}\n（内容较长，已截断）` : content
}

function rawPrompt() {
  if (!docs.value.length) return ''
  const lines = [
    t('chat.sentRawHead', {}, '# 用户显式引用的资料'),
    t('chat.sentRawNote', {}, '以下资料由用户在提问时显式引用；回答时优先据此作答，并注明来源。'),
    ''
  ]
  docs.value.forEach((doc, index) => {
    const base = docBase(doc)
    let head = `[${index + 1}] 《${docTitle(doc)}》`
    if (base) head += `（${base}）`
    lines.push(`${head}\n${truncate(docContent(doc))}`)
  })
  return lines.join('\n\n')
}

function composedText() {
  const blocks = [props.content || '']
  if (outputTarget.value) blocks.push(outputTargetLabel.value)
  if (docs.value.length) blocks.push(rawPrompt())
  if (others.value.length) {
    blocks.push(`${t('chat.sentRefList', {}, '引用项')}：${others.value.map((item) => item.label).join('、')}`)
  }
  return blocks.filter(Boolean).join('\n\n')
}

async function copyAll() {
  const text = composedText()
  try {
    await navigator.clipboard.writeText(text)
  } catch {
    const el = document.createElement('textarea')
    el.value = text
    el.style.position = 'fixed'
    el.style.opacity = '0'
    document.body.appendChild(el)
    el.select()
    try {
      document.execCommand('copy')
    } finally {
      document.body.removeChild(el)
    }
  }
  copied.value = true
  if (copiedTimer) clearTimeout(copiedTimer)
  copiedTimer = setTimeout(() => {
    copied.value = false
  }, 1600)
}

onMounted(async () => {
  if (!docs.value.length) return
  loading.value = true
  await Promise.allSettled(
    docs.value.map(async (doc) => {
      try {
        const res = await api.knowledgeDoc(doc.id)
        docData.value = {
          ...docData.value,
          [doc.id]: {
            title: res.title || doc.title || doc.id,
            base_name: res.base_name || doc.base_name || '',
            content: res.content || ''
          }
        }
      } catch (error) {
        docData.value = {
          ...docData.value,
          [doc.id]: { error: error.message || t('chat.sentDocError', {}, '引用内容加载失败') }
        }
      }
    })
  )
  loading.value = false
})
</script>

<template>
  <Modal
    :title="t('chat.sentTitle', {}, '发送内容')"
    :subtitle="t('chat.sentSubtitle', {}, '查看本次提问实际带上并发送给 AI 的引用内容')"
    width="680px"
    @close="emit('close')"
  >
    <div v-if="summaryParts.length || outputTarget" class="sent-summary">
      <span v-if="outputTarget" class="sent-badge output" :class="outputTarget.mode">
        <Icon :name="outputTarget.mode === 'html' ? 'code' : 'book'" :size="11" />{{ outputTargetLabel }}
      </span>
      <span v-for="part in summaryParts" :key="part.key" class="sent-badge" :class="part.key">
        <Icon :name="part.icon" :size="11" />{{ part.label }} {{ part.n }}
      </span>
    </div>

    <section class="sent-section">
      <div class="sent-label"><Icon name="message" :size="12" />{{ t('chat.sentQuestion', {}, '你的提问') }}</div>
      <div class="sent-question">{{ content || (images.length ? t('chat.image', {}, '图片') : t('chat.sentEmpty', {}, '（无文字内容）')) }}</div>
    </section>

    <section v-if="images.length" class="sent-section">
      <div class="sent-label">
        <Icon name="image" :size="12" />{{ t('chat.sentImages', {}, '图片') }}
        <span class="sent-count">{{ images.length }}</span>
      </div>
      <div class="sent-images">
        <a v-for="image in images" :key="image.id" class="sent-image" :href="chatImageUrl(image)" target="_blank" rel="noopener" :title="image.name || 'image'">
          <img :src="chatImageUrl(image)" :alt="image.name || 'image'" loading="lazy" />
        </a>
      </div>
    </section>

    <section v-if="docs.length" class="sent-section">
      <div class="sent-label">
        <Icon name="book" :size="12" />{{ t('chat.sentDocs', {}, '引用文档') }}
        <span class="sent-count">{{ docs.length }}</span>
        <span class="sent-loading" v-if="loading"><span class="spinner" style="width: 11px; height: 11px" />{{ t('mention.loading', {}, '加载中…') }}</span>
      </div>
      <article v-for="(doc, index) in docs" :key="doc.id" class="sent-doc">
        <header class="sent-doc-head">
          <span class="sent-doc-index">{{ index + 1 }}</span>
          <span class="sent-doc-title">{{ docTitle(doc) }}</span>
          <span v-if="docBase(doc)" class="sent-doc-base">{{ docBase(doc) }}</span>
        </header>
        <div v-if="docState(doc).error" class="sent-doc-error">{{ docState(doc).error }}</div>
        <template v-else>
          <pre v-if="docContent(doc)" class="sent-doc-body" :class="{ expanded: expanded[doc.id] }">{{ expanded[doc.id] ? docContent(doc) : excerpt(doc) }}</pre>
          <div v-else-if="!loading" class="sent-doc-error">{{ t('chat.sentDocEmpty', {}, '（该文档暂无文本内容）') }}</div>
          <button v-if="docContent(doc).length > 480" type="button" class="sent-doc-toggle" @click="toggleDoc(doc.id)">
            {{ expanded[doc.id] ? t('chat.sentCollapse', {}, '收起') : t('chat.sentExpand', {}, '展开全文') }}
          </button>
        </template>
      </article>
    </section>

    <section v-if="others.length || htmlPages.length" class="sent-section">
      <div class="sent-label"><Icon name="layers" :size="12" />{{ t('chat.sentOthers', {}, '其他引用') }}</div>
      <div class="sent-chips">
        <span v-for="page in htmlPages" :key="'html-' + page.id" class="sent-chip html">
          <Icon name="code" :size="11" />{{ page.title || page.id }}
        </span>
        <span v-for="item in others" :key="item.key" class="sent-chip" :class="item.kind">
          <Icon :name="item.icon" :size="11" />{{ item.label }}
        </span>
      </div>
    </section>

    <section v-if="docs.length" class="sent-section">
      <button type="button" class="sent-raw-toggle" @click="showRaw = !showRaw">
        <Icon :name="showRaw ? 'chevron-down' : 'chevron-right'" :size="12" />
        {{ showRaw ? t('chat.sentRawHide', {}, '收起原始引用提示词') : t('chat.sentRawShow', {}, '查看原始引用提示词') }}
      </button>
      <pre v-if="showRaw" class="sent-raw">{{ rawPrompt() }}</pre>
    </section>

    <template #footer>
      <button class="btn" @click="emit('close')">{{ t('common.close') }}</button>
      <button class="btn primary" @click="copyAll">
        <Icon :name="copied ? 'check' : 'copy'" :size="13" />
        {{ copied ? t('chat.sentCopied', {}, '已复制') : t('chat.sentCopy', {}, '复制完整内容') }}
      </button>
    </template>
  </Modal>
</template>

<style scoped>
.sent-summary { display: flex; flex-wrap: wrap; gap: 6px; margin-bottom: 14px; }
.sent-badge { display: inline-flex; align-items: center; gap: 4px; height: 22px; padding: 0 9px; border-radius: 999px; font-size: 11px; font-weight: 600; border: 1px solid var(--line); background: var(--surface-2); color: var(--muted); }
.sent-badge.doc { color: var(--accent, #38bdf8); border-color: color-mix(in srgb, var(--accent, #38bdf8) 32%, transparent); background: color-mix(in srgb, var(--accent, #38bdf8) 12%, transparent); }
.sent-badge.role { color: var(--brand); border-color: var(--brand-line); background: var(--brand-soft); }
.sent-badge.team, .sent-badge.skill { color: var(--brand-2, #a78bfa); border-color: color-mix(in srgb, var(--brand-2, #a78bfa) 32%, transparent); background: color-mix(in srgb, var(--brand-2, #a78bfa) 12%, transparent); }
.sent-badge.connector { color: var(--warn, #f59e0b); border-color: color-mix(in srgb, var(--warn, #f59e0b) 32%, transparent); background: color-mix(in srgb, var(--warn, #f59e0b) 12%, transparent); }
.sent-badge.output { color: var(--brand); border-color: var(--brand-line); background: var(--brand-soft); }
.sent-badge.output.html { color: #b45309; border-color: color-mix(in srgb, #f59e0b 34%, transparent); background: color-mix(in srgb, #f59e0b 14%, transparent); }
.sent-chip.html { color: #b45309; border-color: color-mix(in srgb, #f59e0b 34%, transparent); background: color-mix(in srgb, #f59e0b 14%, transparent); }
.sent-section { margin-bottom: 16px; }
.sent-label { display: flex; align-items: center; gap: 6px; margin-bottom: 8px; font-size: 12px; font-weight: 650; color: var(--ink); }
.sent-count { font-size: 10px; color: var(--brand); background: var(--brand-soft); border: 1px solid var(--brand-line); padding: 0 6px; border-radius: 999px; }
.sent-loading { margin-left: auto; display: inline-flex; align-items: center; gap: 5px; font-size: 10.5px; font-weight: 400; color: var(--muted); }
.sent-question { white-space: pre-wrap; word-break: break-word; padding: 10px 12px; border-radius: 10px; border: 1px solid var(--line); background: var(--surface-2); color: var(--ink); font-size: 12.5px; line-height: 1.6; }
.sent-images { display: flex; flex-wrap: wrap; gap: 8px; }
.sent-image { display: block; width: 120px; height: 120px; border-radius: 10px; overflow: hidden; border: 1px solid var(--line); background: var(--surface-2); }
.sent-image img { width: 100%; height: 100%; object-fit: cover; display: block; }
.sent-doc { border: 1px solid var(--line); border-radius: 10px; background: var(--surface-2); padding: 10px 12px; }
.sent-doc + .sent-doc { margin-top: 8px; }
.sent-doc-head { display: flex; align-items: center; gap: 7px; min-width: 0; }
.sent-doc-index { display: grid; place-items: center; width: 18px; height: 18px; flex: 0 0 18px; border-radius: 6px; background: color-mix(in srgb, var(--accent, #38bdf8) 16%, transparent); color: var(--accent, #38bdf8); font-size: 10px; font-weight: 700; }
.sent-doc-title { flex: 1 1 auto; min-width: 0; font-size: 12.5px; font-weight: 600; color: var(--ink); overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.sent-doc-base { flex: 0 0 auto; max-width: 42%; font-size: 10.5px; color: var(--muted); overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.sent-doc-body { margin: 8px 0 0; padding: 8px 10px; border-radius: 8px; background: var(--surface); border: 1px solid var(--line); color: var(--ink-2, var(--ink)); font-family: var(--font-mono, ui-monospace, monospace); font-size: 11.5px; line-height: 1.6; white-space: pre-wrap; word-break: break-word; }
.sent-doc-body:not(.expanded) { max-height: 8.4em; overflow: hidden; mask-image: linear-gradient(180deg, #000 74%, transparent); }
.sent-doc-body.expanded { max-height: 260px; overflow-y: auto; }
.sent-doc-error { margin-top: 8px; font-size: 11px; color: var(--warn, #f59e0b); }
.sent-doc-toggle, .sent-raw-toggle { margin-top: 6px; height: 24px; padding: 0 9px; border: 1px solid var(--line); border-radius: 7px; background: transparent; color: var(--muted); font: inherit; font-size: 11px; cursor: pointer; }
.sent-doc-toggle:hover, .sent-raw-toggle:hover { color: var(--ink); border-color: var(--line-strong); }
.sent-raw-toggle { display: inline-flex; align-items: center; gap: 5px; }
.sent-raw { margin: 8px 0 0; padding: 10px 12px; border-radius: 9px; border: 1px solid var(--line); background: var(--surface-2); color: var(--ink-2, var(--ink)); font-family: var(--font-mono, ui-monospace, monospace); font-size: 11px; line-height: 1.6; white-space: pre-wrap; word-break: break-word; max-height: 260px; overflow-y: auto; }
.sent-chips { display: flex; flex-wrap: wrap; gap: 6px; }
.sent-chip { display: inline-flex; align-items: center; gap: 4px; height: 22px; padding: 0 9px; border-radius: 7px; font-size: 11px; font-weight: 550; border: 1px solid var(--line); background: var(--surface-2); color: var(--ink-2, var(--ink)); }
.sent-chip.role { color: var(--brand); border-color: var(--brand-line); background: var(--brand-soft); }
.sent-chip.team, .sent-chip.skill { color: var(--brand-2, #a78bfa); border-color: color-mix(in srgb, var(--brand-2, #a78bfa) 30%, transparent); background: color-mix(in srgb, var(--brand-2, #a78bfa) 12%, transparent); }
.sent-chip.connector { color: var(--warn, #f59e0b); border-color: color-mix(in srgb, var(--warn, #f59e0b) 30%, transparent); background: color-mix(in srgb, var(--warn, #f59e0b) 12%, transparent); }
@media (max-width: 560px) {
  .sent-doc-base { display: none; }
  .sent-doc-body.expanded { max-height: 40vh; }
}
</style>
