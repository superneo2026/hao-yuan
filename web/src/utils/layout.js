const LAYOUT_KEY = 'hy.layout.v2'

function safeGet(key) {
  try {
    return localStorage.getItem(key)
  } catch {
    return null
  }
}

function safeSet(key, value) {
  try {
    localStorage.setItem(key, value)
  } catch {
    /* storage is best-effort */
  }
}

export function getLayoutPref() {
  const value = safeGet(LAYOUT_KEY)
  if (value === 'mobile' || value === 'desktop' || value === 'auto') return value
  return 'auto'
}

export function setLayoutPref(value) {
  if (value !== 'mobile' && value !== 'desktop' && value !== 'auto') return
  safeSet(LAYOUT_KEY, value)
}

export function isStandaloneApp() {
  try {
    return window.matchMedia('(display-mode: standalone)').matches || window.navigator.standalone === true
  } catch {
    return false
  }
}

export function isMobileDevice() {
  const ua = navigator.userAgent || ''
  if (/Android|webOS|iPhone|iPad|iPod|BlackBerry|IEMobile|Opera Mini|Mobile|HarmonyOS|Windows Phone/i.test(ua)) {
    return true
  }
  if (/Macintosh/i.test(ua) && navigator.maxTouchPoints > 1) return true
  try {
    return window.matchMedia('(max-width: 820px)').matches && window.matchMedia('(pointer: coarse)').matches
  } catch {
    return false
  }
}

export function isMobileLayout() {
  const pref = getLayoutPref()
  if (pref === 'mobile') return true
  if (pref === 'desktop') return false
  return isMobileDevice()
}

export function isMobilePath(path = '') {
  const value = path || (typeof window !== 'undefined' ? window.location.hash || '' : '')
  const normalized = value.startsWith('#') ? value.slice(1) : value
  return normalized === '/m' || normalized.startsWith('/m/') || normalized.startsWith('/m?')
}

export function sessionPath(id) {
  if (!id) return isMobileLayout() || isMobilePath() ? '/m' : '/'
  return isMobileLayout() || isMobilePath() ? `/m/c/${encodeURIComponent(id)}` : `/s/${encodeURIComponent(id)}`
}
