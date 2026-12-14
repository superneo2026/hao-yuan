<script setup>
import { computed, onMounted, ref } from 'vue'
import { api } from '../../api/client'
import { toast } from '../../stores/app'
import { markdownToHtml } from '../../knowledge/markdown.js'
import { fmtDateTime, fmtNum } from '../../knowledge/utils.js'
import KModal from './KModal.vue'
import KbIcon from '../KbIcon.vue'

const props = defineProps({
  docId: { type: String, required: true },
  docTitle: { type: String, default: '' },
  author: { type: String, default: '' }
})

const emit = defineEmits(['close', 'restored'])

const versions = ref([])
const loading = ref(false)
const preview = ref(null)
const label = ref('')
const saving = ref(false)

const previewHtml = computed(() => (preview.value ? markdownToHtml(preview.value.content || '') : ''))

async function load() {
  loading.value = true
  try {
    const res = await api.knowledgeDocVersions(props.docId)
    versions.value = res.versions || []
  } catch (error) {
    toast(error.message || '加载历史版本失败', 'bad', 4000)
  } finally {
    loading.value = false
  }
}

async function select(version) {
  try {
    preview.value = await api.knowledgeDocVersion(props.docId, version.id)
  } catch (error) {
    toast(error.message || '加载版本失败', 'bad', 4000)
  }
}

async function saveVersion() {
  saving.value = true
  try {
    await api.saveKnowledgeVersion(props.docId, { label: label.value.trim() || '手动保存', author: props.author })
    label.value = ''
    toast('已另存为版本', 'good', 1800)
    await load()
  } catch (error) {
    toast(error.message || '保存失败', 'bad', 4000)
  } finally {
    saving.value = false
  }
}

async function restore() {
  if (!preview.value) return
  saving.value = true
  try {
    await api.restoreKnowledgeDocVersion(props.docId, preview.value.id)
    toast('已恢复到所选版本', 'good', 1800)
    emit('restored')
    emit('close')
  } catch (error) {
    toast(error.message || '恢复失败', 'bad', 4000)
  } finally {
    saving.value = false
  }
}

onMounted(load)
</script>

<template>
  <KModal title="历史记录" icon="history" width="900px" tight @close="emit('close')">
    <div class="history">
      <div class="history-side">
        <div class="history-save">
          <input v-model="label" class="kinput" placeholder="版本名称（可选）" @keydown.enter.prevent="saveVersion" />
          <button type="button" class="kbtn sm" :disabled="saving" @click="saveVersion"><KbIcon name="save-version" :size="14" /> 另存为版本</button>
        </div>
        <div class="history-list">
          <div v-if="loading" class="kempty"><span class="kspin"></span></div>
          <button
            v-for="version in versions"
            :key="version.id"
            type="button"
            class="history-item"
            :class="{ active: preview && preview.id === version.id }"
            @click="select(version)"
          >
            <span class="history-dot"></span>
            <span class="history-main">
              <b>{{ version.label || version.title || '自动保存' }}</b>
              <small>{{ fmtDateTime(version.created_at) }} · {{ fmtNum(version.size) }} 字</small>
              <small v-if="version.author">{{ version.author }}</small>
            </span>
          </button>
          <div v-if="!loading && !versions.length" class="kempty">
            <KbIcon name="history" :size="24" />
            <b>暂无历史版本</b>
            <span>编辑并保存后会自动生成版本快照</span>
          </div>
        </div>
      </div>
      <div class="history-preview">
        <template v-if="preview">
          <div class="history-preview-head">
            <div>
              <b>{{ preview.label || preview.title || '历史版本' }}</b>
              <small>{{ fmtDateTime(preview.created_at) }}</small>
            </div>
            <button type="button" class="kbtn primary sm" :disabled="saving" @click="restore"><KbIcon name="history" :size="14" /> 恢复此版本</button>
          </div>
          <div class="history-body" v-html="previewHtml"></div>
        </template>
        <div v-else class="kempty">
          <KbIcon name="eye" :size="26" />
          <span>选择左侧版本查看内容</span>
        </div>
      </div>
    </div>
  </KModal>
</template>

<style scoped>
.history { display: grid; grid-template-columns: 280px minmax(0, 1fr); height: min(70vh, 620px); }
.history-side { display: flex; flex-direction: column; min-height: 0; border-right: 1px solid var(--kb-line-soft); }
.history-save { display: flex; flex-direction: column; gap: 8px; padding: 12px; border-bottom: 1px solid var(--kb-line-soft); }
.history-list { flex: 1; min-height: 0; overflow-y: auto; padding: 8px; display: flex; flex-direction: column; gap: 2px; }
.history-item { display: flex; align-items: flex-start; gap: 9px; width: 100%; padding: 9px 10px; border: 1px solid transparent; border-radius: 9px; background: transparent; color: var(--kb-ink); text-align: left; cursor: pointer; }
.history-item:hover { background: var(--kb-hover); }
.history-item.active { background: var(--kb-active); border-color: var(--kb-blue-line); }
.history-dot { width: 7px; height: 7px; margin-top: 6px; border-radius: 50%; background: var(--kb-blue); flex-shrink: 0; }
.history-main { min-width: 0; display: flex; flex-direction: column; gap: 2px; }
.history-main b { font-size: 13px; font-weight: 600; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.history-main small { font-size: 11.5px; color: var(--kb-faint); }
.history-preview { min-width: 0; min-height: 0; overflow-y: auto; padding: 18px 22px; }
.history-preview-head { display: flex; align-items: center; justify-content: space-between; gap: 12px; padding-bottom: 12px; margin-bottom: 14px; border-bottom: 1px solid var(--kb-line-soft); }
.history-preview-head b { display: block; font-size: 14.5px; }
.history-preview-head small { font-size: 12px; color: var(--kb-faint); }
.history-body { font-size: 14.5px; line-height: 1.75; word-break: break-word; }
.history-body :deep(h1) { font-size: 24px; }
.history-body :deep(h2) { font-size: 19px; }
.history-body :deep(h3) { font-size: 16px; }
.history-body :deep(img) { max-width: 100%; border-radius: 8px; }
.history-body :deep(pre) { background: var(--kb-bg-2); padding: 12px 14px; border-radius: 9px; overflow: auto; }
.history-body :deep(blockquote) { margin: 1em 0; padding: 4px 14px; border-left: 3px solid var(--kb-line); color: var(--kb-muted); }
.history-body :deep(table) { border-collapse: collapse; width: 100%; }
.history-body :deep(th),
.history-body :deep(td) { border: 1px solid var(--kb-line); padding: 7px 10px; }
@media (max-width: 720px) {
  .history { grid-template-columns: 1fr; height: 78vh; }
  .history-side { max-height: 42%; border-right: none; border-bottom: 1px solid var(--kb-line-soft); }
}
</style>
