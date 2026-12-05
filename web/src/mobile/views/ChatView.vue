<script setup>
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { artifactUrl } from '../../api/client'
import { currentSession, hideSession, loadSessionTeams, purgeSession, renameSession, selectSession, state, stopOrchestration, toast } from '../../stores/app'
import { sessionTitle, t } from '../../i18n'
import { agentClass } from '../../utils/agent'
import AiOrb from '../../components/AiOrb.vue'
import ApprovalCard from '../../components/ApprovalCard.vue'
import Icon from '../../components/Icon.vue'
import PlanPanel from '../../components/PlanPanel.vue'
import TeamApprovalCard from '../../components/TeamApprovalCard.vue'
import TeamSummaryCard from '../../components/TeamSummaryCard.vue'
import BottomSheet from '../components/BottomSheet.vue'
import MobileComposer from '../components/MobileComposer.vue'
import MobileMessageList from '../components/MobileMessageList.vue'

const route = useRoute()
const router = useRouter()
const menuOpen = ref(false)
const planOpen = ref(false)
const swipe = ref({ active: false, startX: 0, startY: 0, dx: 0 })

const session = computed(() => currentSession.value)
const title = computed(() => (session.value ? sessionTitle(session.value) : t('session.workbenchTitle')))
const artifacts = computed(() => state.artifacts || [])
const planSteps = computed(() => state.plan?.steps || [])
const connection = computed(() => (['running', 'queued', 'waiting_input'].includes(session.value?.status) ? 'running' : session.value?.status || 'idle'))
const teams = computed(() => state.sessionTeams)
const primaryTeam = computed(
  () =>
    teams.value.find((team) => ['planning', 'running', 'merging'].includes(team.status)) ||
    teams.value[0] ||
    null
)
const teamRunning = computed(() =>
  Boolean(primaryTeam.value && ['planning', 'running', 'merging'].includes(primaryTeam.value.status))
)
const teamTasks = computed(() => primaryTeam.value?.tasks || [])
const teamDone = computed(() => teamTasks.value.filter((task) => task.status === 'done').length)
const teamPending = computed(() =>
  teams.value.some((team) => (team.tasks || []).some((task) => task.pending && task.pending.approval_id))
)
const viewMode = ref(teams.value.length ? 'team' : 'chat')

function taskStatusLabel(status) {
  return t(`orch.task.${status}`, {}, status)
}

function taskStatusTone(status) {
  if (status === 'done') return 'good'
  if (status === 'error') return 'bad'
  if (status === 'running' || status === 'ready') return 'brand'
  return ''
}

const stopping = ref(false)

async function stopTeam() {
  if (!primaryTeam.value || stopping.value) return
  if (!window.confirm(t('orch.stopConfirm', {}, '停止正在执行的多 Agent 团队？'))) return
  stopping.value = true
  try {
    await stopOrchestration(primaryTeam.value.id)
    toast(t('orch.stopped', {}, '多 Agent 任务已停止'), 'good', 2600)
  } catch (error) {
    toast(error.message, 'bad', 7000)
  } finally {
    stopping.value = false
  }
}
let teamsTimer = null

watch(
  () => teams.value.length,
  (count) => {
    viewMode.value = count ? 'team' : 'chat'
  }
)

function loadTeams() {
  if (state.currentId) loadSessionTeams(state.currentId)
}

function refreshTeamsIfRunning() {
  if (!state.currentId) return
  const active = state.sessionTeams.some((team) => ['planning', 'running', 'merging'].includes(team.status))
  if (active) loadSessionTeams(state.currentId)
}

watch(
  () => state.currentId,
  (id) => {
    if (id) loadSessionTeams(id)
  },
  { immediate: true }
)

function artifactName(item) {
  return item?.name || String(item?.path || '').split(/[\\/]/).pop() || 'artifact'
}

function isImage(item) {
  return /\.(png|jpe?g|webp|gif)$/i.test(artifactName(item))
}

