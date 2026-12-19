<script setup>
import { computed, onMounted, ref, watch } from 'vue'
import { useRouter } from 'vue-router'
import { api } from '../../api/client'
import { state as appState, toast } from '../../stores/app'
import { useKnowledge } from '../../knowledge/store.js'
import { baseColor, gradient, initial, buildTreeRows, countDescendants, timeAgo, fmtNum, copyText } from '../../knowledge/utils.js'
import KnowledgeHeader from './KnowledgeHeader.vue'
import KbIcon from '../KbIcon.vue'
import TemplateModal from './TemplateModal.vue'
import BaseModal from './BaseModal.vue'
import ConfirmModal from './ConfirmModal.vue'

const props = defineProps({
  baseId: { type: String, required: true },
  panelOpen: { type: Boolean, default: true },
  stats: { type: Object, default: null }
})

const emit = defineEmits(['toggle-panel', 'meta', 'create', 'create-folder', 'import', 'trash', 'changed'])

const router = useRouter()
const { state, loadBases, loadTree, treeOf, baseOf, createDoc, toggleStar, trashDoc } = useKnowledge()

const query = ref('')
const tab = ref('all')
const sortBy = ref('updated')
const view = ref('list')
const templateOpen = ref(false)
const baseModalOpen = ref(false)
const loading = ref(false)
const deleteTarget = ref(null)
const deleting = ref(false)

const deleteSubCount = computed(() => countDescendants(tree.value, deleteTarget.value?.id))

const base = computed(() => baseOf(props.baseId))
const tree = computed(() => treeOf(props.baseId))
const userName = computed(() => appState.auth?.username || '本地用户')

const rows = computed(() => {
  const expanded = {}
  for (const doc of tree.value.docs || []) expanded[doc.id] = true
  for (const folder of tree.value.folders || []) expanded[folder.id] = true
  let list = buildTreeRows(tree.value, expanded)
  if (tab.value === 'pinned') list = list.filter((row) => row.type === 'doc' && row.doc.pinned)
  if (tab.value === 'starred') list = list.filter((row) => row.type === 'doc' && row.doc.starred)
  const keyword = query.value.trim().toLowerCase()
  if (keyword) list = list.filter((row) => (row.type === 'doc' ? row.doc.title : row.folder.name).toLowerCase().includes(keyword))
  if (sortBy.value === 'name') list = [...list].sort((a, b) => String(a.type === 'doc' ? a.doc.title : a.folder.name).localeCompare(String(b.type === 'doc' ? b.doc.title : b.folder.name), 'zh-CN'))
  else if (sortBy.value === 'views') list = [...list].sort((a, b) => (b.doc?.views || 0) - (a.doc?.views || 0))
  else if (sortBy.value === 'updated') list = [...list].sort((a, b) => new Date(b.doc?.updated_at || b.folder?.updated_at || 0) - new Date(a.doc?.updated_at || a.folder?.updated_at || 0))
  return list
})

const isStandalone = computed(() => !props.baseId)
const shareLink = computed(() =>
  isStandalone.value
    ? `${window.location.origin}${window.location.pathname}#/knowledge/standalone`
    : `${window.location.origin}${window.location.pathname}#/knowledge/base/${encodeURIComponent(props.baseId)}`
)

const crumbs = computed(() => [{ label: '知识库', action: 'open-knowledge' }, { label: base.value?.name || '知识库' }])
const subline = computed(() => (base.value ? `更新于 ${timeAgo(base.value.updated_at)} · ${fmtNum(base.value.doc_count)} 篇文档` : ''))

async function refresh(force = false) {
  loading.value = true
  try {
    await loadBases(force)
    await loadTree(props.baseId, force)
  } finally {
    loading.value = false
  }
  emit('meta', { title: base.value?.name || '知识库', baseId: props.baseId })
}

function openDoc(id) {
  router.push({ name: 'knowledge-doc', params: { docId: id } })
}

async function create(kind = 'doc') {
  if (!base.value) return
  try {
    const created = await createDoc(props.baseId, {})
    if (created?.id) router.push({ name: 'knowledge-doc', params: { docId: created.id } })
  } catch (error) {
    toast(error.message || '创建失败', 'bad', 4000)
  }
}

