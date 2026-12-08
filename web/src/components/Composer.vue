<script setup>
import { computed, nextTick, onMounted, ref, watch } from 'vue'
import { appendToOrchestration, createOrchestration, createSession, currentSession, isActive, patchSession, planMultiAgent, resumeSession, sendMessage, state, stopSession, toast, tokenCount, usableModels, userPrompts } from '../stores/app'
import { api } from '../api/client'
import { skillTitle, t } from '../i18n'
import DirPicker from './DirPicker.vue'
import Icon from './Icon.vue'

const text = ref('')
const textarea = ref(null)
const showDir = ref(false)
const teamId = ref('')
const planning = ref(false)
const executorKind = ref('auto')
const executorName = ref('')
const execRoles = ref([])
const execTeams = ref([])
const execOpen = ref(false)
const execBtn = ref(null)
const execPos = ref({ left: 8, bottom: 120 })
const multiMode = computed(() => executorKind.value === 'team')
const activeTeam = computed(
  () => state.sessionTeams.find((team) => ['planning', 'running', 'merging'].includes(team.status)) || null
)
const appendToTeam = ref(true)
const appendTarget = ref('')
const kbOn = ref(false)
const kbBases = ref([])
let historyIndex = -1
let historyDraft = ''

async function loadKb() {
  try {
    const cfg = await api.knowledgeConfig()
    kbOn.value = !!cfg.enabled
    kbBases.value = cfg.base_ids || []
  } catch {
    /* knowledge is optional */
  }
}
async function toggleKb() {
  try {
    const cfg = await api.setKnowledgeConfig({ enabled: !kbOn.value, base_ids: kbBases.value })
    kbOn.value = !!cfg.enabled
    toast(kbOn.value ? t('chat.kbOn', {}, '已开启知识库检索') : t('chat.kbOff', {}, '已关闭知识库检索'), 'good', 2600)
  } catch (error) {
    toast(error.message, 'bad', 5000)
  }
}
onMounted(() => {
  loadKb()
  loadExecOptions()
})

function agentModeKey(id = state.currentId) {
  return `hy.agentMode.${id || 'new'}`
}

function loadAgentMode() {
  try {
    const stored = localStorage.getItem(agentModeKey())
    if (stored === 'multi') teamId.value = 'multi'
    else if (stored === 'single') teamId.value = ''
    else teamId.value = state.sessionTeams.length ? 'multi' : ''
  } catch {
    teamId.value = state.sessionTeams.length ? 'multi' : ''
  }
}

function saveAgentMode(id = state.currentId) {
  try {
    localStorage.setItem(agentModeKey(id), teamId.value === 'multi' ? 'multi' : 'single')
  } catch {
    /* storage is best-effort */
  }
}

watch(
  () => state.sessionTeams.length,
  (count) => {
    try {
      const stored = localStorage.getItem(agentModeKey())
      if (stored === 'multi' || stored === 'single') return
      teamId.value = count ? 'multi' : ''
      if (count) saveAgentMode()
    } catch {
      /* storage is best-effort */
    }
  },
  { immediate: true }
)

