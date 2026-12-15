<script setup>
import { computed, nextTick, onBeforeUnmount, onMounted, reactive, ref, watch } from 'vue'
import { Terminal } from '@xterm/xterm'
import { FitAddon } from '@xterm/addon-fit'
import { WebLinksAddon } from '@xterm/addon-web-links'
import { WebglAddon } from '@xterm/addon-webgl'
import '@xterm/xterm/css/xterm.css'
import { getAuthToken, killTerminalSession, listTerminalSessions } from '../api/client'
import { state } from '../stores/app'
import { t } from '../i18n'
import Icon from './Icon.vue'

const props = defineProps({
  height: { type: Number, default: 280 },
  width: { type: Number, default: 460 },
  placement: { type: String, default: 'bottom' },
  workspace: { type: String, default: '' },
  fullscreen: { type: Boolean, default: false },
  dockable: { type: Boolean, default: false }
})
const emit = defineEmits(['update:height', 'update:width', 'update:placement', 'close'])

const FONT_STACK = '"JetBrains Mono", "Cascadia Code", "SFMono-Regular", Consolas, "Liberation Mono", monospace'

const darkTheme = {
  background: '#0a0e16',
  foreground: '#d6dce8',
  cursor: '#8b7dff',
  cursorAccent: '#0a0e16',
  selectionBackground: 'rgba(139, 125, 255, 0.30)',
  selectionForeground: '#ffffff',
  black: '#151a24',
  red: '#f47787',
  green: '#3ad9a2',
  yellow: '#f2b968',
  blue: '#6f9bff',
  magenta: '#c08bff',
  cyan: '#3dd6f5',
  white: '#d6dce8',
  brightBlack: '#616b7f',
  brightRed: '#ff8b9a',
  brightGreen: '#5ff0bb',
  brightYellow: '#ffd08a',
  brightBlue: '#8fb3ff',
  brightMagenta: '#d6a8ff',
  brightCyan: '#6ee6ff',
  brightWhite: '#ffffff'
}

const lightTheme = {
  background: '#fbfcff',
  foreground: '#26324a',
  cursor: '#5f54e8',
  cursorAccent: '#fbfcff',
  selectionBackground: 'rgba(95, 84, 232, 0.20)',
  selectionForeground: '#0f1420',
  black: '#2a3448',
  red: '#d33a4e',
  green: '#0e9d6d',
  yellow: '#a86a10',
  blue: '#3b5bdb',
  magenta: '#8a4bd1',
  cyan: '#0e8ea8',
  white: '#e9eef7',
  brightBlack: '#8a94a8',
  brightRed: '#e65567',
  brightGreen: '#16b47e',
  brightYellow: '#c4831a',
  brightBlue: '#4f6fe8',
  brightMagenta: '#9d5fe0',
  brightCyan: '#16a6c2',
  brightWhite: '#ffffff'
}

const terminalTheme = computed(() => (state.theme === 'dark' ? darkTheme : lightTheme))

const dockStyle = computed(() => {
  const base = { '--term-bg': terminalTheme.value.background, '--term-fg': terminalTheme.value.foreground }
  if (props.fullscreen) return base
  if (maximized.value && overlayRect.value) {
    const rect = overlayRect.value
    return {
      ...base,
      position: 'fixed',
      top: `${rect.top}px`,
      left: `${rect.left}px`,
      width: `${rect.width}px`,
      height: `${rect.height}px`,
      zIndex: 75,
      borderRadius: '0'
    }
  }
  if (props.placement === 'right') return { ...base, width: `${props.width}px` }
  return { ...base, height: `${props.height}px` }
})

const tabs = reactive([])
const activeId = ref('')
const maximized = ref(false)
const dragging = ref(false)
const heightBeforeMax = ref(props.height)
const dockRef = ref(null)
const overlayRect = ref(null)
let overlayObserver = null
const surfaces = new Map()
const surfaceTick = ref(0)
const activeTab = computed(() => tabs.find((tab) => tab.id === activeId.value) || null)
const activeSurface = computed(() => {
  surfaceTick.value
  return surfaces.get(activeId.value) || null
})
const activeStatus = computed(() => activeTab.value?.status || '')
let counter = 0
let disposed = false
const TABS_KEY = 'hy.terminalTabs.v1'

function makeTabId() {
  counter += 1
  return `term-${Date.now().toString(36)}-${counter}`
}

function persistTabs() {
  try {
    localStorage.setItem(
      TABS_KEY,
      JSON.stringify({
        activeId: activeId.value,
        tabs: tabs.map((tab) => ({
          id: tab.id,
          sessionId: tab.sessionId || '',
          title: tab.title || '',
          cwd: tab.cwd || ''
        }))
      })
    )
  } catch {
    /* persistence is best-effort */
  }
}

function readPersistedTabs() {
  try {
    const raw = localStorage.getItem(TABS_KEY)
    if (raw === null) return null
    const parsed = JSON.parse(raw)
    if (!parsed || !Array.isArray(parsed.tabs)) return null
    return parsed
  } catch {
    return null
  }
}

const statusText = computed(() => {
  const status = activeStatus.value
  if (status === 'connected') return t('terminal.stateConnected')
  if (status === 'connecting') return t('terminal.stateConnecting')
  if (status === 'exited') return t('terminal.stateExited')
  if (status === 'unauthorized') return t('terminal.stateUnauthorized')
  if (status) return t('terminal.stateDisconnected')
  return t('terminal.stateIdle')
})

function tabTitle(tab, index) {
  return tab.title || t('terminal.tab', { n: index + 1 })
}