watch(
  [() => route.params.id, () => state.booted],
  ([id, booted]) => {
    if (!booted) return
    if (typeof id === 'string' && id && id !== state.currentId) selectSession(id, false)
  },
  { immediate: true }
)

watch(
  () => state.currentId,
  (id) => {
    if (!id || route.name !== 'mobile-chat') return
    const routed = typeof route.params.id === 'string' ? route.params.id : ''
    if (routed === id) return
    router.replace(`/m/c/${encodeURIComponent(id)}`)
  }
)

function goBack() {
  if (window.history.length > 1) router.back()
  else router.push('/m')
}

function openTerminal() {
  menuOpen.value = false
  router.push('/m/terminal')
}

function openIde() {
  menuOpen.value = false
  router.push('/m/ide')
}

async function rename() {
  menuOpen.value = false
  if (!session.value) return
  const value = window.prompt(t('session.renamePrompt'), title.value)
  if (!value || !value.trim()) return
  await renameSession(value.trim())
}

async function archive() {
  menuOpen.value = false
  if (!session.value) return
  await hideSession(session.value.id)
  router.replace('/m')
}

async function remove() {
  menuOpen.value = false
  if (!session.value) return
  if (!window.confirm(t('session.deleteConfirm', { title: title.value }))) return
  await purgeSession(session.value.id)
  router.replace('/m')
}

async function copyLink() {
  menuOpen.value = false
  if (!session.value) return
  const href = `${window.location.origin}${window.location.pathname}#/m/c/${encodeURIComponent(session.value.id)}`
  try {
    await navigator.clipboard.writeText(href)
    toast(t('common.copied'), 'good', 1800)
  } catch {
    toast(href, 'info', 6000)
  }
}

function openPlan() {
  menuOpen.value = false
  planOpen.value = true
}

function onTouchStart(event) {
  if (event.touches.length !== 1) return
  const touch = event.touches[0]
  if (touch.clientX > 26) return
  swipe.value = { active: true, startX: touch.clientX, startY: touch.clientY, dx: 0 }
}

function onTouchMove(event) {
  if (!swipe.value.active || event.touches.length !== 1) return
  const touch = event.touches[0]
  const dx = touch.clientX - swipe.value.startX
  const dy = Math.abs(touch.clientY - swipe.value.startY)
  if (dy > Math.abs(dx) + 12) {
    swipe.value.active = false
    return
  }
  swipe.value.dx = Math.max(0, dx)
}

function onTouchEnd() {
  if (!swipe.value.active) return
  const trigger = swipe.value.dx > 72
  swipe.value = { active: false, startX: 0, startY: 0, dx: 0 }
  if (trigger) goBack()
}

onMounted(() => {
  loadTeams()
  teamsTimer = window.setInterval(refreshTeamsIfRunning, 5000)
  window.addEventListener('touchstart', onTouchStart, { passive: true })
  window.addEventListener('touchmove', onTouchMove, { passive: true })
  window.addEventListener('touchend', onTouchEnd, { passive: true })
})
onBeforeUnmount(() => {
  if (teamsTimer) clearInterval(teamsTimer)
  window.removeEventListener('touchstart', onTouchStart)
  window.removeEventListener('touchmove', onTouchMove)
  window.removeEventListener('touchend', onTouchEnd)
})
</script>

