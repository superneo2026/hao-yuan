<script setup>
import { computed, nextTick, onBeforeUnmount, onBeforeUpdate, onMounted, onUpdated, reactive, ref, toRaw, watch } from 'vue'
import { currentSession, loadActivity, loadOlderMessages, recallSessionScroll, saveSessionScroll, state } from '../../stores/app'
import { chatImageUrl } from '../../api/client'
import { t } from '../../i18n'
import AiOrb from '../../components/AiOrb.vue'
import BrandLogo from '../../components/BrandLogo.vue'
import ExecutionTrace from '../../components/ExecutionTrace.vue'
import Icon from '../../components/Icon.vue'
import Markdown from '../../components/Markdown.vue'
import SentPromptModal from '../../components/SentPromptModal.vue'

const scroller = ref(null)
const autoScroll = ref(true)
const activityOpen = reactive({})
const liveActivityOpen = ref(false)
const now = ref(Date.now())
const sentPreview = ref(null)
let ticking = null
let scrollScheduled = false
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
  const raw = toRaw(state.activity)
  const meta = (raw.tools || {})[item.call_id]
  if (meta) {
    if (item.ms === undefined && meta.ms !== undefined) item.ms = meta.ms
    if (!item.status && meta.status) item.status = meta.status
  }
  return item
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
      const meta = typeof message.meta === 'object' && message.meta ? message.meta : parseJson(message.meta, {})
      out.push({ kind: 'user', id: message.id, content: message.content, created_at: message.created_at, meta })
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
        content: message.content || '',
        reasoning: message.reasoning || '',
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
      } else {
        const tool = enrichTool({ call_id: message.tool_call_id || message.id, tool: message.tool_name, args: parseJson(message.tool_args, {}), ...parsed })
        if (turn) {
          turn.segments.push({ id: message.id, content: '', reasoning: '', tools: [tool], created_at: message.created_at })
        } else {
          out.push({ kind: 'tool', id: message.id, tools: [tool] })
        }
        callIndex.set(message.tool_call_id || message.id, tool)
      }
    }
  }

  for (const group of out) {
    if (group.kind !== 'turn') continue
    let step = 0
    for (const segment of group.segments) {
      for (const tool of segment.tools) tool.step = ++step
    }
    group.stepCount = step
  }
  return out
})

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

const liveText = computed(() => {
  const text = Object.values(state.live.streams).join('')
  return sameText(text, lastAssistantMessage.value?.content) ? '' : text
})
const liveReasoning = computed(() => {
  const text = Object.values(state.live.reasoning).join('')
  return sameText(text, lastAssistantMessage.value?.reasoning) ? '' : text
})
const liveTools = computed(() => state.live.toolOrder.map((id) => state.live.tools[id]).filter(Boolean))
const isBusy = computed(() => ['running', 'queued', 'waiting_input'].includes(currentSession.value?.status))
const showEmpty = computed(() => !state.messages.length && !liveText.value && !liveTools.value.length && !liveReasoning.value)
const liveDone = computed(() => liveTools.value.filter((tool) => tool.status === 'done').length)
const liveFailed = computed(() => liveTools.value.filter((tool) => tool.status === 'error').length)
const livePhase = computed(() => {
  const status = currentSession.value?.status
  if (status === 'waiting_input') return t('run.waitingApproval')
  if (status === 'queued') return t('run.queued')
  if (liveTools.value.some((tool) => tool.status === 'running')) return t('run.working')
  if (liveReasoning.value && !liveText.value) return t('run.thinking')
  return t('run.working')
})
const liveElapsed = computed(() => {
  const start = state.activity.startedAt
  if (!start) return ''
  const end = state.activity.endedAt || now.value
  const value = end - start
  if (value < 1000) return `${Math.round(value)}ms`
  const seconds = value / 1000
  if (seconds < 60) return `${seconds.toFixed(seconds < 10 ? 1 : 0)}s`
  return `${Math.floor(seconds / 60)}m${Math.round(seconds % 60) ? ` ${Math.round(seconds % 60)}s` : ''}`
})
const allTools = computed(() =>
  groups.value.flatMap((group) => (group.kind === 'turn' ? group.segments.flatMap((segment) => segment.tools) : group.tools || []))
)
const toolTotal = computed(() => allTools.value.length)
const toolFailed = computed(() => allTools.value.filter((tool) => tool.status === 'error').length)
const runHasError = computed(() => currentSession.value?.status === 'error')
const showSummary = computed(() => {
  const status = currentSession.value?.status
  return !isBusy.value && (status === 'done' || status === 'error') && toolTotal.value > 0
})
const runSteps = computed(() => state.activity.steps || groups.value.filter((group) => group.kind === 'turn').reduce((sum, group) => sum + group.segments.length, 0))

