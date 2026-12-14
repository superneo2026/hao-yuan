<script setup>
import { computed, ref, watch } from 'vue'
import { api } from '../../api/client'
import { toast } from '../../stores/app'
import { useKnowledge } from '../../knowledge/store.js'
import { flattenFolders } from '../../knowledge/utils.js'
import KModal from './KModal.vue'

const props = defineProps({
  doc: { type: Object, required: true }
})

const emit = defineEmits(['close', 'moved'])

const { state, loadTree, treeOf, moveNode } = useKnowledge()

const baseId = ref(props.doc.base_id)
const folderId = ref(props.doc.folder_id || '')
const parentDocId = ref(props.doc.parent_doc_id || '')
const saving = ref(false)

const tree = computed(() => treeOf(baseId.value))
const folderOptions = computed(() => flattenFolders(tree.value.folders || []))
const docOptions = computed(() => {
  const docs = tree.value.docs || []
  const blocked = new Set([props.doc.id])
  let grew = true
  while (grew) {
    grew = false
    for (const item of docs) {
      if (!blocked.has(item.id) && blocked.has(item.parent_doc_id || '')) {
        blocked.add(item.id)
        grew = true
      }
    }
  }
  return docs.filter((item) => !blocked.has(item.id))
})

async function ensure(id) {
  if (!id) return
  await loadTree(id)
}

watch(baseId, async (id) => {
  folderId.value = ''
  parentDocId.value = ''
  await ensure(id)
}, { immediate: true })

async function confirm() {
  saving.value = true
  try {
    if (baseId.value === props.doc.base_id) {
      await moveNode({
        kind: 'doc',
        id: props.doc.id,
        base_id: baseId.value,
        parent_id: folderId.value,
        parent_doc_id: parentDocId.value,
        position: -1
      })
    } else {
      await api.updateKnowledgeDoc(props.doc.id, {
        base_id: baseId.value,
        folder_id: folderId.value,
        parent_doc_id: parentDocId.value
      })
      await loadTree(props.doc.base_id, true)
      await loadTree(baseId.value, true)
      toast('已移动到其他知识库', 'good', 1800)
    }
    emit('moved', { base_id: baseId.value })
    emit('close')
  } catch (error) {
    toast(error.message || '移动失败', 'bad', 4000)
  } finally {
    saving.value = false
  }
}
</script>

<template>
  <KModal title="移动到" icon="move" width="460px" @close="emit('close')">
    <label class="kfield">
      <span>知识库</span>
      <select v-model="baseId" class="kselect">
        <option v-for="base in state.bases" :key="base.id" :value="base.id">{{ base.name }}</option>
      </select>
    </label>
    <label class="kfield">
      <span>文件夹</span>
      <select v-model="folderId" class="kselect" :disabled="!!parentDocId">
        <option value="">/ 根目录</option>
        <option v-for="folder in folderOptions" :key="folder.id" :value="folder.id">{{ '　'.repeat(folder.depth) }}{{ folder.name }}</option>
      </select>
    </label>
    <label class="kfield">
      <span>父文档（成为其子页面）</span>
      <select v-model="parentDocId" class="kselect">
        <option value="">无（作为顶层页面）</option>
        <option v-for="item in docOptions" :key="item.id" :value="item.id">{{ item.title }}</option>
      </select>
    </label>
    <p class="khint">选择父文档后，文档会移动到父文档所在的文件夹。</p>
    <template #footer>
      <button type="button" class="kbtn" @click="emit('close')">取消</button>
      <button type="button" class="kbtn primary" :disabled="saving" @click="confirm">移动</button>
    </template>
  </KModal>
</template>