function createTerminal(size) {
  return new Terminal({
    allowProposedApi: true,
    cursorBlink: true,
    cursorStyle: 'bar',
    cursorWidth: 2,
    fontFamily: FONT_STACK,
    fontSize: 12.5,
    fontWeight: '400',
    fontWeightBold: '600',
    lineHeight: 1.28,
    letterSpacing: 0.2,
    scrollback: 20000,
    smoothScrollDuration: 0,
    macOptionIsMeta: true,
    rightClickSelectsWord: true,
    theme: terminalTheme.value,
    cols: size?.cols || 80,
    rows: size?.rows || 24
  })
}

function bindSurface(id, el) {
  if (!el) return
  const existing = surfaces.get(id)
  if (existing) {
    existing.el = el
    return
  }
  const tab = tabs.find((item) => item.id === id)
  const term = createTerminal()
  const fit = new FitAddon()
  term.loadAddon(fit)
  term.loadAddon(
    new WebLinksAddon((event, uri) => {
      event?.preventDefault?.()
      window.open(uri, '_blank', 'noopener,noreferrer')
    })
  )

  const surface = {
    id,
    el,
    term,
    fit,
    ws: null,
    status: 'connecting',
    intentionalClose: false,
    retries: 0,
    cwd: tab?.cwd || props.workspace || '',
    sessionId: tab?.sessionId || '',
    lastSeq: 0,
    resizeTimer: null,
    reconnectTimer: null,
    ro: null,
    keyHandler: null,
    viewOffset: 0,
    offsetTimer: null,
    scrollRemainder: 0,
    touch: null,
    disposers: []
  }
  surfaces.set(id, surface)
  surfaceTick.value += 1

  term.open(el)
  const coarse = typeof window.matchMedia === 'function' && window.matchMedia('(pointer: coarse)').matches
  if (!props.fullscreen && !coarse) {
    try {
      const webgl = new WebglAddon()
      webgl.onContextLoss(() => {
        try {
          webgl.dispose()
        } catch {
          /* renderer already gone */
        }
      })
      term.loadAddon(webgl)
    } catch {
      /* fall back to the DOM renderer */
    }
  }

  term.onData((data) => {
    resetViewOffset(surface, true)
    surface.scrollRemainder = 0
    sendInput(surface, data)
  })
  term.onResize(({ cols, rows }) => sendResize(surface, cols, rows, 90))
  term.attachCustomKeyEventHandler((event) => handleKey(surface, event))
  term.onScroll(() => {
    const item = tabs.find((entry) => entry.id === id)
    if (!item) return
    const buffer = term.buffer.active
    const up = buffer.viewportY < buffer.baseY
    if (item.scrolledUp !== up) item.scrolledUp = up
  })

  attachScrollControls(surface, el)

  if (typeof ResizeObserver !== 'undefined') {
    surface.ro = new ResizeObserver(() => {
      if (activeId.value === id) fitSurface(surface)
    })
    surface.ro.observe(el)
  }

  connect(surface)
  nextTick(() => {
    fitSurface(surface)
    if (activeId.value === id) term.focus()
  })
}

function handleKey(surface, event) {
  if (event.type !== 'keydown') return true
  const meta = event.metaKey || event.ctrlKey
  const key = event.key.toLowerCase()
  if (meta && !event.shiftKey && event.key === '`') {
    event.preventDefault()
    event.stopPropagation()
    window.dispatchEvent(new CustomEvent('hy:toggle-terminal'))
    return false
  }
  if (meta && key === 'end') {
    event.preventDefault()
    scrollToBottom()
    return false
  }
  if (meta && key === 'home') {
    event.preventDefault()
    surface.term.scrollToTop()
    resetViewOffset(surface, true)
    return false
  }
  if (meta && key === 'c' && event.shiftKey && surface.term.hasSelection()) {
    event.preventDefault()
    navigator.clipboard?.writeText(surface.term.getSelection()).catch(() => {})
    return false
  }
  if (meta && key === 'insert' && surface.term.hasSelection()) {
    event.preventDefault()
    navigator.clipboard?.writeText(surface.term.getSelection()).catch(() => {})
    return false
  }
  if (event.key === 'Enter' && event.shiftKey && !meta) {
    event.preventDefault()
    event.stopPropagation()
    sendInput(surface, '\n')
    return false
  }
  if ((meta && key === 'v') || (!meta && event.shiftKey && key === 'insert')) {
    event.preventDefault()
    navigator.clipboard
      ?.readText()
      .then((text) => {
        if (text) {
          surface.term.paste(text)
          surface.term.focus()
        }
      })
      .catch(() => {})
    return false
  }
  return true
}

