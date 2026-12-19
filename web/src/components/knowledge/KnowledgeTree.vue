<script setup>
import { computed, nextTick, reactive, ref, watch } from 'vue'
import { useKnowledge } from '../../knowledge/store.js'
import { baseColor, gradient, initial, buildTreeRows, countDescendants, fmtNum } from '../../knowledge/utils.js'
import KbIcon from '../KbIcon.vue'
import MoveModal from './MoveModal.vue'
import ConfirmModal from './ConfirmModal.vue'

const props = defineProps({
  baseId: { type: String, default: '' },
  docId: { type: String, default: '' },
  mode: { type: String, default: 'tree' },
  headings: { type: Array, default: () => [] },
  activeHeading: { type: String, default: '' },
  docTitle: { type: String, default: '' },
  stats: { type: Object, default: null }
})

const emit = defineEmits([
  'open-base',
  'open-doc',
  'switch-base',
  'go-home',
  'toggle-panel',
  'mode-change',
  'open-trash',
  'share-base',
  'heading-click',
  'create-doc',
  'create-folder',
  'doc-moved'
])

const { state, treeOf, baseOf, toggleExpanded, expandAll, renameNode, moveNode, duplicateDoc, toggleStar, togglePin, trashDoc, removeFolder } = useKnowledge()

const query = ref('')
const dirOpen = ref(true)
const settingsOpen = ref(false)
const statsOpen = ref(false)
const baseMenuOpen = ref(false)
const createMenuOpen = ref(false)
const showFolders = ref(true)
const renaming = reactive({ id: '', kind: '', value: '' })
const drag = reactive({ id: '', kind: '' })
const drop = reactive({ id: '', zone: '' })
const rowMenu = reactive({ open: false, x: 0, y: 0, row: null })
const moveDoc = ref(null)
const deleteTarget = ref(null)
const deleting = ref(false)
const deleteSubCount = computed(() => countDescendants(tree.value, deleteTarget.value?.id))

const isStandalone = computed(() => !props.baseId)
const base = computed(() => baseOf(props.baseId))
const tree = computed(() => treeOf(props.baseId))
const rows = computed(() => {
  const keyword = query.value.trim().toLowerCase()
  if (!keyword) return buildTreeRows(tree.value, state.expanded, { showFolders: showFolders.value })
  const docs = (tree.value.docs || [])
    .filter((doc) => (doc.title || '').toLowerCase().includes(keyword))
    .map((doc) => ({ type: 'doc', id: doc.id, depth: 0, doc, open: false, hasChildren: false }))
  const folders = showFolders.value
    ? (tree.value.folders || [])
        .filter((folder) => (folder.name || '').toLowerCase().includes(keyword))
        .map((folder) => ({ type: 'folder', id: folder.id, depth: 0, folder, open: false }))
    : []
  return [...folders, ...docs]
})

const rowMenuItems = computed(() => {
  const row = rowMenu.row
  if (!row) return []
  const items = [{ id: 'create', label: row.type === 'doc' ? '新建子页面' : '新建文档', icon: 'plus' }]
  items.push({ id: 'rename', label: '重命名', icon: 'edit' })
  if (row.type === 'doc') {
    items.push({ id: 'move', label: '移动到…', icon: 'move' })
    items.push({ id: 'duplicate', label: '创建副本', icon: 'copy' })
    items.push({ id: 'star', label: row.doc.starred ? '取消收藏' : '添加到收藏', icon: 'star' })
    items.push({ id: 'pin', label: row.doc.pinned ? '取消置顶' : '添加到“置顶”', icon: 'pin' })
    items.push({ id: 'copy-link', label: '复制链接', icon: 'link' })
  }
  items.push({ id: 'delete', label: '删除', icon: 'trash', danger: true })
  return items
})

function isActive(row) {
  if (row.type === 'doc') return row.id === props.docId
  return false
}

function onRowClick(row) {
  if (row.type === 'doc') emit('open-doc', row.id)
  else emit('open-folder', row)
}

function quickCreate(row) {
  if (row.type === 'doc') {
    toggleExpanded(row.id)
    emit('create-doc', { baseId: props.baseId, parentDocId: row.id, folderId: row.doc.folder_id || '' })
  } else {
    toggleExpanded(row.id)
    emit('create-doc', { baseId: props.baseId, folderId: row.id })
  }
}

