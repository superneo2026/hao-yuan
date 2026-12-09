<script setup>
import { computed, onMounted, reactive, ref, watch } from 'vue'
import { api } from '../api/client'
import { toast } from '../stores/app'
import { t } from '../i18n'
import Icon from '../components/Icon.vue'

const tab = ref('roles')
const data = ref({ center_url: '', default: '', builtin: [], installed: { roles: [], teams: [] }, market: { roles: [], teams: [] } })
const busy = ref('')
const loading = ref(false)

const type = computed(() => (tab.value === 'roles' ? 'role' : 'team'))
const installed = computed(() => data.value.installed[tab.value] || [])
const market = computed(() => data.value.market[tab.value] || [])
const builtin = computed(() => (tab.value === 'roles' ? data.value.builtin || [] : []))
const builtinTeams = computed(() => (tab.value === 'teams' ? data.value.builtin_teams || [] : []))
const installedNames = computed(() => new Set(installed.value.map((item) => item.name)))
function nameOf(pool, name) {
  const found = (pool || []).find((entry) => entry.name === name)
  return found ? found.display_name || found.title || name : name
}
const defaultRoleLabel = computed(() => nameOf([...(data.value.builtin || []), ...(data.value.installed.roles || [])], data.value.default || ''))
const selectedTeams = computed(() => (Array.isArray(data.value.selected_teams) ? data.value.selected_teams : []))
const selectedTeamSet = computed(() => new Set(selectedTeams.value))
const selectedTeamsLabel = computed(() => (selectedTeams.value.length ? `${selectedTeams.value.length} ${t('roles.items', {}, '项')}` : t('roles.selectedAll', {}, '全部')))
function isTeamSelected(name) {
  return selectedTeamSet.value.has(name)
}
function isDefault(kind, name) {
  return kind === 'team' ? data.value.default_team === name : data.value.default === name
}
const isRoles = computed(() => tab.value === 'roles')

const CATEGORIES = [
  '01-General', '02-Engineering', '03-Design', '04-DataAI', '05-Marketing',
  '06-ContentCreative', '07-Sales', '08-Support', '09-Finance', '10-ProjectQuality', 'other'
]
const CATEGORY_LABELS = {
  '01-General': '通用', '02-Engineering': '工程研发', '03-Design': '设计', '04-DataAI': '数据 / AI',
  '05-Marketing': '市场增长', '06-ContentCreative': '内容创作', '07-Sales': '销售', '08-Support': '客户支持',
  '09-Finance': '财务法务', '10-ProjectQuality': '项目与质量', other: '其他'
}
function categoryLabel(value) {
  if (!value) return CATEGORY_LABELS.other
  if (CATEGORY_LABELS[value]) return CATEGORY_LABELS[value]
  const match = Object.keys(CATEGORY_LABELS).find((key) => key.split('-').pop().toLowerCase() === String(value).toLowerCase())
    || Object.keys(CATEGORY_LABELS).find((key) => key.toLowerCase() === String(value).toLowerCase())
  return match ? CATEGORY_LABELS[match] : value
}

/* 角色库：内置角色 + 已安装角色，用于专家团编排 */
const roleOptions = computed(() => {
  const map = new Map()
  for (const role of data.value.builtin || []) {
    map.set(role.name, {
      name: role.name,
      title: role.title || role.name,
      description: role.description || '',
      kind: role.kind || 'core',
      builtin: true
    })
  }
  for (const role of data.value.installed.roles || []) {
    const prev = map.get(role.name) || {}
    map.set(role.name, {
      ...prev,
      name: role.name,
      title: role.display_name || role.name,
      description: role.description || prev.description || '',
      builtin: false
    })
  }
  return [...map.values()]
})
function roleOf(name) {
  return roleOptions.value.find((role) => role.name === name) || { name, title: name, description: '', builtin: true }
}
function roleTitle(role) {
  return role?.title || role?.display_name || role?.name || ''
}
function roleDesc(role) {
  return role?.description || ''
}
function teamLead(team) {
  const id = team?.team?.leadRoleId || team?.team?.leadAgent || ''
  return id ? roleOf(id) : null
}
function teamMembers(team) {
  const list = team?.team?.memberRoleIds || team?.team?.memberAgents || []
  return (Array.isArray(list) ? list : []).map(roleOf)
}

const formOpen = ref(false)
const formMode = ref('create')
const editing = ref('')
const nameTouched = ref(false)
const autoToken = ref('')
const roleQuery = ref('')
const confirmOpen = ref(false)
const pendingDelete = ref(null)
const pendingName = computed(() => (pendingDelete.value ? pendingDelete.value.display_name || pendingDelete.value.name : ''))
const form = reactive({ name: '', display_name: '', description: '', category: 'other', tags: '', instructions: '', lead: '', members: [] })

const filteredRoles = computed(() => {
  const q = roleQuery.value.trim().toLowerCase()
  if (!q) return roleOptions.value
  return roleOptions.value.filter((role) =>
    `${roleTitle(role)} ${role.name} ${roleDesc(role)}`.toLowerCase().includes(q)
  )
})
const rosterNames = computed(() => Array.from(new Set([form.lead, ...form.members].filter(Boolean))))
const rosterCount = computed(() => rosterNames.value.length)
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