function activityVisible(id) {
  return activityOpen[id] === true
}

function toggleActivity(id) {
  activityOpen[id] = !activityOpen[id]
}

function atBottom() {
  const el = scroller.value
  if (!el) return true
  return el.scrollHeight - el.scrollTop - el.clientHeight < 120
}

function captureScroll(id = state.currentId) {
  const el = scroller.value
  if (!el || !id) return
  const atBottom = el.scrollHeight - el.scrollTop - el.clientHeight < 120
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
  saveSessionScroll(id, { atBottom, id: anchorId, offset: anchorOffset, scrollTop: el.scrollTop })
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
}

function onBeforeUnload() {
  captureScroll()
}

function scrollBottom(smooth = false) {
  if (scrollScheduled) return
  scrollScheduled = true
  nextTick(() => {
    scrollScheduled = false
    const el = scroller.value
    if (!el) return
    el.scrollTo({ top: el.scrollHeight, behavior: smooth ? 'smooth' : 'auto' })
  })
}

function timeLabel(value) {
  if (!value) return ''
  const date = new Date(String(value).replace(' ', 'T'))
  if (Number.isNaN(date.getTime())) return ''
  return date.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' })
}

function mentionCount(meta) {
  if (!meta) return 0
  return (
    (meta.agent_mentions?.length || 0) +
    (meta.team_mentions?.length || 0) +
    (meta.doc_mentions?.length || 0) +
    (meta.skill_mentions?.length || 0) +
    (meta.connector_mentions?.length || 0)
  )
}

function openSentPreview(group) {
  sentPreview.value = { content: group.content || '', meta: group.meta || {} }
}

watch(
  [() => state.scrollTick, liveText, liveReasoning, liveTools, () => state.messages.length],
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
  () => state.currentId,
  (id, prevId) => {
    if (prevId && prevId !== id) captureScroll(prevId)
    liveActivityOpen.value = false
    Object.keys(activityOpen).forEach((key) => delete activityOpen[key])
    const saved = recallSessionScroll(id)
    restorePending = saved && !saved.atBottom ? saved : null
    autoScroll.value = saved ? Boolean(saved.atBottom) : true
    nextTick(() => {
      if (state.currentId !== id) return
      if (restorePending && restoreScroll(restorePending)) restorePending = null
      else if (autoScroll.value) scrollBottom(false)
    })
    if (id && state.booted) loadActivity(id).catch(() => {})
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

watch(
  () => state.booted,
  (booted) => {
    if (booted && state.currentId) loadActivity(state.currentId).catch(() => {})
  }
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
    el.scrollTop = prev.top + (el.scrollHeight - prev.height)
  }
})

onMounted(() => {
  window.addEventListener('beforeunload', onBeforeUnload)
  nextTick(() => {
    if (restorePending && restoreScroll(restorePending)) restorePending = null
    else if (autoScroll.value) scrollBottom(false)
  })
})
onBeforeUnmount(() => {
  captureScroll()
  window.removeEventListener('beforeunload', onBeforeUnload)
  if (ticking) clearInterval(ticking)
})
</script>

