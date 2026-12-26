<script setup>
import { computed, onBeforeUnmount, ref } from 'vue'
import { toast } from '../stores/app'
import { t } from '../i18n'
import { sanitizeHttpUrl } from '../utils/links'
import Icon from './Icon.vue'

const props = defineProps({
  delivery: { type: Object, default: null }
})

const copiedKey = ref('')
let copiedTimer = null

const access = computed(() => props.delivery?.access || {})
const deployUrl = computed(() => sanitizeHttpUrl(access.value.deploy_url || ''))
const deployUrlRaw = computed(() => String(access.value.deploy_url || ''))
const previews = computed(() => {
  const list = Array.isArray(access.value.previews) ? access.value.previews : []
  return list
    .map((url) => sanitizeHttpUrl(url))
    .filter((url) => url && url !== deployUrl.value)
})
const state = computed(() => String(access.value.state || (deployUrl.value ? 'unverified' : 'none')))
const stateLabel = computed(() => {
  const map = {
    running: t('delivery.stateRunning', {}, '运行中'),
    stopped: t('delivery.stateStopped', {}, '已停止'),
    unhealthy: t('delivery.stateUnhealthy', {}, '响应异常'),
    unverified: t('delivery.stateUnverified', {}, '未验证'),
    none: t('delivery.stateNone', {}, '未部署')
  }
  return map[state.value] || state.value
})
const stateTone = computed(() => {
  if (state.value === 'running') return 'good'
  if (state.value === 'stopped' || state.value === 'unhealthy') return 'bad'
  return 'warn'
})
const manifestPath = computed(() => String(props.delivery?.manifest_path || props.delivery?.manifest || ''))
const startCommand = computed(() => String(access.value.start_command || ''))
const metaParts = computed(() => {
  const parts = []
  if (access.value.http_status) parts.push(`HTTP ${access.value.http_status}`)
  if (access.value.port) parts.push(`端口 ${access.value.port}`)
  if (access.value.pid) parts.push(`PID ${access.value.pid}`)
  if (access.value.source) parts.push(t('delivery.source', { source: access.value.source }, `来源 ${access.value.source}`))
  return parts
})
const unverified = computed(() => {
  const list = props.delivery?.unverified || props.delivery?.unverified_items || []
  return Array.isArray(list) ? list.filter(Boolean) : []
})
const hasDeploy = computed(() => !!deployUrlRaw.value)
const deployRequested = computed(() => {
  const requested = props.delivery?.deploy_requested
  if (requested === false) return false
  if (requested === true) return true
  const flag = props.delivery?.deploy_expected
  if (flag === true) return true
  if (flag === false) return false
  // Legacy persisted deliveries have no flag: only treat them as deployment
  // tasks when the service is actually verified and running.
  return access.value.verified === true && state.value === 'running' && !!deployUrlRaw.value
})
const deployedActive = computed(() => (
  access.value.verified === true && state.value === 'running' && !!deployUrlRaw.value
))
const visible = computed(() => {
  if (!props.delivery) return false
  if (!deployRequested.value) return false
  // Only show the delivery/deployment panel when a service was actually
  // deployed by this task and is still verified + running.
  return deployedActive.value
})

async function copy(text, key) {
  const value = String(text || '')
  if (!value) return
  try {
    if (navigator.clipboard?.writeText) {
      await navigator.clipboard.writeText(value)
    } else {
      const area = document.createElement('textarea')
      area.value = value
      area.style.position = 'fixed'
      area.style.opacity = '0'
      document.body.appendChild(area)
      area.select()
      document.execCommand('copy')
      document.body.removeChild(area)
    }
    copiedKey.value = key
    if (copiedTimer) clearTimeout(copiedTimer)
    copiedTimer = setTimeout(() => { copiedKey.value = '' }, 1600)
    toast(t('delivery.copied', {}, '已复制'), 'good', 1800)
  } catch {
    toast(t('delivery.copyFailed', {}, '复制失败'), 'bad', 2400)
  }
}

onBeforeUnmount(() => {
  if (copiedTimer) clearTimeout(copiedTimer)
})
</script>