function connect(surface) {
  if (!surface || !surfaces.has(surface.id)) return
  if (surface.ws) {
    surface.intentionalClose = true
    try {
      surface.ws.close()
    } catch {
      /* ignore */
    }
    surface.ws = null
  }
  clearTimeout(surface.reconnectTimer)
  surface.reconnectTimer = null
  surface.intentionalClose = false
  surface.status = 'connecting'
  const tab = tabs.find((item) => item.id === surface.id)
  if (tab) tab.status = 'connecting'

  const params = new URLSearchParams()
  const token = getAuthToken()
  if (token) params.set('token', token)
  if (surface.sessionId) params.set('session_id', surface.sessionId)
  else if (surface.cwd) params.set('cwd', surface.cwd)
  if (surface.lastSeq) params.set('last_seq', String(surface.lastSeq))
  const dims = surface.fit.proposeDimensions?.()
  if (dims?.cols) params.set('cols', String(dims.cols))
  if (dims?.rows) params.set('rows', String(dims.rows))

  const protocol = location.protocol === 'https:' ? 'wss' : 'ws'
  const query = params.toString()
  const url = `${protocol}://${location.host}/ws/terminal${query ? `?${query}` : ''}`

  let ws
  try {
    ws = new WebSocket(url)
  } catch {
    surface.status = 'error'
    if (tab) tab.status = 'error'
    writeNotice(surface, t('terminal.connectFailed'))
    return
  }
  surface.ws = ws

  ws.onopen = () => {
    if (surface.ws !== ws) return
    surface.retries = 0
    const proposal = surface.fit.proposeDimensions?.()
    if (proposal) sendResize(surface, proposal.cols, proposal.rows, 0)
  }
  ws.onmessage = (event) => {
    if (surface.ws !== ws) return
    let message
    try {
      message = JSON.parse(event.data)
    } catch {
      return
    }
    if (message.type === 'output') {
      if (typeof message.seq === 'number') surface.lastSeq = Math.max(surface.lastSeq || 0, message.seq)
      if (surface.viewOffset) resetViewOffset(surface, true)
      surface.term.write(message.data)
    } else if (message.type === 'ready') {
      surface.status = message.ended ? 'exited' : 'connected'
      surface.retries = 0
      if (message.truncated) surface.term.reset()
      if (tab) {
        tab.status = surface.status
        if (message.session_id) {
          surface.sessionId = message.session_id
          tab.sessionId = message.session_id
        }
        if (message.shell) tab.title = message.shell
        if (message.cwd) tab.cwd = message.cwd
      }
      persistTabs()
    } else if (message.type === 'exit') {
      surface.status = 'exited'
      if (tab) tab.status = 'exited'
      writeNotice(surface, t('terminal.exited', {}, 'Process exited'))
    } else if (message.type === 'error') {
      surface.status = 'error'
      if (tab) tab.status = 'error'
      writeNotice(surface, message.message || t('terminal.connectFailed'))
    }
  }
  ws.onclose = (event) => {
    if (surface.ws !== ws) return
    surface.ws = null
    if (surface.intentionalClose) return
    if (surface.status === 'exited') {
      if (tab) tab.status = 'exited'
      return
    }
    if (event.code === 4401) {
      surface.status = 'unauthorized'
      if (tab) tab.status = 'unauthorized'
      writeNotice(surface, t('terminal.unauthorized'))
      return
    }
    surface.status = 'disconnected'
    if (tab) tab.status = 'disconnected'
    writeNotice(surface, t('terminal.stateDisconnected'))
    scheduleReconnect(surface)
  }
  ws.onerror = () => {
    /* onclose carries the actionable state */
  }
}

function scheduleReconnect(surface) {
  if (disposed || !surfaces.has(surface.id) || surface.intentionalClose) return
  if (['exited', 'error', 'unauthorized'].includes(surface.status)) return
  clearTimeout(surface.reconnectTimer)
  const delay = Math.min(15000, 700 * Math.pow(1.7, Math.min(surface.retries, 6)))
  surface.retries += 1
  surface.reconnectTimer = setTimeout(() => {
    surface.reconnectTimer = null
    if (disposed || !surfaces.has(surface.id) || surface.ws) return
    connect(surface)
  }, delay)
}

function sendInput(surface, data) {
  if (surface.ws && surface.ws.readyState === WebSocket.OPEN) {
    surface.ws.send(JSON.stringify({ type: 'input', data }))
  }
}

function sendResize(surface, cols, rows, delay = 60) {
  if (!surface || !cols || !rows) return
  clearTimeout(surface.resizeTimer)
  surface.resizeTimer = setTimeout(() => {
    if (surface.ws && surface.ws.readyState === WebSocket.OPEN) {
      surface.ws.send(JSON.stringify({ type: 'resize', cols, rows }))
    }
  }, delay)
}

function writeNotice(surface, text) {
  if (!surface?.term) return
  surface.term.write(`\r\n\x1b[38;5;244m${text}\x1b[0m\r\n`)
}

function fitSurface(surface) {
  if (!surface || !surface.el || !surface.term) return
  if (!surface.el.offsetParent) return
  if (surface.viewOffset) resetViewOffset(surface, true)
  try {
    surface.fit.fit()
  } catch {
    /* container not measurable yet */
  }
}

function fitAll() {
  for (const surface of surfaces.values()) fitSurface(surface)
}

function cellHeight(surface) {
  const screen = surface.el?.querySelector('.xterm-screen')
  const height = screen?.clientHeight || surface.el?.clientHeight || 0
  const rows = surface.term?.rows || 1
  return height > 0 ? height / rows : 16
}

function setViewOffset(surface, value, smooth = false) {
  const limit = Math.min(180, Math.max(90, (surface.el?.clientHeight || 280) * 0.42))
  const next = Math.max(-limit, Math.min(limit, value))
  surface.viewOffset = next
  const element = surface.term?.element
  if (!element) return
  element.style.transition = smooth ? 'transform .24s cubic-bezier(.2, .8, .2, 1)' : ''
  element.style.transform = next ? `translate3d(0, ${next.toFixed(1)}px, 0)` : ''
}

function resetViewOffset(surface, smooth = true) {
  if (!surface || !surface.viewOffset) return
  clearTimeout(surface.offsetTimer)
  surface.offsetTimer = null
  setViewOffset(surface, 0, smooth)
}

function scheduleOffsetReset(surface) {
  clearTimeout(surface.offsetTimer)
  surface.offsetTimer = setTimeout(() => {
    surface.offsetTimer = null
    resetViewOffset(surface, true)
  }, 1500)
}