function applyExecutorValue(value) {
  if (!value || value === 'auto') {
    executorKind.value = 'auto'
    executorName.value = ''
  } else {
    const index = value.indexOf(':')
    executorKind.value = (value.slice(0, index) || 'auto')
    executorName.value = value.slice(index + 1)
  }
  teamId.value = executorKind.value === 'team' ? 'multi' : ''
}
const executorLabel = computed(() => {
  if (executorKind.value === 'auto') return t('chat.execAuto', {}, '智能选择')
  const isTeam = executorKind.value === 'team'
  const pool = isTeam ? execTeams.value : execRoles.value
  const found = pool.find((item) => item.name === executorName.value)
  const name = found ? found.display_name || found.name : executorName.value
  return `${t(isTeam ? 'chat.execTeam' : 'chat.execRole', {}, isTeam ? '团队' : '角色')}：${name}`
})
function toggleExecutor() {
  execOpen.value = !execOpen.value
  if (execOpen.value) {
    const el = execBtn.value
    const rect = el && el.getBoundingClientRect ? el.getBoundingClientRect() : null
    if (rect) {
      const width = window.innerWidth || 360
      const height = window.innerHeight || 600
      execPos.value = {
        left: Math.max(8, Math.min(rect.left, width - 312)),
        bottom: Math.max(8, height - rect.top + 8)
      }
    }
  }
}
function pickExecutor(value) {
  applyExecutorValue(value)
  execOpen.value = false
}
async function recommendTeam() {
  const goal = text.value.trim()
  if (!goal) {
    toast(t('chat.needTask', {}, '请先输入任务，再让 AI 选团队'), 'warn')
    return
  }
  try {
    const res = await api.recommendTeam({
      goal,
      provider: currentSession.value?.provider || '',
      model: currentSession.value?.model || ''
    })
    if (!res || !res.team) {
      toast(t('chat.execRecommendNone', {}, 'AI 未能选出团队'), 'warn')
      return
    }
    await api.setDefaultExecutor('team:' + res.team)
    await loadExecOptions()
    execOpen.value = false
    const name = res.display_name || res.team
    toast(t('chat.execRecommendDone', { name }, '已选择团队：{name}') + (res.reason ? ` · ${res.reason}` : ''), 'good', 5200)
  } catch (error) {
    toast(error.message, 'bad', 6000)
  }
}
async function loadExecOptions() {
  try {
    const res = await api.roles()
    const defRole = res.default || ''
    const rolePool = [...(res.builtin || []), ...(res.installed?.roles || [])]
    const role = rolePool.find((item) => item.name === defRole)
    execRoles.value = defRole ? [{ name: defRole, display_name: role ? role.display_name || defRole : defRole }] : []
    const defTeam = res.default_team || ''
    const teamPool = [...(res.builtin_teams || []), ...(res.installed?.teams || [])]
    const team = teamPool.find((item) => item.name === defTeam)
    execTeams.value = team ? [team] : []
    applyExecutorValue(team ? `team:${team.name}` : 'auto')
  } catch {
    /* roles are optional */
  }
}
async function applyExecutor() {
  if (executorKind.value === 'role' && executorName.value) {
    if (!state.currentId) await createSession({ kind: 'auto' })
    await api.setSessionAgent(state.currentId, executorName.value)
  } else if (executorKind.value === 'auto' && state.currentId) {
    await api.setSessionAgent(state.currentId, '')
  }
}

watch(
  () => activeTeam.value?.id,
  (id) => {
    if (id) appendToTeam.value = true
    appendTarget.value = ''
  }
)

const draftKey = computed(() => `hy.draft.${state.currentId || 'new'}`)
const autoModelName = computed(() => String(state.health?.default_model || ''))
const autoModelLabel = computed(() => {
  const base = t('chat.autoModel', {}, '智能自动')
  return autoModelName.value ? `${base} · ${autoModelName.value}` : base
})
const autoPriorityText = computed(() => `${t('chat.autoPriorityLabel', {}, '优先模型')}：${autoModelName.value}`)
const sessionMeta = computed(() => {
  try {
    return JSON.parse(currentSession.value?.meta || '{}') || {}
  } catch {
    return {}
  }
})
const autoSelected = computed(
  () => sessionMeta.value?.requested_model === 'auto' || sessionMeta.value?.requested_provider === 'auto'
)
const models = computed(() => {
  const out = []
  for (const provider of usableModels.value) {
    for (const model of provider.models || []) out.push({ provider: provider.provider, model, label: `${provider.provider} / ${model}` })
  }
  // 当前会话的模型若已被停用/移除，仍保留一项，避免选择框变成空白。
  const session = currentSession.value || {}
  if (session.provider && session.model && !out.some((option) => option.provider === session.provider && option.model === session.model)) {
    out.unshift({ provider: session.provider, model: session.model, label: `${session.provider} / ${session.model}` })
  }
  out.unshift({ provider: 'auto', model: 'auto', label: autoModelLabel.value })
  return out
})
const modelValue = computed(() => {
  if (autoSelected.value) return 'auto|auto'
  const session = currentSession.value || {}
  const exists = models.value.some((option) => option.provider === session.provider && option.model === session.model)
  return exists ? `${session.provider}|${session.model}` : ''
})
const status = computed(() => currentSession.value?.status || 'idle')

