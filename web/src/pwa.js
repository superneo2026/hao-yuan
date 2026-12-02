import { computed, reactive } from 'vue'

const INSTALLED_KEY = 'hy.pwa.installed'
const GUIDED_KEY = 'hy.pwa.guided'
const STANDALONE_MEDIA = '(display-mode: standalone)'

function readFlag(key) {
  try {
    return localStorage.getItem(key) === '1'
  } catch {
    return false
  }
}

function writeFlag(key, value) {
  try {
    if (value) localStorage.setItem(key, '1')
    else localStorage.removeItem(key)
  } catch {
    /* storage is best-effort */
  }
}

function readInstalledFlag() {
  return readFlag(INSTALLED_KEY)
}

function writeInstalledFlag(value) {
  writeFlag(INSTALLED_KEY, value)
}

function readGuidedFlag() {
  return readFlag(GUIDED_KEY)
}

function writeGuidedFlag(value) {
  writeFlag(GUIDED_KEY, value)
}

function isStandalone() {
  try {
    return window.matchMedia(STANDALONE_MEDIA).matches || window.navigator.standalone === true
  } catch {
    return false
  }
}

function isIosDevice() {
  const ua = navigator.userAgent || ''
  if (/iPhone|iPad|iPod/i.test(ua)) return true
  // iPadOS 13+ reports itself as desktop macOS but exposes multi-touch.
  return /Macintosh/i.test(ua) && navigator.maxTouchPoints > 1
}

function detectMobile() {
  const ua = navigator.userAgent || ''
  if (/Android|webOS|iPhone|iPad|iPod|BlackBerry|IEMobile|Opera Mini|Mobile|HarmonyOS|Windows Phone/i.test(ua)) {
    return true
  }
  if (isIosDevice()) return true
  try {
    return window.matchMedia('(max-width: 820px)').matches && window.matchMedia('(pointer: coarse)').matches
  } catch {
    return false
  }
}

export const pwa = reactive({
  mobile: detectMobile(),
  ios: isIosDevice(),
  installed: readInstalledFlag() || isStandalone(),
  guided: readGuidedFlag(),
  standalone: isStandalone(),
  canPrompt: false
})

let deferredPrompt = null
let initialized = false

function markInstalled() {
  pwa.installed = true
  pwa.canPrompt = false
  pwa.guided = false
  deferredPrompt = null
  writeInstalledFlag(true)
  writeGuidedFlag(false)
}

export function markInstallGuided() {
  pwa.guided = true
  writeGuidedFlag(true)
}

async function hasInstalledRelatedApp() {
  if (typeof navigator.getInstalledRelatedApps !== 'function') return null
  try {
    const apps = await navigator.getInstalledRelatedApps()
    return Array.isArray(apps) && apps.length > 0
  } catch {
    return null
  }
}

// Reconcile the locally remembered install state with what the platform
// actually reports. Android Chrome can tell us whether this exact PWA (manifest
// id "/") is installed; once it is, the install entry must disappear so tapping
// it can never create a second home-screen copy.
export async function refreshInstalledState() {
  if (typeof window === 'undefined') return pwa.installed
  if (isStandalone()) {
    markInstalled()
    return true
  }
  const related = await hasInstalledRelatedApp()
  if (related === true) {
    markInstalled()
    return true
  }
  // A live install prompt is proof that the browser no longer sees an installed
  // copy (e.g. the user uninstalled it). Only then drop the remembered flag.
  if (related === false && pwa.canPrompt) {
    pwa.installed = false
    writeInstalledFlag(false)
  }
  return pwa.installed
}

function refreshOnVisible() {
  refreshInstalledState().catch(() => undefined)
}

export function initPwa() {
  if (initialized || typeof window === 'undefined') return
  initialized = true

  window.addEventListener('beforeinstallprompt', (event) => {
    event.preventDefault()
    deferredPrompt = event
    pwa.canPrompt = true
    // A fresh native prompt means installation is actionable again; drop the
    // "already guided" marker, then let the platform tell us if it is really
    // installed (some browsers fire this even after a previous install).
    pwa.guided = false
    writeGuidedFlag(false)
    refreshOnVisible()
  })

  window.addEventListener('appinstalled', markInstalled)

  window.addEventListener('resize', () => {
    pwa.mobile = detectMobile()
  })

  try {
    const media = window.matchMedia(STANDALONE_MEDIA)
    const onChange = () => {
      pwa.standalone = isStandalone()
      if (pwa.standalone) markInstalled()
    }
    if (media.addEventListener) media.addEventListener('change', onChange)
    else if (media.addListener) media.addListener(onChange)
  } catch {
    /* matchMedia is best-effort */
  }

  document.addEventListener('visibilitychange', () => {
    if (!document.hidden) refreshOnVisible()
  })
  window.addEventListener('pageshow', refreshOnVisible)
  window.addEventListener('focus', refreshOnVisible)
  refreshOnVisible()
}

// The install entry always stays visible on mobile. Install state is only
// checked when the user actually taps it, so a failed/skipped install (or a
// stale localStorage flag) can never make the entry disappear on refresh.
export const showPwaInstall = computed(() => pwa.mobile)

// Live install check used at tap time. Intentionally ignores the remembered
// localStorage flag: a previous failed attempt must not block re-installing,
// while a genuinely installed app (standalone or reported by the platform)
// prevents creating a duplicate home-screen copy.
export async function detectInstalledNow() {
  if (isStandalone()) return true
  const related = await hasInstalledRelatedApp()
  return related === true
}

// Returns 'installed' | 'accepted' | 'dismissed' | 'unavailable'. Callers
// should show the manual guide when the result is 'unavailable'.
export async function requestPwaInstall() {
  if (await detectInstalledNow()) return 'installed'
  if (!deferredPrompt) {
    pwa.canPrompt = false
    return 'unavailable'
  }
  return triggerPwaInstall()
}

export async function triggerPwaInstall() {
  if (!deferredPrompt) return 'unavailable'
  const promptEvent = deferredPrompt
  deferredPrompt = null
  pwa.canPrompt = false
  try {
    promptEvent.prompt()
    const choice = await promptEvent.userChoice
    if (choice && choice.outcome === 'accepted') {
      markInstalled()
      return 'accepted'
    }
    return 'dismissed'
  } catch {
    return 'unavailable'
  }
}
