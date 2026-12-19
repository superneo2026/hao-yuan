<script setup>
import { computed, nextTick, ref, watch } from 'vue'
import { knowledgeAiStream } from '../../api/client'
import { toast } from '../../stores/app'
import { markdownToHtml } from '../../knowledge/markdown.js'
import KbIcon from '../KbIcon.vue'

const props = defineProps({
  docId: { type: String, default: '' },
  docTitle: { type: String, default: '' },
  selection: { type: String, default: '' },
  selectionSource: { type: String, default: '' }
})

const emit = defineEmits(['close', 'replace', 'insert', 'copy'])

const messages = ref([])
const input = ref('')
const busy = ref(false)
const body = ref(null)
const mockNotice = ref(false)

const selectionActions = [
  { id: 'polish', label: '润色', icon: 'sparkle' },
  { id: 'shorten', label: '精简', icon: 'minimize' },
  { id: 'expand', label: '扩写', icon: 'maximize' },
  { id: 'continue', label: '续写', icon: 'arrow-right' },
  { id: 'translate', label: '翻译', icon: 'translate' },
  { id: 'explain', label: '解释', icon: 'help' }
]
const docActions = [
  { id: 'summarize', label: '总结全文', icon: 'doc' },
  { id: 'outline', label: '生成大纲', icon: 'toc' },
  { id: 'todos', label: '提取待办', icon: 'todo' },
  { id: 'title', label: '拟标题', icon: 'text' }
]

const hasSelection = computed(() => !!props.selection.trim())
const streamingActive = computed(() => messages.value.some((item) => item.streaming))

async function scrollToEnd() {
  await nextTick()
  if (body.value) body.value.scrollTop = body.value.scrollHeight
}

async function run(action, question = '') {
  if (busy.value) return
  const labels = Object.fromEntries([...selectionActions, ...docActions].map((item) => [item.id, item.label]))
  messages.value.push({ role: 'user', text: question || labels[action] || action })
  busy.value = true
  mockNotice.value = false
  const reply = { role: 'assistant', text: '', action, html: '', streaming: true }
  messages.value.push(reply)
  await scrollToEnd()
  let finished = false
  try {
    await knowledgeAiStream({
      docId: props.docId,
      action,
      question,
      selection: props.selection,
      language: '英语',
      onEvent: (event, data) => {
        if (event === 'meta') {
          mockNotice.value = !!data.mock
        } else if (event === 'delta') {
          reply.text += data.text || ''
          scrollToEnd()
        } else if (event === 'done') {
          finished = true
          if (data.text !== undefined) reply.text = data.text || reply.text
          if (data.mock !== undefined) mockNotice.value = !!data.mock
          reply.streaming = false
          reply.html = markdownToHtml(reply.text || '')
          if (!reply.text.trim()) reply.text = '（没有返回内容）'
          scrollToEnd()
        } else if (event === 'error') {
          finished = true
          reply.streaming = false
          reply.error = true
          reply.text = data.message || 'AI 暂不可用'
          scrollToEnd()
        }
      }
    })
    if (!finished) {
      reply.streaming = false
      if (!reply.text.trim()) reply.text = '（没有返回内容）'
      reply.html = markdownToHtml(reply.text || '')
    }
  } catch (error) {
    reply.streaming = false
    reply.error = true
    reply.text = error.message || 'AI 暂不可用'
  } finally {
    reply.streaming = false
    busy.value = false
    await scrollToEnd()
  }
}

function ask() {
  const question = input.value.trim()
  if (!question) return
  input.value = ''
  run('ask', question)
}

function clear() {
  messages.value = []
  mockNotice.value = false
}

watch(
  () => props.docId,
  () => clear()
)
</script>

<template>
  <aside class="kpanel kai">
    <div class="kpanel-head">
      <h3><span class="kai-logo"><KbIcon name="ai" :size="14" /></span> 问问 豪源</h3>
      <button type="button" class="kbtn ghost sm" title="清空对话" @click="clear"><KbIcon name="trash" :size="14" /></button>
      <button type="button" class="km-x" title="关闭" @click="emit('close')"><KbIcon name="close" :size="16" /></button>
    </div>

    <div ref="body" class="kpanel-body kai-body">
      <div v-if="!messages.length" class="kai-intro">
        <p class="kai-doc">当前文档：<b>{{ docTitle || '无标题页面' }}</b></p>
        <template v-if="hasSelection">
          <div class="kai-quote">{{ selection }}</div>
          <div class="kai-label">针对选中内容</div>
          <div class="kai-actions">
            <button v-for="item in selectionActions" :key="item.id" type="button" class="kai-chip" :disabled="busy" @click="run(item.id)">
              <KbIcon :name="item.icon" :size="14" /> {{ item.label }}
            </button>
          </div>
        </template>
        <div class="kai-label">针对整篇文档</div>
        <div class="kai-actions">
          <button v-for="item in docActions" :key="item.id" type="button" class="kai-chip" :disabled="busy" @click="run(item.id)">
            <KbIcon :name="item.icon" :size="14" /> {{ item.label }}
          </button>
        </div>
        <p class="khint">也可以直接在下方输入你的问题，豪源会结合文档内容作答。</p>
      </div>

      <div v-for="(message, index) in messages" :key="index" class="kai-msg" :class="message.role">
        <div v-if="message.role === 'user'" class="kai-bubble user">{{ message.text }}</div>
        <template v-else>
          <div class="kai-bubble ai" :class="{ error: message.error, streaming: message.streaming }">
            <div v-if="message.html" class="kai-html" v-html="message.html"></div>
            <div v-else class="kai-plain">{{ message.text }}<span v-if="message.streaming" class="kai-cursor"></span></div>
          </div>
          <div v-if="!message.error && !message.streaming" class="kai-tools">
            <button v-if="hasSelection && selectionSource === 'toolbar'" type="button" class="kbtn sm" @click="emit('replace', message.text)"><KbIcon name="edit" :size="13" /> 替换选中</button>
            <button type="button" class="kbtn sm" @click="emit('insert', message.text)"><KbIcon name="plus" :size="13" /> 插入到下方</button>
            <button type="button" class="kbtn ghost sm" @click="emit('copy', message.text)"><KbIcon name="copy" :size="13" /> 复制</button>
          </div>
        </template>
      </div>

      <div v-if="busy && !streamingActive" class="kai-msg assistant">
        <div class="kai-bubble ai"><span class="kspin"></span> 正在思考…</div>
      </div>
      <p v-if="mockNotice" class="kai-notice">当前未配置模型密钥，返回的是本地模拟结果。配置后可获得真实回答。</p>
    </div>

    <div class="kpanel-foot kai-foot">
      <textarea v-model="input" class="ktextarea kai-input" rows="2" placeholder="针对这篇文档提问…" @keydown.enter.exact.prevent="ask"></textarea>
      <button type="button" class="kbtn primary" :disabled="busy || !input.trim()" @click="ask"><KbIcon name="arrow-right" :size="15" /> 发送</button>
    </div>
  </aside>
