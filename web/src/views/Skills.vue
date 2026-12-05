<script setup>
import { computed, onMounted, ref } from 'vue'
import { deleteSkill, loadSkills, saveSkill, state, toast, toggleSkill, uploadSkill } from '../stores/app'
import { kindLabel, skillDescription, skillTitle, t } from '../i18n'
import AiBuildModal from '../components/AiBuildModal.vue'
import BuildHistoryModal from '../components/BuildHistoryModal.vue'
import Icon from '../components/Icon.vue'
import Modal from '../components/Modal.vue'

const query = ref('')
const filter = ref('all')
const sourceFilter = ref('all')
const editing = ref(null)
const saving = ref(false)
const uploading = ref(false)
const fileInput = ref(null)
const aiOpen = ref(false)
const historyTarget = ref(null)

const builderReady = computed(() => true)

function sourceOf(skill) {
  if (skill.source === 'ai') return 'local'
  if (['core', 'coding', 'plans', 'supervisor', 'orchestrator', 'builder'].includes(skill.source)) return 'repo'
  return 'plugin'
}

function sourceLabel(skill) {
  const key = sourceOf(skill)
  return key === 'repo' ? t('skills.sourceRepo', {}, '仓库技能') : key === 'local' ? t('skills.sourceLocal', {}, '本地技能') : t('skills.sourcePlugin', {}, '插件技能')
}

const filtered = computed(() => {
  const search = query.value.trim().toLowerCase()
  return state.skills.filter((skill) => {
    if (filter.value !== 'all' && !skill.kinds.includes(filter.value) && !skill.kinds.includes('*')) return false
    if (sourceFilter.value !== 'all') {
      const source = sourceOf(skill)
      if (sourceFilter.value === 'repo' && source !== 'repo') return false
      if (sourceFilter.value === 'local' && source !== 'local') return false
    }
    if (!search) return true
    return `${skill.name} ${skill.title} ${skill.description} ${(skill.triggers || []).join(' ')}`.toLowerCase().includes(search)
  })
})

async function toggleEnabled(skill) {
  try {
    await toggleSkill(skill.name, skill.enabled === false)
  } catch (error) {
    toast(error.message, 'bad')
  }
}

async function removeSkill(skill) {
  if (!window.confirm(t('skills.deleteConfirm', { title: skill.title }, '删除技能 {title}？'))) return
  try {
    await deleteSkill(skill.name)
  } catch (error) {
    toast(error.message, 'bad')
  }
}

async function onUpload(event) {
  const file = event.target.files?.[0]
  if (!file) return
  uploading.value = true
  try {
    await uploadSkill(file)
  } catch (error) {
    toast(error.message, 'bad')
  } finally {
    uploading.value = false
    if (fileInput.value) fileInput.value.value = ''
  }
}

function openEdit(skill) {
  editing.value = {
    ...skill,
    isNew: false,
    triggersText: (skill.triggers || []).join(', '),
    body: '',
    originalName: skill.name
  }
  import('../api/client').then(({ api }) => {
    api.skill(skill.name).then((full) => {
      if (editing.value) editing.value.body = full.body || ''
    })
  })
}

async function save() {
  const form = editing.value
  if (!form || saving.value) return
  saving.value = true
  try {
    await saveSkill(
      {
        name: form.name,
        title: form.title,
        description: form.description,
        kinds: form.kinds,
        triggers: form.triggersText.split(',').map((item) => item.trim()).filter(Boolean),
        body: form.body
      },
      form.isNew ? '' : form.originalName
    )
    editing.value = null
  } catch (error) {
    toast(error.message, 'bad')
  } finally {
    saving.value = false
  }
}

async function remove() {
  if (!editing.value) return
  if (!window.confirm(t('skills.deleteConfirm', { title: editing.value.title }))) return
  try {
    await deleteSkill(editing.value.originalName || editing.value.name)
    editing.value = null
  } catch (error) {
    toast(error.message, 'bad')
  }
}

