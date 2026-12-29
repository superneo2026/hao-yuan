import { computed, reactive } from 'vue'
import { api, clearAuthToken, setAuthToken } from '../api/client'
import { createSessionStream } from '../api/sse'
import { deactivateHtmlTab } from '../composables/useHtmlPreview'
import { i18n, setLocale, t } from '../i18n'

const LAST_SESSION = 'hy.lastSession'
const ACTIVITY_EVENT_LIMIT = 800
const MESSAGE_PAGE_SIZE = 80
const SCROLL_MEMORY_KEY = 'hy.scrollMemory.v1'
const SCROLL_MEMORY_LIMIT = 40

function loadScrollMemory() {
  try {
    const parsed = safeJson(sessionStorage.getItem(SCROLL_MEMORY_KEY), {})
    return parsed && typeof parsed === 'object' && !Array.isArray(parsed) ? parsed : {}
  } catch {
    return {}
  }
}

const scrollMemory = loadScrollMemory()

export function saveSessionScroll(id, value) {
  if (!id || !value || typeof value !== 'object') return
  scrollMemory[id] = value
  const keys = Object.keys(scrollMemory)
  while (keys.length > SCROLL_MEMORY_LIMIT) {
    const oldest = keys.shift()
    delete scrollMemory[oldest]
  }
  try {
    sessionStorage.setItem(SCROLL_MEMORY_KEY, JSON.stringify(scrollMemory))
  } catch {
    /* storage may be unavailable */
  }
}

export function recallSessionScroll(id) {
  if (!id) return null
  const value = scrollMemory[id]
  return value && typeof value === 'object' ? value : null
}
const THEME = 'hy.theme.v2'
const SIDEBAR = 'hy.sidebar'
const OPEN_TABS = 'hy.openTabs.v1'

function safeJson(text, fallback) {
  try {
    const value = JSON.parse(text || '')
    return value ?? fallback
  } catch {
    return fallback
  }
}

function parseTimeMs(value) {
  if (!value) return 0
  const stamp = Date.parse(String(value).replace(' ', 'T'))
  return Number.isFinite(stamp) ? stamp : 0
}

