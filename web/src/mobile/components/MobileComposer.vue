<script setup>
import { computed, nextTick, ref, watch } from 'vue'
import { currentSession, isActive, patchSession, resumeSession, sendMessage, state, stopSession, tokenCount, usableModels } from '../../stores/app'
import { skillTitle, t } from '../../i18n'
import DirPicker from '../../components/DirPicker.vue'
import Icon from '../../components/Icon.vue'
import BottomSheet from './BottomSheet.vue'

const text = ref('')
const textarea = ref(null)
const settingsOpen = ref(false)
const showDir = ref(false)

const draftKey = computed(() => `hy.draft.${state.currentId || 'new'}`)
const status = computed(() => currentSession.value?.status || 'idle')
const models = computed(() => {
  const out = []
  for (const provider of usableModels.value) {
    for (const model of provider.models || []) out.push({ provider: provider.provider, model, label: `${provider.provider} / ${model}` })
  }
  const session = currentSession.value || {}
  if (session.provider && session.model && !out.some((option) => option.provider === session.provider && option.model === session.model)) {
    out.unshift({ provider: session.provider, model: session.model, label: `${session.provider} / ${session.model}` })
  }
  return out
})
const modelValue = computed(() => {
  const session = currentSession.value || {}
  const exists = models.value.some((option) => option.provider === session.provider && option.model === session.model)
  return exists ? `${session.provider}|${session.model}` : ''
})
const modelLabel = computed(() => {
  const session = currentSession.value || {}
  return session.model || t('session.model')
})
const workspaceLabel = computed(() => {
  const workspace = currentSession.value?.workspace || ''
  return workspace ? workspace.split(/[\\/]/).filter(Boolean).pop() || workspace : t('chat.noWorkspace')
})
const skillNames = computed(() => (state.live.skills || []).map((skill) => skillTitle(skill)))

watch(
  () => state.currentId,
  () => {
    text.value = localStorage.getItem(draftKey.value) || ''
    resize()
  },
  { immediate: true }
)

watch(text, (value) => {
  try {
    localStorage.setItem(draftKey.value, value)
  } catch {
    /* storage is best-effort */
  }
})

function resize() {
  nextTick(() => {
    const el = textarea.value
    if (!el) return
    el.style.height = 'auto'
    el.style.height = `${Math.min(el.scrollHeight, 160)}px`
  })
}

function onInput() {
  resize()
}

async function send() {
  const content = text.value.trim()
  if (!content || state.busy.sending) return
  text.value = ''
  try { localStorage.removeItem(draftKey.value) } catch { /* ignore */ }
  resize()
  await sendMessage(content)
}

function onKeydown(event) {
  if (event.isComposing || event.keyCode === 229) return
  if (event.key !== 'Enter') return
  if (event.shiftKey) return
  event.preventDefault()
  send()
}

function onModelChange(event) {
  const [provider, model] = String(event.target.value || '').split('|')
  if (!provider || !model) return
  patchSession({ provider, model }).catch(() => {})
}

function onThinkingChange(event) {
  patchSession({ thinking: event.target.value }).catch(() => {})
}

function onGateChange(event) {
  patchSession({ gate_mode: event.target.value }).catch(() => {})
}

async function chooseDir(path) {
  await patchSession({ workspace: path })
  showDir.value = false
}
</script>

