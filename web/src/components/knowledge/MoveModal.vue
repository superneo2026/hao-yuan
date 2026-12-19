<script setup>
import { computed, ref, watch } from 'vue'
import { toast } from '../../stores/app'
import { useKnowledge } from '../../knowledge/store.js'
import { flattenFolders } from '../../knowledge/utils.js'
import KModal from './KModal.vue'

const props = defineProps({
  doc: { type: Object, required: true }
})

const emit = defineEmits(['close', 'moved'])

const { state, loadTree, treeOf, moveNode } = useKnowledge()

const baseId = ref(props.doc.base_id || '')
const folderId = ref(props.doc.folder_id || '')
const parentDocId = ref(props.doc.parent_doc_id || '')
const saving = ref(false)

const isStandalone = computed(() => !baseId.value)
const tree = computed(() => treeOf(baseId.value))
const folderOptions = computed(() => (isStandalone.value ? [] : flattenFolders(tree.value.folders || [])))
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
  if (id === null || id === undefined) return
  await loadTree(id)
}

ensure(props.doc.base_id || '')

watch(baseId, async (id) => {
  folderId.value = ''
  parentDocId.value = ''
  await ensure(id)
})

async function confirm() {
  saving.value = true
  try {
    const targetBase = isStandalone.value ? '' : baseId.value
    await moveNode({
      kind: 'doc',
      id: props.doc.id,
      base_id: targetBase,
      from_base_id: props.doc.base_id || '',
      parent_id: targetBase ? folderId.value : '',
      parent_doc_id: parentDocId.value,
      position: -1
    })
    emit('moved', { base_id: targetBase })
    emit('close')
  } catch (error) {
    toast(error?.message || '移动失败', 'bad', 4000)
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
        <option value="">默认知识库（未归属具体知识库）</option>
        <option v-for="base in state.bases" :key="base.id" :value="base.id">{{ base.name }}</option>
      </select>
    </label>
    <label class="kfield">
      <span>文件夹</span>
      <select v-model="folderId" class="kselect" :disabled="!!parentDocId || isStandalone">
        <option value="">{{ isStandalone ? '默认知识库不区分文件夹' : '/ 根目录' }}</option>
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
    <p class="khint">可移动到默认知识库或其他知识库；选择父文档后，文档会移动到父文档所在的文件夹。</p>
    <template #footer>
      <button type="button" class="kbtn" @click="emit('close')">取消</button>
      <button type="button" class="kbtn primary" :disabled="saving" @click="confirm">移动</button>
    </template>
  </KModal>
</template>