function sessionIdFromHash() {
  const match = (window.location.hash || '').match(/^#\/s\/([^/?#]+)/)
  if (!match) return ''
  try {
    return decodeURIComponent(match[1])
  } catch {
    return ''
  }
}

export const state = reactive({
  booted: false,
  loading: false,
  connection: 'connecting',
  health: null,
  info: null,
  models: [],
  plugins: [],
  skills: [],
  settings: { gate: { mode: 'ask', allow: [] }, default_workspace: '', theme: 'light' },
  sessions: [],
  currentId: localStorage.getItem(LAST_SESSION) || '',
  openSessionIds: (() => {
    const stored = safeJson(localStorage.getItem(OPEN_TABS), [])
    if (!Array.isArray(stored)) return []
    return [...new Set(stored.filter((id) => typeof id === 'string' && id))]
  })(),
  session: null,
  messages: [],
  messageHasMore: false,
  loadingOlder: false,
  autoLoadingOlder: false,
  switching: false,
  delivery: null,
  artifacts: [],
  snapshots: [],
  tree: [],
  changes: [],
  plan: { title: '', steps: [] },
  live: {
    streams: {},
    reasoning: {},
    tools: {},
    toolOrder: [],
    approvals: [],
    route: null,
    skills: [],
    skillHow: '',
    notices: [],
    progress: null
  },
  scrollTick: 0,
  toasts: [],
  runs: [],
  activity: { tools: {}, steps: 0, startedAt: 0, endedAt: 0 },
  sidebarCollapsed: localStorage.getItem(SIDEBAR) === '1',
  capabilityNavOpen: localStorage.getItem('hy.capabilityNav') !== '0',
  opsNavOpen: localStorage.getItem('hy.opsNav') !== '0',
  mobileNavOpen: false,
  ideFocus: false,
  homeRequested: false,
  paletteOpen: false,
  newTaskOpen: false,
  newTaskKind: '',
  theme: localStorage.getItem(THEME) || 'light',
  activeRightTab: 'overview',
  rightPanelOpen: false,
  selectedFile: null,
  fileContent: null,
  diffText: '',
  diffPath: '',
  usageToday: null,
  usageDaily: [],
  usageByModel: [],
  supervisor: null,
  orchestrations: [],
  sessionTeams: [],
  auth: { checked: false, enabled: false, configured: false, active: false, authenticated: false, username: '', maxFailures: 5, lockSeconds: 300, recoveryEmail: '', hasRecoveryEmail: false, emailConfigured: false, recoveryAvailable: false, loading: false },
  market: { loading: false, online: false, error: '', centerUrl: '', plugins: [] },
  connectors: {
    loading: false,
    error: '',
    items: [],
    categories: [],
    custom: [],
    market: { loading: false, online: false, error: '', centerUrl: '', items: [] }
  },
  pluginNav: [],
  pluginFocus: false,
  accountOpen: false,
  authSetupOpen: false,
  workspaceSetupOpen: false,
  busy: { sending: false, loadingFile: false }
})

let sessionStream = null
const seenInstructions = new Set()
let sessionPollTimer = null
let requestToken = 0
let refreshTimer = null
// Serializes session patches and lets sendMessage() wait for a model/thinking
// change to reach the server before a run starts.
let pendingSessionPatch = Promise.resolve()

export const currentSession = computed(
  () => state.session || state.sessions.find((item) => item.id === state.currentId) || null
)
export const isActive = computed(() =>
  ['running', 'queued', 'waiting_input'].includes(currentSession.value?.status)
)
export const activeApproval = computed(() => {
  if (state.live.approvals.length) return state.live.approvals[0]
  const pending = currentSession.value?.pending
  return pending || null
})
export const activeSkills = computed(() => {
  if (state.live.skills.length) return state.live.skills
  return safeJson(currentSession.value?.skills_used, [])
})
export const liveToolList = computed(() =>
  state.live.toolOrder.map((id) => state.live.tools[id]).filter(Boolean)
)
export const authBlocked = computed(
  () => state.auth.checked && state.auth.enabled && state.auth.configured && !state.auth.authenticated
)
export const authSetupMode = computed(() => state.auth.enabled && !state.auth.configured)

// Only providers with a working key are offerable in chat/new-task/console dialogs.
// Unconfigured providers stay visible in Settings so they can be configured.
export const usableModels = computed(() =>
  (state.models || []).filter((provider) => provider && provider.configured === true && (provider.models || []).length)
)

// User prompts of the current session, in send order. Used by the composer for
// shell-style Up/Down history navigation.
export const userPrompts = computed(() =>
  (state.messages || [])
    .filter((message) => message && message.role === 'user' && String(message.content || '').trim())
    .map((message) => String(message.content))
)
export const tokenCount = computed(() => {
  const session = currentSession.value || {}
  return Number(session.context_tokens || 0) + Number(session.total_prompt || 0) + Number(session.total_completion || 0)
})

export function setTheme(theme, persist = true) {
  state.theme = theme
  document.documentElement.dataset.theme = theme
  const meta = document.querySelector('meta[name="theme-color"]')
  if (meta) meta.setAttribute('content', theme === 'dark' ? '#060c0d' : '#0f766e')
  localStorage.setItem(THEME, theme)
  if (persist) api.saveSetting('theme', theme).catch(() => {})
}

export function toast(message, type = 'info', ttl = 3600) {
  const id = Math.random().toString(36).slice(2)
  state.toasts.push({ id, message, type })
  setTimeout(() => {
    state.toasts = state.toasts.filter((item) => item.id !== id)
  }, ttl)
}

export function dismissToast(id) {
  state.toasts = state.toasts.filter((item) => item.id !== id)
}

export function toggleSidebar() {
  state.sidebarCollapsed = !state.sidebarCollapsed
  localStorage.setItem(SIDEBAR, state.sidebarCollapsed ? '1' : '0')
}

export function setIdeFocus(value) {
  state.ideFocus = Boolean(value)
}

export function openPalette() {
  state.paletteOpen = true
}
export function closePalette() {
  state.paletteOpen = false
}

export function toggleCapabilityNav() {
  state.capabilityNavOpen = !state.capabilityNavOpen
  localStorage.setItem('hy.capabilityNav', state.capabilityNavOpen ? '1' : '0')
}

export function toggleOpsNav() {
  state.opsNavOpen = !state.opsNavOpen
  localStorage.setItem('hy.opsNav', state.opsNavOpen ? '1' : '0')
}

function persistOpenTabs() {
  try {
    localStorage.setItem(OPEN_TABS, JSON.stringify(state.openSessionIds))
  } catch {
    /* ignore storage errors */
  }
}

function ensureOpenTab(id) {
  if (!id || state.openSessionIds.includes(id)) return
  state.openSessionIds.push(id)
  persistOpenTabs()
}

function dropOpenTab(id) {
  const index = state.openSessionIds.indexOf(id)
  if (index < 0) return
  state.openSessionIds.splice(index, 1)
  persistOpenTabs()
}

// In-memory conversation cache keyed by session id. Switching between sessions
// is the common case in the workbench, yet every switch used to blank the
// timeline and re-download the whole conversation (the largest sessions are
// ~500KB of JSON). Keeping the parsed messages lets a revisit paint instantly
// while a background revalidation overwrites it with fresh rows.
const SESSION_CACHE_LIMIT = 8
const sessionCache = new Map()

function cacheGet(id) {
  if (!id) return null
  const entry = sessionCache.get(id)
  if (!entry) return null
  // Bump recency so the sessions in active rotation survive eviction.
  sessionCache.delete(id)
  sessionCache.set(id, entry)
  return entry
}

function cacheSet(id, patch) {
  if (!id) return
  const entry = { ...(sessionCache.get(id) || {}), ...patch }
  sessionCache.delete(id)
  sessionCache.set(id, entry)
  while (sessionCache.size > SESSION_CACHE_LIMIT) {
    const oldest = sessionCache.keys().next().value
    sessionCache.delete(oldest)
  }
}

function cacheDrop(id) {
  if (id) sessionCache.delete(id)
}

function cacheClear() {
  sessionCache.clear()
}

// Warm the cache so the first click on a session is as fast as a revisit.
// Hovering a session entry/tab fires this; failures are ignored on purpose.
const prefetching = new Set()
export function prefetchSession(id) {
  if (!id || id === state.currentId || sessionCache.has(id) || prefetching.has(id)) return
  prefetching.add(id)
  api.messages(id, { limit: MESSAGE_PAGE_SIZE })
    .then((messages) => {
      const rows = messages || []
      cacheSet(id, { messages: rows, messageHasMore: rows.length >= MESSAGE_PAGE_SIZE })
    })
    .catch(() => {})
    .finally(() => prefetching.delete(id))
}

function applyMessageTail(rows) {
  const next = Array.isArray(rows) ? rows : []
  const existing = state.messages || []
  const firstNew = Number(next[0]?.seq || 0)
  const older = firstNew > 0
    ? existing.filter((item) => {
        const seq = Number(item.seq || 0)
        return seq > 0 && seq < firstNew
      })
    : []
  if (!existing.length || !older.length) {
    state.messages = next
    state.messageHasMore = next.length >= MESSAGE_PAGE_SIZE
    return
  }
  const ids = new Set(next.map((item) => item.id))
  const keep = older.filter((item) => !ids.has(item.id))
  state.messages = [...keep, ...next]
}

async function fetchOlderPage(id, token) {
  const first = state.messages.find((item) => Number(item.seq || 0) > 0)
  const before = Number(first?.seq || 0)
  if (!before) {
    state.messageHasMore = false
    return 0
  }
  const rows = await api.messages(id, { limit: MESSAGE_PAGE_SIZE, before })
  if (state.currentId !== id || token !== requestToken) return -1
  const list = Array.isArray(rows) ? rows : []
  if (!list.length) {
    state.messageHasMore = false
    return 0
  }
  const ids = new Set(state.messages.map((item) => item.id))
  const older = list.filter((item) => !ids.has(item.id))
  state.messages = [...older, ...state.messages]
  state.messageHasMore = list.length >= MESSAGE_PAGE_SIZE
  cacheSet(id, { messages: state.messages, messageHasMore: state.messageHasMore })
  state.scrollTick++
  return list.length
}

async function loadOlderMessagesInternal(silent = false) {
  const id = state.currentId
  if (!id || !state.messageHasMore) return 0
  if (!silent && state.loadingOlder) return 0
  if (silent && state.autoLoadingOlder) {
    // The background backfill loop owns the pagination cursor.
  }
  const token = requestToken
  if (!silent) state.loadingOlder = true
  try {
    return await fetchOlderPage(id, token)
  } catch {
    return 0
  } finally {
    if (!silent && state.currentId === id) state.loadingOlder = false
  }
}

export async function loadOlderMessages() {
  return loadOlderMessagesInternal(false)
}

let historyBackfillToken = 0

function scheduleHistoryBackfill(id, token) {
  const my = ++historyBackfillToken
  if (!id || !state.messageHasMore) {
    state.autoLoadingOlder = false
    return
  }
  state.autoLoadingOlder = true
  window.setTimeout(async () => {
    if (state.currentId !== id || token !== requestToken || my !== historyBackfillToken) return
    if (!state.messageHasMore) {
      if (state.currentId === id && my === historyBackfillToken) state.autoLoadingOlder = false
      return
    }
    try {
      while (
        state.currentId === id &&
        token === requestToken &&
        my === historyBackfillToken &&
        state.messageHasMore
      ) {
        const count = await fetchOlderPage(id, token)
        if (count <= 0) break
        // Yield to the browser between pages so scrolling / clicking stay smooth.
        await new Promise((resolve) => setTimeout(resolve, 40))
      }
    } catch {
      /* keep the manual retry button available if backfill fails */
    } finally {
      if (state.currentId === id && my === historyBackfillToken) state.autoLoadingOlder = false
    }
  }, 120)
}

function updateSessionInList(patch) {
  if (!patch?.id) return
  const index = state.sessions.findIndex((item) => item.id === patch.id)
  if (index >= 0) {
    state.sessions[index] = { ...state.sessions[index], ...patch }
  }
}

function applySessionFields(sessionId, fields) {
  if (state.session && state.session.id === sessionId) {
    state.session = { ...state.session, ...fields }
  }
  updateSessionInList({ id: sessionId, ...fields })
}

function pushNotice(payload) {
  state.live.notices.unshift({ ...payload, at: Date.now() })
  if (state.live.notices.length > 40) state.live.notices.length = 40
}

function applyEvent(event) {
  const sessionId = event.session_id
  const type = event.event
  const payload = event.payload || {}
  if (event.id !== undefined && state.session && sessionId === state.currentId) {
    state.session.last_event_id = Number(event.id) || state.session.last_event_id || 0
  }
  if (sessionId === '*' || !sessionId) {
    if (type === 'supervisor.snapshot') state.supervisor = payload
    if (type === 'settings.updated') state.settings = { ...state.settings, ...payload }
    return
  }

  if (sessionId !== state.currentId) {
    if (type === 'session.status') updateSessionInList({ id: sessionId, status: payload.status, error: payload.error })
    if (type === 'session.updated') updateSessionInList({ id: sessionId, ...payload })
    if (type === 'session.created') loadSessions()
    if (type === 'message.saved' && payload.role === 'user') {
      const patch = { id: sessionId, updated_at: new Date().toISOString() }
      const listed = state.sessions.find((item) => item.id === sessionId)
      if (listed && !listed.first_question) patch.first_question = payload.content
      updateSessionInList(patch)
    }
    return
  }

  switch (type) {
    case 'session.status': {
      if (state.session) {
        state.session = { ...state.session, status: payload.status, error: payload.error || state.session.error }
      }
      updateSessionInList({ id: sessionId, status: payload.status, error: payload.error })
      if (payload.status === 'running' && !state.activity.startedAt) state.activity.startedAt = Date.now()
      if (payload.status === 'done' || payload.status === 'error') {
        state.activity.endedAt = Date.now()
        state.live.progress = null
      }
      if (payload.status === 'done' || payload.status === 'error') scheduleRefresh()
      break
    }
    case 'run.progress': {
      state.live.progress = { ...payload, at: Date.now() }
      if (!state.activity.startedAt) {
        const elapsed = Math.max(0, Number(payload.elapsed_s) || 0)
        state.activity.startedAt = Date.now() - elapsed * 1000
      }
      break
    }
    case 'delta': {
      const id = payload.msg_id || 'live'
      state.live.streams[id] = (state.live.streams[id] || '') + (payload.text || '')
      state.scrollTick++
      break
    }
    case 'reasoning': {
      const id = payload.msg_id || 'live'
      state.live.reasoning[id] = (state.live.reasoning[id] || '') + (payload.text || '')
      break
    }
    case 'message.saved': {
      const msgId = payload.msg_id || `local-${Date.now()}-${Math.random().toString(36).slice(2, 8)}`
      if (payload.role === 'user') {
        if (!state.messages.some((item) => item.id === msgId)) {
          state.messages.push({
            id: msgId,
            role: 'user',
            content: payload.content || '',
            meta: payload.meta || {},
            created_at: event.time
          })
        }
        if (state.session && !state.session.first_question) {
          state.session = { ...state.session, first_question: payload.content || '' }
          updateSessionInList({ id: sessionId, first_question: payload.content || '' })
        }
        state.scrollTick++
      } else if (payload.role === 'assistant') {
        if (!state.messages.some((item) => item.id === msgId)) {
          state.messages.push({
            id: msgId,
            role: 'assistant',
            content: payload.content || '',
            tool_args: payload.tool_args || '',
            created_at: event.time
          })
        }
        // The saved message renders from state.messages, so drop this step's live token
        // buffers. Keying on payload.msg_id alone left stale buffers whenever the streaming
        // id differed, which rendered the same reply twice until the next refresh.
        state.live.streams = {}
        state.live.reasoning = {}
        state.live.progress = null
        state.scrollTick++
        break
      } else if (payload.role === 'system') {
        if (!state.messages.some((item) => item.id === msgId)) {
          state.messages.push({
            id: msgId,
            role: 'system',
            content: payload.content || '',
            created_at: event.time
          })
        }
        state.scrollTick++
      }
      break
    }
    case 'message.updated': {
      const msgId = payload.msg_id || ''
      if (msgId) {
        const idx = state.messages.findIndex((item) => item.id === msgId)
        if (idx >= 0) {
          state.messages[idx] = {
            ...state.messages[idx],
            content: payload.content !== undefined ? payload.content : state.messages[idx].content,
            meta: payload.meta !== undefined ? payload.meta : state.messages[idx].meta
          }
        }
        state.scrollTick++
      }
      break
    }
    case 'tool.start': {
      const id = payload.call_id || `${payload.tool}-${Date.now()}`
      state.live.tools[id] = {
        call_id: id,
        tool: payload.tool,
        args: payload.args || {},
        status: 'running',
        started: Date.now()
      }
      if (!state.live.toolOrder.includes(id)) state.live.toolOrder.push(id)
      state.activity.tools[id] = {
        ...(state.activity.tools[id] || {}),
        call_id: id,
        tool: payload.tool,
        args: payload.args || {},
        status: 'running',
        startedAt: Date.now()
      }
      state.activity.steps = Math.max(state.activity.steps, state.live.toolOrder.length)
      if (!state.activity.startedAt) state.activity.startedAt = Date.now()
      state.scrollTick++
      break
    }
    case 'tool.end': {
      const id = payload.call_id
      const item = state.live.tools[id]
      if (item) {
        state.live.tools[id] = {
          ...item,
          status: payload.ok ? 'done' : 'error',
          summary: payload.summary,
          error: payload.error,
          ms: payload.ms
        }
      }
      state.activity.tools[id] = {
        ...(state.activity.tools[id] || {}),
        call_id: id,
        tool: payload.tool,
        ok: payload.ok,
        summary: payload.summary,
        error: payload.error,
        ms: payload.ms,
        status: payload.ok ? 'done' : 'error',
        endedAt: Date.now()
      }
      break
    }
    case 'approval.required': {
      const exists = state.live.approvals.some((item) => item.approval_id === payload.approval_id)
      if (!exists) {
        state.live.approvals.push(payload)
        toast(t('approval.needed', { tool: payload.tool }), 'warn', 6000)
      }
      break
    }
    case 'approval.resolved': {
      state.live.approvals = state.live.approvals.filter((item) => item.approval_id !== payload.approval_id)
      if (state.session) state.session.pending = null
      break
    }
    case 'plan.updated': {
      state.plan = payload
      if (state.session) state.session.plan = JSON.stringify(payload)
      break
    }
    case 'skills.matched': {
      state.live.skills = payload.skills || []
      state.live.skillHow = payload.how || ''
      break
    }
    case 'route': {
      state.live.route = payload
      break
    }
    case 'usage': {
      if (state.session && payload.session_total) {
        state.session = {
          ...state.session,
          context_tokens: payload.session_total.context_tokens,
          total_prompt: payload.session_total.prompt,
          total_completion: payload.session_total.completion,
          cached_tokens: payload.session_total.cached_tokens || 0,
          reasoning_tokens: payload.session_total.reasoning_tokens || 0
        }
      }
      break
    }
    case 'artifact.created': {
      loadArtifacts()
      break
    }
    case 'task.manifest':
    case 'delivery.updated':
    case 'task.summary': {
      const delivery = payload.delivery || (payload.delivery_json ? safeJson(payload.delivery_json, null) : null)
      if (delivery && typeof delivery === 'object') {
        state.delivery = delivery
        if (state.session) state.session = { ...state.session, delivery }
      }
      break
    }
    case 'done': {
      const delivery = payload.delivery || payload.delivery_info
      if (delivery && typeof delivery === 'object') {
        state.delivery = delivery
        if (state.session) state.session = { ...state.session, delivery }
      }
      if (state.session) state.session = { ...state.session, status: 'done' }
      state.live.progress = null
      scheduleRefresh()
      break
    }
    case 'error': {
      toast(t('toast.taskFailed', { message: payload.message || t('status.error') }), 'bad', 7000)
      scheduleRefresh()
      break
    }
    case 'session.cleared': {
      state.messages = []
      state.messageHasMore = false
      state.loadingOlder = false
      state.autoLoadingOlder = false
      state.delivery = null
      state.artifacts = []
      state.live.streams = {}
      state.live.reasoning = {}
      state.live.tools = {}
      state.live.toolOrder = []
      state.live.progress = null
      state.activity = { tools: {}, steps: 0, startedAt: 0, endedAt: 0 }
      break
    }
    case 'session.updated': {
      if (state.session) state.session = { ...state.session, ...payload }
      updateSessionInList({ id: sessionId, ...payload })
      break
    }
    case 'session.created': {
      loadSessions()
      break
    }
    case 'session.hidden': {
      loadSessions()
      break
    }
    case 'context.compact':
      pushNotice({ kind: 'context', text: t('notice.contextCompacted', { count: payload.messages || payload.compacted || 0 }) })
      break
    case 'repair.loop':
      pushNotice({ kind: 'repair', text: t('notice.repairLoop', { count: payload.failures, seen: payload.seen }) })
      break
    case 'verify.nudge':
      pushNotice({ kind: 'verify', text: t('notice.verify') })
      break
    case 'output.truncated':
      pushNotice({ kind: 'context', text: t('notice.truncated') })
      break
    case 'checkpoint.rollover':
      pushNotice({ kind: 'checkpoint', text: t('notice.checkpoint', { segment: payload.segment }) })
      break
    case 'instruction.merged':
      pushNotice({ kind: 'merge', text: t('notice.merge', { count: payload.count }) })
      break
    case 'instruction.queued': {
      const key = payload.msg_id || `${payload.kind}:${payload.preview || ''}`
      if (seenInstructions.has(key)) break
      seenInstructions.add(key)
      if (seenInstructions.size > 400) seenInstructions.clear()
      const interrupted = payload.kind === 'interrupt'
      const text = interrupted ? t('notice.instructionInterrupted') : t('notice.instructionQueued')
      pushNotice({ kind: interrupted ? 'warn' : 'merge', text })
      toast(text, interrupted ? 'warn' : 'info', 5000)
      break
    }
    case 'session.resume':
      pushNotice({ kind: 'resume', text: t('notice.resumed') })
      break
    case 'model.fallback':
      pushNotice({ kind: 'model', text: t('notice.modelFallback', { fallbacks: (payload.fallbacks || []).join(', ') }) })
      break
    default:
      break
  }
}

function stopSessionStream() {
  if (sessionStream) {
    sessionStream.close()
    sessionStream = null
  }
}

function startSessionStream(sessionId, afterId = 0, runId = '') {
  stopSessionStream()
  if (!sessionId) return
  state.connection = 'connecting'
  sessionStream = createSessionStream({
    sessionId,
    afterId,
    runId,
    onEvent: applyEvent,
    onStatus: (value) => {
      state.connection = value === 'connected' ? 'connected' : 'connecting'
    },
    onEnd: (event) => {
      sessionStream = null
      state.connection = 'connected'
      if (['done', 'error'].includes(event.status)) {
        // A session that is already terminal ends the stream immediately with
        // no new events. Refreshing then re-downloaded the whole conversation we
        // had just fetched, so only refresh when the cursor actually advanced
        // (the run produced events while we were connected).
        const advanced = Number(event.last_seq ?? afterId) > Number(afterId || 0)
        if (advanced) scheduleRefresh()
        loadSessions().catch(() => {})
      }
    }
  })
}

function scheduleRefresh() {
  clearTimeout(refreshTimer)
  refreshTimer = setTimeout(() => refreshCurrent(), 220)
}

let activityToken = 0
export async function loadActivity(sessionId) {
  if (!sessionId) return
  const token = ++activityToken
  try {
    // Only the most recent run's recent events matter for the activity summary.
    // Replaying the whole session (thousands of events) was a major switch cost.
    const events = await api.events(sessionId, 0, {
      run_id: state.runs?.[0]?.id || '',
      tail: true,
      limit: ACTIVITY_EVENT_LIMIT
    })
    if (token !== activityToken || !Array.isArray(events)) return
    if (state.currentId !== sessionId) return
    const tools = {}
    let steps = 0
    let startedAt = 0
    let endedAt = 0
    const stamp = (value) => {
      const t = Date.parse(String(value || '').replace(' ', 'T'))
      return Number.isFinite(t) ? t : 0
    }
    for (const event of events) {
      const payload = event.payload || {}
      const at = stamp(event.created_at)
      if (event.type === 'tool.start') {
        steps++
        const id = payload.call_id
        if (!id) continue
        tools[id] = {
          ...(tools[id] || {}),
          call_id: id,
          tool: payload.tool,
          args: payload.args || {},
          status: 'running',
          startedAt: at
        }
        if (!startedAt && at) startedAt = at
      } else if (event.type === 'tool.end') {
        const id = payload.call_id
        if (!id) continue
        tools[id] = {
          ...(tools[id] || {}),
          call_id: id,
          tool: payload.tool,
          ok: payload.ok,
          summary: payload.summary,
          error: payload.error,
          ms: payload.ms,
          status: payload.ok ? 'done' : 'error',
          endedAt: at
        }
        if (at > endedAt) endedAt = at
      } else if (event.type === 'session.status') {
        if (payload.status === 'running' && !startedAt && at) startedAt = at
        if ((payload.status === 'done' || payload.status === 'error') && at) endedAt = at
      }
    }
    const merged = { ...tools }
    for (const [id, item] of Object.entries(state.activity.tools || {})) {
      merged[id] = { ...(tools[id] || {}), ...item }
    }
    state.activity = {
      tools: merged,
      steps: Math.max(steps, state.activity.steps || 0),
      startedAt: startedAt || state.activity.startedAt || 0,
      endedAt: Math.max(endedAt, state.activity.endedAt || 0)
    }
  } catch {
    /* activity timeline is best-effort */
  }
}

function clearCurrentSession() {
  stopSessionStream()
  requestToken++
  state.currentId = ''
  state.session = null
  state.messages = []
  state.messageHasMore = false
  state.loadingOlder = false
  state.autoLoadingOlder = false
  state.switching = false
  state.delivery = null
  state.artifacts = []
  state.plan = { title: '', steps: [] }
  state.live.approvals = []
  state.live.progress = null
  state.runs = []
  state.activity = { tools: {}, steps: 0, startedAt: 0, endedAt: 0 }
  localStorage.removeItem(LAST_SESSION)
}

export function requestAccountSetup() {
  state.authSetupOpen = true
}

export function dismissAccountSetup() {
  state.authSetupOpen = false
}

export function dismissWorkspaceSetup() {
  state.workspaceSetupOpen = false
}

export function requestWorkspaceSetup() {
  state.workspaceSetupOpen = true
}

export async function checkAuth() {
  try {
    const data = await api.authStatus()
    applyAuth(data)
  } catch {
    applyAuth({ checked: true, enabled: false, configured: false, active: false, authenticated: false, username: '', max_failures: 5 })
  }
  return state.auth
}

function applyAuth(data) {
  state.auth = {
    checked: true,
    enabled: !!data.enabled,
    configured: !!data.configured,
    active: !!data.active,
    authenticated: !!data.authenticated,
    username: data.username || '',
    maxFailures: Number(data.max_failures) || 5,
    lockSeconds: Number(data.lock_seconds) || 300,
    recoveryEmail: data.recovery_email || '',
    hasRecoveryEmail: !!data.has_recovery_email,
    emailConfigured: !!data.email_configured,
    recoveryAvailable: !!data.recovery_available,
    loading: false
  }
}

export function markUnauthorized() {
  clearAuthToken()
  state.auth = { ...state.auth, checked: true, enabled: true, configured: true, active: true, authenticated: false, loading: false }
  state.booted = true
  state.loading = false
  state.accountOpen = false
  state.authSetupOpen = false
  state.sessions = []
  state.session = null
  state.messages = []
  state.delivery = null
  state.artifacts = []
  state.plugins = []
  state.skills = []
}

export async function loginAccount(username, password) {
  state.auth.loading = true
  try {
    const data = await api.authLogin({ username, password })
    if (data.token) setAuthToken(data.token)
    applyAuth(data)
    state.booted = false
    await boot()
    return data
  } finally {
    state.auth.loading = false
  }
}

export async function setupAccount(username, password, email) {
  state.auth.loading = true
  try {
    const data = await api.authSetup({ username, password, email })
    if (data.token) setAuthToken(data.token)
    state.authSetupOpen = false
    applyAuth(data)
    state.booted = false
    await boot()
    return data
  } finally {
    state.auth.loading = false
  }
}

export async function changeAccount(body) {
  const data = await api.authChange(body)
  if (data.token) setAuthToken(data.token)
  applyAuth(data)
  toast(t('auth.changed'), 'good')
  return data
}

export async function saveAuthPolicy(maxFailures) {
  const data = await api.authPolicy({ max_failures: maxFailures })
  applyAuth(data)
  toast(t('auth.policySaved'), 'good')
  return data
}

export async function requestPasswordRecovery(identity) {
  return api.authRecoveryRequest({ identity })
}

export async function resetAccountPassword(code, newPassword) {
  const data = await api.authRecoveryReset({ code, new_password: newPassword })
  if (data.token) setAuthToken(data.token)
  applyAuth(data)
  state.authSetupOpen = false
  state.booted = false
  await boot()
  toast(t('auth.recoverSuccess'), 'good')
  return data
}

export function fetchMailSettings() {
  return api.authEmailGet()
}

export function saveMailSettings(body) {
  return api.authEmailSave(body)
}

export function sendTestMail(body) {
  return api.authEmailTest(body || {})
}

export async function logoutAccount() {
  try {
    await api.authLogout()
  } catch {
    /* ignore network errors on logout */
  }
  clearAuthToken()
  state.auth = { ...state.auth, authenticated: false, active: state.auth.enabled && state.auth.configured }
  state.accountOpen = false
  state.booted = true
  state.sessions = []
  state.session = null
  state.messages = []
  state.delivery = null
  state.artifacts = []
  state.plugins = []
  state.skills = []
  toast(t('auth.loggedOut'), 'info')
}

export async function boot() {
  if (state.booted) return
  setLocale(i18n.locale, false)
  setTheme(state.theme, false)
  state.loading = true
  if (!state.auth.checked) await checkAuth()
  if (state.auth.enabled && state.auth.configured && !state.auth.authenticated) {
    state.loading = false
    state.booted = true
    return
  }
  try {
    // Start the (fairly large) session list in parallel with the metadata calls
    // instead of waiting for them first. The session list and the health/models
    // payload are independent, so overlapping them saves a full round-trip on
    // first paint.
    const sessionsPromise = loadSessions()
    const [health, models, plugins, skills, settings] = await Promise.all([
      api.health(),
      api.models(),
      api.plugins(),
      api.skills(),
      api.settings()
    ])
    state.health = health
    state.models = models.providers || models || []
    state.plugins = plugins
    state.skills = skills
    state.settings = { ...state.settings, ...settings }
    // Nav contributions only decorate the sidebar; do not block the conversation
    // from painting on them.
    loadPluginContributions().catch(() => {})
    await sessionsPromise
    const routed = sessionIdFromHash()
    if (routed && state.sessions.some((item) => item.id === routed)) {
      await selectSession(routed, false)
    } else if (state.currentId && state.sessions.some((item) => item.id === state.currentId)) {
      await selectSession(state.currentId, false)
    } else if (state.sessions.length) {
      const visible = state.sessions.find((item) => !item.hidden)
      if (visible) await selectSession(visible.id, false)
    }
    if (!state.settings.default_workspace) state.workspaceSetupOpen = true
    loadUsage().catch(() => {})
    // The desktop SupervisorDock loads its own snapshot on mount, so the extra
    // boot-time overview call only duplicated a heavy request (it scans every
    // session's health) and competed with the conversation fetch.
    state.connection = 'connected'
    if (!sessionPollTimer) {
      sessionPollTimer = setInterval(() => {
        loadSessions().catch(() => {})
      }, 8000)
    }
  } catch (error) {
    state.connection = 'disconnected'
    toast(t('toast.apiUnreachable', { message: error.message }), 'bad', 8000)
  } finally {
    state.loading = false
    state.booted = true
  }
}

export async function loadSessions() {
  const sessions = await api.sessions(true)
  state.sessions = sessions
  const valid = new Set(sessions.map((item) => item.id))
  const nextTabs = state.openSessionIds.filter((id) => valid.has(id))
  if (nextTabs.length !== state.openSessionIds.length) {
    state.openSessionIds = nextTabs
    persistOpenTabs()
  }
  return sessions
}

export async function selectSession(id, navigate = true, options = {}) {
  if (!id) return
  deactivateHtmlTab()
  stopSessionStream()
  state.currentId = id
  localStorage.setItem(LAST_SESSION, id)
  ensureOpenTab(id)
  const token = ++requestToken
  state.live.streams = {}
  state.live.reasoning = {}
  state.live.tools = {}
  state.live.toolOrder = []
  state.live.approvals = []
  state.live.notices = []
  state.live.route = null
  state.live.skills = []
  state.live.progress = null
  state.messageHasMore = false
  state.loadingOlder = false
  state.autoLoadingOlder = false
  historyBackfillToken++
  state.delivery = null
  state.runs = []
  state.activity = { tools: {}, steps: 0, startedAt: 0, endedAt: 0 }
  state.selectedFile = null
  state.fileContent = null
  state.diffText = ''
  state.activeRightTab = 'overview'
  // Paint the target session immediately (title/status/tab) and release the
  // previous session's DOM before the network round-trips finish. Long sessions
  // can carry hundreds of messages; keeping them mounted makes switching lag.
  const listed = state.sessions.find((item) => item.id === id)
  if (options.skipFetch) {
    // A freshly created session has no messages/artifacts yet. Paint it and
    // open its stream now instead of waiting on three extra round-trips.
    state.session = listed ? { ...listed } : null
    state.messages = []
    state.delivery = listed?.delivery || null
    state.artifacts = []
    state.snapshots = []
    state.plan = safeJson(listed?.plan, { title: '', steps: [] })
    state.switching = false
    state.scrollTick++
    // A freshly created session has no events yet. Do not open an idle SSE
    // stream here: it holds a connection and can delay the next create request.
    // The stream is started by sendMessage when the first message is sent.
    state.tree = []
    state.changes = []
    return
  }

  // Instant paint from cache: revisiting a session shows its conversation
  // right away instead of a loading skeleton, then the network fetch below
  // silently replaces the cached rows with authoritative ones.
  const cached = cacheGet(id)
  if (cached) {
    state.session = cached.session || (listed ? { ...listed } : null)
    state.messages = cached.messages || []
    state.messageHasMore = Boolean(cached.messageHasMore ?? (state.messages.length >= MESSAGE_PAGE_SIZE))
    state.delivery = cached.delivery || cached.session?.delivery || listed?.delivery || null
    state.artifacts = cached.artifacts || []
    state.snapshots = cached.snapshots || []
    state.runs = cached.runs || []
    state.plan = cached.plan || safeJson(cached.session?.plan || listed?.plan, { title: '', steps: [] })
    state.switching = false
    state.scrollTick++
  } else {
    state.session = listed ? { ...listed } : null
    state.messages = []
    state.delivery = listed?.delivery || null
    state.artifacts = []
    state.snapshots = []
    state.plan = safeJson(listed?.plan, { title: '', steps: [] })
    state.switching = true
  }
  state.tree = []
  state.changes = []

  // Fetch each slice independently. The conversation text is the only thing the
  // reader waits on, so paint messages the moment they land instead of blocking
  // them on artifacts/snapshots/session detail. requestToken guards against a
  // slower response from a session we have already navigated away from.
  const messagesPromise = api.messages(id, { limit: MESSAGE_PAGE_SIZE }).then((messages) => {
    if (token !== requestToken) return
    applyMessageTail(messages || [])
    state.switching = false
    state.scrollTick++
    cacheSet(id, { messages: state.messages, messageHasMore: state.messageHasMore })
    scheduleHistoryBackfill(id, token)
  })

  const sessionPromise = api.session(id).then((detail) => {
    if (token !== requestToken) return
    state.session = detail.session
    state.session.pending = detail.session.pending
    state.runs = detail.runs || []
    state.delivery = detail.delivery || detail.session.delivery || null
    if (!state.session.first_question && listed?.first_question) {
      state.session.first_question = listed.first_question
    }
    state.plan = safeJson(detail.session.plan, { title: '', steps: [] })
    if (detail.session.pending) state.live.approvals = [detail.session.pending]
    updateSessionInList(detail.session)
    cacheSet(id, {
      session: state.session,
      runs: state.runs,
      plan: state.plan,
      delivery: state.delivery
    })
    // On a page refresh during an active run, replay that run's events from the
    // beginning so the live text/tools/progress are restored instead of waiting
    // for the final message. Also restore the start timestamp for the timer.
    const liveRun = (detail.runs || []).find((run) => {
      const status = String(run.status || '').toLowerCase()
      return run.finished !== true && ['running', 'queued', 'waiting_input'].includes(status)
    })
    if (liveRun) {
      const startedAt = parseTimeMs(liveRun.started_at || liveRun.created_at)
      const steps = Number(liveRun.step_count) || 0
      state.activity = {
        ...state.activity,
        startedAt: startedAt || state.activity.startedAt || Date.now(),
        steps: Math.max(state.activity.steps || 0, steps)
      }
    }
    startSessionStream(id, liveRun ? 0 : (detail.session.last_event_id || 0), liveRun?.id || '')
    if (state.rightPanelOpen) loadActivity(id).catch(() => {})
  })

  const artifactsPromise = api.artifacts(id).then((artifacts) => {
    if (token !== requestToken) return
    state.artifacts = artifacts
    cacheSet(id, { artifacts })
  })

  const snapshotsPromise = api.snapshots(id).then((snapshotData) => {
    if (token !== requestToken) return
    state.snapshots = snapshotData?.snapshots || []
    cacheSet(id, { snapshots: state.snapshots })
  })

  try {
    await Promise.all([messagesPromise, sessionPromise, artifactsPromise, snapshotsPromise])
  } catch (error) {
    if (token !== requestToken) return
    state.switching = false
    toast(error.message, 'bad')
  }
}

export async function closeSessionTab(id) {
  const index = state.openSessionIds.indexOf(id)
  if (index < 0) return
  state.openSessionIds.splice(index, 1)
  persistOpenTabs()
  if (state.currentId !== id) return
  const nextId = state.openSessionIds[index] || state.openSessionIds[index - 1] || ''
  if (nextId) await selectSession(nextId)
  else clearCurrentSession()
}

export async function closeSessionTabs(ids) {
  const targets = new Set((ids || []).filter(Boolean))
  if (!targets.size) return
  const remaining = state.openSessionIds.filter((id) => !targets.has(id))
  if (remaining.length === state.openSessionIds.length) return
  const closingCurrent = targets.has(state.currentId)
  const currentPos = state.openSessionIds.indexOf(state.currentId)
  const right = state.openSessionIds.slice(currentPos + 1).find((id) => !targets.has(id))
  const left = [...state.openSessionIds.slice(0, currentPos)].reverse().find((id) => !targets.has(id))
  state.openSessionIds = remaining
  persistOpenTabs()
  if (!closingCurrent) return
  const nextId = right || left || ''
  if (nextId) await selectSession(nextId)
  else clearCurrentSession()
}

export function reorderSessionTabs(fromId, toId, edge = 'before') {
  if (!fromId || !toId || fromId === toId) return
  const from = state.openSessionIds.indexOf(fromId)
  if (from < 0) return
  state.openSessionIds.splice(from, 1)
  let target = state.openSessionIds.indexOf(toId)
  if (target < 0) {
    state.openSessionIds.splice(Math.min(from, state.openSessionIds.length), 0, fromId)
    persistOpenTabs()
    return
  }
  if (edge === 'after') target += 1
  state.openSessionIds.splice(target, 0, fromId)
  persistOpenTabs()
}

export async function refreshCurrent() {
  const id = state.currentId
  if (!id) return
  try {
    const detail = await api.session(id)
    if (state.currentId !== id) return
    state.session = detail.session
    state.delivery = detail.delivery || detail.session.delivery || state.delivery || null
    updateSessionInList(detail.session)
    state.plan = safeJson(detail.session.plan, { title: '', steps: [] })
    const [messages, artifacts, snapshotData] = await Promise.all([
      api.messages(id, { limit: MESSAGE_PAGE_SIZE }),
      api.artifacts(id),
      api.snapshots(id)
    ])
    if (state.currentId !== id) return
    applyMessageTail(messages || [])
    state.artifacts = artifacts
    state.snapshots = snapshotData?.snapshots || []
    cacheSet(id, {
      session: detail.session,
      plan: state.plan,
      messages: state.messages,
      messageHasMore: state.messageHasMore,
      artifacts,
      snapshots: state.snapshots,
      runs: state.runs,
      delivery: state.delivery
    })
    scheduleHistoryBackfill(id, requestToken)
    if (['done', 'error', 'idle'].includes(detail.session.status)) {
      state.live.streams = {}
      state.live.reasoning = {}
      state.live.tools = {}
      state.live.toolOrder = []
      state.live.approvals = []
    }
    state.scrollTick++
  } catch {
    /* ignore transient refresh errors */
  }
}

function parseListValue(value) {
  if (Array.isArray(value)) return [...value]
  if (typeof value === 'string' && value) {
    try {
      const parsed = JSON.parse(value)
      return Array.isArray(parsed) ? parsed : []
    } catch {
      return []
    }
  }
  return []
}

export function recentSessionSettings() {
  const seen = new Set()
  const candidates = []
  for (const item of [state.session, ...state.sessions]) {
    if (!item || !item.id || item.hidden || seen.has(item.id)) continue
    seen.add(item.id)
    candidates.push(item)
  }
  candidates.sort((a, b) => String(b.updated_at || '').localeCompare(String(a.updated_at || '')))
  return candidates[0] || null
}

export async function startNewTask() {
  const recent = recentSessionSettings()
  const workspace = String(state.settings.default_workspace || recent?.workspace || '').trim()
  if (!recent || !workspace) {
    state.newTaskOpen = true
    return null
  }
  try {
    return await createSession({
      kind: recent.kind || 'auto',
      workspace,
      provider: recent.provider || '',
      model: recent.model || '',
      thinking: recent.thinking || '',
      gate_mode: recent.gate_mode || '',
      gate_allow: parseListValue(recent.gate_allow),
      skills: parseListValue(recent.skills)
    })
  } catch (error) {
    toast(error.message, 'bad')
    state.newTaskOpen = true
    return null
  }
}

export async function createSession(payload = {}) {
  const workspace = payload.workspace ?? state.settings.default_workspace ?? ''
  const body = {
    kind: payload.kind || 'auto',
    title: payload.title || '',
    provider: payload.provider || '',
    model: payload.model || '',
    workspace,
    thinking: payload.thinking || '',
    gate_mode: payload.gate_mode || '',
    gate_allow: payload.gate_allow || [],
    skills: payload.skills || []
  }
  const session = await api.createSession(body)
  state.sessions.unshift(session)
  await selectSession(session.id, true, { skipFetch: true })
  return session
}

function buildMentionMeta(agent, agents, docs, skills = [], connectors = [], teams = [], htmlPages = [], output = {}, images = []) {
  const meta = {}
  if (agent) meta.agent = agent
  if (agents.length) meta.agent_mentions = agents.map((item) => ({ name: item.name, label: item.label || item.name }))
  if (docs.length) meta.doc_mentions = docs.map((item) => ({ id: item.id, title: item.title || '', base_name: item.base_name || '' }))
  if (htmlPages.length) meta.html_mentions = htmlPages.map((item) => ({ id: item.id, title: item.title || '', base_name: item.base_name || '' }))
  if (skills.length) meta.skill_mentions = skills.map((item) => ({ name: item.name, label: item.label || item.name }))
  if (connectors.length) meta.connector_mentions = connectors.map((item) => ({ name: item.name, label: item.label || item.name }))
  if (teams.length) {
    meta.team_mentions = teams.map((item) => ({
      name: item.name,
      label: item.label || item.name,
      members: Array.isArray(item.members) ? [...item.members] : []
    }))
  }
  if (images.length) meta.images = images.map((item) => ({ id: item.id, name: item.name || '', mime: item.mime || '', size: item.size || 0 }))
  if (output && (output.mode === 'kb' || output.mode === 'html')) meta.output_target = { ...output }
  return meta
}

export async function sendMessage(content, options = {}) {
  const text = (content || '').trim()
  const images = Array.isArray(options.images) ? options.images.filter((item) => item && item.id) : []
  if ((!text && !images.length) || state.busy.sending) return
  const agent = (options.agent || '').trim()
  const agents = Array.isArray(options.agents) ? options.agents : []
  const docs = Array.isArray(options.docs) ? options.docs : []
  const htmlPages = Array.isArray(options.html_pages) ? options.html_pages : []
  const skills = Array.isArray(options.skills) ? options.skills : []
  const connectors = Array.isArray(options.connectors) ? options.connectors : []
  const teams = Array.isArray(options.teams) ? options.teams : []
  const output = options.output && typeof options.output === 'object' ? options.output : {}
  // A model/thinking switch is applied through a PATCH; wait for it so the very
  // next run uses the newly selected model instead of the previous one.
  await pendingSessionPatch
  let session = currentSession.value
  if (!session) {
    session = await createSession({ kind: 'auto' })
  }
  const streamAfterId = sessionStream?.lastId ?? state.session?.last_event_id ?? 0
  const firstQuestion = !session.first_question
  state.busy.sending = true
  try {
    const result = await api.sendMessage(session.id, text, i18n.locale, { agent, agents, docs, html_pages: htmlPages, skills, connectors, teams, output, images })
    if (firstQuestion) {
      if (state.session && !state.session.first_question) {
        state.session = { ...state.session, first_question: text }
      }
      const listed = state.sessions.find((item) => item.id === session.id)
      if (listed && !listed.first_question) {
        updateSessionInList({ id: session.id, first_question: text })
      }
    }
    startSessionStream(session.id, streamAfterId)
    if (!state.messages.some((item) => item.id === result.msg_id)) {
      state.messages.push({ id: result.msg_id, role: 'user', content: text, meta: result.meta || buildMentionMeta(agent, agents, docs, skills, connectors, teams, htmlPages, output, images), created_at: new Date().toISOString() })
    }
    if (!result.appended) {
      state.session = { ...state.session, status: 'queued' }
    }
    state.scrollTick++
    return result
  } catch (error) {
    toast(error.message, 'bad')
    return null
  } finally {
    state.busy.sending = false
  }
}

export async function stopSession() {
  if (!state.currentId) return
  try {
    await api.cancel(state.currentId)
    toast(t('toast.stopRequested'), 'info')
  } catch (error) {
    toast(error.message, 'bad')
  }
}

export async function resumeSession() {
  if (!state.currentId) return
  try {
    const result = await api.resume(state.currentId)
    if (!result.resumed) toast(t('toast.nothingToResume'), 'warn')
  } catch (error) {
    toast(error.message, 'bad')
  }
}

export async function answerQuestion(answer) {
  return approveCurrent(true, String(answer ?? '').trim())
}

export async function approveCurrent(approved, reason = '') {
  const approval = activeApproval.value
  if (!approval) return false
  const approvalId = approval.approval_id
  const sessionId = approval.session_id || state.currentId
  try {
    await api.resolveApproval(approvalId, approved, reason)
  } catch (error) {
    // A 409 means another tab/device already answered. Do not keep a dead card
    // on screen; reconcile with the server instead of surfacing an error.
    if (error.code !== 409) {
      toast(error.message, 'bad')
      return false
    }
  }
  state.live.approvals = state.live.approvals.filter((item) => item.approval_id !== approvalId)
  if (state.session && (!sessionId || state.session.id === sessionId)) {
    // Unlock the composer immediately; the server flips to running right after
    // the future resolves and then streams the continuation.
    state.session = { ...state.session, pending: null, status: 'running' }
    updateSessionInList({ id: state.session.id, status: 'running', pending: null })
  }
  if (sessionId && state.currentId === sessionId) {
    // Mobile browsers suspend the SSE connection while the phone is locked or
    // the tab is backgrounded; if it was dropped while waiting, resolving the
    // approval alone would never paint the next step. Re-open the stream from
    // the last delivered event so the continuation is replayed, then refresh as
    // a fallback for the case where the run was restarted server-side.
    startSessionStream(sessionId, state.session?.last_event_id || 0)
    scheduleRefresh()
    setTimeout(() => {
      if (state.currentId === sessionId) refreshCurrent()
    }, 1200)
  }
  return true
}

export async function hideSession(id) {
  const target = id || state.currentId
  if (!target) return
  await api.hideSession(target)
  cacheDrop(target)
  dropOpenTab(target)
  await loadSessions()
  if (state.currentId !== target) return
  const openTab = state.openSessionIds.find((tabId) => state.sessions.some((item) => item.id === tabId))
  const visible = openTab || state.sessions.find((item) => !item.hidden)?.id || ''
  if (visible) await selectSession(visible)
  else clearCurrentSession()
}

export async function purgeSession(id) {
  const target = id || state.currentId
  if (!target) return
  await api.purgeSession(target)
  toast(t('toast.sessionDeleted'), 'good')
  cacheDrop(target)
  dropOpenTab(target)
  await loadSessions()
  if (state.currentId !== target) return
  const next = state.openSessionIds.find((tabId) => state.sessions.some((item) => item.id === tabId)) || ''
  if (next) await selectSession(next)
  else clearCurrentSession()
}

export async function clearMessages() {
  if (!state.currentId) return
  await api.clearSession(state.currentId)
  state.messages = []
  state.messageHasMore = false
  state.loadingOlder = false
  state.autoLoadingOlder = false
  state.artifacts = []
  state.snapshots = []
  cacheSet(state.currentId, { messages: [], messageHasMore: false, artifacts: [], snapshots: [] })
  toast(t('toast.conversationCleared'), 'good')
}

export async function purgeAllSessions() {
  const result = await api.purgeAllSessions()
  cacheClear()
  state.openSessionIds = []
  persistOpenTabs()
  clearCurrentSession()
  await loadSessions()
  toast(t('toast.allSessionsDeleted', { count: result?.purged ?? 0 }), 'good')
  return result
}

export async function renameSession(title) {
  if (!state.currentId || !title) return
  await api.patchSession(state.currentId, { title })
  state.session = { ...state.session, title }
  updateSessionInList({ id: state.currentId, title })
}

export async function patchSession(body) {
  if (!state.currentId) return
  const sessionId = state.currentId
  const prevSession = state.session && state.session.id === sessionId ? { ...state.session } : null
  const listed = state.sessions.find((item) => item.id === sessionId)
  const prevListed = listed ? { ...listed } : null
  // Reflect the selection immediately; the request is serialized so the next
  // sendMessage() can wait for it to land.
  applySessionFields(sessionId, body)
  const task = pendingSessionPatch.then(() => api.patchSession(sessionId, body))
  pendingSessionPatch = task.then(
    () => {},
    () => {}
  )
  try {
    const updated = await task
    applySessionFields(sessionId, updated)
    return updated
  } catch (error) {
    if (prevSession && state.session && state.session.id === sessionId) state.session = prevSession
    if (prevListed) updateSessionInList(prevListed)
    toast(error.message, 'bad')
    throw error
  }
}

export async function loadTree() {
  const workspace = currentSession.value?.workspace
  if (!workspace) {
    state.tree = []
    return
  }
  const result = await api.tree(workspace)
  state.tree = result.items || []
}

export async function loadChanges() {
  const workspace = currentSession.value?.workspace
  if (!workspace) {
    state.changes = []
    return
  }
  state.changes = await api.changes(workspace)
}

export async function openFile(path) {
  const workspace = currentSession.value?.workspace
  if (!workspace) return
  state.busy.loadingFile = true
  state.activeRightTab = 'files'
  try {
    state.fileContent = await api.file(workspace, path)
    state.selectedFile = path
  } catch (error) {
    toast(error.message, 'bad')
  } finally {
    state.busy.loadingFile = false
  }
}

export async function openDiff(path = '') {
  const workspace = currentSession.value?.workspace
  if (!workspace) return
  try {
    const result = await api.diff(workspace, path)
    state.diffText = result.diff || ''
    state.diffPath = path || '(all changes)'
    state.activeRightTab = 'changes'
  } catch (error) {
    toast(error.message, 'bad')
  }
}

export async function loadArtifacts() {
  if (!state.currentId) return
  state.artifacts = await api.artifacts(state.currentId)
}

export async function loadSnapshots() {
  if (!state.currentId) {
    state.snapshots = []
    return
  }
  try {
    const data = await api.snapshots(state.currentId)
    state.snapshots = data?.snapshots || []
  } catch {
    state.snapshots = []
  }
}

export async function revertStep(step = null) {
  if (!state.currentId) return
  try {
    const result = await api.revertStep(state.currentId, step)
    toast((result?.messages || []).join('; ') || t('toast.reverted', {}, '已撤销'), 'good')
    await Promise.all([loadArtifacts(), loadSnapshots()])
    return result
  } catch (error) {
    toast(error.message, 'bad')
    throw error
  }
}

export async function loadSkills() {
  state.skills = await api.skills()
  return state.skills
}

export async function saveSkill(body, originalName = '') {
  if (originalName) await api.updateSkill(originalName, body)
  else await api.createSkill(body)
  await loadSkills()
  toast(t('toast.skillSaved'), 'good')
}

export async function deleteSkill(name) {
  await api.deleteSkill(name)
  await loadSkills()
  toast(t('toast.skillDeleted'), 'good')
}

export async function uploadSkill(file) {
  const data = await api.uploadSkill(file)
  await loadSkills()
  toast(t('skills.uploaded', {}, '技能已上传'), 'good')
  return data
}

export async function toggleSkill(name, enabled) {
  const data = await api.toggleSkill(name, enabled)
  await loadSkills()
  toast(t('skills.toggled', {}, '技能状态已更新'), 'info')
  return data
}

export async function loadPlugins() {
  state.plugins = await api.plugins()
  await loadPluginContributions()
  return state.plugins
}

export function pluginReady(name) {
  const plugin = (state.plugins || []).find((item) => item.name === name)
  return !!(plugin && plugin.enabled && plugin.loaded && !plugin.error)
}

export function setPluginFocus(value) {
  state.pluginFocus = !!value
}

export async function loadPluginContributions() {
  try {
    const data = await api.pluginContributions()
    const ready = new Map(
      (state.plugins || []).map((item) => [item.name, item.enabled && item.loaded && !item.error])
    )
    state.pluginNav = (data.nav || []).filter((item) => {
      if (!item.path || item.path === '/' || !item.app) return false
      return ready.get(item.plugin) !== false
    })
  } catch {
    state.pluginNav = []
  }
  return state.pluginNav
}

export async function togglePlugin(name, enabled) {
  const result = await api.togglePlugin(name, enabled)
  await loadPlugins()
  if (name === 'user-account') await checkAuth()
  toast(result.message || t('toast.pluginSaved'), result.restart_required ? 'warn' : 'good', 7000)
  return result
}

const DEFAULT_CENTER_URL = 'https://extension.hao-yuan.net'
const LEGACY_CENTER_URLS = ['http://129.226.222.76:8042', 'http://127.0.0.1:8180', 'https://hao-yuan.conductorer.com']

function storedCenterUrl() {
  const stored = (localStorage.getItem('hy.pluginCenterUrl') || '').trim()
  if (LEGACY_CENTER_URLS.includes(stored)) {
    localStorage.setItem('hy.pluginCenterUrl', DEFAULT_CENTER_URL)
    return DEFAULT_CENTER_URL
  }
  return stored
}

export async function loadMarketplace(center = '') {
  const target = (center || storedCenterUrl() || DEFAULT_CENTER_URL).trim()
  state.market.loading = true
  try {
    const data = await api.marketplace(target)
    const resolved = data.center_url || target || ''
    if (resolved) localStorage.setItem('hy.pluginCenterUrl', resolved)
    state.market = {
      loading: false,
      online: !!data.online,
      error: data.error || '',
      centerUrl: resolved,
      plugins: data.plugins || []
    }
  } catch (error) {
    state.market = { loading: false, online: false, error: error.message, centerUrl: target, plugins: [] }
  }
  return state.market
}

export async function installPluginFromCenter(plugin) {
  const data = await api.installPlugin({ name: plugin.name, center_url: state.market.centerUrl, sha256: plugin.sha256 || '' })
  await Promise.all([loadPlugins(), loadMarketplace()])
  await checkAuth()
  toast(data.message || t('plugins.installSuccess'), 'good', 6500)
  return data
}

export async function uploadPluginPackage(file, source = 'tracked') {
  const data = await api.uploadPlugin(file, source)
  await Promise.all([loadPlugins(), loadMarketplace()])
  await checkAuth()
  toast(data.message || t('plugins.uploadSuccess'), 'good', 6500)
  return data
}

export async function movePluginSourceByName(name, source) {
  const data = await api.movePluginSource(name, source)
  await Promise.all([loadPlugins(), loadMarketplace()])
  toast(t('plugins.sourceMoved'), 'good', 6000)
  return data
}

export async function uninstallPluginByName(name, purgeData = false) {
  const data = await api.uninstallPlugin(name, purgeData)
  await Promise.all([loadPlugins(), loadMarketplace()])
  await checkAuth()
  toast(t('plugins.uninstalled'), 'info')
  return data
}

export async function loadConnectors(params = {}) {
  state.connectors.loading = true
  state.connectors.error = ''
  try {
    const data = await api.connectors(params)
    state.connectors.items = data.items || []
    state.connectors.categories = data.categories || []
  } catch (error) {
    state.connectors.error = error.message
    state.connectors.items = []
    state.connectors.categories = []
  }
  try {
    state.connectors.custom = await api.connectorsCustom()
  } catch {
    state.connectors.custom = []
  } finally {
    state.connectors.loading = false
  }
  return state.connectors
}

export async function connectConnector(name, values, mode = '') {
  const data = await api.connectConnector(name, values, mode)
  await loadConnectors()
  toast(data.message || t('connectors.connected', {}, '连接器已连接'), 'good', 6000)
  return data
}

export async function testConnector(name) {
  const data = await api.testConnector(name)
  toast(data?.message || t('connectors.testOk', {}, '连接成功'), 'good', 6000)
  return data
}

export async function toggleConnector(name, enabled) {
  const data = await api.toggleConnector(name, enabled)
  await loadConnectors()
  toast(data.message || t('connectors.toggled', {}, '连接器状态已更新'), 'good')
  return data
}

export async function disconnectConnector(name) {
  const data = await api.disconnectConnector(name)
  await loadConnectors()
  toast(data.message || t('connectors.disconnected', {}, '连接器已断开'), 'info')
  return data
}

export async function saveCustomConnector(body) {
  const data = await api.saveCustomConnector(body)
  await loadConnectors()
  toast(data.message || t('connectors.customSaved', {}, '自定义连接器已保存'), 'good')
  return data
}

export async function deleteCustomConnector(name) {
  await api.deleteCustomConnector(name)
  await loadConnectors()
  toast(t('connectors.customDeleted', {}, '自定义连接器已删除'), 'info')
}

export async function testCustomConnector(name) {
  const data = await api.testCustomConnector(name)
  toast(t('connectors.testOk', {}, '连接成功'), 'good')
  return data
}

export async function loadConnectorMarket(center = '') {
  const target = (center || localStorage.getItem('hy.pluginCenterUrl') || '').trim()
  state.connectors.market.loading = true
  try {
    const data = await api.connectorMarket(target)
    state.connectors.market = {
      loading: false,
      online: !!data.online,
      error: data.error || '',
      centerUrl: data.center_url || center,
      items: data.connectors || []
    }
  } catch (error) {
    state.connectors.market = {
      loading: false,
      online: false,
      error: error.message,
      centerUrl: center,
      items: []
    }
  }
  return state.connectors.market
}

export async function installConnectorUpdate(info) {
  const data = await api.installConnectorUpdate({
    name: info.name,
    center_url: state.connectors.market.centerUrl || '',
    sha256: info.sha256 || '',
    version: info.version || ''
  })
  await Promise.all([loadConnectors(), loadConnectorMarket(state.connectors.market.centerUrl)])
  toast(data.message || t('connectors.updateDone', {}, '连接器已更新'), 'good', 6000)
  return data
}

export async function rollbackConnector(name) {
  const data = await api.rollbackConnector(name)
  await Promise.all([loadConnectors(), loadConnectorMarket(state.connectors.market.centerUrl)])
  toast(data.message || t('connectors.rollbackDone', {}, '已回滚到内置版本'), 'info')
  return data
}

export async function uninstallConnector(name) {
  const data = await api.uninstallConnector(name)
  await Promise.all([loadConnectors(), loadConnectorMarket(state.connectors.market.centerUrl)])
  toast(data.message || t('connectors.uninstalled', {}, '连接器已删除'), 'info')
  return data
}

export async function refreshModels() {
  const [health, models] = await Promise.all([api.health(), api.models()])
  state.health = health
  state.models = models.providers || models || []
  return state.models
}

export async function loadSettings() {
  state.settings = await api.settings()
  return state.settings
}

export async function saveGate(mode, allow) {
  const result = await api.saveGate(mode, allow)
  state.settings = { ...state.settings, gate: result }
  toast(t('settings.policySaved'), 'good')
}

export async function saveDefaultWorkspace(workspace) {
  const result = await api.saveWorkspace(workspace)
  state.settings = { ...state.settings, default_workspace: result.workspace }
  toast(t('settings.workspaceSaved'), 'good')
}

export async function saveSetting(key, value) {
  await api.saveSetting(key, value)
  state.settings = { ...state.settings, [key]: value }
}

export async function loadUsage() {
  const [today, daily, byModel] = await Promise.all([api.usageToday(), api.usageDaily(14), api.usageByModel()])
  state.usageToday = today
  state.usageDaily = daily
  state.usageByModel = byModel
}

export async function loadSupervisor() {
  state.supervisor = await api.supervisorOverview()
  return state.supervisor
}

export async function supervisorAct(sessionId, action) {
  const before = state.supervisor
  if (action === 'ack' && before) {
    // Optimistic update: make the alert disappear immediately, then reconcile.
    const ackAll = sessionId === '*' || sessionId === 'all'
    const alertIds = new Set((before.alerts || []).map((item) => item.id))
    const wasAlert = ackAll ? alertIds.size > 0 : alertIds.has(sessionId)
    const alerts = ackAll ? [] : (before.alerts || []).filter((item) => item.id !== sessionId)
    state.supervisor = {
      ...before,
      alerts,
      items: (before.items || []).map((item) =>
        ackAll ? (alertIds.has(item.id) ? { ...item, acknowledged: true } : item) : (item.id === sessionId ? { ...item, acknowledged: true } : item)
      ),
      summary: {
        ...(before.summary || {}),
        alerts: alerts.length,
        acknowledged: (Number(before.summary?.acknowledged) || 0) + (ackAll ? alertIds.size : wasAlert ? 1 : 0)
      }
    }
  }
  try {
    const result = await api.supervisorAct(sessionId, action)
    const ok = !!result.ok
    const key = ok ? (action === 'ack' ? 'console.alertDismissed' : 'toast.actionDone') : 'toast.actionFailed'
    toast(t(key), ok ? 'good' : 'warn')
  } catch (error) {
    toast(error.message || t('toast.actionFailed'), 'warn')
  } finally {
    await loadSupervisor()
  }
}

export async function supervisorChat(message, chatId = '') {
  return api.supervisorChat(message, chatId)
}

export async function loadOrchestrations() {
  state.orchestrations = await api.orchestrations()
  return state.orchestrations
}

export async function loadSessionTeams(sessionId = state.currentId) {
  if (!sessionId) {
    state.sessionTeams = []
    return state.sessionTeams
  }
  try {
    state.sessionTeams = await api.orchestrations({ session_id: sessionId, include_tasks: true })
  } catch {
    state.sessionTeams = []
  }
  return state.sessionTeams
}

export async function planMultiAgent(goal, extra = {}) {
  return api.planOrchestration({ goal, ...extra })
}

export async function appendToOrchestration(orchId, instruction, taskIds = []) {
  return api.appendOrchestration(orchId, {
    instruction,
    task_ids: Array.isArray(taskIds) && taskIds.length ? taskIds : undefined
  })
}

export async function stopOrchestration(orchId) {
  const data = await api.stopOrchestration(orchId)
  await loadSessionTeams(state.currentId)
  return data
}

export async function resolveApprovalById(approvalId, approved, reason = '') {
  await api.resolveApproval(approvalId, approved, reason)
  await loadSessionTeams(state.currentId)
}

export async function createOrchestration(body) {
  const payload = {
    ...body,
    origin_session_id: body?.origin_session_id ?? state.currentId ?? ''
  }
  const data = await api.createOrchestration(payload)
  await loadOrchestrations()
  await loadSessionTeams(payload.origin_session_id)
  if (payload.origin_session_id && state.currentId === payload.origin_session_id) {
    // The orchestrator writes the goal/start notice into the origin session.
    // Refresh once so they appear even if the first live events raced the
    // session stream while the team was being created.
    await refreshCurrent().catch(() => {})
  }
  return data
}

export async function advanceOrchestration(id) {
  const data = await api.advanceOrchestration(id)
  await loadOrchestrations()
  return data
}

export async function mergeOrchestration(id) {
  const data = await api.mergeOrchestration(id)
  await loadOrchestrations()
  return data
}

export function navigateTo(sessionId) {
  state.currentId = sessionId
  localStorage.setItem(LAST_SESSION, sessionId)
  window.location.hash = `#/s/${encodeURIComponent(sessionId)}`
  selectSession(sessionId, false)
}