<template>
  <section class="chat-view" :class="agentClass(session?.kind)" :style="swipe.active && swipe.dx ? { transform: `translateX(${Math.min(swipe.dx, 48)}px)` } : null">
    <header class="chat-head">
      <button type="button" class="chat-icon-btn" :aria-label="t('common.back')" @click="goBack">
        <Icon name="chevron-left" :size="22" />
      </button>
      <AiOrb :status="session?.status || 'idle'" :size="34" />
      <div class="chat-title-wrap" @click="rename">
        <b class="chat-title truncate">{{ title }}</b>
        <span class="chat-sub">
          <span class="status-dot" :class="connection" />
          <span>{{ session?.model || t('session.model') }}</span>
          <span v-if="session?.workspace" class="chat-ws mono truncate">{{ session.workspace.split(/[\\/]/).filter(Boolean).pop() }}</span>
        </span>
      </div>
      <button type="button" class="chat-icon-btn" :aria-label="t('terminal.title')" :title="t('terminal.title')" @click="openTerminal">
        <Icon name="terminal" :size="20" />
      </button>
      <button type="button" class="chat-icon-btn" :class="{ active: planOpen }" :aria-label="t('session.planTitle')" @click="planOpen = true">
        <Icon name="layers" :size="20" />
      </button>
      <button type="button" class="chat-icon-btn" :aria-label="t('common.more', {}, t('nav.menu'))" @click="menuOpen = true">
        <Icon name="more" :size="21" />
      </button>
    </header>

    <div v-if="teams.length" class="m-view-switch">
      <button type="button" :class="{ active: viewMode === 'chat' }" @click="viewMode = 'chat'">
        <Icon name="message" :size="14" />
        <span>{{ t('chat.tabChat', {}, '对话') }}</span>
      </button>
      <button type="button" :class="{ active: viewMode === 'team' }" @click="viewMode = 'team'">
        <Icon name="network" :size="14" />
        <span>{{ t('chat.multiAgent', {}, '多 Agent') }}</span>
        <span v-if="teamRunning" class="m-view-live" />
        <span class="m-view-count">{{ teams.length }}</span>
      </button>
    </div>

    <MobileMessageList v-if="viewMode === 'chat' || !teams.length" />
    <div v-else class="m-team-stage" :class="{ multi: teams.length > 1 }">
      <TeamSummaryCard v-for="team in teams" :key="team.id" :team="team" />
    </div>
    <div class="m-team-approval"><TeamApprovalCard /></div>
    <ApprovalCard />
    <div v-if="viewMode === 'chat' && (teamRunning || teamPending)" class="m-team-live" :class="{ warn: teamPending }">
      <span class="m-team-live-dot" />
      <span class="m-team-live-text">{{ teamPending ? t('approval.teamTitle', {}, '多 Agent 需要权限确认') : t('chat.multiAgentRunning', {}, '多 Agent 正在执行') }}</span>
      <button type="button" @click="viewMode = 'team'">{{ t('chat.viewTeam', {}, '查看') }}</button>
    </div>
    <MobileComposer />

    <BottomSheet v-if="menuOpen" :title="title" @close="menuOpen = false">
      <div class="chat-action-list">
        <button type="button" @click="openPlan">
          <Icon name="layers" :size="18" /><span>{{ t('session.planTitle') }}</span>
          <span v-if="planSteps.length" class="chat-action-count">{{ planSteps.length }}</span>
        </button>
        <button type="button" @click="openTerminal">
          <Icon name="terminal" :size="18" /><span>{{ t('terminal.title') }}</span>
        </button>
        <button type="button" @click="openIde">
          <Icon name="code" :size="18" /><span>{{ t('ide.title') }}</span>
        </button>
        <button type="button" @click="rename">
          <Icon name="edit" :size="18" /><span>{{ t('session.renamePrompt') }}</span>
        </button>
        <button type="button" @click="copyLink">
          <Icon name="link" :size="18" /><span>{{ t('supervisor.copyLink') }}</span>
        </button>
        <button type="button" @click="archive">
          <Icon name="archive" :size="18" /><span>{{ t('session.hide') }}</span>
        </button>
        <button type="button" class="danger" @click="remove">
          <Icon name="trash" :size="18" /><span>{{ t('common.delete') }}</span>
        </button>
      </div>
    </BottomSheet>

    <BottomSheet v-if="planOpen" :title="t('session.planTitle')" :subtitle="primaryTeam ? `${teamDone}/${teamTasks.length}` : planSteps.length ? t('session.completeCount', { done: planSteps.filter((s) => s.s === 'done').length, total: planSteps.length }) : ''" full @close="planOpen = false">
      <div class="chat-plan-sheet">
        <section v-if="primaryTeam" class="m-team-plan">
          <div class="m-team-plan-head">
            <Icon name="network" :size="14" />
            <b>{{ t('chat.multiAgent', {}, '多 Agent') }}</b>
            <span>{{ teamDone }}/{{ teamTasks.length }}</span>
            <button v-if="teamRunning" type="button" class="m-team-stop" :disabled="stopping" @click="stopTeam">
              {{ t('orch.stopTeam', {}, '停止') }}
            </button>
          </div>
          <div class="m-team-plan-list">
            <div
              v-for="(task, index) in teamTasks"
              :key="task.id"
              class="m-team-plan-step"
              :class="taskStatusTone(task.status)"
            >
              <span class="m-team-step-seq">{{ index + 1 }}</span>
              <div class="m-team-step-copy">
                <b>{{ task.title }}</b>
                <span>{{ task.role }}</span>
              </div>
              <span v-if="task.pending" class="badge warn">{{ t('approval.pending', {}, '待审批') }}</span>
              <span v-else-if="task.status === 'running'" class="spinner" style="width: 11px; height: 11px" />
              <span v-else class="badge" :class="taskStatusTone(task.status)">{{ taskStatusLabel(task.status) }}</span>
            </div>
          </div>
        </section>
        <PlanPanel v-else />
        <section v-if="artifacts.length" class="chat-artifacts">
          <div class="chat-artifacts-head">
            <Icon name="package" :size="14" />
            <b>{{ t('artifacts.title', {}, 'Artifacts') }}</b>
            <span>{{ artifacts.length }}</span>
          </div>
          <ul>
            <li v-for="item in artifacts.slice(0, 30)" :key="item.id">
              <a :href="artifactUrl(item.id)" target="_blank" rel="noopener">
                <img v-if="isImage(item)" :src="artifactUrl(item.id)" :alt="artifactName(item)" loading="lazy" />
                <span v-else class="artifact-icon"><Icon name="document" :size="15" /></span>
                <span class="artifact-name mono truncate">{{ artifactName(item) }}</span>
                <Icon name="external" :size="13" />
              </a>
            </li>
          </ul>
        </section>
      </div>
    </BottomSheet>
  </section>
