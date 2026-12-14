<script setup>
import { ref } from 'vue'
import KModal from './KModal.vue'

const props = defineProps({
  folder: { type: Object, default: null },
  parentName: { type: String, default: '' }
})

const emit = defineEmits(['close', 'save'])

const name = ref(props.folder?.name || '')

function submit() {
  if (!name.value.trim()) return
  emit('save', { id: props.folder?.id || '', name: name.value.trim() })
}
</script>

<template>
  <KModal :title="folder ? '重命名文件夹' : '新建文件夹'" icon="folder" width="420px" @close="emit('close')">
    <label class="kfield">
      <span>文件夹名称</span>
      <input v-model="name" class="kinput" placeholder="例如：产品文档" @keydown.enter.prevent="submit" />
    </label>
    <p v-if="parentName" class="khint">将创建在「{{ parentName }}」下。</p>
    <template #footer>
      <button type="button" class="kbtn" @click="emit('close')">取消</button>
      <button type="button" class="kbtn primary" :disabled="!name.trim()" @click="submit">保存</button>
    </template>
  </KModal>
</template>
