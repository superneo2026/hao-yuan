<script setup>
import { computed, onMounted, reactive, ref } from 'vue'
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
  return found ? found.display_name || name : name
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

const formOpen = ref(false)
const formMode = ref('create')
const editing = ref('')
const confirmOpen = ref(false)
const pendingDelete = ref(null)
const pendingName = computed(() => (pendingDelete.value ? pendingDelete.value.display_name || pendingDelete.value.name : ''))
const form = reactive({ name: '', display_name: '', description: '', category: 'other', tags: '', instructions: '', lead: '', members: '' })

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

function resetForm() {
  Object.assign(form, { name: '', display_name: '', description: '', category: 'other', tags: '', instructions: '', lead: '', members: '' })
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
      form.members = (d.team.memberRoleIds || d.team.memberAgents || []).join(', ')
    }
    formOpen.value = true
  } catch (error) {
    toast(error.message, 'bad', 6000)
  }
}
function bodyFromForm() {
  const body = {
    type: type.value,
    display_name: form.display_name,
    description: form.description,
    category: form.category,
    tags: form.tags.split(',').map((s) => s.trim()).filter(Boolean),
    instructions: form.instructions,
    lead: form.lead,
    members: form.members.split(',').map((s) => s.trim()).filter(Boolean)
  }
  if (formMode.value === 'create') body.name = form.name
  return body
}
async function saveForm() {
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
        <span class="section-hint">{{ t('roles.builtinTeamsHint', {}, '可多选；已选专家团会出现在对话“执行者”的专家团二级菜单里') }}</span>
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
              </div>
              <span class="id">{{ item.name }}</span>
            </div>
          </div>
          <p class="desc clamp2">{{ item.description }}</p>
          <div class="card-foot">
            <span class="muted">{{ t('roles.leadShort', {}, '团长') }} {{ item.team?.leadRoleId || '' }} · {{ (item.team?.memberRoleIds || []).length }} {{ t('roles.membersShort', {}, '成员') }}</span>
            <div class="mini">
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
              </div>
              <span class="id">v{{ item.version }} · {{ item.name }}</span>
            </div>
          </div>
          <p class="desc clamp2">{{ item.description || t('roles.noDesc', {}, '暂无描述') }}</p>
          <div class="card-foot">
            <div class="mini">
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

    <!-- Modal -->
    <div v-if="formOpen" class="overlay" @click.self="formOpen = false">
      <div class="modal">
        <div class="modal-head">
          <h3>{{ formMode === 'create' ? t('roles.create', {}, '新建') : t('roles.edit', {}, '编辑') }}{{ isRoles ? t('roles.tabRoles', {}, '角色') : t('roles.tabTeams', {}, '专家团') }}</h3>
          <button class="icon-x" @click="formOpen = false"><Icon name="close" :size="16" /></button>
        </div>
        <div class="modal-body">
          <label v-if="formMode === 'create'" class="field">
            <span>{{ t('roles.fName', {}, '名称（小写/数字/-/_，创建后不可改）') }}</span>
            <input v-model="form.name" placeholder="e.g. backend-reviewer" />
          </label>
          <label class="field"><span>{{ t('roles.fDisplay', {}, '显示名') }}</span><input v-model="form.display_name" placeholder="后端评审官" /></label>
          <label class="field"><span>{{ t('roles.fDesc', {}, '描述') }}</span><textarea v-model="form.description" rows="2" /></label>
          <div class="two">
            <label class="field"><span>{{ t('roles.fCategory', {}, '分类') }}</span><input v-model="form.category" placeholder="02-Engineering" /></label>
            <label class="field"><span>{{ t('roles.fTags', {}, '标签（逗号分隔）') }}</span><input v-model="form.tags" placeholder="code, review" /></label>
          </div>
          <template v-if="isRoles">
            <label class="field"><span>{{ t('roles.fPrompt', {}, '提示词 / 人设') }}</span><textarea v-model="form.instructions" rows="7" placeholder="你是……，工作流程是……" /></label>
          </template>
          <template v-else>
            <div class="two">
              <label class="field"><span>{{ t('roles.fLead', {}, '团长角色名') }}</span><input v-model="form.lead" placeholder="lead-role" /></label>
              <label class="field"><span>{{ t('roles.fMembers', {}, '成员（逗号分隔）') }}</span><input v-model="form.members" placeholder="role-a, role-b" /></label>
            </div>
          </template>
        </div>
        <div class="modal-foot">
          <button class="btn ghost" @click="formOpen = false">{{ t('roles.cancel', {}, '取消') }}</button>
          <button class="btn primary" @click="saveForm">{{ t('roles.save', {}, '保存') }}</button>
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
.card-id { flex: 1; min-width: 0; }
.name-row { display: flex; align-items: center; gap: 7px; flex-wrap: wrap; }
.name-row b { font-size: 14.5px; }
.id { color: var(--muted); font-size: 11.5px; font-family: ui-monospace, monospace; }
.cat { flex-shrink: 0; }
.desc { margin: 0; color: var(--muted); font-size: 12.5px; line-height: 1.55; }
.clamp2 { display: -webkit-box; -webkit-line-clamp: 2; -webkit-box-orient: vertical; overflow: hidden; }
.card-foot { display: flex; align-items: center; justify-content: space-between; gap: 8px; margin-top: auto; padding-top: 4px; }
.muted { color: var(--muted); font-size: 12px; }
.mini { display: flex; gap: 6px; flex-wrap: wrap; }

/* Tags */
.tag { font-size: 11px; padding: 2px 9px; border-radius: var(--radius-pill, 999px); border: 1px solid var(--line); color: var(--muted); }
.tag-builtin { border-color: var(--brand-line); color: var(--brand); }
.tag-default { border: none; background: var(--brand-gradient-vivid, var(--brand)); color: #fff; }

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

/* Modal */
.overlay { position: fixed; inset: 0; background: rgba(0,0,0,.55); backdrop-filter: blur(3px); display: grid; place-items: center; z-index: 80; padding: 16px; }
.modal { width: min(600px, 100%); max-height: 90vh; display: flex; flex-direction: column; background: var(--surface); border: 1px solid var(--line); border-radius: var(--radius-xl, 22px); box-shadow: var(--shadow-soft); overflow: hidden; }
.modal.sm { width: min(440px, 100%); }
.modal-head { display: flex; align-items: center; justify-content: space-between; padding: 18px 20px; border-bottom: 1px solid var(--line); }
.modal-head h3 { margin: 0; font-size: 15.5px; display: flex; align-items: center; gap: 8px; }
.warn-dot { display: inline-grid; place-items: center; width: 26px; height: 26px; border-radius: 8px; background: color-mix(in srgb, var(--bad, #e5534b) 16%, transparent); color: var(--bad, #e5534b); }
.confirm-text { margin: 0; font-size: 13.5px; line-height: 1.6; color: var(--ink); }
.confirm-hint { margin: 8px 0 0; font-size: 12px; color: var(--muted); }
.btn.danger.solid { background: var(--bad, #e5534b); border-color: var(--bad, #e5534b); color: #fff; }
.btn.danger.solid:hover:not(:disabled) { filter: brightness(1.06); color: #fff; border-color: var(--bad, #e5534b); }
.icon-x { border: none; background: transparent; color: var(--muted); cursor: pointer; width: 30px; height: 30px; border-radius: 8px; display: grid; place-items: center; }
.icon-x:hover { background: var(--surface-2); color: var(--ink); }
.modal-body { padding: 18px 20px; overflow: auto; }
.field { display: block; margin-bottom: 14px; }
.field > span { display: block; font-size: 12px; color: var(--muted); margin-bottom: 6px; }
.field input, .field textarea { width: 100%; background: var(--surface-2); border: 1px solid var(--line); color: var(--ink); padding: 10px 12px; border-radius: var(--radius-sm, 8px); font-size: 13.5px; font-family: inherit; transition: .15s; }
.field input:focus, .field textarea:focus { outline: none; border-color: var(--brand); box-shadow: 0 0 0 3px var(--brand-soft); }
.two { display: grid; grid-template-columns: 1fr 1fr; gap: 12px; }
.modal-foot { display: flex; justify-content: flex-end; gap: 10px; padding: 16px 20px; border-top: 1px solid var(--line); background: var(--surface-2); }

/* Responsive */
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
}
@media (max-width: 420px) {
  .def-row { font-size: 12px; }
}
</style>