<template>
  <section v-if="visible" class="delivery-card" :class="`tone-${stateTone}`" :data-state="state">
    <header class="delivery-head">
      <div class="delivery-title">
        <span class="delivery-icon"><Icon name="link" :size="14" /></span>
        <b>{{ t('delivery.title', {}, '交付与运行') }}</b>
        <span class="delivery-state" :class="stateTone">{{ stateLabel }}</span>
      </div>
      <div v-if="metaParts.length" class="delivery-meta">
        <span v-for="part in metaParts" :key="part" class="delivery-meta-item">{{ part }}</span>
      </div>
    </header>

    <div v-if="hasDeploy" class="delivery-row primary">
      <span class="row-label">{{ t('delivery.accessUrl', {}, '访问链接') }}</span>
      <div class="row-value">
        <a v-if="deployUrl" class="delivery-link" :href="deployUrl" target="_blank" rel="noopener noreferrer">{{ deployUrl }}</a>
        <code v-else class="delivery-code">{{ deployUrlRaw }}</code>
        <button v-if="deployUrl" type="button" class="delivery-copy" :title="t('common.copy', {}, '复制')" @click="copy(deployUrl, 'deploy')">
          <Icon :name="copiedKey === 'deploy' ? 'check' : 'copy'" :size="12" />
          <span>{{ copiedKey === 'deploy' ? t('delivery.copied', {}, '已复制') : t('common.copy', {}, '复制') }}</span>
        </button>
      </div>
    </div>

    <div v-else-if="previews.length" class="delivery-row warn-row">
      <span class="row-label">{{ t('delivery.previewOnly', {}, '仅预览地址') }}</span>
      <div class="row-value column">
        <span class="delivery-note">{{ t('delivery.noDeployUrl', {}, '未检测到 deploy-info.json / runtime.json 主部署记录，以下为审计预览地址：') }}</span>
        <div v-for="(url, index) in previews" :key="url" class="preview-line">
          <a class="delivery-link" :href="url" target="_blank" rel="noopener noreferrer">{{ url }}</a>
          <button type="button" class="delivery-copy" :title="t('common.copy', {}, '复制')" @click="copy(url, `preview-${index}`)">
            <Icon :name="copiedKey === `preview-${index}` ? 'check' : 'copy'" :size="12" />
          </button>
        </div>
      </div>
    </div>

    <div v-else class="delivery-row warn-row">
      <span class="row-label">{{ t('delivery.accessUrl', {}, '访问链接') }}</span>
      <div class="row-value">
        <span class="delivery-note">{{ t('delivery.noService', {}, '未检测到可验证的部署服务（无 deploy-info.json / runtime.json / 服务端口）。') }}</span>
      </div>
    </div>

    <div v-if="hasDeploy && previews.length" class="delivery-row">
      <span class="row-label">{{ t('delivery.previews', {}, '预览链接') }}</span>
      <div class="row-value column">
        <div v-for="(url, index) in previews" :key="url" class="preview-line muted-line">
          <a class="delivery-link" :href="url" target="_blank" rel="noopener noreferrer">{{ url }}</a>
          <button type="button" class="delivery-copy" :title="t('common.copy', {}, '复制')" @click="copy(url, `preview-${index}`)">
            <Icon :name="copiedKey === `preview-${index}` ? 'check' : 'copy'" :size="12" />
          </button>
        </div>
      </div>
    </div>

    <div v-if="startCommand" class="delivery-row">
      <span class="row-label">{{ t('delivery.startCommand', {}, '启动命令') }}</span>
      <div class="row-value">
        <code class="delivery-code">{{ startCommand }}</code>
        <button type="button" class="delivery-copy" :title="t('common.copy', {}, '复制')" @click="copy(startCommand, 'cmd')">
          <Icon :name="copiedKey === 'cmd' ? 'check' : 'copy'" :size="12" />
        </button>
      </div>
    </div>

    <div v-if="manifestPath" class="delivery-row">
      <span class="row-label">{{ t('delivery.manifest', {}, '交付清单') }}</span>
      <div class="row-value">
        <code class="delivery-code">{{ manifestPath }}</code>
        <button type="button" class="delivery-copy" :title="t('common.copy', {}, '复制')" @click="copy(manifestPath, 'manifest')">
          <Icon :name="copiedKey === 'manifest' ? 'check' : 'copy'" :size="12" />
        </button>
      </div>
    </div>

    <div v-if="unverified.length" class="delivery-row">
      <span class="row-label">{{ t('delivery.unverified', {}, '未验证项') }}</span>
      <div class="row-value">
        <ul class="delivery-list">
          <li v-for="item in unverified" :key="String(item)">{{ item }}</li>
        </ul>
      </div>
    </div>
  </section>
