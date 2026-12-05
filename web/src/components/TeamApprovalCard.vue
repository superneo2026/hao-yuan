<script setup>
import { computed, onBeforeUnmount, onMounted, ref } from 'vue'
import { useRouter } from 'vue-router'
import { api } from '../api/client'
import { resolveApprovalById, selectSession, state, toast } from '../stores/app'
import { t } from '../i18n'
import Icon from './Icon.vue'

const router = useRouter()
const busy = ref(false)
const approvals = ref([])
let timer = null

const pendingTask = computed(() => {
  const approval = approvals.value[0]
  if (!approval) return null
  for (const team of state.sessionTeams || []) {
    for (const task of team.tasks || []) {
      if (task.session_id === approval.session_id) {
        return { team, task, approval }
      }
    }
  }
  const session = (state.sessions || []).find((item) => item.id === approval.session_id)
  return {
    team: null,
    task: { title: session?.title || approval.session_id, session_id: approval.session_id },
    approval
  }
})

const pendingCount = computed(() => approvals.value.length)

async function load() {
  try {
    const list = await api.approvals('pending')
    approvals.value = Array.isArray(list)
      ? list.filter((item) => item.session_id && item.session_id !== state.currentId)
      : []
  } catch {
    approvals.value = []
  }
}

async function resolve(approved) {
  const target = pendingTask.value
  if (!target || busy.value) return
  busy.value = true
  try {
    await resolveApprovalById(target.approval.id || target.approval.approval_id, approved)
    await load()
    toast(
      approved
        ? t('approval.approvedToast', {}, '已放行该员工继续执行')
        : t('approval.rejectedToast', {}, '已拒绝该员工的操作'),
      approved ? 'good' : 'warn',
      2400
    )
  } catch (error) {
    toast(error.message, 'bad', 6000)
  } finally {
    busy.value = false
  }
}

async function remember(scope) {
  const target = pendingTask.value
  if (!target || busy.value) return
  const sessionId = target.approval.session_id || target.task?.session_id
  if (!sessionId) return
  busy.value = true
  try {
    const tool = String(target.approval.tool || '')
    if (scope === 'all') {
      await api.patchSession(sessionId, { gate_mode: 'allow_all', gate_allow: [] })
    } else {
      let existing = []
      try {
        const detail = await api.session(sessionId)
        const session = detail?.session || detail || {}
        const raw = session.gate_allow
        if (Array.isArray(raw)) existing = raw
        else if (typeof raw === 'string' && raw.trim()) {
          const list = JSON.parse(raw)
          if (Array.isArray(list)) existing = list
        }
      } catch {
        existing = []
      }
      const list = Array.from(new Set([...existing, tool].filter(Boolean)))
      await api.patchSession(sessionId, { gate_mode: 'allow_list', gate_allow: list })
    }
    await resolveApprovalById(target.approval.id || target.approval.approval_id, true)
    await load()
    toast(
      scope === 'all'
        ? t('approval.allAllowedToast', {}, '已对该员工全部放行')
        : t('approval.toolAllowedToast', {}, '已始终放行该员工同类权限'),
      'good',
      2600
    )
  } catch (error) {
    toast(error.message, 'bad', 6000)
  } finally {
    busy.value = false
  }
}

function viewTask() {
  const target = pendingTask.value
  if (!target?.task?.session_id) return
  selectSession(target.task.session_id)
  router.push(`/s/${encodeURIComponent(target.task.session_id)}`)
}

onMounted(() => {
  load()
  timer = window.setInterval(load, 2500)
})
onBeforeUnmount(() => {
  if (timer) clearInterval(timer)
})
</script>

<template>
  <section v-if="pendingTask" class="team-approval">
    <header class="team-approval-head">
      <span class="team-approval-icon"><Icon name="shield" :size="16" /></span>
      <div class="team-approval-copy">
        <div class="team-approval-title">
          <b>{{ t('approval.teamTitle', {}, '后台任务需要权限确认') }}</b>
          <span v-if="pendingCount > 1" class="badge warn">{{ pendingCount }}</span>
        </div>
        <span>{{ pendingTask.task.title }} · {{ pendingTask.approval.tool }}</span>
      </div>
      <button type="button" class="btn sm" @click="viewTask">
        <Icon name="external" :size="12" />
        {{ t('approval.viewWorker', {}, '查看员工') }}
      </button>
    </header>
    <pre v-if="pendingTask.approval.preview" class="team-approval-preview">{{ pendingTask.approval.preview }}</pre>
    <footer class="team-approval-actions">
      <span class="team-approval-hint">{{ t('approval.teamHint', {}, '批准后该员工会继续执行；拒绝则会跳过这一步。') }}</span>
      <button type="button" class="btn sm" :disabled="busy" @click="remember('tool')">
        {{ t('approval.alwaysAllowTool', {}, '始终放行同类权限') }}
      </button>
      <button type="button" class="btn sm" :disabled="busy" @click="remember('all')">
        {{ t('approval.allowAll', {}, '全部放行') }}
      </button>
      <button type="button" class="btn sm" :disabled="busy" @click="resolve(false)">
        {{ t('approval.reject', {}, '拒绝') }}
      </button>
      <button type="button" class="btn primary sm" :disabled="busy" @click="resolve(true)">
        <span v-if="busy" class="spinner" style="width: 11px; height: 11px" />
        {{ t('approval.approve', {}, '批准') }}
      </button>
    </footer>
  </section>
</template>

<style scoped>
.team-approval {
  flex: 0 0 auto;
  margin: 0 0 10px;
  border: 1px solid color-mix(in srgb, var(--warn) 42%, var(--line));
  border-radius: 14px;
  background: color-mix(in srgb, var(--warn-soft) 62%, var(--surface));
  box-shadow: var(--shadow-card);
  overflow: hidden;
}
.team-approval-head {
  display: flex;
  align-items: flex-start;
  gap: 10px;
  padding: 11px 13px;
}
.team-approval-icon {
  width: 32px;
  height: 32px;
  flex: 0 0 32px;
  display: grid;
  place-items: center;
  border-radius: 9px;
  background: var(--warn-soft);
  color: var(--warn);
}
.team-approval-copy {
  flex: 1;
  min-width: 0;
  display: flex;
  flex-direction: column;
  gap: 2px;
}
.team-approval-title {
  display: flex;
  align-items: center;
  gap: 7px;
}
.team-approval-title b {
  font-size: 12.5px;
}
.team-approval-copy > span {
  color: var(--muted);
  font-size: 11px;
}
.team-approval-preview {
  margin: 0 13px 10px;
  padding: 9px 10px;
  max-height: 150px;
  overflow: auto;
  border: 1px solid color-mix(in srgb, var(--warn) 24%, var(--line));
  border-radius: 9px;
  background: color-mix(in srgb, var(--surface) 70%, transparent);
  color: var(--ink-2);
  font-family: var(--font-mono);
  font-size: 10.5px;
  line-height: 1.55;
  white-space: pre-wrap;
  word-break: break-word;
}
.team-approval-actions {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 8px;
  padding: 9px 13px;
  border-top: 1px solid color-mix(in srgb, var(--warn) 24%, var(--line));
  background: color-mix(in srgb, var(--surface) 55%, transparent);
}
.team-approval-hint {
  flex: 1;
  min-width: 0;
  color: var(--muted);
  font-size: 10.5px;
}
@media (max-width: 640px) {
  .team-approval-actions {
    flex-wrap: wrap;
  }
  .team-approval-hint {
    flex: 1 1 100%;
  }
}
</style>