<template>
  <div class="m-timeline-wrap">
    <div ref="scroller" class="m-timeline" @scroll.passive="onScroll">
      <div v-if="state.switching" class="m-empty">
        <span class="spinner" />
        <p class="muted">{{ t('chat.loadingSession') }}</p>
      </div>

      <div v-else-if="showEmpty" class="m-empty">
        <BrandLogo :size="78" />
        <h2>{{ t('chat.whatBuild') }}</h2>
        <p>{{ t('chat.welcomeDesc') }}</p>
        <span class="m-workspace mono">{{ currentSession?.workspace || t('chat.noWorkspace') }}</span>
      </div>

      <div v-else class="m-timeline-inner">
        <div v-if="state.messageHasMore || state.autoLoadingOlder" class="m-history-load">
          <span v-if="state.autoLoadingOlder || state.loadingOlder" class="m-history-btn" aria-live="polite">
            <span class="spinner m-mini-spinner" />
            <span>{{ t('chat.loadingOlder', {}, '自动加载更早消息中...') }}</span>
          </span>
          <button v-else type="button" class="m-history-btn" @click="loadOlderMessages">
            <span>{{ t('chat.loadEarlier', {}, '加载更早消息') }}</span>
          </button>
        </div>
        <template v-for="group in groups" :key="group.id">
          <div v-if="group.kind === 'user'" class="m-user-row" :data-entry-id="group.id">
            <div v-if="(group.meta.images || []).length" class="m-user-images">
              <a
                v-for="image in group.meta.images"
                :key="image.id"
                class="m-user-image"
                :href="chatImageUrl(image)"
                target="_blank"
                rel="noopener"
              >
                <img :src="chatImageUrl(image)" :alt="image.name || 'image'" loading="lazy" />
              </a>
            </div>
            <div v-if="(group.content || '').trim() || !(group.meta.images || []).length" class="m-user-bubble">{{ group.content }}</div>
            <button v-if="mentionCount(group.meta)" type="button" class="m-sent-btn" @click="openSentPreview(group)">
              <Icon name="layers" :size="11" />
              {{ t('chat.viewSent', {}, '查看发送内容') }}
              <span class="m-sent-count">{{ mentionCount(group.meta) }}</span>
              <Icon name="chevron-right" :size="11" />
            </button>
            <span v-if="timeLabel(group.created_at)" class="m-time">{{ timeLabel(group.created_at) }}</span>
          </div>

          <div v-else-if="group.kind === 'turn'" class="m-ai-card" :data-entry-id="group.id">
            <div class="m-ai-head">
              <AiOrb status="done" :size="22" :rings="false" />
              <span v-if="timeLabel(group.created_at)" class="m-time">{{ timeLabel(group.created_at) }}</span>
              <span v-if="group.stepCount" class="m-step-count">{{ t('run.steps') }} {{ group.stepCount }}</span>
            </div>
            <template v-for="segment in group.segments" :key="segment.id">
              <div v-if="segment.content && segment.content.trim()" class="m-ai-text">
                <Markdown :content="segment.content" />
              </div>
              <div v-if="segment.tools.length" class="m-tool-group">
                <button type="button" class="m-tool-toggle" @click="toggleActivity(segment.id)">
                  <Icon name="layers" :size="13" />
                  <span>{{ t('run.activity') }}</span>
                  <span class="m-tool-count mono">{{ segment.tools.length }}</span>
                  <span class="spacer" />
                  <Icon :name="activityVisible(segment.id) ? 'chevron-down' : 'chevron-right'" :size="13" />
                </button>
                <ExecutionTrace v-if="activityVisible(segment.id)" :tools="segment.tools" compact />
              </div>
            </template>
          </div>

          <div v-else-if="group.kind === 'notice'" class="m-system-notice" :data-entry-id="group.id">
            <div class="m-system-notice-head">
              <Icon name="network" :size="13" />
              <span>{{ t('chat.orchNotice', {}, '编排通知') }}</span>
            </div>
            <Markdown :content="group.content" />
          </div>

          <div v-else class="m-tool-only" :data-entry-id="group.id">
            <ExecutionTrace :tools="group.tools" compact />
          </div>
        </template>

        <div v-if="isBusy && !liveTools.length && !liveText && !liveReasoning" class="m-live-status">
          <span class="m-live-dot" />
          <span class="m-live-phase">{{ livePhase }}</span>
          <span v-if="liveElapsed" class="mono">{{ liveElapsed }}</span>
          <span class="spacer" />
          <span v-if="currentSession?.model" class="mono m-live-model">{{ currentSession.model }}</span>
        </div>

        <div v-if="liveTools.length || liveText || liveReasoning" class="m-ai-card live">
          <div class="m-ai-head">
            <AiOrb :status="currentSession?.status || 'running'" :size="22" :rings="false" />
            <span v-if="isBusy && !liveTools.length" class="spinner m-mini-spinner" />
            <span v-if="isBusy" class="m-live-phase">{{ livePhase }}</span>
            <span v-if="isBusy && liveElapsed" class="m-time mono">{{ liveElapsed }}</span>
            <span v-if="isBusy && liveTools.length" class="m-step-count mono">{{ liveDone }}/{{ liveTools.length }}</span>
            <span class="spacer" />
            <span v-if="currentSession?.model" class="mono m-live-model">{{ currentSession.model }}</span>
          </div>

          <details v-if="liveReasoning" class="m-reasoning">
            <summary>{{ t('run.thinking') }}</summary>
            <p>{{ liveReasoning }}</p>
          </details>

          <div v-if="liveText" class="m-ai-text streaming">
            <Markdown :content="liveText" :streaming="isBusy" />
          </div>

          <div v-if="liveTools.length" class="m-tool-group">
            <button type="button" class="m-tool-toggle" @click="liveActivityOpen = !liveActivityOpen">
              <Icon name="layers" :size="13" />
              <span>{{ t('run.activity') }}</span>
              <span class="m-tool-count mono">{{ liveDone }}/{{ liveTools.length }}</span>
              <span v-if="liveFailed" class="m-tool-fail">{{ t('run.failedCount', { n: liveFailed }) }}</span>
              <span class="spacer" />
              <span v-if="isBusy" class="spinner m-mini-spinner" />
              <Icon :name="liveActivityOpen ? 'chevron-down' : 'chevron-right'" :size="13" />
            </button>
            <ExecutionTrace v-if="liveActivityOpen" :tools="liveTools" compact />
          </div>
        </div>

        <div v-if="showSummary" class="m-run-summary" :class="{ bad: runHasError }">
          <Icon :name="runHasError || toolFailed ? 'alert' : 'check'" :size="14" />
          <b>{{ runHasError ? t('run.summaryError') : toolFailed ? t('run.summaryWarn') : t('run.summaryTitle') }}</b>
          <span class="spacer" />
          <span>{{ t('run.steps') }} {{ runSteps }}</span>
          <span>{{ t('run.ops') }} {{ toolTotal }}</span>
        </div>
        <div class="m-timeline-space" />
      </div>
    </div>

    <button v-if="!autoScroll && !showEmpty" type="button" class="m-jump-bottom" @click="autoScroll = true; scrollBottom(true)">
      <Icon name="chevron-down" :size="14" /> {{ t('chat.latest') }}
    </button>
  </div>

  <SentPromptModal
    v-if="sentPreview"
    :content="sentPreview.content"
    :meta="sentPreview.meta"
    @close="sentPreview = null"
  />
