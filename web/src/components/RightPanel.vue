<script setup>
import { computed, ref } from 'vue'
import { artifactUrl } from '../api/client'
import { currentSession, revertStep, state, stopOrchestration, toast } from '../stores/app'
import { agentClass } from '../utils/agent'
import { t } from '../i18n'
import Icon from './Icon.vue'
import PlanPanel from './PlanPanel.vue'
import StatusPill from './StatusPill.vue'

defineProps({
  hideClose: { type: Boolean, default: false }
})
const emit = defineEmits(['close'])

const session = currentSession
const steps = computed(() => state.plan?.steps || [])
const done = computed(() => steps.value.filter((step) => step.s === 'done').length)
const artifacts = computed(() => state.artifacts || [])
const snapshotSteps = computed(() => {
  const groups = new Map()
  for (const item of state.snapshots || []) {
    const step = Number(item.step) || 0
    if (!groups.has(step)) groups.set(step, [])
    groups.get(step).push(item)
  }
  return [...groups.entries()].sort((a, b) => b[0] - a[0]).slice(0, 6)
})
const team = computed(() => {
  const teams = state.sessionTeams || []
  return teams.find((item) => ['planning', 'running', 'merging'].includes(item.status)) || teams[0] || null
})
const teamTasks = computed(() => team.value?.tasks || [])
const teamDone = computed(() => teamTasks.value.filter((task) => task.status === 'done').length)
const teamRunning = computed(() =>
  Boolean(team.value && ['planning', 'running', 'merging'].includes(team.value.status))
)
const teamProgress = computed(() => {
  const total = teamTasks.value.length
  if (!total) return 0
  const base = (teamDone.value / total) * 100
  return teamRunning.value ? Math.max(base, 10) : base
})

function teamStatusLabel(status) {
  return t(`orch.task.${status}`, {}, status)
}

function teamStatusTone(status) {
  if (status === 'done') return 'good'
  if (status === 'error') return 'bad'
  if (status === 'running' || status === 'ready') return 'brand'
  return ''
}

const stopping = ref(false)

async function stopTeam() {
  if (!team.value || stopping.value) return
  if (!window.confirm(t('orch.stopConfirm', {}, '停止正在执行的多 Agent 团队？'))) return
  stopping.value = true
  try {
    await stopOrchestration(team.value.id)
    toast(t('orch.stopped', {}, '多 Agent 任务已停止'), 'good', 2600)
  } catch (error) {
    toast(error.message, 'bad', 7000)
  } finally {
    stopping.value = false
  }
}

async function undoStep(step) {
  await revertStep(step)
}

function artifactName(item) {
  return item?.name || String(item?.path || '').split(/[\\/]/).pop() || 'artifact'
}

function isImage(item) {
  return /\.(png|jpe?g|webp|gif)$/i.test(artifactName(item))
}
</script>