async function createFromTemplate(item) {
  templateOpen.value = false
  if (!base.value) return
  try {
    const created = await createDoc(props.baseId, { title: item.label, content: item.content || '' })
    if (created?.id) router.push({ name: 'knowledge-doc', params: { docId: created.id } })
  } catch (error) {
    toast(error.message || '创建失败', 'bad', 4000)
  }
}

async function star(row) {
  try {
    await toggleStar(row.doc.id)
    emit('changed')
  } catch (error) {
    toast(error.message || '操作失败', 'bad', 3000)
  }
}

function remove(row) {
  deleteTarget.value = row.doc
}

async function confirmDeleteDoc() {
  const target = deleteTarget.value
  if (!target || deleting.value) return
  deleting.value = true
  try {
    await trashDoc(target.id, props.baseId)
    deleteTarget.value = null
    emit('changed')
  } catch (error) {
    toast(error.message || '删除失败', 'bad', 4000)
  } finally {
    deleting.value = false
  }
}

async function saveBase(payload) {
  baseModalOpen.value = false
  try {
    await api.updateKnowledgeBase(payload.id, { name: payload.name, description: payload.description, color: payload.color })
    await refresh(true)
    toast('已保存', 'good', 1500)
  } catch (error) {
    toast(error.message || '保存失败', 'bad', 4000)
  }
}

function focusSearch() {
  const input = document.querySelector('.kwb-search input')
  input?.focus()
}

function goBack() {
  if (window.history.length > 1) router.back()
  else router.push('/knowledge')
}

watch(
  () => props.baseId,
  () => {
    query.value = ''
    tab.value = 'all'
    refresh()
  },
  { immediate: true }
)

onMounted(() => {
  emit('meta', { title: base.value?.name || '知识库', baseId: props.baseId })
})

defineExpose({ refresh })
</script>

