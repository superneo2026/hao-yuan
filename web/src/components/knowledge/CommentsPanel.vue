<script setup>
import { computed, nextTick, onMounted, ref, watch } from 'vue'
import { api } from '../../api/client'
import { toast } from '../../stores/app'
import { timeAgo } from '../../knowledge/utils.js'
import KbIcon from '../KbIcon.vue'

const props = defineProps({
  docId: { type: String, required: true },
  author: { type: String, default: '' },
  quote: { type: String, default: '' },
  showResolved: { type: Boolean, default: false }
})

const emit = defineEmits(['close', 'changed', 'ready'])

const comments = ref([])
const loading = ref(false)
const draft = ref('')
const quote = ref(props.quote || '')
const filter = ref(props.showResolved ? 'all' : 'open')
const replies = ref({})
const draftRef = ref(null)

const visible = computed(() => (filter.value === 'all' ? comments.value : comments.value.filter((item) => !item.resolved)))
const openCount = computed(() => comments.value.filter((item) => !item.resolved).length)

async function load() {
  loading.value = true
  try {
    const res = await api.knowledgeComments(props.docId)
    comments.value = res.comments || []
    emit('changed', comments.value)
  } catch (error) {
    toast(error.message || '加载评论失败', 'bad', 4000)
  } finally {
    loading.value = false
  }
}

async function submit() {
  const content = draft.value.trim()
  if (!content) return
  try {
    await api.addKnowledgeComment(props.docId, { quote: quote.value, content, author: props.author })
    draft.value = ''
    quote.value = ''
    await load()
    toast('评论已添加', 'good', 1600)
  } catch (error) {
    toast(error.message || '评论失败', 'bad', 4000)
  }
}

async function reply(comment) {
  const content = (replies.value[comment.id] || '').trim()
  if (!content) return
  try {
    await api.updateKnowledgeComment(comment.id, { reply: content, author: props.author })
    replies.value[comment.id] = ''
    await load()
  } catch (error) {
    toast(error.message || '回复失败', 'bad', 4000)
  }
}

async function toggleResolve(comment) {
  try {
    await api.updateKnowledgeComment(comment.id, { resolved: !comment.resolved })
    await load()
  } catch (error) {
    toast(error.message || '操作失败', 'bad', 4000)
  }
}

async function remove(comment) {
  try {
    await api.deleteKnowledgeComment(comment.id)
    await load()
  } catch (error) {
    toast(error.message || '删除失败', 'bad', 4000)
  }
}

watch(
  () => props.quote,
  async (value) => {
    quote.value = value || ''
    await nextTick()
    draftRef.value?.focus()
  }
)

watch(
  () => props.docId,
  () => {
    quote.value = ''
    draft.value = ''
    load()
  }
)

onMounted(async () => {
  await load()
  if (props.quote) draftRef.value?.focus()
  emit('ready')
})
</script>

