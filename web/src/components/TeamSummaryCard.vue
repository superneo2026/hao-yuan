<script setup>
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { api } from '../api/client'
import { stopOrchestration, toast } from '../stores/app'
import { t } from '../i18n'
import Icon from './Icon.vue'
import Markdown from './Markdown.vue'

const props = defineProps({
  team: { type: Object, required: true },
  embedded: { type: Boolean, default: false }
})
const emit = defineEmits(['update'])

const messagesByTask = ref({})
const loading = ref(true)
const stopping = ref(false)
const scroller = ref(null)
const autoScroll = ref(true)
let timer = null

const tasks = computed(() => props.team.tasks || [])
const withSession = computed(() => tasks.value.filter((task) => task.session_id))
const doneCount = computed(() => tasks.value.filter((task) => task.status === 'done').length)
const running = computed(() => ['planning', 'running', 'merging'].includes(props.team.status))
const progress = computed(() => {
  const total = tasks.value.length
  if (!total) return 0
  const base = (doneCount.value / total) * 100
  return running.value ? Math.max(base, 10) : base
})
const busy = computed(
  () =>
    running.value ||
    tasks.value.some((task) => ['pending', 'ready', 'running'].includes(task.status))
)
const taskIndex = computed(() => {
  const map = new Map()
  tasks.value.forEach((task, index) => {
    map.set(task.id, Number.isFinite(Number(task.seq)) ? Number(task.seq) : index)
  })
  return map
})

const statusTone = {
  done: 'good',
  running: 'brand',
  planning: 'brand',
  merging: 'warn',
  error: 'bad'
}

function statusLabel(status) {
  return t(`orch.status.${status}`, {}, t(`status.${status}`, {}, status))
}

function taskStatusLabel(status) {
  return t(`orch.task.${status}`, {}, status)
}

function taskTone(status) {
  if (status === 'done') return 'good'
  if (status === 'error') return 'bad'
  if (status === 'running' || status === 'ready') return 'brand'
  return ''
}

function seqLabel(task, index) {
  return Number.isFinite(Number(task.seq)) ? Number(task.seq) + 1 : Number(index) + 1
}

function parseTime(value) {
  if (!value) return 0
  const time = Date.parse(String(value).replace(' ', 'T'))
  return Number.isNaN(time) ? 0 : time
}

function timeLabel(value) {
  if (!value) return ''
  const date = new Date(value)
  if (Number.isNaN(date.getTime())) return ''
  return date.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' })
}

function toolSummary(message) {
  const content = message.content || ''
  try {
    const parsed = JSON.parse(content)
    if (parsed && typeof parsed === 'object') {
      if (parsed.error) return String(parsed.error).slice(0, 180)
      if (parsed.result !== undefined) {
        const text = typeof parsed.result === 'string' ? parsed.result : JSON.stringify(parsed.result)
        return text.slice(0, 180)
      }
    }
  } catch {
    /* plain text */
  }
  return content.slice(0, 180)
}

const feed = computed(() => {
  const items = []
  let order = 0
  for (const task of withSession.value) {
    const rows = messagesByTask.value[task.id] || []
    const tone = (taskIndex.value.get(task.id) ?? 0) % 4
    for (const message of rows) {
      order += 1
      const role = message.role
      const content = String(message.content || '')
      if (role === 'user') {
        if (content.includes('[Orchestration') || !content.trim()) continue
        items.push({ key: `${task.id}-${message.id || order}`, kind: 'instruction', task, content, time: parseTime(message.created_at), order, tone })
      } else if (role === 'assistant') {
        if (!content.trim()) continue
        items.push({ key: `${task.id}-${message.id || order}`, kind: 'assistant', task, content, time: parseTime(message.created_at), order, tone })
      } else if (role === 'tool') {
        items.push({
          key: `${task.id}-${message.id || order}`,
          kind: 'tool',
          task,
          toolName: message.tool_name || 'tool',
          summary: toolSummary(message),
          time: parseTime(message.created_at),
          order,
          tone
        })
      }
    }
  }
  items.sort((a, b) => a.time - b.time || a.order - b.order)
  for (let index = 0; index < items.length; index += 1) {
    const previous = items[index - 1]
    items[index].showMeta = !previous || previous.task.id !== items[index].task.id || items[index].time - previous.time > 60000
  }
  return items
})