</template>

<style scoped>
.m-timeline-wrap { position: relative; flex: 1; min-height: 0; display: flex; flex-direction: column; }
.m-timeline { flex: 1; min-height: 0; overflow-y: auto; overscroll-behavior: contain; -webkit-overflow-scrolling: touch; padding: 14px 12px 6px; }
.m-timeline-inner { display: flex; flex-direction: column; gap: 18px; }
.m-empty { min-height: 100%; display: flex; flex-direction: column; align-items: center; justify-content: center; text-align: center; padding: 30px 24px; }
.m-empty p { color: var(--muted); font-size: 12.5px; line-height: 1.65; max-width: 280px; margin: 8px 0 0; }
.m-empty > :deep(.ai-orb) { margin-bottom: 18px; }
.m-empty h2 { margin: 0; font-size: 24px; letter-spacing: -.045em; background: linear-gradient(120deg, var(--ink) 26%, color-mix(in srgb, var(--agent, var(--brand)) 72%, var(--ink)) 78%, var(--accent)); -webkit-background-clip: text; background-clip: text; color: transparent; }
.m-workspace { display: inline-block; max-width: 84%; margin-top: 14px; padding: 5px 10px; border-radius: 9px; background: color-mix(in srgb, var(--surface) 72%, transparent); border: 1px solid var(--line); color: var(--faint); font-size: 10px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.m-user-row { display: flex; flex-direction: column; align-items: flex-end; gap: 4px; }
.m-user-images { display: flex; flex-wrap: wrap; justify-content: flex-end; gap: 6px; max-width: 86%; }
.m-user-image { display: block; width: 108px; height: 108px; border-radius: 14px; overflow: hidden; border: 1px solid var(--line); background: var(--surface-2); }
.m-user-image img { width: 100%; height: 100%; object-fit: cover; display: block; }
.m-sent-btn { display: inline-flex; align-items: center; gap: 4px; height: 26px; padding: 0 9px; border-radius: 999px; border: 1px dashed var(--line-strong); background: transparent; color: var(--muted); font-size: 11px; font-weight: 550; }
.m-sent-btn:active { color: var(--brand); border-color: var(--brand-line); background: var(--brand-soft); }
.m-sent-count { display: inline-grid; place-items: center; min-width: 16px; height: 16px; padding: 0 4px; border-radius: 999px; background: var(--brand-soft); color: var(--brand); font-size: 9.5px; font-weight: 700; }
.m-user-bubble { position: relative; max-width: 86%; padding: 10px 13px; border-radius: 18px 18px 6px 18px; background: var(--user-bubble); color: var(--user-bubble-ink); border: 1px solid var(--user-border); box-shadow: 0 12px 30px var(--user-glow), inset 0 1px 0 rgba(255,255,255,.20); font-size: 14px; line-height: 1.7; white-space: pre-wrap; word-break: break-word; }
.m-time { font-size: 9.5px; color: var(--faint); font-variant-numeric: tabular-nums; }
.m-system-notice { border: 1px dashed color-mix(in srgb, var(--brand) 26%, var(--line)); border-radius: 13px; background: color-mix(in srgb, var(--surface-2) 55%, transparent); padding: 10px 12px 11px; color: var(--ink-2); font-size: 12.5px; line-height: 1.68; }
.m-system-notice-head { display: flex; align-items: center; gap: 6px; margin-bottom: 5px; color: var(--brand); font-size: 9.5px; font-weight: 650; letter-spacing: .04em; text-transform: uppercase; }
.m-system-notice :deep(.markdown) { font-size: 12.5px; line-height: 1.68; }
.m-system-notice :deep(.markdown > :first-child) { margin-top: 0; }
.m-system-notice :deep(.markdown > :last-child) { margin-bottom: 0; }
.m-ai-card { position: relative; padding: 13px 14px 13px 16px; border: 1px solid color-mix(in srgb, var(--agent, var(--brand)) 18%, var(--ai-border)); border-radius: 18px; background:
  radial-gradient(420px 200px at 0% -12%, color-mix(in srgb, var(--agent, var(--brand)) 10%, transparent), transparent 72%),
  radial-gradient(300px 180px at 104% 116%, var(--accent-soft), transparent 70%),
  var(--ai-bubble);
  box-shadow: var(--ai-shadow);
}
.m-ai-card::before { content: ""; position: absolute; left: 0; top: 13px; bottom: 13px; width: 3.5px; border-radius: 0 4px 4px 0; background: linear-gradient(var(--agent, var(--brand)), var(--agent-2, var(--brand-2))); box-shadow: 0 0 18px color-mix(in srgb, var(--agent, var(--brand)) 55%, transparent); opacity: .85; }
.m-ai-card::after { content: ""; position: absolute; inset: 0 0 auto 0; height: 1px; border-radius: inherit; background: linear-gradient(90deg, transparent, color-mix(in srgb, var(--agent, var(--brand)) 42%, transparent), color-mix(in srgb, var(--agent-2, var(--brand-2)) 28%, transparent), transparent); opacity: .6; pointer-events: none; }
.m-ai-card.live::before { animation: m-breathe 2.2s ease-in-out infinite; }
@keyframes m-breathe { 0%,100% { opacity: .35 } 50% { opacity: 1 } }
.m-ai-head { display: flex; align-items: center; gap: 7px; min-height: 20px; margin-bottom: 7px; }
.m-step-count { padding: 0 5px; height: 16px; display: inline-flex; align-items: center; border-radius: 5px; background: var(--surface-3); color: var(--faint); font-size: 9px; }
.m-ai-text { color: var(--ink-2); font-size: 14px; line-height: 1.78; }
.m-ai-text :deep(.markdown) { font-size: 14px; line-height: 1.78; }
.m-ai-text :deep(pre) { border-radius: 10px; }
.m-ai-text.streaming :deep(.markdown > :last-child::after) { content: ''; display: inline-block; width: 5px; height: 1em; margin-left: 2px; border-radius: 2px; background: var(--agent, var(--brand)); vertical-align: text-bottom; animation: m-caret 1s steps(1) infinite; }
@keyframes m-caret { 50% { opacity: 0 } }
.m-reasoning { margin: 0 0 9px; border: 1px solid var(--line); border-radius: 9px; background: color-mix(in srgb, var(--surface-2) 65%, transparent); overflow: hidden; }
.m-reasoning summary { padding: 7px 10px; color: var(--muted); font-size: 11.5px; }
.m-reasoning p { margin: 0; padding: 0 10px 9px; max-height: 220px; overflow: auto; color: var(--muted); font-size: 11.5px; line-height: 1.65; white-space: pre-wrap; }
.m-tool-group { margin-top: 9px; }
.m-tool-toggle { display: flex; align-items: center; gap: 6px; width: 100%; padding: 6px 4px; border: 0; background: transparent; color: var(--muted); font-size: 11px; font-weight: 560; text-align: left; border-radius: 8px; }
.m-tool-toggle:active { background: var(--surface-2); }
.m-tool-count { height: 16px; padding: 0 5px; display: inline-flex; align-items: center; border-radius: 5px; background: var(--surface-3); font-size: 9.5px; color: var(--muted); }
.m-tool-fail { color: var(--bad); font-size: 10px; }
.m-mini-spinner { width: 10px; height: 10px; }
.m-history-load { display: flex; justify-content: center; padding: 2px 0 10px; }
.m-history-btn { display: inline-flex; align-items: center; gap: 6px; padding: 6px 12px; border: 1px solid var(--line); border-radius: 99px; background: var(--surface); color: var(--muted); font-size: 12px; }
.m-history-btn:disabled { opacity: .65; }
.m-tool-only { align-self: stretch; }
.m-live-status { display: flex; align-items: center; gap: 8px; padding: 2px 4px; color: var(--muted); font-size: 11.5px; }
.m-live-dot { width: 7px; height: 7px; flex: 0 0 7px; border-radius: 50%; background: var(--agent, var(--brand)); box-shadow: 0 0 0 4px color-mix(in srgb, var(--agent, var(--brand)) 16%, transparent); animation: pulse 1.6s infinite; }
.m-live-phase { font-weight: 650; color: var(--ink-2); }
.m-live-model { font-size: 9.5px; color: var(--faint); }
.m-run-summary { display: flex; align-items: center; flex-wrap: wrap; gap: 8px; padding: 8px 4px 0; border-top: 1px dashed var(--line); color: var(--faint); font-size: 10.5px; }
.m-run-summary b { color: var(--good); font-size: 11px; }
.m-run-summary.bad b { color: var(--bad); }
.m-run-summary svg { color: var(--good); }
.m-run-summary.bad svg { color: var(--bad); }
.m-jump-bottom { position: absolute; left: 50%; bottom: 10px; transform: translateX(-50%); display: inline-flex; align-items: center; gap: 4px; padding: 6px 11px; border-radius: 99px; border: 1px solid var(--line-strong); background: var(--elevated); color: var(--ink-2); font-size: 11px; box-shadow: var(--shadow-card); z-index: 4; }
.m-timeline-space { height: 10px; }
</style>