watch(
  () => state.currentId,
  () => {
    loadAgentMode()
    text.value = localStorage.getItem(draftKey.value) || ''
    historyIndex = -1
    historyDraft = ''
    resize()
  },
  { immediate: true }
)

watch(text, (value) => {
  localStorage.setItem(draftKey.value, value)
})

function resize() {
  nextTick(() => {
    const el = textarea.value
    if (!el) return
    el.style.height = 'auto'
    el.style.height = `${Math.min(el.scrollHeight, 220)}px`
  })
}

function onInput() {
  resize()
}

function moveCaretToEnd() {
  nextTick(() => {
    const el = textarea.value
    if (!el) return
    const end = el.value.length
    el.setSelectionRange(end, end)
  })
}

function applyHistory(direction) {
  const prompts = userPrompts.value
  if (!prompts.length) return
  if (historyIndex === -1) {
    if (direction > 0) return
    historyDraft = text.value
    historyIndex = prompts.length - 1
  } else {
    const next = historyIndex + direction
    if (next >= prompts.length) {
      historyIndex = -1
      text.value = historyDraft
      historyDraft = ''
      resize()
      moveCaretToEnd()
      return
    }
    if (next < 0) return
    historyIndex = next
  }
  text.value = prompts[historyIndex]
  resize()
  moveCaretToEnd()
}

function clearInput() {
  text.value = ''
  localStorage.removeItem(draftKey.value)
  historyIndex = -1
  historyDraft = ''
  resize()
}

function gateAllowList() {
  const raw = currentSession.value?.gate_allow
  if (Array.isArray(raw)) return raw
  if (typeof raw === 'string' && raw.trim()) {
    try {
      const list = JSON.parse(raw)
      return Array.isArray(list) ? list : []
    } catch {
      return []
    }
  }
  return []
}

function singleAgentReason(plan) {
  if (!plan || plan.source === 'fallback' || plan.reason === 'planner_unavailable') {
    return t('chat.teamPlannerFallback', {}, '模型规划暂不可用，已按单 Agent 执行')
  }
  return plan.reason || t('chat.teamOneAgent', {}, '该任务单 Agent 即可完成')
}

function rosterTasks(content, lead, members) {
  const roles = members.length ? members : lead ? [lead] : []
  const tasks = roles.map((role, index) => ({
    id: 't' + (index + 1),
    role,
    title: role,
    instruction: `作为团队成员「${role}」，完成整体目标中与你职责相关的部分，交付可核验的成果。\n目标：\n${content}`,
    depends_on: []
  }))
  if (lead) {
    tasks.push({
      id: 't' + (roles.length + 1),
      role: lead,
      title: '整合与交付',
      instruction: `作为团长「${lead}」，整合各成员产出、补齐缺口并核对最终结果是否符合目标。\n目标：\n${content}`,
      depends_on: roles.map((_, i) => 't' + (i + 1))
    })
  }
  return tasks
}

