<script setup>
import { computed, onMounted, ref } from 'vue'
import { api } from '../api/client'
import { t } from '../i18n'
import { toast } from '../stores/app'
import Icon from './Icon.vue'

const props = defineProps({
  mode: { type: String, default: 'skill' },
  target: { type: String, required: true }
})
const emit = defineEmits(['close', 'reverted'])

const loading = ref(true)
const error = ref('')
const builds = ref([])
const busy = ref('')
const isPlugin = computed(() => props.mode === 'plugin')

async function load() {
  loading.value = true
  error.value = ''
  try {
    const data = await api.buildHistory(props.mode, props.target)
    builds.value = data?.builds || []
  } catch (err) {
    error.value = err.message
  } finally {
    loading.value = false
  }
}

function statusClass(status) {
  if (status === 'done') return 'good'
  if (status === 'error' || status === 'cancelled') return 'bad'
  return 'brand'
}

function timeLabel(value) {
  if (!value) return ''
  const date = new Date(String(value).replace(' ', 'T'))
  if (Number.isNaN(date.getTime())) return value
  return date.toLocaleString()
}

async function revert(build, step = null, all = false) {
  if (busy.value) return
  const message = all ? t('builder.revertAllConfirm') : t('builder.confirmRevert')
  if (!window.confirm(message)) return
  const key = all ? `${build.session_id}:all` : `${build.session_id}:${step}`
  busy.value = key
  try {
    const data = await api.buildRevert({ session_id: build.session_id, step, all })
    toast((data?.messages || []).join('; ') || t('builder.reverted'), 'good', 5000)
    emit('reverted', { type: props.mode, target: props.target })
    await load()
  } catch (err) {
    toast(err.message, 'bad')
  } finally {
    busy.value = ''
  }
}

onMounted(load)
</script>

<template>
  <Teleport to="body">
    <div class="overlay" @click.self="emit('close')">
    <div class="modal history-modal">
      <div class="modal-head">
        <span class="history-head-icon" :class="{ plugin: isPlugin }">
          <Icon :name="isPlugin ? 'puzzle' : 'sparkles'" :size="17" />
        </span>
        <div style="flex: 1; min-width: 0">
          <h3>{{ t('builder.historyTitle') }}</h3>
          <span class="tiny faint mono truncate">{{ target }}</span>
        </div>
        <span class="badge">{{ t('builder.buildCount', { n: builds.length }) }}</span>
        <button class="icon-btn" @click="emit('close')"><Icon name="close" :size="15" /></button>
      </div>

      <div class="modal-body history-body">
        <p class="history-desc"><Icon name="shield" :size="13" /> {{ t('builder.historyDesc') }}</p>

        <div v-if="loading" class="history-empty">
          <span class="spinner" style="width: 14px; height: 14px" /> {{ t('common.loading', {}, '加载中…') }}
        </div>
        <div v-else-if="error" class="history-error"><Icon name="alert" :size="13" /> {{ error }}</div>
        <div v-else-if="!builds.length" class="history-empty">
          <Icon name="archive" :size="26" />
          <b>{{ t('builder.noHistory') }}</b>
        </div>

        <div v-else class="build-list">
          <article v-for="(build, index) in builds" :key="build.session_id" class="build-item">
            <header class="build-item-head">
              <span class="build-index mono">#{{ builds.length - index }}</span>
              <div class="build-item-copy">
                <b class="truncate">{{ build.title }}</b>
                <span class="tiny faint">{{ timeLabel(build.updated_at || build.created_at) }}</span>
              </div>
              <span v-if="build.source" class="badge" :class="build.source === 'tracked' ? 'brand' : ''">
                {{ build.source === 'tracked' ? t('builder.sourceTracked') : t('builder.sourceGitignored') }}
              </span>
              <span class="badge" :class="statusClass(build.status)">{{ build.status }}</span>
            </header>

            <div v-if="!build.steps.length" class="build-no-steps">{{ t('builder.noFiles') }}</div>
            <div v-else class="step-list">
              <div v-for="step in build.steps" :key="`${build.session_id}-${step.step}`" class="step-row">
                <div class="step-main">
                  <span class="step-label mono">{{ t('builder.step', { n: step.step }) }}</span>
                  <div class="step-files">
                    <span v-for="file in step.files" :key="file.rel_path + file.kind" class="file-chip" :class="file.existed ? 'restore' : 'create'">
                      <Icon :name="file.existed ? 'refresh' : 'plus'" :size="10" />
                      <span class="mono truncate">{{ file.rel_path }}</span>
                      <span v-if="file.note" class="file-note">{{ file.note }}</span>
                    </span>
                  </div>
                </div>
                <button class="btn sm" :disabled="!!busy" @click="revert(build, step.step)">
                  <span v-if="busy === `${build.session_id}:${step.step}`" class="spinner" style="width: 10px; height: 10px" />
                  <Icon v-else name="refresh" :size="12" />
                  {{ t('builder.revertStep') }}
                </button>
              </div>
            </div>

            <footer v-if="build.steps.length" class="build-item-foot">
              <span class="tiny faint">{{ timeLabel(build.created_at) }}</span>
              <span class="spacer" />
              <button class="btn sm danger" :disabled="!!busy" @click="revert(build, null, true)">
                <span v-if="busy === `${build.session_id}:all`" class="spinner" style="width: 10px; height: 10px" />
                <Icon v-else name="rotate-ccw" :size="12" />
                {{ t('builder.revertAll') }}
              </button>
            </footer>
          </article>
        </div>
      </div>

      <div class="modal-foot">
        <button class="btn" @click="emit('close')">{{ t('builder.close') }}</button>
      </div>
    </div>
  </div>
  </Teleport>
