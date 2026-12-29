<script setup>
import { computed, nextTick, onMounted, ref, watch } from 'vue'
import { appendToOrchestration, createOrchestration, createSession, currentSession, isActive, patchSession, planMultiAgent, resumeSession, sendMessage, state, stopSession, toast, tokenCount, usableModels, userPrompts } from '../stores/app'
import { api, chatImageUrl } from '../api/client'
import { skillTitle, t } from '../i18n'
import { useMentions } from '../composables/useMentions'
import DirPicker from './DirPicker.vue'
import { workspaceRecreatedToast } from '../utils/workspace'
import Icon from './Icon.vue'
import MentionPicker from './MentionPicker.vue'
import OutputPicker from './OutputPicker.vue'

const text = ref('')
const textarea = ref(null)
const images = ref([])
const uploading = ref(0)
const fileInput = ref(null)
const MAX_IMAGES = 4
const MAX_IMAGE_BYTES = 8 * 1024 * 1024
const showDir = ref(false)
const teamId = ref('')
const planning = ref(false)
const executorKind = ref('role')
const executorName = ref('')
const defaultRole = ref('')
const execRoles = ref([])
const execTeams = ref([])
const execOpen = ref(false)
const execTeamOpen = ref(false)
const execBtn = ref(null)
const execPos = ref({ left: 8, bottom: 120 })
const miniOpen = ref('')
const miniPos = ref({ left: 8, bottom: 120 })
const multiMode = computed(() => executorKind.value === 'team' || executorKind.value === 'smart')
const activeTeam = computed(
  () => state.sessionTeams.find((team) => ['planning', 'running', 'merging'].includes(team.status)) || null
)
const appendToTeam = ref(true)
const appendTarget = ref('')
const kbOn = ref(false)
const kbBases = ref([])
const {
  roleMentions,
  teamMentions,
  docMentions,
  htmlMentions,
  skillMentions,
  connectorMentions,
  pickerOpen,
  loading: mentionLoading,
  options: mentionOptions,
  selectedKeys: mentionSelectedKeys,
  mentionCount,
  open: openMention,
  close: closeMention,
  toggle: toggleMention,
  removeKind,
  clear: clearMentions,
  payload: mentionPayload
} = useMentions()
const pickerBottom = ref(128)
const outputPickerOpen = ref(false)
const outputBottom = ref(128)
const outputTarget = ref(null)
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
  const index = value ? value.indexOf(':') : -1
  const kind = index >= 0 ? value.slice(0, index) : value || ''
  const name = index >= 0 ? value.slice(index + 1) : ''
  executorKind.value = kind === 'team' || kind === 'smart' ? kind : 'role'
  executorName.value = name
  teamId.value = executorKind.value === 'role' ? '' : 'multi'
}
const executorLabel = computed(() => {
  if (executorKind.value === 'smart') return `${t('chat.execTeam', {}, '专家团')}：${t('chat.execSmart', {}, '智能调度')}`
  const isTeam = executorKind.value === 'team'
  const pool = isTeam ? execTeams.value : execRoles.value
  const found = pool.find((item) => item.name === executorName.value)
  const name = found ? found.display_name || found.name : executorName.value
  return `${t(isTeam ? 'chat.execTeam' : 'chat.execDefaultRole', {}, isTeam ? '专家团' : '默认角色')}：${name || '—'}`
})
function toggleExecutor() {
  execOpen.value = !execOpen.value
  execTeamOpen.value = false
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
  execTeamOpen.value = false
}
async function loadExecOptions() {
  try {
    const res = await api.roles({ market: false })
    const defRole = res.default || ''
    defaultRole.value = defRole
    const rolePool = [...(res.builtin || []), ...(res.installed?.roles || [])]
    const role = rolePool.find((item) => item.name === defRole)
    execRoles.value = defRole ? [{ name: defRole, display_name: role ? role.display_name || defRole : defRole }] : []
    const teamPool = [...(res.builtin_teams || []), ...(res.installed?.teams || [])]
    const selected = Array.isArray(res.selected_teams) ? res.selected_teams : []
    // 角色中心多选的团队优先；未选择时退回全部团队，保证开箱可用。
    execTeams.value = selected.length ? teamPool.filter((item) => selected.includes(item.name)) : teamPool
    const defTeam = res.default_team || ''
    const team = execTeams.value.find((item) => item.name === defTeam)
    if (team) applyExecutorValue('team:' + team.name)
    else if (execRoles.value.length) applyExecutorValue('role:' + execRoles.value[0].name)
    else applyExecutorValue('role:')
  } catch {
    /* roles are optional */
  }
}
async function bindRole(name) {
  if (!name) return
  if (!state.currentId) await createSession({ kind: 'auto' })
  await api.setSessionAgent(state.currentId, name)
}
async function applyExecutor() {
  if (executorKind.value === 'role' && executorName.value) {
    await bindRole(executorName.value)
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
const selectedModel = computed(
  () => models.value.find((option) => `${option.provider}|${option.model}` === modelValue.value) || models.value[0]
)
const currentModelLabel = computed(() => selectedModel.value?.label || t('session.model'))
const thinkingLabel = computed(() => {
  const value = currentSession.value?.thinking || ''
  const map = {
    '': t('chat.autoEffort'),
    off: t('chat.noThinking'),
    low: t('chat.low'),
    high: t('chat.high')
  }
  return map[value] ?? value ?? t('session.effort')
})
const gateLabel = computed(() => {
  const value = currentSession.value?.gate_mode || ''
  const map = {
    '': t('chat.globalGate'),
    ask: t('chat.ask'),
    allow_list: t('chat.allowList', {}, '始终放行同类权限'),
    allow_all: t('chat.allowAll')
  }
  return map[value] ?? value ?? t('settings.gate')
})
const thinkingOptions = computed(() => [
  { value: '', label: t('chat.autoEffort') },
  { value: 'off', label: t('chat.noThinking') },
  { value: 'low', label: t('chat.low') },
  { value: 'high', label: t('chat.high') }
])
const gateOptions = computed(() => [
  { value: '', label: t('chat.globalGate') },
  { value: 'ask', label: t('chat.ask') },
  { value: 'allow_list', label: t('chat.allowList', {}, '始终放行同类权限') },
  { value: 'allow_all', label: t('chat.allowAll') }
])
function toggleMini(kind, event) {
  if (miniOpen.value === kind) {
    miniOpen.value = ''
    return
  }
  miniOpen.value = kind
  execOpen.value = false
  execTeamOpen.value = false
  const rect = event && event.currentTarget && event.currentTarget.getBoundingClientRect ? event.currentTarget.getBoundingClientRect() : null
  if (rect) {
    const width = window.innerWidth || 360
    const height = window.innerHeight || 600
    miniPos.value = {
      left: Math.max(8, Math.min(rect.left, width - 272)),
      bottom: Math.max(8, height - rect.top + 8)
    }
  }
}
function pickModel(option) {
  miniOpen.value = ''
  if (!option) return
  if (option.provider === 'auto' || option.model === 'auto') {
    patchSession({ provider: 'auto', model: 'auto' }).catch(() => {})
    return
  }
  patchSession({ provider: option.provider, model: option.model }).catch(() => {})
}
function pickThinking(value) {
  miniOpen.value = ''
  patchSession({ thinking: value }).catch(() => {})
}
function pickGate(mode) {
  miniOpen.value = ''
  patchSession({ gate_mode: mode, gate_allow: mode === 'allow_list' ? gateAllowList() : [] }).catch(() => {})
}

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

function openImagePicker() {
  fileInput.value?.click()
}

async function addImageFiles(fileList) {
  const files = Array.from(fileList || []).filter((file) => file && String(file.type || '').startsWith('image/'))
  if (!files.length) {
    if (fileList && fileList.length) toast(t('chat.imageOnly', {}, '仅支持上传图片文件'), 'warn', 3200)
    return
  }
  for (const file of files) {
    if (images.value.length >= MAX_IMAGES) {
      toast(t('chat.imageMax', { n: MAX_IMAGES }, '最多添加 {n} 张图片'), 'warn', 3200)
      break
    }
    if (Number(file.size) > MAX_IMAGE_BYTES) {
      toast(t('chat.imageTooLarge', {}, '图片不能超过 8MB'), 'bad', 3600)
      continue
    }
    uploading.value += 1
    try {
      const record = await api.uploadChatImage(file)
      if (record && record.id) images.value.push(record)
    } catch (error) {
      toast(error.message, 'bad', 5000)
    } finally {
      uploading.value -= 1
    }
  }
}

function onPickImages(event) {
  const input = event.target
  addImageFiles(input?.files)
  if (input) input.value = ''
}

function removeImage(id) {
  images.value = images.value.filter((item) => item.id !== id)
}

function onPaste(event) {
  const clipboard = event.clipboardData
  if (!clipboard) return
  let files = []
  if (clipboard.items) {
    for (const item of clipboard.items) {
      if (item.kind === 'file' && String(item.type || '').startsWith('image/')) {
        const file = item.getAsFile()
        if (file) files.push(file)
      }
    }
  }
  if (!files.length && clipboard.files) {
    files = Array.from(clipboard.files).filter((file) => String(file.type || '').startsWith('image/'))
  }
  if (!files.length) return
  event.preventDefault()
  addImageFiles(files)
}

function onDropImages(event) {
  const files = Array.from(event.dataTransfer?.files || []).filter((file) => String(file.type || '').startsWith('image/'))
  if (!files.length) return
  event.preventDefault()
  addImageFiles(files)
}

function pickerBottomFor() {
  const rect = textarea.value?.getBoundingClientRect?.()
  const viewport = window.innerHeight || 800
  if (!rect) return 128
  return Math.max(90, Math.min(viewport - 40, viewport - rect.top + 8))
}

function openPicker() {
  pickerBottom.value = pickerBottomFor()
  outputPickerOpen.value = false
  openMention()
}

function openOutputPicker() {
  outputBottom.value = pickerBottomFor()
  closeMention()
  outputPickerOpen.value = true
}

function confirmOutput(value) {
  outputTarget.value = value && value.mode ? value : null
  outputPickerOpen.value = false
  nextTick(() => textarea.value?.focus())
}

function removeOutput() {
  outputTarget.value = null
}

function outputTargetLabel() {
  const target = outputTarget.value
  if (!target) return ''
  if (target.mode === 'html') return `输出到HTML页面${target.title ? ' · ' + target.title : ''}`
  return `输出到知识库文档${target.title ? ' · ' + target.title : ''}`
}

function onBeforeInput(event) {
  if (event.isComposing) return
  if (event.inputType !== 'insertText') return
  const char = event.data
  if (char !== '@' && char !== '#') return
  const el = event.target
  const pos = el?.selectionStart ?? 0
  const before = (el?.value || '').slice(0, pos)
  if (char === '#') {
    event.preventDefault()
    openOutputPicker()
    return
  }
  if (before && /[A-Za-z0-9_]$/.test(before)) return
  event.preventDefault()
  openPicker()
}

function onMentionToggle(option) {
  toggleMention(option)
}

watch(pickerOpen, (open, prev) => {
  if (!open && prev) nextTick(() => textarea.value?.focus())
})
watch(outputPickerOpen, (open, prev) => {
  if (!open && prev) nextTick(() => textarea.value?.focus())
})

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
  clearMentions()
  outputTarget.value = null
  images.value = []
  resize()
}

function snapshotInput() {
  return {
    text: text.value,
    output: outputTarget.value ? { ...outputTarget.value } : null,
    images: images.value.map((item) => ({ ...item })),
    roles: [...roleMentions.value],
    teams: [...teamMentions.value],
    docs: [...docMentions.value],
    htmls: [...htmlMentions.value],
    skills: [...skillMentions.value],
    connectors: [...connectorMentions.value]
  }
}

function restoreInput(snapshot) {
  if (!snapshot) return
  text.value = snapshot.text || ''
  if (text.value) localStorage.setItem(draftKey.value, text.value)
  outputTarget.value = snapshot.output ? { ...snapshot.output } : null
  images.value = (snapshot.images || []).map((item) => ({ ...item }))
  roleMentions.value = [...(snapshot.roles || [])]
  teamMentions.value = [...(snapshot.teams || [])]
  docMentions.value = [...(snapshot.docs || [])]
  htmlMentions.value = [...(snapshot.htmls || [])]
  skillMentions.value = [...(snapshot.skills || [])]
  connectorMentions.value = [...(snapshot.connectors || [])]
  resize()
  nextTick(() => textarea.value?.focus())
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

async function fallbackToRole(content, reason, extra = {}, snapshot = null) {
  clearInput()
  planning.value = false
  const why = reason || t('chat.teamOneAgent', {}, '该任务单 Agent 即可完成')
  toast(t('chat.teamFallbackRole', { reason: why }, '模型判断：{reason}，已改用默认角色执行'), 'info', 4800)
  if (defaultRole.value) await bindRole(defaultRole.value)
  const sent = await sendMessage(content, extra)
  if (!sent) restoreInput(snapshot)
}

async function send() {
  const content = text.value.trim()
  const pendingImages = images.value.map((item) => ({ id: item.id, name: item.name || '', mime: item.mime || '', size: item.size || 0 }))
  if ((!content && !pendingImages.length) || state.busy.sending || planning.value || uploading.value > 0) return
  const snapshot = snapshotInput()
  const mention = mentionPayload()
  const mentionedAgents = mention.agents
  const planAgents = mention.planAgents
  const mentionedDocs = mention.docs
  const output = outputTarget.value ? { ...outputTarget.value } : {}
  const mentionExtra = {
    agents: mentionedAgents,
    docs: mentionedDocs,
    html_pages: mention.htmlPages || [],
    skills: mention.skills,
    connectors: mention.connectors,
    teams: mention.teams,
    output,
    images: pendingImages
  }
  const docIds = mentionedDocs.map((item) => item.id)
  if (activeTeam.value && appendToTeam.value && pendingImages.length) {
    appendToTeam.value = false
    toast(t('chat.imageAsSingle', {}, '图片消息将作为单 Agent 对话发送'), 'info', 3200)
  }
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
      const sent = await sendMessage(content, mentionExtra)
      if (!sent) restoreInput(snapshot)
    }
    return
  }
  if (!pendingImages.length && planAgents.length >= 2) {
    planning.value = true
    try {
      const names = planAgents.map((item) => item.name)
      const plan = await planMultiAgent(content, {
        provider: currentSession.value?.provider || '',
        model: currentSession.value?.model || '',
        members: names,
        lead: names[0]
      })
      const tasks = Array.isArray(plan?.tasks) ? plan.tasks : []
      if (plan?.mode === 'multi' && tasks.length >= 2) {
        const workspace = currentSession.value?.workspace || state.settings.default_workspace || ''
        if (!workspace) {
          toast(t('chat.teamNeedsWorkspace', {}, '请先选择工作区，再启动专家团'), 'warn')
          return
        }
        let originId = state.currentId
        if (!originId) {
          const created = await createSession({ kind: 'auto', workspace })
          workspaceRecreatedToast(created, toast, t)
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
          tasks,
          doc_ids: docIds
        })
        teamId.value = 'multi'
        saveAgentMode(originId || state.currentId)
        clearInput()
        toast(t('chat.teamStarted', { n: tasks.length }, '专家团已按名册分工并开始执行（{n} 位成员）'), 'good', 3800)
      } else {
        const chosen = plan?.role || names[0]
        const reason = plan?.reason || t('chat.teamOneAgent', {}, '该任务单 Agent 即可完成')
        clearInput()
        toast(t('chat.mentionFallbackRole', { reason, role: chosen }, '模型判断：{reason}，改用「{role}」执行'), 'info', 4800)
        const sent = await sendMessage(content, { ...mentionExtra, agent: chosen })
        if (!sent) restoreInput(snapshot)
      }
    } catch (error) {
      toast(error.message, 'bad', 7000)
    } finally {
      planning.value = false
    }
    return
  }
  if (!pendingImages.length && multiMode.value && !planAgents.length) {
    planning.value = true
    try {
      let team = null
      if (executorKind.value === 'smart') {
        const picked = await api.pickTeam({
          goal: content,
          teams: execTeams.value.map((item) => item.name),
          provider: currentSession.value?.provider || '',
          model: currentSession.value?.model || ''
        })
        if (!picked || picked.mode !== 'team') {
          await fallbackToRole(content, picked?.reason, mentionExtra, snapshot)
          return
        }
        team = execTeams.value.find((item) => item.name === picked.team) || null
        if (!team) {
          await fallbackToRole(content, picked.reason, mentionExtra, snapshot)
          return
        }
      } else {
        team = execTeams.value.find((item) => item.name === executorName.value) || null
      }
      const roster = team?.team || null
      const lead = roster?.leadRoleId || ''
      const members = Array.isArray(roster?.memberRoleIds) ? roster.memberRoleIds.filter(Boolean) : []
      const plan = await planMultiAgent(content, {
        provider: currentSession.value?.provider || '',
        model: currentSession.value?.model || '',
        members,
        lead
      })
      const tasks = Array.isArray(plan?.tasks) ? plan.tasks : []
      const plannerOk = plan?.mode === 'multi' && tasks.length >= 2
      if (!plannerOk) {
        // 选择团队后仍由模型判断复杂度：单 Agent 足够时改用默认角色执行，而不是硬拆团队。
        await fallbackToRole(content, singleAgentReason(plan), mentionExtra, snapshot)
        return
      }
      const workspace = currentSession.value?.workspace || state.settings.default_workspace || ''
      if (!workspace) {
        toast(t('chat.teamNeedsWorkspace', {}, '请先选择工作区，再启动专家团'), 'warn')
        return
      }
      let originId = state.currentId
      if (!originId) {
        const created = await createSession({ kind: 'auto', workspace })
        workspaceRecreatedToast(created, toast, t)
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
        tasks,
        doc_ids: docIds
      })
      teamId.value = 'multi'
      saveAgentMode(originId || state.currentId)
      clearInput()
      const started = executorKind.value === 'smart' && team
        ? t('chat.teamStartedNamed', { name: team.display_name || team.name, n: tasks.length }, '智能调度「{name}」已开始执行（{n} 位成员）')
        : t('chat.teamStarted', { n: tasks.length }, '专家团已按名册分工并开始执行（{n} 位成员）')
      toast(started, 'good', 3800)
    } catch (error) {
      toast(error.message, 'bad', 7000)
    } finally {
      planning.value = false
    }
    return
  }
  clearInput()
  if (!planAgents.length) await applyExecutor()
  const sent = await sendMessage(content, {
    ...mentionExtra,
    agent: planAgents.length === 1 ? planAgents[0].name : ''
  })
  if (!sent) restoreInput(snapshot)
}