async function send() {
  const content = text.value.trim()
  if (!content || state.busy.sending || planning.value) return
  if (activeTeam.value) {
    if (appendToTeam.value) {
      state.busy.sending = true
      try {
        const targetIds = appendTarget.value ? [appendTarget.value] : []
        const result = await appendToOrchestration(activeTeam.value.id, content, targetIds)
        const count = Array.isArray(result?.applied) ? result.applied.length : 0
        clearInput()
        toast(t('chat.teamAppended', { n: count }, '已追加到多 Agent 执行中（{n} 个员工）'), 'good', 3200)
      } catch (error) {
        toast(error.message, 'bad', 7000)
      } finally {
        state.busy.sending = false
      }
    } else {
      clearInput()
      await sendMessage(content)
    }
    return
  }
  if (multiMode.value) {
    planning.value = true
    try {
      const team = execTeams.value.find((item) => item.name === executorName.value) || null
      const roster = team?.team || null
      const lead = roster?.leadRoleId || ''
      const members = Array.isArray(roster?.memberRoleIds) ? roster.memberRoleIds.filter(Boolean) : []
      const plan = members.length
        ? await planMultiAgent(content, {
            provider: currentSession.value?.provider || '',
            model: currentSession.value?.model || '',
            members,
            lead
          })
        : null
      let tasks = Array.isArray(plan?.tasks) ? plan.tasks : []
      const plannerOk = plan?.mode === 'multi' && tasks.length >= 2
      if (!plannerOk && !members.length) {
        toast(t('chat.teamModelSingle', { reason: singleAgentReason(plan) }, '模型判断：{reason}'), 'info', 4600)
        clearInput()
        planning.value = false
        await sendMessage(content)
        if (state.currentId) {
          teamId.value = 'multi'
          saveAgentMode(state.currentId)
        }
        return
      }
      if (!plannerOk && members.length) {
        tasks = rosterTasks(content, lead, members)
      }
      const workspace = currentSession.value?.workspace || state.settings.default_workspace || ''
      if (!workspace) {
        toast(t('chat.teamNeedsWorkspace', {}, '请先选择工作区，再启动团队'), 'warn')
        return
      }
      let originId = state.currentId
      if (!originId) {
        const created = await createSession({ kind: 'auto', workspace })
        originId = created.id
      }
      await createOrchestration({
        goal: content,
        workspace,
        provider: currentSession.value?.provider || '',
        model: currentSession.value?.model || '',
        origin_session_id: originId,
        gate_mode: currentSession.value?.gate_mode || '',
        gate_allow: gateAllowList(),
        tasks
      })
      teamId.value = 'multi'
      saveAgentMode(originId || state.currentId)
      clearInput()
      toast(t('chat.teamStarted', { n: tasks.length }, '团队已按名册分工并开始执行（{n} 位成员）'), 'good', 3800)
    } catch (error) {
      toast(error.message, 'bad', 7000)
    } finally {
      planning.value = false
    }
    return
  }
  clearInput()
  await applyExecutor()
  await sendMessage(content)
}

function onKeydown(event) {
  if (event.isComposing || event.keyCode === 229) return
  if (event.key === 'ArrowUp' || event.key === 'ArrowDown') {
    const el = event.target
    const start = el.selectionStart ?? 0
    const end = el.selectionEnd ?? start
    const atStart = start === 0 && end === 0
    const atEnd = start === el.value.length && end === el.value.length
    // While browsing a single-line history entry, Up/Down keep navigating even
    // when the caret sits at its end; multi-line text keeps native caret moves.
    const singleLine = !el.value.includes('\n')
    if (event.key === 'ArrowUp' && (atStart || (historyIndex >= 0 && singleLine)) && userPrompts.value.length) {
      event.preventDefault()
      applyHistory(-1)
    } else if (event.key === 'ArrowDown' && (atEnd || (historyIndex >= 0 && singleLine)) && historyIndex >= 0) {
      event.preventDefault()
      applyHistory(1)
    }
    return
  }
  if (event.key !== 'Enter') return
  if (event.shiftKey) return
  event.preventDefault()
  send()
}

function onModelChange(event) {
  const [provider, model] = String(event.target.value || '').split('|')
  if (!provider || !model) return
  if (provider === 'auto' || model === 'auto') {
    patchSession({ provider: 'auto', model: 'auto' }).catch(() => {})
    return
  }
  patchSession({ provider, model }).catch(() => {})
}

function onThinkingChange(event) {
  patchSession({ thinking: event.target.value }).catch(() => {})
}

function onGateChange(event) {
  const mode = event.target.value
  patchSession({ gate_mode: mode, gate_allow: mode === 'allow_list' ? gateAllowList() : [] }).catch(() => {})
}

async function chooseDir(path) {
  await patchSession({ workspace: path })
}

function fill(value) {
  text.value = value
  historyIndex = -1
  historyDraft = ''
  resize()
  textarea.value?.focus()
}

defineExpose({ fill })
</script>

