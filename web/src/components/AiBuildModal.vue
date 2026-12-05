<script setup>
import { computed, onBeforeUnmount, onMounted, ref } from 'vue'
import { useRouter } from 'vue-router'
import { api } from '../api/client'
import { createSessionStream } from '../api/sse'
import { t } from '../i18n'
import { toast } from '../stores/app'
import Icon from './Icon.vue'
import Markdown from './Markdown.vue'

const props = defineProps({
  mode: { type: String, default: 'skill' }
})
const emit = defineEmits(['close', 'done'])

const router = useRouter()
const isPlugin = computed(() => props.mode === 'plugin')
const isConnector = computed(() => props.mode === 'connector')
const isPackage = computed(() => isPlugin.value || isConnector.value)
const buildTitle = computed(() =>
  isConnector.value ? t('builder.aiConnector', {}, 'AI 开发连接器') : isPlugin.value ? t('builder.aiPlugin') : t('builder.aiSkill')
)
const buildTip = computed(() =>
  isConnector.value ? t('builder.tipConnector', {}, 'AI 生成连接器包，默认关闭，需人工复核') : isPlugin.value ? t('builder.tipPlugin') : t('builder.tipSkill')
)
const step = ref('form')
const info = ref(null)
const requirement = ref('')
const name = ref('')
const title = ref('')
const source = ref('gitignored')
const busy = ref(false)
const error = ref('')

const sessionId = ref('')
const status = ref('starting')
const phase = ref('')
const text = ref('')
const reasoning = ref('')
const tools = ref([])
const selected = ref('')
const finalized = ref(null)
const startedAt = ref(0)
const now = ref(Date.now())
let stream = null
let timer = null

const elapsed = computed(() => {
  if (!startedAt.value) return ''
  const total = Math.max(0, Math.floor((now.value - startedAt.value) / 1000))
  const m = Math.floor(total / 60)
  const s = total % 60
  return m ? `${m}m ${s}s` : `${s}s`
})
const running = computed(() => ['starting', 'queued', 'running', 'waiting_input'].includes(status.value))
const doneOk = computed(() => status.value === 'done')
const failed = computed(() => ['error', 'cancelled'].includes(status.value))
const phaseLabel = computed(() => {
  if (status.value === 'done') return t('builder.phaseDone')
  if (status.value === 'error' || status.value === 'cancelled') return t('builder.phaseFailed')
  if (phase.value) return phase.value
  if (status.value === 'starting') return t('builder.starting')
  return t('builder.phaseWorking')
})
const sourceList = computed(() => info.value?.plugin_sources || [])
const fenceItems = computed(() => [
  t('builder.safetyWorkspace'),
  t('builder.safetyTools'),
  ...(isPackage.value ? [t('builder.safetyPlugin')] : []),
  t('builder.safetyRollback')
])

onMounted(async () => {
  try {
    info.value = await api.builderInfo()
  } catch (err) {
    error.value = err.message
  }
  timer = setInterval(() => { now.value = Date.now() }, 1000)
})

onBeforeUnmount(() => {
  if (timer) clearInterval(timer)
  stream?.close()
})

function toolMeta(args = {}) {
  return args.path || args.file || args.command || args.pattern || args.query || args.name || args.description || ''
}

function upsertTool(payload, next) {
  const index = tools.value.findIndex((item) => item.call_id === payload.call_id)
  if (index >= 0) tools.value[index] = { ...tools.value[index], ...next }
  else tools.value.push({ call_id: payload.call_id, tool: payload.tool || 'tool', ...next })
}

function handleEvent(event) {
  const payload = event.payload || {}
  if (event.event === 'delta') {
    text.value += payload.text || ''
  } else if (event.event === 'reasoning') {
    reasoning.value += payload.text || ''
  } else if (event.event === 'tool.start') {
    phase.value = t('builder.phaseWriting')
    upsertTool(payload, { status: 'running', args: payload.args || {}, detail: toolMeta(payload.args || {}) })
  } else if (event.event === 'tool.end') {
    upsertTool(payload, { status: payload.ok === false ? 'error' : 'done', ms: payload.ms, error: payload.error })
  } else if (event.event === 'builder.finalized') {
    finalized.value = payload
    if (payload.ok === false) {
      error.value = (payload.messages || []).join('；')
    } else {
      emit('done', { type: props.mode, target: selected.value })
    }
  } else if (event.event === 'session.status' || event.event === 'done') {
    if (payload.status) status.value = payload.status
  } else if (event.event === 'error') {
    error.value = payload.message || payload.text || error.value
  }
}