<template>
  <div class="m-composer-wrap">
    <div v-if="isActive || status === 'error'" class="m-run-status">
      <template v-if="isActive">
        <span class="spinner" />
        <span>{{ status === 'waiting_input' ? t('chat.waitingApproval') : status === 'queued' ? t('chat.queued') : t('chat.agentWorking') }}</span>
        <span class="spacer" />
        <button type="button" class="m-stop-btn" @click="stopSession">
          <Icon name="square" :size="11" /> {{ t('common.stop') }}
        </button>
      </template>
      <template v-else>
        <span class="status-dot error" />
        <span>{{ t('chat.lastFailed') }}</span>
        <span class="spacer" />
        <button type="button" class="m-resume-btn" @click="resumeSession">
          <Icon name="refresh" :size="12" /> {{ t('common.resume') }}
        </button>
      </template>
    </div>

    <div class="m-composer">
      <div v-if="skillNames.length" class="m-skill-strip">
        <Icon name="sparkles" :size="11" />
        <span class="truncate">{{ skillNames.join(' · ') }}</span>
      </div>
      <textarea
        ref="textarea"
        v-model="text"
        class="m-input"
        rows="1"
        enterkeyhint="send"
        :placeholder="isActive ? t('chat.midrunPlaceholder') : t('chat.placeholder')"
        @input="onInput"
        @keydown="onKeydown"
      />
      <div class="m-toolbar">
        <button type="button" class="m-chip" :title="currentSession?.workspace || t('chat.noWorkspace')" @click="showDir = true">
          <Icon name="folder" :size="13" />
          <span class="truncate">{{ workspaceLabel }}</span>
          <Icon name="chevron-down" :size="10" />
        </button>
        <button type="button" class="m-chip" :title="t('session.model')" @click="settingsOpen = true">
          <Icon name="cpu" :size="13" />
          <span class="truncate">{{ modelLabel }}</span>
        </button>
        <span class="spacer" />
        <span class="m-ctx mono">{{ (tokenCount / 1000).toFixed(1) }}k</span>
        <button
          type="button"
          class="m-send"
          :disabled="!text.trim() || state.busy.sending"
          :aria-label="t('common.send')"
          @click="send"
        >
          <span v-if="state.busy.sending" class="spinner" />
          <Icon v-else name="arrow-right" :size="17" :stroke="2.2" />
        </button>
      </div>
    </div>

    <BottomSheet v-if="settingsOpen" :title="t('session.model')" :subtitle="t('newTask.advanced')" @close="settingsOpen = false">
      <div class="m-settings-form">
        <label class="label">{{ t('session.model') }}</label>
        <select class="select" :value="modelValue" @change="onModelChange">
          <option value="">{{ t('newTask.autoRecommended') }}</option>
          <option v-for="option in models" :key="`${option.provider}|${option.model}`" :value="`${option.provider}|${option.model}`">
            {{ option.label }}
          </option>
        </select>

        <label class="label">{{ t('session.effort') }}</label>
        <select class="select" :value="currentSession?.thinking || ''" @change="onThinkingChange">
          <option value="">{{ t('chat.autoEffort') }}</option>
          <option value="off">{{ t('chat.noThinking') }}</option>
          <option value="low">{{ t('chat.low') }}</option>
          <option value="high">{{ t('chat.high') }}</option>
        </select>

        <label class="label">{{ t('settings.gate') }}</label>
        <select class="select" :value="currentSession?.gate_mode || ''" @change="onGateChange">
          <option value="">{{ t('chat.globalGate') }}</option>
          <option value="ask">{{ t('chat.ask') }}</option>
          <option value="allow_all">{{ t('chat.allowAll') }}</option>
        </select>

        <button type="button" class="m-workspace-row" @click="settingsOpen = false; showDir = true">
          <Icon name="folder" :size="16" />
          <span class="truncate mono">{{ currentSession?.workspace || t('chat.noWorkspace') }}</span>
          <Icon name="chevron-right" :size="14" />
        </button>
      </div>
    </BottomSheet>

    <DirPicker v-if="showDir" :initial="currentSession?.workspace || ''" @close="showDir = false" @select="chooseDir" />
  </div>
</template>

