<script setup>
import { computed, onBeforeUnmount, onMounted, ref } from 'vue'
import { api } from '../api/client'
import { state, toast } from '../stores/app'
import Modal from './Modal.vue'
import Icon from './Icon.vue'

const reminder = ref(null)
const open = ref(false)
const handledNotice = ref('')
const applying = ref(false)
const confirmOverwrite = ref(false)
const progressState = ref(null)
const errorText = ref('')
let pollTimer = null
let polling = false

const currentVersion = computed(() => reminder.value?.current_version || state.health?.version || '')
const latestVersion = computed(() => reminder.value?.version || '')
const versionDiff = computed(() => !!latestVersion.value && latestVersion.value !== currentVersion.value)
const latestLabel = computed(() => {
  if (versionDiff.value) return latestVersion.value
  return String(reminder.value?.commit || '').slice(0, 8) || latestVersion.value || '—'
})
const pendingRestart = computed(() => !!reminder.value?.pending_restart)
const progressPercent = computed(() => {
  const value = Number(progressState.value?.progress ?? 0)
  return Math.max(0, Math.min(100, Number.isFinite(value) ? Math.round(value) : 0))
})
const progressMessage = computed(() => progressState.value?.message || (applying.value ? '正在处理…' : ''))

function sleep(ms) {
  return new Promise((resolve) => setTimeout(resolve, ms))
}

async function pollReminder() {
  if (polling || applying.value) return
  polling = true
  try {
    const res = await api.updateReminder()
    reminder.value = res
    if (res?.should_prompt && res.notice_id && res.notice_id !== handledNotice.value) {
      handledNotice.value = res.notice_id
      errorText.value = ''
      confirmOverwrite.value = false
      progressState.value = null
      applying.value = false
      open.value = true
    }
  } catch {
    /* update reminder is optional */
  } finally {
    polling = false
  }
}

function closeModal() {
  if (applying.value) return
  open.value = false
  confirmOverwrite.value = false
}

async function dismissForever() {
  if (applying.value) return
  try {
    await api.dismissUpdateReminder()
    reminder.value = { ...(reminder.value || {}), ask: false, should_prompt: false, dismissed_version: reminder.value?.version || '' }
    open.value = false
    toast('已设置不再询问，下次自动检查前不再弹出', 'good', 2600)
  } catch (error) {
    toast(error.message || '操作失败', 'bad', 3000)
  }
}

async function waitForRestart() {
  const previousBoot = state.health?.boot_id || ''
  let sawDown = false
  for (let index = 0; index < 120; index += 1) {
    await sleep(1000)
    try {
      const health = await api.health()
      const bootId = health?.boot_id || ''
      const restarted = previousBoot ? !!bootId && bootId !== previousBoot : sawDown || index >= 3
      if (restarted) {
        window.location.reload()
        return
      }
    } catch {
      sawDown = true
    }
  }
  applying.value = false
  errorText.value = '重启超时，请稍后刷新页面或查看服务日志'
  progressState.value = { ...(progressState.value || {}), status: 'error', error: errorText.value }
}

async function pollUpdate() {
  for (let index = 0; index < 300; index += 1) {
    await sleep(1000)
    try {
      const status = await api.updateStatus()
      progressState.value = status
      if (status?.status === 'error') {
        applying.value = false
        errorText.value = status.error || status.message || '更新失败'
        return
      }
      if (status?.status === 'done') {
        if (status.restarting) {
          progressState.value = { ...status, message: '更新完成，正在重启服务以生效…' }
          await waitForRestart()
          return
        }
        applying.value = false
        toast('更新完成', 'good')
        open.value = false
        return
      }
    } catch {
      /* the server may already be restarting */
    }
  }
  applying.value = false
  errorText.value = '更新超时，请稍后查看服务日志'
  progressState.value = { ...(progressState.value || {}), status: 'error', error: errorText.value }
}

async function startApply(force = false) {
  if (applying.value) return
  confirmOverwrite.value = false
  applying.value = true
  errorText.value = ''
  progressState.value = { status: 'running', progress: 0, message: '正在准备更新…' }
  try {
    await api.updateApply(force)
    await pollUpdate()
  } catch (error) {
    applying.value = false
    errorText.value = error.message || '更新失败'
    progressState.value = { ...(progressState.value || {}), status: 'error', error: errorText.value }
  }
}

function applyUpdate() {
  if (applying.value) return
  if (reminder.value?.dirty) {
    confirmOverwrite.value = true
    return
  }
  startApply(false)
}

async function startRestart() {
  if (applying.value) return
  applying.value = true
  errorText.value = ''
  progressState.value = { status: 'restarting', progress: 95, message: '正在低成本重启服务以应用更新…' }
  try {
    await api.updateRestart()
    await waitForRestart()
  } catch (error) {
    applying.value = false
    errorText.value = error.message || '重启失败'
    progressState.value = { ...(progressState.value || {}), status: 'error', error: errorText.value }
  }
}

function onVisibility() {
  if (document.visibilityState === 'visible') pollReminder()
}

onMounted(() => {
  pollReminder()
  pollTimer = setInterval(pollReminder, 60000)
  document.addEventListener('visibilitychange', onVisibility)
})

onBeforeUnmount(() => {
  if (pollTimer) clearInterval(pollTimer)
  document.removeEventListener('visibilitychange', onVisibility)
})
</script>