function stopStream() {
  stream?.close()
  stream = null
  if (timer) clearInterval(timer)
  timer = null
  busy.value = false
}

async function start() {
  if (busy.value) return
  const content = requirement.value.trim()
  if (content.length < 6) {
    error.value = t('builder.requirementShort', {}, '请至少写 6 个字的构建需求')
    return
  }
  error.value = ''
  busy.value = true
  try {
    const payload = isConnector.value
      ? await api.buildConnector({ requirement: content, name: name.value.trim(), title: title.value.trim() })
      : isPlugin.value
        ? await api.buildPlugin({ requirement: content, name: name.value.trim(), title: title.value.trim(), source: source.value })
        : await api.buildSkill({ requirement: content, name: name.value.trim(), title: title.value.trim() })
    sessionId.value = payload.session_id
    selected.value = payload.name
    step.value = 'progress'
    status.value = 'running'
    startedAt.value = Date.now()
    now.value = Date.now()
    busy.value = false
    toast(t('builder.started'), 'good', 3000)
    stream = createSessionStream({
      sessionId: payload.session_id,
      onEvent: handleEvent,
      onStatus: (value) => {
        if (value === 'connecting') phase.value = t('builder.phasePlanning')
      },
      onEnd: async () => {
        if (running.value) {
          try {
            const data = await api.session(payload.session_id)
            status.value = data?.session?.status || 'done'
          } catch {
            status.value = 'done'
          }
        }
        stopStream()
      }
    })
  } catch (err) {
    busy.value = false
    error.value = err.message
  }
}

function openSession() {
  if (!sessionId.value) return
  emit('close')
  router.push(`/s/${encodeURIComponent(sessionId.value)}`)
}

function finish() {
  if (doneOk.value) emit('done', { type: props.mode, target: selected.value })
  emit('close')
}

</script>