<template>
  <aside class="right-panel" :class="agentClass(session?.kind)">
    <header class="panel-head">
      <span class="panel-icon"><Icon :name="team ? 'network' : 'layers'" :size="15" /></span>
      <div class="panel-title">
        <b>{{ t('session.planTitle') }}</b>
        <span v-if="team">{{ teamDone }}/{{ teamTasks.length }} · {{ team.status }}</span>
        <span v-else>{{ steps.length ? t('session.completeCount', { done, total: steps.length }) : t('plan.noPlan') }}</span>
      </div>
      <StatusPill v-if="session && !team" :status="session.status" />
      <button v-if="team && teamRunning" type="button" class="btn sm danger panel-stop" :disabled="stopping" @click="stopTeam">
        <span v-if="stopping" class="spinner" style="width: 10px; height: 10px" />
        <Icon v-else name="square" :size="10" />
        {{ t('orch.stopTeam', {}, '停止') }}
      </button>
      <button v-if="!hideClose" class="icon-btn panel-close" :title="t('common.close')" @click="emit('close')">
        <Icon name="close" :size="15" />
      </button>
    </header>
    <div class="right-body">
      <section v-if="team" class="team-plan">
        <div class="team-plan-head">
          <Icon name="network" :size="14" />
          <b>{{ t('chat.multiAgent', {}, '多 Agent') }}</b>
          <span>{{ teamDone }}/{{ teamTasks.length }}</span>
        </div>
        <div class="team-plan-progress"><span :style="{ width: `${teamProgress}%` }" /></div>
        <ol class="team-plan-list">
          <li
            v-for="(task, index) in teamTasks"
            :key="task.id"
            class="team-plan-step"
            :class="teamStatusTone(task.status)"
          >
            <span class="team-step-seq">{{ index + 1 }}</span>
            <div class="team-step-copy">
              <b>{{ task.title }}</b>
              <span>{{ task.role }}</span>
            </div>
            <span v-if="task.pending" class="badge warn">{{ t('approval.pending', {}, '待审批') }}</span>
            <span v-else-if="task.status === 'running'" class="spinner" style="width: 11px; height: 11px" />
            <span v-else class="badge" :class="teamStatusTone(task.status)">{{ teamStatusLabel(task.status) }}</span>
          </li>
        </ol>
      </section>
      <template v-else>
        <PlanPanel />
        <section v-if="artifacts.length" class="artifact-section">
          <div class="artifact-head">
            <Icon name="package" :size="14" />
            <b>{{ t('artifacts.title', {}, 'Artifacts') }}</b>
            <span>{{ artifacts.length }}</span>
          </div>
          <ul class="artifact-list">
            <li v-for="item in artifacts.slice(0, 24)" :key="item.id" class="artifact-item">
              <a :href="artifactUrl(item.id)" target="_blank" rel="noopener">
                <img v-if="isImage(item)" :src="artifactUrl(item.id)" :alt="artifactName(item)" loading="lazy" />
                <span v-else class="artifact-icon"><Icon name="document" :size="15" /></span>
                <span class="artifact-name mono truncate">{{ artifactName(item) }}</span>
              </a>
            </li>
          </ul>
        </section>
        <section v-if="snapshotSteps.length" class="artifact-section">
          <div class="artifact-head">
            <Icon name="refresh" :size="14" />
            <b>{{ t('snapshots.title', {}, '撤销历史') }}</b>
            <span>{{ state.snapshots.length }}</span>
          </div>
          <ul class="artifact-list">
            <li v-for="[step, items] in snapshotSteps" :key="step" class="artifact-item">
              <div class="snapshot-row">
                <span class="artifact-name mono truncate">
                  Step {{ step }} · {{ items.length }} {{ t('snapshots.files', {}, '个文件') }}
                </span>
                <button class="btn sm" @click="undoStep(step)">
                  {{ t('snapshots.revert', {}, '撤销') }}
                </button>
              </div>
            </li>
          </ul>
        </section>
      </template>
    </div>
  </aside>
</template>