<template>
  <div class="kwb-shell">
    <KnowledgeHeader
      :crumbs="crumbs"
      :subline="subline"
      :panel-open="panelOpen"
      :settings="{}"
      :user="userName"
      :show-edit="false"
      :show-ai="false"
      @toggle-panel="emit('toggle-panel')"
      @go-home="router.push('/')"
      @open-knowledge="router.push('/knowledge')"
      @share="copyText(shareLink).then((ok) => toast(ok ? '链接已复制' : '复制失败', 'good', 1600))"
      @search="focusSearch"
      @create="(kind) => (kind === 'template' ? (templateOpen = true) : kind === 'import' ? emit('import') : create(kind))"
      @find="focusSearch"
      @back="goBack"
      @move="!isStandalone && (baseModalOpen = true)"
      @info="!isStandalone && (baseModalOpen = true)"
    />

    <div class="kwb-scroll">
      <div v-if="base" class="kwb">
        <section class="kwb-banner">
          <span class="kwb-avatar" :style="{ background: gradient(baseColor(base)) }">{{ initial(base.name) }}</span>
          <div class="kwb-id">
            <h1>{{ base.name }}</h1>
            <p>{{ base.description || '还没有描述，点击右侧设置补充知识库简介。' }}</p>
            <div class="kwb-meta">
              <span><KbIcon name="doc" :size="13" /> {{ base.doc_count }} 篇文档</span>
              <span><KbIcon name="folder" :size="13" /> {{ (tree.folders || []).length }} 个文件夹</span>
              <span><KbIcon name="clock" :size="13" /> 更新于 {{ timeAgo(base.updated_at) }}</span>
              <span v-if="stats"><KbIcon name="eye" :size="13" /> {{ fmtNum(stats.views) }} 次阅读</span>
            </div>
          </div>
          <div class="kwb-actions">
          <button type="button" class="kbtn primary" @click="create('doc')"><KbIcon name="plus" :size="15" /> {{ isStandalone ? '新建默认知识库' : '新建文档' }}</button>
            <button type="button" class="kbtn" @click="templateOpen = true"><KbIcon name="template" :size="15" /> 模板库</button>
            <button type="button" class="kbtn" @click="emit('import')"><KbIcon name="upload" :size="15" /> 导入</button>
            <button v-if="!isStandalone" type="button" class="kbtn" @click="emit('create-folder')"><KbIcon name="folder" :size="15" /> 新建文件夹</button>
            <button v-if="!isStandalone" type="button" class="kbtn ghost" title="知识库设置" @click="baseModalOpen = true"><KbIcon name="settings" :size="16" /></button>
          </div>
        </section>

        <section class="kwb-toolbar">
          <div class="kwb-tabs">
            <button type="button" :class="{ on: tab === 'all' }" @click="tab = 'all'">全部文档</button>
            <button type="button" :class="{ on: tab === 'pinned' }" @click="tab = 'pinned'">置顶</button>
            <button type="button" :class="{ on: tab === 'starred' }" @click="tab = 'starred'">收藏</button>
          </div>
          <div class="kwb-tools">
            <div class="kwb-search">
              <KbIcon name="search" :size="14" />
              <input v-model="query" placeholder="在知识库中搜索" />
              <button v-if="query" type="button" class="kwb-clear" @click="query = ''"><KbIcon name="close" :size="12" /></button>
            </div>
            <select v-model="sortBy" class="kselect kwb-sort">
              <option value="updated">最近更新</option>
              <option value="name">名称</option>
              <option value="views">阅读量</option>
            </select>
            <div class="kwb-view">
              <button type="button" :class="{ on: view === 'list' }" title="列表" @click="view = 'list'"><KbIcon name="toc" :size="15" /></button>
              <button type="button" :class="{ on: view === 'grid' }" title="卡片" @click="view = 'grid'"><KbIcon name="grid" :size="15" /></button>
            </div>
          </div>
        </section>

        <div v-if="loading && !rows.length" class="kempty"><span class="kspin"></span></div>

        <section v-else-if="rows.length" :class="view === 'grid' ? 'kwb-grid' : 'kwb-list'">
          <article
            v-for="row in rows"
            :key="`${row.type}:${row.id}`"
            class="kwb-row"
            :class="{ folder: row.type === 'folder', grid: view === 'grid' }"
            :style="view === 'list' ? { paddingLeft: `${14 + row.depth * 22}px` } : undefined"
            @click="row.type === 'doc' ? openDoc(row.id) : null"
          >
            <span class="kwb-row-icon" :class="{ folder: row.type === 'folder' }">
              <KbIcon :name="row.type === 'folder' ? 'folder' : 'doc'" :size="17" />
            </span>
            <div class="kwb-row-main">
              <div class="kwb-row-title">
                <b>{{ row.type === 'folder' ? row.folder.name : row.doc.title }}</b>
                <span v-if="row.type === 'doc' && row.doc.pinned" class="kwb-flag"><KbIcon name="pin" :size="12" /></span>
                <span v-if="row.type === 'doc' && row.doc.is_template" class="kwb-flag text">模板</span>
              </div>
              <small v-if="view === 'grid'">{{ row.type === 'doc' ? `${row.doc.views || 0} 次阅读 · ${timeAgo(row.doc.updated_at)}` : '文件夹' }}</small>
            </div>
            <template v-if="view === 'list'">
              <span class="kwb-col">{{ row.type === 'doc' ? row.doc.last_editor || '本地用户' : '' }}</span>
              <span class="kwb-col">{{ timeAgo(row.type === 'doc' ? row.doc.updated_at : row.folder.updated_at) }}</span>
              <span class="kwb-col num">{{ row.type === 'doc' ? fmtNum(row.doc.views || 0) : '' }}</span>
            </template>
            <div class="kwb-row-actions" @click.stop>
              <button v-if="row.type === 'doc'" type="button" :class="{ on: row.doc.starred }" title="收藏" @click="star(row)"><KbIcon name="star" :size="15" /></button>
              <button v-if="row.type === 'doc'" type="button" title="删除" @click="remove(row)"><KbIcon name="trash" :size="15" /></button>
            </div>
          </article>
        </section>

        <div v-else class="kempty kwb-empty">
          <KbIcon name="doc" :size="30" />
          <b>{{ query || tab !== 'all' ? '没有匹配的文档' : (isStandalone ? '还没有默认知识库' : '这个知识库还没有文档') }}</b>
          <span>{{ query || tab !== 'all' ? '换个筛选条件试试' : '新建文档、套用模板或导入文件，开始积累知识' }}</span>
          <button type="button" class="kbtn primary" @click="create('doc')"><KbIcon name="plus" :size="15" /> {{ isStandalone ? '新建默认知识库' : '新建文档' }}</button>
        </div>
      </div>
      <div v-else class="kempty kwb-empty">
        <KbIcon name="database" :size="30" />
        <b>知识库不存在或已被删除</b>
        <button type="button" class="kbtn" @click="router.push('/knowledge')">返回知识库</button>
      </div>
    </div>

    <TemplateModal v-if="templateOpen" @close="templateOpen = false" @pick="createFromTemplate" />
    <BaseModal v-if="baseModalOpen && base && !isStandalone" :base="base" @close="baseModalOpen = false" @save="saveBase" />
    <ConfirmModal
      v-if="deleteTarget"
      title="移入回收站"
      :message="`确定删除「${deleteTarget.title || '无标题页面'}」吗？`"
      :warn="deleteSubCount ? `该文档包含 ${deleteSubCount} 个子文档，将一并移入回收站。` : ''"
      confirm-text="删除"
      :busy="deleting"
      @close="deleteTarget = null"
      @confirm="confirmDeleteDoc"
    >
      删除后可在回收站中恢复。
    </ConfirmModal>
  </div>
