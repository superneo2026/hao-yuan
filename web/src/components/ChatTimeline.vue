<script setup>
import { computed, nextTick, onBeforeUnmount, onBeforeUpdate, onMounted, onUpdated, ref, toRaw, watch } from 'vue'
import { useRouter } from 'vue-router'
import { currentSession, loadOlderMessages, recallSessionScroll, saveSessionScroll, state, toast } from '../stores/app'
import { chatImageUrl } from '../api/client'
import { openHtmlPreview } from '../composables/useHtmlPreview'
import { t } from '../i18n'
import { agentClass } from '../utils/agent'
import { resolveMessageLinks } from '../utils/links'
import AiOrb from './AiOrb.vue'
import BrandLogo from './BrandLogo.vue'
import DeliveryCard from './DeliveryCard.vue'
import TeamSummaryCard from './TeamSummaryCard.vue'
import ExecutionTrace from './ExecutionTrace.vue'
import Icon from './Icon.vue'
import Markdown from './Markdown.vue'
import SentPromptModal from './SentPromptModal.vue'

const router = useRouter()
const scroller = ref(null)
const autoScroll = ref(true)
const activityOpen = ref({})
const liveActivityOpen = ref(true)
const activeQuestionId = ref('')
const now = ref(Date.now())
const copiedKey = ref('')
const sentPreview = ref(null)
let ticking = null
let scrollScheduled = false
let copiedTimer = null
let restorePending = null
let beforeUpdate = null

function parseJson(text, fallback) {
  try {
    const value = JSON.parse(text || '')
    return value ?? fallback
  } catch {
    return fallback
  }
}

function normalizeMeta(raw) {
  if (!raw) return {}
  if (typeof raw === 'object') return raw
  return parseJson(raw, {})
}

function parseToolResult(content) {
  const parsed = parseJson(content, null)
  if (parsed && typeof parsed === 'object' && 'ok' in parsed) {
    return {
      ok: parsed.ok,
      result: parsed.result,
      error: parsed.error,
      status: parsed.ok ? 'done' : 'error',
      summary: typeof parsed.result === 'string' ? parsed.result.slice(0, 180) : ''
    }
  }
  return { status: 'done', result: content, error: '' }
}

function enrichTool(item) {
  // Read the raw activity map: tool.start/end fire constantly while a run is
  // active, and a reactive read here invalidated the entire groups computed
  // (re-parsing every message and re-rendering all history) on each event.
  const raw = toRaw(state.activity)
  const meta = (raw.tools || {})[item.call_id]
  if (meta) {
    if (item.ms === undefined && meta.ms !== undefined) item.ms = meta.ms
    if (!item.status && meta.status) item.status = meta.status
  }
  return item
}

function formatDuration(ms) {
  if (ms === undefined || ms === null || Number.isNaN(Number(ms)) || Number(ms) < 0) return ''
  const value = Number(ms)
  if (value < 1000) return `${Math.round(value)}ms`
  const seconds = value / 1000
  if (seconds < 60) return `${seconds.toFixed(seconds < 10 ? 1 : 0)}s`
  const minutes = Math.floor(seconds / 60)
  const rest = Math.round(seconds % 60)
  return `${minutes}m${rest ? ` ${rest}s` : ''}`
}

function deploymentActive() {
  const raw = state.delivery || currentSession.value?.delivery || null
  const data = typeof raw === 'string' ? parseJson(raw, null) : raw
  if (!data || typeof data !== 'object') return false
  const access = data.access || {}
  return data.deploy_expected !== false && access.verified === true && String(access.state || '') === 'running' && !!access.deploy_url
}

function cleanAssistantContent(message) {
  const content = String(message?.content || '')
  if (message?.kind !== 'delivery_summary' || deploymentActive()) return content
  const lines = content.split('\n')
  const out = []
  let skipSection = false
  for (const line of lines) {
    if (/^\s*\*\*交付与运行\*\*/.test(line)) {
      skipSection = true
      continue
    }
    if (skipSection && /^\s*\*\*/.test(line)) skipSection = false
    if (skipSection) continue
    if (/^\s*\*\*交付清单\*\*/.test(line)) continue
    out.push(line)
  }
  return out.join('\n').replace(/\n{3,}/g, '\n\n').trim()
}

const groups = computed(() => {
  const out = []
  const callIndex = new Map()
  let turn = null
  for (const message of state.messages) {
    if (message.role === 'system') {
      turn = null
      out.push({ kind: 'notice', id: message.id, content: message.content || '', created_at: message.created_at })
      continue
    }
    if (message.role === 'user') {
      turn = null
      out.push({ kind: 'user', id: message.id, content: message.content, meta: normalizeMeta(message.meta), created_at: message.created_at })
      continue
    }
    if (message.role === 'assistant') {
      if (!turn) {
        turn = { kind: 'turn', id: `turn-${message.id}`, segments: [], created_at: message.created_at }
        out.push(turn)
      }
      const rawCalls = parseJson(message.tool_args, [])
      const tools = (Array.isArray(rawCalls) ? rawCalls : []).map((call) => {
        let args = {}
        try { args = JSON.parse(call.function?.arguments || '{}') } catch { args = {} }
        const item = enrichTool({
          call_id: call.id,
          tool: call.function?.name,
          args,
          status: 'done'
        })
        callIndex.set(call.id, item)
        return item
      })
      turn.segments.push({
        id: message.id,
        content: cleanAssistantContent(message),
        reasoning: message.reasoning || '',
        meta: normalizeMeta(message.meta),
        tools,
        created_at: message.created_at
      })
      continue
    }
    if (message.role === 'tool') {
      const item = callIndex.get(message.tool_call_id)
      const parsed = parseToolResult(message.content)
      if (item) {
        Object.assign(item, parsed, { tool: item.tool || message.tool_name, args: item.args || parseJson(message.tool_args, {}) })
      } else if (turn) {
        const tool = enrichTool({ call_id: message.tool_call_id || message.id, tool: message.tool_name, args: parseJson(message.tool_args, {}), ...parsed })
        turn.segments.push({ id: message.id, content: '', reasoning: '', tools: [tool], created_at: message.created_at })
        callIndex.set(message.tool_call_id || message.id, tool)
      } else {
        out.push({
          kind: 'tool',
          id: message.id,
          tools: [enrichTool({ call_id: message.tool_call_id || message.id, tool: message.tool_name, args: parseJson(message.tool_args, {}), ...parsed })]
        })
      }
    }
  }

  for (const group of out) {
    if (group.kind !== 'turn') continue
    let step = 0
    const reasoningParts = []
    let reasoningCount = 0
    for (const segment of group.segments) {
      if (segment.reasoning.trim()) {
        reasoningParts.push(segment.reasoning.trim())
        reasoningCount++
      }
      for (const tool of segment.tools) tool.step = ++step
    }
    group.reasoning = reasoningParts.join('\n\n')
    group.reasoningCount = reasoningCount
    group.stepCount = step
    for (let index = group.segments.length - 1; index >= 0; index--) {
      if (group.segments[index].content.trim()) {
        group.lastSegment = group.segments[index]
        break
      }
    }
  }
  return out
})