<template>
  <Teleport to="body">
    <div class="overlay build-overlay" @click.self="!running && emit('close')">
    <div class="modal build-modal">
      <div class="modal-head">
        <span class="build-head-icon"><Icon :name="isPackage ? 'puzzle' : 'sparkles'" :size="18" /></span>
        <div style="flex: 1; min-width: 0">
          <h3>{{ buildTitle }}</h3>
          <span class="tiny faint">{{ buildTip }}</span>
        </div>
        <button class="icon-btn" :title="t('builder.close')" @click="emit('close')"><Icon name="close" :size="15" /></button>
      </div>

      <div v-if="step === 'form'" class="modal-body build-body">
        <div class="fence">
          <div class="fence-head">
            <span class="fence-icon"><Icon name="shield" :size="15" /></span>
            <b>{{ t('builder.safetyTitle') }}</b>
            <span class="fence-dot" />
            <span v-if="!info" class="tiny faint">{{ t('builder.loadingInfo') }}</span>
            <span v-else class="tiny fence-active"><Icon name="check" :size="11" /> {{ t('builder.fenceActive', {}, '已启用') }}</span>
          </div>
          <div class="fence-items">
            <span v-for="item in fenceItems" :key="item"><Icon name="check" :size="12" /> {{ item }}</span>
          </div>
          <div v-if="info" class="fence-path mono">
            <span v-if="!isPackage"><Icon name="folder" :size="12" /> {{ info.skills_dir }}</span>
            <span v-else-if="isConnector"><Icon name="key" :size="12" /> {{ t('builder.localConnectorDir', {}, '本地连接器目录') }}</span>
            <span v-else><Icon name="puzzle" :size="12" /> {{ sourceList.find((item) => item.id === source)?.path }}</span>
          </div>
        </div>

        <div v-if="isPlugin" class="source-block">
          <div class="row" style="gap: 8px">
            <span class="label" style="margin: 0">{{ t('builder.source') }}</span>
            <span class="tiny faint">{{ t('builder.reviewHint', {}, 'AI 生成的插件需人工复核') }}</span>
          </div>
          <div class="source-grid">
            <button
              v-for="option in sourceList"
              :key="option.id"
              type="button"
              class="source-card"
              :class="{ active: source === option.id }"
              @click="source = option.id"
            >
              <span class="source-ico"><Icon :name="option.id === 'tracked' ? 'git' : 'eye-off'" :size="15" /></span>
              <span class="source-copy">
                <b>{{ option.id === 'tracked' ? t('builder.sourceTracked') : t('builder.sourceGitignored') }}</b>
                <span class="mono tiny">{{ option.path }}</span>
                <span>{{ option.id === 'tracked' ? t('builder.sourceTrackedDesc') : t('builder.sourceGitignoredDesc') }}</span>
              </span>
              <span v-if="source === option.id" class="source-check"><Icon name="check" :size="12" /></span>
            </button>
          </div>
        </div>

        <div class="form-grid">
          <div>
            <label class="label">{{ isPlugin ? t('builder.name') : t('builder.name') }}</label>
            <input v-model="name" class="field mono" :placeholder="isConnector ? 'my-connector' : isPlugin ? 'my-plugin' : 'my-skill'" />
            <span class="tiny faint">{{ t('builder.nameHint') }}</span>
          </div>
          <div>
            <label class="label">{{ t('builder.title') }}</label>
            <input v-model="title" class="field" :placeholder="t('builder.titlePlaceholder')" />
          </div>
        </div>

        <div style="margin-top: 14px">
          <label class="label">{{ t('builder.requirement') }}</label>
          <textarea
            v-model="requirement"
            class="textarea build-requirement"
            rows="8"
            :placeholder="isPackage ? t('builder.requirementPluginPlaceholder') : t('builder.requirementSkillPlaceholder')"
          />
        </div>
        <div v-if="error" class="build-error"><Icon name="alert" :size="13" /> {{ error }}</div>
      </div>

      <div v-else class="modal-body build-body">
        <div class="progress-head">
          <span class="progress-orb" :class="{ live: running, ok: doneOk, bad: failed }">
            <span v-if="running" class="spinner" style="width: 14px; height: 14px" />
            <Icon v-else-if="doneOk" name="check" :size="15" />
            <Icon v-else name="alert" :size="15" />
          </span>
          <div class="progress-copy">
            <b>{{ phaseLabel }}</b>
            <span class="mono tiny">{{ selected }}<template v-if="elapsed"> · {{ elapsed }}</template></span>
          </div>
          <span class="badge" :class="doneOk ? 'good' : failed ? 'bad' : 'brand'">
            {{ doneOk ? t('builder.phaseDone') : failed ? t('builder.phaseFailed') : t('builder.progress') }}
          </span>
        </div>

        <div v-if="finalized" class="final-banner" :class="{ bad: finalized.ok === false }">
          <Icon :name="finalized.ok === false ? 'alert' : 'shield'" :size="14" />
          <div>
            <b>{{ finalized.ok === false ? t('builder.phaseFailed') : t('builder.phaseDone') }}</b>
            <span>{{ (finalized.messages || []).join(' · ') }}</span>
          </div>
        </div>

        <div class="output-pane">
          <div v-if="text" class="markdown build-markdown"><Markdown :content="text" /></div>
          <div v-else-if="reasoning" class="build-reasoning">{{ reasoning }}</div>
          <div v-else class="build-placeholder">
            <span class="spinner" style="width: 14px; height: 14px" />
            {{ running ? t('builder.phasePlanning') : t('builder.phaseWorking') }}
          </div>
        </div>

        <div v-if="tools.length" class="tool-trace">
          <div v-for="item in tools.slice(-12)" :key="item.call_id" class="trace-row" :class="item.status">
            <span class="trace-state">
              <span v-if="item.status === 'running'" class="spinner" style="width: 10px; height: 10px" />
              <Icon v-else-if="item.status === 'error'" name="alert" :size="11" />
              <Icon v-else name="check" :size="11" />
            </span>
            <span class="trace-tool mono">{{ item.tool }}</span>
            <span class="trace-detail mono truncate">{{ item.detail }}</span>
            <span v-if="item.ms" class="trace-ms mono">{{ item.ms }}ms</span>
          </div>
        </div>

        <div v-if="error && !finalized" class="build-error"><Icon name="alert" :size="13" /> {{ error }}</div>
      </div>

      <div class="modal-foot">
        <template v-if="step === 'form'">
          <button class="btn" :disabled="busy" @click="emit('close')">{{ t('common.cancel') }}</button>
          <button class="btn primary" :disabled="busy" @click="start">
            <span v-if="busy" class="spinner" style="width: 13px; height: 13px" />
            <Icon v-else name="sparkles" :size="14" />
            {{ busy ? t('builder.starting') : isPackage ? t('builder.startPlugin') : t('builder.startSkill') }}
          </button>
        </template>
        <template v-else>
          <button class="btn" :disabled="!sessionId" @click="openSession">
            <Icon name="terminal" :size="14" /> {{ t('builder.openSession') }}
          </button>
          <span class="spacer" />
          <button class="btn" :disabled="running" @click="finish">{{ doneOk ? t('builder.finish') : t('builder.runBackground') }}</button>
        </template>
      </div>
    </div>
  </div>
  </Teleport>
