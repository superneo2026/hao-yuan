<script setup>
import { computed, onMounted, ref } from 'vue'
import { api } from '../../api/client'
import { TEMPLATES } from '../../knowledge/templates.js'
import KModal from './KModal.vue'
import KbIcon from '../KbIcon.vue'

const emit = defineEmits(['close', 'pick'])

const query = ref('')
const custom = ref([])

const items = computed(() => {
  const keyword = query.value.trim().toLowerCase()
  const all = [
    ...custom.value.map((item) => ({
      id: `doc:${item.id}`,
      label: item.title || '未命名模板',
      desc: item.base_name ? `来自「${item.base_name}」` : '我的模板',
      accent: '#3370ff',
      tint: '#e1eaff',
      icon: 'doc',
      content: item.content || ''
    })),
    ...TEMPLATES
  ]
  if (!keyword) return all
  return all.filter((item) => item.label.toLowerCase().includes(keyword) || (item.desc || '').toLowerCase().includes(keyword))
})

onMounted(async () => {
  try {
    const res = await api.knowledgeTemplates()
    custom.value = res.templates || []
  } catch {
    custom.value = []
  }
})
</script>

<template>
  <KModal title="模板库" icon="template" width="880px" @close="emit('close')">
    <div class="tpl-search">
      <KbIcon name="search" :size="15" />
      <input v-model="query" placeholder="输入关键词搜索模板" />
      <button v-if="query" type="button" class="tpl-clear" @click="query = ''"><KbIcon name="close" :size="12" /></button>
    </div>
    <div v-if="items.length" class="tpl-grid">
      <button v-for="item in items" :key="item.id" type="button" class="tpl-card" @click="emit('pick', item)">
        <span class="tpl-title">{{ item.label }}</span>
        <span class="tpl-art" :style="{ background: `linear-gradient(160deg, ${item.tint || '#e1eaff'}, #ffffff)` }">
          <span class="tpl-art-icon" :style="{ background: item.accent || '#3370ff' }"><KbIcon :name="item.icon || 'doc'" :size="18" /></span>
          <i></i><i></i><i></i>
        </span>
        <span class="tpl-desc">{{ item.desc }}</span>
      </button>
    </div>
    <div v-else class="kempty">
      <KbIcon name="template" :size="26" />
      <b>没有匹配的模板</b>
      <span>换个关键词，或在文档「更多 → 转换为模板」中创建自己的模板</span>
    </div>
  </KModal>
</template>

<style scoped>
.tpl-search { display: flex; align-items: center; gap: 8px; height: 38px; padding: 0 12px; margin-bottom: 16px; border: 1px solid var(--kb-line); border-radius: 10px; color: var(--kb-faint); }
.tpl-search:focus-within { border-color: var(--kb-blue); box-shadow: 0 0 0 3px var(--kb-blue-soft); }
.tpl-search input { flex: 1; min-width: 0; border: none; background: transparent; color: var(--kb-ink); font-size: 13.5px; outline: none; }
.tpl-clear { border: none; background: transparent; color: var(--kb-faint); cursor: pointer; display: grid; place-items: center; }
.tpl-grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(180px, 1fr)); gap: 12px; }
.tpl-card {
  display: flex;
  flex-direction: column;
  gap: 8px;
  padding: 12px;
  border: 1px solid var(--kb-line);
  border-radius: 12px;
  background: var(--kb-bg);
  color: var(--kb-ink);
  text-align: left;
  cursor: pointer;
  transition: transform .14s, border-color .14s, box-shadow .14s;
}
.tpl-card:hover { transform: translateY(-2px); border-color: var(--kb-blue-line); box-shadow: 0 8px 22px rgba(31, 35, 41, .08); }
.tpl-title { font-size: 14px; font-weight: 600; }
.tpl-art { position: relative; display: flex; flex-direction: column; gap: 6px; height: 96px; padding: 12px; border-radius: 9px; overflow: hidden; }
.tpl-art-icon { width: 30px; height: 30px; display: grid; place-items: center; border-radius: 9px; color: #fff; margin-bottom: 2px; }
.tpl-art i { display: block; height: 6px; border-radius: 3px; background: rgba(31, 35, 41, .12); }
.tpl-art i:nth-of-type(2) { width: 82%; }
.tpl-art i:nth-of-type(3) { width: 58%; }
.tpl-desc { font-size: 12px; color: var(--kb-faint); line-height: 1.5; }
</style>