</template>

<style scoped>
.kwb-shell { flex: 1; min-width: 0; min-height: 0; display: flex; flex-direction: column; background: var(--kb-bg); color: var(--kb-ink); }
.kwb-scroll { flex: 1; min-height: 0; overflow-y: auto; }
.kwb { max-width: 1080px; margin: 0 auto; padding: 32px 40px 80px; display: flex; flex-direction: column; gap: 18px; }
.kwb-banner { display: flex; align-items: flex-start; gap: 18px; padding: 22px 24px; border: 1px solid var(--kb-line-soft); border-radius: 16px; background: linear-gradient(135deg, var(--kb-bg-2), var(--kb-bg)); }
.kwb-avatar { width: 60px; height: 60px; flex: 0 0 60px; display: grid; place-items: center; border-radius: 16px; color: #fff; font-size: 24px; font-weight: 700; box-shadow: 0 8px 20px rgba(31, 35, 41, .14); }
.kwb-id { flex: 1; min-width: 0; }
.kwb-id h1 { margin: 0 0 6px; font-size: 22px; letter-spacing: -.01em; }
.kwb-id p { margin: 0 0 10px; font-size: 13.5px; color: var(--kb-muted); line-height: 1.6; }
.kwb-meta { display: flex; flex-wrap: wrap; gap: 14px; font-size: 12.5px; color: var(--kb-faint); }
.kwb-meta span { display: inline-flex; align-items: center; gap: 5px; }
.kwb-actions { display: flex; flex-wrap: wrap; gap: 8px; justify-content: flex-end; }

.kwb-toolbar { display: flex; align-items: center; justify-content: space-between; gap: 14px; flex-wrap: wrap; }
.kwb-tabs { display: flex; gap: 4px; }
.kwb-tabs button { height: 32px; padding: 0 13px; border: none; border-radius: 8px; background: transparent; color: var(--kb-muted); font-size: 13.5px; cursor: pointer; }
.kwb-tabs button:hover { background: var(--kb-hover); }
.kwb-tabs button.on { background: var(--kb-active); color: var(--kb-blue); font-weight: 600; }
.kwb-tools { display: flex; align-items: center; gap: 10px; }
.kwb-search { display: flex; align-items: center; gap: 7px; width: 240px; height: 34px; padding: 0 11px; border: 1px solid var(--kb-line); border-radius: 9px; color: var(--kb-faint); }
.kwb-search:focus-within { border-color: var(--kb-blue); box-shadow: 0 0 0 3px var(--kb-blue-soft); }
.kwb-search input { flex: 1; min-width: 0; border: none; background: transparent; color: var(--kb-ink); font-size: 13px; outline: none; }
.kwb-clear { border: none; background: transparent; color: var(--kb-faint); cursor: pointer; display: grid; place-items: center; }
.kwb-sort { width: 116px; height: 34px; font-size: 13px; }
.kwb-view { display: flex; gap: 2px; padding: 2px; border: 1px solid var(--kb-line); border-radius: 9px; }
.kwb-view button { width: 28px; height: 28px; display: grid; place-items: center; border: none; border-radius: 7px; background: transparent; color: var(--kb-faint); cursor: pointer; }
.kwb-view button.on { background: var(--kb-active); color: var(--kb-blue); }

.kwb-list { display: flex; flex-direction: column; border: 1px solid var(--kb-line-soft); border-radius: 14px; overflow: hidden; }
.kwb-row { display: flex; align-items: center; gap: 12px; padding: 10px 14px; border-bottom: 1px solid var(--kb-line-soft); cursor: pointer; transition: background .1s; }
.kwb-row:last-child { border-bottom: none; }
.kwb-row:hover { background: var(--kb-hover); }
.kwb-row.folder { cursor: default; }
.kwb-row-icon { width: 30px; height: 30px; flex: 0 0 30px; display: grid; place-items: center; border-radius: 8px; background: var(--kb-blue-soft); color: var(--kb-blue); }
.kwb-row-icon.folder { background: rgba(255, 125, 0, .12); color: #ff7d00; }
.kwb-row-main { flex: 1; min-width: 0; display: flex; flex-direction: column; gap: 2px; }
.kwb-row-title { display: flex; align-items: center; gap: 6px; min-width: 0; }
.kwb-row-title b { font-size: 14px; font-weight: 500; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.kwb-row-main small { font-size: 12px; color: var(--kb-faint); }
.kwb-flag { color: var(--kb-blue); display: inline-grid; place-items: center; }
.kwb-flag.text { font-size: 11px; padding: 0 6px; border-radius: 99px; background: var(--kb-blue-soft); }
.kwb-col { flex: 0 0 110px; font-size: 12.5px; color: var(--kb-faint); overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.kwb-col.num { flex-basis: 64px; text-align: right; font-variant-numeric: tabular-nums; }
.kwb-row-actions { display: flex; gap: 2px; opacity: 0; transition: opacity .1s; }
.kwb-row:hover .kwb-row-actions { opacity: 1; }
.kwb-row-actions button { width: 28px; height: 28px; display: grid; place-items: center; border: none; border-radius: 7px; background: transparent; color: var(--kb-faint); cursor: pointer; }
.kwb-row-actions button:hover { background: rgba(31, 35, 41, .06); color: var(--kb-ink); }
.kwb-row-actions button.on { color: #f5b400; }

.kwb-grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(230px, 1fr)); gap: 12px; }
.kwb-row.grid { flex-direction: column; align-items: stretch; gap: 10px; padding: 16px; border: 1px solid var(--kb-line-soft); border-radius: 14px; background: var(--kb-bg); }
.kwb-row.grid:hover { border-color: var(--kb-blue-line); box-shadow: 0 8px 22px rgba(31, 35, 41, .07); }
.kwb-row.grid .kwb-row-main { gap: 4px; }
.kwb-row.grid .kwb-row-actions { opacity: 1; align-self: flex-end; margin-top: -34px; }
.kwb-empty { padding: 70px 16px; border: 1px dashed var(--kb-line); border-radius: 16px; }

@media (max-width: 900px) {
  .kwb { padding: 22px 18px 72px; }
  .kwb-banner { flex-direction: column; }
  .kwb-actions { justify-content: flex-start; }
  .kwb-col { display: none; }
  .kwb-search { width: 170px; }
}
@media (max-width: 720px) {
  .kwb-tools { width: 100%; }
  .kwb-search { flex: 1; width: auto; }
  .kwb-sort { width: 104px; }
  .kwb-row-actions { opacity: 1; }
}
</style>
