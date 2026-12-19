import { reactive } from 'vue'
import { api } from '../api/client'
import { toast } from '../stores/app'

const state = reactive({
  bases: [],
  trees: {},
  loadingBases: false,
  loadingTrees: {},
  expanded: {},
  standaloneCount: 0,
  loaded: false
})

let pendingBases = null

function treeKey(baseId) {
  return baseId === null || baseId === undefined ? '' : String(baseId)
}

async function loadBases(force = false) {
  if (state.loaded && !force) return state.bases
  if (pendingBases && !force) return pendingBases
  state.loadingBases = true
  pendingBases = api
    .knowledgeBases()
    .then((res) => {
      state.bases = res.bases || []
      state.standaloneCount = Number(res.standalone?.doc_count) || 0
      state.loaded = true
      return state.bases
    })
    .catch(() => {
      state.bases = []
      return state.bases
    })
    .finally(() => {
      state.loadingBases = false
      pendingBases = null
    })
  return pendingBases
}

async function loadTree(baseId, force = false) {
  if (baseId === null || baseId === undefined) return null
  const id = String(baseId)
  if (state.trees[id] && !force) return state.trees[id]
  state.loadingTrees[id] = true
  try {
    state.trees[id] = id ? await api.knowledgeTree(id) : await api.knowledgeStandaloneTree()
    if (!id) state.standaloneCount = (state.trees[id].docs || []).length
  } catch {
    state.trees[id] = { folders: [], docs: [] }
  } finally {
    state.loadingTrees[id] = false
  }
  return state.trees[id]
}

function treeOf(baseId) {
  return state.trees[treeKey(baseId)] || { folders: [], docs: [] }
}

function baseOf(baseId) {
  if (baseId === '' || baseId === null || baseId === undefined) {
    return {
      id: '',
      name: '默认知识库',
      description: '默认收纳未归属具体知识库的文档，可随时移动到任意知识库。',
      color: '#64748b',
      doc_count: state.standaloneCount,
      updated_at: ''
    }
  }
  return state.bases.find((item) => item.id === baseId) || null
}

function isExpanded(id) {
  return !!state.expanded[id]
}

function setExpanded(id, value) {
  if (value) state.expanded[id] = true
  else delete state.expanded[id]
}

function toggleExpanded(id) {
  setExpanded(id, !state.expanded[id])
}

function expandAll(baseId, value) {
  const tree = treeOf(baseId)
  for (const folder of tree.folders || []) setExpanded(folder.id, value)
  for (const doc of tree.docs || []) {
    if ((tree.docs || []).some((item) => (item.parent_doc_id || '') === doc.id)) setExpanded(doc.id, value)
  }
}

function revealDoc(baseId, docId) {
  const tree = treeOf(baseId)
  const map = new Map((tree.docs || []).map((item) => [item.id, item]))
  if (!map.has(docId)) return
  setExpanded(docId, true)
  const guard = new Set([docId])
  let current = map.get(docId)?.parent_doc_id || ''
  while (current && map.has(current) && !guard.has(current)) {
    setExpanded(current, true)
    guard.add(current)
    current = map.get(current).parent_doc_id || ''
  }
  let folderId = map.get(docId)?.folder_id || ''
  const folders = new Map((tree.folders || []).map((item) => [item.id, item.parent_id || '']))
  while (folderId && folders.has(folderId) && !guard.has(folderId)) {
    setExpanded(folderId, true)
    guard.add(folderId)
    folderId = folders.get(folderId)
  }
}

async function createDoc(baseId, payload = {}) {
  const saved = await api.addKnowledgeDocText(baseId, { title: '', content: '', tags: '', ...payload })
  await Promise.all([loadBases(true), loadTree(baseId, true)])
  return saved
}

async function createFolder(baseId, payload = {}) {
  const saved = await api.createKnowledgeFolder(baseId, payload)
  await loadTree(baseId, true)
  return saved
}

async function renameNode(kind, id, baseId, value) {
  const name = String(value || '').trim()
  if (!name) return
  if (kind === 'doc') {
    await api.updateKnowledgeDoc(id, { title: name })
    const doc = (treeOf(baseId).docs || []).find((item) => item.id === id)
    if (doc) doc.title = name
  } else {
    await api.updateKnowledgeFolder(id, { name })
    const folder = (treeOf(baseId).folders || []).find((item) => item.id === id)
    if (folder) folder.name = name
  }
  toast('已重命名', 'good', 1500)
}

async function moveNode(payload) {
  const targetBase = payload.base_id === null || payload.base_id === undefined ? '' : String(payload.base_id)
  const sourceBase = payload.from_base_id === null || payload.from_base_id === undefined ? null : String(payload.from_base_id)
  await api.moveKnowledgeNode({ ...payload, base_id: targetBase })
  if (payload.parent_id) setExpanded(payload.parent_id, true)
  if (payload.parent_doc_id) setExpanded(payload.parent_doc_id, true)
  await Promise.all([loadBases(true), loadTree(targetBase, true)])
  if (sourceBase !== null && sourceBase !== targetBase) await loadTree(sourceBase, true)
  toast('已移动', 'good', 1500)
}

async function duplicateDoc(id, baseId) {
  const saved = await api.duplicateKnowledgeDoc(id)
  await Promise.all([loadBases(true), loadTree(baseId, true)])
  toast('已创建副本', 'good', 1800)
  return saved
}

async function toggleStar(id) {
  const res = await api.starKnowledgeDoc(id)
  for (const tree of Object.values(state.trees)) {
    const doc = (tree.docs || []).find((item) => item.id === id)
    if (doc) doc.starred = res.starred
  }
  toast(res.starred ? '已加入收藏' : '已取消收藏', 'good', 1800)
  return res
}

async function togglePin(id, baseId) {
  const tree = treeOf(baseId)
  const doc = (tree.docs || []).find((item) => item.id === id)
  const next = !(doc && doc.pinned)
  await api.updateKnowledgeDoc(id, { pinned: next })
  if (doc) doc.pinned = next
  toast(next ? '已添加到置顶' : '已取消置顶', 'good', 1800)
  return next
}

async function trashDoc(id, baseId) {
  await api.trashKnowledgeDoc(id)
  await Promise.all([loadBases(true), loadTree(baseId, true)])
  toast('已移入回收站', 'good', 2000)
}

async function removeFolder(id, baseId) {
  await api.deleteKnowledgeFolder(id)
  await loadTree(baseId, true)
  toast('文件夹已删除', 'good', 1800)
}

async function saveBase(payload) {
  const saved = payload.id
    ? await api.updateKnowledgeBase(payload.id, payload)
    : await api.createKnowledgeBase(payload)
  await loadBases(true)
  return saved
}

async function removeBase(id) {
  await api.deleteKnowledgeBase(id)
  delete state.trees[id]
  await loadBases(true)
  toast('知识库已删除', 'good', 1800)
}

export function useKnowledge() {
  return {
    state,
    loadBases,
    loadTree,
    treeOf,
    baseOf,
    isExpanded,
    setExpanded,
    toggleExpanded,
    expandAll,
    revealDoc,
    createDoc,
    createFolder,
    renameNode,
    moveNode,
    duplicateDoc,
    toggleStar,
    togglePin,
    trashDoc,
    removeFolder,
    saveBase,
    removeBase
  }
}
