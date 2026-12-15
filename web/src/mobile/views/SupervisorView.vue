<script setup>
import { computed, nextTick, onMounted, ref, watch } from 'vue'
import { api, supervisorChatStream } from '../../api/client'
import { state, toast } from '../../stores/app'
import { t } from '../../i18n'
import { agentClass } from '../../utils/agent'
import AiOrb from '../../components/AiOrb.vue'
import Icon from '../../components/Icon.vue'
import Markdown from '../../components/Markdown.vue'
import BottomSheet from '../components/BottomSheet.vue'

const CHAT_KEY = 'hy.supervisorChatId'
const MODEL_KEY = 'hy.supervisorModel'

const chatId = ref(localStorage.getItem(CHAT_KEY) || '')
const model = ref(localStorage.getItem(MODEL_KEY) || '')
const question = ref('')
const messages = ref([])
const busy = ref(false)
const historyOpen = ref(false)
const modelOpen = ref(false)
const chats = ref([])
const models = ref([])
const snapshot = ref(null)
const historyLoading = ref(false)
const scroller = ref(null)

const summary = computed(() => snapshot.value?.summary || {})
const alerts = computed(() => Number(summary.value.alerts || 0))
const active = computed(() => Number(summary.value.active || 0))
const modelLabel = computed(() => models.value.find((item) => item.value === model.value)?.label || model.value || t('supervisor.model'))

function scrollDown() {
  nextTick(() => {
    const el = scroller.value
    if (el) el.scrollTop = el.scrollHeight
  })
}

async function loadSnapshot() {
  try {
    snapshot.value = await api.supervisorOverview()
  } catch {
    /* best-effort */
  }
}

async function loadModels() {
  try {
    const data = await api.models()
    const flat = []
    for (const provider of data?.providers || []) {
      if (!provider.configured) continue
      const options = provider.models?.length ? provider.models : [provider.default_model]
      for (const name of options || []) {
        if (name) flat.push({ value: name, label: `${provider.provider} · ${name}`, provider: provider.provider })
      }
    }
    models.value = flat
    if (!model.value && flat.length) {
      const preferred = flat.find((item) => item.value === 'glm-5.3-flash')?.value || flat[0].value
      selectModel(preferred)
    }
  } catch {
    /* best-effort */
  }
}

function selectModel(value) {
  model.value = value || ''
  if (value) localStorage.setItem(MODEL_KEY, value)
  modelOpen.value = false
}

async function loadMessages() {
  if (!chatId.value) return
  try {
    const rows = await api.supervisorMessages(chatId.value)
    messages.value = (rows || []).map((row) => ({
      role: row.role,
      content: row.content || '',
      actions: row.actions || [],
      model: row.model || '',
      provider: row.provider || '',
      usage: row.usage || {},
      created_at: row.created_at || '',
      streaming: false
    }))
    scrollDown()
  } catch {
    /* best-effort */
  }
}

async function loadChats() {
  historyLoading.value = true
  try {
    chats.value = await api.supervisorChats()
  } catch (error) {
    toast(error.message, 'bad')
  } finally {
    historyLoading.value = false
  }
}

async function openHistory() {
  historyOpen.value = true
  await loadChats()
}

async function selectChat(id) {
  if (busy.value) return
  chatId.value = id
  localStorage.setItem(CHAT_KEY, id)
  historyOpen.value = false
  await loadMessages()
}

async function removeChat(id) {
  if (!window.confirm(t('supervisor.deleteChat'))) return
  try {
    await api.supervisorDeleteChat(id)
    if (chatId.value === id) {
      chatId.value = ''
      localStorage.removeItem(CHAT_KEY)
      messages.value = []
    }
    await loadChats()
  } catch (error) {
    toast(error.message, 'bad')
  }
}

function resetChat() {
  if (busy.value) return
  chatId.value = ''
  localStorage.removeItem(CHAT_KEY)
  messages.value = []
  question.value = ''
}

