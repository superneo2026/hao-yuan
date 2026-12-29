<script setup>
import { computed, nextTick, ref, watch } from 'vue'
import { appendToOrchestration, createOrchestration, createSession, currentSession, isActive, patchSession, planMultiAgent, resumeSession, sendMessage, state, stopSession, toast, tokenCount, usableModels } from '../../stores/app'
import { api, chatImageUrl } from '../../api/client'
import { skillTitle, t } from '../../i18n'
import { useMentions } from '../../composables/useMentions'
import DirPicker from '../../components/DirPicker.vue'
import Icon from '../../components/Icon.vue'
import MentionPicker from '../../components/MentionPicker.vue'
import BottomSheet from './BottomSheet.vue'

const text = ref('')
const textarea = ref(null)
const images = ref([])
const uploading = ref(0)
const fileInput = ref(null)
const MAX_IMAGES = 4
const MAX_IMAGE_BYTES = 8 * 1024 * 1024
const settingsOpen = ref(false)
const showDir = ref(false)

const draftKey = computed(() => `hy.draft.${state.currentId || 'new'}`)
const status = computed(() => currentSession.value?.status || 'idle')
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
const modelLabel = computed(() => {
  if (autoSelected.value) return autoModelName.value || autoModelLabel.value
  const session = currentSession.value || {}
  return session.model || t('session.model')
})
const modelTip = computed(() => (autoSelected.value ? autoModelLabel.value : modelLabel.value))
const workspaceLabel = computed(() => {
  const workspace = currentSession.value?.workspace || ''
  return workspace ? workspace.split(/[\\/]/).filter(Boolean).pop() || workspace : t('chat.noWorkspace')
})
const skillNames = computed(() => (state.live.skills || []).map((skill) => skillTitle(skill)))
const activeTeam = computed(
  () => state.sessionTeams.find((team) => ['planning', 'running', 'merging'].includes(team.status)) || null
)
const appendTarget = ref('')
const {
  roleMentions,
  teamMentions,
  docMentions,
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
const pickerBottom = ref(110)
const planning = ref(false)

watch(
  () => activeTeam.value?.id,
  () => {
    appendTarget.value = ''
  }
)

watch(
  () => state.currentId,
  () => {
    text.value = localStorage.getItem(draftKey.value) || ''
    resize()
  },
  { immediate: true }
)

watch(text, (value) => {
  try {
    localStorage.setItem(draftKey.value, value)
  } catch {
    /* storage is best-effort */
  }
})

function resize() {
  nextTick(() => {
    const el = textarea.value
    if (!el) return
    el.style.height = 'auto'
    el.style.height = `${Math.min(el.scrollHeight, 160)}px`
  })
}

function onInput() {
  resize()
}

function pickerBottomFor() {
  const rect = textarea.value?.getBoundingClientRect?.()
  const viewport = window.innerHeight || 700
  if (!rect) return 110
  return Math.max(70, Math.min(viewport - 40, viewport - rect.top + 8))
}

function openPicker() {
  pickerBottom.value = pickerBottomFor()
  openMention()
}

function onBeforeInput(event) {
  if (event.isComposing) return
  if (event.inputType !== 'insertText') return
  const char = event.data
  if (char !== '@' && char !== '#') return
  const el = event.target
  const pos = el?.selectionStart ?? 0
  const before = (el?.value || '').slice(0, pos)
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

function resetInput() {
  text.value = ''
  try { localStorage.removeItem(draftKey.value) } catch { /* ignore */ }
  clearMentions()
  images.value = []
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

async function send() {
  const content = text.value.trim()
  const pendingImages = images.value.map((item) => ({ id: item.id, name: item.name || '', mime: item.mime || '', size: item.size || 0 }))
  if ((!content && !pendingImages.length) || state.busy.sending || planning.value || uploading.value > 0) return
  const mention = mentionPayload()
  const mentionedAgents = mention.agents
  const planAgents = mention.planAgents
  const mentionedDocs = mention.docs
  const mentionExtra = {
    agents: mentionedAgents,
    docs: mentionedDocs,
    skills: mention.skills,
    connectors: mention.connectors,
    teams: mention.teams,
    images: pendingImages
  }
  const docIds = mentionedDocs.map((item) => item.id)
  if (activeTeam.value) {
    state.busy.sending = true
    try {
      const targetIds = appendTarget.value ? [appendTarget.value] : []
      const result = await appendToOrchestration(activeTeam.value.id, content, targetIds)
      const count = Array.isArray(result?.applied) ? result.applied.length : 0
      resetInput()
      toast(t('chat.teamAppended', { n: count }, '已追加到多 Agent 执行中（{n} 个员工）'), 'good', 3200)
    } catch (error) {
      toast(error.message, 'bad', 7000)
    } finally {
      state.busy.sending = false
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
          originId = created.id
        }
        await createOrchestration({
          goal: content,
          workspace,
          provider: currentSession.value?.provider || '',
          model: currentSession.value?.model || '',
          origin_session_id: originId,
          gate_mode: currentSession.value?.gate_mode || '',
          gate_allow: [],
          tasks,
          doc_ids: docIds
        })
        resetInput()
        toast(t('chat.teamStarted', { n: tasks.length }, '专家团已按名册分工并开始执行（{n} 位成员）'), 'good', 3800)
      } else {
        const chosen = plan?.role || names[0]
        const reason = plan?.reason || t('chat.teamOneAgent', {}, '该任务单 Agent 即可完成')
        resetInput()
        toast(t('chat.mentionFallbackRole', { reason, role: chosen }, '模型判断：{reason}，改用「{role}」执行'), 'info', 4800)
        await sendMessage(content, { ...mentionExtra, agent: chosen })
      }
    } catch (error) {
      toast(error.message, 'bad', 7000)
    } finally {
      planning.value = false
    }
    return
  }
  const agent = planAgents.length === 1 ? planAgents[0].name : ''
  resetInput()
  await sendMessage(content, { ...mentionExtra, agent })
}

function onKeydown(event) {
  if (event.isComposing || event.keyCode === 229) return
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

function currentGateAllow() {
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

function onGateChange(event) {
  const mode = event.target.value
  patchSession({ gate_mode: mode, gate_allow: mode === 'allow_list' ? currentGateAllow() : [] }).catch(() => {})
}

async function chooseDir(path) {
  await patchSession({ workspace: path })
  showDir.value = false
}
</script>

<template>
  <div class="m-composer-wrap">
    <div v-if="isActive || status === 'error'" class="m-run-status">
      <template v-if="isActive">
        <span class="spinner" />
        <span>{{ status === 'waiting_input' ? t('chat.waitingApproval') : status === 'queued' ? t('chat.queued') : t('chat.agentWorking') }}</span>
        <span class="spacer" />
        <button type="button" class="m-stop-btn" @click="stopSession">
          <Icon name="square" :size="11" /> {{ t('common.stop') }}
        </button>
      </template>
      <template v-else>
        <span class="status-dot error" />
        <span>{{ t('chat.lastFailed') }}</span>
        <span class="spacer" />
        <button type="button" class="m-resume-btn" @click="resumeSession">
          <Icon name="refresh" :size="12" /> {{ t('common.resume') }}
        </button>
      </template>
    </div>

    <div v-if="activeTeam && text.trim()" class="m-append-hint">
      <span class="m-append-dot" />
      <span class="m-append-text">{{ t('chat.appendHint', {}, '将追加到正在执行的多 Agent') }}</span>
      <select v-model="appendTarget" class="m-append-target">
        <option value="">{{ t('chat.appendAll', {}, '全员') }}</option>
        <option v-for="task in activeTeam.tasks" :key="task.id" :value="task.id">{{ task.title }}</option>
      </select>
    </div>

    <div class="m-composer">
      <input ref="fileInput" class="m-image-file" type="file" accept="image/png,image/jpeg,image/webp,image/gif" multiple @change="onPickImages" />
      <div v-if="skillNames.length" class="m-skill-strip">
        <Icon name="sparkles" :size="11" />
        <span class="truncate">{{ skillNames.join(' · ') }}</span>
      </div>
      <div v-if="images.length || uploading > 0" class="m-image-strip">
        <span v-for="image in images" :key="image.id" class="m-image-chip">
          <img :src="chatImageUrl(image)" :alt="image.name || 'image'" />
          <button type="button" :aria-label="t('chat.removeImage', {}, '移除图片')" @click.stop="removeImage(image.id)">
            <Icon name="close" :size="9" />
          </button>
        </span>
        <span v-if="uploading > 0" class="m-image-chip uploading"><span class="spinner" /></span>
      </div>
      <div v-if="mentionCount" class="m-mention-chips">
        <span v-for="role in roleMentions" :key="'role-' + role.name" class="m-mention-chip role">
          <Icon name="user" :size="10" />
          <span class="truncate">{{ role.label }}</span>
          <button type="button" @click.stop="removeKind('role', role.name)"><Icon name="close" :size="9" /></button>
        </span>
        <span v-for="team in teamMentions" :key="'team-' + team.name" class="m-mention-chip team">
          <Icon name="network" :size="10" />
          <span class="truncate">{{ team.label }}</span>
          <button type="button" @click.stop="removeKind('team', team.name)"><Icon name="close" :size="9" /></button>
        </span>
        <span v-for="doc in docMentions" :key="'doc-' + doc.id" class="m-mention-chip doc">
          <Icon name="book" :size="10" />
          <span class="truncate">{{ doc.title }}</span>
          <button type="button" @click.stop="removeKind('doc', doc.id)"><Icon name="close" :size="9" /></button>
        </span>
        <span v-for="skill in skillMentions" :key="'skill-' + skill.name" class="m-mention-chip skill">
          <Icon name="sparkles" :size="10" />
          <span class="truncate">{{ skill.label }}</span>
          <button type="button" @click.stop="removeKind('skill', skill.name)"><Icon name="close" :size="9" /></button>
        </span>
        <span v-for="connector in connectorMentions" :key="'connector-' + connector.name" class="m-mention-chip connector">
          <Icon name="puzzle" :size="10" />
          <span class="truncate">{{ connector.label }}</span>
          <button type="button" @click.stop="removeKind('connector', connector.name)"><Icon name="close" :size="9" /></button>
        </span>
      </div>
      <textarea
        ref="textarea"
        v-model="text"
        class="m-input"
        rows="1"
        enterkeyhint="send"
        :placeholder="isActive ? t('chat.midrunPlaceholder') : t('chat.placeholder')"
        @input="onInput"
        @beforeinput="onBeforeInput"
        @keydown="onKeydown"
        @paste="onPaste"
      />
      <div class="m-toolbar">
        <div class="m-toolbar-scroll">
          <button type="button" class="m-chip" :aria-label="t('chat.image', {}, '图片')" @click="openImagePicker">
            <Icon name="image" :size="13" />
            <span>{{ t('chat.image', {}, '图片') }}</span>
          </button>
          <button type="button" class="m-chip m-chip-mention" :aria-label="t('chat.mentionRef', {}, '@ 引用')" @click="openPicker">
            <Icon name="layers" :size="13" />
            <span>{{ t('chat.mentionRef', {}, '@ 引用') }}</span>
          </button>
          <button type="button" class="m-chip" v-tip="currentSession?.workspace || t('chat.noWorkspace')" :aria-label="workspaceLabel" @click="showDir = true">
            <Icon name="folder" :size="13" />
            <span class="truncate">{{ workspaceLabel }}</span>
            <Icon name="chevron-down" :size="10" />
          </button>
          <button type="button" class="m-chip" v-tip="modelTip" :aria-label="modelTip" @click="settingsOpen = true">
            <Icon name="cpu" :size="13" />
            <span class="truncate">{{ modelLabel }}</span>
          </button>
        </div>
        <button
          type="button"
          class="m-send"
          :disabled="(!text.trim() && !images.length) || state.busy.sending || uploading > 0"
          :aria-label="t('common.send')"
          @click="send"
        >
          <span v-if="state.busy.sending || uploading > 0" class="spinner" />
          <Icon v-else name="arrow-right" :size="17" :stroke="2.2" />
        </button>
      </div>
    </div>

    <BottomSheet v-if="settingsOpen" :title="t('session.model')" :subtitle="t('newTask.advanced')" @close="settingsOpen = false">
      <div class="m-settings-form">
        <label class="label">{{ t('session.model') }}</label>
        <select class="select" :value="modelValue" @change="onModelChange">
          <option v-for="option in models" :key="`${option.provider}|${option.model}`" :value="`${option.provider}|${option.model}`">
            {{ option.label }}
          </option>
        </select>
        <span v-if="autoSelected && autoModelName" class="label">{{ autoPriorityText }}</span>

        <label class="label">{{ t('session.effort') }}</label>
        <select class="select" :value="currentSession?.thinking || ''" @change="onThinkingChange">
          <option value="">{{ t('chat.autoEffort') }}</option>
          <option value="off">{{ t('chat.noThinking') }}</option>
          <option value="low">{{ t('chat.low') }}</option>
          <option value="high">{{ t('chat.high') }}</option>
        </select>

        <label class="label">{{ t('settings.gate') }}</label>
        <select class="select" :value="currentSession?.gate_mode || ''" @change="onGateChange">
          <option value="">{{ t('chat.globalGate') }}</option>
          <option value="ask">{{ t('chat.ask') }}</option>
          <option value="allow_list">{{ t('chat.allowList', {}, '始终放行同类权限') }}</option>
          <option value="allow_all">{{ t('chat.allowAll') }}</option>
        </select>

        <button type="button" class="m-workspace-row" @click="settingsOpen = false; showDir = true">
          <Icon name="folder" :size="16" />
          <span class="truncate mono">{{ currentSession?.workspace || t('chat.noWorkspace') }}</span>
          <Icon name="chevron-right" :size="14" />
        </button>
        <span class="m-settings-meta mono">{{ t('chat.ctx', { n: (tokenCount / 1000).toFixed(1) }) }}</span>
      </div>
    </BottomSheet>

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
  </div>
</template>

<style scoped>
.m-composer-wrap {
  flex: 0 0 auto;
  padding: 8px 10px calc(8px + env(safe-area-inset-bottom, 0px));
  background: linear-gradient(180deg, transparent, color-mix(in srgb, var(--bg) 92%, transparent) 34%);
  border-top: 1px solid color-mix(in srgb, var(--line) 66%, transparent);
  backdrop-filter: blur(18px) saturate(130%);
}
.m-run-status { display: flex; align-items: center; gap: 7px; padding: 0 6px 6px; color: var(--muted); font-size: 11.5px; }
.m-run-status .spinner { width: 12px; height: 12px; }
.m-append-hint { display: flex; align-items: center; gap: 7px; margin: 0 2px 7px; padding: 6px 9px; border: 1px solid var(--brand-line); border-radius: 9px; background: var(--brand-soft); color: var(--brand); font-size: 11px; font-weight: 600; }
.m-append-dot { width: 7px; height: 7px; flex: 0 0 7px; border-radius: 50%; background: currentColor; animation: mAppendPulse 1.6s ease-in-out infinite; }
.m-append-text { flex: 1; min-width: 0; }
.m-append-target { max-width: 110px; height: 22px; padding: 0 5px; border: 1px solid currentColor; border-radius: 6px; background: var(--surface); color: var(--brand); font: inherit; font-size: 10px; }
@keyframes mAppendPulse { 0%, 100% { opacity: .45; } 50% { opacity: 1; } }
.m-stop-btn, .m-resume-btn { display: inline-flex; align-items: center; gap: 4px; min-height: 30px; padding: 0 10px; border-radius: 9px; border: 1px solid color-mix(in srgb, var(--bad) 28%, var(--line)); background: var(--bad-soft); color: var(--bad); font-size: 11.5px; }
.m-resume-btn { border-color: var(--brand-line); background: var(--brand-soft); color: var(--brand); }
.m-composer {
  position: relative;
  border: 1px solid color-mix(in srgb, var(--agent, var(--brand)) 28%, var(--line-strong));
  border-radius: 22px;
  background:
    radial-gradient(260px 120px at 92% -20%, color-mix(in srgb, var(--agent, var(--brand)) 14%, transparent), transparent 70%),
    radial-gradient(220px 120px at 4% 120%, var(--accent-soft), transparent 72%),
    linear-gradient(180deg, color-mix(in srgb, var(--surface) 92%, var(--brand) 8%), var(--surface) 64%);
  box-shadow: 0 16px 38px color-mix(in srgb, var(--agent, var(--brand)) 10%, transparent), var(--shadow-card), inset 0 1px 0 color-mix(in srgb, #fff 30%, transparent);
  overflow: hidden;
  transition: border-color .18s var(--ease), box-shadow .18s var(--ease), transform .18s var(--ease);
}
.m-composer::before { content: ""; position: absolute; inset: 0 0 auto 0; height: 1px; background: linear-gradient(90deg, transparent, color-mix(in srgb, var(--agent, var(--brand)) 52%, transparent), color-mix(in srgb, var(--agent-2, var(--brand-2)) 36%, transparent), transparent); opacity: .7; pointer-events: none; }
.m-composer:focus-within { border-color: color-mix(in srgb, var(--agent, var(--brand)) 60%, var(--line-strong)); box-shadow: 0 0 0 4px var(--agent-soft, var(--brand-soft)), 0 20px 44px color-mix(in srgb, var(--agent, var(--brand)) 15%, transparent), var(--shadow-card); }
.m-skill-strip { display: flex; align-items: center; gap: 5px; padding: 8px 15px 0; color: var(--agent, var(--brand)); font-size: 10px; min-width: 0; }
.m-image-file { display: none; }
.m-image-strip { display: flex; flex-wrap: wrap; gap: 6px; padding: 8px 12px 0; }
.m-image-chip { position: relative; width: 48px; height: 48px; border-radius: 10px; border: 1px solid var(--line); background: var(--surface-2); overflow: hidden; display: grid; place-items: center; }
.m-image-chip img { width: 100%; height: 100%; object-fit: cover; display: block; }
.m-image-chip button { position: absolute; top: 2px; right: 2px; width: 17px; height: 17px; display: grid; place-items: center; padding: 0; border: 0; border-radius: 50%; background: rgba(0, 0, 0, .62); color: #fff; }
.m-image-chip.uploading .spinner { width: 12px; height: 12px; }
.m-mention-chips { display: flex; flex-wrap: wrap; gap: 5px; padding: 8px 12px 0; }
.m-mention-chip { display: inline-flex; align-items: center; gap: 4px; max-width: 200px; height: 22px; padding: 0 4px 0 7px; border-radius: 7px; border: 1px solid var(--line); background: var(--surface-2); color: var(--muted); font-size: 11px; font-weight: 550; }
.m-mention-chip.role { color: var(--brand); border-color: var(--brand-line); background: var(--brand-soft); }
.m-mention-chip.team, .m-mention-chip.skill { color: var(--brand-2, #a78bfa); border-color: color-mix(in srgb, var(--brand-2, #a78bfa) 30%, transparent); background: color-mix(in srgb, var(--brand-2, #a78bfa) 12%, transparent); }
.m-mention-chip.connector { color: var(--warn, #f59e0b); border-color: color-mix(in srgb, var(--warn, #f59e0b) 30%, transparent); background: color-mix(in srgb, var(--warn, #f59e0b) 12%, transparent); }
.m-mention-chip button { display: grid; place-items: center; width: 15px; height: 15px; flex: 0 0 15px; padding: 0; border: 0; border-radius: 4px; background: transparent; color: inherit; opacity: .65; }
.m-mention-chip button:active { opacity: 1; background: color-mix(in srgb, currentColor 14%, transparent); }
.m-input { display: block; width: 100%; min-height: 46px; max-height: 160px; padding: 12px 15px 4px; border: 0; outline: 0; resize: none; background: transparent; color: var(--ink); font-size: 16px; line-height: 1.5; }
.m-input::placeholder { color: var(--faint); font-size: 14px; }
.m-toolbar { display: flex; align-items: center; gap: 4px; padding: 5px 8px 8px; min-width: 0; }
.m-toolbar-scroll {
  display: flex;
  align-items: center;
  gap: 4px;
  flex: 1 1 auto;
  min-width: 0;
  padding: 2px 0;
  overflow-x: auto;
  overflow-y: hidden;
  scrollbar-width: none;
  -ms-overflow-style: none;
  -webkit-overflow-scrolling: touch;
}
.m-toolbar-scroll::-webkit-scrollbar { display: none; }
.m-chip { display: inline-flex; align-items: center; gap: 4px; min-width: 0; max-width: none; height: 32px; padding: 0 7px; border: 1px solid var(--line); border-radius: 10px; background: color-mix(in srgb, var(--surface-2) 80%, transparent); color: var(--muted); font-size: 11px; flex: 0 0 auto; white-space: nowrap; -webkit-user-select: none; user-select: none; -webkit-touch-callout: none; }
.m-chip:active { background: var(--agent-soft, var(--brand-soft)); border-color: var(--agent-line, var(--brand-line)); color: var(--agent, var(--brand)); }
.m-chip span { min-width: 0; white-space: nowrap; }
.m-chip .truncate { max-width: 64vw; }
.m-chip.m-chip-mention > svg { display: none; }
.m-send { position: relative; width: 40px; height: 40px; flex: 0 0 40px; display: grid; place-items: center; border: 0; border-radius: 14px; background: linear-gradient(135deg, var(--agent, var(--brand)), var(--agent-2, var(--brand-2))); color: #fff; box-shadow: 0 10px 24px color-mix(in srgb, var(--agent, var(--brand)) 36%, transparent), inset 0 1px 0 rgba(255,255,255,.28); overflow: hidden; }
.m-send::before { content: ""; position: absolute; inset: 0; background: linear-gradient(115deg, transparent 28%, rgba(255,255,255,.28) 48%, transparent 68%); transform: translateX(-120%); transition: transform .5s var(--ease); }
.m-send:not(:disabled):hover::before { transform: translateX(120%); }
.m-send:active:not(:disabled) { transform: scale(.95); }
.m-send:disabled { opacity: .38; box-shadow: none; }
.m-send .spinner { width: 14px; height: 14px; border-color: rgba(255,255,255,.45); border-top-color: #fff; }
.m-settings-form { display: flex; flex-direction: column; gap: 6px; }
.m-settings-form .select { min-height: 44px; font-size: 16px; }
.m-settings-form .label { margin-top: 8px; }
.m-workspace-row { display: flex; align-items: center; gap: 10px; width: 100%; min-height: 48px; margin-top: 12px; padding: 0 12px; border: 1px solid var(--line); border-radius: 12px; background: var(--surface-2); color: var(--ink-2); text-align: left; }
.m-workspace-row svg:first-child { color: var(--warn); }
.m-workspace-row span { flex: 1; min-width: 0; font-size: 11.5px; }
.m-workspace-row svg:last-child { color: var(--faint); }
.m-settings-meta { margin-top: 6px; color: var(--faint); font-size: 10px; text-align: right; }
@media (max-width: 400px) {
  .m-chip > svg { display: none; }
}
</style>