function toggleKind(kind) {
  if (!editing.value) return
  const set = new Set(editing.value.kinds)
  if (kind === '*') editing.value.kinds = set.has('*') ? [] : ['*']
  else {
    set.delete('*')
    if (set.has(kind)) set.delete(kind)
    else set.add(kind)
    editing.value.kinds = [...set]
  }
}

function onBuildDone() {
  loadSkills()
}

function onReverted() {
  loadSkills()
}

onMounted(() => loadSkills())
</script>

<template>
  <div class="page">
    <header class="page-head">
      <div>
        <div class="page-kicker">{{ t('skills.kicker') }}</div>
        <h1>{{ t('skills.title') }}</h1>
        <p>{{ t('skills.subtitle') }}</p>
      </div>
      <div class="row" style="gap: 8px; flex-wrap: wrap">
        <button v-if="builderReady" class="btn ai-build-btn" @click="aiOpen = true"><Icon name="sparkles" :size="15" /> {{ t('builder.aiSkill') }}</button>
        <button class="btn primary" :disabled="uploading" @click="fileInput?.click()">
          <Icon name="upload" :size="15" /> {{ uploading ? t('skills.uploading', {}, '上传中…') : t('skills.upload', {}, '上传技能') }}
        </button>
        <input ref="fileInput" type="file" accept=".md" class="hidden-file" @change="onUpload" />
      </div>
    </header>

    <div class="filter-row">
      <input v-model="query" class="field" style="max-width: 320px" :placeholder="t('skills.search')" />
      <span class="spacer" />
      <span class="badge">{{ t('skills.count', { n: filtered.length }) }}</span>
    </div>

    <div class="filter-groups">
      <div class="filter-group">
        <span class="filter-label"><Icon name="layers" :size="13" /> {{ t('skills.filterKind', {}, '类型') }}</span>
        <div class="chip-row">
          <button v-for="kind in ['all', 'dev', 'plan', '*']" :key="kind" class="filter-btn" :class="{ active: filter === kind }" @click="filter = kind">
            {{ kind === 'all' ? t('skills.all') : kind === '*' ? t('skills.global') : kindLabel(kind) }}
          </button>
        </div>
      </div>
      <div class="filter-group">
        <span class="filter-label"><Icon name="folder" :size="13" /> {{ t('skills.filterSource', {}, '来源') }}</span>
        <div class="chip-row">
          <button
            v-for="item in [{ id: 'all', label: t('skills.allSources', {}, '全部技能') }, { id: 'repo', label: t('skills.sourceRepo', {}, '仓库技能') }, { id: 'local', label: t('skills.sourceLocal', {}, '本地技能') }]"
            :key="item.id"
            class="filter-btn"
            :class="{ active: sourceFilter === item.id }"
            @click="sourceFilter = item.id"
          >
            {{ item.label }}
          </button>
        </div>
      </div>
    </div>

    <div class="skill-grid">
      <article v-for="skill in filtered" :key="skill.name" class="skill-card" :class="{ disabled: skill.enabled === false }" @click="openEdit(skill)">
        <div class="skill-head">
          <span class="skill-icon" :class="{ ai: skill.source === 'ai' }"><Icon name="sparkles" :size="16" /></span>
          <div class="skill-title-block">
            <h3>{{ skillTitle(skill) }}</h3>
            <span class="mono tiny faint">{{ skill.name }}</span>
          </div>
          <div class="skill-side">
            <span v-if="skill.enabled === false" class="badge warn">{{ t('skills.disabled', {}, '已停用') }}</span>
            <span class="badge" :class="sourceOf(skill) === 'local' ? 'good' : sourceOf(skill) === 'repo' ? 'brand' : ''">{{ sourceLabel(skill) }}</span>
            <button v-if="builderReady && skill.source === 'ai'" class="icon-btn skill-history" :title="t('builder.history')" @click.stop="historyTarget = skill">
              <Icon name="clock" :size="13" />
            </button>
          </div>
        </div>
        <p>{{ skillDescription(skill) || t('skills.noDescription') }}</p>
        <div class="skill-tags">
          <span v-for="kind in skill.kinds" :key="kind" class="badge">{{ kind === '*' ? t('skills.global') : kindLabel(kind) }}</span>
          <span class="tiny faint">{{ t('common.chars', { n: skill.chars }) }}</span>
        </div>
        <div v-if="skill.triggers?.length" class="skill-triggers">
          <Icon name="zap" :size="11" /> {{ skill.triggers.slice(0, 6).join(' · ') }}
        </div>
        <div class="skill-actions">
          <button class="btn sm" @click.stop="toggleEnabled(skill)">
            <Icon :name="skill.enabled === false ? 'play' : 'square'" :size="13" />
            {{ skill.enabled === false ? t('skills.enable', {}, '启用') : t('skills.disable', {}, '停用') }}
          </button>
          <button v-if="['core', 'ai'].includes(skill.source)" class="btn sm danger" @click.stop="removeSkill(skill)">
            <Icon name="trash" :size="13" /> {{ t('common.delete') }}
          </button>
        </div>
      </article>
      <button v-if="builderReady" class="skill-card add-card ai-add-card" @click="aiOpen = true">
        <Icon name="sparkles" :size="20" />
        <b>{{ t('builder.aiSkill') }}</b>
        <span>{{ t('builder.tipSkill') }}</span>
      </button>
    </div>

    <Modal v-if="editing" :title="editing.isNew ? t('skills.newTitle') : t('skills.editTitle')" :subtitle="t('skills.savedAs')" width="760px" @close="editing = null">
      <div class="form-grid">
        <div>
          <label class="label">{{ t('common.name') }}</label>
          <input v-model="editing.name" class="field mono" :disabled="!editing.isNew" :placeholder="t('skills.namePlaceholder')" />
        </div>
        <div>
          <label class="label">{{ t('common.title') }}</label>
          <input v-model="editing.title" class="field" :placeholder="t('skills.titlePlaceholder')" />
        </div>
      </div>
      <label class="label" style="margin-top: 12px">{{ t('common.description') }}</label>
      <input v-model="editing.description" class="field" :placeholder="t('skills.descPlaceholder')" />
      <label class="label" style="margin-top: 12px">{{ t('skills.kinds') }}</label>
      <div class="row wrap" style="gap: 5px">
        <button v-for="kind in ['*', 'dev', 'plan']" :key="kind" class="kind-chip" :class="{ active: editing.kinds.includes(kind) }" @click="toggleKind(kind)">
          {{ kind === '*' ? t('skills.global') : kindLabel(kind) }}
        </button>
      </div>
      <label class="label" style="margin-top: 12px">{{ t('skills.triggers') }}</label>
      <input v-model="editing.triggersText" class="field" :placeholder="t('skills.triggersPlaceholder')" />
      <label class="label" style="margin-top: 12px">{{ t('skills.methodology') }}</label>
      <textarea v-model="editing.body" class="textarea mono" rows="14" style="font-size: 12px" :placeholder="t('skills.bodyPlaceholder')" />
      <template #footer>
        <button v-if="!editing.isNew && ['core', 'ai'].includes(editing.source)" class="btn danger" @click="remove"><Icon name="trash" :size="14" /> {{ t('common.delete') }}</button>
        <span class="spacer" />
        <button class="btn" @click="editing = null">{{ t('common.cancel') }}</button>
        <button class="btn primary" :disabled="saving" @click="save">
          <span v-if="saving" class="spinner" /> {{ t('skills.save') }}
        </button>
      </template>
    </Modal>

    <AiBuildModal v-if="aiOpen && builderReady" mode="skill" @close="aiOpen = false" @done="onBuildDone" />
    <BuildHistoryModal v-if="historyTarget && builderReady" mode="skill" :target="historyTarget.name" @close="historyTarget = null" @reverted="onReverted" />
  </div>
