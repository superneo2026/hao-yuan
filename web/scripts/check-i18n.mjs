import fs from 'node:fs'
import path from 'node:path'
import { fileURLToPath, pathToFileURL } from 'node:url'

const scriptDir = path.dirname(fileURLToPath(import.meta.url))
const localesDir = path.resolve(scriptDir, '..', 'src', 'locales')
const strict = process.argv.includes('--strict')

const expected = ['zh-CN', 'zh-TW', 'en', 'ja', 'de', 'ko', 'fr', 'es', 'pt-BR', 'it', 'pl']
const files = fs.readdirSync(localesDir).filter((name) => name.endsWith('.js'))

let failed = false
const missingFiles = expected.filter((id) => !files.includes(`${id}.js`))
if (missingFiles.length) {
  console.error(`[i18n] missing locale files: ${missingFiles.join(', ')}`)
  failed = true
}

const tables = {}
for (const id of expected) {
  const file = path.join(localesDir, `${id}.js`)
  if (!fs.existsSync(file)) continue
  const mod = await import(pathToFileURL(file).href)
  const table = mod.default
  if (!table || typeof table !== 'object') {
    console.error(`[i18n] ${id}.js has no default object export`)
    failed = true
    continue
  }
  const bad = Object.entries(table).filter(([, value]) => typeof value !== 'string')
  if (bad.length) {
    console.error(`[i18n] ${id}.js has ${bad.length} non-string values`)
    failed = true
  }
  tables[id] = table
}

const baseKeys = new Set(Object.keys(tables['zh-CN'] || {}))
let totalMissing = 0
for (const id of expected) {
  const table = tables[id]
  if (!table) continue
  const keys = new Set(Object.keys(table))
  const extra = [...keys].filter((key) => !baseKeys.has(key))
  const missing = [...baseKeys].filter((key) => !keys.has(key))
  totalMissing += missing.length
  if (extra.length) {
    console.error(`[i18n] ${id} has ${extra.length} keys not present in zh-CN: ${extra.slice(0, 5).join(', ')}`)
    failed = true
  }
  if (missing.length) {
    const level = strict ? 'error' : 'warn'
    console[level](`[i18n] ${id}: ${missing.length} keys missing (fallback to en/zh-CN)`)
  }
}

if (failed || (strict && totalMissing > 0)) process.exit(1)
console.log(`[i18n] checked ${expected.length} locales, base=${baseKeys.size} keys, missing=${totalMissing}${strict ? '' : ' (non-strict)'}`)