<template>
  <div class="composer-wrap">
    <div class="composer">
      <div v-if="planning" class="composer-status">
        <span class="row small muted">
          <span class="spinner" style="width: 12px; height: 12px" />
          {{ t('chat.planningAgents', {}, '模型正在判断执行方式…') }}
        </span>
      </div>
      <div v-else-if="isActive || status === 'error'" class="composer-status">
        <span v-if="isActive" class="row small muted">
          <span class="spinner" style="width: 12px; height: 12px" />
          {{ status === 'waiting_input' ? t('chat.waitingApproval') : status === 'queued' ? t('chat.queued') : t('chat.agentWorking') }}
          <span v-if="state.live.route" class="badge brand">
            {{ state.live.route.model || currentSession?.model }}
          </span>
          <span v-if="state.live.route?.lite" class="badge">{{ t('session.lite') }}</span>
          <span class="spacer" />
          <button class="btn sm danger" @click="stopSession"><Icon name="square" :size="12" /> {{ t('common.stop') }}</button>
        </span>
        <span v-else class="row small muted">
          <span class="status-dot error" /> {{ t('chat.lastFailed') }}
          <span class="spacer" />
          <button class="btn sm" @click="resumeSession"><Icon name="refresh" :size="12" /> {{ t('common.resume') }}</button>
        </span>
      </div>

      <div v-if="activeTeam && text.trim()" class="team-append-hint" :class="{ single: !appendToTeam }">
        <span class="team-append-dot" />
        <span class="team-append-text">
          {{ appendToTeam ? t('chat.appendHint', {}, '将追加到正在执行的多 Agent') : t('chat.appendSingleHint', {}, '将作为单 Agent 对话发送') }}
        </span>
        <select v-if="appendToTeam" v-model="appendTarget" class="team-append-target">
          <option value="">{{ t('chat.appendAll', {}, '全员') }}</option>
          <option v-for="task in activeTeam.tasks" :key="task.id" :value="task.id">{{ task.title }}</option>
        </select>
        <button type="button" @click="appendToTeam = !appendToTeam">
          {{ appendToTeam ? t('chat.appendAsSingle', {}, '改为单 Agent') : t('chat.appendAsTeam', {}, '改为追加') }}
        </button>
      </div>

      <div class="composer-box">
        <textarea
          ref="textarea"
          v-model="text"
          class="composer-input"
          rows="1"
          :placeholder="isActive ? t('chat.midrunPlaceholder') : t('chat.placeholder')"
          @input="onInput"
          @keydown="onKeydown"
        />
        <div class="composer-toolbar">
          <div class="row" style="gap: 6px; min-width: 0">
            <span class="exec-wrap">
              <button ref="execBtn" type="button" class="tool-pill exec-chip" :title="t('chat.execHint', {}, '选择执行者：自动 / 角色 / 团队')" @click="toggleExecutor">
                <Icon :name="executorKind === 'team' ? 'network' : executorKind === 'role' ? 'user' : 'sparkles'" :size="13" />
                <span class="truncate" style="max-width: 170px">{{ executorLabel }}</span>
                <Icon name="chevron-down" :size="11" />
              </button>
              <template v-if="execOpen">
                <div class="exec-backdrop" @click="execOpen = false"></div>
                <div class="exec-menu" :style="{ left: execPos.left + 'px', bottom: execPos.bottom + 'px' }" @click.stop>
                  <button class="exec-opt" :class="{ active: executorKind === 'auto' }" @click="pickExecutor('auto')">
                    <Icon name="sparkles" :size="13" />
                    <span>{{ t('chat.execAuto', {}, '智能选择') }}</span>
                    <span class="exec-opt-sub">{{ t('chat.execAutoSub', {}, '按任务自动匹配') }}</span>
                  </button>
                  <button v-if="execRoles.length" class="exec-opt" :class="{ active: executorKind === 'role' && executorName === execRoles[0].name }" @click="pickExecutor('role:' + execRoles[0].name)">
                    <Icon name="user" :size="13" />
                    <span>{{ t('chat.execRole', {}, '角色') }}：{{ execRoles[0].display_name || execRoles[0].name }}</span>
                  </button>
                  <button v-if="execTeams.length" class="exec-opt" :class="{ active: executorKind === 'team' && executorName === execTeams[0].name }" @click="pickExecutor('team:' + execTeams[0].name)">
                    <Icon name="network" :size="13" />
                    <span>{{ t('chat.execTeam', {}, '团队') }}：{{ execTeams[0].display_name || execTeams[0].name }}</span>
                  </button>
                  <div class="exec-div"></div>
                  <button class="exec-opt exec-ai" @click="recommendTeam">
                    <Icon name="sparkles" :size="13" />
                    <span>{{ t('chat.execRecommend', {}, '帮我选团队') }}</span>
                    <span class="exec-opt-sub">{{ t('chat.execRecommendSub', {}, 'AI 按任务推荐') }}</span>
                  </button>
                </div>
              </template>
            </span>
            <button type="button" class="kb-switch" :class="{ on: kbOn }" role="switch" :aria-checked="kbOn" :aria-label="t('chat.kbLabel', {}, '知识库')" :title="kbOn ? t('chat.kbOnHint', {}, '知识库检索已开启，AI 会检索资料作答；点击关闭') : t('chat.kbOffHint', {}, '知识库检索已关闭，点击开启')" @click="toggleKb">
              <Icon name="database" :size="13" class="kb-ico" />
              <span class="kb-label">{{ t('chat.kbLabel', {}, '知识库') }}</span>
              <span class="kb-track"><span class="kb-knob"></span></span>
            </button>
            <button class="tool-pill" :title="currentSession?.workspace || t('chat.noWorkspace')" @click="showDir = true">
              <Icon name="folder" :size="13" />
              <span class="truncate" style="max-width: 190px">
                {{ currentSession?.workspace ? currentSession.workspace.split(/[\\/]/).pop() : t('chat.noWorkspace') }}
              </span>
              <Icon name="chevron-down" :size="11" />
            </button>
            <select class="mini-select" :value="modelValue" :title="t('session.model')" @change="onModelChange">
              <option v-for="option in models" :key="`${option.provider}|${option.model}`" :value="`${option.provider}|${option.model}`">
                {{ option.label }}
              </option>
            </select>
            <select class="mini-select" :value="currentSession?.thinking || ''" :title="t('session.effort')" @change="onThinkingChange">
              <option value="">{{ t('chat.autoEffort') }}</option>
              <option value="off">{{ t('chat.noThinking') }}</option>
              <option value="low">{{ t('chat.low') }}</option>
              <option value="high">{{ t('chat.high') }}</option>
            </select>
            <select class="mini-select" :value="currentSession?.gate_mode || ''" :title="t('settings.gate')" @change="onGateChange">
              <option value="">{{ t('chat.globalGate') }}</option>
              <option value="ask">{{ t('chat.ask') }}</option>
              <option value="allow_list">{{ t('chat.allowList', {}, '始终放行同类权限') }}</option>
              <option value="allow_all">{{ t('chat.allowAll') }}</option>
            </select>
          </div>
          <div class="row" style="gap: 8px">
            <span class="tiny faint token-count" :title="t('session.context')">{{ t('chat.ctx', { n: (tokenCount / 1000).toFixed(1) }) }}</span>
            <span class="kbd-hint" :title="t('chat.sendHint')">↵</span>
            <button class="send-btn" :disabled="!text.trim() || state.busy.sending || planning" :title="t('common.send')" @click="send">
              <span v-if="state.busy.sending || planning" class="spinner" style="width: 14px; height: 14px" />
              <Icon v-else name="send" :size="16" />
            </button>
          </div>
        </div>
      </div>
      <div class="composer-foot">
        <span>{{ t('chat.disclaimer') }}</span>
        <span v-if="autoSelected && autoModelName" class="badge brand" :title="autoPriorityText">
          {{ autoPriorityText }}
        </span>
        <span v-if="state.live.skills.length" class="row" style="gap: 5px">
          <Icon name="sparkles" :size="11" style="color: var(--brand)" />
          {{ state.live.skills.map((skill) => skillTitle(skill)).join(' · ') }}
        </span>
      </div>
    </div>
  </div>
  <DirPicker v-if="showDir" :initial="currentSession?.workspace || ''" @close="showDir = false" @select="chooseDir" />