</template>

<style scoped>
.chat-view { flex: 1; min-height: 0; display: flex; flex-direction: column; background:
  radial-gradient(760px 420px at 86% -12%, var(--chat-wash-1), transparent 64%),
  radial-gradient(620px 360px at -8% 108%, var(--chat-wash-2), transparent 62%),
  radial-gradient(420px 260px at 50% 44%, color-mix(in srgb, var(--brand) 4%, transparent), transparent 72%);
  transition: transform .16s var(--ease);
}
.chat-head {
  position: relative;
  flex: 0 0 auto;
  display: flex;
  align-items: center;
  gap: 2px;
  min-height: calc(56px + env(safe-area-inset-top, 0px));
  padding: env(safe-area-inset-top, 0px) 8px 0 2px;
  border-bottom: 1px solid color-mix(in srgb, var(--line) 78%, transparent);
  background: color-mix(in srgb, var(--surface) 82%, transparent);
  backdrop-filter: blur(20px) saturate(145%);
  z-index: 20;
}
.chat-head::after { content: ""; position: absolute; left: 0; right: 0; bottom: -1px; height: 1px; background: linear-gradient(90deg, transparent, color-mix(in srgb, var(--brand) 34%, transparent), transparent); pointer-events: none; }
.chat-head > :deep(.ai-orb) { margin: 0 1px; }
.chat-icon-btn { width: 40px; height: 40px; flex: 0 0 40px; display: grid; place-items: center; border: 0; border-radius: 12px; background: transparent; color: var(--ink-2); }
.chat-icon-btn:active { background: var(--surface-3); }
.chat-icon-btn.active { color: var(--brand); background: var(--brand-soft); }
.chat-title-wrap { flex: 1; min-width: 0; display: flex; flex-direction: column; gap: 1px; padding: 0 2px; }
.chat-title { font-size: 14.5px; letter-spacing: -.02em; line-height: 1.25; }
.chat-sub { display: flex; align-items: center; gap: 5px; min-width: 0; color: var(--faint); font-size: 9.5px; }
.chat-sub .status-dot { width: 5px; height: 5px; flex-basis: 5px; }
.chat-ws { max-width: 42%; }
.m-view-switch { flex: 0 0 auto; display: flex; gap: 4px; margin: 8px 10px 2px; padding: 3px; border: 1px solid var(--line); border-radius: 12px; background: color-mix(in srgb, var(--surface-2) 72%, transparent); }
.m-view-switch button { flex: 1; display: inline-flex; align-items: center; justify-content: center; gap: 6px; height: 32px; border: 0; border-radius: 9px; background: transparent; color: var(--muted); font-size: 12px; font-weight: 600; }
.m-view-switch button.active { background: var(--surface); color: var(--brand); box-shadow: 0 3px 10px color-mix(in srgb, var(--brand) 12%, transparent); }
.m-view-count { min-width: 16px; height: 16px; padding: 0 5px; display: inline-flex; align-items: center; justify-content: center; border-radius: 999px; background: var(--brand-soft); color: var(--brand); font-size: 9.5px; }
.m-view-live { width: 7px; height: 7px; flex: 0 0 7px; border-radius: 50%; background: var(--brand); box-shadow: 0 0 0 3px color-mix(in srgb, var(--brand) 18%, transparent); animation: mViewPulse 1.6s ease-in-out infinite; }
@keyframes mViewPulse {
  0%, 100% { box-shadow: 0 0 0 2px color-mix(in srgb, var(--brand) 14%, transparent); }
  50% { box-shadow: 0 0 0 5px color-mix(in srgb, var(--brand) 8%, transparent); }
}
.m-team-approval { flex: 0 0 auto; }
.m-team-approval:has(.team-approval) { padding: 0 10px 8px; }
.m-team-live { flex: 0 0 auto; display: flex; align-items: center; gap: 8px; margin: 0 12px 8px; padding: 8px 10px; border: 1px solid var(--brand-line); border-radius: 11px; background: var(--brand-soft); color: var(--brand); font-size: 11.5px; }
.m-team-live.warn { border-color: color-mix(in srgb, var(--warn) 42%, var(--line)); background: var(--warn-soft); color: var(--warn); }
.m-team-live.warn .m-team-live-dot { background: var(--warn); }
.m-team-live-dot { width: 7px; height: 7px; flex: 0 0 7px; border-radius: 50%; background: var(--brand); animation: mViewPulse 1.6s ease-in-out infinite; }
.m-team-live-text { flex: 1; min-width: 0; font-weight: 600; }
.m-team-live button { height: 24px; padding: 0 9px; border-radius: 7px; border: 1px solid var(--brand-line); background: var(--surface); color: var(--brand); font: inherit; font-size: 10.5px; cursor: pointer; }
.m-team-stage { flex: 1; min-height: 0; display: flex; flex-direction: column; gap: 10px; padding: 10px 10px 12px; overflow-y: auto; }
.m-team-stage > :deep(.team-summary) { flex: 1 1 auto; min-height: 0; }
.m-team-stage.multi > :deep(.team-summary) { flex: 0 0 auto; min-height: 360px; }
.chat-action-list { display: flex; flex-direction: column; gap: 2px; }
.chat-action-list button { display: flex; align-items: center; gap: 12px; width: 100%; min-height: 48px; padding: 0 12px; border: 0; border-radius: 12px; background: transparent; color: var(--ink-2); font-size: 14px; text-align: left; }
.chat-action-list button:active { background: var(--surface-2); }
.chat-action-list button svg { color: var(--muted); }
.chat-action-list button.danger { color: var(--bad); }
.chat-action-list button.danger svg { color: var(--bad); }
.chat-action-count { margin-left: auto; padding: 0 6px; height: 18px; display: inline-flex; align-items: center; border-radius: 5px; background: var(--surface-3); color: var(--faint); font-size: 10px; }
.chat-plan-sheet { display: flex; flex-direction: column; gap: 18px; }
.m-team-plan-head { display: flex; align-items: center; gap: 7px; color: var(--muted); font-size: 11px; }
.m-team-plan-head b { color: var(--ink-2); font-size: 12px; }
.m-team-plan-head span { margin-left: auto; color: var(--faint); font-size: 10px; }
.m-team-stop { height: 24px; padding: 0 9px; margin-left: 8px; border: 1px solid color-mix(in srgb, var(--bad) 28%, var(--line)); border-radius: 7px; background: var(--bad-soft); color: var(--bad); font: inherit; font-size: 10px; }
.m-team-stop:disabled { opacity: .5; }
.m-team-plan-list { display: flex; flex-direction: column; gap: 7px; margin-top: 10px; }
.m-team-plan-step { display: flex; align-items: center; gap: 8px; padding: 8px 9px; border: 1px solid var(--line); border-radius: 10px; background: color-mix(in srgb, var(--surface-2) 55%, transparent); }
.m-team-plan-step.brand { border-color: var(--brand-line); background: var(--brand-soft); }
.m-team-plan-step.good { border-color: color-mix(in srgb, var(--good) 28%, var(--line)); }
.m-team-plan-step.bad { border-color: color-mix(in srgb, var(--bad) 32%, var(--line)); }
.m-team-step-seq { width: 20px; height: 20px; flex: 0 0 20px; display: grid; place-items: center; border-radius: 6px; background: var(--surface-3); color: var(--faint); font-family: var(--font-mono); font-size: 9.5px; font-weight: 700; }
.m-team-plan-step.brand .m-team-step-seq { background: var(--brand-soft); color: var(--brand); }
.m-team-plan-step.good .m-team-step-seq { background: color-mix(in srgb, var(--good) 14%, transparent); color: var(--good); }
.m-team-plan-step.bad .m-team-step-seq { background: var(--bad-soft); color: var(--bad); }
.m-team-step-copy { flex: 1; min-width: 0; display: flex; flex-direction: column; gap: 1px; }
.m-team-step-copy b { font-size: 12px; color: var(--ink-2); overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.m-team-step-copy span { font-size: 9px; color: var(--faint); text-transform: uppercase; letter-spacing: .04em; }
.chat-artifacts { padding-top: 14px; border-top: 1px solid var(--line); }
.chat-artifacts-head { display: flex; align-items: center; gap: 7px; margin-bottom: 9px; color: var(--muted); font-size: 11px; }
.chat-artifacts-head b { color: var(--ink-2); font-size: 12px; }
.chat-artifacts-head span { margin-left: auto; color: var(--faint); font-size: 10px; }
.chat-artifacts ul { list-style: none; margin: 0; padding: 0; display: flex; flex-direction: column; gap: 6px; }
.chat-artifacts a { display: flex; align-items: center; gap: 9px; padding: 7px; border: 1px solid var(--line); border-radius: 10px; background: var(--surface); color: var(--ink-2); text-decoration: none; }
.chat-artifacts a:active { background: var(--surface-2); }
.chat-artifacts img { width: 42px; height: 30px; object-fit: cover; border-radius: 5px; border: 1px solid var(--line); }
.artifact-icon { width: 30px; height: 30px; flex: 0 0 30px; display: grid; place-items: center; border-radius: 7px; background: var(--surface-2); color: var(--muted); }
.artifact-name { flex: 1; min-width: 0; font-size: 10.5px; }
.chat-artifacts a > svg { color: var(--faint); }
</style>