function startRename(row) {
  renaming.id = row.id
  renaming.kind = row.type
  renaming.value = row.type === 'doc' ? row.doc.title : row.folder.name
  nextTick(() => {
    const input = document.querySelector('.kwt-rename')
    if (input) {
      input.focus()
      input.select()
    }
  })
}

function cancelRename() {
  renaming.id = ''
  renaming.kind = ''
  renaming.value = ''
}

async function commitRename() {
  const { id, kind, value } = renaming
  if (!id) return
  cancelRename()
  try {
    await renameNode(kind, id, props.baseId, value)
  } catch (error) {
    emit('error', error)
  }
}

function openRowMenu(event, row) {
  const width = 200
  const height = 260
  rowMenu.row = row
  rowMenu.x = Math.max(8, Math.min(event.clientX, window.innerWidth - width - 8))
  rowMenu.y = Math.max(8, Math.min(event.clientY, window.innerHeight - height - 8))
  rowMenu.open = true
}

function closeRowMenu() {
  rowMenu.open = false
  rowMenu.row = null
}

async function runRowAction(id) {
  const row = rowMenu.row
  closeRowMenu()
  if (!row) return
  try {
    if (id === 'create') quickCreate(row)
    else if (id === 'rename') startRename(row)
    else if (id === 'move') moveDoc.value = row.doc
    else if (id === 'duplicate') await duplicateDoc(row.id, props.baseId)
    else if (id === 'star') await toggleStar(row.id)
    else if (id === 'pin') await togglePin(row.id, props.baseId)
    else if (id === 'copy-link') emit('copy-link', row.id)
    else if (id === 'delete') {
      if (row.type === 'doc') deleteTarget.value = row.doc
      else await removeFolder(row.id, props.baseId)
    }
  } catch (error) {
    emit('error', error)
  }
}

function onDragStart(event, row) {
  drag.id = row.id
  drag.kind = row.type
  event.dataTransfer.effectAllowed = 'move'
  event.dataTransfer.setData('text/plain', row.id)
}

function zoneFor(event, row) {
  const rect = event.currentTarget.getBoundingClientRect()
  const y = event.clientY - rect.top
  if (y < rect.height * 0.3) return 'before'
  if (y > rect.height * 0.7) return 'after'
  return 'inside'
}

function onDragOver(event, row) {
  if (!drag.id || drag.id === row.id) return
  if (drag.kind === 'folder' && row.type === 'doc') {
    drop.id = ''
    drop.zone = ''
    return
  }
  let zone = zoneFor(event, row)
  if (drag.kind === 'doc' && row.type === 'folder') zone = 'inside'
  drop.id = row.id
  drop.zone = zone
}

function onDragLeave(row) {
  if (drop.id === row.id) {
    drop.id = ''
    drop.zone = ''
  }
}

function resetDrag() {
  drag.id = ''
  drag.kind = ''
  drop.id = ''
  drop.zone = ''
}

async function onDrop(event, row) {
  const dragId = drag.id
  const dragKind = drag.kind
  const zone = drop.id === row.id ? drop.zone : zoneFor(event, row)
  resetDrag()
  if (!dragId || dragId === row.id) return
  const current = tree.value
  let parentId = ''
  let parentDocId = ''
  let position = -1
  if (dragKind === 'doc') {
    if (row.type === 'folder') parentId = row.id
    else if (zone === 'inside') parentDocId = row.id
    else {
      parentDocId = row.doc.parent_doc_id || ''
      parentId = row.doc.folder_id || ''
      const siblings = (current.docs || [])
        .filter((doc) => {
          if ((doc.parent_doc_id || '') !== parentDocId) return false
          if (parentDocId) return true
          return (doc.folder_id || '') === parentId
        })
        .sort((a, b) => (a.sort || 0) - (b.sort || 0))
      const index = siblings.findIndex((doc) => doc.id === row.id)
      position = index < 0 ? -1 : zone === 'after' ? index + 1 : index
    }
  } else if (row.type === 'doc') {
    return
  } else if (zone === 'inside') {
    parentId = row.id
  } else {
    parentId = row.folder.parent_id || ''
    const siblings = (current.folders || []).filter((folder) => (folder.parent_id || '') === parentId)
    const index = siblings.findIndex((folder) => folder.id === row.id)
    position = index < 0 ? -1 : zone === 'after' ? index + 1 : index
  }
  try {
    await moveNode({ kind: dragKind, id: dragId, base_id: props.baseId, parent_id: parentId, parent_doc_id: parentDocId, position })
  } catch (error) {
    emit('error', error)
  }
}

