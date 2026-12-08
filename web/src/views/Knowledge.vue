<script setup>
import { computed, onMounted, reactive, ref } from 'vue'
import { marked } from 'marked'
import DOMPurify from 'dompurify'
import { api } from '../api/client'
import { toast } from '../stores/app'
import { t } from '../i18n'
import Icon from '../components/Icon.vue'

marked.setOptions({ gfm: true, breaks: true })

const palette = ['#7c6cff', '#3dd6f5', '#3ad9a2', '#f2b968', '#f47787', '#ff78be', '#5f9cf0', '#b18cff']

const config = ref({ enabled: false, base_ids: [] })
const stats = ref({ bases: 0, docs: 0, chars: 0, pinned: 0, recent: [], top_bases: [] })
const bases = ref([])
const loading = ref(false)

const view = ref('home')
const query = ref('')
const activeBase = ref('')
const searching = ref(false)
const searched = ref(false)
const lastQuery = ref('')
const results = ref([])
const resultTerms = ref([])
const resultTook = ref(0)
const resultTotal = ref(0)

const manageBaseId = ref('')
const docs = ref([])
const docsTotal = ref(0)
const docsQuery = ref('')

const editorOpen = ref(false)
const editorMode = ref('create')
const preview = ref(false)
const saving = ref(false)
const form = reactive({ id: '', base_id: '', title: '', content: '', tags: '', pinned: false })
const previewHtml = computed(() => {
  try {
    return DOMPurify.sanitize(marked.parse(form.content || ''))
  } catch {
    return ''
  }
})

const baseModal = ref(false)
const baseForm = reactive({ id: '', name: '', description: '', color: palette[0] })

const confirm = reactive({ open: false, kind: '', id: '', title: '' })

const fileInput = ref(null)

const currentManage = computed(() => bases.value.find((b) => b.id === manageBaseId.value) || null)
const suggestions = computed(() => {
  const items = bases.value.slice(0, 3).map((b) => b.name)
  items.push('产品说明', '操作手册', '常见问题')
  return [...new Set(items)].slice(0, 6)
})

let searchTimer = null
let docsTimer = null
let searchSeq = 0

function baseColor(base) {
  if (!base) return palette[0]
  if (base.color) return base.color
  const seed = base.id || base.name || ''
  let hash = 0
  for (let i = 0; i < seed.length; i += 1) hash = (hash * 31 + seed.charCodeAt(i)) | 0
  return palette[Math.abs(hash) % palette.length]
}
function baseColorBy(id, name) {
  return baseColor(bases.value.find((b) => b.id === id) || { id, name })
}
function gradient(color) {
  return `linear-gradient(135deg, ${color}, color-mix(in srgb, ${color} 52%, #ffffff))`
}
function initial(name) {
  return (name || '?').trim().slice(0, 1).toUpperCase()
}
function baseName(id) {
  return bases.value.find((b) => b.id === id)?.name || '全部'
}
function baseDocCount(id) {
  return bases.value.find((b) => b.id === id)?.doc_count || 0
}
function fmtNum(value) {
  const n = Number(value) || 0
  if (n >= 1000000) return `${(n / 1000000).toFixed(1)}M`
  if (n >= 1000) return `${(n / 1000).toFixed(1)}k`
  return String(n)
}
function fmtDate(value) {
  if (!value) return '—'
  const date = new Date(value)
  if (Number.isNaN(date.getTime())) return String(value).slice(0, 10)
  return date.toLocaleDateString(undefined, { year: 'numeric', month: 'short', day: 'numeric' })
}
function escapeHtml(text) {
  return String(text || '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' })[c])
}
function escapeRe(text) {
  return String(text).replace(/[.*+?^${}()|[\]\\]/g, '\\$&')
}
function highlight(text, terms) {
  const safe = escapeHtml(text)
  const list = [...new Set((terms || []).map((term) => escapeHtml(term)).filter(Boolean))].sort((a, b) => b.length - a.length)
  if (!list.length) return safe
  try {
    return safe.replace(new RegExp(`(${list.map(escapeRe).join('|')})`, 'gi'), '<mark>$1</mark>')
  } catch {
    return safe
  }
}

async function loadConfig() {
  try {
    config.value = await api.knowledgeConfig()
  } catch {
    /* knowledge is optional */
  }
}
async function toggleAI() {
  try {
    config.value = await api.setKnowledgeConfig({ enabled: !config.value.enabled, base_ids: config.value.base_ids || [] })
    toast(config.value.enabled ? '已开启 AI 检索' : '已关闭 AI 检索', 'good', 2600)
  } catch (error) {
    toast(error.message, 'bad', 5000)
  }
}
async function loadStats() {
  try {
    stats.value = await api.knowledgeStats()
  } catch {
    /* keep defaults */
  }
}
async function loadBases() {
  try {
    const res = await api.knowledgeBases()
    bases.value = res.bases || []
  } catch {
    bases.value = []
  }
}
async function refresh() {
  loading.value = true
  try {
    await Promise.all([loadStats(), loadBases()])
    if (manageBaseId.value && !bases.value.some((b) => b.id === manageBaseId.value)) {
      manageBaseId.value = bases.value[0]?.id || ''
    }
    if (activeBase.value && !bases.value.some((b) => b.id === activeBase.value)) {
      activeBase.value = ''
    }
  } finally {
    loading.value = false
  }
}

function onQueryInput() {
  clearTimeout(searchTimer)
  if (!query.value.trim()) {
    resetSearch()
    return
  }
  searchTimer = setTimeout(() => doSearch(), 320)
}
async function doSearch() {
  clearTimeout(searchTimer)
  const q = query.value.trim()
  if (!q) {
    resetSearch()
    return
  }
  const seq = ++searchSeq
  searching.value = true
  searched.value = true
  lastQuery.value = q
  try {
    const res = await api.searchKnowledge({ query: q, base_ids: activeBase.value ? [activeBase.value] : [], limit: 40 })
    if (seq !== searchSeq) return
    results.value = res.hits || []
    resultTerms.value = res.terms || []
    resultTook.value = res.took_ms || 0
    resultTotal.value = res.total || results.value.length
  } catch (error) {
    if (seq === searchSeq) toast(error.message, 'bad', 5000)
  } finally {
    if (seq === searchSeq) searching.value = false
  }
}
function resetSearch() {
  clearTimeout(searchTimer)
  searchSeq += 1
  query.value = ''
  searched.value = false
  results.value = []
  resultTerms.value = []
  resultTotal.value = 0
  lastQuery.value = ''
  searching.value = false
}
function setBaseFilter(id) {
  activeBase.value = id === '' ? '' : activeBase.value === id ? '' : id
  if (query.value.trim()) doSearch()
}
function applySuggestion(text) {
  query.value = text
  doSearch()
}

async function enterManage(baseId) {
  view.value = 'manage'
  const target = baseId || manageBaseId.value || bases.value[0]?.id || ''
  manageBaseId.value = target
  docsQuery.value = ''
  await loadDocs()
}
function selectManage(id) {
  manageBaseId.value = id
  docsQuery.value = ''
  loadDocs()
}
function onDocsQuery() {
  clearTimeout(docsTimer)
  docsTimer = setTimeout(loadDocs, 260)
}
async function loadDocs() {
  if (!manageBaseId.value) {
    docs.value = []
    docsTotal.value = 0
    return
  }
  try {
    const res = await api.knowledgeDocs(manageBaseId.value, { q: docsQuery.value.trim(), limit: 500 })
    docs.value = res.docs || []
    docsTotal.value = res.total || docs.value.length
  } catch {
    docs.value = []
    docsTotal.value = 0
  }
}