</template>

<style scoped>
.composer-wrap { padding: 0 24px 16px; }
.composer { max-width: 900px; margin: 0 auto; }
.composer-status { padding: 0 4px 7px; }
.team-append-hint {
  display: flex;
  align-items: center;
  gap: 7px;
  margin: 0 4px 7px;
  padding: 6px 9px;
  border: 1px solid var(--brand-line);
  border-radius: 9px;
  background: var(--brand-soft);
  color: var(--brand);
  font-size: 11px;
}
.team-append-hint.single {
  border-color: var(--line-strong);
  background: var(--surface-2);
  color: var(--muted);
}
.team-append-dot {
  width: 7px;
  height: 7px;
  flex: 0 0 7px;
  border-radius: 50%;
  background: currentColor;
  animation: teamAppendPulse 1.6s ease-in-out infinite;
}
@keyframes teamAppendPulse {
  0%, 100% { opacity: .45; }
  50% { opacity: 1; }
}
.team-append-text { flex: 1; min-width: 0; font-weight: 600; }
.team-append-target {
  flex: 0 0 auto;
  max-width: 150px;
  height: 22px;
  padding: 0 6px;
  border: 1px solid var(--brand-line);
  border-radius: 6px;
  background: var(--surface);
  color: var(--brand);
  font: inherit;
  font-size: 10px;
  cursor: pointer;
}
.team-append-hint.single .team-append-target { border-color: var(--line-strong); color: var(--muted); }
.team-append-hint button {
  flex: 0 0 auto;
  height: 22px;
  padding: 0 8px;
  border: 1px solid currentColor;
  border-radius: 6px;
  background: transparent;
  color: inherit;
  font: inherit;
  font-size: 10px;
  cursor: pointer;
}
.team-append-hint button:hover { background: color-mix(in srgb, currentColor 10%, transparent); }
.composer-box {
  position: relative;
  border: 1px solid color-mix(in srgb, var(--brand) 26%, var(--line-strong));
  background:
    radial-gradient(320px 140px at 94% -18%, color-mix(in srgb, var(--brand) 12%, transparent), transparent 72%),
    radial-gradient(260px 140px at 4% 118%, var(--accent-soft), transparent 74%),
    linear-gradient(180deg, color-mix(in srgb, var(--surface) 92%, var(--brand) 8%), var(--surface) 60%);
  border-radius: 20px;
  box-shadow: 0 16px 38px color-mix(in srgb, var(--brand) 9%, transparent), var(--shadow-card);
  overflow: hidden;
  transition: border-color .16s var(--ease), box-shadow .16s var(--ease);
}
.composer-box::before {
  content: "";
  position: absolute;
  inset: 0 0 auto 0;
  height: 1px;
  background: linear-gradient(90deg, transparent, color-mix(in srgb, var(--brand) 32%, transparent), color-mix(in srgb, var(--brand-2) 26%, transparent), transparent);
  opacity: .7;
  pointer-events: none;
}
.composer-box:focus-within {
  border-color: color-mix(in srgb, var(--brand) 58%, var(--line-strong));
  box-shadow: 0 0 0 4px var(--brand-soft), 0 22px 48px color-mix(in srgb, var(--brand) 16%, transparent), var(--shadow-card);
}
.composer-input { width: 100%; border: none; background: transparent; outline: none; resize: none; padding: 14px 15px 8px; min-height: 44px; max-height: 220px; color: var(--ink); font-size: 14px; line-height: 1.55; }
.composer-input::placeholder { color: var(--faint); }
.composer-toolbar { display: flex; align-items: center; justify-content: space-between; gap: 10px; padding: 7px 9px 9px; }
.tool-pill, .mini-select { display: inline-flex; align-items: center; gap: 5px; height: 27px; padding: 0 9px; border-radius: 8px; border: 1px solid var(--line); background: var(--surface-2); color: var(--muted); font-size: 11.5px; }
.tool-pill:hover, .mini-select:hover { color: var(--ink); border-color: var(--line-strong); }
.tool-pill.team-selected { color: var(--brand); border-color: var(--brand-line); background: var(--brand-soft); }
.exec-wrap { position: relative; display: inline-flex; }
.exec-backdrop { position: fixed; inset: 0; z-index: 55; }
.exec-menu { position: fixed; z-index: 60; width: 250px; max-width: 92vw; background: var(--surface); border: 1px solid var(--line); border-radius: 12px; box-shadow: var(--shadow-soft, 0 8px 28px rgba(0,0,0,.3)); padding: 6px; }
.exec-opt { display: flex; align-items: center; gap: 8px; width: 100%; text-align: left; padding: 9px 11px; border: none; border-radius: 9px; background: transparent; color: var(--ink-2); font-size: 13px; cursor: pointer; transition: .15s; white-space: nowrap; overflow: hidden; }
.exec-opt + .exec-opt { margin-top: 2px; }
.exec-opt:hover { background: var(--surface-2); color: var(--ink); }
.exec-opt.active { background: var(--brand-soft); color: var(--brand); font-weight: 600; }
.exec-opt-sub { margin-left: auto; color: var(--muted); font-size: 11px; font-weight: 400; }
.exec-div { height: 1px; background: var(--line); margin: 4px 2px; }
.exec-ai { color: var(--brand); }
.exec-ai:hover { background: var(--brand-soft); color: var(--brand); }
.kb-switch { display: inline-flex; align-items: center; gap: 6px; height: 27px; padding: 0 9px; border-radius: 999px; border: 1px solid var(--line); background: var(--surface-2); color: var(--muted); cursor: pointer; transition: .18s var(--ease); }
.kb-switch:hover { border-color: var(--line-strong); color: var(--ink); }
.kb-switch .kb-ico { color: var(--muted); transition: color .18s var(--ease); }
.kb-switch .kb-label { font-weight: 550; white-space: nowrap; max-width: 120px; overflow: hidden; text-overflow: ellipsis; }
.kb-switch .kb-track { position: relative; width: 30px; height: 16px; border-radius: 999px; background: var(--surface-3); transition: background .2s var(--ease); flex: 0 0 auto; }
.kb-switch .kb-knob { position: absolute; top: 2px; left: 2px; width: 12px; height: 12px; border-radius: 50%; background: #fff; box-shadow: 0 1px 2px rgba(0,0,0,.35); transition: transform .2s var(--ease); }
.kb-switch.on { color: var(--ink); border-color: var(--brand-line); background: var(--brand-soft); }
.kb-switch.on .kb-ico { color: var(--brand); }
.kb-switch.on .kb-track { background: var(--brand-gradient-vivid, var(--brand)); }
.kb-switch.on .kb-knob { transform: translateX(14px); }
.mini-select { appearance: none; padding-right: 9px; max-width: 130px; }
.send-btn { width: 34px; height: 34px; border-radius: 11px; border: none; background: var(--brand-gradient-vivid); color: #fff; display: grid; place-items: center; box-shadow: 0 8px 20px color-mix(in srgb, var(--brand) 32%, transparent), inset 0 1px 0 rgba(255, 255, 255, .25); transition: filter .16s var(--ease), transform .16s var(--ease); }
.send-btn:hover:not(:disabled) { filter: brightness(1.08); transform: translateY(-1px); }
.send-btn:active:not(:disabled) { transform: translateY(0); }
.send-btn:disabled { opacity: .4; box-shadow: none; cursor: not-allowed; }
.kbd-hint { font-family: var(--font-mono); font-size: 10px; color: var(--faint); border: 1px solid var(--line); border-radius: 4px; padding: 1px 4px; }
.composer-foot { display: flex; justify-content: space-between; gap: 10px; padding: 7px 4px 0; color: var(--faint); font-size: 10.5px; }
.token-count { font-family: var(--font-mono); }
@media (max-width: 720px) {
  .composer-wrap { padding: 0 12px 12px; }
  .composer-foot { display: none; }
  .mini-select { display: none; }
}
</style>