function onMoved() {
  const id = moveDoc.value?.id || ''
  moveDoc.value = null
  if (id) emit('doc-moved', id)
}

async function confirmDeleteDoc() {
  const target = deleteTarget.value
  if (!target || deleting.value) return
  deleting.value = true
  try {
    await trashDoc(target.id, props.baseId)
    deleteTarget.value = null
    if (target.id === props.docId) emit('open-base', props.baseId)
  } catch (error) {
    emit('error', error)
  } finally {
    deleting.value = false
  }
}

function toggleSettings() {
  settingsOpen.value = !settingsOpen.value
  statsOpen.value = false
}

function toggleStats() {
  statsOpen.value = !statsOpen.value
  settingsOpen.value = false
}

watch(
  () => props.baseId,
  () => {
    query.value = ''
    closeRowMenu()
  }
)
</script>

<template>
  <aside class="kwt">
    <div class="kwt-head">
      <button type="button" class="kwt-icon" title="收起侧栏 (Ctrl+\)" aria-label="收起侧栏" @click="emit('toggle-panel')"><KbIcon name="sidebar-out" :size="16" /></button>
      <button type="button" class="kwt-icon" title="知识库首页" @click="emit('go-home')"><KbIcon name="home" :size="16" /></button>
      <span class="kwt-brand">豪源知识库</span>
      <div class="kwt-modes">
        <button type="button" :class="{ active: mode === 'tree' }" title="目录" @click="emit('mode-change', 'tree')"><KbIcon name="sidebar" :size="15" /></button>
        <button type="button" :class="{ active: mode === 'outline' }" title="大纲" @click="emit('mode-change', 'outline')"><KbIcon name="toc" :size="15" /></button>
      </div>
    </div>

    <template v-if="mode === 'tree'">
      <div class="kwt-base-wrap">
        <button type="button" class="kwt-base" @click="baseMenuOpen = !baseMenuOpen">
          <span class="kwt-base-avatar" :style="{ background: gradient(baseColor(base)) }">{{ initial(base?.name) }}</span>
          <span class="kwt-base-name">{{ base?.name || '知识库' }}</span>
          <KbIcon name="chevron-down" :size="12" />
        </button>
        <div v-if="baseMenuOpen" class="kwt-pop" @click="baseMenuOpen = false">
          <button type="button" class="kwt-pop-item" @click="emit('open-base', baseId)"><KbIcon name="home" :size="15" /> {{ isStandalone ? '默认知识库首页' : '知识库首页' }}</button>
          <div class="kwt-pop-title">切换知识库</div>
          <button
            type="button"
            class="kwt-pop-item"
            :class="{ active: isStandalone }"
            @click="emit('switch-base', '')"
          >
            <span class="kwt-dot" :style="{ background: baseColor(baseOf('')) }"></span>
            <span class="truncate">默认知识库</span>
            <em>{{ state.standaloneCount }}</em>
          </button>
          <button
            v-for="item in state.bases"
            :key="item.id"
            type="button"
            class="kwt-pop-item"
            :class="{ active: item.id === baseId }"
            @click="emit('switch-base', item.id)"
          >
            <span class="kwt-dot" :style="{ background: baseColor(item) }"></span>
            <span class="truncate">{{ item.name }}</span>
            <em>{{ item.doc_count }}</em>
          </button>
        </div>
      </div>

      <div class="kwt-search">
        <KbIcon name="search" :size="14" />
        <input v-model="query" placeholder="搜索" />
        <button v-if="query" type="button" class="kwt-clear" @click="query = ''"><KbIcon name="close" :size="12" /></button>
      </div>

      <div class="kwt-dir">
        <button type="button" class="kwt-dir-title" @click="dirOpen = !dirOpen">
          <span>目录</span>
          <KbIcon name="chevron-down" :size="12" :class="{ open: dirOpen }" />
        </button>
        <div class="kwt-dir-actions">
          <button type="button" title="新建" @click="createMenuOpen = !createMenuOpen"><KbIcon name="plus" :size="15" /></button>
          <button type="button" title="目录设置" @click="toggleSettings"><KbIcon name="settings" :size="15" /></button>
        </div>
        <div v-if="createMenuOpen" class="kwt-pop kwt-pop-right" @click="createMenuOpen = false">
          <button type="button" class="kwt-pop-item" @click="emit('create-doc', { baseId })"><KbIcon name="doc" :size="15" /> {{ isStandalone ? '新建默认知识库' : '新建文档' }}</button>
          <button type="button" class="kwt-pop-item" @click="emit('create-doc', { baseId: '' })"><KbIcon name="doc" :size="15" /> 新建默认知识库</button>
          <button v-if="!isStandalone" type="button" class="kwt-pop-item" @click="emit('create-folder', { baseId })"><KbIcon name="folder" :size="15" /> 新建文件夹</button>
        </div>
      </div>

      <div v-show="dirOpen" class="kwt-scroll" @click.self="closeRowMenu">
        <div
          v-for="row in rows"
          :key="`${row.type}:${row.id}`"
          class="kwt-row"
          :class="{
            active: isActive(row),
            dragging: drag.id === row.id,
            'drop-before': drop.id === row.id && drop.zone === 'before',
            'drop-after': drop.id === row.id && drop.zone === 'after',
            'drop-inside': drop.id === row.id && drop.zone === 'inside'
          }"
          :style="{ paddingLeft: `${6 + row.depth * 18}px` }"
          :draggable="renaming.id !== row.id"
          @dragstart="onDragStart($event, row)"
          @dragend="resetDrag"
          @dragover.prevent.stop="onDragOver($event, row)"
          @dragleave.stop="onDragLeave(row)"
          @drop.prevent.stop="onDrop($event, row)"
          @click="onRowClick(row)"
          @contextmenu.prevent.stop="openRowMenu($event, row)"
        >
          <button
            v-if="row.type === 'folder' || row.hasChildren"
            type="button"
            class="kwt-caret"
            :class="{ open: row.open }"
            @click.stop="toggleExpanded(row.id)"
          >
            <KbIcon name="chevron-right" :size="12" />
          </button>
          <span v-else class="kwt-caret-space"></span>
          <KbIcon :name="row.type === 'folder' ? 'folder' : 'doc'" :size="16" class="kwt-row-icon" />
          <input
            v-if="renaming.id === row.id"
            v-model="renaming.value"
            class="kwt-rename"
            @click.stop
            @keydown.enter.prevent="commitRename"
            @keydown.esc.prevent="cancelRename"
            @blur="commitRename"
          />
          <span v-else class="kwt-row-label">{{ row.type === 'folder' ? row.folder.name : row.doc.title }}</span>
          <span v-if="row.type === 'doc' && row.doc.pinned" class="kwt-row-pin"><KbIcon name="pin" :size="12" /></span>
          <span class="kwt-row-actions" @click.stop>
            <button type="button" :title="row.type === 'doc' ? '新建子页面' : '新建文档'" @click="quickCreate(row)"><KbIcon name="plus" :size="13" /></button>
            <button type="button" title="更多" @click="openRowMenu($event, row)"><KbIcon name="more" :size="14" /></button>
          </span>
        </div>
        <div v-if="!rows.length" class="kwt-empty">{{ query ? '没有匹配的页面' : (isStandalone ? '还没有默认知识库' : '这个知识库还没有文档') }}</div>
      </div>
    </template>

    <template v-else>
      <div class="kwt-outline">
        <button type="button" class="kwt-outline-collapse" title="收起侧栏 (Ctrl+\)" aria-label="收起侧栏" @click="emit('toggle-panel')"><KbIcon name="chevron-left" :size="16" /></button>
        <div class="kwt-outline-title">{{ docTitle || '无标题页面' }}</div>
        <div class="kwt-scroll">
          <button
            v-for="heading in headings"
            :key="heading.id"
            type="button"
            class="kwt-outline-item"
            :class="{ active: heading.id === activeHeading, sub: heading.level >= 3 }"
            :style="{ paddingLeft: `${10 + (heading.level - 1) * 14}px` }"
            @click="emit('heading-click', heading.id)"
          >{{ heading.text }}</button>
          <div v-if="!headings.length" class="kwt-empty">添加标题后这里会显示大纲</div>
        </div>
      </div>
    </template>

    <div class="kwt-foot">
      <button type="button" title="目录设置" :class="{ active: settingsOpen }" @click="toggleSettings"><KbIcon name="settings" :size="16" /></button>
      <button type="button" title="分享知识库" @click="emit('share-base')"><KbIcon name="share" :size="16" /></button>
      <button type="button" title="数据统计" :class="{ active: statsOpen }" @click="toggleStats"><KbIcon name="chart" :size="16" /></button>
      <button type="button" title="回收站" @click="emit('open-trash')"><KbIcon name="trash" :size="16" /></button>

      <div v-if="settingsOpen" class="kwt-pop kwt-pop-up">
        <div class="kwt-pop-title">目录设置</div>
        <label class="kwt-switch"><input v-model="showFolders" type="checkbox" /><span>显示文件夹</span></label>
        <button type="button" class="kwt-pop-item" @click="expandAll(baseId, true)"><KbIcon name="chevron-down" :size="15" /> 展开全部</button>
        <button type="button" class="kwt-pop-item" @click="expandAll(baseId, false)"><KbIcon name="chevron-right" :size="15" /> 收起全部</button>
      </div>
      <div v-if="statsOpen" class="kwt-pop kwt-pop-up">
        <div class="kwt-pop-title">知识库统计</div>
        <div class="kwt-stat"><b>{{ fmtNum(base?.doc_count || 0) }}</b><span>文档</span></div>
        <div class="kwt-stat"><b>{{ fmtNum((tree.folders || []).length) }}</b><span>文件夹</span></div>
        <div class="kwt-stat"><b>{{ fmtNum(stats?.chars || 0) }}</b><span>总字数</span></div>
        <div class="kwt-stat"><b>{{ fmtNum(stats?.views || 0) }}</b><span>总阅读</span></div>
      </div>
    </div>

    <Teleport to="body">
      <div v-if="rowMenu.open" class="kwt-menu-scrim" @click="closeRowMenu" @contextmenu.prevent="closeRowMenu"></div>
      <div v-if="rowMenu.open" class="kb-menu kwt-row-menu" :style="{ left: `${rowMenu.x}px`, top: `${rowMenu.y}px` }" @click.stop>
        <button
          v-for="item in rowMenuItems"
          :key="item.id"
          type="button"
          class="kb-menu-item"
          :class="{ danger: item.danger }"
          @click="runRowAction(item.id)"
        >
          <span class="kb-menu-icon"><KbIcon :name="item.icon" :size="17" /></span>
          <span class="kb-menu-label">{{ item.label }}</span>
        </button>
      </div>
    </Teleport>
    <MoveModal v-if="moveDoc" :doc="moveDoc" @close="moveDoc = null" @moved="onMoved" />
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
  </aside>