<style scoped>
.m-composer-wrap {
  flex: 0 0 auto;
  padding: 8px 10px calc(8px + env(safe-area-inset-bottom, 0px));
  background: linear-gradient(180deg, transparent, color-mix(in srgb, var(--bg) 92%, transparent) 34%);
  border-top: 1px solid color-mix(in srgb, var(--line) 66%, transparent);
  backdrop-filter: blur(18px) saturate(130%);
}
.m-run-status { display: flex; align-items: center; gap: 7px; padding: 0 6px 6px; color: var(--muted); font-size: 11.5px; }
.m-run-status .spinner { width: 12px; height: 12px; }
.m-stop-btn, .m-resume-btn { display: inline-flex; align-items: center; gap: 4px; min-height: 30px; padding: 0 10px; border-radius: 9px; border: 1px solid color-mix(in srgb, var(--bad) 28%, var(--line)); background: var(--bad-soft); color: var(--bad); font-size: 11.5px; }
.m-resume-btn { border-color: var(--brand-line); background: var(--brand-soft); color: var(--brand); }
.m-composer {
  position: relative;
  border: 1px solid color-mix(in srgb, var(--agent, var(--brand)) 28%, var(--line-strong));
  border-radius: 22px;
  background:
    radial-gradient(260px 120px at 92% -20%, color-mix(in srgb, var(--agent, var(--brand)) 14%, transparent), transparent 70%),
    radial-gradient(220px 120px at 4% 120%, var(--accent-soft), transparent 72%),
    linear-gradient(180deg, color-mix(in srgb, var(--surface) 92%, var(--brand) 8%), var(--surface) 64%);
  box-shadow: 0 16px 38px color-mix(in srgb, var(--agent, var(--brand)) 10%, transparent), var(--shadow-card), inset 0 1px 0 color-mix(in srgb, #fff 30%, transparent);
  overflow: hidden;
  transition: border-color .18s var(--ease), box-shadow .18s var(--ease), transform .18s var(--ease);
}
.m-composer::before { content: ""; position: absolute; inset: 0 0 auto 0; height: 1px; background: linear-gradient(90deg, transparent, color-mix(in srgb, var(--agent, var(--brand)) 52%, transparent), color-mix(in srgb, var(--agent-2, var(--brand-2)) 36%, transparent), transparent); opacity: .7; pointer-events: none; }
.m-composer:focus-within { border-color: color-mix(in srgb, var(--agent, var(--brand)) 60%, var(--line-strong)); box-shadow: 0 0 0 4px var(--agent-soft, var(--brand-soft)), 0 20px 44px color-mix(in srgb, var(--agent, var(--brand)) 15%, transparent), var(--shadow-card); }
.m-skill-strip { display: flex; align-items: center; gap: 5px; padding: 8px 15px 0; color: var(--agent, var(--brand)); font-size: 10px; min-width: 0; }
.m-input { display: block; width: 100%; min-height: 46px; max-height: 160px; padding: 12px 15px 4px; border: 0; outline: 0; resize: none; background: transparent; color: var(--ink); font-size: 16px; line-height: 1.5; }
.m-input::placeholder { color: var(--faint); font-size: 14px; }
.m-toolbar { display: flex; align-items: center; gap: 5px; padding: 5px 8px 8px; min-width: 0; }
.m-chip { display: inline-flex; align-items: center; gap: 4px; min-width: 0; max-width: 38%; height: 30px; padding: 0 9px; border: 1px solid var(--line); border-radius: 10px; background: color-mix(in srgb, var(--surface-2) 80%, transparent); color: var(--muted); font-size: 10.5px; }
.m-chip:active { background: var(--agent-soft, var(--brand-soft)); border-color: var(--agent-line, var(--brand-line)); color: var(--agent, var(--brand)); }
.m-chip span { min-width: 0; }
.m-ctx { font-size: 9px; color: var(--faint); padding: 0 2px; }
.m-send { position: relative; width: 40px; height: 40px; flex: 0 0 40px; display: grid; place-items: center; border: 0; border-radius: 14px; background: linear-gradient(135deg, var(--agent, var(--brand)), var(--agent-2, var(--brand-2))); color: #fff; box-shadow: 0 10px 24px color-mix(in srgb, var(--agent, var(--brand)) 36%, transparent), inset 0 1px 0 rgba(255,255,255,.28); overflow: hidden; }
.m-send::before { content: ""; position: absolute; inset: 0; background: linear-gradient(115deg, transparent 28%, rgba(255,255,255,.28) 48%, transparent 68%); transform: translateX(-120%); transition: transform .5s var(--ease); }
.m-send:not(:disabled):hover::before { transform: translateX(120%); }
.m-send:active:not(:disabled) { transform: scale(.95); }
.m-send:disabled { opacity: .38; box-shadow: none; }
.m-send .spinner { width: 14px; height: 14px; border-color: rgba(255,255,255,.45); border-top-color: #fff; }
.m-settings-form { display: flex; flex-direction: column; gap: 6px; }
.m-settings-form .select { min-height: 44px; font-size: 16px; }
.m-settings-form .label { margin-top: 8px; }
.m-workspace-row { display: flex; align-items: center; gap: 10px; width: 100%; min-height: 48px; margin-top: 12px; padding: 0 12px; border: 1px solid var(--line); border-radius: 12px; background: var(--surface-2); color: var(--ink-2); text-align: left; }
.m-workspace-row svg:first-child { color: var(--warn); }
.m-workspace-row span { flex: 1; min-width: 0; font-size: 11.5px; }
.m-workspace-row svg:last-child { color: var(--faint); }
</style>