const userQuestions = computed(() =>
  groups.value
    .filter((group) => group.kind === 'user')
    .map((group, index) => ({
      id: group.id,
      order: index + 1,
      content: group.content || ((group.meta?.images || []).length ? t('chat.image', {}, '图片') : '')
    }))
)

const lastAssistantMessage = computed(() => {
  for (let i = state.messages.length - 1; i >= 0; i -= 1) {
    if (state.messages[i].role === 'assistant') return state.messages[i]
  }
  return null
})

function sameText(a, b) {
  const left = String(a || '').trim()
  return left !== '' && left === String(b || '').trim()
}

// Guard: a persisted message and its still-open live buffer must never render side by side
// (duplicate assistant bubble) when events arrive out of order.
const liveText = computed(() => {
  const text = Object.values(state.live.streams).join('')
  return sameText(text, lastAssistantMessage.value?.content) ? '' : text
})
const hasLiveReasoning = computed(() => {
  const values = Object.values(state.live.reasoning)
  if (!values.some((text) => String(text || '').trim())) return false
  const text = values.join('')
  return !sameText(text, lastAssistantMessage.value?.reasoning)
})
const liveTools = computed(() => state.live.toolOrder.map((id) => state.live.tools[id]).filter(Boolean))
const liveProgress = computed(() => state.live.progress || null)

const isBusy = computed(() => ['running', 'queued', 'waiting_input'].includes(currentSession.value?.status))
const activeTeams = computed(() =>
  (state.sessionTeams || []).filter((team) => ['planning', 'running', 'merging'].includes(team.status))
)
const showEmpty = computed(
  () => !state.messages.length && !liveText.value && liveTools.value.length === 0 && !activeTeams.value.length
)

const liveDone = computed(() => liveTools.value.filter((tool) => tool.status === 'done').length)
const liveFailed = computed(() => liveTools.value.filter((tool) => tool.status === 'error').length)
const liveTotal = computed(() => Math.max(state.activity.steps || 0, liveTools.value.length))
const livePhase = computed(() => {
  const status = currentSession.value?.status
  if (status === 'waiting_input') return t('run.waitingApproval')
  if (status === 'queued') return t('run.queued')
  if (liveTools.value.some((tool) => tool.status === 'running')) return t('run.working')
  if (hasLiveReasoning.value && !liveText.value) return t('run.thinking')
  if (liveProgress.value?.phase === 'model' && !liveText.value) return t('run.working')
  return t('run.working')
})
const liveElapsed = computed(() => {
  const start = state.activity.startedAt
  if (!start) return ''
  const end = state.activity.endedAt || now.value
  return formatDuration(end - start)
})

const allTools = computed(() =>
  groups.value.flatMap((group) => (group.kind === 'turn' ? group.segments.flatMap((segment) => segment.tools) : group.tools || []))
)
const toolTotal = computed(() => allTools.value.length)
const toolFailed = computed(() => allTools.value.filter((tool) => tool.status === 'error').length)
const runHasError = computed(() => currentSession.value?.status === 'error')
const runWarned = computed(() => !runHasError.value && toolFailed.value > 0)
const runElapsed = computed(() => {
  const { startedAt, endedAt } = state.activity
  if (startedAt && endedAt) return formatDuration(endedAt - startedAt)
  const run = state.runs?.[0]
  if (run?.created_at && run?.updated_at) return formatDuration(Date.parse(String(run.updated_at).replace(' ', 'T')) - Date.parse(String(run.created_at).replace(' ', 'T')))
  return ''
})
const runSteps = computed(() => {
  const run = state.runs?.[0]
  if (run?.step_count) return Number(run.step_count)
  return state.activity.steps || groups.value.filter((group) => group.kind === 'turn').reduce((sum, group) => sum + group.segments.length, 0)
})
const runTokens = computed(() => Number(currentSession.value?.total_prompt || 0) + Number(currentSession.value?.total_completion || 0))
const showSummary = computed(() => {
  const status = currentSession.value?.status
  return !isBusy.value && (status === 'done' || status === 'error') && toolTotal.value > 0
})
const delivery = computed(() => {
  const raw = state.delivery || currentSession.value?.delivery || null
  if (!raw) return null
  if (typeof raw === 'string') return parseJson(raw, null)
  return typeof raw === 'object' ? raw : null
})

function groupDuration(tools) {
  const total = tools.reduce((sum, tool) => sum + (Number(tool.ms) || 0), 0)
  return total ? formatDuration(total) : ''
}

function activityVisible(id) {
  return activityOpen.value[id] === true
}

function toggleActivity(id, visible) {
  activityOpen.value[id] = !visible
}

function toggleLiveActivity() {
  liveActivityOpen.value = !liveActivityOpen.value
}

function atBottom() {
  const el = scroller.value
  if (!el) return true
  return el.scrollHeight - el.scrollTop - el.clientHeight < 140
}

function syncActiveQuestion() {
  const el = scroller.value
  if (!el || !userQuestions.value.length) return
  const edges = Array.from(el.querySelectorAll('[data-user-id]'))
  const line = el.getBoundingClientRect().top + 72
  let current = edges[0]?.dataset.userId || ''
  for (const node of edges) {
    if (node.getBoundingClientRect().top <= line) current = node.dataset.userId
    else break
  }
  activeQuestionId.value = current
}

function captureScroll(id = state.currentId) {
  const el = scroller.value
  if (!el || !id) return
  const atBottom = el.scrollHeight - el.scrollTop - el.clientHeight < 140
  let anchorId = ''
  let anchorOffset = 0
  if (!atBottom) {
    const top = el.getBoundingClientRect().top
    for (const node of el.querySelectorAll('[data-entry-id]')) {
      const rect = node.getBoundingClientRect()
      if (rect.bottom > top) {
        anchorId = node.getAttribute('data-entry-id') || ''
        anchorOffset = rect.top - top
        break
      }
    }
  }
  saveSessionScroll(id, {
    atBottom,
    id: anchorId,
    offset: anchorOffset,
    scrollTop: el.scrollTop
  })
}