</template>

<style scoped>
.kwt {
  position: relative;
  width: 280px;
  flex: 0 0 280px;
  display: flex;
  flex-direction: column;
  min-height: 0;
  background: var(--kb-bg-2);
  border-right: 1px solid var(--kb-line-soft);
  color: var(--kb-ink);
  font-size: 13.5px;
  user-select: none;
}
.kwt-head { display: flex; align-items: center; gap: 2px; padding: 10px 10px 6px; }
.kwt-icon {
  width: 28px;
  height: 28px;
  display: grid;
  place-items: center;
  border: none;
  border-radius: 7px;
  background: transparent;
  color: var(--kb-muted);
  cursor: pointer;
}
.kwt-icon:hover { background: var(--kb-hover); color: var(--kb-ink); }
.kwt-brand { flex: 1; min-width: 0; margin-left: 4px; font-size: 13.5px; font-weight: 600; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.kwt-modes { display: flex; gap: 2px; }
.kwt-modes button {
  width: 26px;
  height: 26px;
  display: grid;
  place-items: center;
  border: none;
  border-radius: 6px;
  background: transparent;
  color: var(--kb-faint);
  cursor: pointer;
}
.kwt-modes button:hover { background: var(--kb-hover); color: var(--kb-ink); }
.kwt-modes button.active { background: var(--kb-active); color: var(--kb-blue); }

.kwt-base-wrap { position: relative; padding: 4px 10px 2px; }
.kwt-base {
  display: flex;
  align-items: center;
  gap: 8px;
  width: 100%;
  padding: 7px 8px;
  border: none;
  border-radius: 9px;
  background: transparent;
  color: var(--kb-ink);
  font-size: 14px;
  font-weight: 600;
  cursor: pointer;
  text-align: left;
}
.kwt-base:hover { background: var(--kb-hover); }
.kwt-base-avatar { width: 24px; height: 24px; flex: 0 0 24px; display: grid; place-items: center; border-radius: 7px; color: #fff; font-size: 12px; font-weight: 700; }
.kwt-base-name { flex: 1; min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }

.kwt-search {
  display: flex;
  align-items: center;
  gap: 7px;
  margin: 6px 12px 4px;
  padding: 0 10px;
  height: 32px;
  border-radius: 8px;
  background: var(--kb-bg);
  border: 1px solid var(--kb-line-soft);
  color: var(--kb-faint);
}
.kwt-search:focus-within { border-color: var(--kb-blue-line); box-shadow: 0 0 0 3px var(--kb-blue-soft); }
.kwt-search input { flex: 1; min-width: 0; border: none; background: transparent; color: var(--kb-ink); font-size: 13px; outline: none; }
.kwt-clear { border: none; background: transparent; color: var(--kb-faint); cursor: pointer; display: grid; place-items: center; padding: 2px; }

.kwt-dir { position: relative; display: flex; align-items: center; justify-content: space-between; padding: 8px 12px 4px; }
.kwt-dir-title { display: inline-flex; align-items: center; gap: 4px; border: none; background: transparent; color: var(--kb-muted); font-size: 13px; font-weight: 600; cursor: pointer; padding: 2px 4px; border-radius: 6px; }
.kwt-dir-title:hover { background: var(--kb-hover); }
.kwt-dir-title :deep(svg) { transition: transform .16s; }
.kwt-dir-title :deep(svg.open) { transform: rotate(180deg); }
.kwt-dir-actions { display: flex; gap: 2px; }
.kwt-dir-actions button { width: 26px; height: 26px; display: grid; place-items: center; border: none; border-radius: 6px; background: transparent; color: var(--kb-muted); cursor: pointer; }
.kwt-dir-actions button:hover { background: var(--kb-hover); color: var(--kb-ink); }

.kwt-scroll { flex: 1; min-height: 0; overflow-y: auto; padding: 2px 8px 10px; }
.kwt-row {
  position: relative;
  display: flex;
  align-items: center;
  gap: 4px;
  height: 32px;
  padding-right: 6px;
  border-radius: 7px;
  color: var(--kb-ink-2);
  cursor: pointer;
  transition: background .1s;
}
.kwt-row:hover { background: var(--kb-hover); }
.kwt-row.active { background: var(--kb-active); color: var(--kb-ink); font-weight: 500; }
.kwt-row.active .kwt-row-icon { color: var(--kb-blue); }
.kwt-row.dragging { opacity: .4; }
.kwt-row.drop-inside { background: var(--kb-blue-soft); box-shadow: inset 0 0 0 1px var(--kb-blue-line); }
.kwt-row.drop-before::before,
.kwt-row.drop-after::after { content: ""; position: absolute; left: 8px; right: 8px; height: 2px; border-radius: 2px; background: var(--kb-blue); }
.kwt-row.drop-before::before { top: -1px; }
.kwt-row.drop-after::after { bottom: -1px; }
.kwt-caret { width: 18px; height: 20px; flex: 0 0 18px; display: grid; place-items: center; border: none; background: transparent; color: var(--kb-faint); cursor: pointer; border-radius: 5px; padding: 0; }
.kwt-caret :deep(svg) { transition: transform .14s; }
.kwt-caret.open :deep(svg) { transform: rotate(90deg); }
.kwt-caret:hover { background: rgba(31, 35, 41, .06); color: var(--kb-ink); }
.kwt-caret-space { width: 18px; flex: 0 0 18px; }
.kwt-row-icon { color: var(--kb-faint); }
.kwt-row-label { flex: 1; min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.kwt-row-pin { color: var(--kb-blue); display: grid; place-items: center; }
.kwt-row-actions {
  position: absolute;
  right: 4px;
  top: 50%;
  transform: translateY(-50%);
  display: flex;
  gap: 1px;
  padding-left: 14px;
  border-radius: 6px;
  background: linear-gradient(90deg, transparent, var(--kb-hover) 28%);
  opacity: 0;
  transition: opacity .1s;
}
.kwt-row:hover .kwt-row-actions { opacity: 1; }
.kwt-row.active .kwt-row-actions { background: linear-gradient(90deg, transparent, var(--kb-active) 28%); }
.kwt-row-actions button { width: 22px; height: 22px; display: grid; place-items: center; border: none; border-radius: 5px; background: transparent; color: var(--kb-muted); cursor: pointer; padding: 0; }
.kwt-row-actions button:hover { background: rgba(31, 35, 41, .08); color: var(--kb-ink); }
.kwt-rename { flex: 1; min-width: 0; height: 24px; border: 1px solid var(--kb-blue); border-radius: 6px; background: var(--kb-bg); color: var(--kb-ink); font-size: 13px; padding: 0 6px; outline: none; }
.kwt-empty { padding: 18px 12px; font-size: 12.5px; color: var(--kb-faint); text-align: center; }

.kwt-outline { flex: 1; min-height: 0; display: flex; flex-direction: column; }
.kwt-outline-collapse { align-self: flex-start; margin: 2px 10px 0; width: 28px; height: 28px; display: grid; place-items: center; border: none; border-radius: 7px; background: transparent; color: var(--kb-muted); cursor: pointer; }
.kwt-outline-collapse:hover { background: var(--kb-hover); color: var(--kb-ink); }
.kwt-outline-title { padding: 4px 16px 8px; font-size: 14.5px; font-weight: 650; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.kwt-outline-item {
  display: block;
  width: 100%;
  border: none;
  background: transparent;
  color: var(--kb-ink-2);
  font-size: 13.5px;
  text-align: left;
  padding: 6px 12px;
  border-radius: 7px;
  cursor: pointer;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.kwt-outline-item:hover { background: var(--kb-hover); }
.kwt-outline-item.sub { color: var(--kb-muted); font-size: 13px; }
.kwt-outline-item.active { color: var(--kb-blue); font-weight: 600; background: var(--kb-active); }

.kwt-foot { position: relative; display: flex; align-items: center; justify-content: space-around; padding: 6px 10px; border-top: 1px solid var(--kb-line-soft); }
.kwt-foot > button { width: 32px; height: 32px; display: grid; place-items: center; border: none; border-radius: 8px; background: transparent; color: var(--kb-muted); cursor: pointer; }
.kwt-foot > button:hover,
.kwt-foot > button.active { background: var(--kb-hover); color: var(--kb-blue); }

.kwt-pop {
  position: absolute;
  z-index: 30;
  left: 10px;
  top: calc(100% + 4px);
  min-width: 190px;
  padding: 6px;
  border: 1px solid var(--kb-line);
  border-radius: 10px;
  background: var(--kb-bg);
  box-shadow: var(--kb-shadow);
}
.kwt-pop-right { left: auto; right: 10px; }
.kwt-pop-up { left: 10px; bottom: calc(100% + 6px); top: auto; }
.kwt-pop-title { padding: 5px 9px 3px; font-size: 11.5px; color: var(--kb-faint); }
.kwt-pop-item { display: flex; align-items: center; gap: 8px; width: 100%; height: 32px; padding: 0 9px; border: none; border-radius: 7px; background: transparent; color: var(--kb-ink); font-size: 13px; cursor: pointer; text-align: left; }
.kwt-pop-item:hover { background: var(--kb-hover); }
.kwt-pop-item.active { color: var(--kb-blue); }
.kwt-pop-item em { margin-left: auto; font-style: normal; font-size: 11px; color: var(--kb-faint); }
.kwt-dot { width: 8px; height: 8px; border-radius: 3px; flex: 0 0 8px; }
.kwt-switch { display: flex; align-items: center; gap: 8px; padding: 6px 9px; font-size: 13px; cursor: pointer; }
.kwt-switch input { accent-color: var(--kb-blue); }
.kwt-stat { display: flex; align-items: baseline; justify-content: space-between; padding: 5px 10px; font-size: 12.5px; color: var(--kb-muted); }
.kwt-stat b { font-size: 14px; color: var(--kb-ink); font-variant-numeric: tabular-nums; }
.kwt-menu-scrim { position: fixed; inset: 0; z-index: 1390; }
.kwt-row-menu { width: 200px; z-index: 1395; }
.truncate { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
</style>