const taskSignature = computed(() =>
  tasks.value.map((task) => `${task.id}:${task.status}:${task.session_id || ''}`).join('|')
)

async function load(silent = false) {
  const targets = withSession.value
  if (!targets.length) {
    loading.value = false
    return
  }
  if (!silent) loading.value = true
  const entries = await Promise.all(
    targets.map(async (task) => {
      try {
        const rows = await api.messages(task.session_id, { limit: 200 })
        return [task.id, Array.isArray(rows) ? rows : []]
      } catch {
        return [task.id, messagesByTask.value[task.id] || []]
      }
    })
  )
  messagesByTask.value = Object.fromEntries(entries)
  loading.value = false
  if (props.embedded) emit('update')
  else if (autoScroll.value) scrollBottom(false)
}

function atBottom() {
  const el = scroller.value
  if (!el) return true
  return el.scrollHeight - el.scrollTop - el.clientHeight < 120
}

function onScroll() {
  autoScroll.value = atBottom()
}

function scrollBottom(smooth = false) {
  nextTick(() => {
    const el = scroller.value
    if (!el) return
    el.scrollTo({ top: el.scrollHeight, behavior: smooth ? 'smooth' : 'auto' })
  })
}

function focusTask(task) {
  const el = scroller.value
  if (!el) return
  const node = Array.from(el.querySelectorAll('[data-task-id]')).find((item) => item.dataset.taskId === task.id)
  if (node) {
    autoScroll.value = false
    node.scrollIntoView({ block: 'start', behavior: 'smooth' })
  }
}

async function stopTeam() {
  if (stopping.value) return
  if (!window.confirm(t('orch.stopConfirm', {}, '停止正在执行的多 Agent 团队？'))) return
  stopping.value = true
  try {
    await stopOrchestration(props.team.id)
    toast(t('orch.stopped', {}, '多 Agent 任务已停止'), 'good', 2600)
  } catch (error) {
    toast(error.message, 'bad', 7000)
  } finally {
    stopping.value = false
  }
}

function stop() {
  if (timer) {
    clearInterval(timer)
    timer = null
  }
}

function start() {
  stop()
  load()
  if (busy.value) timer = window.setInterval(() => load(true), 2000)
}

watch(taskSignature, start)
watch(
  () => feed.value.length,
  () => {
    if (autoScroll.value) scrollBottom(false)
  }
)

onMounted(start)
onBeforeUnmount(stop)
</script>