<style scoped>
.right-panel { display: flex; flex-direction: column; min-height: 0; border-left: 1px solid var(--line); background: color-mix(in srgb, var(--surface) 72%, transparent); backdrop-filter: blur(16px); }
.panel-head { display: flex; align-items: center; gap: 9px; padding: 13px 12px 12px 14px; border-bottom: 1px solid var(--line); background: linear-gradient(135deg, color-mix(in srgb, var(--agent, var(--brand)) 6%, transparent), transparent 70%); }
.panel-icon { width: 30px; height: 30px; flex: 0 0 30px; border-radius: 9px; display: grid; place-items: center; background: var(--agent-soft, var(--brand-soft)); color: var(--agent, var(--brand)); border: 1px solid var(--agent-line, var(--brand-line)); }
.panel-title { display: flex; flex-direction: column; gap: 1px; min-width: 0; flex: 1; }
.panel-title b { font-size: 12.5px; font-weight: 640; letter-spacing: -.01em; }
.panel-title span { font-size: 10.5px; color: var(--muted); }
.panel-stop { height: 26px; flex: 0 0 auto; gap: 4px; }
.panel-close { width: 28px; height: 28px; flex: 0 0 28px; color: var(--faint); }
.panel-close:hover { color: var(--ink); }
.right-body { flex: 1; min-height: 0; overflow-y: auto; padding: 16px 14px 24px; }
.team-plan-head { display: flex; align-items: center; gap: 7px; color: var(--muted); font-size: 11px; }
.team-plan-head b { color: var(--ink-2); font-size: 12px; }
.team-plan-head span { margin-left: auto; color: var(--faint); font-size: 10px; }
.team-plan-progress { height: 4px; margin: 10px 0 12px; border-radius: 999px; background: var(--surface-3); overflow: hidden; }
.team-plan-progress span {
  display: block; height: 100%; border-radius: inherit;
  background: linear-gradient(90deg, var(--brand), var(--brand-2), var(--brand));
  background-size: 200% 100%;
  animation: teamPlanBar 1.8s linear infinite;
}
@keyframes teamPlanBar { 0% { background-position: 0% 50%; } 100% { background-position: 200% 50%; } }
.team-plan-list { list-style: none; margin: 0; padding: 0; display: flex; flex-direction: column; gap: 7px; }
.team-plan-step {
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 8px 9px;
  border: 1px solid var(--line);
  border-radius: 10px;
  background: color-mix(in srgb, var(--surface-2) 55%, transparent);
}
.team-plan-step.brand { border-color: var(--brand-line); background: var(--brand-soft); }
.team-plan-step.good { border-color: color-mix(in srgb, var(--good) 28%, var(--line)); }
.team-plan-step.bad { border-color: color-mix(in srgb, var(--bad) 32%, var(--line)); }
.team-step-seq {
  width: 20px; height: 20px; flex: 0 0 20px;
  display: grid; place-items: center;
  border-radius: 6px;
  background: var(--surface-3);
  color: var(--faint);
  font-family: var(--font-mono);
  font-size: 9.5px;
  font-weight: 700;
}
.team-plan-step.brand .team-step-seq { background: var(--brand-soft); color: var(--brand); }
.team-plan-step.good .team-step-seq { background: color-mix(in srgb, var(--good) 14%, transparent); color: var(--good); }
.team-plan-step.bad .team-step-seq { background: var(--bad-soft); color: var(--bad); }
.team-step-copy { flex: 1; min-width: 0; display: flex; flex-direction: column; gap: 1px; }
.team-step-copy b { font-size: 11.5px; color: var(--ink-2); overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.team-step-copy span { font-size: 9px; color: var(--faint); text-transform: uppercase; letter-spacing: .04em; }
.team-plan-step .spinner { flex: 0 0 auto; }
.artifact-section { margin-top: 18px; padding-top: 14px; border-top: 1px solid var(--line); }
.artifact-head { display: flex; align-items: center; gap: 7px; font-size: 11px; color: var(--muted); margin-bottom: 8px; }
.artifact-head b { color: var(--ink-2); font-size: 11.5px; }
.artifact-head span { margin-left: auto; font-size: 10px; color: var(--faint); }
.artifact-list { list-style: none; margin: 0; padding: 0; display: flex; flex-direction: column; gap: 6px; }
.artifact-item a { display: flex; align-items: center; gap: 8px; padding: 6px 7px; border: 1px solid var(--line); border-radius: 9px; text-decoration: none; color: var(--ink-2); background: var(--surface); }
.artifact-item a:hover { border-color: var(--brand-line); background: var(--brand-soft); }
.artifact-item img { width: 40px; height: 28px; object-fit: cover; border-radius: 5px; border: 1px solid var(--line); }
.artifact-icon { width: 28px; height: 28px; flex: 0 0 28px; display: grid; place-items: center; border-radius: 6px; background: var(--surface-2); color: var(--muted); }
.artifact-name { font-size: 10.5px; min-width: 0; flex: 1; }
.snapshot-row { display: flex; align-items: center; gap: 8px; width: 100%; padding: 6px 7px; border: 1px solid var(--line); border-radius: 9px; background: var(--surface); }
.snapshot-row .artifact-name { flex: 1; }
</style>