function openCreateDoc(baseId) {
  if (!bases.value.length) {
    toast('请先创建一个知识库', 'warn')
    openBaseModal()
    return
  }
  editorMode.value = 'create'
  preview.value = false
  form.id = ''
  form.base_id = baseId || manageBaseId.value || activeBase.value || bases.value[0].id
  form.title = ''
  form.content = ''
  form.tags = ''
  form.pinned = false
  editorOpen.value = true
}
async function openDoc(id) {
  try {
    const doc = await api.knowledgeDoc(id)
    editorMode.value = 'edit'
    preview.value = false
    form.id = doc.id
    form.base_id = doc.base_id
    form.title = doc.title
    form.content = doc.content
    form.tags = (doc.tags || []).join(', ')
    form.pinned = Boolean(doc.pinned)
    editorOpen.value = true
  } catch (error) {
    toast(error.message, 'bad', 5000)
  }
}
async function saveDoc() {
  if (!form.base_id) {
    toast('请选择知识库', 'bad')
    return
  }
  if (!form.content.trim()) {
    toast('内容不能为空', 'bad')
    return
  }
  saving.value = true
  const payload = {
    title: form.title.trim(),
    content: form.content,
    tags: form.tags,
    pinned: form.pinned
  }
  try {
    if (editorMode.value === 'edit') {
      await api.updateKnowledgeDoc(form.id, { ...payload, base_id: form.base_id })
      toast('已保存', 'good')
    } else {
      await api.addKnowledgeDocText(form.base_id, payload)
      toast('文档已创建', 'good')
    }
    editorOpen.value = false
    await refresh()
    if (view.value === 'manage') await loadDocs()
    if (searched.value && query.value.trim()) await doSearch()
  } catch (error) {
    toast(error.message, 'bad', 6000)
  } finally {
    saving.value = false
  }
}
async function copyDoc(id) {
  try {
    await api.duplicateKnowledgeDoc(id)
    toast('已复制为副本', 'good')
    await refresh()
    if (view.value === 'manage') await loadDocs()
    if (searched.value) await doSearch()
  } catch (error) {
    toast(error.message, 'bad', 6000)
  }
}
function askDeleteDoc(doc) {
  confirm.open = true
  confirm.kind = 'doc'
  confirm.id = doc.id
  confirm.title = doc.title || '未命名文档'
}
function askDeleteBase(base) {
  if (!base?.id) return
  confirm.open = true
  confirm.kind = 'base'
  confirm.id = base.id
  confirm.title = base.name || '未命名知识库'
}
async function confirmDelete() {
  const { kind, id } = confirm
  try {
    if (kind === 'base') {
      await api.deleteKnowledgeBase(id)
      if (manageBaseId.value === id) manageBaseId.value = ''
      toast('知识库已删除', 'good')
    } else {
      await api.deleteKnowledgeDoc(id)
      if (editorOpen.value && form.id === id) editorOpen.value = false
      toast('文档已删除', 'good')
    }
    confirm.open = false
    await refresh()
    if (view.value === 'manage') await loadDocs()
    if (searched.value && query.value.trim()) await doSearch()
  } catch (error) {
    toast(error.message, 'bad', 6000)
  }
}

function openBaseModal(base) {
  baseForm.id = base?.id || ''
  baseForm.name = base?.name || ''
  baseForm.description = base?.description || ''
  baseForm.color = base?.color || palette[bases.value.length % palette.length]
  baseModal.value = true
}
async function saveBase() {
  const name = baseForm.name.trim()
  if (!name) {
    toast('名称不能为空', 'bad')
    return
  }
  saving.value = true
  try {
    if (baseForm.id) {
      await api.updateKnowledgeBase(baseForm.id, { name, description: baseForm.description, color: baseForm.color })
      toast('已保存', 'good')
    } else {
      const created = await api.createKnowledgeBase({ name, description: baseForm.description, color: baseForm.color })
      manageBaseId.value = created.id
      toast('知识库已创建', 'good')
    }
    baseModal.value = false
    await refresh()
    if (view.value === 'manage') await loadDocs()
  } catch (error) {
    toast(error.message, 'bad', 6000)
  } finally {
    saving.value = false
  }
}

function pickFile() {
  if (view.value === 'manage' && !manageBaseId.value) {
    toast('请先选择知识库', 'warn')
    return
  }
  if (!bases.value.length) {
    toast('请先创建一个知识库', 'warn')
    openBaseModal()
    return
  }
  fileInput.value?.click()
}
async function uploadFile(event) {
  const file = event.target.files?.[0]
  event.target.value = ''
  if (!file) return
  const baseId = view.value === 'manage' ? manageBaseId.value : activeBase.value || manageBaseId.value || bases.value[0]?.id
  if (!baseId) {
    toast('请先选择一个知识库', 'warn')
    return
  }
  loading.value = true
  try {
    await api.addKnowledgeDocFile(baseId, file)
    toast('文件已导入', 'good')
    await refresh()
    if (view.value === 'manage') await loadDocs()
    if (searched.value && query.value.trim()) await doSearch()
  } catch (error) {
    toast(error.message, 'bad', 7000)
  } finally {
    loading.value = false
  }
}

onMounted(async () => {
  await loadConfig()
  await refresh()
  manageBaseId.value = bases.value[0]?.id || ''
})
</script>