function restoreScroll(target) {
  const el = scroller.value
  if (!el || !target) return false
  if (target.atBottom) {
    autoScroll.value = true
    scrollBottom(false)
    return true
  }
  autoScroll.value = false
  if (target.id) {
    const raw = String(target.id).replace(/"/g, '\\"')
    const node = el.querySelector(`[data-entry-id="${raw}"]`)
    if (!node) return false
    const delta = node.getBoundingClientRect().top - el.getBoundingClientRect().top - (Number(target.offset) || 0)
    el.scrollTop = Math.max(0, el.scrollTop + delta)
    return true
  }
  if (Number.isFinite(Number(target.scrollTop)) && el.scrollHeight > el.clientHeight) {
    el.scrollTop = Math.max(0, Math.min(Number(target.scrollTop), el.scrollHeight - el.clientHeight))
    return true
  }
  return false
}

function onScroll() {
  autoScroll.value = atBottom()
  if (autoScroll.value && restorePending) restorePending = null
  syncActiveQuestion()
}

function onBeforeUnload() {
  captureScroll()
}

function onTeamUpdate() {
  if (autoScroll.value) scrollBottom(false)
}

function scrollBottom(smooth = true) {
  if (scrollScheduled) return
  scrollScheduled = true
  nextTick(() => {
    scrollScheduled = false
    const el = scroller.value
    if (!el) return
    el.scrollTo({ top: el.scrollHeight, behavior: smooth ? 'smooth' : 'auto' })
  })
}

function jumpToQuestion(id) {
  const el = scroller.value
  const node = el?.querySelector(`[data-user-id="${String(id).replace(/"/g, '\\"')}"]`)
  if (!el || !node) return
  const top = node.getBoundingClientRect().top - el.getBoundingClientRect().top + el.scrollTop - 12
  el.scrollTo({ top: Math.max(0, top), behavior: 'smooth' })
  activeQuestionId.value = id
}

watch(
  [() => state.scrollTick, liveText, hasLiveReasoning, liveTools, () => state.messages.length],
  () => {
    if (autoScroll.value) scrollBottom(false)
    else if (restorePending) {
      nextTick(() => {
        if (restorePending && restoreScroll(restorePending)) restorePending = null
      })
    }
  }
)

watch(
  () => groups.value.length,
  () => nextTick(syncActiveQuestion)
)

watch(
  () => state.currentId,
  (id, prevId) => {
    if (prevId && prevId !== id) captureScroll(prevId)
    liveActivityOpen.value = true
    activityOpen.value = {}
    activeQuestionId.value = ''
    const saved = recallSessionScroll(id)
    restorePending = saved && !saved.atBottom ? saved : null
    autoScroll.value = saved ? Boolean(saved.atBottom) : true
    nextTick(() => {
      if (state.currentId !== id) return
      if (restorePending && restoreScroll(restorePending)) restorePending = null
      else if (autoScroll.value) scrollBottom(false)
      syncActiveQuestion()
    })
  },
  { immediate: true }
)

watch(
  isBusy,
  (busy) => {
    if (busy) {
      now.value = Date.now()
      if (!ticking) ticking = setInterval(() => { now.value = Date.now() }, 1000)
    } else if (ticking) {
      clearInterval(ticking)
      ticking = null
    }
  },
  { immediate: true }
)

onBeforeUpdate(() => {
  const el = scroller.value
  if (!el) return
  beforeUpdate = {
    height: el.scrollHeight,
    top: el.scrollTop,
    firstSeq: Number(state.messages[0]?.seq || 0)
  }
})

onUpdated(() => {
  const el = scroller.value
  const prev = beforeUpdate
  beforeUpdate = null
  if (!el || !prev) return
  if (restorePending) {
    if (restoreScroll(restorePending)) restorePending = null
    return
  }
  const firstSeq = Number(state.messages[0]?.seq || 0)
  if (firstSeq && prev.firstSeq && firstSeq < prev.firstSeq && !autoScroll.value) {
    // Older history was prepended: keep the currently visible content anchored.
    el.scrollTop = prev.top + (el.scrollHeight - prev.height)
  }
})

onMounted(() => {
  window.addEventListener('beforeunload', onBeforeUnload)
  nextTick(() => {
    if (restorePending && restoreScroll(restorePending)) restorePending = null
    else if (autoScroll.value) scrollBottom(false)
    syncActiveQuestion()
  })
})
onBeforeUnmount(() => {
  captureScroll()
  window.removeEventListener('beforeunload', onBeforeUnload)
  if (ticking) clearInterval(ticking)
  if (copiedTimer) clearTimeout(copiedTimer)
})

function fallbackCopy(value) {
  const area = document.createElement('textarea')
  area.value = value
  area.setAttribute('readonly', '')
  area.style.position = 'fixed'
  area.style.top = '-9999px'
  area.style.opacity = '0'
  document.body.appendChild(area)
  area.select()
  const ok = document.execCommand('copy')
  document.body.removeChild(area)
  if (!ok) throw new Error('copy failed')
}

function flashCopied(key) {
  if (!key) return
  copiedKey.value = key
  if (copiedTimer) clearTimeout(copiedTimer)
  copiedTimer = setTimeout(() => { copiedKey.value = '' }, 1200)
}

async function copy(text, key = '') {
  const value = resolveMessageLinks(text || '')
  try {
    if (navigator.clipboard && navigator.clipboard.writeText) {
      await navigator.clipboard.writeText(value)
    } else {
      fallbackCopy(value)
    }
    toast(t('common.copied'), 'good', 1800)
    flashCopied(key)
  } catch {
    try {
      fallbackCopy(value)
      toast(t('common.copied'), 'good', 1800)
      flashCopied(key)
    } catch {
      toast(t('common.copyFailed'), 'bad', 2400)
    }
  }
}

function timeLabel(value) {
  if (!value) return ''
  const date = new Date(String(value).replace(' ', 'T'))
  if (Number.isNaN(date.getTime())) return ''
  return date.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' })
}

function hasMentions(meta) {
  return Boolean(
    meta?.agent_mentions?.length ||
      meta?.team_mentions?.length ||
      meta?.doc_mentions?.length ||
      meta?.html_mentions?.length ||
      meta?.skill_mentions?.length ||
      meta?.connector_mentions?.length ||
      meta?.output_target?.mode === 'kb' ||
      meta?.output_target?.mode === 'html'
  )
}

function outputTargetLabel(target) {
  if (!target || (target.mode !== 'kb' && target.mode !== 'html')) return ''
  const base = target.mode === 'html' ? '# 输出到HTML页面' : '# 输出到知识库文档'
  return target.title ? `${base} · ${target.title}` : base
}

function openSentPreview(group) {
  sentPreview.value = {
    id: group.id,
    content: group.content || '',
    meta: normalizeMeta(group.meta)
  }
}

function outputResult(segment) {
  const result = segment?.meta?.output_result
  return result && result.ok ? result : null
}

function openOutputResult(result) {
  if (!result) return
  if (result.mode === 'html' && result.view_url) {
    openHtmlPreview(result.view_url, result.title || '')
    return
  }
  if (result.mode === 'kb' && result.doc_id) {
    router.push({ name: 'knowledge-doc', params: { docId: String(result.doc_id) } })
  }
}
</script>

<template>
  <div class="timeline-wrap" :class="agentClass(currentSession?.kind)">
    <div ref="scroller" class="timeline scroll-y" @scroll="onScroll">
      <div v-if="state.switching" class="empty-state">
        <div class="empty-inner">
          <span class="spinner" style="width: 16px; height: 16px" />
          <p class="muted">{{ t('chat.loadingSession') }}</p>
        </div>
      </div>

      <div v-else-if="showEmpty" class="empty-state">
        <div class="empty-inner">
          <div class="welcome-mark">
            <BrandLogo :size="70" />
          </div>
          <h2>{{ t('chat.whatBuild') }}</h2>
          <p>
            {{ t('chat.welcomeDesc') }}
            <span class="mono" style="color: var(--ink-2)">{{ currentSession?.workspace || t('chat.noWorkspace') }}</span>
          </p>
        </div>
      </div>

      <div v-else class="timeline-inner">
        <div v-if="state.messageHasMore || state.autoLoadingOlder" class="history-load">
          <span v-if="state.autoLoadingOlder || state.loadingOlder" class="history-load-btn" aria-live="polite">
            <span class="spinner" style="width: 10px; height: 10px" />
            <span>{{ t('chat.loadingOlder', {}, '自动加载更早消息中...') }}</span>
          </span>
          <button v-else type="button" class="history-load-btn" @click="loadOlderMessages">
            <span>{{ t('chat.loadEarlier', {}, '加载更早消息') }}</span>
          </button>
        </div>
        <div v-for="group in groups" :key="group.id" :data-entry-id="group.id" class="log-entry slide-up" :class="group.kind">
          <template v-if="group.kind === 'user'">
            <div class="log-row user-row" :data-user-id="group.id">
              <div class="log-head user-head">
                <span class="role-badge user">{{ t('chat.you') }}</span>
                <span v-if="timeLabel(group.created_at)" class="log-time">{{ timeLabel(group.created_at) }}</span>
              </div>
              <div v-if="(group.meta.images || []).length" class="user-images">
                <a
                  v-for="image in group.meta.images"
                  :key="image.id"
                  class="user-image"
                  :href="chatImageUrl(image)"
                  target="_blank"
                  rel="noopener"
                  :title="image.name || 'image'"
                >
                  <img :src="chatImageUrl(image)" :alt="image.name || 'image'" loading="lazy" />
                </a>
              </div>
              <div v-if="(group.content || '').trim() || !(group.meta.images || []).length" class="user-text">{{ group.content }}</div>
              <div v-if="hasMentions(group.meta)" class="user-mentions">
                <span v-if="outputTargetLabel(group.meta.output_target)" class="user-mention output" :class="group.meta.output_target.mode">
                  <Icon :name="group.meta.output_target.mode === 'html' ? 'code' : 'book'" :size="10" />{{ outputTargetLabel(group.meta.output_target) }}
                </span>
                <span v-for="agent in group.meta.agent_mentions || []" :key="'a-' + agent.name" class="user-mention role">
                  <Icon name="user" :size="10" />{{ agent.label || agent.name }}
                </span>
                <span v-for="team in group.meta.team_mentions || []" :key="'t-' + team.name" class="user-mention team">
                  <Icon name="network" :size="10" />{{ team.label || team.name }}
                </span>
                <span v-for="doc in group.meta.doc_mentions || []" :key="'d-' + doc.id" class="user-mention doc">
                  <Icon name="book" :size="10" />{{ doc.title || doc.id }}
                </span>
                <span v-for="page in group.meta.html_mentions || []" :key="'h-' + page.id" class="user-mention html">
                  <Icon name="code" :size="10" />{{ page.title || page.id }}
                </span>
                <span v-for="skill in group.meta.skill_mentions || []" :key="'s-' + skill.name" class="user-mention skill">
                  <Icon name="sparkles" :size="10" />{{ skill.label || skill.name }}
                </span>
                <span v-for="connector in group.meta.connector_mentions || []" :key="'c-' + connector.name" class="user-mention connector">
                  <Icon name="puzzle" :size="10" />{{ connector.label || connector.name }}
                </span>
                <button type="button" class="user-mention-more" @click="openSentPreview(group)">
                  <Icon name="eye" :size="10" />{{ t('chat.viewSent', {}, '查看发送内容') }}
                </button>
              </div>
              <div class="user-foot">
                <button class="ghost-icon" :title="t('common.copy')" @click="copy(group.content, group.id)">
                  <Icon :name="copiedKey === group.id ? 'check' : 'copy'" :size="12" />
                </button>
              </div>
            </div>
          </template>

          <template v-else-if="group.kind === 'turn'">
            <div class="log-row assistant-block">
              <div class="log-head">
                <AiOrb status="done" :size="22" :rings="false" />
                <span v-if="timeLabel(group.created_at)" class="log-time">{{ timeLabel(group.created_at) }}</span>
                <span v-if="group.stepCount" class="log-stat mono">{{ t('run.steps') }} {{ group.stepCount }}</span>
              </div>

              <template v-for="segment in group.segments" :key="segment.id">
                <div v-if="segment.content && segment.content.trim()" class="assistant-text">
                  <Markdown :content="segment.content" />
                  <div class="assistant-foot">
                    <button class="ghost-icon" :title="t('common.copy')" @click="copy(segment.content, segment.id)">
                      <Icon :name="copiedKey === segment.id ? 'check' : 'copy'" :size="12" />
                    </button>
                  </div>
                </div>
                <div v-if="outputResult(segment)" class="output-result" :class="outputResult(segment).mode">
                  <span class="output-result-icon">
                    <Icon :name="outputResult(segment).mode === 'html' ? 'code' : 'book'" :size="16" />
                  </span>
                  <span class="output-result-body">
                    <b>{{ outputResult(segment).mode === 'html' ? t('output.resultHtml', {}, '已生成 HTML 页面') : t('output.resultKb', {}, '已写入知识库文档') }}</b>
                    <span>{{ outputResult(segment).title || outputResult(segment).doc_id }}</span>
                  </span>
                  <button type="button" class="output-result-btn" @click="openOutputResult(outputResult(segment))">
                    {{ outputResult(segment).mode === 'html' ? t('output.openHtml', {}, '打开 HTML 页面') : t('output.openKb', {}, '查看知识库文档') }}
                    <Icon name="arrow-right" :size="12" />
                  </button>
                </div>
                <div v-if="segment.tools.length" class="tool-group">
                  <button class="tool-group-head" type="button" @click="toggleActivity(segment.id, activityVisible(segment.id))">
                    <Icon name="layers" :size="12" />
                    <span>{{ t('run.activity') }}</span>
                    <span class="tool-group-count mono">{{ segment.tools.length }}</span>
                    <span class="spacer" />
                    <span v-if="groupDuration(segment.tools)" class="tool-group-dur mono">{{ groupDuration(segment.tools) }}</span>
                    <Icon :name="activityVisible(segment.id) ? 'chevron-down' : 'chevron-right'" :size="12" />
                  </button>
                  <div v-if="activityVisible(segment.id)" class="tool-list">
                    <ExecutionTrace :tools="segment.tools" />
                  </div>
                </div>
              </template>
            </div>
          </template>

          <template v-else-if="group.kind === 'notice'">
            <div class="log-row notice-row">
              <div class="system-notice">
                <div class="system-notice-head">
                  <Icon name="network" :size="13" />
                  <span>{{ t('chat.orchNotice', {}, '编排通知') }}</span>
                </div>
                <Markdown :content="group.content" />
              </div>
            </div>
          </template>

          <template v-else>
            <div class="log-row tool-only">
              <div class="tool-list">
                <ExecutionTrace :tools="group.tools" />
              </div>
            </div>
          </template>
        </div>

        <div v-if="isBusy && !liveTools.length && !liveText && !hasLiveReasoning" class="live-run">
          <span class="live-run-dot" />
          <span class="live-run-phase">{{ livePhase }}</span>
          <span v-if="liveElapsed" class="mono">{{ liveElapsed }}</span>
          <span v-if="liveTotal" class="mono">{{ liveDone }}/{{ liveTotal }}</span>
          <span class="spacer" />
          <span v-if="currentSession?.model" class="live-run-model mono">{{ currentSession.model }}</span>
        </div>

        <div v-if="liveTools.length || liveText || hasLiveReasoning" class="log-entry live">
          <div class="log-row assistant-block live-block">
            <div class="log-head">
              <AiOrb :status="currentSession?.status || 'running'" :size="22" :rings="false" />
              <span v-if="isBusy && !liveTools.length" class="spinner" style="width: 10px; height: 10px" />
              <span v-if="isBusy" class="live-run-phase">{{ livePhase }}</span>
              <span v-if="isBusy && liveElapsed" class="mono log-time">{{ liveElapsed }}</span>
              <span v-if="isBusy && liveTotal" class="mono log-time">{{ liveDone }}/{{ liveTotal }}</span>
              <span v-if="isBusy && liveFailed" class="live-run-fail">{{ t('run.failedCount', { n: liveFailed }) }}</span>
              <span class="spacer" />
              <span v-if="currentSession?.model" class="live-run-model mono">{{ currentSession.model }}</span>
            </div>

            <div v-if="liveText" class="assistant-text" :class="{ streaming: isBusy }">
              <Markdown :content="liveText" :streaming="isBusy" />
            </div>

            <div v-if="liveTools.length" class="tool-group">
              <button class="tool-group-head" type="button" :aria-expanded="liveActivityOpen" @click="toggleLiveActivity">
                <Icon name="layers" :size="12" />
                <span>{{ t('run.activity') }}</span>
                <span class="tool-group-count mono">{{ liveDone }}/{{ liveTools.length }}</span>
                <span class="spacer" />
                <span v-if="liveFailed" class="live-run-fail">{{ t('run.failedCount', { n: liveFailed }) }}</span>
                <span v-if="isBusy" class="spinner" style="width: 10px; height: 10px" />
                <Icon :name="liveActivityOpen ? 'chevron-down' : 'chevron-right'" :size="12" />
              </button>
              <div v-if="liveActivityOpen" class="tool-list">
                <ExecutionTrace :tools="liveTools" />
              </div>
            </div>
          </div>
        </div>

        <DeliveryCard v-if="delivery && !isBusy" :delivery="delivery" />

        <div v-if="showSummary" class="run-summary" :class="{ hasError: runHasError, hasWarn: runWarned }">
          <Icon :name="runHasError || runWarned ? 'alert' : 'check'" :size="13" />
          <b>{{ runHasError ? t('run.summaryError') : runWarned ? t('run.summaryWarn') : t('run.summaryTitle') }}</b>
          <span class="summary-items">
            <span v-if="runElapsed">{{ t('run.elapsed') }} {{ runElapsed }}</span>
            <span>{{ t('run.steps') }} {{ runSteps }}</span>
            <span>{{ t('run.ops') }} {{ toolTotal }}</span>
            <span :class="{ bad: runHasError, warnText: runWarned }">{{ t('run.failed') }} {{ toolFailed }}</span>
            <span v-if="runTokens" class="mono">Token {{ runTokens.toLocaleString() }}</span>
          </span>
        </div>

        <div v-for="team in activeTeams" :key="team.id" class="timeline-team-run">
          <TeamSummaryCard :team="team" embedded @update="onTeamUpdate" />
        </div>

        <div style="height: 12px" />
      </div>
    </div>

    <button v-if="!autoScroll && !showEmpty" class="jump-bottom" @click="scrollBottom()">
      <Icon name="chevron-down" :size="14" /> {{ t('chat.latest') }}
    </button>

    <div v-if="!showEmpty && userQuestions.length" class="question-rail" :class="{ scrollable: userQuestions.length > 12 }">
      <button
        v-for="question in userQuestions"
        :key="question.id"
        type="button"
        class="question-pin"
        :class="{ active: question.id === activeQuestionId }"
        :aria-label="question.content"
        :title="question.content"
        @click="jumpToQuestion(question.id)"
      >
        <span class="question-pin-dot" />
        <span class="question-tip">
          <span class="question-tip-index">Q{{ question.order }}</span>
          <span class="question-tip-text">{{ question.content }}</span>
        </span>
      </button>
    </div>
  </div>
  <SentPromptModal
    v-if="sentPreview"
    :content="sentPreview.content"
    :meta="sentPreview.meta"
    @close="sentPreview = null"
  />
</template>

<style scoped>
.timeline-wrap { position: relative; min-height: 0; flex: 1; display: flex; flex-direction: column; container-type: inline-size; }
.timeline {
  flex: 1;
  padding: 24px 28px 12px;
  background:
    radial-gradient(780px 440px at 84% -8%, var(--chat-wash-1), transparent 62%),
    radial-gradient(640px 400px at 6% 106%, var(--chat-wash-2), transparent 60%);
}
.timeline-inner { max-width: 860px; margin: 0 auto; display: flex; flex-direction: column; gap: 26px; }
.timeline-team-run { min-width: 0; }
.load-earlier { display: flex; justify-content: center; }
.log-entry { display: flex; flex-direction: column; }
.log-row { min-width: 0; display: flex; flex-direction: column; gap: 10px; }
.log-head { display: flex; align-items: center; gap: 8px; min-height: 18px; }
.role-badge { height: 19px; padding: 0 7px; border-radius: 6px; display: inline-flex; align-items: center; font-size: 9px; font-weight: 720; letter-spacing: .08em; text-transform: uppercase; }
.user-images { display: flex; flex-wrap: wrap; gap: 8px; }
.user-image { display: block; width: 132px; height: 132px; border-radius: 12px; overflow: hidden; border: 1px solid var(--line); background: var(--surface-2); box-shadow: var(--shadow-card); transition: transform .16s var(--ease), border-color .16s var(--ease); }
.user-image:hover { transform: translateY(-1px); border-color: var(--brand-line); }
.user-image img { width: 100%; height: 100%; object-fit: cover; display: block; }
.role-badge.user { background: color-mix(in srgb, var(--user-brand) 16%, transparent); color: var(--user-brand); border: 1px solid color-mix(in srgb, var(--user-brand) 24%, transparent); }
.role-badge.bot { width: 19px; padding: 0; justify-content: center; background: var(--brand-gradient-vivid); color: #fff; letter-spacing: 0; font-size: 10px; box-shadow: 0 4px 12px color-mix(in srgb, var(--brand) 34%, transparent), inset 0 1px 0 rgba(255, 255, 255, .28); }
.live-badge { animation: pulse 2s infinite; }
.log-time { font-size: 10.5px; color: var(--faint); font-variant-numeric: tabular-nums; }
.log-stat { font-size: 10px; color: var(--faint); }
.user-row { align-items: flex-end; gap: 6px; }
.user-row .log-head { width: 100%; justify-content: flex-end; }
.user-row .log-head .spacer { display: none; }
.user-row .ghost-icon { opacity: .5; }
.user-row:hover .ghost-icon { opacity: 1; }
.user-foot { align-self: flex-end; display: flex; justify-content: flex-end; margin-top: -4px; }
.user-text {
  align-self: flex-end;
  max-width: min(72%, 580px);
  white-space: pre-wrap;
  word-break: break-word;
  font-size: 13.5px;
  line-height: 1.72;
  color: var(--user-bubble-ink);
  padding: 11px 15px;
  background: var(--user-bubble);
  border: 1px solid var(--user-border);
  border-radius: 18px 18px 6px 18px;
  box-shadow: 0 12px 28px var(--user-glow), inset 0 1px 0 rgba(255, 255, 255, .18);
  text-shadow: 0 1px 1px rgba(0, 0, 0, .12);
}
.user-mentions { display: flex; flex-wrap: wrap; gap: 5px; justify-content: flex-end; max-width: min(72%, 580px); }
.user-mention { display: inline-flex; align-items: center; gap: 4px; height: 20px; padding: 0 7px; border-radius: 6px; font-size: 10.5px; font-weight: 550; border: 1px solid var(--line); background: var(--surface-2); color: var(--muted); }
.user-mention.role { color: var(--brand); border-color: var(--brand-line); background: var(--brand-soft); }
.user-mention.team { color: var(--brand-2, #a78bfa); border-color: color-mix(in srgb, var(--brand-2, #a78bfa) 30%, transparent); background: color-mix(in srgb, var(--brand-2, #a78bfa) 12%, transparent); }
.user-mention.skill { color: var(--brand-2, #a78bfa); border-color: color-mix(in srgb, var(--brand-2, #a78bfa) 30%, transparent); background: color-mix(in srgb, var(--brand-2, #a78bfa) 12%, transparent); }
.user-mention.connector { color: var(--warn, #f59e0b); border-color: color-mix(in srgb, var(--warn, #f59e0b) 30%, transparent); background: color-mix(in srgb, var(--warn, #f59e0b) 12%, transparent); }
.user-mention.html { color: #b45309; border-color: color-mix(in srgb, #f59e0b 34%, transparent); background: color-mix(in srgb, #f59e0b 14%, transparent); }
.user-mention.output { color: var(--brand); border-color: var(--brand-line); background: var(--brand-soft); font-weight: 650; }
.user-mention.output.html { color: #b45309; border-color: color-mix(in srgb, #f59e0b 34%, transparent); background: color-mix(in srgb, #f59e0b 14%, transparent); }
.output-result {
  display: flex;
  align-items: center;
  gap: 10px;
  margin-top: 10px;
  padding: 10px 12px;
  border: 1px solid var(--brand-line);
  border-radius: 12px;
  background: var(--brand-soft);
}
.output-result.html {
  border-color: color-mix(in srgb, #f59e0b 36%, transparent);
  background: color-mix(in srgb, #f59e0b 12%, transparent);
}
.output-result-icon {
  flex: 0 0 32px;
  width: 32px;
  height: 32px;
  display: grid;
  place-items: center;
  border-radius: 9px;
  background: color-mix(in srgb, var(--brand) 14%, transparent);
  color: var(--brand);
}
.output-result.html .output-result-icon {
  background: color-mix(in srgb, #f59e0b 18%, transparent);
  color: #b45309;
}
.output-result-body {
  flex: 1;
  min-width: 0;
  display: flex;
  flex-direction: column;
  gap: 2px;
}
.output-result-body b { font-size: 12.5px; color: var(--ink); }
.output-result-body span { font-size: 11.5px; color: var(--muted); overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.output-result-btn {
  flex: 0 0 auto;
  display: inline-flex;
  align-items: center;
  gap: 4px;
  height: 30px;
  padding: 0 11px;
  border: 1px solid var(--brand-line);
  border-radius: 8px;
  background: var(--surface);
  color: var(--brand);
  font: inherit;
  font-size: 12px;
  font-weight: 600;
  cursor: pointer;
}
.output-result.html .output-result-btn { color: #b45309; border-color: color-mix(in srgb, #f59e0b 36%, transparent); }
.output-result-btn:hover { filter: brightness(1.04); box-shadow: 0 4px 12px rgba(0,0,0,.08); }
.user-mention-more { display: inline-flex; align-items: center; gap: 4px; height: 20px; padding: 0 8px; border-radius: 6px; font-size: 10.5px; font-weight: 600; border: 1px dashed var(--line-strong); background: transparent; color: var(--muted); cursor: pointer; transition: .14s var(--ease, ease); }
.user-mention-more:hover { color: var(--brand); border-color: var(--brand-line); background: var(--brand-soft); }
.assistant-block {
  position: relative;
  padding: 14px 16px 14px 18px;
  border: 1px solid var(--ai-border);
  border-radius: 18px;
  background:
    radial-gradient(460px 220px at 2% -12%, color-mix(in srgb, var(--agent, var(--brand)) 12%, transparent), transparent 72%),
    radial-gradient(380px 200px at 102% 124%, color-mix(in srgb, var(--agent-2, var(--brand-2)) 7%, transparent), transparent 70%),
    radial-gradient(300px 180px at 88% 108%, var(--accent-soft), transparent 72%),
    var(--ai-bubble);
  box-shadow: var(--ai-shadow);
  overflow: hidden;
}
.assistant-block::before {
  content: "";
  position: absolute;
  left: 0;
  top: 12px;
  bottom: 12px;
  width: 3px;
  border-radius: 0 3px 3px 0;
  background: linear-gradient(var(--agent, var(--brand)), var(--agent-2, var(--brand-2)));
  box-shadow: 0 0 18px color-mix(in srgb, var(--agent, var(--brand)) 62%, transparent);
  opacity: .92;
  pointer-events: none;
}
.assistant-block::after {
  content: "";
  position: absolute;
  inset: 0 0 auto 0;
  height: 1px;
  background: linear-gradient(90deg, transparent, color-mix(in srgb, var(--agent, var(--brand)) 42%, transparent), color-mix(in srgb, var(--agent-2, var(--brand-2)) 30%, transparent), transparent);
  opacity: .55;
  pointer-events: none;
}
.live-block::before { animation: accent-breathe 2.2s ease-in-out infinite; }
@keyframes accent-breathe { 0%, 100% { opacity: .5 } 50% { opacity: 1 } }
.assistant-text { min-width: 0; color: var(--ink-2); font-size: 14px; line-height: 1.78; }
.assistant-foot { display: flex; justify-content: flex-end; margin-top: -4px; }
.assistant-text.streaming .markdown > :last-child::after {
  content: '';
  display: inline-block;
  width: 6px;
  height: 1.02em;
  margin-left: 2px;
  border-radius: 2px;
  background: var(--agent, var(--brand));
  vertical-align: text-bottom;
  animation: caret 1s steps(1) infinite;
}
@keyframes caret { 50% { opacity: 0 } }
.ghost-icon { display: inline-grid; place-items: center; width: 20px; height: 20px; padding: 0; border: 0; border-radius: 5px; background: transparent; color: var(--faint); opacity: 0; flex: 0 0 auto; transition: opacity .15s var(--ease), color .15s var(--ease), background .15s var(--ease); }
.log-entry.turn .ghost-icon { opacity: .5; }
.log-row:hover .ghost-icon { opacity: .8; }
.ghost-icon:hover { color: var(--ink); background: var(--surface-3); opacity: 1; }

.thinking { align-self: stretch; border: 1px solid var(--line); border-radius: 9px; background: color-mix(in srgb, var(--surface-2) 60%, transparent); overflow: hidden; }
.thinking summary { display: flex; align-items: center; gap: 6px; padding: 6px 10px; color: var(--muted); font-size: 11.5px; cursor: pointer; list-style: none; }
.thinking summary::-webkit-details-marker { display: none; }
.thinking-count { font-size: 10px; color: var(--faint); }
.thinking-caret { transition: transform .18s var(--ease); }
.thinking[open] .thinking-caret { transform: rotate(90deg); }
.thinking-body { padding: 0 12px 9px; color: var(--muted); font-size: 12px; line-height: 1.68; white-space: pre-wrap; max-height: 260px; overflow-y: auto; }

.tool-group { align-self: stretch; display: flex; flex-direction: column; gap: 6px; }
.tool-group-head { align-self: flex-start; display: inline-flex; align-items: center; gap: 6px; padding: 2px 2px; border: 0; background: transparent; color: var(--muted); font-size: 11px; font-weight: 560; text-align: left; border-radius: 6px; }
.tool-group-head:hover { color: var(--ink); }
.tool-group-head .spacer { flex: 1; }
.tool-group-count { font-size: 9.5px; padding: 0 5px; height: 15px; display: inline-flex; align-items: center; border-radius: 4px; background: var(--surface-3); color: var(--muted); }
.tool-group-dur { font-size: 10px; color: var(--faint); }
.tool-list { min-width: 0; }

.history-load { display: flex; justify-content: center; padding: 2px 0 10px; }
.history-load-btn { display: inline-flex; align-items: center; gap: 6px; padding: 5px 12px; border: 1px solid var(--line); border-radius: 99px; background: var(--surface); color: var(--muted); font-size: 11.5px; cursor: pointer; }
.history-load-btn:hover:not(:disabled) { color: var(--ink); border-color: color-mix(in srgb, var(--brand) 36%, var(--line)); }
.history-load-btn:disabled { opacity: .65; cursor: default; }
.live-run { display: flex; align-items: center; gap: 9px; padding: 2px 2px; font-size: 11.5px; color: var(--muted); }
.live-run-dot { width: 7px; height: 7px; flex: 0 0 7px; border-radius: 50%; background: var(--brand); box-shadow: 0 0 0 4px color-mix(in srgb, var(--brand) 16%, transparent); animation: pulse 1.6s infinite; }
.live-run-phase { font-weight: 600; color: var(--ink-2); }
.live-run-fail { color: var(--bad); font-size: 10.5px; }
.live-run-model { color: var(--faint); font-size: 10px; margin-left: auto; }

.notice-row { align-items: stretch; }
.system-notice {
  border: 1px dashed color-mix(in srgb, var(--brand) 26%, var(--line));
  border-radius: 13px;
  background:
    radial-gradient(360px 160px at 0% -20%, color-mix(in srgb, var(--brand) 7%, transparent), transparent 70%),
    color-mix(in srgb, var(--surface-2) 52%, transparent);
  padding: 10px 13px 11px;
  color: var(--ink-2);
  font-size: 12.5px;
  line-height: 1.68;
}
.system-notice-head {
  display: flex;
  align-items: center;
  gap: 6px;
  margin-bottom: 5px;
  color: var(--brand);
  font-size: 10px;
  font-weight: 650;
  letter-spacing: 0.04em;
  text-transform: uppercase;
}
.system-notice :deep(.markdown) { font-size: 12.5px; line-height: 1.7; }
.system-notice :deep(.markdown > :first-child) { margin-top: 0; }
.system-notice :deep(.markdown > :last-child) { margin-bottom: 0; }
.run-summary { display: flex; align-items: center; flex-wrap: wrap; gap: 8px; padding: 7px 2px 0; border-top: 1px dashed var(--line); color: var(--muted); font-size: 11px; }
.run-summary b { color: var(--good); font-size: 11.5px; font-weight: 600; }
.run-summary.hasError b { color: var(--bad); }
.run-summary.hasWarn b { color: var(--warn); }
.run-summary > .icon { color: var(--good); }
.run-summary.hasError > .icon { color: var(--bad); }
.run-summary.hasWarn > .icon { color: var(--warn); }
.summary-items { display: flex; flex-wrap: wrap; gap: 12px; color: var(--faint); font-size: 10.5px; }
.summary-items .bad { color: var(--bad); }
.summary-items .warnText { color: var(--warn); }

.tool-only { padding-left: 0; }
.welcome-mark { position: relative; display: flex; justify-content: center; margin-bottom: 18px; }
.welcome-mark::before {
  content: "";
  position: absolute;
  top: 50%;
  left: 50%;
  width: 200px;
  height: 130px;
  transform: translate(-50%, -50%);
  border-radius: 50%;
  background: radial-gradient(closest-side, color-mix(in srgb, var(--brand) 34%, transparent), transparent 72%);
  filter: blur(6px);
  pointer-events: none;
}
.welcome-mark .brand-logo { position: relative; z-index: 1; filter: drop-shadow(0 14px 30px color-mix(in srgb, var(--brand) 34%, transparent)); }
.empty-inner h2 {
  background: linear-gradient(120deg, var(--ink) 30%, color-mix(in srgb, var(--brand) 62%, var(--ink)));
  -webkit-background-clip: text;
  background-clip: text;
  color: transparent;
}
.jump-bottom { position: absolute; left: 50%; bottom: 16px; transform: translateX(-50%); display: inline-flex; align-items: center; gap: 5px; padding: 6px 11px; border-radius: 99px; border: 1px solid var(--line-strong); background: var(--elevated); color: var(--ink-2); font-size: 11.5px; box-shadow: var(--shadow-card); }
.jump-bottom:hover { color: var(--ink); border-color: var(--brand-line); }

.question-rail {
  position: absolute;
  right: 14px;
  top: 50%;
  transform: translateY(-50%);
  z-index: 6;
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 9px;
  padding: 9px 3px;
  border-radius: 999px;
  border: 1px solid var(--line);
  background: color-mix(in srgb, var(--elevated) 88%, transparent);
  box-shadow: 0 6px 20px color-mix(in srgb, #000 8%, transparent);
  backdrop-filter: blur(8px);
}
.question-rail.scrollable { max-height: calc(100% - 40px); overflow-y: auto; scrollbar-width: none; }
.question-rail.scrollable::-webkit-scrollbar { display: none; }
.question-pin {
  position: relative;
  width: 16px;
  height: 16px;
  padding: 0;
  border: none;
  background: transparent;
  display: grid;
  place-items: center;
  cursor: pointer;
}
.question-pin-dot {
  width: 7px;
  height: 7px;
  border-radius: 50%;
  background: var(--line-strong);
  transition: background .16s var(--ease), box-shadow .16s var(--ease), transform .16s var(--ease);
}
.question-pin:hover .question-pin-dot,
.question-pin.active .question-pin-dot {
  background: var(--brand);
  box-shadow: 0 0 0 4px color-mix(in srgb, var(--brand) 18%, transparent);
  transform: scale(1.05);
}
.question-tip {
  position: absolute;
  right: calc(100% + 8px);
  top: 50%;
  width: max-content;
  max-width: min(300px, 40vw);
  padding: 9px 11px;
  border-radius: 10px;
  border: 1px solid var(--line);
  background: var(--elevated);
  box-shadow: var(--shadow-card);
  color: var(--ink-2);
  font-size: 11.5px;
  line-height: 1.55;
  text-align: left;
  opacity: 0;
  visibility: hidden;
  pointer-events: auto;
  transform: translateY(-50%) translateX(6px);
  transition: opacity .15s var(--ease), transform .15s var(--ease), visibility 0s;
}
.question-tip::before {
  content: '';
  position: absolute;
  top: 0;
  bottom: 0;
  left: 100%;
  width: 12px;
}
.question-pin:hover .question-tip,
.question-pin:focus-visible .question-tip,
.question-pin:focus-within .question-tip {
  opacity: 1;
  visibility: visible;
  transform: translateY(-50%) translateX(0);
  transition-delay: 0s;
}
.question-tip-index {
  display: inline-block;
  margin-right: 6px;
  padding: 0 6px;
  height: 16px;
  line-height: 16px;
  border-radius: 5px;
  background: color-mix(in srgb, var(--brand) 12%, transparent);
  color: var(--brand);
  font-family: var(--font-mono);
  font-size: 9.5px;
  font-weight: 700;
}
.question-tip-text {
  display: -webkit-box;
  -webkit-line-clamp: 4;
  -webkit-box-orient: vertical;
  overflow: hidden;
  white-space: pre-wrap;
  word-break: break-word;
}
@container (max-width: 560px) {
  .question-rail { display: none; }
}
@media (max-width: 560px) {
  .question-rail { display: none; }
}
@media (max-width: 720px) {
  .timeline { padding: 18px 16px 8px; }
  .timeline-inner { gap: 22px; }
  .user-text { max-width: 88%; }
  .tool-only { padding-left: 0; }
  .ghost-icon { opacity: .6; }
}
</style>