</template>

<style scoped>
.delivery-card {
  min-width: 0;
  border: 1px solid var(--line);
  border-radius: 14px;
  padding: 12px 14px;
  background: color-mix(in srgb, var(--bg-2, var(--bg)) 70%, transparent);
  display: flex;
  flex-direction: column;
  gap: 8px;
}
.delivery-card.tone-good { border-color: color-mix(in srgb, var(--good) 34%, var(--line)); }
.delivery-card.tone-bad { border-color: color-mix(in srgb, var(--bad) 34%, var(--line)); }
.delivery-head { display: flex; flex-wrap: wrap; align-items: center; justify-content: space-between; gap: 8px; min-width: 0; }
.delivery-title { display: flex; align-items: center; gap: 7px; min-width: 0; color: var(--ink); font-size: 12.5px; }
.delivery-icon {
  width: 22px; height: 22px; border-radius: 7px; display: inline-flex; align-items: center; justify-content: center;
  color: var(--brand); background: var(--brand-soft, color-mix(in srgb, var(--brand) 14%, transparent));
  flex: 0 0 auto;
}
.delivery-state {
  font-size: 10.5px; font-weight: 650; padding: 2px 7px; border-radius: 999px; border: 1px solid var(--line);
  color: var(--muted);
}
.delivery-state.good { color: var(--good); border-color: color-mix(in srgb, var(--good) 36%, var(--line)); background: var(--good-soft, transparent); }
.delivery-state.bad { color: var(--bad); border-color: color-mix(in srgb, var(--bad) 36%, var(--line)); background: var(--bad-soft, transparent); }
.delivery-state.warn { color: var(--warn); border-color: color-mix(in srgb, var(--warn) 36%, var(--line)); background: var(--warn-soft, transparent); }
.delivery-meta { display: flex; flex-wrap: wrap; gap: 6px; }
.delivery-meta-item { font-size: 10.5px; color: var(--muted); background: var(--bg); border: 1px solid var(--line); padding: 2px 6px; border-radius: 6px; }
.delivery-row { display: grid; grid-template-columns: 78px minmax(0, 1fr); gap: 8px; align-items: start; min-width: 0; }
.row-label { color: var(--muted); font-size: 11px; padding-top: 2px; }
.row-value { display: flex; align-items: flex-start; gap: 8px; min-width: 0; flex-wrap: wrap; }
.row-value.column { flex-direction: column; gap: 4px; flex-wrap: nowrap; }
.preview-line { display: flex; align-items: center; gap: 6px; min-width: 0; max-width: 100%; }
.delivery-link { color: var(--brand); font-size: 12px; word-break: break-all; overflow-wrap: anywhere; text-decoration: none; min-width: 0; }
.delivery-link:hover { text-decoration: underline; }
.delivery-copy {
  display: inline-flex; align-items: center; gap: 4px; flex: 0 0 auto;
  border: 1px solid var(--line); background: var(--bg); color: var(--muted);
  border-radius: 7px; padding: 2px 6px; font-size: 10.5px; cursor: pointer;
}
.delivery-copy:hover { color: var(--ink); border-color: var(--line-strong, var(--line)); }
.delivery-code {
  display: inline-block; max-width: 100%; min-width: 0; padding: 3px 7px; border-radius: 6px;
  background: var(--bg); border: 1px solid var(--line); color: var(--ink-2);
  font-family: var(--mono, ui-monospace, SFMono-Regular, Menlo, Consolas, monospace);
  font-size: 11px; white-space: pre-wrap; word-break: break-all; overflow-wrap: anywhere;
}
.delivery-note { font-size: 11.5px; color: var(--muted); line-height: 1.55; }
.warn-row .delivery-note { color: var(--warn); }
.delivery-list { margin: 0; padding-left: 16px; color: var(--muted); font-size: 11.5px; }
.delivery-list li { margin: 2px 0; overflow-wrap: anywhere; }
@media (max-width: 560px) {
  .delivery-row { grid-template-columns: minmax(0, 1fr); gap: 3px; }
  .row-label { padding-top: 0; }
}
</style>