<template>
  <div class="page kb">
    <header class="hero">
      <div class="hero-glow" aria-hidden="true"></div>
      <div class="hero-top">
        <div class="hero-main">
          <div class="kicker"><Icon name="book" :size="13" /> {{ t('kb.kicker', {}, '本地知识库') }}</div>
          <h1>{{ t('kb.title', {}, '知识库') }}</h1>
          <p>{{ t('kb.subtitle', {}, '本地优先的团队知识系统：智能检索、随手编辑、AI 随取随用。') }}</p>
          <div class="hero-chips">
            <span class="chip"><Icon name="database" :size="13" /> {{ stats.bases }} 知识库</span>
            <span class="chip"><Icon name="file" :size="13" /> {{ fmtNum(stats.docs) }} 文档</span>
            <span class="chip"><Icon name="layers" :size="13" /> {{ fmtNum(stats.chars) }} 字</span>
            <button class="chip ai" :class="{ on: config.enabled }" title="点击切换 AI 检索" @click="toggleAI"><span class="dot"></span>{{ config.enabled ? 'AI 检索已开启' : 'AI 检索未开启' }}</button>
          </div>
        </div>
        <div class="hero-actions">
          <button class="btn ghost" :disabled="loading" @click="pickFile"><Icon name="upload" :size="15" /> 导入文件</button>
          <button class="btn primary" @click="openCreateDoc()"><Icon name="plus" :size="15" /> 新建文档</button>
        </div>
      </div>

      <div v-if="view === 'home'" class="search-zone">
        <div class="search-box">
          <Icon name="search" :size="20" class="s-ico" />
          <input v-model="query" :placeholder="t('kb.searchPh', {}, '搜索全部知识库，回车开始检索…')" @input="onQueryInput" @keydown.enter="doSearch" />
          <button v-if="query" class="clear" title="清空" @click="resetSearch"><Icon name="close" :size="15" /></button>
          <button class="go" :disabled="searching" @click="doSearch"><Icon name="search" :size="16" /> {{ searching ? '检索中' : '检索' }}</button>
        </div>
        <div class="filters">
          <button class="filter-chip" :class="{ active: !activeBase }" @click="setBaseFilter('')">全部知识库</button>
          <button v-for="b in bases" :key="b.id" class="filter-chip" :class="{ active: activeBase === b.id }" @click="setBaseFilter(b.id)">
            <span class="cdot" :style="{ background: baseColor(b) }"></span>{{ b.name }}
          </button>
          <span v-if="!bases.length" class="filters-hint">还没有知识库，先创建一个吧</span>
        </div>
      </div>
    </header>

    <div class="viewbar">
      <div class="segmented">
        <button :class="{ active: view === 'home' }" @click="view = 'home'"><Icon name="search" :size="15" /> 检索</button>
        <button :class="{ active: view === 'manage' }" @click="enterManage()"><Icon name="folder" :size="15" /> 文档管理</button>
      </div>
      <span class="viewbar-hint">{{ view === 'home' ? '输入关键词，回车即可检索全部本地资料' : '在本地整理你的知识资产，随改随存' }}</span>
    </div>

    <section v-if="view === 'home' && searched" class="results">
      <div class="results-head">
        <div class="results-title">
          <Icon name="search" :size="16" />
          <b>“{{ lastQuery }}”</b>
          <span class="muted">{{ resultTotal }} 条结果 · {{ resultTook }}ms</span>
          <span v-if="activeBase" class="scope">范围：{{ baseName(activeBase) }}</span>
        </div>
        <button class="btn sm ghost" @click="resetSearch"><Icon name="close" :size="14" /> 返回首页</button>
      </div>

      <div v-if="searching && !results.length" class="empty big">
        <span class="spin"><Icon name="refresh" :size="24" /></span>
        <b>正在检索…</b>
        <p>在全部本地文档中查找相关内容。</p>
      </div>
      <div v-else-if="!results.length" class="empty big">
        <Icon name="search" :size="30" />
        <b>没有找到相关内容</b>
        <p>换个关键词，或到「文档管理」里补充资料。</p>
        <button class="btn primary sm" @click="openCreateDoc()"><Icon name="plus" :size="14" /> 新建文档</button>
      </div>
      <div v-else class="result-list">
        <article v-for="hit in results" :key="hit.id" class="result">
          <div class="result-top">
            <button class="result-title" @click="openDoc(hit.id)">{{ hit.title }}</button>
            <span v-if="hit.pinned" class="pin-badge"><Icon name="pin" :size="12" /> 置顶</span>
            <span class="score muted">{{ hit.score }}</span>
          </div>
          <p class="result-snippet" v-html="highlight(hit.snippet, resultTerms)"></p>
          <div class="result-foot">
            <span class="base-badge"><span class="cdot" :style="{ background: baseColorBy(hit.base_id, hit.base_name) }"></span>{{ hit.base_name || '未分组' }}</span>
            <span class="meta"><Icon name="clock" :size="12" /> {{ fmtDate(hit.updated_at) }}</span>
            <span v-if="hit.tags && hit.tags.length" class="tags">
              <span v-for="tag in hit.tags" :key="tag" class="tag">#{{ tag }}</span>
            </span>
            <span class="sp"></span>
            <div class="row-actions">
              <button class="pill-btn" @click="openDoc(hit.id)"><Icon name="edit" :size="14" /> 编辑</button>
              <button class="pill-btn" title="复制" @click="copyDoc(hit.id)"><Icon name="copy" :size="14" /></button>
              <button class="pill-btn danger" @click="askDeleteDoc(hit)"><Icon name="trash" :size="14" /> 删除</button>
            </div>
          </div>
        </article>
      </div>
    </section>

    <section v-else-if="view === 'home'" class="dashboard">
      <div class="stat-row">
        <div class="stat">
          <span class="stat-ico"><Icon name="database" :size="18" /></span>
          <div class="stat-body"><b>{{ stats.bases }}</b><span>知识库</span></div>
        </div>
        <div class="stat">
          <span class="stat-ico c2"><Icon name="file" :size="18" /></span>
          <div class="stat-body"><b>{{ fmtNum(stats.docs) }}</b><span>文档</span></div>
        </div>
        <div class="stat">
          <span class="stat-ico c3"><Icon name="layers" :size="18" /></span>
          <div class="stat-body"><b>{{ fmtNum(stats.chars) }}</b><span>知识字数</span></div>
        </div>
        <div class="stat">
          <span class="stat-ico c4"><Icon name="sparkles" :size="18" /></span>
          <div class="stat-body"><b>{{ config.enabled ? '已开启' : '未开启' }}</b><span>AI 检索</span></div>
        </div>
      </div>

      <div class="dash-grid">
        <section class="panel collection">
          <div class="panel-head">
            <div class="panel-title"><Icon name="database" :size="16" /> 我的知识库</div>
            <button class="link-btn" @click="openBaseModal()"><Icon name="plus" :size="14" /> 新建</button>
          </div>
          <div class="base-grid">
            <article v-for="b in bases" :key="b.id" class="base-card" @click="enterManage(b.id)">
              <div class="base-card-top">
                <span class="base-avatar" :style="{ background: gradient(baseColor(b)) }">{{ initial(b.name) }}</span>
                <div class="base-card-id">
                  <b class="truncate">{{ b.name }}</b>
                  <span class="muted truncate">{{ b.doc_count }} 篇 · 更新 {{ fmtDate(b.updated_at) }}</span>
                </div>
              </div>
              <p class="base-desc clamp2">{{ b.description || '暂无描述，点击进入整理文档' }}</p>
              <div class="base-card-foot" @click.stop>
                <span class="link-btn" @click="enterManage(b.id)">打开 <Icon name="arrow-right" :size="12" /></span>
                <div class="row-actions">
                  <button class="icon-btn" title="编辑" @click="openBaseModal(b)"><Icon name="edit" :size="14" /></button>
                  <button class="icon-btn danger" title="删除" @click="askDeleteBase(b)"><Icon name="trash" :size="14" /></button>
                </div>
              </div>
            </article>
            <button class="base-card create" @click="openBaseModal()">
              <span class="base-avatar ghost"><Icon name="plus" :size="20" /></span>
              <div class="base-card-id"><b>新建知识库</b><span class="muted">按主题组织资料</span></div>
            </button>
          </div>
        </section>

        <section class="panel recent">
          <div class="panel-head">
            <div class="panel-title"><Icon name="clock" :size="16" /> 最近更新</div>
            <button class="link-btn" @click="enterManage()">全部 <Icon name="arrow-right" :size="13" /></button>
          </div>
          <div v-if="stats.recent && stats.recent.length" class="recent-list">
            <article v-for="doc in stats.recent" :key="doc.id" class="recent-row">
              <span class="recent-ico" :class="{ pin: doc.pinned }"><Icon :name="doc.pinned ? 'pin' : 'file'" :size="15" /></span>
              <div class="recent-main" @click="openDoc(doc.id)">
                <b class="truncate">{{ doc.title }}</b>
                <span class="muted truncate">{{ doc.base_name || '未分组' }} · {{ fmtDate(doc.updated_at) }}</span>
              </div>
              <div class="row-actions">
                <button class="icon-btn" title="编辑" @click="openDoc(doc.id)"><Icon name="edit" :size="14" /></button>
                <button class="icon-btn danger" title="删除" @click="askDeleteDoc(doc)"><Icon name="trash" :size="14" /></button>
              </div>
            </article>
          </div>
          <div v-else class="empty">
            <Icon name="file" :size="26" />
            <b>还没有文档</b>
            <p>新建一篇，或导入 txt / md / pdf / docx。</p>
            <button class="btn primary sm" @click="openCreateDoc()"><Icon name="plus" :size="14" /> 新建文档</button>
          </div>
        </section>
      </div>

      <section class="panel quick">
        <div class="panel-head"><div class="panel-title"><Icon name="sparkles" :size="16" /> 试试这样搜</div></div>
        <div class="quick-chips">
          <button v-for="item in suggestions" :key="item" @click="applySuggestion(item)"><Icon name="search" :size="13" /> {{ item }}</button>
        </div>
      </section>
    </section>

    <section v-else class="manage">
      <aside class="manage-side panel">
        <div class="panel-head">
          <div class="panel-title"><Icon name="database" :size="16" /> 知识库</div>
          <button class="link-btn" @click="openBaseModal()"><Icon name="plus" :size="14" /> 新建</button>
        </div>
        <div class="side-list">
          <button
            v-for="b in bases"
            :key="b.id"
            class="side-item"
            :class="{ active: manageBaseId === b.id }"
            @click="selectManage(b.id)"
          >
            <span class="cdot big" :style="{ background: baseColor(b) }"></span>
            <span class="side-meta"><b class="truncate">{{ b.name }}</b><span class="muted">{{ b.doc_count }} 篇</span></span>
            <span class="side-acts" @click.stop>
              <button class="icon-btn" title="编辑" @click="openBaseModal(b)"><Icon name="edit" :size="13" /></button>
              <button class="icon-btn danger" title="删除" @click="askDeleteBase(b)"><Icon name="trash" :size="13" /></button>
            </span>
          </button>
          <div v-if="!bases.length" class="empty-sm">还没有知识库</div>
        </div>
      </aside>

      <section class="manage-main panel">
        <template v-if="currentManage">
          <div class="manage-head">
            <div class="manage-title">
              <span class="base-avatar sm" :style="{ background: gradient(baseColor(currentManage)) }">{{ initial(currentManage.name) }}</span>
              <div>
                <b>{{ currentManage.name }}</b>
                <p class="muted">{{ currentManage.description || '暂无描述' }}</p>
              </div>
            </div>
            <div class="manage-actions">
              <button class="btn sm ghost" @click="pickFile"><Icon name="upload" :size="14" /> 导入</button>
              <button class="btn sm primary" @click="openCreateDoc(currentManage.id)"><Icon name="plus" :size="14" /> 新建文档</button>
            </div>
          </div>
          <div class="manage-toolbar">
            <div class="search-sm">
              <Icon name="search" :size="15" />
              <input v-model="docsQuery" placeholder="在当前知识库中搜索" @input="onDocsQuery" />
              <button v-if="docsQuery" class="clear" @click="docsQuery = ''; loadDocs()"><Icon name="close" :size="13" /></button>
            </div>
            <span class="muted">{{ docsTotal }} 篇</span>
          </div>

          <div v-if="docs.length" class="doc-table">
            <article v-for="doc in docs" :key="doc.id" class="doc-item">
              <span class="doc-ico" :class="{ pin: doc.pinned }"><Icon :name="doc.pinned ? 'pin' : 'file'" :size="15" /></span>
              <div class="doc-main" @click="openDoc(doc.id)">
                <div class="doc-title-row">
                  <b class="truncate">{{ doc.title }}</b>
                  <span v-for="tag in doc.tags" :key="tag" class="tag">#{{ tag }}</span>
                </div>
                <span class="muted clamp1">{{ doc.summary || '—' }}</span>
              </div>
              <span class="doc-size muted">{{ fmtNum(doc.size) }} 字</span>
              <span class="doc-date muted">{{ fmtDate(doc.updated_at) }}</span>
              <div class="row-actions">
                <button class="icon-btn" title="编辑" @click="openDoc(doc.id)"><Icon name="edit" :size="14" /></button>
                <button class="icon-btn" title="复制" @click="copyDoc(doc.id)"><Icon name="copy" :size="14" /></button>
                <button class="icon-btn danger" title="删除" @click="askDeleteDoc(doc)"><Icon name="trash" :size="14" /></button>
              </div>
            </article>
          </div>
          <div v-else class="empty big">
            <Icon name="file" :size="28" />
            <b>{{ docsQuery ? '没有匹配的文档' : '这个知识库还是空的' }}</b>
            <p>{{ docsQuery ? '换个关键词试试。' : '新建文档或导入文件，开始积累知识。' }}</p>
            <button class="btn primary sm" @click="openCreateDoc(currentManage.id)"><Icon name="plus" :size="14" /> 新建文档</button>
          </div>
        </template>
        <div v-else class="empty big">
          <Icon name="database" :size="28" />
          <b>先创建一个知识库</b>
          <p>知识库用于按主题组织文档，便于检索与分享。</p>
          <button class="btn primary sm" @click="openBaseModal()">新建知识库</button>
        </div>
      </section>
    </section>

    <!-- 文档编辑器 -->
    <div v-if="editorOpen" class="overlay" @click.self="editorOpen = false">
      <div class="modal editor-modal">
        <div class="modal-head">
          <h3><Icon :name="editorMode === 'edit' ? 'edit' : 'plus'" :size="16" /> {{ editorMode === 'edit' ? '编辑文档' : '新建文档' }}</h3>
          <div class="modal-head-actions">
            <div class="segmented mini">
              <button :class="{ active: !preview }" @click="preview = false"><Icon name="edit" :size="13" /> 编辑</button>
              <button :class="{ active: preview }" @click="preview = true"><Icon name="eye" :size="13" /> 预览</button>
            </div>
            <button class="icon-x" @click="editorOpen = false"><Icon name="close" :size="16" /></button>
          </div>
        </div>
        <div class="modal-body editor-body">
          <div class="editor-meta">
            <input v-model="form.title" class="title-input" placeholder="文档标题" />
            <div class="editor-meta-row">
              <select v-model="form.base_id" class="select">
                <option v-for="b in bases" :key="b.id" :value="b.id">{{ b.name }}</option>
              </select>
              <input v-model="form.tags" class="tags-input" placeholder="标签，用逗号分隔" />
              <label class="checkbox"><input v-model="form.pinned" type="checkbox" /> 置顶</label>
            </div>
          </div>
          <div class="editor-area">
            <textarea v-if="!preview" v-model="form.content" class="content-input" placeholder="在这里撰写内容，支持 Markdown；也可以直接粘贴，或从文件导入。"></textarea>
            <div v-else class="preview markdown-body" v-html="previewHtml || '<p class=\'muted\'>暂无内容</p>'"></div>
          </div>
          <div class="editor-note muted">{{ fmtNum(form.content.length) }} 字符 · 保存在本机</div>
        </div>
        <div class="modal-foot">
          <button v-if="editorMode === 'edit'" class="btn danger ghost" @click="askDeleteDoc({ id: form.id, title: form.title })"><Icon name="trash" :size="14" /> 删除</button>
          <span class="sp"></span>
          <button class="btn ghost" @click="editorOpen = false">取消</button>
          <button class="btn primary" :disabled="saving" @click="saveDoc"><Icon name="save" :size="14" /> {{ saving ? '保存中…' : '保存' }}</button>
        </div>
      </div>
    </div>

    <!-- 知识库编辑 -->
    <div v-if="baseModal" class="overlay" @click.self="baseModal = false">
      <div class="modal sm">
        <div class="modal-head">
          <h3><Icon name="database" :size="16" /> {{ baseForm.id ? '编辑知识库' : '新建知识库' }}</h3>
          <button class="icon-x" @click="baseModal = false"><Icon name="close" :size="16" /></button>
        </div>
        <div class="modal-body">
          <label class="field"><span>名称</span><input v-model="baseForm.name" placeholder="例如：产品知识库" /></label>
          <label class="field"><span>描述</span><textarea v-model="baseForm.description" rows="2" placeholder="这个知识库收录什么内容…"></textarea></label>
          <label class="field">
            <span>主题色</span>
            <div class="swatches">
              <button v-for="c in palette" :key="c" class="swatch" :class="{ active: baseForm.color === c }" :style="{ background: c }" @click="baseForm.color = c"></button>
            </div>
          </label>
        </div>
        <div class="modal-foot">
          <button v-if="baseForm.id" class="btn danger ghost" @click="askDeleteBase(baseForm)">删除</button>
          <span class="sp"></span>
          <button class="btn ghost" @click="baseModal = false">取消</button>
          <button class="btn primary" :disabled="saving" @click="saveBase"><Icon name="save" :size="14" /> 保存</button>
        </div>
      </div>
    </div>

    <!-- 删除确认 -->
    <div v-if="confirm.open" class="overlay" @click.self="confirm.open = false">
      <div class="modal sm">
        <div class="modal-head">
          <h3><span class="warn-dot"><Icon name="alert" :size="15" /></span>确认删除</h3>
          <button class="icon-x" @click="confirm.open = false"><Icon name="close" :size="16" /></button>
        </div>
        <div class="modal-body">
          <p v-if="confirm.kind === 'base'" class="confirm-text">删除知识库「{{ confirm.title }}」及其全部 {{ baseDocCount(confirm.id) }} 篇文档？此操作不可撤销。</p>
          <p v-else class="confirm-text">删除文档「{{ confirm.title }}」？此操作不可撤销。</p>
        </div>
        <div class="modal-foot">
          <button class="btn ghost" @click="confirm.open = false">取消</button>
          <button class="btn danger solid" @click="confirmDelete"><Icon name="trash" :size="14" /> 删除</button>
        </div>
      </div>
    </div>

    <input
      ref="fileInput"
      type="file"
      hidden
      accept=".txt,.md,.markdown,.pdf,.docx,.html,.htm,.json,.csv,.log,.xml,.yaml,.yml,text/*,application/pdf"
      @change="uploadFile"
    />
  </div>