<template>
  <section class="team-summary team-chat" :class="{ embedded }">
    <header class="team-head">
      <span class="team-icon"><Icon name="network" :size="16" /></span>
      <div class="team-copy">
        <div class="team-title-row">
          <b>{{ t('orch.teamCardTitle', {}, '专家团') }}</b>
          <span class="badge" :class="statusTone[team.status] || ''">{{ statusLabel(team.status) }}</span>
          <span v-if="tasks.length" class="badge">{{ doneCount }}/{{ tasks.length }}</span>
          <span class="badge warn">{{ t('chat.teamCost', {}, '多 Agent · 由模型决定是否并行') }}</span>
        </div>
        <span class="team-goal" :title="team.goal">{{ team.goal }}</span>
      </div>
      <button v-if="running" type="button" class="btn sm danger team-stop" :disabled="stopping" @click="stopTeam">
        <span v-if="stopping" class="spinner" style="width: 10px; height: 10px" />
        <Icon v-else name="square" :size="10" />
        {{ t('orch.stopTeam', {}, '停止') }}
      </button>
      <span v-if="running" class="team-live"><span class="spinner" style="width: 12px; height: 12px" /></span>
      <span v-else-if="team.status === 'done'" class="team-live done"><Icon name="check" :size="14" /></span>
    </header>

    <div v-if="tasks.length" class="team-progress" :class="{ live: running }" :title="`${doneCount}/${tasks.length}`">
      <span :style="{ width: `${progress}%` }" />
    </div>

    <div v-if="tasks.length" class="team-roster">
      <button
        v-for="(task, index) in tasks"
        :key="task.id"
        type="button"
        class="roster-chip"
        :class="[taskTone(task.status), { pending: !!task.pending }]"
        @click="focusTask(task)"
      >
        <span class="roster-avatar">{{ seqLabel(task, index) }}</span>
        <span class="roster-copy">
          <b :title="task.title">{{ task.title }}</b>
          <span>{{ task.role }}</span>
        </span>
        <span v-if="task.pending" class="badge warn">{{ t('approval.pending', {}, '待审批') }}</span>
        <span v-else-if="task.status === 'running'" class="spinner" style="width: 10px; height: 10px" />
        <span v-else class="badge" :class="taskTone(task.status)">{{ taskStatusLabel(task.status) }}</span>
      </button>
    </div>

    <div ref="scroller" class="team-feed" @scroll="onScroll">
      <div v-if="loading && !feed.length" class="team-empty">
        <span class="spinner" style="width: 13px; height: 13px" />
        {{ t('orch.workerLoading', {}, '正在加载员工会话…') }}
      </div>
      <div v-else-if="!feed.length" class="team-empty">
        <Icon name="clock" :size="13" />
        {{ t('orch.workerWaiting', {}, '等待员工开始…') }}
      </div>

      <div
        v-for="item in feed"
        :key="item.key"
        class="chat-item"
        :class="[`tone-${item.tone}`, item.kind, { compact: !item.showMeta }]"
        :data-task-id="item.task.id"
      >
        <span class="chat-avatar">{{ seqLabel(item.task, taskIndex.get(item.task.id) ?? 0) }}</span>
        <div class="chat-main">
          <div v-if="item.showMeta" class="chat-meta">
            <b>{{ item.task.title }}</b>
            <span class="chat-role">{{ item.task.role }}</span>
            <span v-if="item.time" class="chat-time">{{ timeLabel(item.time) }}</span>
          </div>
          <div class="chat-bubble" :class="item.kind">
            <Markdown v-if="item.kind === 'assistant'" :content="item.content" />
            <span v-else-if="item.kind === 'tool'" class="chat-tool mono">
              <Icon name="terminal" :size="11" />
              <span>{{ item.toolName }} · {{ item.summary }}</span>
            </span>
            <span v-else class="chat-instruction">{{ item.content }}</span>
          </div>
        </div>
      </div>
      <div v-if="busy" class="team-typing">
        <span class="team-typing-dots"><i /><i /><i /></span>
        <span>{{ t('orch.agentsWorking', {}, '员工正在输出…') }}</span>
      </div>
      <div class="team-feed-space" />
    </div>

    <button v-if="!autoScroll && feed.length" type="button" class="team-jump" @click="autoScroll = true; scrollBottom(true)">
      <Icon name="chevron-down" :size="13" /> {{ t('chat.latest') }}
    </button>
  </section>
</template>