function scrollByPixels(surface, deltaPx) {
  if (!surface?.term) return
  const buffer = surface.term.buffer.active
  const cell = cellHeight(surface)
  if (surface.viewOffset !== 0) {
    const next = surface.viewOffset - deltaPx * 0.6
    const crossed = (surface.viewOffset < 0 && next > 0) || (surface.viewOffset > 0 && next < 0)
    if (!crossed) {
      setViewOffset(surface, next, false)
      scheduleOffsetReset(surface)
      return
    }
    resetViewOffset(surface, true)
  }
  const atBottom = buffer.viewportY >= buffer.baseY
  const atTop = buffer.viewportY <= 0
  if (deltaPx > 0 && atBottom) {
    setViewOffset(surface, -Math.min(44, Math.max(3, deltaPx * 0.6)), false)
    scheduleOffsetReset(surface)
    return
  }
  if (deltaPx < 0 && atTop) {
    setViewOffset(surface, Math.min(44, Math.max(3, -deltaPx * 0.6)), false)
    scheduleOffsetReset(surface)
    return
  }
  surface.scrollRemainder += deltaPx
  const lines = Math.trunc(surface.scrollRemainder / cell)
  if (!lines) return
  surface.scrollRemainder -= lines * cell
  surface.term.scrollLines(lines)
}

function attachScrollControls(surface, el) {
  const add = (target, type, handler, options) => {
    target.addEventListener(type, handler, options)
    surface.disposers.push(() => target.removeEventListener(type, handler, options))
  }
  surface.wheelHandler = (event) => {
    if (event.ctrlKey || event.metaKey || !event.deltaY) return
    event.preventDefault()
    event.stopPropagation()
    scrollByPixels(surface, event.deltaY)
  }
  add(el, 'wheel', surface.wheelHandler, { passive: false, capture: true })

  surface.touchStart = (event) => {
    if (event.touches.length !== 1) {
      surface.touch = null
      return
    }
    const touch = event.touches[0]
    surface.touch = { startX: touch.clientX, startY: touch.clientY, lastY: touch.clientY, moved: false }
  }
  surface.touchMove = (event) => {
    const state = surface.touch
    if (!state || event.touches.length !== 1) return
    const touch = event.touches[0]
    const dx = touch.clientX - state.startX
    const dy = touch.clientY - state.startY
    if (!state.moved) {
      if (Math.abs(dy) < 5) return
      if (Math.abs(dx) > Math.abs(dy)) {
        surface.touch = null
        return
      }
      state.moved = true
    }
    event.preventDefault()
    event.stopPropagation()
    const step = touch.clientY - state.lastY
    state.lastY = touch.clientY
    scrollByPixels(surface, -step)
  }
  surface.touchEnd = (event) => {
    const state = surface.touch
    surface.touch = null
    if (state?.moved) {
      event.preventDefault()
      scheduleOffsetReset(surface)
    }
  }
  add(el, 'touchstart', surface.touchStart, { passive: true })
  add(el, 'touchmove', surface.touchMove, { passive: false })
  add(el, 'touchend', surface.touchEnd)
  add(el, 'touchcancel', surface.touchEnd)
}

function scrollToBottom() {
  const surface = activeSurface.value
  if (!surface) return
  surface.scrollRemainder = 0
  surface.term.scrollToBottom()
  resetViewOffset(surface, true)
  if (activeTab.value) activeTab.value.scrolledUp = false
}

function addTab(activate = true, options = {}) {
  const tab = {
    id: options.id || makeTabId(),
    sessionId: options.sessionId || '',
    title: options.title || '',
    cwd: options.cwd !== undefined ? options.cwd : (props.workspace || ''),
    status: options.status || 'connecting',
    scrolledUp: false
  }
  tabs.push(tab)
  if (activate) {
    activeId.value = tab.id
    nextTick(() => {
      const surface = surfaces.get(tab.id)
      fitSurface(surface)
      surface?.term.focus()
    })
  }
  persistTabs()
  return tab.id
}

function activateTab(id) {
  activeId.value = id
  persistTabs()
  const surface = surfaces.get(id)
  if (surface) resetViewOffset(surface, true)
  nextTick(() => {
    fitSurface(surfaces.get(id))
    surfaces.get(id)?.term.focus()
  })
}

function destroySurface(id) {
  const surface = surfaces.get(id)
  if (!surface) return
  surfaces.delete(id)
  surfaceTick.value += 1
  surface.intentionalClose = true
  clearTimeout(surface.resizeTimer)
  clearTimeout(surface.reconnectTimer)
  clearTimeout(surface.offsetTimer)
  for (const dispose of surface.disposers || []) {
    try {
      dispose()
    } catch {
      /* ignore */
    }
  }
  try {
    surface.ws?.close()
  } catch {
    /* ignore */
  }
  try {
    surface.ro?.disconnect()
  } catch {
    /* ignore */
  }
  try {
    surface.term.dispose()
  } catch {
    /* ignore */
  }
}

function closeTab(id, event) {
  event?.stopPropagation()
  const index = tabs.findIndex((tab) => tab.id === id)
  const tab = index >= 0 ? tabs[index] : null
  if (tab?.sessionId) killTerminalSession(tab.sessionId).catch(() => {})
  destroySurface(id)
  if (index >= 0) tabs.splice(index, 1)
  if (activeId.value === id) {
    const next = tabs[Math.max(0, index - 1)] || tabs[0]
    activeId.value = next?.id || ''
    if (next) nextTick(() => activateTab(next.id))
  }
  persistTabs()
}

function clearActive() {
  const surface = activeSurface.value
  if (!surface) return
  if (surface.ws && surface.ws.readyState === WebSocket.OPEN) sendInput(surface, '\x0c')
  else surface.term.clear()
  surface.term.focus()
}

