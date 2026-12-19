<script setup>
import KModal from './KModal.vue'
import KbIcon from '../KbIcon.vue'

defineProps({
  title: { type: String, default: '确认删除' },
  message: { type: String, default: '' },
  warn: { type: String, default: '' },
  confirmText: { type: String, default: '删除' },
  busy: { type: Boolean, default: false },
  icon: { type: String, default: 'trash' },
  tone: { type: String, default: 'danger' }
})

const emit = defineEmits(['close', 'confirm'])
</script>

<template>
  <KModal :title="title" :icon="icon" width="440px" @close="!busy && emit('close')">
    <div class="kconfirm">
      <span class="kconfirm-ico" :class="tone"><KbIcon :name="icon" :size="20" /></span>
      <div class="kconfirm-main">
        <b>{{ message }}</b>
        <p><slot /></p>
      </div>
    </div>
    <div v-if="warn" class="kconfirm-warn">
      <KbIcon name="info" :size="14" />
      <span>{{ warn }}</span>
    </div>
    <template #footer>
      <button type="button" class="kbtn" :disabled="busy" @click="emit('close')">取消</button>
      <button type="button" class="kbtn solid" :class="tone === 'danger' ? 'danger' : 'primary'" :disabled="busy" @click="emit('confirm')">
        <KbIcon :name="icon" :size="14" /> {{ busy ? '处理中…' : confirmText }}
      </button>
    </template>
  </KModal>
</template>

<style scoped>
.kconfirm { display: flex; align-items: flex-start; gap: 12px; }
.kconfirm-ico { width: 40px; height: 40px; flex: 0 0 40px; display: grid; place-items: center; border-radius: 12px; background: rgba(245, 63, 63, .1); color: #f53f3f; }
.kconfirm-ico.info { background: var(--kb-blue-soft, rgba(51, 112, 255, .1)); color: var(--kb-blue, #3370ff); }
.kconfirm-main { flex: 1; min-width: 0; padding-top: 2px; }
.kconfirm-main b { display: block; font-size: 14px; font-weight: 600; color: var(--kb-ink); line-height: 1.5; word-break: break-word; }
.kconfirm-main p { margin: 5px 0 0; font-size: 12.5px; color: var(--kb-muted); line-height: 1.6; }
.kconfirm-warn { display: flex; align-items: flex-start; gap: 7px; margin-top: 12px; padding: 9px 11px; border-radius: 9px; background: rgba(242, 185, 104, .16); color: #b46f12; font-size: 12.5px; line-height: 1.5; }
.kconfirm-warn :deep(svg) { flex: 0 0 auto; margin-top: 1px; }
</style>