<template>
  <aside class="kpanel kcm">
    <div class="kpanel-head">
      <h3><KbIcon name="comment" :size="16" /> 评论 <span v-if="openCount" class="kbadge">{{ openCount }}</span></h3>
      <div class="kcm-filter">
        <button type="button" :class="{ on: filter === 'open' }" @click="filter = 'open'">未解决</button>
        <button type="button" :class="{ on: filter === 'all' }" @click="filter = 'all'">全部</button>
      </div>
      <button type="button" class="km-x" title="关闭" @click="emit('close')"><KbIcon name="close" :size="16" /></button>
    </div>

    <div class="kpanel-body kcm-body">
      <div v-if="loading" class="kempty"><span class="kspin"></span></div>
      <div v-for="comment in visible" :key="comment.id" class="kcm-item" :class="{ resolved: comment.resolved }">
        <div class="kcm-top">
          <span class="kcm-avatar">{{ (comment.author || '本').slice(0, 1).toUpperCase() }}</span>
          <b>{{ comment.author || '本地用户' }}</b>
          <small>{{ timeAgo(comment.created_at) }}</small>
          <span class="sp"></span>
          <button type="button" class="kcm-act" :title="comment.resolved ? '重新打开' : '解决'" @click="toggleResolve(comment)"><KbIcon name="check" :size="14" /></button>
          <button type="button" class="kcm-act" title="删除" @click="remove(comment)"><KbIcon name="trash" :size="14" /></button>
        </div>
        <div v-if="comment.quote" class="kcm-quote">{{ comment.quote }}</div>
        <p class="kcm-text">{{ comment.content }}</p>
        <div v-for="item in comment.replies" :key="item.id" class="kcm-reply">
          <b>{{ item.author || '本地用户' }}</b>
          <span>{{ item.content }}</span>
        </div>
        <div v-if="!comment.resolved" class="kcm-reply-box">
          <input v-model="replies[comment.id]" class="kinput" placeholder="回复…" @keydown.enter.prevent="reply(comment)" />
          <button type="button" class="kbtn sm" @click="reply(comment)">发送</button>
        </div>
        <div v-else class="kcm-resolved">已解决</div>
      </div>
      <div v-if="!loading && !visible.length" class="kempty">
        <KbIcon name="comment" :size="24" />
        <b>{{ filter === 'open' ? '还没有未解决的评论' : '还没有评论' }}</b>
        <span>选中文字后点击工具栏的评论按钮即可添加</span>
      </div>
    </div>

    <div class="kpanel-foot kcm-foot">
      <div v-if="quote" class="kcm-quote kcm-quote-draft">
        {{ quote }}
        <button type="button" @click="quote = ''"><KbIcon name="close" :size="11" /></button>
      </div>
      <div class="krow">
        <textarea ref="draftRef" v-model="draft" class="ktextarea kcm-input" rows="2" placeholder="输入评论，Ctrl+Enter 发送" @keydown.ctrl.enter.prevent="submit" @keydown.meta.enter.prevent="submit"></textarea>
        <button type="button" class="kbtn primary" :disabled="!draft.trim()" @click="submit">发送</button>
      </div>
    </div>
  </aside>
</template>

<style scoped>
.kcm-body { display: flex; flex-direction: column; gap: 10px; }
.kcm-filter { display: flex; gap: 2px; padding: 2px; border-radius: 8px; background: var(--kb-bg-2); }
.kcm-filter button { border: none; background: transparent; color: var(--kb-muted); font-size: 12px; padding: 3px 9px; border-radius: 6px; cursor: pointer; }
.kcm-filter button.on { background: var(--kb-bg); color: var(--kb-blue); font-weight: 600; box-shadow: 0 1px 2px rgba(31, 35, 41, .08); }
.kcm-item { padding: 11px 12px; border: 1px solid var(--kb-line-soft); border-radius: 11px; background: var(--kb-bg); display: flex; flex-direction: column; gap: 7px; }
.kcm-item.resolved { opacity: .66; }
.kcm-top { display: flex; align-items: center; gap: 7px; font-size: 12.5px; }
.kcm-top b { font-weight: 600; }
.kcm-top small { color: var(--kb-faint); font-size: 11.5px; }
.kcm-top .sp { flex: 1; }
.kcm-avatar { width: 20px; height: 20px; display: grid; place-items: center; border-radius: 50%; background: var(--kb-blue); color: #fff; font-size: 11px; font-weight: 700; }
.kcm-act { width: 24px; height: 24px; display: grid; place-items: center; border: none; border-radius: 6px; background: transparent; color: var(--kb-faint); cursor: pointer; }
.kcm-act:hover { background: var(--kb-hover); color: var(--kb-blue); }
.kcm-quote { padding: 6px 9px; border-left: 3px solid #f5b400; border-radius: 0 7px 7px 0; background: rgba(255, 214, 102, .22); font-size: 12.5px; color: var(--kb-ink-2); max-height: 72px; overflow: auto; white-space: pre-wrap; }
.kcm-text { margin: 0; font-size: 13.5px; line-height: 1.6; white-space: pre-wrap; word-break: break-word; }
.kcm-reply { display: flex; gap: 7px; padding: 6px 9px; border-radius: 8px; background: var(--kb-bg-2); font-size: 12.5px; }
.kcm-reply b { flex: 0 0 auto; color: var(--kb-muted); font-weight: 600; }
.kcm-reply-box { display: flex; gap: 7px; }
.kcm-reply-box .kinput { height: 32px; font-size: 13px; }
.kcm-resolved { font-size: 12px; color: var(--kb-faint); }
.kcm-foot { display: flex; flex-direction: column; gap: 8px; }
.kcm-quote-draft { display: flex; align-items: flex-start; gap: 8px; }
.kcm-quote-draft button { margin-left: auto; border: none; background: transparent; color: var(--kb-faint); cursor: pointer; display: grid; place-items: center; }
.kcm-input { min-height: 54px; max-height: 130px; }
</style>