async function clearMessages() {
  if (busy.value) return
  if (!messages.value.length) {
    toast(t('supervisor.noMessages'), 'info')
    return
  }
  if (!window.confirm(t('supervisor.clearChatConfirm'))) return
  try {
    if (chatId.value) await api.supervisorClearMessages(chatId.value)
    messages.value = []
    question.value = ''
    scrollDown()
    toast(t('supervisor.cleared'), 'good', 1800)
  } catch (error) {
    toast(error.message, 'bad')
  }
}

function fillHint(key) {
  question.value = (t(key) || '').replace(/[“”"]/g, '')
  send()
}

async function send() {
  const text = (question.value || '').trim()
  if (!text || busy.value) return
  messages.value.push({ role: 'user', content: text, actions: [], created_at: new Date().toISOString() })
  question.value = ''
  busy.value = true
  const index = messages.value.length
  messages.value.push({ role: 'assistant', content: '', actions: [], streaming: true, created_at: new Date().toISOString() })
  scrollDown()

  let streamError = ''
  try {
    await supervisorChatStream({
      message: text,
      chatId: chatId.value,
      model: model.value,
      onEvent: (event, payload) => {
        if (event === 'meta') {
          if (payload.chat_id) {
            chatId.value = payload.chat_id
            localStorage.setItem(CHAT_KEY, payload.chat_id)
          }
        } else if (event === 'delta') {
          const current = messages.value[index]
          messages.value[index] = { ...current, content: (current.content || '') + (payload.text || '') }
          scrollDown()
        } else if (event === 'done') {
          if (payload.chat_id) {
            chatId.value = payload.chat_id
            localStorage.setItem(CHAT_KEY, payload.chat_id)
          }
          messages.value[index] = {
            role: 'assistant',
            content: payload.reply ?? messages.value[index].content,
            actions: payload.actions || [],
            model: payload.model || '',
            provider: payload.provider || '',
            usage: payload.usage || {},
            created_at: new Date().toISOString(),
            streaming: false
          }
        } else if (event === 'error') {
          streamError = payload.message || 'stream failed'
        }
      }
    })
    if (streamError) {
      messages.value[index] = { role: 'assistant', content: `⚠️ ${streamError}`, actions: [], model: model.value, created_at: new Date().toISOString(), streaming: false }
      toast(streamError, 'bad')
    }
    await loadSnapshot()
  } catch (error) {
    messages.value[index] = { role: 'assistant', content: `⚠️ ${error.message}`, actions: [], model: model.value, created_at: new Date().toISOString(), streaming: false }
    toast(error.message, 'bad')
  } finally {
    busy.value = false
    scrollDown()
  }
}

function onKeydown(event) {
  if (event.isComposing || event.keyCode === 229) return
  if (event.key === 'Enter' && !event.shiftKey) {
    event.preventDefault()
    send()
  }
}

function usageLabel(message) {
  const prompt = Number(message.usage?.prompt_tokens || 0)
  const completion = Number(message.usage?.completion_tokens || 0)
  if (!prompt && !completion) return ''
  return `${prompt + completion} tokens`
}

watch(messages, scrollDown, { deep: true })

onMounted(() => {
  loadSnapshot()
  loadModels()
  loadMessages()
})
</script>

<template>
  <section class="sup" :class="agentClass('supervisor')">
    <header class="sup-head">
      <AiOrb :status="busy ? 'running' : 'idle'" :size="42" />
      <div class="sup-head-copy">
        <b>{{ t('nav.supervisor') }}</b>
        <span>
          <span class="status-dot" :class="alerts ? 'waiting' : 'done'" />
          {{ t('supervisor.summary', { active, alerts }) }}
        </span>
      </div>
      <button
        type="button"
        class="sup-icon"
        :aria-label="t('supervisor.clearChat')"
        :disabled="busy || !messages.length"
        @click="clearMessages"
      >
        <Icon name="trash2" :size="19" />
      </button>
      <button type="button" class="sup-icon" :aria-label="t('supervisor.newChat')" @click="resetChat">
        <Icon name="plus" :size="19" />
      </button>
      <button type="button" class="sup-icon" :aria-label="t('supervisor.history')" @click="openHistory">
        <Icon name="clock" :size="19" />
      </button>
    </header>

    <div ref="scroller" class="sup-body">
      <div v-if="!messages.length" class="sup-empty">
        <AiOrb :status="busy ? 'running' : 'idle'" :size="70" />
        <b>{{ t('nav.supervisor') }}</b>
        <p>{{ t('supervisor.empty') }}</p>
        <button type="button" class="sup-hint" @click="fillHint('console.hint1')">{{ t('console.hint1') }}</button>
        <button type="button" class="sup-hint" @click="fillHint('console.hint3')">{{ t('console.hint3') }}</button>
      </div>

      <div v-for="(message, index) in messages" :key="index" class="sup-msg" :class="message.role">
        <span v-if="message.role === 'assistant'" class="sup-avatar">S</span>
        <div class="sup-bubble-wrap">
          <div class="sup-bubble">
            <template v-if="message.role === 'assistant'">
              <div v-if="message.streaming && !message.content" class="sup-typing">
                <span class="spinner" /> {{ t('supervisor.thinking') }}
              </div>
              <Markdown v-else :content="message.content" :streaming="message.streaming" />
              <span v-if="message.streaming && message.content" class="sup-caret" />
            </template>
            <template v-else>{{ message.content }}</template>
          </div>
          <div v-if="message.actions?.length" class="sup-actions">
            <span v-for="(action, actionIndex) in message.actions" :key="actionIndex">
              {{ action.action }} · {{ action.message }}
            </span>
          </div>
          <div v-if="message.role === 'assistant' && !message.streaming" class="sup-meta">
            <span v-if="message.model">{{ message.model }}</span>
            <span v-if="usageLabel(message)">{{ usageLabel(message) }}</span>
          </div>
        </div>
      </div>
      <div class="sup-space" />
    </div>

    <footer class="sup-input-wrap">
      <button type="button" class="sup-model-chip" :title="t('supervisor.model')" @click="modelOpen = true">
        <Icon name="cpu" :size="13" />
        <span class="truncate">{{ modelLabel }}</span>
        <Icon name="chevron-down" :size="10" />
      </button>
      <div class="sup-input">
        <textarea
          v-model="question"
          rows="1"
          enterkeyhint="send"
          :placeholder="t('console.askPlaceholder')"
          @keydown="onKeydown"
        />
        <button type="button" class="sup-send" :disabled="busy || !question.trim()" @click="send">
          <span v-if="busy" class="spinner" />
          <Icon v-else name="arrow-right" :size="17" :stroke="2.2" />
        </button>
      </div>
    </footer>

    <BottomSheet v-if="historyOpen" :title="t('supervisor.history')" full @close="historyOpen = false">
      <div v-if="historyLoading" class="sup-history-empty">{{ t('supervisor.loading') }}</div>
      <div v-else-if="!chats.length" class="sup-history-empty">{{ t('supervisor.noHistory') }}</div>
      <div v-else class="sup-history">
        <article v-for="chat in chats" :key="chat.id" class="sup-history-item" :class="{ active: chat.id === chatId }" @click="selectChat(chat.id)">
          <div class="sup-history-copy">
            <b class="truncate">{{ chat.title || chat.id.slice(0, 12) }}</b>
            <span>{{ chat.model || t('supervisor.model') }} · {{ t('supervisor.messageCount', { n: chat.message_count || 0 }) }}</span>
            <span class="truncate">{{ chat.last_message || '' }}</span>
          </div>
          <button type="button" class="sup-history-del" :aria-label="t('supervisor.delete')" @click.stop="removeChat(chat.id)">
            <Icon name="trash" :size="15" />
          </button>
        </article>
      </div>
    </BottomSheet>

    <BottomSheet v-if="modelOpen" :title="t('supervisor.model')" @close="modelOpen = false">
      <div class="sup-model-list">
        <button v-for="item in models" :key="item.value" type="button" :class="{ active: item.value === model }" @click="selectModel(item.value)">
          <span class="truncate">{{ item.label }}</span>
          <Icon v-if="item.value === model" name="check" :size="16" />
        </button>
        <div v-if="!models.length" class="sup-history-empty">{{ t('session.noSession') }}</div>
      </div>
    </BottomSheet>
  </section>
</template>

<style scoped>
.sup { flex: 1; min-height: 0; display: flex; flex-direction: column; background:
  radial-gradient(700px 380px at 88% -10%, var(--chat-wash-1), transparent 64%),
  radial-gradient(520px 320px at 0% 108%, var(--chat-wash-2), transparent 62%);
}
.sup-head { flex: 0 0 auto; display: flex; align-items: center; gap: 4px; padding: calc(10px + env(safe-area-inset-top, 0px)) 10px 10px 16px; }
.sup-head-copy { flex: 1; min-width: 0; display: flex; flex-direction: column; gap: 2px; }
.sup-head-copy b { font-size: 18px; letter-spacing: -.03em; }
.sup-head-copy span { display: flex; align-items: center; gap: 5px; color: var(--muted); font-size: 10.5px; }
.sup-icon { width: 38px; height: 38px; display: grid; place-items: center; border: 1px solid var(--line); border-radius: 12px; background: color-mix(in srgb, var(--surface) 70%, transparent); color: var(--ink-2); }
.sup-icon:active { background: var(--surface-3); }
.sup-icon:disabled { opacity: .35; }
.sup-body { flex: 1; min-height: 0; overflow-y: auto; overscroll-behavior: contain; -webkit-overflow-scrolling: touch; padding: 8px 12px 6px; }
.sup-empty { min-height: 100%; display: flex; flex-direction: column; align-items: center; justify-content: center; text-align: center; padding: 24px; }
.sup-empty b { font-size: 18px; letter-spacing: -.03em; }
.sup-empty p { max-width: 290px; margin: 7px 0 18px; color: var(--muted); font-size: 12.5px; line-height: 1.65; }
.sup-empty > :deep(.ai-orb) { margin-bottom: 16px; }
.sup-hint { width: min(320px, 100%); margin-top: 7px; padding: 10px 13px; border: 1px solid var(--line); border-radius: 12px; background: var(--surface); color: var(--ink-2); font-size: 12px; text-align: left; }
.sup-hint:active { background: var(--surface-2); }
.sup-msg { display: flex; gap: 8px; margin-bottom: 14px; }
.sup-msg.user { justify-content: flex-end; }
.sup-avatar { width: 24px; height: 24px; flex: 0 0 24px; display: grid; place-items: center; border-radius: 8px; background: var(--brand-gradient-vivid); color: #fff; font-size: 11px; font-weight: 800; margin-top: 2px; }
.sup-bubble-wrap { max-width: 88%; min-width: 0; display: flex; flex-direction: column; gap: 4px; }
.sup-msg.user .sup-bubble-wrap { align-items: flex-end; }
.sup-bubble { padding: 10px 13px; border-radius: 16px 16px 16px 6px; background: var(--ai-bubble); border: 1px solid var(--ai-border); color: var(--ink-2); font-size: 13.5px; line-height: 1.7; word-break: break-word; box-shadow: var(--ai-shadow); }
.sup-msg.user .sup-bubble { border-radius: 16px 16px 6px 16px; background: var(--user-bubble); color: var(--user-bubble-ink); border-color: var(--user-border); box-shadow: 0 10px 24px var(--user-glow); white-space: pre-wrap; }
.sup-bubble :deep(.markdown) { font-size: 13.5px; line-height: 1.72; }
.sup-typing { display: flex; align-items: center; gap: 7px; color: var(--muted); font-size: 12px; }
.sup-typing .spinner { width: 12px; height: 12px; }
.sup-caret { display: inline-block; width: 5px; height: 1em; margin-left: 2px; border-radius: 2px; background: var(--brand); vertical-align: text-bottom; animation: sup-caret 1s steps(1) infinite; }
@keyframes sup-caret { 50% { opacity: 0 } }
.sup-actions { display: flex; flex-wrap: wrap; gap: 5px; }
.sup-actions span { padding: 3px 7px; border-radius: 6px; background: var(--surface-2); border: 1px solid var(--line); color: var(--muted); font-size: 9.5px; }
.sup-meta { display: flex; gap: 7px; color: var(--faint); font-size: 9.5px; }
.sup-input-wrap { flex: 0 0 auto; padding: 6px 10px calc(8px + env(safe-area-inset-bottom, 0px)); border-top: 1px solid color-mix(in srgb, var(--line) 70%, transparent); background: color-mix(in srgb, var(--bg) 85%, transparent); backdrop-filter: blur(16px); }
.sup-model-chip { display: inline-flex; align-items: center; gap: 4px; max-width: 70%; height: 28px; margin: 0 2px 6px; padding: 0 9px; border: 1px solid var(--line); border-radius: 9px; background: var(--surface-2); color: var(--muted); font-size: 10px; }
.sup-input { display: flex; align-items: flex-end; gap: 6px; padding: 6px 6px 6px 13px; border: 1px solid var(--line-strong); border-radius: 19px; background: linear-gradient(180deg, color-mix(in srgb, var(--brand) 4%, var(--surface)), var(--surface) 62%); box-shadow: var(--shadow-card); }
.sup-input:focus-within { border-color: color-mix(in srgb, var(--brand) 55%, var(--line-strong)); box-shadow: 0 0 0 4px var(--brand-soft), var(--shadow-card); }
.sup-input textarea { flex: 1; min-width: 0; max-height: 140px; min-height: 36px; padding: 7px 0; border: 0; outline: 0; resize: none; background: transparent; color: var(--ink); font-size: 16px; line-height: 1.5; }
.sup-input textarea::placeholder { color: var(--faint); font-size: 14px; }
.sup-send { width: 38px; height: 38px; flex: 0 0 38px; display: grid; place-items: center; border: 0; border-radius: 13px; background: var(--brand-gradient-vivid); color: #fff; box-shadow: 0 8px 20px color-mix(in srgb, var(--brand) 32%, transparent); }
.sup-send:disabled { opacity: .4; box-shadow: none; }
.sup-send .spinner { width: 14px; height: 14px; border-color: rgba(255,255,255,.45); border-top-color: #fff; }
.sup-history { display: flex; flex-direction: column; gap: 3px; }
.sup-history-item { display: flex; align-items: center; gap: 8px; padding: 10px; border: 1px solid transparent; border-radius: 12px; }
.sup-history-item:active, .sup-history-item.active { background: var(--surface-2); border-color: var(--line); }
.sup-history-copy { flex: 1; min-width: 0; display: flex; flex-direction: column; gap: 2px; }
.sup-history-copy b { font-size: 13px; }
.sup-history-copy span { color: var(--faint); font-size: 10px; }
.sup-history-del { width: 34px; height: 34px; flex: 0 0 34px; display: grid; place-items: center; border: 0; border-radius: 9px; background: transparent; color: var(--faint); }
.sup-history-del:active { background: var(--bad-soft); color: var(--bad); }
.sup-history-empty { padding: 34px 12px; text-align: center; color: var(--faint); font-size: 12px; }
.sup-model-list { display: flex; flex-direction: column; gap: 2px; }
.sup-model-list button { display: flex; align-items: center; gap: 8px; width: 100%; min-height: 46px; padding: 0 12px; border: 0; border-radius: 11px; background: transparent; color: var(--ink-2); font-size: 13px; text-align: left; }
.sup-model-list button span { flex: 1; min-width: 0; }
.sup-model-list button.active { background: var(--brand-soft); color: var(--brand); }
.sup-model-list button svg { color: var(--brand); }
</style>