function slugify(text) {
  return String(text || '').toLowerCase().trim()
    .replace(/[^a-z0-9]+/g, '-')
    .replace(/^-+|-+$/g, '')
    .slice(0, 40)
}
function newToken() {
  return Math.random().toString(36).slice(2, 7)
}
function suggestName(text) {
  const slug = slugify(text)
  if (slug) return slug
  return `${isRoles.value ? 'agent' : 'team'}-${autoToken.value || newToken()}`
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

async function load() {
  loading.value = true
  try {
    data.value = await api.roles()
  } catch (error) {
    toast(error.message, 'bad', 6000)
  } finally {
    loading.value = false
  }
}

async function install(item) {
  busy.value = item.name
  try {
    await api.installRole({ type: type.value, name: item.name, center_url: data.value.center_url })
    toast(t('roles.installOk', { name: item.display_name || item.name }, '已安装：{name}'), 'good')
    await load()
  } catch (error) {
    toast(error.message, 'bad', 6000)
  } finally {
    busy.value = ''
  }
}

async function uninstall(item) {
  busy.value = item.name
  try {
    await api.uninstallRole(type.value, item.name)
    toast(t('roles.uninstallOk', { name: item.name }, '已删除：{name}'), 'good')
    await load()
  } catch (error) {
    toast(error.message, 'bad', 6000)
  } finally {
    busy.value = ''
  }
}

function askDelete(item) {
  pendingDelete.value = item
  confirmOpen.value = true
}
async function confirmDelete() {
  const item = pendingDelete.value
  confirmOpen.value = false
  pendingDelete.value = null
  if (item) await uninstall(item)
}

async function publish(item) {
  busy.value = item.name
  try {
    const res = await api.publishRole(type.value, item.name)
    toast(res?.message || t('roles.publishOk', {}, '已提交审核'), 'good', 5000)
  } catch (error) {
    toast(error.message, 'bad', 6000)
  } finally {
    busy.value = ''
  }
}

async function makeDefault(item, kind) {
  busy.value = item.name
  try {
    await api.setDefaultExecutor(`${kind}:${item.name}`)
    toast(t('roles.defaultOk', { name: item.display_name || item.name }, '已设为默认：{name}'), 'good')
    await load()
  } catch (error) {
    toast(error.message, 'bad', 6000)
  } finally {
    busy.value = ''
  }
}
async function resetDefault() {
  try {
    await api.setDefaultExecutor('')
    toast(t('roles.defaultReset', {}, '已恢复系统默认角色'), 'good')
    await load()
  } catch (error) {
    toast(error.message, 'bad', 6000)
  }
}

async function toggleTeam(name) {
  busy.value = name
  try {
    const next = new Set(selectedTeams.value)
    if (next.has(name)) next.delete(name)
    else next.add(name)
    const res = await api.setSelectedTeams([...next])
    data.value.selected_teams = Array.isArray(res?.teams) ? res.teams : [...next]
    toast(t('roles.selectedSaved', {}, '已更新选用专家团'), 'good', 2400)
  } catch (error) {
    toast(error.message, 'bad', 6000)
  } finally {
    busy.value = ''
  }
}

async function clearSelectedTeams() {
  try {
    const res = await api.setSelectedTeams([])
    data.value.selected_teams = Array.isArray(res?.teams) ? res.teams : []
    toast(t('roles.selectedCleared', {}, '已清空选用专家团'), 'good', 2400)
  } catch (error) {
    toast(error.message, 'bad', 6000)
  }
}

async function clone(item) {
  busy.value = item.name
  try {
    await api.cloneRole(item.name)
    toast(t('roles.cloneOk', {}, '已复制为我的角色'), 'good')
    await load()
  } catch (error) {
    toast(error.message, 'bad', 6000)
  } finally {
    busy.value = ''
  }
}

/* 详情查看 */
const detailOpen = ref(false)
const detail = ref(null)
const detailType = ref('team')
const detailSource = ref('builtin')
const detailLead = computed(() => {
  if (!detail.value || detailType.value !== 'team') return null
  if (detail.value.roster?.lead) return detail.value.roster.lead
  return teamLead(detail.value)
})
const detailMembers = computed(() => {
  if (!detail.value || detailType.value !== 'team') return []
  if (Array.isArray(detail.value.roster?.members) && detail.value.roster.members.length) return detail.value.roster.members
  return teamMembers(detail.value)
})
const detailTags = computed(() => (Array.isArray(detail.value?.tags) ? detail.value.tags : []))
const detailTools = computed(() => (Array.isArray(detail.value?.tools) ? detail.value.tools : []))

async function openDetail(item, rtype, source) {
  detailType.value = rtype
  detailSource.value = source
  detail.value = { ...item, builtin: source === 'builtin' || !!item.builtin }
  detailOpen.value = true
  try {
    const fresh = await api.roleDetail(rtype, item.name)
    detail.value = { ...detail.value, ...fresh }
  } catch {
    /* 详情接口不可用时回退到列表数据 */
  }
}

function useAsTemplate(item) {
  detailOpen.value = false
  resetForm()
  formMode.value = 'create'
  editing.value = ''
  tab.value = 'teams'
  form.display_name = item.display_name || item.name
  form.description = item.description || ''
  form.category = item.category || '02-Engineering'
  form.lead = item.team?.leadRoleId || ''
  form.members = [...(item.team?.memberRoleIds || [])]
  form.name = suggestName(form.display_name)
  nameTouched.value = false
  formOpen.value = true
}

function resetForm() {
  autoToken.value = newToken()
  Object.assign(form, { name: '', display_name: '', description: '', category: 'other', tags: '', instructions: '', lead: '', members: [] })
  roleQuery.value = ''
  nameTouched.value = false
}
function openCreate() {
  resetForm()
  formMode.value = 'create'
  editing.value = ''
  formOpen.value = true
}
async function openEdit(item) {
  try {
    const d = await api.roleDetail(type.value, item.name)
    resetForm()
    formMode.value = 'edit'
    editing.value = item.name
    form.name = d.name
    form.display_name = d.display_name || ''
    form.description = d.description || ''
    form.category = d.category || 'other'
    form.tags = Array.isArray(d.tags) ? d.tags.join(', ') : ''
    form.instructions = d.instructions || ''
    if (d.team) {
      form.lead = d.team.leadRoleId || d.team.leadAgent || ''
      form.members = [...(d.team.memberRoleIds || d.team.memberAgents || [])]
    }
    formOpen.value = true
  } catch (error) {
    toast(error.message, 'bad', 6000)
  }
}
function bodyFromForm() {
  const members = isRoles.value ? [] : [...new Set([form.lead, ...form.members].map((s) => String(s || '').trim()).filter(Boolean))]
  const body = {
    type: type.value,
    display_name: form.display_name.trim(),
    description: form.description.trim(),
    category: (form.category || '').trim() || 'other',
    tags: form.tags.split(',').map((s) => s.trim()).filter(Boolean),
    instructions: form.instructions,
    lead: form.lead.trim(),
    members
  }
  if (formMode.value === 'create') body.name = form.name.trim()
  return body
}
async function saveForm() {
  if (!form.display_name.trim()) {
    toast(t('roles.needName', {}, '请填写显示名'), 'warn')
    return
  }
  if (formMode.value === 'create' && !/^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$/.test(form.name.trim())) {
    toast(t('roles.needSlug', {}, '请填写合法标识（字母/数字/-/_）'), 'warn')
    return
  }
  if (!isRoles.value) {
    if (!form.lead) {
      toast(t('roles.needLead', {}, '请为专家团选择一位团长'), 'warn')
      return
    }
    if (rosterCount.value < 2) {
      toast(t('roles.needMembers', {}, '专家团至少需要 2 位成员'), 'warn')
      return
    }
  }
  try {
    if (formMode.value === 'create') {
      await api.createRole(bodyFromForm())
    } else {
      await api.updateRole(type.value, editing.value, bodyFromForm())
    }
    toast(t('roles.saved', {}, '已保存'), 'good')
    formOpen.value = false
    await load()
  } catch (error) {
    toast(error.message, 'bad', 6000)
  }
}

watch(
  () => form.display_name,
  (value) => {
    if (formMode.value !== 'create' || nameTouched.value) return
    form.name = suggestName(value)
  }
)

onMounted(load)
</script>

<template>
  <div class="page roles">
    <!-- Hero -->
    <header class="hero">
      <div class="hero-glow" aria-hidden="true"></div>
      <div class="hero-main">
        <h1>{{ t('roles.title', {}, '角色中心') }}</h1>
        <p>{{ t('roles.subtitle', {}, '内置角色只读可复制；自建角色可增删改；可设置默认角色。') }}</p>
        <div class="defaults">
          <div class="def-row">
            <Icon name="user" :size="13" class="def-ico" />
            <span class="def-k">{{ t('roles.defaultRole', {}, '默认角色') }}</span>
            <b class="def-v">{{ defaultRoleLabel }}</b>
            <button type="button" class="def-reset" @click="resetDefault">{{ t('roles.resetAuto', {}, '恢复默认') }}</button>
          </div>
          <div class="def-row">
            <Icon name="layers" :size="13" class="def-ico" />
            <span class="def-k">{{ t('roles.selectedTeams', {}, '已选专家团') }}</span>
            <b class="def-v">{{ selectedTeamsLabel }}</b>
            <button v-if="selectedTeams.length" type="button" class="def-reset" @click="clearSelectedTeams">{{ t('roles.clearSelected', {}, '清空') }}</button>
          </div>
        </div>
      </div>
      <div class="hero-actions">
        <button class="btn primary" @click="openCreate"><Icon name="plus" :size="15" /> {{ t('roles.create', {}, '新建') }}</button>
        <button class="btn ghost" :disabled="loading" @click="load"><Icon name="refresh" :size="15" /> {{ t('roles.refresh', {}, '刷新') }}</button>
      </div>
    </header>

    <!-- Tabs -->
    <div class="segmented" role="tablist">
      <button :class="{ active: tab === 'roles' }" @click="tab = 'roles'"><Icon name="user" :size="15" /> {{ t('roles.tabRoles', {}, '角色') }}</button>
      <button :class="{ active: tab === 'teams' }" @click="tab = 'teams'"><Icon name="layers" :size="15" /> {{ t('roles.tabTeams', {}, '专家团') }}</button>
    </div>

    <!-- 系统内置 -->
    <section v-if="isRoles">
      <div class="section-head">
        <div class="section-title"><span class="dot"></span>{{ t('roles.builtin', {}, '系统内置') }}</div>
        <span class="section-hint">{{ t('roles.builtinHint', {}, '只读，可复制为我的角色') }}</span>
      </div>
      <div class="grid">
        <article v-for="item in builtin" :key="item.name" class="card builtin">
          <div class="card-head">
            <span class="avatar" :style="avatarStyle(item.name)">{{ initial(item.title) }}</span>
            <div class="card-id">
              <div class="name-row">
                <b>{{ item.title }}</b>
                <span class="tag tag-builtin">{{ t('roles.builtinTag', {}, '内置') }}</span>
                <span v-if="isDefault('role', item.name)" class="tag tag-default">{{ t('roles.default', {}, '默认') }}</span>
              </div>
              <span class="id">{{ item.name }}</span>
            </div>
          </div>
          <p class="desc clamp2">{{ item.description || t('roles.noDesc', {}, '系统内置能力') }}</p>
          <div class="card-foot">
            <span class="muted">{{ item.kind || 'core' }}</span>
            <div class="mini">
              <button class="btn sm ghost" @click="openDetail(item, 'role', 'builtin')"><Icon name="eye" :size="13" /> {{ t('roles.detail', {}, '详情') }}</button>
              <button v-if="!isDefault('role', item.name)" class="btn sm" :disabled="busy === item.name" @click="makeDefault(item, 'role')">{{ t('roles.setDefault', {}, '设为默认') }}</button>
              <button class="btn sm ghost" :disabled="busy === item.name" @click="clone(item)"><Icon name="copy" :size="13" /> {{ t('roles.clone', {}, '复制') }}</button>
            </div>
          </div>
        </article>
      </div>
    </section>

    <!-- 系统内置团队 -->
    <section v-if="builtinTeams.length">
      <div class="section-head">
        <div class="section-title"><span class="dot"></span>{{ t('roles.builtinTeams', {}, '系统内置专家团') }}</div>
        <span class="section-hint">{{ t('roles.builtinTeamsHint', {}, '可查看成员详情；选用后会出现在对话“执行者”的专家团菜单里') }}</span>
      </div>
      <div class="grid">
        <article v-for="item in builtinTeams" :key="item.name" class="card builtin">
          <div class="card-head">
            <span class="avatar" :style="avatarStyle(item.name)">{{ initial(item.display_name) }}</span>
            <div class="card-id">
              <div class="name-row">
                <b>{{ item.display_name }}</b>
                <span class="tag tag-builtin">{{ t('roles.builtinTag', {}, '内置') }}</span>
                <span v-if="isTeamSelected(item.name)" class="tag tag-default">{{ t('roles.selectedTag', {}, '已选') }}</span>
                <span v-if="isDefault('team', item.name)" class="tag tag-default">{{ t('roles.default', {}, '默认') }}</span>
              </div>
              <span class="id">{{ item.name }}</span>
            </div>
          </div>
          <p class="desc clamp2">{{ item.description }}</p>
          <div class="team-mini">
            <span class="roster-avatars">
              <span v-for="role in teamMembers(item).slice(0, 4)" :key="role.name" class="mini-avatar" :style="avatarStyle(role.name)" :title="roleTitle(role)">{{ initial(roleTitle(role)) }}</span>
            </span>
            <span class="muted">{{ t('roles.leadShort', {}, '团长') }} {{ roleTitle(teamLead(item) || { name: '—' }) }} · {{ (item.team?.memberRoleIds || []).length }} {{ t('roles.membersShort', {}, '成员') }}</span>
          </div>
          <div class="card-foot">
            <div class="mini">
              <button class="btn sm ghost" @click="openDetail(item, 'team', 'builtin')"><Icon name="eye" :size="13" /> {{ t('roles.detail', {}, '详情') }}</button>
              <button class="btn sm" :class="{ primary: isTeamSelected(item.name) }" :disabled="busy === item.name" @click="toggleTeam(item.name)">
                <Icon :name="isTeamSelected(item.name) ? 'check' : 'plus'" :size="13" />
                {{ isTeamSelected(item.name) ? t('roles.selectedTag', {}, '已选') : t('roles.selectTeam', {}, '选用') }}
              </button>
            </div>
          </div>
        </article>
      </div>
    </section>

    <!-- 我的角色 / 团队 -->
    <section>
      <div class="section-head">
        <div class="section-title"><span class="dot"></span>{{ isRoles ? t('roles.mine', {}, '我的角色') : t('roles.myTeams', {}, '我的专家团') }}</div>
        <span class="section-hint">{{ installed.length }} {{ t('roles.items', {}, '项') }}</span>
      </div>
      <div v-if="!installed.length" class="empty">
        <span class="avatar empty-avatar"><Icon name="plus" :size="20" /></span>
        <p>{{ isRoles ? t('roles.emptyInstalled', {}, '还没有自建角色，点“新建”或从下方安装') : t('roles.emptyTeams', {}, '还没有自建专家团') }}</p>
        <button class="btn sm primary" @click="openCreate">{{ t('roles.create', {}, '新建') }}</button>
      </div>
      <div v-else class="grid">
        <article v-for="item in installed" :key="item.name" class="card">
          <div class="card-head">
            <span class="avatar" :style="avatarStyle(item.name)">{{ initial(item.display_name || item.name) }}</span>
            <div class="card-id">
              <div class="name-row">
                <b>{{ item.display_name || item.name }}</b>
                <span v-if="isRoles && isDefault('role', item.name)" class="tag tag-default">{{ t('roles.default', {}, '默认') }}</span>
                <span v-if="!isRoles && isTeamSelected(item.name)" class="tag tag-default">{{ t('roles.selectedTag', {}, '已选') }}</span>
                <span v-if="!isRoles && isDefault('team', item.name)" class="tag tag-default">{{ t('roles.default', {}, '默认') }}</span>
              </div>
              <span class="id">v{{ item.version }} · {{ item.name }}</span>
            </div>
          </div>
          <p class="desc clamp2">{{ item.description || t('roles.noDesc', {}, '暂无描述') }}</p>
          <div v-if="!isRoles" class="team-mini">
            <span class="roster-avatars">
              <span v-for="role in teamMembers(item).slice(0, 4)" :key="role.name" class="mini-avatar" :style="avatarStyle(role.name)" :title="roleTitle(role)">{{ initial(roleTitle(role)) }}</span>
            </span>
            <span class="muted">{{ t('roles.leadShort', {}, '团长') }} {{ roleTitle(teamLead(item) || { name: '—' }) }} · {{ (item.team?.memberRoleIds || []).length }} {{ t('roles.membersShort', {}, '成员') }}</span>
          </div>
          <div class="card-foot">
            <div class="mini">
              <button class="btn sm ghost" @click="openDetail(item, isRoles ? 'role' : 'team', 'installed')"><Icon name="eye" :size="13" /> {{ t('roles.detail', {}, '详情') }}</button>
              <button v-if="isRoles && !isDefault('role', item.name)" class="btn sm" :disabled="busy === item.name" @click="makeDefault(item, 'role')">{{ t('roles.setDefault', {}, '设为默认') }}</button>
              <button v-if="!isRoles" class="btn sm" :class="{ primary: isTeamSelected(item.name) }" :disabled="busy === item.name" @click="toggleTeam(item.name)">
                <Icon :name="isTeamSelected(item.name) ? 'check' : 'plus'" :size="13" />
                {{ isTeamSelected(item.name) ? t('roles.selectedTag', {}, '已选') : t('roles.selectTeam', {}, '选用') }}
              </button>
              <button class="btn sm ghost" @click="openEdit(item)"><Icon name="edit" :size="13" /> {{ t('roles.edit', {}, '编辑') }}</button>
              <button class="btn sm ghost" :disabled="busy === item.name" @click="publish(item)"><Icon name="upload" :size="13" /> {{ t('roles.publish', {}, '发布') }}</button>
              <button class="btn sm danger" :disabled="busy === item.name" @click="askDelete(item)"><Icon name="trash" :size="13" /> {{ t('roles.delete', {}, '删除') }}</button>
            </div>
          </div>
        </article>
      </div>
    </section>

    <!-- 扩展中心 -->
    <section>
      <div class="section-head">
        <div class="section-title"><span class="dot"></span>{{ t('roles.market', {}, '扩展中心') }}</div>
        <span class="section-hint url">{{ data.center_url }}</span>
      </div>
      <div v-if="!market.length" class="empty">
        <p>{{ loading ? t('roles.loading', {}, '加载中…') : t('roles.emptyMarket', {}, '暂无可用资源') }}</p>
      </div>
      <div v-else class="grid">
        <article v-for="item in market" :key="item.name" class="card market">
          <div class="card-head">
            <span class="avatar" :style="avatarStyle(item.name)">{{ initial(item.display_name || item.name) }}</span>
            <div class="card-id">
              <div class="name-row"><b>{{ item.display_name || item.name }}</b></div>
              <span class="id">v{{ item.version }} · ⤓ {{ item.downloads || 0 }}</span>
            </div>
            <span class="tag cat">{{ item.category || 'other' }}</span>
          </div>
          <p class="desc clamp2">{{ item.description || t('roles.noDesc', {}, '暂无描述') }}</p>
          <div class="card-foot">
            <span class="muted">{{ item.author || '' }}</span>
            <button v-if="installedNames.has(item.name)" class="btn sm" disabled>{{ t('roles.installed', {}, '已安装') }}</button>
            <button v-else class="btn sm primary" :disabled="busy === item.name" @click="install(item)"><Icon name="download" :size="13" /> {{ t('roles.install', {}, '安装') }}</button>
          </div>
        </article>
      </div>
    </section>

    <!-- Confirm delete -->
    <div v-if="confirmOpen" class="overlay" @click.self="confirmOpen = false">
      <div class="modal sm">
        <div class="modal-head">
          <h3><span class="warn-dot"><Icon name="alert" :size="15" /></span>{{ t('roles.deleteTitle', {}, '确认删除') }}</h3>
          <button class="icon-x" @click="confirmOpen = false"><Icon name="close" :size="16" /></button>
        </div>
        <div class="modal-body">
          <p class="confirm-text">{{ t('roles.deleteConfirm', { name: pendingName }, '确定删除“{name}”吗？删除后本地文件将被移除，此操作不可撤销。') }}</p>
          <p v-if="isRoles" class="confirm-hint">{{ t('roles.deleteDefaultHint', {}, '若它是当前默认角色，删除后将自动回退到内置默认角色。') }}</p>
        </div>
        <div class="modal-foot">
          <button class="btn ghost" @click="confirmOpen = false">{{ t('roles.cancel', {}, '取消') }}</button>
          <button class="btn danger solid" @click="confirmDelete"><Icon name="trash" :size="14" /> {{ t('roles.confirmDelete', {}, '确认删除') }}</button>
        </div>
      </div>
    </div>

    <!-- 详情 -->
    <div v-if="detailOpen && detail" class="overlay" @click.self="detailOpen = false">
      <div class="modal detail-modal">
        <div class="modal-head">
          <h3>
            <span class="warn-dot detail-dot"><Icon :name="detailType === 'team' ? 'layers' : 'user'" :size="15" /></span>
            {{ detailType === 'team' ? t('roles.teamDetail', {}, '专家团详情') : t('roles.roleDetail', {}, '角色详情') }}
          </h3>
          <button class="icon-x" @click="detailOpen = false"><Icon name="close" :size="16" /></button>
        </div>
        <div class="modal-body detail-body">
          <div class="detail-hero">
            <span class="avatar lg" :style="avatarStyle(detail.name)">{{ initial(detail.display_name || detail.title || detail.name) }}</span>
            <div class="detail-hero-main">
              <div class="name-row">
                <b>{{ detail.display_name || detail.title || detail.name }}</b>
                <span v-if="detail.builtin" class="tag tag-builtin">{{ t('roles.builtinTag', {}, '内置') }}</span>
                <span v-if="detailType === 'team' && isTeamSelected(detail.name)" class="tag tag-default">{{ t('roles.selectedTag', {}, '已选') }}</span>
                <span v-if="detailType === 'team' && isDefault('team', detail.name)" class="tag tag-default">{{ t('roles.default', {}, '默认') }}</span>
              </div>
              <span class="id">{{ detail.name }}<template v-if="detail.version"> · v{{ detail.version }}</template> · {{ categoryLabel(detail.category) }}</span>
            </div>
          </div>
          <p class="detail-desc">{{ detail.description || t('roles.noDesc', {}, '暂无描述') }}</p>
          <div v-if="detailTags.length" class="detail-tags">
            <span v-for="tag in detailTags" :key="tag" class="tag">#{{ tag }}</span>
          </div>

          <template v-if="detailType === 'team'">
            <div class="detail-section-title"><Icon name="star" :size="13" /> {{ t('roles.lead', {}, '团长') }}</div>
            <div v-if="detailLead" class="member-card lead">
              <span class="avatar sm" :style="avatarStyle(detailLead.name)">{{ initial(roleTitle(detailLead)) }}</span>
              <div class="member-copy">
                <div class="name-row"><b>{{ roleTitle(detailLead) }}</b><span class="tag tag-default mini-tag">{{ t('roles.leadBadge', {}, '团长') }}</span></div>
                <span class="member-desc">{{ roleDesc(detailLead) || detailLead.name }}</span>
              </div>
            </div>
            <div v-else class="member-card muted">—</div>

            <div class="detail-section-title"><Icon name="user" :size="13" /> {{ t('roles.members', {}, '成员') }} · {{ detailMembers.length }}</div>
            <div v-if="detailMembers.length" class="member-list">
              <div v-for="role in detailMembers" :key="role.name" class="member-card">
                <span class="avatar sm" :style="avatarStyle(role.name)">{{ initial(roleTitle(role)) }}</span>
                <div class="member-copy">
                  <div class="name-row"><b>{{ roleTitle(role) }}</b><span v-if="detailLead && role.name === detailLead.name" class="tag mini-tag">{{ t('roles.leadBadge', {}, '团长') }}</span></div>
                  <span class="member-desc">{{ roleDesc(role) || role.name }}</span>
                </div>
              </div>
            </div>
            <p v-else class="detail-empty">{{ t('roles.noMembers', {}, '暂未配置成员') }}</p>
          </template>

          <template v-else>
            <div class="detail-section-title"><Icon name="document" :size="13" /> {{ t('roles.prompt', {}, '提示词 / 人设') }}</div>
            <pre class="prompt-view">{{ detail.instructions || t('roles.noPrompt', {}, '（无）') }}</pre>
            <template v-if="detailTools.length">
              <div class="detail-section-title"><Icon name="grid" :size="13" /> {{ t('roles.tools', {}, '可用工具') }} · {{ detailTools.length }}</div>
              <div class="tool-tags">
                <span v-for="tool in detailTools" :key="tool" class="tag mono-tag">{{ tool }}</span>
              </div>
            </template>
          </template>
        </div>
        <div class="modal-foot detail-foot">
          <button class="btn ghost" @click="detailOpen = false">{{ t('roles.close', {}, '关闭') }}</button>
          <template v-if="detailType === 'team'">
            <button class="btn" :class="{ primary: isTeamSelected(detail.name) }" @click="toggleTeam(detail.name)">
              <Icon :name="isTeamSelected(detail.name) ? 'check' : 'plus'" :size="14" />
              {{ isTeamSelected(detail.name) ? t('roles.selectedTag', {}, '已选') : t('roles.selectTeam', {}, '选用') }}
            </button>
            <button v-if="!isDefault('team', detail.name)" class="btn" :disabled="busy === detail.name" @click="makeDefault(detail, 'team')">{{ t('roles.setDefault', {}, '设为默认') }}</button>
            <button class="btn primary" @click="useAsTemplate(detail)"><Icon name="copy" :size="14" /> {{ t('roles.useTemplate', {}, '以此为模板新建') }}</button>
          </template>
          <template v-else>
            <button v-if="!isDefault('role', detail.name)" class="btn" :disabled="busy === detail.name" @click="makeDefault(detail, 'role')">{{ t('roles.setDefault', {}, '设为默认') }}</button>
            <button v-if="detail.builtin" class="btn" :disabled="busy === detail.name" @click="clone(detail)"><Icon name="copy" :size="14" /> {{ t('roles.clone', {}, '复制') }}</button>
            <button v-else class="btn primary" @click="detailOpen = false; openEdit(detail)"><Icon name="edit" :size="14" /> {{ t('roles.edit', {}, '编辑') }}</button>
          </template>
        </div>
      </div>
    </div>

    <!-- 新建 / 编辑 -->
    <div v-if="formOpen" class="overlay" @click.self="formOpen = false">
      <div class="modal form-modal" :class="{ wide: !isRoles }">
        <div class="modal-head">
          <h3>
            <span class="warn-dot detail-dot"><Icon :name="isRoles ? 'user' : 'layers'" :size="15" /></span>
            {{ formMode === 'create' ? t('roles.create', {}, '新建') : t('roles.edit', {}, '编辑') }}{{ isRoles ? t('roles.tabRoles', {}, '角色') : t('roles.tabTeams', {}, '专家团') }}
          </h3>
          <button class="icon-x" @click="formOpen = false"><Icon name="close" :size="16" /></button>
        </div>
        <div class="modal-body form-body">
          <!-- 模板 -->
          <div v-if="!isRoles && formMode === 'create' && builtinTeams.length" class="template-row">
            <span class="template-label"><Icon name="sparkles" :size="13" /> {{ t('roles.startFrom', {}, '从模板开始') }}</span>
            <button type="button" class="template-chip" @click="resetForm">
              <span class="template-ico"><Icon name="plus" :size="13" /></span>
              {{ t('roles.blank', {}, '空白') }}
            </button>
            <button v-for="tpl in builtinTeams" :key="tpl.name" type="button" class="template-chip" @click="useAsTemplate(tpl)">
              <span class="avatar xs" :style="avatarStyle(tpl.name)">{{ initial(tpl.display_name) }}</span>
              {{ tpl.display_name }}
            </button>
          </div>

          <div class="form-grid" :class="{ single: isRoles }">
            <div class="form-main">
              <div v-if="formMode === 'create'" class="two">
                <label class="field">
                  <span>{{ t('roles.fDisplay', {}, '显示名') }}</span>
                  <input v-model="form.display_name" :placeholder="isRoles ? '后端评审官' : '产品交付专家团'" />
                </label>
                <label class="field">
                  <span>{{ t('roles.fName', {}, '标识（字母/数字/-/_，创建后不可改）') }}</span>
                  <input v-model="form.name" placeholder="e.g. backend-reviewer" @input="nameTouched = true" />
                </label>
              </div>
              <label v-else class="field">
                <span>{{ t('roles.fDisplay', {}, '显示名') }}</span>
                <input v-model="form.display_name" />
              </label>

              <label class="field">
                <span>{{ t('roles.fDesc', {}, '描述') }}</span>
                <textarea v-model="form.description" rows="2" :placeholder="isRoles ? '这个角色擅长什么、适合处理什么任务' : '这个团队负责什么目标、如何协作'" />
              </label>

              <div class="two">
                <label class="field">
                  <span>{{ t('roles.fCategory', {}, '分类') }}</span>
                  <input v-model="form.category" list="role-categories" placeholder="02-Engineering" />
                  <datalist id="role-categories">
                    <option v-for="c in CATEGORIES" :key="c" :value="c">{{ categoryLabel(c) }}</option>
                  </datalist>
                </label>
                <label class="field">
                  <span>{{ t('roles.fTags', {}, '标签（逗号分隔）') }}</span>
                  <input v-model="form.tags" placeholder="code, review" />
                </label>
              </div>

              <template v-if="isRoles">
                <label class="field">
                  <span>{{ t('roles.fPrompt', {}, '提示词 / 人设') }}</span>
                  <textarea v-model="form.instructions" rows="8" placeholder="你是……，工作流程是……" />
                </label>
              </template>

              <template v-else>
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
                        <span class="picker-desc clamp1">{{ roleDesc(role) || role.name }}</span>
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
              </template>
            </div>

            <aside v-if="!isRoles" class="form-side">
              <div class="side-label">{{ t('roles.preview', {}, '实时预览') }}</div>
              <div class="preview-card">
                <div class="card-head">
                  <span class="avatar" :style="avatarStyle(form.name || form.display_name)">{{ initial(form.display_name || '?') }}</span>
                  <div class="card-id">
                    <div class="name-row"><b>{{ form.display_name || t('roles.untitled', {}, '未命名专家团') }}</b></div>
                    <span class="id">{{ form.name || 'team-name' }}</span>
                  </div>
                </div>
                <p class="desc clamp3">{{ form.description || t('roles.previewDesc', {}, '填写描述，让成员了解这个团队的目标。') }}</p>
                <div class="preview-tags">
                  <span class="tag">{{ categoryLabel(form.category) }}</span>
                  <span class="tag">{{ rosterCount }} {{ t('roles.membersShort', {}, '成员') }}</span>
                </div>
                <div class="preview-roster">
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
                      <span>{{ t('roles.member', {}, '成员') }}</span>
                    </div>
                  </div>
                  <p v-if="!rosterCount" class="preview-empty">{{ t('roles.noRoster', {}, '还没有选择成员') }}</p>
                </div>
              </div>
            </aside>
          </div>
        </div>
        <div class="modal-foot">
          <button class="btn ghost" @click="formOpen = false">{{ t('roles.cancel', {}, '取消') }}</button>
          <button class="btn primary" @click="saveForm"><Icon name="save" :size="14" /> {{ t('roles.save', {}, '保存') }}</button>
        </div>
      </div>
    </div>
  </div>
</template>

<style scoped>
.roles { }

/* Hero */
.hero { position: relative; overflow: hidden; display: flex; align-items: flex-end; justify-content: space-between; gap: 16px; padding: 26px 26px; border: 1px solid var(--line); border-radius: var(--radius-xl, 22px); background: var(--brand-gradient-soft, var(--surface)); }
.hero-glow { position: absolute; inset: -40% -10% auto auto; width: 380px; height: 380px; background: var(--brand-gradient-vivid, var(--brand)); filter: blur(80px); opacity: .18; pointer-events: none; }
.hero-main { position: relative; }
.hero h1 { margin: 0 0 6px; font-size: 24px; letter-spacing: .2px; background: var(--brand-gradient, none); -webkit-background-clip: text; background-clip: text; -webkit-text-fill-color: transparent; }
.hero p { margin: 0; color: var(--muted); font-size: 13px; max-width: 560px; }
.defaults { display: flex; flex-direction: column; gap: 6px; margin-top: 14px; }
.def-row { display: flex; align-items: center; gap: 8px; font-size: 12.5px; color: var(--muted); min-height: 24px; }
.def-ico { color: var(--brand); flex: 0 0 auto; }
.def-k { color: var(--muted); }
.def-v { color: var(--ink); font-weight: 600; }
.def-reset { margin-left: 4px; border: 1px dashed var(--line); background: transparent; color: var(--muted); font-size: 11.5px; padding: 2px 9px; border-radius: 999px; cursor: pointer; }
.def-reset:hover { color: var(--brand); border-color: var(--brand-line); }
.hero-actions { position: relative; display: flex; gap: 8px; flex-shrink: 0; }

/* Segmented */
.segmented { display: inline-flex; gap: 4px; margin: 18px 0 6px; padding: 4px; border: 1px solid var(--line); border-radius: var(--radius-pill, 999px); background: var(--surface-2); }
.segmented button { display: inline-flex; align-items: center; gap: 7px; border: none; background: transparent; color: var(--muted); padding: 8px 18px; border-radius: var(--radius-pill, 999px); cursor: pointer; font-size: 13.5px; font-weight: 550; transition: .18s; }
.segmented button.active { background: var(--brand-gradient, var(--brand)); color: #fff; box-shadow: var(--shadow-card, none); }

/* Section */
section { margin-top: 26px; }
.section-head { display: flex; align-items: baseline; gap: 10px; margin-bottom: 14px; }
.section-title { display: flex; align-items: center; gap: 9px; font-size: 14px; font-weight: 650; }
.section-title .dot { width: 8px; height: 8px; border-radius: 50%; background: var(--brand-gradient-vivid, var(--brand)); box-shadow: 0 0 10px var(--brand); }
.section-hint { color: var(--muted); font-size: 12px; }
.section-hint.url { margin-left: auto; font-family: ui-monospace, monospace; opacity: .8; max-width: 46%; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }

/* Grid + cards */
.grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(290px, 1fr)); gap: 14px; }
.card { position: relative; display: flex; flex-direction: column; gap: 10px; padding: 16px; border: 1px solid var(--line); border-radius: var(--radius-lg, 16px); background: var(--surface); box-shadow: var(--shadow-card, none); transition: transform .16s, border-color .16s, box-shadow .16s; }
.card:hover { transform: translateY(-2px); border-color: var(--brand-line); box-shadow: var(--shadow-soft, var(--shadow-card)); }
.card.builtin { background: linear-gradient(180deg, var(--brand-soft, transparent), transparent 60%), var(--surface); }
.card-head { display: flex; align-items: center; gap: 12px; }
.avatar { width: 42px; height: 42px; border-radius: 12px; display: grid; place-items: center; color: #fff; font-weight: 700; font-size: 18px; flex-shrink: 0; box-shadow: inset 0 0 0 1px rgba(255,255,255,.15); }
.avatar.sm { width: 34px; height: 34px; border-radius: 10px; font-size: 14px; }
.avatar.xs { width: 24px; height: 24px; border-radius: 7px; font-size: 11px; }
.avatar.lg { width: 54px; height: 54px; border-radius: 15px; font-size: 22px; }
.card-id { flex: 1; min-width: 0; }
.name-row { display: flex; align-items: center; gap: 7px; flex-wrap: wrap; }
.name-row b { font-size: 14.5px; }
.id { color: var(--muted); font-size: 11.5px; font-family: ui-monospace, monospace; }
.cat { flex-shrink: 0; }
.desc { margin: 0; color: var(--muted); font-size: 12.5px; line-height: 1.55; }
.clamp1 { display: -webkit-box; -webkit-line-clamp: 1; -webkit-box-orient: vertical; overflow: hidden; }
.clamp2 { display: -webkit-box; -webkit-line-clamp: 2; -webkit-box-orient: vertical; overflow: hidden; }
.clamp3 { display: -webkit-box; -webkit-line-clamp: 3; -webkit-box-orient: vertical; overflow: hidden; }
.card-foot { display: flex; align-items: center; justify-content: space-between; gap: 8px; margin-top: auto; padding-top: 4px; }
.muted { color: var(--muted); font-size: 12px; }
.mini { display: flex; gap: 6px; flex-wrap: wrap; }

/* Team mini roster */
.team-mini { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; }
.roster-avatars { display: inline-flex; }
.roster-avatars .mini-avatar { margin-left: -6px; border: 2px solid var(--surface); }
.roster-avatars .mini-avatar:first-child { margin-left: 0; }
.mini-avatar { width: 22px; height: 22px; border-radius: 50%; display: inline-grid; place-items: center; color: #fff; font-size: 10px; font-weight: 700; flex: 0 0 auto; }

/* Tags */
.tag { font-size: 11px; padding: 2px 9px; border-radius: var(--radius-pill, 999px); border: 1px solid var(--line); color: var(--muted); }
.tag-builtin { border-color: var(--brand-line); color: var(--brand); }
.tag-default { border: none; background: var(--brand-gradient-vivid, var(--brand)); color: #fff; }
.mini-tag { font-size: 9.5px; padding: 1px 6px; }
.mono-tag { font-family: ui-monospace, monospace; font-size: 10.5px; }

/* Buttons */
.btn { display: inline-flex; align-items: center; justify-content: center; gap: 6px; border: 1px solid var(--line); background: var(--surface-2); color: var(--ink); padding: 8px 14px; border-radius: var(--radius-sm, 8px); cursor: pointer; font-size: 13px; font-weight: 550; transition: .16s; white-space: nowrap; }
.btn:hover:not(:disabled) { border-color: var(--brand-line); color: var(--brand); }
.btn.sm { padding: 6px 11px; font-size: 12.5px; }
.btn.primary { background: var(--brand-gradient, var(--brand)); border-color: transparent; color: #fff; }
.btn.primary:hover:not(:disabled) { filter: brightness(1.06); color: #fff; }
.btn.ghost { background: transparent; }
.btn.danger { color: var(--bad, #e5534b); }
.btn.danger:hover:not(:disabled) { border-color: var(--bad, #e5534b); color: var(--bad, #e5534b); }
.btn:disabled { opacity: .5; cursor: default; }

/* Empty */
.empty { display: flex; flex-direction: column; align-items: center; gap: 10px; padding: 34px 18px; border: 1px dashed var(--line); border-radius: var(--radius-lg, 16px); color: var(--muted); font-size: 13px; text-align: center; }
.empty p { margin: 0; }
.empty-avatar { background: var(--surface-3); color: var(--muted); }

/* Modal base */
.overlay { position: fixed; inset: 0; background: rgba(0,0,0,.55); backdrop-filter: blur(3px); display: grid; place-items: center; z-index: 80; padding: 16px; }
.modal { width: min(600px, 100%); max-height: 90vh; display: flex; flex-direction: column; background: var(--surface); border: 1px solid var(--line); border-radius: var(--radius-xl, 22px); box-shadow: var(--shadow-soft); overflow: hidden; }
.modal.sm { width: min(440px, 100%); }
.modal.detail-modal { width: min(600px, 100%); }
.modal.form-modal.wide { width: min(920px, 100%); }
.modal-head { display: flex; align-items: center; justify-content: space-between; padding: 18px 20px; border-bottom: 1px solid var(--line); }
.modal-head h3 { margin: 0; font-size: 15.5px; display: flex; align-items: center; gap: 9px; }
.warn-dot { display: inline-grid; place-items: center; width: 26px; height: 26px; border-radius: 8px; background: color-mix(in srgb, var(--bad, #e5534b) 16%, transparent); color: var(--bad, #e5534b); }
.warn-dot.detail-dot { background: var(--brand-soft); color: var(--brand); }
.confirm-text { margin: 0; font-size: 13.5px; line-height: 1.6; color: var(--ink); }
.confirm-hint { margin: 8px 0 0; font-size: 12px; color: var(--muted); }
.btn.danger.solid { background: var(--bad, #e5534b); border-color: var(--bad, #e5534b); color: #fff; }
.btn.danger.solid:hover:not(:disabled) { filter: brightness(1.06); color: #fff; border-color: var(--bad, #e5534b); }
.icon-x { border: none; background: transparent; color: var(--muted); cursor: pointer; width: 30px; height: 30px; border-radius: 8px; display: grid; place-items: center; }
.icon-x:hover { background: var(--surface-2); color: var(--ink); }
.modal-body { padding: 18px 20px; overflow: auto; }
.modal-foot { display: flex; justify-content: flex-end; gap: 10px; padding: 16px 20px; border-top: 1px solid var(--line); background: var(--surface-2); flex-wrap: wrap; }

/* Detail modal */
.detail-body { display: flex; flex-direction: column; gap: 14px; }
.detail-hero { display: flex; align-items: center; gap: 14px; }
.detail-hero-main { min-width: 0; display: flex; flex-direction: column; gap: 4px; }
.detail-hero-main .name-row b { font-size: 17px; }
.detail-desc { margin: 0; font-size: 13px; line-height: 1.65; color: var(--ink-2, var(--ink)); }
.detail-tags { display: flex; flex-wrap: wrap; gap: 6px; }
.detail-section-title { display: flex; align-items: center; gap: 6px; margin-top: 2px; font-size: 12.5px; font-weight: 650; color: var(--muted); text-transform: uppercase; letter-spacing: .04em; }
.member-list { display: flex; flex-direction: column; gap: 8px; }
.member-card { display: flex; align-items: center; gap: 11px; padding: 10px 12px; border: 1px solid var(--line); border-radius: 12px; background: var(--surface-2); }
.member-card.lead { border-color: var(--brand-line); background: var(--brand-soft); }
.member-card.muted { color: var(--muted); justify-content: center; }
.member-copy { min-width: 0; display: flex; flex-direction: column; gap: 2px; }
.member-copy .name-row b { font-size: 13px; }
.member-desc { font-size: 11.5px; color: var(--muted); line-height: 1.5; display: -webkit-box; -webkit-line-clamp: 2; -webkit-box-orient: vertical; overflow: hidden; }
.detail-empty { margin: 0; color: var(--muted); font-size: 12.5px; }
.prompt-view { margin: 0; padding: 12px 14px; border: 1px solid var(--line); border-radius: 12px; background: var(--surface-2); color: var(--ink-2, var(--ink)); font-family: inherit; font-size: 12.5px; line-height: 1.65; white-space: pre-wrap; word-break: break-word; max-height: 320px; overflow: auto; }
.tool-tags { display: flex; flex-wrap: wrap; gap: 6px; }
.detail-foot { justify-content: flex-end; }

/* Template row */
.template-row { display: flex; align-items: center; flex-wrap: wrap; gap: 8px; margin-bottom: 16px; padding: 10px 12px; border: 1px dashed var(--line); border-radius: 12px; background: var(--surface-2); }
.template-label { display: inline-flex; align-items: center; gap: 5px; font-size: 12px; color: var(--muted); margin-right: 2px; }
.template-chip { display: inline-flex; align-items: center; gap: 6px; padding: 5px 10px 5px 6px; border: 1px solid var(--line); border-radius: 999px; background: var(--surface); color: var(--ink-2); font-size: 12px; cursor: pointer; transition: .16s; }
.template-chip:hover { border-color: var(--brand-line); color: var(--brand); }
.template-ico { width: 20px; height: 20px; border-radius: 50%; display: grid; place-items: center; background: var(--surface-3); color: var(--muted); }

/* Form */
.form-body { padding: 18px 20px; }
.form-grid { display: grid; grid-template-columns: minmax(0, 1fr) 300px; gap: 20px; align-items: start; }
.form-grid.single { grid-template-columns: minmax(0, 1fr); }
.form-main { min-width: 0; }
.form-side { position: sticky; top: 0; display: flex; flex-direction: column; gap: 8px; }
.side-label { font-size: 12px; color: var(--muted); font-weight: 600; }
.preview-card { display: flex; flex-direction: column; gap: 10px; padding: 14px; border: 1px solid var(--brand-line); border-radius: 14px; background: linear-gradient(180deg, var(--brand-soft, transparent), transparent 65%), var(--surface); }
.preview-tags { display: flex; flex-wrap: wrap; gap: 6px; }
.preview-roster { display: flex; flex-direction: column; gap: 6px; margin-top: 2px; }
.preview-role { display: flex; align-items: center; gap: 8px; }
.preview-role-copy { min-width: 0; display: flex; flex-direction: column; }
.preview-role-copy b { font-size: 12px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.preview-role-copy span { font-size: 10px; color: var(--muted); }
.preview-empty { margin: 2px 0; font-size: 11.5px; color: var(--muted); }
.field { display: block; margin-bottom: 14px; }
.field > span, .field-head > span:first-child { display: block; font-size: 12px; color: var(--muted); margin-bottom: 6px; }
.field-head { display: flex; align-items: baseline; justify-content: space-between; gap: 10px; margin-bottom: 6px; }
.field-head > span:first-child { margin-bottom: 0; }
.field-hint { font-size: 11px; color: var(--faint, var(--muted)); }
.field input, .field textarea { width: 100%; background: var(--surface-2); border: 1px solid var(--line); color: var(--ink); padding: 10px 12px; border-radius: var(--radius-sm, 8px); font-size: 13.5px; font-family: inherit; transition: .15s; }
.field input:focus, .field textarea:focus { outline: none; border-color: var(--brand); box-shadow: 0 0 0 3px var(--brand-soft); }
.field textarea { resize: vertical; }
.two { display: grid; grid-template-columns: 1fr 1fr; gap: 12px; }

/* Role picker */
.picker-search { display: flex; align-items: center; gap: 8px; padding: 8px 12px; border: 1px solid var(--line); border-radius: var(--radius-sm, 8px); background: var(--surface-2); color: var(--muted); margin-bottom: 8px; }
.picker-search input { flex: 1; border: none; background: transparent; color: var(--ink); font-size: 13px; outline: none; }
.picker-count { font-size: 11px; color: var(--muted); font-variant-numeric: tabular-nums; flex: 0 0 auto; }
.picker-list { display: flex; flex-direction: column; gap: 6px; max-height: 320px; overflow: auto; padding: 2px; }
.picker-row { display: flex; align-items: center; gap: 10px; padding: 8px 10px; border: 1px solid var(--line); border-radius: 11px; background: var(--surface); transition: .16s; }
.picker-row.member { border-color: color-mix(in srgb, var(--brand) 26%, var(--line)); background: color-mix(in srgb, var(--brand-soft) 40%, var(--surface)); }
.picker-row.lead { border-color: var(--brand); box-shadow: 0 0 0 2px var(--brand-soft); }
.picker-copy { flex: 1; min-width: 0; display: flex; flex-direction: column; gap: 2px; }
.picker-title { display: flex; align-items: center; gap: 6px; flex-wrap: wrap; }
.picker-title b { font-size: 13px; }
.picker-desc { font-size: 11px; color: var(--muted); }
.pick-btn { width: 30px; height: 30px; flex: 0 0 30px; display: grid; place-items: center; border: 1px solid var(--line); border-radius: 8px; background: var(--surface-2); color: var(--muted); cursor: pointer; transition: .16s; }
.pick-btn:hover { border-color: var(--brand-line); color: var(--brand); }
.lead-btn.on { border-color: transparent; background: var(--brand-gradient-vivid, var(--brand)); color: #fff; }
.check-btn.on { border-color: transparent; background: var(--brand-soft); color: var(--brand); }
.picker-empty { padding: 18px; text-align: center; color: var(--muted); font-size: 12.5px; }

/* Responsive */
@media (max-width: 820px) {
  .form-grid { grid-template-columns: 1fr; }
  .form-side { position: static; }
  .preview-card { order: -1; }
}
@media (max-width: 720px) {
  .roles { padding: 16px 14px 60px; }
  .hero { flex-direction: column; align-items: stretch; padding: 20px; }
  .hero h1 { font-size: 21px; }
  .hero-actions { position: static; }
  .hero-actions .btn { flex: 1; }
  .segmented { display: flex; width: 100%; }
  .segmented button { flex: 1; justify-content: center; }
  .section-hint.url { display: none; }
  .grid { grid-template-columns: 1fr; gap: 12px; }
  .card-foot { flex-wrap: wrap; }
  .mini { width: 100%; }
  .mini .btn { flex: 1; }
  .two { grid-template-columns: 1fr; }
  .modal { max-height: 92vh; border-radius: 20px; }
  .modal-foot .btn { flex: 1; }
  .detail-foot, .modal-foot { flex-wrap: wrap; }
  .picker-list { max-height: 260px; }
}
@media (max-width: 420px) {
  .def-row { font-size: 12px; }
}
</style>
