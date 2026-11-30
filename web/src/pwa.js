import { computed, reactive } from 'vue'

const INSTALLED_KEY = 'hy.pwa.installed'
const STANDALONE_MEDIA = '(display-mode: standalone)'

function readInstalledFlag() {
  try {
    return localStorage.getItem(INSTALLED_KEY) === '1'
  } catch {
    return false
  }
}

function writeInstalledFlag(value) {
  try {
    if (value) localStorage.setItem(INSTALLED_KEY, '1')
    else localStorage.removeItem(INSTALLED_KEY)
  } catch {
    /* storage is best-effort */
  }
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
  standalone: isStandalone(),
  canPrompt: false
})

let deferredPrompt = null
let initialized = false

function markInstalled() {
  pwa.installed = true
  pwa.canPrompt = false
  deferredPrompt = null
  writeInstalledFlag(true)
}

export function initPwa() {
  if (initialized || typeof window === 'undefined') return
  initialized = true

  window.addEventListener('beforeinstallprompt', (event) => {
    event.preventDefault()
    deferredPrompt = event
    // A live prompt means the app is not currently installed.
    writeInstalledFlag(false)
    pwa.installed = false
    pwa.canPrompt = true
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

  if (typeof navigator.getInstalledRelatedApps === 'function') {
    navigator
      .getInstalledRelatedApps()
      .then((apps) => {
        if (Array.isArray(apps) && apps.length) markInstalled()
      })
      .catch(() => undefined)
  }
}

// Keep the install entry visible on the mobile web page even after the app has
// been installed, because the user may uninstall it later. It is only hidden
// inside the installed standalone app itself (where installing makes no sense).
export const showPwaInstall = computed(() => pwa.mobile && !pwa.standalone)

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