</template>

<style scoped>
.kb { padding-bottom: 80px; }

/* Hero */
.hero { position: relative; overflow: hidden; border: 1px solid var(--line); border-radius: var(--radius-xl, 22px); background: linear-gradient(135deg, var(--brand-soft), transparent 58%), var(--surface); padding: 26px; }
.hero-glow { position: absolute; inset: -45% -6% auto auto; width: 420px; height: 420px; background: var(--brand-gradient-vivid, var(--brand)); filter: blur(90px); opacity: .16; pointer-events: none; }
.hero-top { position: relative; display: flex; align-items: flex-start; justify-content: space-between; gap: 18px; }
.hero-main { min-width: 0; }
.kicker { display: inline-flex; align-items: center; gap: 6px; font-size: 10.5px; letter-spacing: .16em; text-transform: uppercase; font-weight: 680; color: var(--brand); margin-bottom: 10px; }
.hero h1 { margin: 0 0 6px; font-size: clamp(26px, 2.8vw, 36px); letter-spacing: -.035em; background: var(--brand-gradient, none); -webkit-background-clip: text; background-clip: text; -webkit-text-fill-color: transparent; }
.hero p { margin: 0; color: var(--muted); font-size: 13px; max-width: 560px; }
.hero-chips { display: flex; flex-wrap: wrap; gap: 8px; margin-top: 14px; }
.chip { display: inline-flex; align-items: center; gap: 6px; font-size: 12px; padding: 5px 11px; border-radius: var(--radius-pill, 999px); border: 1px solid var(--line); background: color-mix(in srgb, var(--surface) 70%, transparent); color: var(--ink-2); }
.chip.ai { cursor: pointer; font-family: inherit; }
.chip.ai:hover { border-color: var(--brand-line); color: var(--ink); }
.chip.ai .dot { width: 7px; height: 7px; border-radius: 50%; background: var(--muted); }
.chip.ai.on { color: var(--ink); border-color: var(--brand-line); }
.chip.ai.on .dot { background: var(--good); box-shadow: 0 0 8px var(--good); }
.hero-actions { position: relative; display: flex; gap: 8px; flex-shrink: 0; }

