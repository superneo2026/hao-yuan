<script setup>
import { useRouter } from 'vue-router'
import { currentSession } from '../../stores/app'
import TerminalPanel from '../../components/TerminalPanel.vue'

const router = useRouter()

function close() {
  if (window.history.length > 1) router.back()
  else router.push('/m/me')
}
</script>

<template>
  <section class="mobile-terminal">
    <TerminalPanel fullscreen :height="0" :workspace="currentSession?.workspace || ''" @close="close" />
  </section>
</template>

<style scoped>
.mobile-terminal {
  flex: 1;
  min-height: 0;
  display: flex;
  flex-direction: column;
  background: var(--surface);
}
.mobile-terminal :deep(.term-dock) { border-radius: 0; }
</style>
