<script setup>
import { computed, nextTick, ref, watch } from 'vue'
import { currentSession, isActive, patchSession, resumeSession, sendMessage, state, stopSession, tokenCount, usableModels, userPrompts } from '../stores/app'
import { skillTitle, t } from '../i18n'
import DirPicker from './DirPicker.vue'
import Icon from './Icon.vue'

const text = ref('')
const textarea = ref(null)
const showDir = ref(false)
let historyIndex = -1
let historyDraft = ''

const draftKey = computed(() => `hy.draft.${state.currentId || 'new'}`)
const models = computed(() => {
  const out = []
  for (const provider of usableModels.value) {
    for (const model of provider.models || []) out.push({ provider: provider.provider, model, label: `${provider.provider} / ${model}` })
  }
  // 当前会话的模型若已被停用/移除，仍保留一项，避免选择框变成空白。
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
const status = computed(() => currentSession.value?.status || 'idle')

watch(
  () => state.currentId,
  () => {
    text.value = localStorage.getItem(draftKey.value) || ''
    historyIndex = -1
    historyDraft = ''
    resize()
  },
  { immediate: true }
)

watch(text, (value) => {
  localStorage.setItem(draftKey.value, value)
})

function resize() {
  nextTick(() => {
    const el = textarea.value
    if (!el) return
    el.style.height = 'auto'
    el.style.height = `${Math.min(el.scrollHeight, 220)}px`
  })
}

function onInput() {
  resize()
}

function moveCaretToEnd() {
  nextTick(() => {
    const el = textarea.value
    if (!el) return
    const end = el.value.length
    el.setSelectionRange(end, end)
  })
}

function applyHistory(direction) {
  const prompts = userPrompts.value
  if (!prompts.length) return
  if (historyIndex === -1) {
    if (direction > 0) return
    historyDraft = text.value
    historyIndex = prompts.length - 1
  } else {
    const next = historyIndex + direction
    if (next >= prompts.length) {
      historyIndex = -1
      text.value = historyDraft
      historyDraft = ''
      resize()
      moveCaretToEnd()
      return
    }
    if (next < 0) return
    historyIndex = next
  }
  text.value = prompts[historyIndex]
  resize()
  moveCaretToEnd()
}

async function send() {
  const content = text.value.trim()
  if (!content) return
  text.value = ''
  localStorage.removeItem(draftKey.value)
  historyIndex = -1
  historyDraft = ''
  resize()
  await sendMessage(content)
}

function onKeydown(event) {
  if (event.isComposing || event.keyCode === 229) return
  if (event.key === 'ArrowUp' || event.key === 'ArrowDown') {
    const el = event.target
    const start = el.selectionStart ?? 0
    const end = el.selectionEnd ?? start
    const atStart = start === 0 && end === 0
    const atEnd = start === el.value.length && end === el.value.length
    // While browsing a single-line history entry, Up/Down keep navigating even
    // when the caret sits at its end; multi-line text keeps native caret moves.
    const singleLine = !el.value.includes('\n')
    if (event.key === 'ArrowUp' && (atStart || (historyIndex >= 0 && singleLine)) && userPrompts.value.length) {
      event.preventDefault()
      applyHistory(-1)
    } else if (event.key === 'ArrowDown' && (atEnd || (historyIndex >= 0 && singleLine)) && historyIndex >= 0) {
      event.preventDefault()
      applyHistory(1)
    }
    return
  }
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
}

function fill(value) {
  text.value = value
  historyIndex = -1
  historyDraft = ''
  resize()
  textarea.value?.focus()
}

defineExpose({ fill })
</script>

<template>
  <div class="composer-wrap">
    <div class="composer">
      <div v-if="isActive || status === 'error'" class="composer-status">
        <span v-if="isActive" class="row small muted">
          <span class="spinner" style="width: 12px; height: 12px" />
          {{ status === 'waiting_input' ? t('chat.waitingApproval') : status === 'queued' ? t('chat.queued') : t('chat.agentWorking') }}
          <span v-if="state.live.route" class="badge brand">
            {{ state.live.route.model || currentSession?.model }}
          </span>
          <span v-if="state.live.route?.lite" class="badge">{{ t('session.lite') }}</span>
          <span class="spacer" />
          <button class="btn sm danger" @click="stopSession"><Icon name="square" :size="12" /> {{ t('common.stop') }}</button>
        </span>
        <span v-else class="row small muted">
          <span class="status-dot error" /> {{ t('chat.lastFailed') }}
          <span class="spacer" />
          <button class="btn sm" @click="resumeSession"><Icon name="refresh" :size="12" /> {{ t('common.resume') }}</button>
        </span>
      </div>

      <div class="composer-box">
        <textarea
          ref="textarea"
          v-model="text"
          class="composer-input"
          rows="1"
          :placeholder="isActive ? t('chat.midrunPlaceholder') : t('chat.placeholder')"
          @input="onInput"
          @keydown="onKeydown"
        />
        <div class="composer-toolbar">
          <div class="row" style="gap: 6px; min-width: 0">
            <button class="tool-pill" :title="currentSession?.workspace || t('chat.noWorkspace')" @click="showDir = true">
              <Icon name="folder" :size="13" />
              <span class="truncate" style="max-width: 190px">
                {{ currentSession?.workspace ? currentSession.workspace.split(/[\\/]/).pop() : t('chat.noWorkspace') }}
              </span>
              <Icon name="chevron-down" :size="11" />
            </button>
            <select class="mini-select" :value="modelValue" :title="t('session.model')" @change="onModelChange">
              <option v-for="option in models" :key="`${option.provider}|${option.model}`" :value="`${option.provider}|${option.model}`">
                {{ option.label }}
              </option>
            </select>
            <select class="mini-select" :value="currentSession?.thinking || ''" :title="t('session.effort')" @change="onThinkingChange">
              <option value="">{{ t('chat.autoEffort') }}</option>
              <option value="off">{{ t('chat.noThinking') }}</option>
              <option value="low">{{ t('chat.low') }}</option>
              <option value="high">{{ t('chat.high') }}</option>
            </select>
            <select class="mini-select" :value="currentSession?.gate_mode || ''" :title="t('settings.gate')" @change="onGateChange">
              <option value="">{{ t('chat.globalGate') }}</option>
              <option value="ask">{{ t('chat.ask') }}</option>
              <option value="allow_all">{{ t('chat.allowAll') }}</option>
            </select>
          </div>
          <div class="row" style="gap: 8px">
            <span class="tiny faint token-count" :title="t('session.context')">{{ t('chat.ctx', { n: (tokenCount / 1000).toFixed(1) }) }}</span>
            <span class="kbd-hint" :title="t('chat.sendHint')">↵</span>
            <button class="send-btn" :disabled="!text.trim() || state.busy.sending" :title="t('common.send')" @click="send">
              <span v-if="state.busy.sending" class="spinner" style="width: 14px; height: 14px" />
              <Icon v-else name="send" :size="16" />
            </button>
          </div>
        </div>
      </div>
      <div class="composer-foot">
        <span>{{ t('chat.disclaimer') }}</span>
        <span v-if="state.live.skills.length" class="row" style="gap: 5px">
          <Icon name="sparkles" :size="11" style="color: var(--brand)" />
          {{ state.live.skills.map((skill) => skillTitle(skill)).join(' · ') }}
        </span>
      </div>
    </div>
  </div>
  <DirPicker v-if="showDir" :initial="currentSession?.workspace || ''" @close="showDir = false" @select="chooseDir" />
</template>

<style scoped>
.composer-wrap { padding: 0 24px 16px; }
.composer { max-width: 900px; margin: 0 auto; }
.composer-status { padding: 0 4px 7px; }
.composer-box {
  position: relative;
  border: 1px solid color-mix(in srgb, var(--brand) 26%, var(--line-strong));
  background:
    radial-gradient(320px 140px at 94% -18%, color-mix(in srgb, var(--brand) 12%, transparent), transparent 72%),
    radial-gradient(260px 140px at 4% 118%, var(--accent-soft), transparent 74%),
    linear-gradient(180deg, color-mix(in srgb, var(--surface) 92%, var(--brand) 8%), var(--surface) 60%);
  border-radius: 20px;
  box-shadow: 0 16px 38px color-mix(in srgb, var(--brand) 9%, transparent), var(--shadow-card);
  overflow: hidden;
  transition: border-color .16s var(--ease), box-shadow .16s var(--ease);
}
.composer-box::before {
  content: "";
  position: absolute;
  inset: 0 0 auto 0;
  height: 1px;
  background: linear-gradient(90deg, transparent, color-mix(in srgb, var(--brand) 32%, transparent), color-mix(in srgb, var(--brand-2) 26%, transparent), transparent);
  opacity: .7;
  pointer-events: none;
}
.composer-box:focus-within {
  border-color: color-mix(in srgb, var(--brand) 58%, var(--line-strong));
  box-shadow: 0 0 0 4px var(--brand-soft), 0 22px 48px color-mix(in srgb, var(--brand) 16%, transparent), var(--shadow-card);
}
.composer-input { width: 100%; border: none; background: transparent; outline: none; resize: none; padding: 14px 15px 8px; min-height: 44px; max-height: 220px; color: var(--ink); font-size: 14px; line-height: 1.55; }
.composer-input::placeholder { color: var(--faint); }
.composer-toolbar { display: flex; align-items: center; justify-content: space-between; gap: 10px; padding: 7px 9px 9px; }
.tool-pill, .mini-select { display: inline-flex; align-items: center; gap: 5px; height: 27px; padding: 0 9px; border-radius: 8px; border: 1px solid var(--line); background: var(--surface-2); color: var(--muted); font-size: 11.5px; }
.tool-pill:hover, .mini-select:hover { color: var(--ink); border-color: var(--line-strong); }
.mini-select { appearance: none; padding-right: 9px; max-width: 130px; }
.send-btn { width: 34px; height: 34px; border-radius: 11px; border: none; background: var(--brand-gradient-vivid); color: #fff; display: grid; place-items: center; box-shadow: 0 8px 20px color-mix(in srgb, var(--brand) 32%, transparent), inset 0 1px 0 rgba(255, 255, 255, .25); transition: filter .16s var(--ease), transform .16s var(--ease); }
.send-btn:hover:not(:disabled) { filter: brightness(1.08); transform: translateY(-1px); }
.send-btn:active:not(:disabled) { transform: translateY(0); }
.send-btn:disabled { opacity: .4; box-shadow: none; cursor: not-allowed; }
.kbd-hint { font-family: var(--font-mono); font-size: 10px; color: var(--faint); border: 1px solid var(--line); border-radius: 4px; padding: 1px 4px; }
.composer-foot { display: flex; justify-content: space-between; gap: 10px; padding: 7px 4px 0; color: var(--faint); font-size: 10.5px; }
.token-count { font-family: var(--font-mono); }
@media (max-width: 720px) {
  .composer-wrap { padding: 0 12px 12px; }
  .composer-foot { display: none; }
  .mini-select { display: none; }
}
</style>