/* Search */
.search-zone { position: relative; margin-top: 22px; }
.search-box { display: flex; align-items: center; gap: 10px; padding: 8px 8px 8px 16px; border: 1px solid var(--line-strong); border-radius: var(--radius-pill, 999px); background: var(--surface); box-shadow: var(--shadow-card, none); transition: border-color .16s, box-shadow .16s; }
.search-box:focus-within { border-color: var(--brand); box-shadow: 0 0 0 4px var(--brand-soft), var(--shadow-card, none); }
.s-ico { color: var(--muted); flex-shrink: 0; }
.search-box input { flex: 1; min-width: 0; border: none; background: transparent; color: var(--ink); font-size: 15px; padding: 10px 0; }
.search-box input:focus { outline: none; }
.clear { border: none; background: transparent; color: var(--muted); cursor: pointer; width: 30px; height: 30px; border-radius: 50%; display: grid; place-items: center; flex-shrink: 0; }
.clear:hover { background: var(--surface-2); color: var(--ink); }
.go { display: inline-flex; align-items: center; gap: 7px; border: none; background: var(--brand-gradient, var(--brand)); color: #fff; padding: 11px 22px; border-radius: var(--radius-pill, 999px); font-size: 13.5px; font-weight: 600; cursor: pointer; flex-shrink: 0; transition: filter .15s; }
.go:hover:not(:disabled) { filter: brightness(1.07); }
.go:disabled { opacity: .7; cursor: default; }
.filters { display: flex; flex-wrap: wrap; gap: 7px; margin-top: 12px; }
.filter-chip { display: inline-flex; align-items: center; gap: 6px; border: 1px solid var(--line); background: color-mix(in srgb, var(--surface) 60%, transparent); color: var(--muted); padding: 5px 12px; border-radius: var(--radius-pill, 999px); font-size: 12px; cursor: pointer; transition: .15s; }
.filter-chip:hover { color: var(--ink); border-color: var(--brand-line); }
.filter-chip.active { color: var(--brand); border-color: var(--brand-line); background: var(--brand-soft); font-weight: 600; }
.filters-hint { font-size: 12px; color: var(--muted); align-self: center; }
.cdot { width: 8px; height: 8px; border-radius: 50%; flex-shrink: 0; }
.cdot.big { width: 10px; height: 10px; }

/* View switch */
.viewbar { display: flex; align-items: center; justify-content: space-between; gap: 12px; margin: 18px 0 6px; }
.segmented { display: inline-flex; gap: 4px; padding: 4px; border: 1px solid var(--line); border-radius: var(--radius-pill, 999px); background: var(--surface-2); }
.segmented button { display: inline-flex; align-items: center; gap: 7px; border: none; background: transparent; color: var(--muted); padding: 8px 20px; border-radius: var(--radius-pill, 999px); cursor: pointer; font-size: 13.5px; font-weight: 550; transition: .18s; }
.segmented button.active { background: var(--brand-gradient, var(--brand)); color: #fff; box-shadow: var(--shadow-card, none); }
.segmented.mini { padding: 3px; }
.segmented.mini button { padding: 5px 12px; font-size: 12px; }
.viewbar-hint { color: var(--muted); font-size: 12px; }

/* Panels */
.panel { border: 1px solid var(--line); border-radius: var(--radius-lg, 16px); background: var(--surface); padding: 16px; }
.panel-head { display: flex; align-items: center; justify-content: space-between; gap: 8px; margin-bottom: 14px; }
.panel-title { display: flex; align-items: center; gap: 8px; font-size: 13.5px; font-weight: 650; }
.panel-title svg { color: var(--brand); }
.link-btn { display: inline-flex; align-items: center; gap: 5px; border: none; background: transparent; color: var(--brand); font-size: 12.5px; font-weight: 550; cursor: pointer; padding: 4px 6px; border-radius: 7px; }
.link-btn:hover { background: var(--brand-soft); }
.muted { color: var(--muted); font-size: 12px; }
.sp { flex: 1; }
.truncate { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.clamp1 { display: -webkit-box; -webkit-line-clamp: 1; -webkit-box-orient: vertical; overflow: hidden; }
.clamp2 { display: -webkit-box; -webkit-line-clamp: 2; -webkit-box-orient: vertical; overflow: hidden; }

/* Dashboard */
.dashboard { display: flex; flex-direction: column; gap: 16px; margin-top: 14px; }
.stat-row { display: grid; grid-template-columns: repeat(4, 1fr); gap: 12px; }
.stat { display: flex; align-items: center; gap: 12px; padding: 14px 16px; border: 1px solid var(--line); border-radius: var(--radius-lg, 16px); background: var(--surface); box-shadow: var(--shadow-card, none); }
.stat-ico { width: 40px; height: 40px; border-radius: 12px; display: grid; place-items: center; background: var(--brand-soft); color: var(--brand); flex-shrink: 0; }
.stat-ico.c2 { background: color-mix(in srgb, var(--brand-2) 16%, transparent); color: var(--brand-2); }
.stat-ico.c3 { background: var(--good-soft); color: var(--good); }
.stat-ico.c4 { background: var(--warn-soft); color: var(--warn); }
.stat-body { display: flex; flex-direction: column; line-height: 1.25; }
.stat-body b { font-size: 19px; letter-spacing: -.02em; }
.stat-body span { color: var(--muted); font-size: 12px; }

.dash-grid { display: grid; grid-template-columns: 1.55fr 1fr; gap: 16px; align-items: start; }
.base-grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(230px, 1fr)); gap: 12px; }
.base-card { display: flex; flex-direction: column; gap: 10px; padding: 14px; border: 1px solid var(--line); border-radius: var(--radius-md, 12px); background: var(--surface-2); cursor: pointer; text-align: left; color: var(--ink); transition: transform .16s, border-color .16s, box-shadow .16s; }
.base-card:hover { transform: translateY(-2px); border-color: var(--brand-line); box-shadow: var(--shadow-card, none); }
.base-card-top { display: flex; align-items: center; gap: 10px; }
.base-avatar { width: 38px; height: 38px; border-radius: 11px; display: grid; place-items: center; color: #fff; font-weight: 700; font-size: 16px; flex-shrink: 0; box-shadow: inset 0 0 0 1px rgba(255,255,255,.18); }
.base-avatar.sm { width: 40px; height: 40px; font-size: 16px; }
.base-avatar.ghost { background: var(--surface-3); color: var(--muted); box-shadow: none; }
.base-card-id { flex: 1; min-width: 0; display: flex; flex-direction: column; line-height: 1.35; }
.base-card-id b { font-size: 13.5px; }
.base-desc { margin: 0; color: var(--muted); font-size: 12px; line-height: 1.5; min-height: 18px; }
.base-card-foot { display: flex; align-items: center; justify-content: space-between; gap: 8px; margin-top: auto; }
.base-card.create { flex-direction: row; align-items: center; border-style: dashed; background: transparent; }
.base-card.create:hover { background: var(--surface-2); }
.row-actions { display: flex; gap: 2px; }
.icon-btn { border: none; background: transparent; color: var(--muted); cursor: pointer; width: 30px; height: 30px; border-radius: 8px; display: grid; place-items: center; transition: .14s; flex-shrink: 0; }
.icon-btn:hover { background: var(--surface-3); color: var(--ink); }
.icon-btn.danger:hover { background: var(--bad-soft); color: var(--bad); }
.pill-btn { display: inline-flex; align-items: center; gap: 5px; border: 1px solid var(--line); background: var(--surface-2); color: var(--ink-2); cursor: pointer; padding: 5px 11px; border-radius: var(--radius-pill, 999px); font-size: 12px; font-weight: 550; font-family: inherit; transition: .14s; }
.pill-btn:hover { border-color: var(--brand-line); color: var(--brand); background: var(--brand-soft); }
.pill-btn.danger { color: var(--muted); }
.pill-btn.danger:hover { border-color: var(--bad, #e5534b); color: var(--bad, #e5534b); background: var(--bad-soft); }

.recent-list { display: flex; flex-direction: column; gap: 4px; }
.recent-row { display: flex; align-items: center; gap: 10px; padding: 8px; border-radius: 10px; transition: background .14s; }
.recent-row:hover { background: var(--surface-2); }
.recent-ico { width: 32px; height: 32px; border-radius: 9px; display: grid; place-items: center; background: var(--surface-3); color: var(--muted); flex-shrink: 0; }
.recent-ico.pin { background: var(--brand-soft); color: var(--brand); }
.recent-main { flex: 1; min-width: 0; display: flex; flex-direction: column; cursor: pointer; line-height: 1.35; }
.recent-main b { font-size: 13px; }
.recent-main .muted { font-size: 11.5px; }

.quick .quick-chips { display: flex; flex-wrap: wrap; gap: 8px; }
.quick-chips button { display: inline-flex; align-items: center; gap: 6px; border: 1px solid var(--line); background: var(--surface-2); color: var(--ink-2); padding: 7px 13px; border-radius: var(--radius-pill, 999px); font-size: 12.5px; cursor: pointer; transition: .15s; }
.quick-chips button:hover { border-color: var(--brand-line); color: var(--brand); background: var(--brand-soft); }

/* Search results */
.results { margin-top: 14px; }
.results-head { display: flex; align-items: center; justify-content: space-between; gap: 10px; margin-bottom: 14px; flex-wrap: wrap; }
.results-title { display: flex; align-items: center; gap: 9px; font-size: 13.5px; flex-wrap: wrap; }
.results-title svg { color: var(--brand); }
.results-title b { font-size: 15px; }
.scope { font-size: 12px; color: var(--brand); background: var(--brand-soft); padding: 2px 9px; border-radius: var(--radius-pill, 999px); }
.result-list { display: flex; flex-direction: column; gap: 12px; }
.result { border: 1px solid var(--line); border-radius: var(--radius-lg, 16px); background: var(--surface); padding: 16px 18px; transition: border-color .16s, box-shadow .16s; }
.result:hover { border-color: var(--brand-line); box-shadow: var(--shadow-card, none); }
.result-top { display: flex; align-items: center; gap: 10px; }
.result-title { flex: 1; min-width: 0; border: none; background: transparent; color: var(--ink); font-size: 15.5px; font-weight: 650; text-align: left; cursor: pointer; padding: 0; letter-spacing: -.01em; }
.result-title:hover { color: var(--brand); }
.pin-badge { display: inline-flex; align-items: center; gap: 4px; font-size: 11px; color: var(--brand); border: 1px solid var(--brand-line); background: var(--brand-soft); padding: 2px 8px; border-radius: var(--radius-pill, 999px); flex-shrink: 0; }
.score { font-size: 11px; font-variant-numeric: tabular-nums; }
.result-snippet { margin: 8px 0 12px; color: var(--ink-2); font-size: 13px; line-height: 1.65; }
.result-snippet :deep(mark) { background: color-mix(in srgb, var(--warn) 34%, transparent); color: var(--ink); border-radius: 3px; padding: 0 2px; }
.result-foot { display: flex; align-items: center; gap: 12px; flex-wrap: wrap; }
.base-badge { display: inline-flex; align-items: center; gap: 6px; font-size: 11.5px; color: var(--ink-2); background: var(--surface-2); border: 1px solid var(--line); padding: 3px 9px; border-radius: var(--radius-pill, 999px); }
.meta { display: inline-flex; align-items: center; gap: 4px; color: var(--muted); font-size: 11.5px; }
.tags { display: flex; flex-wrap: wrap; gap: 5px; }
.tag { font-size: 11px; color: var(--brand); background: var(--brand-soft); padding: 2px 8px; border-radius: var(--radius-pill, 999px); }

/* Empty / spin */
.empty { display: flex; flex-direction: column; align-items: center; gap: 9px; padding: 32px 18px; border: 1px dashed var(--line); border-radius: var(--radius-lg, 16px); color: var(--muted); font-size: 13px; text-align: center; }
.empty.big { padding: 54px 18px; margin-top: 4px; }
.empty b { color: var(--ink); font-size: 14px; }
.empty p { margin: 0; max-width: 380px; }
.empty svg { color: var(--faint); }
.empty-sm { padding: 16px; text-align: center; color: var(--muted); font-size: 12.5px; }
.spin { display: inline-grid; place-items: center; animation: spin 1s linear infinite; color: var(--brand); }
@keyframes spin { to { transform: rotate(360deg); } }

/* Manage */
.manage { display: grid; grid-template-columns: 268px 1fr; gap: 16px; margin-top: 14px; align-items: start; }
.manage-side { position: sticky; top: 8px; }
.side-list { display: flex; flex-direction: column; gap: 4px; max-height: 62vh; overflow: auto; }
.side-item { display: flex; align-items: center; gap: 10px; width: 100%; padding: 9px 10px; border: 1px solid transparent; border-radius: 10px; background: transparent; color: var(--ink); cursor: pointer; text-align: left; transition: .14s; }
.side-item:hover { background: var(--surface-2); }
.side-item.active { background: var(--brand-soft); border-color: var(--brand-line); }
.side-meta { flex: 1; min-width: 0; display: flex; flex-direction: column; line-height: 1.35; }
.side-meta b { font-size: 13px; }
.side-acts { display: flex; gap: 0; opacity: 0; transition: opacity .14s; }
.side-item:hover .side-acts, .side-item.active .side-acts { opacity: 1; }
.manage-main { min-height: 440px; }
.manage-head { display: flex; align-items: flex-start; justify-content: space-between; gap: 14px; padding-bottom: 14px; border-bottom: 1px solid var(--line); }
.manage-title { display: flex; align-items: center; gap: 12px; min-width: 0; }
.manage-title b { font-size: 15px; }
.manage-title p { margin: 2px 0 0; font-size: 12px; max-width: 520px; }
.manage-actions { display: flex; gap: 8px; flex-shrink: 0; }
.manage-toolbar { display: flex; align-items: center; gap: 12px; margin: 14px 0 10px; }
.search-sm { flex: 1; display: flex; align-items: center; gap: 8px; padding: 7px 12px; border: 1px solid var(--line); border-radius: var(--radius-pill, 999px); background: var(--surface-2); color: var(--muted); }
.search-sm:focus-within { border-color: var(--brand); box-shadow: 0 0 0 3px var(--brand-soft); }
.search-sm input { flex: 1; min-width: 0; border: none; background: transparent; color: var(--ink); font-size: 13px; }
.search-sm input:focus { outline: none; }
.search-sm .clear { width: 24px; height: 24px; }
.doc-table { display: flex; flex-direction: column; gap: 2px; }
.doc-item { display: flex; align-items: center; gap: 12px; padding: 11px 10px; border-radius: 10px; transition: background .14s; }
.doc-item:hover { background: var(--surface-2); }
.doc-ico { width: 32px; height: 32px; border-radius: 9px; display: grid; place-items: center; background: var(--surface-3); color: var(--muted); flex-shrink: 0; }
.doc-ico.pin { background: var(--brand-soft); color: var(--brand); }
.doc-main { flex: 1; min-width: 0; display: flex; flex-direction: column; gap: 2px; cursor: pointer; }
.doc-title-row { display: flex; align-items: center; gap: 7px; min-width: 0; }
.doc-title-row b { font-size: 13.5px; }
.doc-main .muted { font-size: 11.5px; }
.doc-size, .doc-date { flex-shrink: 0; font-size: 11.5px; white-space: nowrap; }
.doc-date { width: 96px; text-align: right; }

/* Buttons */
.btn { display: inline-flex; align-items: center; justify-content: center; gap: 6px; border: 1px solid var(--line); background: var(--surface-2); color: var(--ink); padding: 8px 14px; border-radius: var(--radius-sm, 8px); cursor: pointer; font-size: 13px; font-weight: 550; transition: .16s; white-space: nowrap; }
.btn:hover:not(:disabled) { border-color: var(--brand-line); color: var(--brand); }
.btn.sm { padding: 6px 11px; font-size: 12.5px; }
.btn.primary { background: var(--brand-gradient, var(--brand)); border-color: transparent; color: #fff; }
.btn.primary:hover:not(:disabled) { filter: brightness(1.06); color: #fff; }
.btn.ghost { background: transparent; }
.btn.danger { color: var(--bad, #e5534b); }
.btn.danger:hover:not(:disabled) { border-color: var(--bad, #e5534b); color: var(--bad, #e5534b); }
.btn.danger.solid { background: var(--bad, #e5534b); border-color: var(--bad, #e5534b); color: #fff; }
.btn:disabled { opacity: .5; cursor: default; }

/* Modal */
.overlay { position: fixed; inset: 0; background: rgba(0, 0, 0, .55); backdrop-filter: blur(3px); display: grid; place-items: center; z-index: 90; padding: 16px; }
.modal { width: min(600px, 100%); max-height: 90vh; display: flex; flex-direction: column; background: var(--surface); border: 1px solid var(--line); border-radius: var(--radius-xl, 22px); box-shadow: var(--shadow-soft); overflow: hidden; }
.modal.sm { width: min(460px, 100%); }
.editor-modal { width: min(920px, 100%); height: min(86vh, 820px); }
.modal-head { display: flex; align-items: center; justify-content: space-between; gap: 10px; padding: 16px 20px; border-bottom: 1px solid var(--line); flex-shrink: 0; }
.modal-head h3 { margin: 0; font-size: 15px; display: flex; align-items: center; gap: 8px; }
.modal-head-actions { display: flex; align-items: center; gap: 10px; }
.icon-x { border: none; background: transparent; color: var(--muted); cursor: pointer; width: 30px; height: 30px; border-radius: 8px; display: grid; place-items: center; }
.icon-x:hover { background: var(--surface-2); color: var(--ink); }
.warn-dot { display: inline-grid; place-items: center; width: 26px; height: 26px; border-radius: 8px; background: var(--bad-soft); color: var(--bad, #e5534b); }
.modal-body { padding: 18px 20px; overflow: auto; }
.confirm-text { margin: 0; font-size: 13.5px; line-height: 1.6; color: var(--ink); }
.modal-foot { display: flex; align-items: center; justify-content: flex-end; gap: 10px; padding: 14px 20px; border-top: 1px solid var(--line); background: var(--surface-2); flex-shrink: 0; }
.modal-foot .sp { flex: 1; }

/* Editor */
.editor-body { display: flex; flex-direction: column; gap: 14px; flex: 1; min-height: 0; overflow: hidden; padding: 16px 20px; }
.editor-meta { display: flex; flex-direction: column; gap: 10px; flex-shrink: 0; }
.title-input { width: 100%; border: none; background: transparent; color: var(--ink); font-size: 20px; font-weight: 650; letter-spacing: -.02em; padding: 2px 0; }
.title-input:focus { outline: none; }
.editor-meta-row { display: flex; align-items: center; gap: 10px; flex-wrap: wrap; }
.select, .tags-input { background: var(--surface-2); border: 1px solid var(--line); color: var(--ink); padding: 8px 11px; border-radius: var(--radius-sm, 8px); font-size: 13px; font-family: inherit; }
.select { cursor: pointer; }
.tags-input { flex: 1; min-width: 160px; }
.select:focus, .tags-input:focus, .field input:focus, .field textarea:focus { outline: none; border-color: var(--brand); box-shadow: 0 0 0 3px var(--brand-soft); }
.checkbox { display: inline-flex; align-items: center; gap: 6px; font-size: 12.5px; color: var(--muted); cursor: pointer; white-space: nowrap; }
.checkbox input { accent-color: var(--brand); }
.editor-area { flex: 1; min-height: 0; display: flex; }
.content-input { flex: 1; width: 100%; min-height: 240px; resize: none; border: 1px solid var(--line); background: var(--surface-2); color: var(--ink); border-radius: var(--radius-md, 12px); padding: 14px 16px; font-size: 14px; line-height: 1.75; font-family: var(--font-sans); }
.content-input:focus { outline: none; border-color: var(--brand); box-shadow: 0 0 0 3px var(--brand-soft); }
.preview { flex: 1; width: 100%; min-height: 240px; overflow: auto; border: 1px solid var(--line); background: var(--surface-2); border-radius: var(--radius-md, 12px); padding: 8px 20px; }
.editor-note { flex-shrink: 0; font-size: 11.5px; }

/* Markdown */
.markdown-body { color: var(--ink); font-size: 14px; line-height: 1.75; }
.markdown-body :deep(h1), .markdown-body :deep(h2), .markdown-body :deep(h3) { margin: 1.1em 0 .5em; line-height: 1.3; letter-spacing: -.01em; }
.markdown-body :deep(h1) { font-size: 24px; }
.markdown-body :deep(h2) { font-size: 20px; }
.markdown-body :deep(h3) { font-size: 17px; }
.markdown-body :deep(p) { margin: .6em 0; }
.markdown-body :deep(ul), .markdown-body :deep(ol) { padding-left: 1.4em; margin: .6em 0; }
.markdown-body :deep(a) { color: var(--brand); }
.markdown-body :deep(code) { font-family: var(--font-mono); font-size: .88em; background: var(--surface-3); padding: 1px 6px; border-radius: 5px; }
.markdown-body :deep(pre) { background: var(--code-bg); color: #e6edf7; padding: 14px 16px; border-radius: 10px; overflow: auto; }
.markdown-body :deep(pre code) { background: transparent; padding: 0; color: inherit; }
.markdown-body :deep(blockquote) { margin: .8em 0; padding: 4px 14px; border-left: 3px solid var(--brand-line); color: var(--muted); }
.markdown-body :deep(table) { border-collapse: collapse; width: 100%; margin: .8em 0; }
.markdown-body :deep(th), .markdown-body :deep(td) { border: 1px solid var(--line); padding: 7px 10px; text-align: left; }
.markdown-body :deep(th) { background: var(--surface-2); }
.markdown-body :deep(img) { max-width: 100%; border-radius: 8px; }
.markdown-body :deep(hr) { border: none; border-top: 1px solid var(--line); margin: 1.4em 0; }

/* Form fields */
.field { display: block; margin-bottom: 14px; }
.field > span { display: block; font-size: 12px; color: var(--muted); margin-bottom: 6px; }
.field input, .field textarea { width: 100%; background: var(--surface-2); border: 1px solid var(--line); color: var(--ink); padding: 10px 12px; border-radius: var(--radius-sm, 8px); font-size: 13.5px; font-family: inherit; }
.swatches { display: flex; flex-wrap: wrap; gap: 8px; }
.swatch { width: 30px; height: 30px; border-radius: 9px; border: 2px solid transparent; cursor: pointer; transition: transform .12s; }
.swatch:hover { transform: scale(1.08); }
.swatch.active { border-color: var(--ink); box-shadow: 0 0 0 2px var(--surface), 0 0 0 4px var(--brand-line); }

/* Responsive */
@media (max-width: 1080px) {
  .dash-grid { grid-template-columns: 1fr; }
}
@media (max-width: 900px) {
  .stat-row { grid-template-columns: repeat(2, 1fr); }
  .manage { grid-template-columns: 1fr; }
  .manage-side { position: static; }
  .side-list { flex-direction: row; overflow-x: auto; max-height: none; padding-bottom: 4px; }
  .side-item { flex: 0 0 auto; min-width: 160px; }
  .side-acts { opacity: 1; }
}
@media (max-width: 720px) {
  .kb { padding: 16px 14px 64px; }
  .hero { padding: 20px; }
  .hero-top { flex-direction: column; }
  .hero-actions { width: 100%; }
  .hero-actions .btn { flex: 1; }
  .search-box { flex-wrap: wrap; border-radius: var(--radius-lg, 16px); padding: 10px 12px; }
  .search-box input { flex-basis: calc(100% - 90px); font-size: 14px; }
  .go { flex: 1; justify-content: center; }
  .viewbar { flex-wrap: wrap; }
  .viewbar-hint { display: none; }
  .segmented { width: 100%; }
  .segmented button { flex: 1; justify-content: center; }
  .stat-row { grid-template-columns: repeat(2, 1fr); gap: 10px; }
  .base-grid { grid-template-columns: 1fr; }
  .doc-date, .doc-size { display: none; }
  .manage-head { flex-direction: column; }
  .manage-actions { width: 100%; }
  .manage-actions .btn { flex: 1; }
  .editor-modal { height: 92vh; }
  .editor-meta-row { gap: 8px; }
  .tags-input { flex-basis: 100%; }
  .modal-foot { flex-wrap: wrap; }
  .modal-foot .btn { flex: 1; }
}
@media (max-width: 420px) {
  .hero-chips { gap: 6px; }
  .chip { font-size: 11px; }
  .result { padding: 14px; }
  .result-foot .tags { display: none; }
}
</style>
