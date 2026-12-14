<script setup>
import { onMounted, ref } from 'vue'
import { api } from '../../api/client'
import { toast } from '../../stores/app'
import { timeAgo } from '../../knowledge/utils.js'
import KModal from './KModal.vue'
import KbIcon from '../KbIcon.vue'

const emit = defineEmits(['close', 'changed'])

const docs = ref([])
const loading = ref(false)
const busy = ref(false)

async function load() {
  loading.value = true
  try {
    const res = await api.knowledgeTrash()
    docs.value = res.docs || []
  } catch (error) {
    toast(error.message || '加载回收站失败', 'bad', 4000)
  } finally {
    loading.value = false
  }
}

async function restore(doc) {
  busy.value = true
  try {
    await api.restoreKnowledgeDoc(doc.id)
    toast('已恢复', 'good', 1600)
    await load()
    emit('changed')
  } catch (error) {
    toast(error.message || '恢复失败', 'bad', 4000)
  } finally {
    busy.value = false
  }
}

async function purge(doc) {
  busy.value = true
  try {
    await api.deleteKnowledgeDoc(doc.id)
    toast('已彻底删除', 'good', 1600)
    await load()
    emit('changed')
  } catch (error) {
    toast(error.message || '删除失败', 'bad', 4000)
  } finally {
    busy.value = false
  }
}

async function empty() {
  if (!window.confirm('清空回收站后文档将无法恢复，确定继续？')) return
  busy.value = true
  try {
    await api.emptyKnowledgeTrash()
    toast('回收站已清空', 'good', 1600)
    await load()
    emit('changed')
  } catch (error) {
    toast(error.message || '清空失败', 'bad', 4000)
  } finally {
    busy.value = false
  }
}

onMounted(load)
</script>

<template>
  <KModal title="回收站" icon="trash" width="560px" @close="emit('close')">
    <div v-if="loading" class="kempty"><span class="kspin"></span></div>
    <div v-else-if="docs.length" class="klist">
      <div v-for="doc in docs" :key="doc.id" class="trash-row">
        <span class="trash-icon"><KbIcon name="doc" :size="16" /></span>
        <span class="trash-main">
          <b>{{ doc.title || '无标题页面' }}</b>
          <small>{{ doc.base_name || '未分组' }} · 删除于 {{ timeAgo(doc.deleted_at) }}</small>
        </span>
        <button type="button" class="kbtn sm" :disabled="busy" @click="restore(doc)"><KbIcon name="history" :size="13" /> 恢复</button>
        <button type="button" class="kbtn sm danger" :disabled="busy" @click="purge(doc)">彻底删除</button>
      </div>
    </div>
    <div v-else class="kempty">
      <KbIcon name="trash" :size="26" />
      <b>回收站是空的</b>
      <span>删除的文档会在这里保留，随时可以恢复</span>
    </div>
    <template #footer>
      <span class="khint">删除子页面时，所属的全部子页面也会一并移入回收站。</span>
      <span class="sp"></span>
      <button type="button" class="kbtn danger" :disabled="busy || !docs.length" @click="empty">清空回收站</button>
      <button type="button" class="kbtn primary" @click="emit('close')">完成</button>
    </template>
  </KModal>
</template>

<style scoped>
.trash-row { display: flex; align-items: center; gap: 10px; padding: 10px 8px; border-bottom: 1px solid var(--kb-line-soft); }
.trash-row:last-child { border-bottom: none; }
.trash-icon { width: 32px; height: 32px; flex: 0 0 32px; display: grid; place-items: center; border-radius: 8px; background: var(--kb-bg-2); color: var(--kb-faint); }
.trash-main { flex: 1; min-width: 0; display: flex; flex-direction: column; gap: 2px; }
.trash-main b { font-size: 13.5px; font-weight: 560; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.trash-main small { font-size: 12px; color: var(--kb-faint); }
</style>