</template>

<style scoped>
.filter-row { display: flex; align-items: center; gap: 10px; flex-wrap: wrap; margin-bottom: 10px; }
.filter-groups { display: flex; flex-direction: column; gap: 8px; margin-bottom: 16px; padding: 10px 12px; border: 1px solid var(--line); border-radius: 12px; background: color-mix(in srgb, var(--surface-2) 55%, transparent); }
.filter-group { display: flex; align-items: center; gap: 10px; flex-wrap: wrap; }
.filter-label { display: inline-flex; align-items: center; gap: 5px; min-width: 56px; color: var(--muted); font-size: 11.5px; font-weight: 600; letter-spacing: .02em; }
.chip-row { display: flex; align-items: center; gap: 4px; flex-wrap: wrap; }
.filter-btn { height: 29px; padding: 0 11px; border-radius: 8px; border: 1px solid transparent; background: transparent; color: var(--muted); font-size: 12px; }
.filter-btn.active { background: var(--brand-soft); border-color: var(--brand-line); color: var(--brand); }
.skill-grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(300px, 1fr)); gap: 12px; }
.skill-card { display: flex; flex-direction: column; gap: 9px; padding: 15px; background: var(--surface); border: 1px solid var(--line); border-radius: 15px; text-align: left; color: var(--ink-2); cursor: pointer; transition: all .16s var(--ease); }
.skill-card:hover { border-color: var(--brand-line); transform: translateY(-2px); box-shadow: var(--shadow-card); }
.ai-build-btn { border-color: var(--brand-line); background: linear-gradient(120deg, var(--brand-soft), color-mix(in srgb, var(--brand-2) 8%, transparent)); color: var(--brand); }
.ai-build-btn:hover { border-color: var(--brand); color: var(--ink); }
.skill-side { display: flex; align-items: center; gap: 4px; flex: 0 0 auto; }
.skill-history { width: 24px; height: 24px; color: var(--muted); }
.skill-history:hover { color: var(--brand); background: var(--brand-soft); border-color: var(--brand-line); }
.skill-icon.ai { background: linear-gradient(140deg, color-mix(in srgb, var(--brand) 22%, transparent), color-mix(in srgb, var(--brand-2) 12%, transparent)); border: 1px solid var(--brand-line); }
.ai-add-card { background: linear-gradient(160deg, color-mix(in srgb, var(--brand) 8%, var(--surface)), var(--surface)); }
.skill-head { display: flex; align-items: flex-start; gap: 9px; }
.skill-icon { width: 32px; height: 32px; border-radius: 9px; background: var(--brand-soft); color: var(--brand); display: grid; place-items: center; flex: 0 0 32px; }
.skill-title-block { min-width: 0; flex: 1; }
.skill-title-block h3 { margin: 0; font-size: 13.5px; letter-spacing: -.01em; }
.skill-card p { margin: 0; color: var(--muted); font-size: 12px; line-height: 1.55; min-height: 36px; }
.skill-tags { display: flex; align-items: center; gap: 5px; flex-wrap: wrap; }
.skill-triggers { display: flex; align-items: center; gap: 5px; color: var(--faint); font-size: 10.5px; border-top: 1px solid var(--line); padding-top: 8px; }
.add-card { align-items: center; justify-content: center; text-align: center; border-style: dashed; min-height: 180px; color: var(--muted); }
.add-card b { color: var(--ink-2); font-size: 13px; }
.add-card span { font-size: 11.5px; max-width: 220px; }
.add-card:hover { color: var(--brand); }
.skill-card.disabled { opacity: .62; }
.skill-actions { display: flex; align-items: center; gap: 6px; padding-top: 9px; border-top: 1px solid var(--line); }
.form-grid { display: grid; grid-template-columns: 1fr 1fr; gap: 10px; }
.kind-chip { padding: 4px 10px; border-radius: 99px; border: 1px solid var(--line); background: var(--surface-2); color: var(--muted); font-size: 11.5px; }
.kind-chip.active { border-color: var(--brand-line); background: var(--brand-soft); color: var(--brand); }
.hidden-file { display: none; }
@media (max-width: 640px) { .form-grid { grid-template-columns: 1fr; } }
</style>