function onKeydown(event) {
  if (event.isComposing || event.keyCode === 229) return
  if (outputPickerOpen.value || pickerOpen.value) return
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

      <div class="composer-box" @dragover.prevent @drop.prevent="onDropImages">
        <input ref="fileInput" class="image-file-input" type="file" accept="image/png,image/jpeg,image/webp,image/gif" multiple @change="onPickImages" />
        <div v-if="images.length || uploading > 0" class="image-strip">
          <span v-for="image in images" :key="image.id" class="image-chip" :title="image.name || 'image'">
            <img :src="chatImageUrl(image)" :alt="image.name || 'image'" />
            <button type="button" :aria-label="t('chat.removeImage', {}, '移除图片')" @click.stop="removeImage(image.id)">
              <Icon name="close" :size="10" />
            </button>
          </span>
          <span v-if="uploading > 0" class="image-chip uploading" :aria-label="t('chat.imageUploading', {}, '图片上传中')">
            <span class="spinner" style="width: 13px; height: 13px" />
          </span>
        </div>
        <div v-if="mentionCount || outputTarget" class="mention-chips">
          <span v-if="outputTarget" class="mention-chip output" :class="outputTarget.mode">
            <Icon :name="outputTarget.mode === 'html' ? 'code' : 'book'" :size="11" />
            <span class="truncate"># {{ outputTargetLabel() }}</span>
            <button type="button" :aria-label="'移除输出设置'" @click.stop="removeOutput">
              <Icon name="close" :size="10" />
            </button>
          </span>
          <span v-for="role in roleMentions" :key="'role-' + role.name" class="mention-chip role">
            <Icon name="user" :size="11" />
            <span class="truncate">{{ role.label }}</span>
            <button type="button" :aria-label="'移除 ' + role.label" @click.stop="removeKind('role', role.name)">
              <Icon name="close" :size="10" />
            </button>
          </span>
          <span v-for="team in teamMentions" :key="'team-' + team.name" class="mention-chip team">
            <Icon name="network" :size="11" />
            <span class="truncate">{{ team.label }}</span>
            <button type="button" :aria-label="'移除 ' + team.label" @click.stop="removeKind('team', team.name)">
              <Icon name="close" :size="10" />
            </button>
          </span>
          <span v-for="doc in docMentions" :key="'doc-' + doc.id" class="mention-chip doc">
            <Icon name="book" :size="11" />
            <span class="truncate">{{ doc.title }}</span>
            <button type="button" :aria-label="'移除 ' + doc.title" @click.stop="removeKind('doc', doc.id)">
              <Icon name="close" :size="10" />
            </button>
          </span>
          <span v-for="page in htmlMentions" :key="'html-' + page.id" class="mention-chip html">
            <Icon name="code" :size="11" />
            <span class="truncate">{{ page.title }}</span>
            <button type="button" :aria-label="'移除 ' + page.title" @click.stop="removeKind('html', page.id)">
              <Icon name="close" :size="10" />
            </button>
          </span>
          <span v-for="skill in skillMentions" :key="'skill-' + skill.name" class="mention-chip skill">
            <Icon name="sparkles" :size="11" />
            <span class="truncate">{{ skill.label }}</span>
            <button type="button" :aria-label="'移除 ' + skill.label" @click.stop="removeKind('skill', skill.name)">
              <Icon name="close" :size="10" />
            </button>
          </span>
          <span v-for="connector in connectorMentions" :key="'connector-' + connector.name" class="mention-chip connector">
            <Icon name="puzzle" :size="11" />
            <span class="truncate">{{ connector.label }}</span>
            <button type="button" :aria-label="'移除 ' + connector.label" @click.stop="removeKind('connector', connector.name)">
              <Icon name="close" :size="10" />
            </button>
          </span>
        </div>
        <textarea
          ref="textarea"
          v-model="text"
          class="composer-input"
          rows="1"
          :placeholder="isActive ? t('chat.midrunPlaceholder') : t('chat.placeholder')"
          @input="onInput"
          @beforeinput="onBeforeInput"
          @keydown="onKeydown"
          @paste="onPaste"
        />
        <div class="composer-toolbar">
          <div class="row" style="gap: 4px; min-width: 0">
            <button type="button" class="tool-pill mention-pill image-pill" v-tip="t('chat.imageHint', {}, '上传图片或直接粘贴截图，AI 可识别图片内容')" :aria-label="t('chat.image', {}, '图片')" @click="openImagePicker">
              <Icon name="image" :size="14" />
            </button>
            <button type="button" class="tool-pill mention-pill" v-tip="t('chat.mentionRefHint', {}, '用 @ 引用文档、技能、连接器、HTML页面、角色或团队')" :aria-label="t('chat.mentionRef', {}, '@ 引用')" @click="openPicker">
              <Icon name="layers" :size="13" />
              <span>{{ t('chat.mentionRef', {}, '@ 引用') }}</span>
            </button>
            <button type="button" class="tool-pill mention-pill output-pill" :class="{ on: !!outputTarget }" v-tip="t('chat.outputHint', {}, '用 # 输出到知识库文档或 HTML 页面')" :aria-label="t('chat.outputRef', {}, '# 输出')" @click="openOutputPicker">
              <Icon name="file" :size="13" />
              <span>{{ t('chat.outputRef', {}, '# 输出') }}</span>
            </button>
            <span class="exec-wrap">
              <button ref="execBtn" type="button" class="tool-pill exec-chip" v-tip="executorLabel" @click="toggleExecutor">
                <Icon :name="executorKind === 'smart' ? 'sparkles' : executorKind === 'team' ? 'network' : 'user'" :size="13" />
                <span class="truncate" style="max-width: 170px">{{ executorLabel }}</span>
                <Icon name="chevron-down" :size="11" />
              </button>
              <template v-if="execOpen">
                <div class="exec-backdrop" @click="execOpen = false"></div>
                <div class="exec-menu" :style="{ left: execPos.left + 'px', bottom: execPos.bottom + 'px' }" @click.stop>
                  <button v-if="execRoles.length" class="exec-opt" :class="{ active: executorKind === 'role' }" @click="pickExecutor('role:' + execRoles[0].name)">
                    <Icon name="user" :size="13" />
                    <span>{{ t('chat.execDefaultRole', {}, '默认角色') }}：{{ execRoles[0].display_name || execRoles[0].name }}</span>
                  </button>
                  <div v-if="execTeams.length" class="exec-group">
                    <button
                      type="button"
                      class="exec-opt exec-parent"
                      :class="{ active: executorKind === 'team' || executorKind === 'smart', open: execTeamOpen }"
                      @click.stop="execTeamOpen = !execTeamOpen"
                    >
                      <Icon name="network" :size="13" />
                      <span>{{ t('chat.execTeam', {}, '专家团') }}</span>
                      <span class="exec-opt-sub">{{ executorKind === 'smart' ? t('chat.execSmart', {}, '智能调度') : executorKind === 'team' ? (execTeams.find((team) => team.name === executorName)?.display_name || executorName) : t('chat.execTeamPick', {}, '选择专家团') }}</span>
                      <Icon name="chevron-down" :size="12" class="exec-caret" :class="{ open: execTeamOpen }" />
                    </button>
                    <div v-if="execTeamOpen" class="exec-sub">
                      <button
                        type="button"
                        class="exec-opt sub exec-smart"
                        :class="{ active: executorKind === 'smart' }"
                        @click.stop="pickExecutor('smart')"
                      >
                        <Icon name="sparkles" :size="12" />
                        <span class="truncate">{{ t('chat.execSmart', {}, '智能调度') }}</span>
                        <span class="exec-opt-sub">{{ t('chat.execSmartSub', {}, '按复杂度自动选') }}</span>
                        <Icon v-if="executorKind === 'smart'" name="check" :size="12" />
                      </button>
                      <button
                        v-for="team in execTeams"
                        :key="team.name"
                        type="button"
                        class="exec-opt sub"
                        :class="{ active: executorKind === 'team' && executorName === team.name }"
                        @click.stop="pickExecutor('team:' + team.name)"
                      >
                        <Icon name="network" :size="12" />
                        <span class="truncate">{{ team.display_name || team.name }}</span>
                        <Icon v-if="executorKind === 'team' && executorName === team.name" name="check" :size="12" />
                      </button>
                    </div>
                  </div>
                </div>
              </template>
            </span>
            <button type="button" class="kb-switch" :class="{ on: kbOn }" role="switch" :aria-checked="kbOn" :aria-label="t('chat.kbLabel', {}, '知识库')" v-tip="kbOn ? t('chat.kbOnHint', {}, '知识库检索已开启，AI 会检索资料作答；点击关闭') : t('chat.kbOffHint', {}, '知识库检索已关闭，点击开启')" @click="toggleKb">
              <Icon name="database" :size="13" class="kb-ico" />
              <span class="kb-label">{{ t('chat.kbLabel', {}, '知识库') }}</span>
              <span class="kb-track"><span class="kb-knob"></span></span>
            </button>
            <button class="tool-pill workspace-pill" v-tip="currentSession?.workspace || t('chat.noWorkspace')" :aria-label="t('chat.noWorkspace', {}, '工作区')" @click="showDir = true">
              <Icon name="folder" :size="13" />
              <span class="truncate" style="max-width: 190px">
                {{ currentSession?.workspace ? currentSession.workspace.split(/[\\/]/).pop() : t('chat.noWorkspace') }}
              </span>
              <Icon name="chevron-down" :size="11" />
            </button>
            <span class="mini-pick">
              <button type="button" class="mini-select" v-tip="currentModelLabel" :aria-label="t('session.model')" aria-haspopup="listbox" :aria-expanded="miniOpen === 'model'" @click="toggleMini('model', $event)">
                <span class="truncate">{{ currentModelLabel }}</span>
                <Icon name="chevron-down" :size="11" />
              </button>
              <template v-if="miniOpen === 'model'">
                <div class="exec-backdrop" @click="miniOpen = ''"></div>
                <div class="exec-menu mini-menu" :style="{ left: miniPos.left + 'px', bottom: miniPos.bottom + 'px' }" role="listbox" @click.stop>
                  <button v-for="option in models" :key="`${option.provider}|${option.model}`" type="button" class="exec-opt" :class="{ active: `${option.provider}|${option.model}` === modelValue }" role="option" :aria-selected="`${option.provider}|${option.model}` === modelValue" @click="pickModel(option)">
                    <span class="truncate">{{ option.label }}</span>
                  </button>
                </div>
              </template>
            </span>
            <span class="mini-pick">
              <button type="button" class="mini-select" v-tip="thinkingLabel" :aria-label="t('session.effort')" aria-haspopup="listbox" :aria-expanded="miniOpen === 'thinking'" @click="toggleMini('thinking', $event)">
                <span class="truncate">{{ thinkingLabel }}</span>
                <Icon name="chevron-down" :size="11" />
              </button>
              <template v-if="miniOpen === 'thinking'">
                <div class="exec-backdrop" @click="miniOpen = ''"></div>
                <div class="exec-menu mini-menu" :style="{ left: miniPos.left + 'px', bottom: miniPos.bottom + 'px' }" role="listbox" @click.stop>
                  <button v-for="option in thinkingOptions" :key="option.value" type="button" class="exec-opt" :class="{ active: (currentSession?.thinking || '') === option.value }" role="option" :aria-selected="(currentSession?.thinking || '') === option.value" @click="pickThinking(option.value)">
                    <span class="truncate">{{ option.label }}</span>
                  </button>
                </div>
              </template>
            </span>
            <span class="mini-pick">
              <button type="button" class="mini-select" v-tip="gateLabel" :aria-label="t('settings.gate')" aria-haspopup="listbox" :aria-expanded="miniOpen === 'gate'" @click="toggleMini('gate', $event)">
                <span class="truncate">{{ gateLabel }}</span>
                <Icon name="chevron-down" :size="11" />
              </button>
              <template v-if="miniOpen === 'gate'">
                <div class="exec-backdrop" @click="miniOpen = ''"></div>
                <div class="exec-menu mini-menu" :style="{ left: miniPos.left + 'px', bottom: miniPos.bottom + 'px' }" role="listbox" @click.stop>
                  <button v-for="option in gateOptions" :key="option.value" type="button" class="exec-opt" :class="{ active: (currentSession?.gate_mode || '') === option.value }" role="option" :aria-selected="(currentSession?.gate_mode || '') === option.value" @click="pickGate(option.value)">
                    <span class="truncate">{{ option.label }}</span>
                  </button>
                </div>
              </template>
            </span>
          </div>
          <div class="row" style="gap: 8px">
            <span class="kbd-hint" :title="t('chat.sendHint')">↵</span>
            <button class="send-btn" :disabled="(!text.trim() && !images.length) || state.busy.sending || planning || uploading > 0" :title="t('common.send')" @click="send">
              <span v-if="state.busy.sending || planning || uploading > 0" class="spinner" style="width: 14px; height: 14px" />
              <Icon v-else name="send" :size="16" />
            </button>
          </div>
        </div>
      </div>
      <div class="composer-foot">
        <span class="foot-meta">
          <span class="token-count" :title="t('session.context')">{{ t('chat.ctx', { n: (tokenCount / 1000).toFixed(1) }) }}</span>
          <span class="foot-dot">·</span>
          <span class="foot-note">{{ t('chat.disclaimer') }}</span>
        </span>
        <span class="foot-extra">
          <span v-if="autoSelected && autoModelName" class="badge brand" :title="autoPriorityText">
            {{ autoPriorityText }}
          </span>
          <span v-if="state.live.skills.length" class="foot-skills">
            <Icon name="sparkles" :size="11" style="color: var(--brand)" />
            {{ state.live.skills.map((skill) => skillTitle(skill)).join(' · ') }}
          </span>
        </span>
      </div>
    </div>
  </div>
  <DirPicker v-if="showDir" :initial="currentSession?.workspace || ''" @close="showDir = false" @select="chooseDir" />
  <MentionPicker
    v-if="pickerOpen"
    :options="mentionOptions"
    :selected="mentionSelectedKeys"
    :loading="mentionLoading"
    :bottom="pickerBottom"
    @toggle="onMentionToggle"
    @close="closeMention"
  />
  <OutputPicker
    v-if="outputPickerOpen"
    :initial="outputTarget || {}"
    :bottom="outputBottom"
    @confirm="confirmOutput"
    @close="outputPickerOpen = false"
  />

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
.image-file-input { display: none; }
.image-strip { display: flex; flex-wrap: wrap; gap: 8px; padding: 10px 12px 0; }
.image-chip { position: relative; width: 52px; height: 52px; border-radius: 10px; border: 1px solid var(--line); background: var(--surface-2); overflow: hidden; display: grid; place-items: center; }
.image-chip img { width: 100%; height: 100%; object-fit: cover; display: block; }
.image-chip button { position: absolute; top: 2px; right: 2px; width: 18px; height: 18px; display: grid; place-items: center; padding: 0; border: none; border-radius: 50%; background: rgba(0, 0, 0, .62); color: #fff; cursor: pointer; }
.image-chip.uploading { color: var(--muted); }
.mention-chips { display: flex; flex-wrap: wrap; gap: 6px; padding: 10px 12px 0; }
.mention-chip {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  max-width: 240px;
  height: 23px;
  padding: 0 4px 0 8px;
  border-radius: 7px;
  border: 1px solid var(--line);
  background: var(--surface-2);
  color: var(--ink-2);
  font-size: 11.5px;
  font-weight: 550;
}
.mention-chip.role { color: var(--brand); background: var(--brand-soft); border-color: var(--brand-line); }
.mention-chip.team { color: var(--brand-2, #a78bfa); background: color-mix(in srgb, var(--brand-2, #a78bfa) 12%, transparent); border-color: color-mix(in srgb, var(--brand-2, #a78bfa) 30%, transparent); }
.mention-chip.doc { color: var(--ink-2, var(--ink)); }
.mention-chip.html { color: #b45309; background: color-mix(in srgb, #f59e0b 14%, transparent); border-color: color-mix(in srgb, #f59e0b 34%, transparent); }
.mention-chip.output { color: var(--brand); background: var(--brand-soft); border-color: var(--brand-line); }
.mention-chip.output.html { color: #b45309; background: color-mix(in srgb, #f59e0b 14%, transparent); border-color: color-mix(in srgb, #f59e0b 34%, transparent); }
.mention-pill.output-pill.on { color: var(--brand); border-color: var(--brand-line); background: var(--brand-soft); }
.mention-chip.skill { color: var(--brand-2, #a78bfa); background: color-mix(in srgb, var(--brand-2, #a78bfa) 12%, transparent); border-color: color-mix(in srgb, var(--brand-2, #a78bfa) 30%, transparent); }
.mention-chip.connector { color: var(--warn, #f59e0b); background: color-mix(in srgb, var(--warn, #f59e0b) 12%, transparent); border-color: color-mix(in srgb, var(--warn, #f59e0b) 30%, transparent); }
.mention-chip button {
  display: grid;
  place-items: center;
  width: 16px;
  height: 16px;
  flex: 0 0 16px;
  padding: 0;
  border: none;
  border-radius: 4px;
  background: transparent;
  color: inherit;
  opacity: .6;
  cursor: pointer;
}
.mention-chip button:hover { opacity: 1; background: color-mix(in srgb, currentColor 14%, transparent); }
.mention-pill { color: var(--muted); }
.mention-pill:hover { color: var(--brand); border-color: var(--brand-line); background: var(--brand-soft); }
.tool-pill.image-pill { width: 28px; padding: 0; justify-content: center; flex: 0 0 28px; }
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
.composer-toolbar { display: flex; align-items: flex-end; justify-content: space-between; gap: 10px; padding: 7px 9px 9px; }
.composer-toolbar > .row:first-child {
  flex: 1 1 0;
  min-width: 0;
  flex-wrap: nowrap;
  overflow-x: auto;
  overflow-y: hidden;
  scrollbar-width: none;
  -ms-overflow-style: none;
}
.composer-toolbar > .row:first-child::-webkit-scrollbar { display: none; }
.composer-toolbar > .row:last-child { flex: 0 0 auto; flex-wrap: nowrap; white-space: nowrap; }
.tool-pill, .mini-select { display: inline-flex; align-items: center; gap: 5px; height: 28px; padding: 0 8px; border-radius: 9px; border: 1px solid var(--line); background: var(--surface-2); color: var(--muted); font-size: 11px; white-space: nowrap; flex: 0 0 auto; min-width: 0; }
.tool-pill > span { min-width: 0; overflow: hidden; text-overflow: ellipsis; }
.tool-pill:hover, .mini-select:hover { color: var(--ink); border-color: var(--line-strong); }
.tool-pill.team-selected { color: var(--brand); border-color: var(--brand-line); background: var(--brand-soft); }
.exec-wrap { position: relative; display: inline-flex; flex: 0 1 auto; min-width: 76px; max-width: 220px; }
.exec-wrap > .tool-pill { max-width: 100%; }
.exec-chip .truncate { min-width: 0; }
.workspace-pill { max-width: 230px; flex: 0 1 auto; }
.composer-toolbar select.mini-select:nth-of-type(1) { flex: 0 0 auto; }
.exec-backdrop { position: fixed; inset: 0; z-index: 55; }
.exec-menu { position: fixed; z-index: 60; width: 260px; max-width: 92vw; max-height: min(70vh, 460px); overflow-y: auto; background: var(--surface); border: 1px solid var(--line); border-radius: 12px; box-shadow: var(--shadow-soft, 0 8px 28px rgba(0,0,0,.3)); padding: 6px; }
.exec-opt { display: flex; align-items: center; gap: 8px; width: 100%; text-align: left; padding: 9px 11px; border: none; border-radius: 9px; background: transparent; color: var(--ink-2); font-size: 13px; cursor: pointer; transition: .15s; white-space: nowrap; overflow: hidden; }
.exec-opt + .exec-opt { margin-top: 2px; }
.exec-opt:hover { background: var(--surface-2); color: var(--ink); }
.exec-opt.active { background: var(--brand-soft); color: var(--brand); font-weight: 600; }
.exec-opt-sub { margin-left: auto; color: var(--muted); font-size: 11px; font-weight: 400; overflow: hidden; text-overflow: ellipsis; }
.exec-parent .exec-caret { margin-left: 4px; color: var(--muted); transition: transform .16s var(--ease); flex: 0 0 auto; }
.exec-parent .exec-caret.open { transform: rotate(180deg); }
.exec-group { margin-top: 2px; }
.exec-sub { margin: 2px 0 2px 10px; padding-left: 8px; border-left: 1px solid var(--line); display: flex; flex-direction: column; gap: 2px; }
.exec-sub .exec-opt.sub { padding: 8px 10px; font-size: 12.5px; background: var(--surface-2); }
.exec-sub .exec-opt.sub .truncate { flex: 1; min-width: 0; }
.exec-sub .exec-opt.sub.active { background: var(--brand-soft); }
.exec-sub .exec-opt.sub.exec-smart { color: var(--brand); }
.exec-sub .exec-opt.sub.exec-smart .exec-opt-sub { color: var(--muted); }
.exec-div { height: 1px; background: var(--line); margin: 4px 2px; }
.exec-ai { color: var(--brand); }
.exec-ai:hover { background: var(--brand-soft); color: var(--brand); }
.kb-switch { display: inline-flex; align-items: center; gap: 5px; height: 28px; padding: 0 8px; border-radius: 999px; border: 1px solid var(--line); background: var(--surface-2); color: var(--muted); font-size: 11px; cursor: pointer; transition: .18s var(--ease); white-space: nowrap; flex: 0 0 auto; }
.kb-switch:hover { border-color: var(--line-strong); color: var(--ink); }
.kb-switch .kb-ico { color: var(--muted); transition: color .18s var(--ease); }
.kb-switch .kb-label { display: none; }
.kb-switch .kb-track { position: relative; width: 30px; height: 16px; border-radius: 999px; background: var(--surface-3); transition: background .2s var(--ease); flex: 0 0 auto; }
.kb-switch .kb-knob { position: absolute; top: 2px; left: 2px; width: 12px; height: 12px; border-radius: 50%; background: #fff; box-shadow: 0 1px 2px rgba(0,0,0,.35); transition: transform .2s var(--ease); }
.kb-switch.on { color: var(--ink); border-color: var(--brand-line); background: var(--brand-soft); }
.kb-switch.on .kb-ico { color: var(--brand); }
.kb-switch.on .kb-track { background: var(--brand-gradient-vivid, var(--brand)); }
.kb-switch.on .kb-knob { transform: translateX(14px); }
.mini-pick { display: inline-flex; align-items: center; }
.mini-select { cursor: pointer; }
.mini-select .truncate { min-width: 0; max-width: 220px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.mini-menu { width: 280px; }
.send-btn { width: 34px; height: 34px; border-radius: 11px; border: none; background: var(--brand-gradient-vivid); color: #fff; display: grid; place-items: center; box-shadow: 0 8px 20px color-mix(in srgb, var(--brand) 32%, transparent), inset 0 1px 0 rgba(255, 255, 255, .25); transition: filter .16s var(--ease), transform .16s var(--ease); }
.send-btn:hover:not(:disabled) { filter: brightness(1.08); transform: translateY(-1px); }
.send-btn:active:not(:disabled) { transform: translateY(0); }
.send-btn:disabled { opacity: .4; box-shadow: none; cursor: not-allowed; }
.kbd-hint { font-family: var(--font-mono); font-size: 10px; color: var(--faint); border: 1px solid var(--line); border-radius: 4px; padding: 1px 4px; }
.composer-foot { display: flex; align-items: center; justify-content: space-between; gap: 10px; padding: 7px 4px 0; color: var(--faint); font-size: 10.5px; }
.foot-meta, .foot-extra { display: inline-flex; align-items: center; gap: 7px; min-width: 0; }
.foot-meta { flex: 1 1 auto; }
.foot-extra { flex: 0 0 auto; }
.foot-dot { opacity: .5; }
.foot-note, .foot-skills { min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.foot-skills { display: inline-flex; align-items: center; gap: 5px; }
.token-count { font-family: var(--font-mono); white-space: nowrap; }
@media (max-width: 1180px) {
  .mention-pill > span, .kb-switch .kb-label { display: none; }
  .kb-switch { padding: 0 7px; gap: 5px; }
}
@media (max-width: 720px) {
  .composer-wrap { padding: 0 12px 12px; }
  .composer-foot { display: none; }
  .mini-select { max-width: 100%; }
}
</style>