<style scoped>
.team-summary {
  position: relative;
  min-height: 0;
  display: flex;
  flex-direction: column;
  padding: 13px 15px;
  border: 1px solid color-mix(in srgb, var(--brand) 22%, var(--line));
  border-radius: 16px;
  background:
    radial-gradient(620px 280px at 4% -10%, color-mix(in srgb, var(--brand) 9%, transparent), transparent 68%),
    linear-gradient(155deg, color-mix(in srgb, var(--brand) 4%, var(--surface)), var(--surface));
  box-shadow: 0 14px 40px color-mix(in srgb, #000 6%, transparent);
  overflow: hidden;
}
.team-head {
  flex: 0 0 auto;
  display: flex;
  align-items: flex-start;
  gap: 10px;
}
.team-icon {
  width: 32px;
  height: 32px;
  flex: 0 0 32px;
  display: grid;
  place-items: center;
  border-radius: 9px;
  background: var(--brand-soft);
  color: var(--brand);
  border: 1px solid var(--brand-line);
}
.team-copy {
  flex: 1;
  min-width: 0;
  display: flex;
  flex-direction: column;
  gap: 3px;
}
.team-title-row {
  display: flex;
  align-items: center;
  gap: 7px;
  flex-wrap: wrap;
}
.team-title-row b {
  font-size: 13px;
}
.team-goal {
  color: var(--ink-2);
  font-size: 12px;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.team-stop { flex: 0 0 auto; height: 26px; gap: 4px; }
.team-live {
  width: 24px;
  height: 24px;
  display: grid;
  place-items: center;
  color: var(--brand);
}
.team-live.done {
  color: var(--good);
}
.team-progress {
  flex: 0 0 auto;
  height: 4px;
  margin-top: 9px;
  border-radius: 999px;
  background: var(--surface-3);
  overflow: hidden;
}
.team-progress span {
  display: block;
  height: 100%;
  border-radius: inherit;
  background: linear-gradient(90deg, var(--brand), var(--brand-2));
  transition: width 0.45s var(--ease);
}
.team-progress.live span {
  background: linear-gradient(90deg, var(--brand), var(--brand-2), var(--brand));
  background-size: 200% 100%;
  animation: teamProgress 1.8s linear infinite;
  box-shadow: 0 0 10px color-mix(in srgb, var(--brand) 45%, transparent);
}
@keyframes teamProgress {
  0% { background-position: 0% 50%; }
  100% { background-position: 200% 50%; }
}
.team-roster {
  flex: 0 0 auto;
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
  margin-top: 10px;
  padding-bottom: 9px;
}
.roster-chip {
  flex: 1 1 150px;
  min-width: 0;
  display: inline-flex;
  align-items: center;
  gap: 7px;
  padding: 6px 9px;
  border: 1px solid var(--line);
  border-radius: 10px;
  background: color-mix(in srgb, var(--surface-2) 70%, transparent);
  color: var(--ink-2);
  text-align: left;
  cursor: pointer;
  transition: border-color 0.16s var(--ease), background 0.16s var(--ease);
}
.roster-chip:hover {
  border-color: var(--brand-line);
  background: var(--surface);
}
.roster-chip.brand {
  border-color: var(--brand-line);
}
.roster-chip.good {
  border-color: color-mix(in srgb, var(--good) 32%, var(--line));
}
.roster-chip.bad {
  border-color: color-mix(in srgb, var(--bad) 34%, var(--line));
}
.roster-chip.pending {
  border-color: color-mix(in srgb, var(--warn) 42%, var(--line));
  background: var(--warn-soft);
}
.roster-avatar {
  width: 22px;
  height: 22px;
  flex: 0 0 22px;
  display: grid;
  place-items: center;
  border-radius: 7px;
  background: var(--surface-3);
  color: var(--muted);
  font-family: var(--font-mono);
  font-size: 10px;
  font-weight: 700;
}
.roster-chip.brand .roster-avatar {
  background: var(--brand-soft);
  color: var(--brand);
}
.roster-chip.good .roster-avatar {
  background: color-mix(in srgb, var(--good) 14%, transparent);
  color: var(--good);
}
.roster-chip.bad .roster-avatar {
  background: var(--bad-soft);
  color: var(--bad);
}
.roster-copy {
  flex: 1;
  min-width: 0;
  display: flex;
  flex-direction: column;
  gap: 1px;
}
.roster-copy b {
  font-size: 11px;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.roster-copy span {
  font-size: 9px;
  color: var(--faint);
  text-transform: uppercase;
  letter-spacing: 0.04em;
}
.team-feed {
  flex: 1;
  min-height: 0;
  display: flex;
  flex-direction: column;
  gap: 10px;
  overflow-y: auto;
  padding: 4px 2px 2px;
  scrollbar-width: thin;
}
.team-feed::-webkit-scrollbar {
  width: 6px;
}
.team-feed::-webkit-scrollbar-thumb {
  background: var(--line-strong);
  border-radius: 999px;
}
.team-empty {
  flex: 1;
  display: flex;
  align-items: center;
  justify-content: center;
  gap: 7px;
  padding: 18px 12px;
  color: var(--muted);
  font-size: 11.5px;
}
.chat-item {
  display: flex;
  align-items: flex-start;
  gap: 8px;
}
.chat-avatar {
  width: 26px;
  height: 26px;
  flex: 0 0 26px;
  display: grid;
  place-items: center;
  border-radius: 8px;
  border: 1px solid var(--line);
  background: var(--surface-2);
  color: var(--muted);
  font-family: var(--font-mono);
  font-size: 10.5px;
  font-weight: 700;
}
.chat-item.compact .chat-avatar {
  opacity: 0.25;
}
.chat-main {
  flex: 1;
  min-width: 0;
}
.chat-meta {
  display: flex;
  align-items: center;
  gap: 6px;
  margin: 1px 0 4px;
}
.chat-meta b {
  font-size: 11.5px;
  color: var(--ink);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.chat-role {
  flex: 0 0 auto;
  color: var(--faint);
  font-size: 9px;
  text-transform: uppercase;
  letter-spacing: 0.05em;
}
.chat-time {
  margin-left: auto;
  flex: 0 0 auto;
  color: var(--faint);
  font-size: 9.5px;
  font-variant-numeric: tabular-nums;
}
.chat-bubble {
  padding: 9px 11px;
  border: 1px solid var(--line);
  border-radius: 12px 12px 12px 4px;
  background: var(--surface);
  color: var(--ink-2);
  font-size: 12.5px;
  line-height: 1.68;
  word-break: break-word;
}
.chat-item.assistant .chat-bubble {
  background:
    radial-gradient(320px 160px at 0% -20%, color-mix(in srgb, var(--brand) 7%, transparent), transparent 70%),
    var(--ai-bubble);
  border-color: color-mix(in srgb, var(--brand) 18%, var(--line));
}
.chat-item.instruction .chat-bubble {
  background: color-mix(in srgb, var(--brand-soft) 70%, var(--surface));
  border-color: var(--brand-line);
  color: var(--ink-2);
}
.chat-item.tool .chat-bubble {
  padding: 7px 10px;
  background: color-mix(in srgb, var(--surface-2) 72%, transparent);
  border-color: color-mix(in srgb, var(--line) 70%, transparent);
  color: var(--muted);
}
.chat-tool {
  display: inline-flex;
  align-items: flex-start;
  gap: 5px;
  font-size: 10.5px;
  line-height: 1.55;
}
.chat-tool svg {
  flex: 0 0 auto;
  margin-top: 2px;
  color: var(--faint);
}
.chat-instruction {
  white-space: pre-wrap;
}
.chat-item.tone-0 .chat-avatar {
  background: var(--brand-soft);
  color: var(--brand);
  border-color: var(--brand-line);
}
.chat-item.tone-1 .chat-avatar {
  background: color-mix(in srgb, var(--good) 14%, transparent);
  color: var(--good);
  border-color: color-mix(in srgb, var(--good) 30%, var(--line));
}
.chat-item.tone-2 .chat-avatar {
  background: color-mix(in srgb, var(--warn) 16%, transparent);
  color: var(--warn);
  border-color: color-mix(in srgb, var(--warn) 30%, var(--line));
}
.chat-item.tone-3 .chat-avatar {
  background: color-mix(in srgb, var(--brand-2) 14%, transparent);
  color: var(--brand-2);
  border-color: color-mix(in srgb, var(--brand-2) 30%, var(--line));
}
.team-typing {
  display: flex;
  align-items: center;
  gap: 7px;
  padding: 2px 4px;
  color: var(--muted);
  font-size: 10.5px;
}
.team-typing-dots {
  display: inline-flex;
  align-items: center;
  gap: 3px;
}
.team-typing-dots i {
  width: 4px;
  height: 4px;
  border-radius: 50%;
  background: var(--brand);
  opacity: .35;
  animation: teamTyping 1.2s ease-in-out infinite;
}
.team-typing-dots i:nth-child(2) { animation-delay: .15s; }
.team-typing-dots i:nth-child(3) { animation-delay: .3s; }
@keyframes teamTyping {
  0%, 100% { opacity: .25; transform: translateY(0); }
  50% { opacity: 1; transform: translateY(-1.5px); }
}
.team-feed-space {
  height: 4px;
}
.team-jump {
  position: absolute;
  left: 50%;
  bottom: 12px;
  transform: translateX(-50%);
  display: inline-flex;
  align-items: center;
  gap: 4px;
  padding: 5px 10px;
  border-radius: 999px;
  border: 1px solid var(--line-strong);
  background: var(--elevated);
  color: var(--ink-2);
  font-size: 10.5px;
  box-shadow: var(--shadow-card);
}
.team-jump:hover {
  color: var(--ink);
  border-color: var(--brand-line);
}
.team-summary.embedded {
  border: 0;
  border-radius: 0;
  background: transparent;
  box-shadow: none;
  padding: 0;
  overflow: visible;
}
.team-summary.embedded .team-head {
  padding: 0 2px;
}
.team-summary.embedded .team-progress {
  margin-top: 9px;
}
.team-summary.embedded .team-roster {
  padding-bottom: 7px;
}
.team-summary.embedded .team-feed {
  flex: none;
  min-height: 0;
  overflow: visible;
  padding: 0;
}
.team-summary.embedded .team-feed::-webkit-scrollbar {
  display: none;
}
.team-summary.embedded .team-jump {
  display: none;
}
@media (max-width: 640px) {
  .team-summary {
    padding: 11px 12px;
  }
  .roster-chip {
    max-width: 200px;
  }
  .chat-bubble {
    font-size: 12px;
  }
}
</style>
