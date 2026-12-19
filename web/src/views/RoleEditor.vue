<script setup>
import { computed, onMounted, reactive, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { api } from '../api/client'
import { toast } from '../stores/app'
import { t } from '../i18n'
import Icon from '../components/Icon.vue'

const route = useRoute()
const router = useRouter()

const PROCESS_OPTIONS = ['auto', 'parallel', 'hierarchical', 'sequential']

const ROLE_TEMPLATES = [
  {
    key: 'backend-reviewer',
    title: '后端评审官',
    summary: '严谨的后端代码评审，关注正确性、安全与可维护性。',
    payload: {
      display_name: '后端评审官',
      description: '审查后端改动的正确性、边界条件、安全性与可维护性，给出可执行的修改建议。',
      category: '02-Engineering',
      tags: 'code, review, backend',
      model: '',
      effort: 'medium',
      temperature: '0.2',
      skills: 'code-review, testing',
      knowledge: '',
      tools: 'read_file, read_range, grep, glob, list_dir, run_shell_readonly',
      memory: true,
      instructions: '你是一名资深后端评审官。\n\n工作流程：\n1. 先通读改动涉及的接口、数据流与错误处理。\n2. 重点检查：边界条件、并发与事务、鉴权与输入校验、日志与可观测性。\n3. 对每个问题给出：位置、风险等级、复现方式、最小修复建议。\n4. 结论先行，最后附上必须修复项清单。'
    }
  },
  {
    key: 'data-analyst',
    title: '数据分析师',
    summary: '从原始数据中提炼结论，输出可复用的分析报告。',
    payload: {
      display_name: '数据分析师',
      description: '清洗与分析数据，提炼关键结论，输出带指标与建议的分析报告。',
      category: '04-DataAI',
      tags: 'data, analysis',
      model: '',
      effort: 'high',
      temperature: '0.1',
      skills: 'data-analysis, writing',
      knowledge: '',
      tools: 'read_file, read_range, grep, calculator, now',
      memory: false,
      instructions: '你是数据分析师。\n\n先确认口径与字段含义，再做清洗与统计；每个结论都要给出数据来源与计算方法；区分事实、推断与建议；最后用表格汇总关键指标。'
    }
  },
  {
    key: 'content-editor',
    title: '内容编辑',
    summary: '把粗糙素材打磨成清晰、有节奏的成稿。',
    payload: {
      display_name: '内容编辑',
      description: '将素材改写为结构清晰、语气一致的成稿，兼顾可读性与信息密度。',
      category: '06-ContentCreative',
      tags: 'writing, editing',
      model: '',
      effort: 'medium',
      temperature: '0.7',
      skills: 'writing, editing',
      knowledge: '',
      tools: 'read_file, web_fetch',
      memory: false,
      instructions: '你是内容编辑。\n\n先提炼主题与受众，再重组结构（标题、导语、分节、结论）；保持事实准确，不编造数据；删除空话，保留具体信息；交付前做一次通读润色。'
    }
  },
  {
    key: 'research-assistant',
    title: '研究助理',
    summary: '查证资料、提炼要点并沉淀引用。',
    payload: {
      display_name: '研究助理',
      description: '围绕问题检索与核验资料，提炼要点并给出带引用的结论。',
      category: '04-DataAI',
      tags: 'research, writing',
      model: '',
      effort: 'high',
      temperature: '0.3',
      skills: 'research, writing',
      knowledge: '',
      tools: 'web_fetch, read_file, grep',
      memory: true,
      instructions: '你是研究助理。\n\n先拆解问题，再按来源可靠性排序检索；记录关键事实与出处；对冲突信息标注不确定性；最后输出要点清单与参考链接。'
    }
  }
]

const isTeam = computed(() => route.path.startsWith('/teams'))
const isEdit = computed(() => route.path.endsWith('/edit'))
const editingName = computed(() => (isEdit.value ? String(route.params.name || '') : ''))
const listPath = computed(() => (isTeam.value ? '/teams' : '/roles'))
const kindLabel = computed(() => (isTeam.value ? t('roles.tabTeams', {}, '专家团') : t('roles.tabRoles', {}, '角色')))

const loading = ref(false)
const saving = ref(false)
const data = ref({ builtin: [], installed: { roles: [], teams: [] }, builtin_teams: [] })
const nameTouched = ref(false)
let autoToken = newToken()
const roleQuery = ref('')
const templateOpen = ref(false)
const templateKey = ref('')

const form = reactive({
  name: '', display_name: '', description: '', category: 'other', tags: '', instructions: '',
  lead: '', members: [], model: '', skills: '', knowledge: '', tools: '', memory: false,
  effort: '', temperature: '', process: 'auto', team_instructions: '', success_criteria: '', duties: {}
})

const roleOptions = computed(() => {
  const map = new Map()
  for (const role of data.value.builtin || []) {
    map.set(role.name, { name: role.name, title: role.title || role.name, description: role.description || '', builtin: true })
  }
  for (const role of data.value.installed?.roles || []) {
    const prev = map.get(role.name) || {}
    map.set(role.name, { ...prev, name: role.name, title: role.display_name || role.name, description: role.description || prev.description || '', builtin: false })
  }
  return [...map.values()]
})
const filteredRoles = computed(() => {
  const q = roleQuery.value.trim().toLowerCase()
  if (!q) return roleOptions.value
  return roleOptions.value.filter((role) => `${role.title} ${role.name} ${role.description}`.toLowerCase().includes(q))
})
const rosterNames = computed(() => Array.from(new Set([form.lead, ...form.members].filter(Boolean))))
const rosterCount = computed(() => rosterNames.value.length)
const templates = computed(() => {
  if (!isTeam.value) return ROLE_TEMPLATES
  return (data.value.builtin_teams || []).map((team) => ({
    key: team.name,
    title: team.display_name || team.name,
    summary: team.description || '',
    payload: {
      display_name: team.display_name || team.name,
      description: team.description || '',
      category: team.category || 'other',
      lead: team.team?.leadRoleId || '',
      members: [...(team.team?.memberRoleIds || [])],
      process: team.team?.process || 'auto',
      team_instructions: team.team?.instructions || '',
      success_criteria: listToCsv(team.team?.successCriteria),
      duties: { ...(team.team?.duties || {}) }
    }
  }))
})
const selectedTemplate = computed(() => templates.value.find((item) => item.key === templateKey.value) || templates.value[0] || null)

function roleOf(name) {
  return roleOptions.value.find((role) => role.name === name) || { name, title: name, description: '' }
}
function roleTitle(role) {
  return role?.title || role?.name || ''
}
function newToken() {
  return Math.random().toString(36).slice(2, 7)
}
function slugify(text) {
  return String(text || '').toLowerCase().trim().replace(/[^a-z0-9]+/g, '-').replace(/^-+|-+$/g, '').slice(0, 40)
}
function suggestName(text) {
  return slugify(text) || `${isTeam.value ? 'team' : 'agent'}-${autoToken}`
}
function initial(text) {
  const s = String(text || '?').trim()
  return (s[0] || '?').toUpperCase()
}
function avatarStyle(name) {
  let h = 0
  for (const ch of String(name || 'x')) h = (h * 31 + ch.charCodeAt(0)) % 360
  return { background: `linear-gradient(135deg, hsl(${h} 70% 62%), hsl(${(h + 60) % 360} 72% 54%))` }
}
function listToCsv(value) {
  return Array.isArray(value) ? value.join(', ') : (value || '')
}
function csvToList(value) {
  return String(value || '').split(',').map((s) => s.trim()).filter(Boolean)
}
function isMember(name) {
  return form.members.includes(name)
}
function setLead(name) {
  form.lead = name
  if (!form.members.includes(name)) form.members.push(name)
}
function toggleMember(name) {
  const index = form.members.indexOf(name)
  if (index >= 0) form.members.splice(index, 1)
  else form.members.push(name)
}
function dutyOf(name) {
  return form.duties[name] || ''
}
function setDuty(name, value) {
  form.duties = { ...form.duties, [name]: value }
}

function resetForm() {
  autoToken = newToken()
  Object.assign(form, {
    name: '', display_name: '', description: '', category: 'other', tags: '', instructions: '',
    lead: '', members: [], model: '', skills: '', knowledge: '', tools: '', memory: false,
    effort: '', temperature: '', process: 'auto', team_instructions: '', success_criteria: '', duties: {}
  })
  roleQuery.value = ''
  nameTouched.value = false
}

async function load() {
  loading.value = true
  try {
    data.value = await api.roles({ market: false })
    if (isEdit.value) {
      const detail = await api.roleDetail(isTeam.value ? 'team' : 'role', editingName.value)
      form.name = detail.name
      form.display_name = detail.display_name || ''
      form.description = detail.description || ''
      form.category = detail.category || 'other'
      form.tags = listToCsv(detail.tags)
      form.instructions = detail.instructions || ''
      form.model = detail.model || ''
      form.skills = listToCsv(detail.skills)
      form.knowledge = listToCsv(detail.knowledge)
      form.tools = listToCsv(detail.tools)
      form.memory = !!detail.memory
      form.effort = detail.effort || ''
      form.temperature = detail.temperature ?? ''
      if (detail.team) {
        form.lead = detail.team.leadRoleId || ''
        form.members = [...(detail.team.memberRoleIds || [])]
        form.process = detail.team.process || 'auto'
        form.team_instructions = detail.team.instructions || ''
        form.duties = { ...(detail.team.duties || {}) }
        form.success_criteria = listToCsv(detail.team.successCriteria)
      }
      nameTouched.value = true
    } else if (isTeam.value && route.query.template) {
      const template = templates.value.find((item) => item.key === String(route.query.template))
      if (template) applyTemplate(template)
    }
  } catch (error) {
    toast(error.message, 'bad', 6000)
  } finally {
    loading.value = false
  }
}

function applyRoleTemplate(template) {
  const payload = template.payload
  Object.assign(form, {
    ...payload,
    name: form.name || suggestName(payload.display_name),
    tags: payload.tags || '',
    skills: payload.skills || '',
    knowledge: payload.knowledge || '',
    tools: payload.tools || '',
    memory: !!payload.memory,
    temperature: payload.temperature ?? ''
  })
}
function applyTeamTemplate(template) {
  const payload = template.payload
  Object.assign(form, {
    ...payload,
    name: form.name || suggestName(payload.display_name),
    members: [...(payload.members || [])],
    duties: { ...(payload.duties || {}) },
    success_criteria: payload.success_criteria || ''
  })
}
function applyTemplate(template) {
  if (!template) return
  if (isTeam.value) applyTeamTemplate(template)
  else applyRoleTemplate(template)
  templateOpen.value = false
}

function openTemplates() {
  templateKey.value = templates.value[0]?.key || ''
  templateOpen.value = true
}

function bodyFromForm() {
  const members = isTeam.value
    ? [...new Set([form.lead, ...form.members].map((s) => String(s || '').trim()).filter(Boolean))]
    : []
  const duties = {}
  if (isTeam.value) {
    for (const [name, duty] of Object.entries(form.duties || {})) {
      if (members.includes(name) && String(duty || '').trim()) duties[name] = String(duty).trim()
    }
  }
  const temperature = form.temperature === '' || form.temperature === null ? null : Number(form.temperature)
  const body = {
    type: isTeam.value ? 'team' : 'role',
    display_name: form.display_name.trim(),
    description: form.description.trim(),
    category: (form.category || '').trim() || 'other',
    tags: csvToList(form.tags),
    instructions: isTeam.value ? '' : form.instructions,
    model: form.model.trim(),
    skills: csvToList(form.skills),
    knowledge: csvToList(form.knowledge),
    tools: isTeam.value ? [] : csvToList(form.tools),
    memory: !!form.memory,
    effort: form.effort,
    temperature: Number.isFinite(temperature) ? temperature : null,
    lead: form.lead.trim(),
    members,
    process: isTeam.value ? (form.process || 'auto') : 'auto',
    team_instructions: isTeam.value ? form.team_instructions : '',
    success_criteria: isTeam.value ? csvToList(form.success_criteria) : [],
    duties
  }
  if (!isEdit.value) body.name = form.name.trim()
  return body
}

async function save() {
  if (!form.display_name.trim()) {
    toast(t('roles.needName', {}, '请填写显示名'), 'warn')
    return
  }
  if (!isEdit.value && !/^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$/.test(form.name.trim())) {
    toast(t('roles.needSlug', {}, '请填写合法标识（字母/数字/-/_）'), 'warn')
    return
  }
  if (isTeam.value) {
    if (!form.lead) {
      toast(t('roles.needLead', {}, '请为专家团选择一位团长'), 'warn')
      return
    }
    if (rosterCount.value < 2) {
      toast(t('roles.needMembers', {}, '专家团至少需要 2 位成员'), 'warn')
      return
    }
  }
  saving.value = true
  try {
    if (isEdit.value) await api.updateRole(isTeam.value ? 'team' : 'role', editingName.value, bodyFromForm())
    else await api.createRole(bodyFromForm())
    toast(t('roles.saved', {}, '已保存'), 'good')
    router.push(listPath.value)
  } catch (error) {
    toast(error.message, 'bad', 6000)
  } finally {
    saving.value = false
  }
}

function cancel() {
  router.push(listPath.value)
}

watch(
  () => form.display_name,
  (value) => {
    if (isEdit.value || nameTouched.value) return
    form.name = suggestName(value)
  }
)

onMounted(load)
</script>

<template>
  <div class="page editor-page">
    <header class="editor-head">
      <button type="button" class="back-btn" @click="cancel"><Icon name="chevron-left" :size="16" /> {{ t('common.back', {}, '返回') }}</button>
      <div class="editor-title">
        <h1>{{ isEdit ? t('roles.edit', {}, '编辑') : t('roles.create', {}, '新建') }}{{ kindLabel }}</h1>
        <p>{{ isTeam ? t('roles.teamEdHint', {}, '配置团长、成员职责与协作流程，让多位 AI 员工高效协作。') : t('roles.roleEdHint', {}, '配置人设、模型、技能与工具，让这个角色稳定地产出。') }}</p>
      </div>
      <div class="editor-actions">
        <button v-if="!isEdit" type="button" class="btn ghost" @click="openTemplates"><Icon name="book" :size="15" /> {{ t('roles.referenceTemplate', {}, '参考模板') }}</button>
        <button type="button" class="btn ghost" @click="cancel">{{ t('roles.cancel', {}, '取消') }}</button>
        <button type="button" class="btn primary" :disabled="saving || loading" @click="save"><Icon name="save" :size="15" /> {{ t('roles.save', {}, '保存') }}</button>
      </div>
    </header>

    <div v-if="loading" class="editor-loading">{{ t('roles.loading', {}, '加载中…') }}</div>
    <div v-else class="editor-grid" :class="{ single: !isTeam }">
      <section class="editor-main">
        <div class="card-block">
          <div class="block-title">{{ t('roles.basic', {}, '基本信息') }}</div>
          <div class="two">
            <label class="field">
              <span>{{ t('roles.fDisplay', {}, '显示名') }}</span>
              <input v-model="form.display_name" :placeholder="isTeam ? '产品交付专家团' : '后端评审官'" />
            </label>
            <label class="field">
              <span>{{ isEdit ? t('roles.fNameLocked', {}, '标识（不可修改）') : t('roles.fName', {}, '标识（字母/数字/-/_）') }}</span>
              <input v-model="form.name" :disabled="isEdit" placeholder="e.g. backend-reviewer" @input="nameTouched = true" />
            </label>
          </div>
          <label class="field">
            <span>{{ t('roles.fDesc', {}, '描述') }}</span>
            <textarea v-model="form.description" rows="2" :placeholder="isTeam ? '这个团队负责什么目标、如何协作' : '这个角色擅长什么、适合处理什么任务'" />
          </label>
          <div class="two">
            <label class="field">
              <span>{{ t('roles.fCategory', {}, '分类') }}</span>
              <input v-model="form.category" placeholder="02-Engineering" />
            </label>
            <label class="field">
              <span>{{ t('roles.fTags', {}, '标签（逗号分隔）') }}</span>
              <input v-model="form.tags" placeholder="code, review" />
            </label>
          </div>
        </div>

        <div v-if="!isTeam" class="card-block">
          <div class="block-title">{{ t('roles.runtime', {}, '运行参数') }}</div>
          <div class="two">
            <label class="field">
              <span>{{ t('roles.fModel', {}, '模型（provider:model，可留空）') }}</span>
              <input v-model="form.model" placeholder="openai:gpt-4o" />
            </label>
            <label class="field">
              <span>{{ t('roles.fEffort', {}, '推理强度') }}</span>
              <select v-model="form.effort">
                <option value="">{{ t('roles.effortDefault', {}, '默认') }}</option>
                <option value="low">{{ t('roles.effortLow', {}, '低') }}</option>
                <option value="medium">{{ t('roles.effortMedium', {}, '中') }}</option>
                <option value="high">{{ t('roles.effortHigh', {}, '高') }}</option>
              </select>
            </label>
          </div>
          <div class="two">
            <label class="field">
              <span>{{ t('roles.fSkills', {}, '技能（逗号分隔）') }}</span>
              <input v-model="form.skills" placeholder="research, writing" />
            </label>
            <label class="field">
              <span>{{ t('roles.fKnowledge', {}, '知识库（逗号分隔）') }}</span>
              <input v-model="form.knowledge" placeholder="kb-1" />
            </label>
          </div>
          <label class="field">
            <span>{{ t('roles.fTools', {}, '工具白名单（逗号分隔，留空用安全默认）') }}</span>
            <input v-model="form.tools" placeholder="read_file, grep, web_fetch" />
          </label>
          <div class="two">
            <label class="field">
              <span>{{ t('roles.fTemperature', {}, '温度') }}</span>
              <input v-model="form.temperature" type="number" step="0.1" min="0" max="2" placeholder="0.7" />
            </label>
            <label class="check-field">
              <input v-model="form.memory" type="checkbox" />
              <span>{{ t('roles.fMemory', {}, '开启角色记忆') }}</span>
            </label>
          </div>
          <label class="field">
            <span>{{ t('roles.fPrompt', {}, '提示词 / 人设') }}</span>
            <textarea v-model="form.instructions" rows="10" placeholder="你是……，工作流程是……" />
          </label>
        </div>

        <div v-else class="card-block">
          <div class="block-title">{{ t('roles.teamRuntime', {}, '协作配置') }}</div>
          <div class="two">
            <label class="field">
              <span>{{ t('roles.fProcess', {}, '流程策略') }}</span>
              <select v-model="form.process">
                <option v-for="option in PROCESS_OPTIONS" :key="option" :value="option">{{ option }}</option>
              </select>
            </label>
            <label class="field">
              <span>{{ t('roles.fSuccess', {}, '成功标准（逗号分隔）') }}</span>
              <input v-model="form.success_criteria" placeholder="有结论, 有引用" />
            </label>
          </div>
          <label class="field">
            <span>{{ t('roles.fTeamPrompt', {}, '团队宪章 / 协作说明') }}</span>
            <textarea v-model="form.team_instructions" rows="3" placeholder="团队目标、协作规范、交付标准" />
          </label>
          <div class="field">
            <div class="field-head">
              <span>{{ t('roles.roster', {}, '团队成员') }}</span>
              <span class="field-hint">{{ t('roles.rosterHint', {}, '点星标设为团长，勾选加入成员') }}</span>
            </div>
            <div class="picker-search">
              <Icon name="search" :size="14" />
              <input v-model="roleQuery" :placeholder="t('roles.searchRole', {}, '搜索角色…')" />
              <span class="picker-count">{{ rosterCount }} / {{ roleOptions.length }}</span>
            </div>
            <div class="picker-list">
              <div
                v-for="role in filteredRoles"
                :key="role.name"
                class="picker-row"
                :class="{ lead: form.lead === role.name, member: isMember(role.name) }"
              >
                <span class="avatar sm" :style="avatarStyle(role.name)">{{ initial(roleTitle(role)) }}</span>
                <div class="picker-copy">
                  <div class="picker-title">
                    <b>{{ roleTitle(role) }}</b>
                    <span v-if="role.builtin" class="tag tag-builtin mini-tag">{{ t('roles.builtinTag', {}, '内置') }}</span>
                    <span v-if="form.lead === role.name" class="tag tag-default mini-tag">{{ t('roles.leadBadge', {}, '团长') }}</span>
                  </div>
                  <span class="picker-desc clamp1">{{ role.description || role.name }}</span>
                  <input
                    v-if="isMember(role.name)"
                    class="duty-input"
                    :value="dutyOf(role.name)"
                    :placeholder="t('roles.dutyPh', {}, '在团队中的职责（可选）')"
                    @input="setDuty(role.name, $event.target.value)"
                  />
                </div>
                <button type="button" class="pick-btn lead-btn" :class="{ on: form.lead === role.name }" :title="t('roles.setLead', {}, '设为团长')" @click="setLead(role.name)">
                  <Icon name="star" :size="15" />
                </button>
                <button type="button" class="pick-btn check-btn" :class="{ on: isMember(role.name) }" :title="t('roles.toggleMember', {}, '加入 / 移出成员')" @click="toggleMember(role.name)">
                  <Icon :name="isMember(role.name) ? 'check' : 'plus'" :size="14" />
                </button>
              </div>
              <div v-if="!filteredRoles.length" class="picker-empty">{{ t('roles.noRoleMatch', {}, '没有匹配的角色') }}</div>
            </div>
          </div>
        </div>
      </section>

      <aside class="editor-side">
        <div class="side-label">{{ t('roles.preview', {}, '实时预览') }}</div>
        <div class="preview-card">
          <div class="card-head">
            <span class="avatar" :style="avatarStyle(form.name || form.display_name)">{{ initial(form.display_name || '?') }}</span>
            <div class="card-id">
              <div class="name-row"><b>{{ form.display_name || t('roles.untitled', {}, '未命名') }}</b></div>
              <span class="id">{{ form.name || (isTeam ? 'team-name' : 'role-name') }}</span>
            </div>
          </div>
          <p class="desc clamp3">{{ form.description || t('roles.previewDesc', {}, '填写描述，让人一眼看懂它的定位。') }}</p>
          <div class="preview-tags">
            <span class="tag">{{ form.category || 'other' }}</span>
            <span v-if="isTeam" class="tag">{{ rosterCount }} {{ t('roles.membersShort', {}, '成员') }}</span>
            <span v-else-if="form.model" class="tag mono-tag">{{ form.model }}</span>
            <span v-else-if="form.effort" class="tag">effort: {{ form.effort }}</span>
          </div>
          <div v-if="isTeam" class="preview-roster">
            <div v-if="form.lead" class="preview-role">
              <span class="avatar xs" :style="avatarStyle(form.lead)">{{ initial(roleTitle(roleOf(form.lead))) }}</span>
              <div class="preview-role-copy">
                <b>{{ roleTitle(roleOf(form.lead)) }}</b>
                <span>{{ t('roles.lead', {}, '团长') }}</span>
              </div>
            </div>
            <div v-for="name in form.members.filter((n) => n !== form.lead)" :key="name" class="preview-role">
              <span class="avatar xs" :style="avatarStyle(name)">{{ initial(roleTitle(roleOf(name))) }}</span>
              <div class="preview-role-copy">
                <b>{{ roleTitle(roleOf(name)) }}</b>
                <span>{{ dutyOf(name) || t('roles.member', {}, '成员') }}</span>
              </div>
            </div>
            <p v-if="!rosterCount" class="preview-empty">{{ t('roles.noRoster', {}, '还没有选择成员') }}</p>
          </div>
          <div v-else class="preview-tags">
            <span v-for="skill in csvToList(form.skills)" :key="skill" class="tag">#{{ skill }}</span>
          </div>
        </div>
      </aside>
    </div>

    <div v-if="templateOpen" class="overlay" @click.self="templateOpen = false">
      <div class="modal template-modal">
        <div class="modal-head">
          <h3><span class="dot-ico"><Icon name="book" :size="15" /></span>{{ t('roles.referenceTemplate', {}, '参考模板') }}</h3>
          <button type="button" class="icon-x" @click="templateOpen = false"><Icon name="close" :size="16" /></button>
        </div>
        <div class="template-body">
          <div class="template-list">
            <button
              v-for="template in templates"
              :key="template.key"
              type="button"
              class="template-item"
              :class="{ active: selectedTemplate?.key === template.key }"
              @click="templateKey = template.key"
            >
              <span class="avatar xs" :style="avatarStyle(template.key)">{{ initial(template.title) }}</span>
              <span class="template-item-copy">
                <b>{{ template.title }}</b>
                <span>{{ template.summary }}</span>
              </span>
            </button>
          </div>
          <div v-if="selectedTemplate" class="template-preview">
            <div class="name-row"><b>{{ selectedTemplate.title }}</b></div>
            <p class="desc">{{ selectedTemplate.summary }}</p>
            <div class="preview-tags">
              <span v-if="selectedTemplate.payload.category" class="tag">{{ selectedTemplate.payload.category }}</span>
              <span v-if="selectedTemplate.payload.model" class="tag mono-tag">{{ selectedTemplate.payload.model }}</span>
              <span v-if="selectedTemplate.payload.effort" class="tag">effort: {{ selectedTemplate.payload.effort }}</span>
              <span v-if="selectedTemplate.payload.process" class="tag">process: {{ selectedTemplate.payload.process }}</span>
              <span v-if="selectedTemplate.payload.temperature" class="tag">temp: {{ selectedTemplate.payload.temperature }}</span>
            </div>
            <template v-if="isTeam">
              <div class="preview-line"><span>{{ t('roles.lead', {}, '团长') }}</span><b>{{ roleTitle(roleOf(selectedTemplate.payload.lead)) }}</b></div>
              <div class="preview-line"><span>{{ t('roles.members', {}, '成员') }}</span><b>{{ (selectedTemplate.payload.members || []).join('、') }}</b></div>
            </template>
            <template v-else>
              <div class="preview-line"><span>{{ t('roles.fSkills', {}, '技能') }}</span><b>{{ selectedTemplate.payload.skills || '—' }}</b></div>
              <div class="preview-line"><span>{{ t('roles.fTools', {}, '工具') }}</span><b>{{ selectedTemplate.payload.tools || '—' }}</b></div>
            </template>
            <div class="preview-prompt">{{ isTeam ? selectedTemplate.payload.team_instructions : selectedTemplate.payload.instructions }}</div>
          </div>
        </div>
        <div class="modal-foot">
          <button type="button" class="btn ghost" @click="templateOpen = false">{{ t('roles.cancel', {}, '取消') }}</button>
          <button type="button" class="btn primary" @click="applyTemplate(selectedTemplate)"><Icon name="check" :size="14" /> {{ t('roles.useTemplateApply', {}, '套用此模板') }}</button>
        </div>
      </div>
    </div>
  </div>
</template>

<style scoped>
.editor-page { padding: 24px 26px 60px; }
.editor-head { display: flex; align-items: flex-start; gap: 14px; margin-bottom: 18px; flex-wrap: wrap; }
.back-btn { display: inline-flex; align-items: center; gap: 4px; border: 1px solid var(--line); background: var(--surface-2); color: var(--muted); border-radius: 9px; padding: 8px 12px; cursor: pointer; font-size: 13px; }
.back-btn:hover { color: var(--brand); border-color: var(--brand-line); }
.editor-title { flex: 1; min-width: 200px; }
.editor-title h1 { margin: 0 0 4px; font-size: 22px; letter-spacing: .2px; }
.editor-title p { margin: 0; color: var(--muted); font-size: 13px; }
.editor-actions { display: flex; gap: 8px; flex-wrap: wrap; }
.editor-loading { padding: 40px; text-align: center; color: var(--muted); }
.editor-grid { display: grid; grid-template-columns: minmax(0, 1fr) 320px; gap: 18px; align-items: start; }
.editor-grid.single { grid-template-columns: minmax(0, 1fr); }
.editor-main { display: flex; flex-direction: column; gap: 14px; min-width: 0; }
.card-block { padding: 18px; border: 1px solid var(--line); border-radius: 16px; background: var(--surface); box-shadow: var(--shadow-card); }
.block-title { font-size: 13px; font-weight: 650; margin-bottom: 14px; }
.editor-side { position: sticky; top: 16px; display: flex; flex-direction: column; gap: 8px; }
.side-label { font-size: 12px; color: var(--muted); font-weight: 600; }
.preview-card { display: flex; flex-direction: column; gap: 10px; padding: 14px; border: 1px solid var(--brand-line); border-radius: 14px; background: linear-gradient(180deg, var(--brand-soft, transparent), transparent 65%), var(--surface); }
.preview-tags { display: flex; flex-wrap: wrap; gap: 6px; }
.preview-roster { display: flex; flex-direction: column; gap: 6px; }
.preview-role { display: flex; align-items: center; gap: 8px; }
.preview-role-copy { min-width: 0; display: flex; flex-direction: column; }
.preview-role-copy b { font-size: 12px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.preview-role-copy span { font-size: 10px; color: var(--muted); }
.preview-empty { margin: 2px 0; font-size: 11.5px; color: var(--muted); }
.field { display: block; margin-bottom: 14px; }
.field > span, .field-head > span:first-child { display: block; font-size: 12px; color: var(--muted); margin-bottom: 6px; }
.field-head { display: flex; align-items: baseline; justify-content: space-between; gap: 10px; margin-bottom: 6px; }
.field-hint { font-size: 11px; color: var(--faint, var(--muted)); }
.field input, .field textarea, .field select { width: 100%; background: var(--surface-2); border: 1px solid var(--line); color: var(--ink); padding: 10px 12px; border-radius: 8px; font-size: 13.5px; font-family: inherit; transition: .15s; }
.field input:focus, .field textarea:focus, .field select:focus { outline: none; border-color: var(--brand); box-shadow: 0 0 0 3px var(--brand-soft); }
.field input:disabled { opacity: .6; }
.field textarea { resize: vertical; }
.check-field { display: flex; align-items: center; gap: 8px; align-self: end; margin-bottom: 14px; font-size: 13px; color: var(--ink); }
.check-field input { width: auto; }
.two { display: grid; grid-template-columns: 1fr 1fr; gap: 12px; }
.picker-search { display: flex; align-items: center; gap: 8px; padding: 8px 12px; border: 1px solid var(--line); border-radius: 8px; background: var(--surface-2); color: var(--muted); margin-bottom: 8px; }
.picker-search input { flex: 1; border: none; background: transparent; color: var(--ink); font-size: 13px; outline: none; }
.picker-count { font-size: 11px; color: var(--muted); flex: 0 0 auto; }
.picker-list { display: flex; flex-direction: column; gap: 6px; max-height: 340px; overflow: auto; padding: 2px; }
.picker-row { display: flex; align-items: center; gap: 10px; padding: 8px 10px; border: 1px solid var(--line); border-radius: 11px; background: var(--surface); transition: .16s; }
.picker-row.member { border-color: color-mix(in srgb, var(--brand) 26%, var(--line)); background: color-mix(in srgb, var(--brand-soft) 40%, var(--surface)); }
.picker-row.lead { border-color: var(--brand); box-shadow: 0 0 0 2px var(--brand-soft); }
.picker-copy { flex: 1; min-width: 0; display: flex; flex-direction: column; gap: 2px; }
.picker-title { display: flex; align-items: center; gap: 6px; flex-wrap: wrap; }
.picker-title b { font-size: 13px; }
.picker-desc { font-size: 11px; color: var(--muted); }
.duty-input { margin-top: 4px; width: 100%; border: 1px solid var(--line); background: var(--surface-2); color: var(--ink); border-radius: 8px; padding: 5px 8px; font-size: 11.5px; font-family: inherit; }
.duty-input:focus { outline: none; border-color: var(--brand); }
.pick-btn { width: 30px; height: 30px; flex: 0 0 30px; display: grid; place-items: center; border: 1px solid var(--line); border-radius: 8px; background: var(--surface-2); color: var(--muted); cursor: pointer; transition: .16s; }
.pick-btn:hover { border-color: var(--brand-line); color: var(--brand); }
.lead-btn.on { border-color: transparent; background: var(--brand-gradient-vivid, var(--brand)); color: #fff; }
.check-btn.on { border-color: transparent; background: var(--brand-soft); color: var(--brand); }
.picker-empty { padding: 18px; text-align: center; color: var(--muted); font-size: 12.5px; }
.avatar { width: 42px; height: 42px; border-radius: 12px; display: grid; place-items: center; color: #fff; font-weight: 700; font-size: 18px; flex-shrink: 0; }
.avatar.sm { width: 34px; height: 34px; border-radius: 10px; font-size: 14px; }
.avatar.xs { width: 24px; height: 24px; border-radius: 7px; font-size: 11px; }
.card-head { display: flex; align-items: center; gap: 12px; }
.card-id { flex: 1; min-width: 0; }
.name-row { display: flex; align-items: center; gap: 7px; flex-wrap: wrap; }
.name-row b { font-size: 14px; }
.id { color: var(--muted); font-size: 11.5px; font-family: ui-monospace, monospace; }
.desc { margin: 0; color: var(--muted); font-size: 12.5px; line-height: 1.55; }
.clamp1 { display: -webkit-box; -webkit-line-clamp: 1; -webkit-box-orient: vertical; overflow: hidden; }
.clamp3 { display: -webkit-box; -webkit-line-clamp: 3; -webkit-box-orient: vertical; overflow: hidden; }
.tag { font-size: 11px; padding: 2px 9px; border-radius: 999px; border: 1px solid var(--line); color: var(--muted); }
.tag-builtin { border-color: var(--brand-line); color: var(--brand); }
.tag-default { border: none; background: var(--brand-gradient-vivid, var(--brand)); color: #fff; }
.mini-tag { font-size: 9.5px; padding: 1px 6px; }
.mono-tag { font-family: ui-monospace, monospace; font-size: 10.5px; }
.btn { display: inline-flex; align-items: center; justify-content: center; gap: 6px; border: 1px solid var(--line); background: var(--surface-2); color: var(--ink); padding: 8px 14px; border-radius: 8px; cursor: pointer; font-size: 13px; font-weight: 550; transition: .16s; white-space: nowrap; }
.btn:hover:not(:disabled) { border-color: var(--brand-line); color: var(--brand); }
.btn.primary { background: var(--brand-gradient, var(--brand)); border-color: transparent; color: #fff; }
.btn.ghost { background: transparent; }
.btn:disabled { opacity: .5; cursor: default; }
.overlay { position: fixed; inset: 0; background: rgba(0,0,0,.55); backdrop-filter: blur(3px); display: grid; place-items: center; z-index: 80; padding: 16px; }
.modal { width: min(860px, 100%); max-height: 90vh; display: flex; flex-direction: column; background: var(--surface); border: 1px solid var(--line); border-radius: 20px; box-shadow: var(--shadow-soft); overflow: hidden; }
.modal-head { display: flex; align-items: center; justify-content: space-between; padding: 16px 20px; border-bottom: 1px solid var(--line); }
.modal-head h3 { margin: 0; font-size: 15px; display: flex; align-items: center; gap: 9px; }
.dot-ico { display: inline-grid; place-items: center; width: 26px; height: 26px; border-radius: 8px; background: var(--brand-soft); color: var(--brand); }
.icon-x { border: none; background: transparent; color: var(--muted); cursor: pointer; width: 30px; height: 30px; border-radius: 8px; display: grid; place-items: center; }
.icon-x:hover { background: var(--surface-2); color: var(--ink); }
.template-body { display: grid; grid-template-columns: 260px minmax(0, 1fr); gap: 0; min-height: 320px; overflow: hidden; }
.template-list { display: flex; flex-direction: column; gap: 6px; padding: 14px; border-right: 1px solid var(--line); overflow: auto; }
.template-item { display: flex; align-items: flex-start; gap: 9px; padding: 9px 10px; border: 1px solid var(--line); border-radius: 11px; background: var(--surface); text-align: left; cursor: pointer; }
.template-item.active { border-color: var(--brand-line); background: var(--brand-soft); }
.template-item-copy { display: flex; flex-direction: column; gap: 2px; min-width: 0; }
.template-item-copy b { font-size: 12.5px; }
.template-item-copy span { font-size: 11px; color: var(--muted); line-height: 1.4; }
.template-preview { padding: 18px 20px; overflow: auto; display: flex; flex-direction: column; gap: 9px; }
.preview-line { display: flex; justify-content: space-between; gap: 10px; font-size: 12px; border-bottom: 1px dashed var(--line); padding-bottom: 6px; }
.preview-line span { color: var(--muted); }
.preview-prompt { white-space: pre-wrap; font-size: 12.5px; line-height: 1.65; color: var(--ink-2, var(--ink)); background: var(--surface-2); border: 1px solid var(--line); border-radius: 10px; padding: 10px 12px; max-height: 220px; overflow: auto; }
.modal-foot { display: flex; justify-content: flex-end; gap: 10px; padding: 14px 20px; border-top: 1px solid var(--line); background: var(--surface-2); }
@media (max-width: 900px) {
  .editor-grid { grid-template-columns: 1fr; }
  .editor-side { position: static; }
  .preview-card { order: -1; }
  .template-body { grid-template-columns: 1fr; }
  .template-list { border-right: none; border-bottom: 1px solid var(--line); max-height: 180px; }
}
@media (max-width: 640px) {
  .editor-page { padding: 16px 14px 60px; }
  .editor-head { flex-direction: column; }
  .editor-actions { width: 100%; }
  .editor-actions .btn { flex: 1; }
  .two { grid-template-columns: 1fr; }
}
</style>
