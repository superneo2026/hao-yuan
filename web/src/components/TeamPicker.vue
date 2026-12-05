<script setup>
import { t } from '../i18n'
import Icon from './Icon.vue'
import Modal from './Modal.vue'

defineProps({
  current: { type: String, default: '' }
})
const emit = defineEmits(['close', 'select'])

function choose(id) {
  emit('select', id)
}
</script>

<template>
  <Modal
    :title="t('chat.agentModeTitle', {}, '执行方式')"
    :subtitle="t('chat.agentModeSubtitle', {}, '单 Agent 更快更省；多 Agent 由模型判断是否拆分、拆几个、如何分工。')"
    width="560px"
    hide-footer
    @close="emit('close')"
  >
    <div class="team-hint">
      <Icon name="shield" :size="14" />
      <span>{{ t('chat.agentModeHint', {}, '多 Agent 模式会先让模型做规划：简单问答仍按单 Agent 执行；只有确实可拆分、能并行的任务才会创建多个 AI 员工。') }}</span>
    </div>

    <div class="team-list">
      <button type="button" class="team-card" :class="{ active: current !== 'multi' }" @click="choose('')">
        <span class="team-card-icon"><Icon name="terminal" :size="18" /></span>
        <span class="team-card-copy">
          <b>{{ t('chat.singleAgent', {}, '单 Agent') }}</b>
          <span>{{ t('chat.singleAgentDesc', {}, '默认模式。大多数任务更快、更省、上下文更连续。') }}</span>
        </span>
        <span v-if="current !== 'multi'" class="team-check"><Icon name="check" :size="13" /></span>
      </button>

      <button type="button" class="team-card" :class="{ active: current === 'multi' }" @click="choose('multi')">
        <span class="team-card-icon"><Icon name="network" :size="18" /></span>
        <span class="team-card-copy">
          <b>{{ t('chat.multiAgent', {}, '多 Agent') }}</b>
          <span>{{ t('chat.multiAgentDesc', {}, '由模型判断是否需要多个员工、需要几个以及如何分工；简单问题会自动回退单 Agent。') }}</span>
        </span>
        <span v-if="current === 'multi'" class="team-check"><Icon name="check" :size="13" /></span>
      </button>
    </div>
  </Modal>
</template>

<style scoped>
.team-hint {
  display: flex;
  gap: 8px;
  align-items: flex-start;
  padding: 10px 12px;
  margin-bottom: 12px;
  border: 1px solid color-mix(in srgb, var(--warn) 30%, var(--line));
  background: var(--warn-soft);
  color: var(--warn);
  border-radius: 10px;
  font-size: 11.5px;
  line-height: 1.55;
}
.team-list {
  display: flex;
  flex-direction: column;
  gap: 8px;
}
.team-card {
  display: flex;
  align-items: flex-start;
  gap: 10px;
  width: 100%;
  padding: 12px;
  border: 1px solid var(--line);
  border-radius: 12px;
  background: var(--surface);
  color: var(--ink-2);
  text-align: left;
  transition: border-color 0.16s var(--ease), background 0.16s var(--ease);
}
.team-card:hover {
  border-color: var(--line-strong);
  background: var(--surface-2);
}
.team-card.active {
  border-color: var(--brand-line);
  background: var(--brand-soft);
}
.team-card-icon {
  width: 34px;
  height: 34px;
  flex: 0 0 34px;
  display: grid;
  place-items: center;
  border-radius: 9px;
  background: var(--surface-2);
  color: var(--brand);
  border: 1px solid var(--line);
}
.team-card-copy {
  display: flex;
  flex-direction: column;
  gap: 3px;
  min-width: 0;
  flex: 1;
}
.team-card-copy b {
  font-size: 13px;
  color: var(--ink);
}
.team-card-copy > span {
  font-size: 11.5px;
  color: var(--muted);
  line-height: 1.5;
}
.team-check {
  color: var(--brand);
  flex: 0 0 auto;
  margin-top: 6px;
}
</style>