function reconnectActive() {
  const surface = activeSurface.value
  if (!surface) return
  const tab = activeTab.value
  if (['exited', 'error'].includes(surface.status)) {
    if (tab?.sessionId) killTerminalSession(tab.sessionId).catch(() => {})
    surface.sessionId = ''
    surface.lastSeq = 0
    surface.term.reset()
    if (tab) tab.sessionId = ''
  }
  writeNotice(surface, t('terminal.reconnect'))
  connect(surface)
  surface.term.focus()
}

function measureOverlay() {
  const main = dockRef.value?.closest('.main') || document.querySelector('.main')
  const rect = main?.getBoundingClientRect()
  if (rect && rect.width > 0 && rect.height > 0) {
    overlayRect.value = { top: rect.top, left: rect.left, width: rect.width, height: rect.height }
  } else {
    overlayRect.value = { top: 0, left: 0, width: window.innerWidth, height: window.innerHeight }
  }
}

function stopOverlayObserver() {
  try {
    overlayObserver?.disconnect()
  } catch {
    /* ignore */
  }
  overlayObserver = null
}

function startOverlayObserver() {
  stopOverlayObserver()
  const main = dockRef.value?.closest('.main') || document.querySelector('.main')
  if (!main || typeof ResizeObserver === 'undefined') return
  overlayObserver = new ResizeObserver(() => {
    if (!maximized.value) return
    measureOverlay()
    nextTick(() => setTimeout(fitAll, 30))
  })
  overlayObserver.observe(main)
}

function onOverlayResize() {
  if (!maximized.value) return
  measureOverlay()
  setTimeout(fitAll, 30)
}

function toggleMaximize() {
  if (!maximized.value) {
    heightBeforeMax.value = props.height
    maximized.value = true
    measureOverlay()
    startOverlayObserver()
    nextTick(() => setTimeout(fitAll, 60))
  } else {
    maximized.value = false
    stopOverlayObserver()
    overlayRect.value = null
    emit('update:height', heightBeforeMax.value)
    nextTick(() => setTimeout(fitAll, 60))
  }
}

function startDrag(event) {
  if (maximized.value) maximized.value = false
  const vertical = props.placement === 'right'
  const startX = event.clientX
  const startY = event.clientY
  const startWidth = props.width
  const startHeight = props.height
  dragging.value = true
  let frame = 0
  function move(moveEvent) {
    if (vertical) {
      const maxWidth = Math.max(320, window.innerWidth - 320)
      const next = Math.max(280, Math.min(maxWidth, startWidth + (startX - moveEvent.clientX)))
      if (frame) cancelAnimationFrame(frame)
      frame = requestAnimationFrame(() => emit('update:width', Math.round(next)))
      return
    }
    const next = Math.max(140, Math.min(window.innerHeight - 150, startHeight + (startY - moveEvent.clientY)))
    if (frame) cancelAnimationFrame(frame)
    frame = requestAnimationFrame(() => emit('update:height', Math.round(next)))
  }
  function up() {
    if (frame) cancelAnimationFrame(frame)
    dragging.value = false
    window.removeEventListener('mousemove', move)
    window.removeEventListener('mouseup', up)
    setTimeout(fitAll, 20)
  }
  window.addEventListener('mousemove', move)
  window.addEventListener('mouseup', up)
}

function togglePlacement() {
  emit('update:placement', props.placement === 'right' ? 'bottom' : 'right')
}

watch(
  () => state.theme,
  () => {
    for (const surface of surfaces.values()) {
      surface.term.options.theme = terminalTheme.value
    }
  }
)

watch(
  () => props.height,
  () => nextTick(() => setTimeout(fitAll, 30))
)

watch(
  () => props.width,
  () => nextTick(() => setTimeout(fitAll, 30))
)

watch(
  () => props.placement,
  () => nextTick(() => setTimeout(fitAll, 80))
)

async function restoreFromServer() {
  let sessions = []
  try {
    const data = await listTerminalSessions()
    sessions = Array.isArray(data?.sessions) ? data.sessions : []
  } catch {
    sessions = []
  }
  if (disposed) return
  if (!tabs.length && sessions.length) {
    for (const item of sessions.slice(0, 16)) {
      addTab(false, {
        sessionId: item.id,
        title: item.title,
        cwd: item.cwd,
        status: item.ended ? 'exited' : 'connecting'
      })
    }
    const first = tabs[0]?.id
    if (first) {
      activeId.value = first
      nextTick(() => activateTab(first))
    }
    return
  }
  if (!tabs.length) addTab()
}

function initTabs() {
  const stored = readPersistedTabs()
  if (stored && stored.tabs.length) {
    for (const item of stored.tabs) {
      addTab(false, {
        id: item.id,
        sessionId: item.sessionId,
        title: item.title,
        cwd: item.cwd,
        status: 'connecting'
      })
    }
    const wanted = stored.activeId && tabs.some((tab) => tab.id === stored.activeId) ? stored.activeId : tabs[0].id
    activeId.value = wanted
    nextTick(() => activateTab(wanted))
    return
  }
  if (stored && stored.tabs.length === 0) return
  restoreFromServer()
}

onMounted(() => {
  initTabs()
  window.addEventListener('resize', onOverlayResize)
})

onBeforeUnmount(() => {
  disposed = true
  window.removeEventListener('resize', onOverlayResize)
  stopOverlayObserver()
  for (const id of [...surfaces.keys()]) destroySurface(id)
})
</script>