<template>
  <Modal
    v-if="open"
    :title="pendingRestart ? '更新已就绪，需要重启生效' : '发现豪源新版本'"
    :subtitle="reminder?.reason || '每周一 12:00 自动检查线上版本'"
    width="min(500px, calc(100vw - 32px))"
    @close="closeModal"
  >
    <div class="upd-remind">
      <div class="upd-versions">
        <div>
          <span>当前版本</span>
          <b>{{ currentVersion || '—' }}</b>
        </div>
        <Icon name="arrow-right" :size="16" class="upd-arrow" />
        <div>
          <span>{{ pendingRestart ? '待生效版本' : '线上最新' }}</span>
          <b>{{ latestLabel }}</b>
        </div>
      </div>
      <p class="upd-tip">
        {{ pendingRestart
          ? '新版本代码已准备完成，重启服务即可生效，无需重新下载或构建。'
          : '检测到线上已有最新版本，建议立即更新以获得最新功能与修复。' }}
      </p>
      <div v-if="reminder?.dirty && !pendingRestart" class="upd-warn">
        本地工作区存在未提交修改，更新时会询问是否以云端版本覆盖。
      </div>
      <div v-if="confirmOverwrite" class="upd-confirm">
        <p>以云端版本为准会放弃本地未提交的修改（本地提交会备份到分支），确认继续？</p>
        <div class="upd-confirm-actions">
          <button type="button" class="btn sm" @click="confirmOverwrite = false">取消</button>
          <button type="button" class="btn danger sm" @click="startApply(true)">确认覆盖并更新</button>
        </div>
      </div>
      <div v-if="applying || progressState" class="upd-run" :class="{ error: progressState?.status === 'error' }">
        <div class="upd-run-head">
          <span>{{ progressState?.status === 'error' ? '处理失败' : progressMessage }}</span>
          <b>{{ progressPercent }}%</b>
        </div>
        <div class="upd-bar"><i :style="{ width: `${progressPercent}%` }"></i></div>
        <p v-if="errorText" class="upd-error">{{ errorText }}</p>
      </div>
      <p class="upd-hint">关闭后，下次启动豪源仍会提醒；点击“不再询问”将在下一次周一自动检查前不再弹出。</p>
    </div>
    <template #footer>
      <button type="button" class="btn" :disabled="applying" @click="dismissForever">不再询问</button>
      <span class="upd-sp" />
      <button type="button" class="btn" :disabled="applying" @click="closeModal">稍后提醒</button>
      <button
        v-if="!confirmOverwrite"
        type="button"
        class="btn primary"
        :disabled="applying"
        @click="pendingRestart ? startRestart() : applyUpdate()"
      >
        <Icon :name="pendingRestart ? 'refresh' : 'download'" :size="14" />
        {{ applying ? '处理中…' : pendingRestart ? '重启生效' : '立即更新' }}
      </button>
    </template>
  </Modal>
</template>

<style scoped>
.upd-remind { display: flex; flex-direction: column; gap: 11px; }
.upd-versions { display: flex; align-items: center; justify-content: center; gap: 16px; padding: 11px 12px; border-radius: 11px; border: 1px solid var(--line); background: var(--surface-2); }
.upd-versions div { display: flex; flex-direction: column; align-items: center; gap: 2px; min-width: 0; }
.upd-versions span { font-size: 10px; letter-spacing: .06em; text-transform: uppercase; color: var(--faint); }
.upd-versions b { font-size: 14px; max-width: 170px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.upd-arrow { color: var(--faint); flex: 0 0 auto; }
.upd-tip { margin: 0; font-size: 12.5px; color: var(--muted); line-height: 1.6; }
.upd-warn { padding: 9px 11px; border-radius: 9px; border: 1px solid color-mix(in srgb, var(--warn) 42%, var(--line)); background: color-mix(in srgb, var(--warn) 10%, transparent); color: var(--warn); font-size: 12px; line-height: 1.5; }
.upd-confirm { display: flex; flex-direction: column; gap: 9px; padding: 10px 12px; border-radius: 10px; border: 1px solid color-mix(in srgb, var(--bad) 40%, var(--line)); background: var(--bad-soft); color: var(--bad); font-size: 12px; }
.upd-confirm p { margin: 0; line-height: 1.55; }
.upd-confirm-actions { display: flex; gap: 8px; justify-content: flex-end; }
.upd-run { display: flex; flex-direction: column; gap: 7px; padding: 10px 11px; border-radius: 10px; border: 1px solid var(--line); background: var(--surface-2); }
.upd-run.error { border-color: color-mix(in srgb, var(--bad) 40%, var(--line)); }
.upd-run-head { display: flex; align-items: center; justify-content: space-between; gap: 10px; font-size: 12px; color: var(--muted); }
.upd-run-head b { color: var(--ink); font-variant-numeric: tabular-nums; }
.upd-bar { height: 5px; border-radius: 99px; background: var(--line); overflow: hidden; }
.upd-bar i { display: block; height: 100%; border-radius: inherit; background: linear-gradient(90deg, var(--brand), var(--brand-2)); transition: width .25s ease; }
.upd-error { margin: 0; font-size: 11.5px; color: var(--bad); word-break: break-word; }
.upd-hint { margin: 0; font-size: 11px; color: var(--faint); line-height: 1.55; }
.upd-sp { flex: 1; }
</style>
