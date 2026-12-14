<script setup>
import { reactive, ref } from 'vue'
import { PALETTE } from '../../knowledge/utils.js'
import KModal from './KModal.vue'

const props = defineProps({
  base: { type: Object, default: null },
  colorIndex: { type: Number, default: 0 }
})

const emit = defineEmits(['close', 'save', 'delete'])

const form = reactive({
  id: props.base?.id || '',
  name: props.base?.name || '',
  description: props.base?.description || '',
  color: props.base?.color || PALETTE[props.colorIndex % PALETTE.length]
})
const saving = ref(false)

function submit() {
  if (!form.name.trim()) return
  saving.value = true
  emit('save', { id: form.id, name: form.name.trim(), description: form.description.trim(), color: form.color })
}
</script>

<template>
  <KModal :title="form.id ? '知识库设置' : '新建知识库'" icon="database" width="460px" @close="emit('close')">
    <label class="kfield">
      <span>名称</span>
      <input v-model="form.name" class="kinput" placeholder="例如：产品知识库" @keydown.enter.prevent="submit" />
    </label>
    <label class="kfield">
      <span>描述</span>
      <textarea v-model="form.description" class="ktextarea" rows="3" placeholder="这个知识库收录什么内容…"></textarea>
    </label>
    <div class="kfield">
      <span>主题色</span>
      <div class="base-swatches">
        <button
          v-for="color in PALETTE"
          :key="color"
          type="button"
          class="base-swatch"
          :class="{ active: form.color === color }"
          :style="{ background: color }"
          @click="form.color = color"
        ></button>
      </div>
    </div>
    <template #footer>
      <button v-if="form.id" type="button" class="kbtn danger" @click="emit('delete', form.id)">删除知识库</button>
      <span class="sp"></span>
      <button type="button" class="kbtn" @click="emit('close')">取消</button>
      <button type="button" class="kbtn primary" :disabled="saving || !form.name.trim()" @click="submit">保存</button>
    </template>
  </KModal>
</template>

<style scoped>
.base-swatches { display: flex; flex-wrap: wrap; gap: 9px; }
.base-swatch { width: 30px; height: 30px; border-radius: 9px; border: 2px solid transparent; cursor: pointer; padding: 0; transition: transform .12s; }
.base-swatch:hover { transform: scale(1.08); }
.base-swatch.active { border-color: var(--kb-ink); box-shadow: 0 0 0 2px var(--kb-bg), 0 0 0 4px var(--kb-blue-line); }
</style>
