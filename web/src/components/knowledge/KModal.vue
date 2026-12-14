<script setup>
import KbIcon from '../KbIcon.vue'

defineProps({
  title: { type: String, default: '' },
  width: { type: String, default: '520px' },
  icon: { type: String, default: '' },
  tight: { type: Boolean, default: false }
})

const emit = defineEmits(['close'])
</script>

<template>
  <Teleport to="body">
    <div class="km-scrim" @mousedown.self="emit('close')">
      <div class="km-modal" :style="{ width: `min(${width}, 100%)` }" role="dialog" aria-modal="true">
        <header class="km-head">
          <span v-if="icon" class="km-head-icon"><KbIcon :name="icon" :size="16" /></span>
          <h3>{{ title }}</h3>
          <slot name="head-extra"></slot>
          <button type="button" class="km-x" title="关闭" @click="emit('close')"><KbIcon name="close" :size="16" /></button>
        </header>
        <div class="km-body" :class="{ tight }"><slot /></div>
        <footer v-if="$slots.footer" class="km-foot"><slot name="footer" /></footer>
      </div>
    </div>
  </Teleport>
</template>