</template>

<style scoped>
.history-modal { width: min(760px, calc(100vw - 28px)); }
.history-head-icon { width: 36px; height: 36px; flex: 0 0 36px; border-radius: 10px; display: grid; place-items: center; background: var(--brand-soft); color: var(--brand); border: 1px solid var(--brand-line); }
.history-head-icon.plugin { background: var(--good-soft); color: var(--good); border-color: color-mix(in srgb, var(--good) 28%, var(--line)); }
.history-body { display: flex; flex-direction: column; gap: 12px; }
.history-desc { display: flex; align-items: flex-start; gap: 6px; margin: 0; color: var(--muted); font-size: 11.5px; line-height: 1.55; }
.history-desc .icon { color: var(--good); margin-top: 2px; }
.history-empty { display: flex; flex-direction: column; align-items: center; gap: 7px; padding: 44px 20px; color: var(--faint); }
.history-empty b { color: var(--ink-2); font-size: 13px; }
.history-empty .icon { color: var(--faint); }
.history-error { display: flex; gap: 7px; align-items: center; padding: 10px 12px; border-radius: 10px; background: var(--bad-soft); color: var(--bad); font-size: 12px; }
.build-list { display: flex; flex-direction: column; gap: 12px; }
.build-item { border: 1px solid var(--line); border-radius: 14px; background: var(--surface); overflow: hidden; }
.build-item-head { display: flex; align-items: center; gap: 9px; padding: 12px 14px; border-bottom: 1px solid var(--line); }
.build-index { font-size: 10px; color: var(--faint); border: 1px solid var(--line); border-radius: 6px; padding: 2px 6px; background: var(--surface-2); }
.build-item-copy { flex: 1; min-width: 0; display: flex; flex-direction: column; gap: 1px; }
.build-item-copy b { font-size: 12.5px; }
.step-list { display: flex; flex-direction: column; }
.step-row { display: flex; align-items: flex-start; gap: 10px; padding: 10px 14px; }
.step-row + .step-row { border-top: 1px dashed var(--line); }
.step-main { flex: 1; min-width: 0; display: flex; flex-direction: column; gap: 6px; }
.step-label { font-size: 10.5px; color: var(--brand); background: var(--brand-soft); border: 1px solid var(--brand-line); border-radius: 6px; padding: 1px 6px; align-self: flex-start; }
.step-files { display: flex; flex-wrap: wrap; gap: 5px; }
.file-chip { display: inline-flex; align-items: center; gap: 4px; max-width: 100%; padding: 2px 7px; border-radius: 6px; border: 1px solid var(--line); background: var(--surface-2); color: var(--muted); font-size: 10px; }
.file-chip.create { border-color: color-mix(in srgb, var(--good) 26%, var(--line)); background: var(--good-soft); color: var(--good); }
.file-chip.restore { border-color: color-mix(in srgb, var(--brand) 24%, var(--line)); background: var(--brand-soft); color: var(--brand); }
.file-chip .mono { min-width: 0; }
.file-note { color: var(--warn); font-size: 9.5px; }
.build-item-foot { display: flex; align-items: center; gap: 8px; padding: 9px 14px; border-top: 1px solid var(--line); background: color-mix(in srgb, var(--surface-2) 55%, transparent); }
.build-no-steps { padding: 12px 14px; color: var(--faint); font-size: 11.5px; }
@media (max-width: 640px) {
  .build-item-head { flex-wrap: wrap; }
  .step-row { flex-direction: column; }
  .step-row .btn { align-self: flex-end; }
}
</style>