</template>

<style scoped>
.build-overlay { z-index: 95; }
.build-modal { width: min(820px, calc(100vw - 28px)); max-height: calc(100vh - 56px); }
.build-head-icon { width: 38px; height: 38px; flex: 0 0 38px; border-radius: 11px; display: grid; place-items: center; background: var(--brand-gradient-vivid); color: #fff; box-shadow: 0 10px 24px color-mix(in srgb, var(--brand) 30%, transparent), inset 0 1px 0 rgba(255,255,255,.25); }
.build-body { display: flex; flex-direction: column; gap: 14px; }
.fence { border: 1px solid color-mix(in srgb, var(--good) 24%, var(--line)); border-radius: 14px; padding: 12px 14px; background: linear-gradient(120deg, var(--good-soft), var(--surface) 66%); }
.fence-head { display: flex; align-items: center; gap: 8px; margin-bottom: 8px; }
.fence-head b { font-size: 12.5px; }
.fence-icon { width: 26px; height: 26px; border-radius: 8px; display: grid; place-items: center; background: var(--surface); color: var(--good); border: 1px solid color-mix(in srgb, var(--good) 24%, var(--line)); }
.fence-dot { width: 4px; height: 4px; border-radius: 50%; background: var(--faint); }
.fence-items { display: flex; flex-wrap: wrap; gap: 6px 14px; }
.fence-items span { display: inline-flex; align-items: center; gap: 5px; color: var(--muted); font-size: 11px; }
.fence-items .icon { color: var(--good); }
.fence-active { display: inline-flex; align-items: center; gap: 4px; color: var(--good); }
.fence-path { display: flex; flex-wrap: wrap; gap: 8px 16px; margin-top: 9px; padding-top: 8px; border-top: 1px dashed color-mix(in srgb, var(--good) 22%, var(--line)); color: var(--faint); font-size: 10.5px; }
.fence-path span { display: inline-flex; align-items: center; gap: 5px; min-width: 0; word-break: break-all; }
.source-block { display: flex; flex-direction: column; gap: 8px; }
.source-grid { display: grid; grid-template-columns: 1fr 1fr; gap: 8px; }
.source-card { position: relative; display: flex; align-items: flex-start; gap: 9px; padding: 11px 12px; text-align: left; border: 1px solid var(--line); border-radius: 12px; background: var(--surface-2); color: var(--ink-2); transition: all .16s var(--ease); }
.source-card:hover { border-color: var(--line-strong); }
.source-card.active { border-color: var(--brand-line); background: var(--brand-soft); }
.source-ico { width: 28px; height: 28px; flex: 0 0 28px; display: grid; place-items: center; border-radius: 8px; background: var(--surface); color: var(--brand); border: 1px solid var(--line); }
.source-copy { display: flex; flex-direction: column; gap: 2px; min-width: 0; }
.source-copy b { font-size: 12px; }
.source-copy span { color: var(--muted); font-size: 10.5px; line-height: 1.45; }
.source-copy .mono { color: var(--faint); }
.source-check { position: absolute; top: 9px; right: 9px; width: 18px; height: 18px; display: grid; place-items: center; border-radius: 50%; background: var(--brand); color: #fff; }
.form-grid { display: grid; grid-template-columns: 1fr 1fr; gap: 12px; }
.build-requirement { min-height: 150px; resize: vertical; }
.build-error { display: flex; align-items: flex-start; gap: 7px; padding: 9px 11px; border-radius: 10px; background: var(--bad-soft); border: 1px solid color-mix(in srgb, var(--bad) 26%, var(--line)); color: var(--bad); font-size: 12px; }
.progress-head { display: flex; align-items: center; gap: 11px; }
.progress-orb { width: 38px; height: 38px; flex: 0 0 38px; border-radius: 12px; display: grid; place-items: center; background: var(--surface-2); color: var(--muted); border: 1px solid var(--line); }
.progress-orb.live { background: var(--brand-soft); color: var(--brand); border-color: var(--brand-line); }
.progress-orb.ok { background: var(--good-soft); color: var(--good); border-color: color-mix(in srgb, var(--good) 28%, var(--line)); }
.progress-orb.bad { background: var(--bad-soft); color: var(--bad); border-color: color-mix(in srgb, var(--bad) 28%, var(--line)); }
.progress-copy { flex: 1; min-width: 0; display: flex; flex-direction: column; gap: 1px; }
.progress-copy b { font-size: 13.5px; }
.progress-copy span { color: var(--faint); font-size: 10.5px; }
.final-banner { display: flex; align-items: flex-start; gap: 8px; padding: 10px 12px; border-radius: 11px; background: var(--good-soft); border: 1px solid color-mix(in srgb, var(--good) 26%, var(--line)); color: var(--good); }
.final-banner.bad { background: var(--bad-soft); border-color: color-mix(in srgb, var(--bad) 26%, var(--line)); color: var(--bad); }
.final-banner b { display: block; font-size: 12px; }
.final-banner span { display: block; color: var(--muted); font-size: 11px; line-height: 1.5; }
.output-pane { border: 1px solid var(--line); border-radius: 13px; background: var(--surface-2); padding: 13px 15px; min-height: 170px; max-height: 300px; overflow-y: auto; }
.build-markdown { font-size: 13px; }
.build-reasoning { white-space: pre-wrap; color: var(--muted); font-size: 12px; line-height: 1.65; }
.build-placeholder { display: flex; align-items: center; gap: 8px; color: var(--muted); font-size: 12px; padding: 6px 0; }
.tool-trace { display: flex; flex-direction: column; gap: 2px; max-height: 160px; overflow-y: auto; border: 1px solid var(--line); border-radius: 11px; padding: 4px 6px; background: color-mix(in srgb, var(--surface-2) 60%, transparent); }
.trace-row { display: flex; align-items: center; gap: 7px; padding: 5px 6px; border-radius: 7px; color: var(--muted); font-size: 11px; }
.trace-row:hover { background: var(--surface-3); }
.trace-state { width: 12px; height: 12px; flex: 0 0 12px; display: grid; place-items: center; color: var(--good); }
.trace-row.running .trace-state { color: var(--brand); }
.trace-row.error .trace-state { color: var(--bad); }
.trace-tool { color: var(--ink-2); font-size: 10.5px; font-weight: 600; }
.trace-detail { flex: 1; min-width: 0; color: var(--faint); font-size: 10px; }
.trace-ms { color: var(--faint); font-size: 9.5px; }
@media (max-width: 640px) {
  .source-grid, .form-grid { grid-template-columns: 1fr; }
  .build-modal { max-height: calc(100vh - 24px); }
}
</style>
