const SETTINGS_URL_TOKEN = '{{settings_url}}'

const ALLOWED_URL_CHARS = /^[A-Za-z0-9\-._~:/?#[\]@!$&'()*+,;=%]+$/
const TRAILING_PUNCT = /[.,;:!?)\]}>'"。，；：！？）】》」』、…]+$/
const HTTP_PREFIX = /^https?:\/\//i

export function settingsUrl() {
  try {
    return `${window.location.origin}/#/settings`
  } catch {
    return '/#/settings'
  }
}

function decodePercentRun(run) {
  return decodeURIComponent(run)
}

function asciiPrefix(raw) {
  let out = ''
  let index = 0
  while (index < raw.length) {
    const char = raw[index]
    if (char === '%' && /^[0-9A-Fa-f]{2}$/.test(raw.slice(index + 1, index + 3))) {
      let end = index
      while (raw[end] === '%' && /^[0-9A-Fa-f]{2}$/.test(raw.slice(end + 1, end + 3))) end += 3
      const run = raw.slice(index, end)
      try {
        if (/[^\x00-\x7F]/.test(decodePercentRun(run))) break
      } catch {
        break
      }
      out += run
      index = end
      continue
    }
    if (char.charCodeAt(0) > 127) break
    out += char
    index += 1
  }
  return out
}

/**
 * Return a clean RFC3986 ASCII http(s) URL, or '' when the candidate is
 * truncated / contaminated by Chinese prose. Shared by Markdown and cards.
 */
export function sanitizeHttpUrl(value) {
  let text = String(value || '').trim()
  if (text.startsWith('<') && text.endsWith('>')) text = text.slice(1, -1).trim()
  if (!text) return ''
  if (text.includes('…') || text.endsWith('...')) return ''
  if (!HTTP_PREFIX.test(text)) {
    const found = text.search(/https?:\/\//i)
    if (found < 0) return ''
    text = text.slice(found)
  }
  try {
    const decoded = decodeURIComponent(text)
    if (decoded.includes('…')) return ''
  } catch {
    /* malformed percent sequence: handled below */
  }
  text = asciiPrefix(text)
  text = text.replace(TRAILING_PUNCT, '')
  while (text.endsWith(')') && (text.match(/\(/g) || []).length < (text.match(/\)/g) || []).length) {
    text = text.slice(0, -1).replace(TRAILING_PUNCT, '')
  }
  if (!HTTP_PREFIX.test(text)) return ''
  if (!ALLOWED_URL_CHARS.test(text)) {
    const match = text.match(/^[A-Za-z0-9\-._~:/?#[\]@!$&'()*+,;=%]+/)
    text = match ? match[0].replace(TRAILING_PUNCT, '') : ''
  }
  if (!text || !HTTP_PREFIX.test(text)) return ''
  try {
    const parsed = new URL(text)
    if (!['http:', 'https:'].includes(parsed.protocol) || !parsed.host) return ''
  } catch {
    return ''
  }
  return text
}

export function isSafeHttpUrl(value) {
  const raw = String(value || '').trim()
  const clean = sanitizeHttpUrl(raw)
  return !!clean && clean === raw
}

export function resolveMessageLinks(text) {
  const value = String(text || '')
  if (!value.includes(SETTINGS_URL_TOKEN)) return value
  return value.split(SETTINGS_URL_TOKEN).join(settingsUrl())
}
