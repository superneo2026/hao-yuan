<script setup>
import { computed } from 'vue'
import KModal from './KModal.vue'
import { fmtDateTime, fmtNum } from '../../knowledge/utils.js'

const props = defineProps({
  doc: { type: Object, default: null },
  path: { type: Array, default: () => [] },
  versionCount: { type: Number, default: 0 },
  commentCount: { type: Number, default: 0 },
  wordTotal: { type: Number, default: 0 }
})

const emit = defineEmits(['close'])

const rows = computed(() => {
  const doc = props.doc || {}
  return [
    { label: '标题', value: doc.title || '无标题页面' },
    { label: '文档 ID', value: doc.id || '—' },
    { label: '所有者', value: doc.owner || '本地用户' },
    { label: '最后编辑', value: doc.last_editor || doc.owner || '本地用户' },
    { label: '位置', value: props.path.join(' / ') || '—' },
    { label: '创建时间', value: fmtDateTime(doc.created_at) },
    { label: '最后修改', value: fmtDateTime(doc.updated_at) },
    { label: '字数', value: `${fmtNum(props.wordTotal)} 字` },
    { label: '阅读次数', value: `${fmtNum(doc.views || 0)} 次` },
    { label: '历史版本', value: `${props.versionCount} 个` },
    { label: '评论', value: `${props.commentCount} 条` },
    { label: '权限', value: (doc.settings?.permission || 'edit') === 'edit' ? '可编辑' : '仅阅读' }
  ]
})
</script>

<template>
  <KModal title="文档信息" icon="info" width="460px" @close="emit('close')">
    <div class="info-list">
      <div v-for="row in rows" :key="row.label" class="info-row">
        <span class="info-label">{{ row.label }}</span>
        <span class="info-value">{{ row.value }}</span>
      </div>
    </div>
    <template #footer>
      <button type="button" class="kbtn primary" @click="emit('close')">完成</button>
    </template>
  </KModal>
</template>

<style scoped>
.info-list { display: flex; flex-direction: column; }
.info-row { display: flex; align-items: baseline; gap: 14px; padding: 9px 2px; border-bottom: 1px solid var(--kb-line-soft); font-size: 13.5px; }
.info-row:last-child { border-bottom: none; }
.info-label { flex: 0 0 92px; color: var(--kb-faint); font-size: 13px; }
.info-value { flex: 1; min-width: 0; color: var(--kb-ink); word-break: break-all; }
</style>
