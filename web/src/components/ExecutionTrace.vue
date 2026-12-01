<script setup>
import { computed } from 'vue'
import Icon from './Icon.vue'
import ToolCard from './ToolCard.vue'

const props = defineProps({
  tools: { type: Array, default: () => [] },
  compact: { type: Boolean, default: false }
})

const total = computed(() => props.tools.length)
const done = computed(() => props.tools.filter((tool) => (tool.status || 'done') === 'done').length)
const failed = computed(() => props.tools.filter((tool) => tool.status === 'error').length)
const running = computed(() => props.tools.some((tool) => tool.status === 'running'))
const progress = computed(() => (total.value ? Math.round(((done.value + failed.value) / total.value) * 100) : 0))
const traceStyle = computed(() => ({ '--trace-progress': `${Math.max(progress.value, running.value ? 4 : 0)}%` }))
</script>

<template>
  <div class="execution-trace" :class="{ compact, running, 'has-error': failed }" :style="traceStyle">
    <span class="trace-rail" aria-hidden="true"><span class="trace-fill" /></span>
    <div
      v-for="(tool, index) in tools"
      :key="tool.call_id || index"
      class="trace-step"
      :class="tool.status || 'done'"
      :style="{ '--trace-index': index }"
    >
      <span class="trace-node">
        <span v-if="tool.status === 'running'" class="trace-spinner" />
        <Icon v-else-if="tool.status === 'error'" name="x" :size="9" :stroke="2.6" />
        <Icon v-else name="check" :size="9" :stroke="2.6" />
      </span>
      <div class="trace-card">
        <ToolCard :item="tool" :step="index + 1" />
      </div>
    </div>
  </div>
</template>

<style scoped>
.execution-trace {
  position: relative;
  display: flex;
  flex-direction: column;
  gap: 5px;
  padding-left: 22px;
}
.execution-trace.compact { padding-left: 18px; }
.trace-rail {
  position: absolute;
  left: 8px;
  top: 9px;
  bottom: 13px;
  width: 1.5px;
  border-radius: 99px;
  background: var(--line);
  overflow: hidden;
}
.compact .trace-rail { left: 7px; }
.trace-fill {
  display: block;
  width: 100%;
  height: var(--trace-progress, 0%);
  min-height: 0;
  border-radius: inherit;
  background: linear-gradient(180deg, var(--agent, var(--brand)), var(--agent-2, var(--brand-2)));
  box-shadow: 0 0 10px color-mix(in srgb, var(--agent, var(--brand)) 46%, transparent);
  transition: height .45s var(--ease);
}
.execution-trace.has-error .trace-fill { background: linear-gradient(180deg, var(--bad), color-mix(in srgb, var(--bad) 50%, var(--warn))); }
.trace-step {
  position: relative;
  display: grid;
  grid-template-columns: 15px minmax(0, 1fr);
  gap: 7px;
  align-items: start;
  animation: trace-step-in .32s var(--ease-spring) both;
  animation-delay: calc(var(--trace-index, 0) * 32ms);
}
.trace-node {
  position: relative;
  z-index: 1;
  width: 15px;
  height: 15px;
  margin-top: 9px;
  border-radius: 50%;
  display: grid;
  place-items: center;
  background: var(--surface);
  border: 1.5px solid var(--good);
  color: var(--good);
  box-shadow: 0 0 0 3px var(--surface);
}
.trace-step.running .trace-node {
  border-color: var(--agent, var(--brand));
  color: var(--agent, var(--brand));
  box-shadow: 0 0 0 3px var(--surface), 0 0 0 6px color-mix(in srgb, var(--agent, var(--brand)) 12%, transparent);
  animation: trace-node-pulse 1.6s ease-in-out infinite;
}
.trace-step.error .trace-node { border-color: var(--bad); color: var(--bad); }
.trace-spinner {
  width: 7px;
  height: 7px;
  border-radius: 50%;
  border: 1.5px solid color-mix(in srgb, var(--agent, var(--brand)) 26%, transparent);
  border-top-color: var(--agent, var(--brand));
  animation: spin .7s linear infinite;
}
.trace-card :deep(.tool-state) { display: none; }
.trace-card :deep(.tool-line) { padding-left: 9px; }
.trace-card {
  min-width: 0;
  border: 1px solid var(--line);
  border-radius: 10px;
  background: color-mix(in srgb, var(--surface-2) 45%, var(--surface));
  overflow: hidden;
  transition: border-color .16s var(--ease), background .16s var(--ease);
}
.trace-step.running .trace-card { border-color: color-mix(in srgb, var(--agent, var(--brand)) 34%, var(--line)); background: color-mix(in srgb, var(--agent, var(--brand)) 5%, var(--surface)); }
.trace-step.error .trace-card { border-color: color-mix(in srgb, var(--bad) 30%, var(--line)); }
.compact .trace-card { border-radius: 9px; }
@keyframes trace-step-in {
  from { opacity: 0; transform: translateY(5px); }
  to { opacity: 1; transform: translateY(0); }
}
@keyframes trace-node-pulse {
  0%, 100% { transform: scale(.92); }
  50% { transform: scale(1.08); }
}
@media (prefers-reduced-motion: reduce) {
  .trace-step, .trace-step.running .trace-node { animation: none; }
  .trace-fill { transition: none; }
}
</style>