</template>

<style scoped>
.kai-body { display: flex; flex-direction: column; gap: 12px; }
.kai-logo { width: 22px; height: 22px; display: grid; place-items: center; border-radius: 50%; background: linear-gradient(135deg, #7b61ff, #b06cff); color: #fff; }
.kai-intro { display: flex; flex-direction: column; gap: 10px; }
.kai-doc { margin: 0; font-size: 12.5px; color: var(--kb-faint); }
.kai-doc b { color: var(--kb-ink-2); font-weight: 600; }
.kai-quote { padding: 9px 11px; border-left: 3px solid #b06cff; border-radius: 0 8px 8px 0; background: rgba(123, 97, 255, .08); font-size: 13px; color: var(--kb-ink-2); max-height: 96px; overflow: auto; white-space: pre-wrap; }
.kai-label { font-size: 12px; color: var(--kb-faint); margin-top: 4px; }
.kai-actions { display: flex; flex-wrap: wrap; gap: 7px; }
.kai-chip { display: inline-flex; align-items: center; gap: 5px; height: 30px; padding: 0 11px; border: 1px solid var(--kb-line); border-radius: 8px; background: var(--kb-bg); color: var(--kb-ink-2); font-size: 13px; cursor: pointer; transition: border-color .14s, color .14s, background .14s; }
.kai-chip:hover:not(:disabled) { border-color: rgba(123, 97, 255, .5); color: #5a3fd6; background: rgba(123, 97, 255, .06); }
.kai-chip:disabled { opacity: .5; cursor: not-allowed; }
.kai-msg { display: flex; flex-direction: column; gap: 6px; }
.kai-msg.user { align-items: flex-end; }
.kai-bubble { max-width: 92%; padding: 9px 12px; border-radius: 12px; font-size: 13.5px; line-height: 1.65; word-break: break-word; }
.kai-bubble.user { background: var(--kb-blue); color: #fff; border-bottom-right-radius: 4px; }
.kai-bubble.ai { background: var(--kb-bg-2); color: var(--kb-ink); border-bottom-left-radius: 4px; display: flex; align-items: center; gap: 8px; }
.kai-bubble.ai.error { color: #f53f3f; }
.kai-bubble.ai.streaming { align-items: flex-start; }
.kai-plain { white-space: pre-wrap; }
.kai-cursor { display: inline-block; width: 2px; height: 1em; margin-left: 2px; vertical-align: -2px; background: currentColor; animation: kai-blink 1s steps(2) infinite; }
@keyframes kai-blink { 50% { opacity: 0; } }
.kai-html { min-width: 0; }
.kai-html :deep(p) { margin: .4em 0; }
.kai-html :deep(p:first-child) { margin-top: 0; }
.kai-html :deep(p:last-child) { margin-bottom: 0; }
.kai-html :deep(h1),
.kai-html :deep(h2),
.kai-html :deep(h3) { font-size: 14.5px; margin: .6em 0 .3em; }
.kai-html :deep(ul),
.kai-html :deep(ol) { padding-left: 1.3em; margin: .4em 0; }
.kai-html :deep(pre) { background: var(--kb-bg-3); padding: 9px 11px; border-radius: 8px; overflow: auto; font-size: 12.5px; }
.kai-tools { display: flex; flex-wrap: wrap; gap: 6px; }
.kai-notice { margin: 0; padding: 8px 10px; border-radius: 8px; background: rgba(255, 125, 0, .1); color: #b25e00; font-size: 12px; line-height: 1.5; }
[data-theme="dark"] .kai-notice { color: #ffb65c; }
.kai-foot { display: flex; align-items: flex-end; gap: 8px; }
.kai-input { min-height: 54px; max-height: 140px; }
</style>