<template>
  <Teleport to="body" :disabled="!maximized">
    <section
      ref="dockRef"
      class="term-dock"
      :class="[placement, { dragging, maximized, fullscreen }]"
      :style="dockStyle"
    >
    <div
      v-if="!fullscreen && !maximized"
      class="term-resize"
      :class="placement"
      role="separator"
      :aria-orientation="placement === 'right' ? 'vertical' : 'horizontal'"
      @mousedown.prevent="startDrag"
    >
      <span class="term-grip" />
    </div>

    <header class="term-head">
      <div class="term-tabs" role="tablist">
        <div
          v-for="(tab, index) in tabs"
          :key="tab.id"
          class="term-tab"
          :class="[tab.status, { active: tab.id === activeId }]"
          role="tab"
          tabindex="0"
          :aria-selected="tab.id === activeId"
          :title="tab.cwd || tabTitle(tab, index)"
          @click="activateTab(tab.id)"
          @keydown.enter.prevent="activateTab(tab.id)"
          @keydown.space.prevent="activateTab(tab.id)"
        >
          <span class="term-dot" />
          <span class="term-tab-label truncate">{{ tabTitle(tab, index) }}</span>
          <button
            type="button"
            class="term-tab-close"
            :title="t('terminal.closeTab')"
            :aria-label="t('terminal.closeTab')"
            @click="closeTab(tab.id, $event)"
          >
            <Icon name="close" :size="10" />
          </button>
        </div>
        <button type="button" class="term-new" :title="`${t('terminal.new')} (Ctrl + Shift + \`)`" @click="addTab()">
          <Icon name="plus" :size="13" />
        </button>
      </div>

      <div class="term-actions">
        <span v-if="!fullscreen" class="term-persist" :title="t('terminal.persistHint')">{{ t('terminal.persistBadge') }}</span>
        <span class="term-state" :class="activeStatus">
          <span class="term-state-dot" />
          <span class="term-state-text">{{ statusText }}</span>
        </span>
        <button type="button" class="term-btn" :title="t('terminal.clear')" :disabled="!activeSurface" @click="clearActive">
          <Icon name="trash" :size="14" />
        </button>
        <button type="button" class="term-btn" :title="t('terminal.reconnect')" :disabled="!activeSurface" @click="reconnectActive">
          <Icon name="refresh" :size="14" />
        </button>
        <button
          v-if="dockable && !fullscreen && !maximized"
          type="button"
          class="term-btn"
          :title="placement === 'right' ? t('terminal.dockBottom') : t('terminal.dockRight')"
          :aria-label="placement === 'right' ? t('terminal.dockBottom') : t('terminal.dockRight')"
          @click="togglePlacement"
        >
          <Icon :name="placement === 'right' ? 'dock-bottom' : 'dock-right'" :size="14" />
        </button>
        <button
          v-if="!fullscreen"
          type="button"
          class="term-btn"
          :title="maximized ? t('terminal.restore') : t('terminal.maximize')"
          @click="toggleMaximize"
        >
          <Icon :name="maximized ? 'minimize' : 'maximize'" :size="14" />
        </button>
        <button type="button" class="term-btn term-close" :title="t('terminal.closePanel')" @click="emit('close')">
          <Icon name="close" :size="15" />
        </button>
      </div>
    </header>

    <div class="term-body">
      <div v-if="!tabs.length" class="term-empty">
        <span class="term-empty-icon"><Icon name="terminal" :size="22" /></span>
        <b>{{ t('terminal.emptyTitle') }}</b>
        <p>{{ t('terminal.emptyDesc') }}</p>
        <button type="button" class="btn primary sm" @click="addTab()">
          <Icon name="plus" :size="14" /> {{ t('terminal.emptyNew') }}
        </button>
        <span class="term-kbd-hint">{{ t('terminal.hintToggle') }}</span>
      </div>
      <div
        v-for="tab in tabs"
        v-show="tab.id === activeId"
        :key="tab.id"
        :ref="(el) => bindSurface(tab.id, el)"
        class="term-host"
        :style="{ background: terminalTheme.background }"
      />
      <button
        v-if="activeTab?.scrolledUp"
        type="button"
        class="term-jump-bottom"
        :title="t('terminal.toBottom')"
        @click="scrollToBottom"
      >
        <Icon name="chevron-down" :size="13" />
        <span>{{ t('terminal.toBottom') }}</span>
      </button>
    </div>
    </section>
  </Teleport>
</template>

<style scoped>
.term-dock {
  position: relative;
  flex: 0 0 auto;
  display: flex;
  flex-direction: column;
  min-height: 0;
  border-top: 1px solid var(--line-strong);
  background: var(--surface);
  box-shadow: 0 -18px 44px color-mix(in srgb, #000 12%, transparent);
  animation: term-in .22s var(--ease);
  z-index: 6;
}
.term-dock::before {
  content: "";
  position: absolute;
  top: -1px;
  left: 0;
  right: 0;
  height: 1px;
  background: linear-gradient(90deg, transparent, color-mix(in srgb, var(--brand) 70%, transparent), color-mix(in srgb, var(--brand-2) 60%, transparent), transparent);
  opacity: .8;
  pointer-events: none;
}
@keyframes term-in {
  from { transform: translateY(14px); opacity: 0; }
  to { transform: translateY(0); opacity: 1; }
}
.term-dock.right {
  height: 100%;
  min-width: 0;
  border-top: 0;
  border-left: 1px solid var(--line-strong);
  box-shadow: -18px 0 44px color-mix(in srgb, #000 12%, transparent);
  animation: term-in-right .22s var(--ease);
}
.term-dock.right::before {
  top: 0;
  bottom: 0;
  left: -1px;
  right: auto;
  width: 1px;
  height: auto;
  background: linear-gradient(180deg, transparent, color-mix(in srgb, var(--brand) 70%, transparent), color-mix(in srgb, var(--brand-2) 60%, transparent), transparent);
}
@keyframes term-in-right {
  from { transform: translateX(18px); opacity: 0; }
  to { transform: translateX(0); opacity: 1; }
}
.term-dock.dragging { user-select: none; }
.term-dock.maximized {
  flex: 0 0 auto;
  border-top: 0;
  border-radius: 0;
  box-shadow: 0 24px 80px color-mix(in srgb, #000 28%, transparent);
  animation: none;
}
.term-dock.fullscreen {
  flex: 1 1 auto;
  min-height: 0;
  height: auto;
  border-top: 0;
  box-shadow: none;
  animation: none;
}
.term-dock.fullscreen .term-body::after { opacity: .32; }
.term-dock.fullscreen .term-host { padding: 6px 8px calc(6px + env(safe-area-inset-bottom, 0px)); }
.term-resize {
  position: absolute;
  top: -4px;
  left: 0;
  right: 0;
  height: 8px;
  cursor: row-resize;
  display: grid;
  place-items: center;
  z-index: 7;
}
.term-grip {
  width: 46px;
  height: 3px;
  border-radius: 999px;
  background: color-mix(in srgb, var(--line-strong) 88%, transparent);
  transition: background .16s var(--ease), width .16s var(--ease);
}
.term-resize:hover .term-grip { width: 66px; background: var(--brand); }
.term-resize.right {
  top: 0;
  bottom: 0;
  left: -4px;
  right: auto;
  width: 8px;
  height: auto;
  cursor: col-resize;
}
.term-dock.right .term-grip { width: 3px; height: 46px; }
.term-dock.right .term-resize:hover .term-grip { width: 3px; height: 66px; }

.term-head {
  flex: 0 0 auto;
  height: 38px;
  display: flex;
  align-items: center;
  gap: 10px;
  padding: 0 8px 0 10px;
  border-bottom: 1px solid var(--line);
  background:
    linear-gradient(180deg, color-mix(in srgb, var(--surface-2) 88%, transparent), color-mix(in srgb, var(--surface) 96%, transparent));
  backdrop-filter: blur(12px);
}
.term-tabs {
  flex: 1;
  min-width: 0;
  display: flex;
  align-items: center;
  gap: 4px;
  overflow-x: auto;
  overflow-y: hidden;
  scrollbar-width: none;
}
.term-tabs::-webkit-scrollbar { height: 0; }
.term-tab {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  flex: 0 0 auto;
  max-width: 210px;
  height: 26px;
  padding: 0 6px 0 9px;
  border-radius: 8px;
  border: 1px solid transparent;
  color: var(--muted);
  font-size: 11.5px;
  cursor: pointer;
  transition: background .15s var(--ease), border-color .15s var(--ease), color .15s var(--ease);
}
.term-tab:hover { background: color-mix(in srgb, var(--surface-3) 70%, transparent); color: var(--ink-2); }
.term-tab.active {
  background: var(--surface);
  border-color: var(--line-strong);
  color: var(--ink);
  box-shadow: 0 1px 0 color-mix(in srgb, #fff 6%, transparent) inset, 0 4px 14px color-mix(in srgb, #000 10%, transparent);
}
.term-tab:focus-visible { outline: 2px solid var(--brand); outline-offset: 1px; }
.term-tab-label { max-width: 150px; }
.term-dot {
  width: 6px;
  height: 6px;
  flex: 0 0 6px;
  border-radius: 50%;
  background: var(--faint);
}
.term-tab.connected .term-dot { background: var(--good); box-shadow: 0 0 0 3px color-mix(in srgb, var(--good) 16%, transparent); }
.term-tab.connecting .term-dot { background: var(--warn); animation: term-pulse 1.1s ease-in-out infinite; }
.term-tab.disconnected .term-dot,
.term-tab.error .term-dot,
.term-tab.unauthorized .term-dot { background: var(--bad); box-shadow: 0 0 0 3px color-mix(in srgb, var(--bad) 16%, transparent); }
.term-tab.exited .term-dot { background: var(--faint); }
@keyframes term-pulse {
  0%, 100% { opacity: .45; }
  50% { opacity: 1; }
}
.term-tab-close {
  display: inline-grid;
  place-items: center;
  width: 16px;
  height: 16px;
  padding: 0;
  border: 0;
  border-radius: 5px;
  background: transparent;
  color: var(--faint);
  cursor: pointer;
  opacity: 0;
  transition: opacity .14s var(--ease), background .14s var(--ease), color .14s var(--ease);
}
.term-tab:hover .term-tab-close,
.term-tab.active .term-tab-close { opacity: .8; }
.term-tab-close:hover { background: color-mix(in srgb, var(--bad) 14%, transparent); color: var(--bad); opacity: 1; }
.term-new {
  flex: 0 0 auto;
  display: inline-grid;
  place-items: center;
  width: 24px;
  height: 24px;
  padding: 0;
  border-radius: 7px;
  border: 1px dashed var(--line-strong);
  background: transparent;
  color: var(--muted);
  cursor: pointer;
  transition: color .15s var(--ease), border-color .15s var(--ease), background .15s var(--ease);
}
.term-new:hover { color: var(--brand); border-color: var(--brand-line); background: var(--brand-soft); }

.term-actions { flex: 0 0 auto; display: flex; align-items: center; gap: 3px; }
.term-dock.right .term-persist { display: none; }
.term-persist {
  display: inline-flex;
  align-items: center;
  height: 20px;
  padding: 0 7px;
  margin-right: 2px;
  border-radius: 999px;
  border: 1px dashed color-mix(in srgb, var(--brand) 40%, var(--line));
  background: color-mix(in srgb, var(--brand) 8%, transparent);
  color: color-mix(in srgb, var(--brand) 82%, var(--muted));
  font-size: 9.5px;
  font-weight: 600;
  letter-spacing: .02em;
  white-space: nowrap;
}
.term-state {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  height: 22px;
  padding: 0 8px;
  margin-right: 3px;
  border-radius: 999px;
  border: 1px solid var(--line);
  background: var(--surface-2);
  color: var(--muted);
  font-size: 10px;
  letter-spacing: .01em;
  white-space: nowrap;
}
.term-state-dot { width: 5px; height: 5px; border-radius: 50%; background: var(--faint); }
.term-state.connected { color: var(--good); border-color: color-mix(in srgb, var(--good) 30%, var(--line)); }
.term-state.connected .term-state-dot { background: var(--good); }
.term-state.connecting { color: var(--warn); }
.term-state.connecting .term-state-dot { background: var(--warn); animation: term-pulse 1.1s ease-in-out infinite; }
.term-state.disconnected,
.term-state.error,
.term-state.unauthorized { color: var(--bad); border-color: color-mix(in srgb, var(--bad) 30%, var(--line)); }
.term-state.disconnected .term-state-dot,
.term-state.error .term-state-dot,
.term-state.unauthorized .term-state-dot { background: var(--bad); }
.term-state.exited .term-state-dot { background: var(--faint); }
.term-btn {
  display: inline-grid;
  place-items: center;
  width: 28px;
  height: 28px;
  padding: 0;
  border: 1px solid transparent;
  border-radius: 8px;
  background: transparent;
  color: var(--muted);
  cursor: pointer;
  transition: color .14s var(--ease), background .14s var(--ease), border-color .14s var(--ease);
}
.term-btn:hover:not(:disabled) { color: var(--ink); background: var(--surface-3); border-color: var(--line); }
.term-btn:disabled { opacity: .38; cursor: default; }
.term-close:hover { color: var(--bad); background: color-mix(in srgb, var(--bad) 12%, transparent); border-color: transparent; }

.term-body {
  position: relative;
  flex: 1;
  min-height: 0;
  background: var(--term-bg);
  overflow: hidden;
}
.term-body::after {
  content: "";
  position: absolute;
  inset: 0 0 auto 0;
  height: 18px;
  pointer-events: none;
  background: linear-gradient(180deg, color-mix(in srgb, #000 22%, transparent), transparent);
  opacity: .5;
}
.term-host {
  position: absolute;
  inset: 0;
  padding: 7px 10px 4px;
  overflow: hidden;
  touch-action: none;
  overscroll-behavior: contain;
}
.term-host :deep(.xterm) { height: 100%; will-change: transform; }
.term-jump-bottom {
  position: absolute;
  left: 14px;
  bottom: 12px;
  z-index: 9;
  display: inline-flex;
  align-items: center;
  gap: 5px;
  height: 28px;
  padding: 0 11px 0 9px;
  border-radius: 999px;
  border: 1px solid var(--line-strong);
  background: color-mix(in srgb, var(--surface) 86%, transparent);
  color: var(--ink-2);
  font-size: 11px;
  font-weight: 600;
  box-shadow: 0 8px 22px color-mix(in srgb, #000 18%, transparent);
  backdrop-filter: blur(12px);
  cursor: pointer;
  animation: term-fade-in .18s var(--ease);
  transition: color .14s var(--ease), border-color .14s var(--ease), background .14s var(--ease);
}
.term-jump-bottom:hover { color: var(--brand); border-color: var(--brand-line); background: var(--surface); }
.term-dock.fullscreen .term-jump-bottom { bottom: calc(14px + env(safe-area-inset-bottom, 0px)); }
@keyframes term-fade-in {
  from { opacity: 0; transform: translateY(4px); }
  to { opacity: 1; transform: none; }
}
.term-host :deep(.xterm-viewport) {
  scrollbar-width: thin;
  background: transparent !important;
}
.term-host :deep(.xterm-viewport::-webkit-scrollbar) { width: 10px; }
.term-host :deep(.xterm-viewport::-webkit-scrollbar-thumb) {
  background: color-mix(in srgb, var(--line-strong) 70%, transparent);
  border-radius: 99px;
  border: 2px solid transparent;
  background-clip: content-box;
}

.term-empty {
  position: absolute;
  inset: 0;
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  gap: 9px;
  text-align: center;
  color: var(--muted);
  background:
    radial-gradient(560px 200px at 50% 0%, color-mix(in srgb, var(--brand) 8%, transparent), transparent 70%),
    var(--term-bg);
}
.term-empty-icon {
  display: grid;
  place-items: center;
  width: 46px;
  height: 46px;
  border-radius: 14px;
  color: var(--brand);
  background: var(--brand-soft);
  border: 1px solid var(--brand-line);
  box-shadow: 0 12px 30px color-mix(in srgb, var(--brand) 18%, transparent);
}
.term-empty b { font-size: 14px; color: var(--ink); letter-spacing: -.01em; }
.term-empty p { margin: 0 0 2px; max-width: 360px; font-size: 12px; line-height: 1.6; }
.term-kbd-hint { margin-top: 3px; font-size: 10.5px; color: var(--faint); letter-spacing: .02em; }

@media (max-width: 640px) {
  .term-state-text { display: none; }
  .term-persist { display: none; }
  .term-tab { max-width: 150px; }
  .term-tab-label { max-width: 96px; }
  .term-head { padding: 0 6px 0 8px; }
  .term-host { padding: 5px 7px 4px; }
}
</style>
