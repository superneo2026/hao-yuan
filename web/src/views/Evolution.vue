<script setup>
import { computed, onMounted, reactive, ref, watch } from 'vue'
import { api } from '../api/client'
import { t } from '../i18n'
import Icon from '../components/Icon.vue'
import Pager from '../components/Pager.vue'
import { toast } from '../stores/app'

const PAGE_SIZES = [5, 10, 20, 50]

const overview = ref(null)
const memories = ref([])
const skills = ref([])
const proposals = ref([])
const activity = ref([])
const plugins = ref([])
const policy = ref(null)
const architecture = ref(null)
const modelLayer = ref(null)
const loading = ref(true)
const busy = ref('')
const layerBusy = ref('')
const selectedProfile = ref('')
const memoryForm = reactive({ text: '', scope: 'user', workspace: '' })
const skillFilter = ref('all')
const fileInput = ref(null)
const memoryPage = ref(1)
const memoryPageSize = ref(10)
const memoryTotal = ref(0)
const skillPage = ref(1)
const skillPageSize = ref(10)
const proposalPage = ref(1)
const proposalPageSize = ref(10)
const activityPage = ref(1)
const activityPageSize = ref(10)
const activityTotal = ref(0)
const policyPage = ref(1)
const policyPageSize = ref(10)
const modelSamplePage = ref(1)
const modelSamplePageSize = ref(10)
const modelSamples = ref([])

const settings = computed(() => overview.value?.settings || {})
const counts = computed(() => overview.value?.counts || {})
const enabled = computed(() => !!settings.value.effective_enabled)
const globalEnabled = computed(() => settings.value.global_enabled !== false)

function pluginOf(name) {
  return (plugins.value || []).find((item) => item.name === name)
}

function layerPluginOn(name) {
  const plugin = pluginOf(name)
  return !!(plugin && plugin.enabled && plugin.loaded)
}

const layers = computed(() => [
  {
    key: 'asset',
    name: t('evolution.layerAsset', {}, '资产层'),
    object: t('evolution.assetObject', {}, '记忆 · 技能 · 用户模型'),
    plugin: 'evolution-asset',
    active: enabled.value,
    detail: t('evolution.assetDetail', { memories: counts.value.memories || 0, skills: counts.value.skills || 0 }, '{memories} 条记忆 · {skills} 个技能'),
    note: t('evolution.assetNote', {}, '记得更多：用户在进化中心内开关，也可在插件页停用整个插件。')
  },
  {
    key: 'policy',
    name: t('evolution.layerPolicy', {}, '策略层'),
    object: t('evolution.policyObject', {}, '行动选择 · 失败规避'),
    plugin: 'evolution-policy',
    active: layerPluginOn('evolution-policy') && (policy.value?.settings?.enabled !== false),
    detail: policy.value
      ? t('evolution.policyDetail', { tools: policy.value.counts?.tools || 0, outcomes: policy.value.counts?.outcomes || 0 }, '{tools} 项工具统计 · {outcomes} 次结果')
      : t('evolution.pluginOffOrNotLoaded', {}, '插件已关闭或未加载'),
    note: t('evolution.policyNote', {}, '选得更好：根据历史成功/失败统计注入决策提示。')
  },
  {
    key: 'architecture',
    name: t('evolution.layerArchitecture', {}, '架构层'),
    object: t('evolution.archObject', {}, '运行架构 · Playbook'),
    plugin: 'evolution-architecture',
    active: layerPluginOn('evolution-architecture') && (architecture.value?.settings?.enabled !== false),
    detail: architecture.value
      ? t('evolution.archDetail', { profile: architecture.value.settings?.active_profile || 'balanced' }, '当前架构：{profile}')
      : t('evolution.pluginOffOrNotLoaded', {}, '插件已关闭或未加载'),
    note: t('evolution.archNote', {}, '改运行方式：版本化运行 Playbook、按任务类型切换并支持回滚。')
  },
  {
    key: 'model',
    name: t('evolution.layerModel', {}, '模型层（Demo）'),
    object: t('evolution.modelObject', {}, '本地模型训练 · 待优化上线'),
    plugin: 'evolution-model',
    active: layerPluginOn('evolution-model') && (modelLayer.value?.settings?.enabled !== false),
    detail: modelLayer.value
      ? t('evolution.modelDetail', { samples: modelLayer.value.counts?.samples || 0 }, '已采集 {samples} 条经验样本')
      : t('evolution.pluginOffOrNotLoaded', {}, '插件已关闭或未加载'),
    note: t('evolution.modelNote', {}, '改权重：当前仅打通样本采集/导出链路，Qwen3.5-2B 本地训练待优化上线。')
  }
])

const filteredSkills = computed(() => {
  const rows = skills.value || []
  if (skillFilter.value === 'auto') return rows.filter((item) => item.auto_learned)
  if (skillFilter.value === 'archived') return rows.filter((item) => item.status === 'archived')
  if (skillFilter.value === 'active') return rows.filter((item) => item.status !== 'archived')
  return rows
})

function paged(rows, page, size) {
  const total = rows.length
  const pages = Math.max(1, Math.ceil(total / size))
  const current = Math.min(Math.max(1, page), pages)
  const start = (current - 1) * size
  return { total, pages, page: current, items: rows.slice(start, start + size) }
}

const memoryPages = computed(() => Math.max(1, Math.ceil(memoryTotal.value / memoryPageSize.value)))
const skillPager = computed(() => paged(filteredSkills.value, skillPage.value, skillPageSize.value))
const proposalPager = computed(() => paged(proposals.value, proposalPage.value, proposalPageSize.value))
const activityPages = computed(() => Math.max(1, Math.ceil(activityTotal.value / activityPageSize.value)))
const policyTotal = computed(() => Number(policy.value?.counts?.tools || 0))
const policyPages = computed(() => Math.max(1, Math.ceil(policyTotal.value / policyPageSize.value)))
const modelSampleTotal = computed(() => Number(modelLayer.value?.counts?.samples || 0))
const modelSamplePages = computed(() => Math.max(1, Math.ceil(modelSampleTotal.value / modelSamplePageSize.value)))

watch(skillFilter, () => {
  skillPage.value = 1
})

function safeCall(promise) {
  return promise.catch(() => null)
}

async function load() {
  loading.value = true
  try {
    const memoryOffset = (memoryPage.value - 1) * memoryPageSize.value
    const activityOffset = (activityPage.value - 1) * activityPageSize.value
    const policyOffset = (policyPage.value - 1) * policyPageSize.value
    const sampleOffset = (modelSamplePage.value - 1) * modelSamplePageSize.value
    const [ov, mem, sk, prop, act, pl, pol, arch, mod, ms] = await Promise.all([
      api.evolutionOverview(),
      api.evolutionMemories({ limit: memoryPageSize.value, offset: memoryOffset }),
      api.evolutionSkills(),
      api.evolutionProposals({ status: 'pending' }),
      api.evolutionActivity({ limit: activityPageSize.value, offset: activityOffset }),
      safeCall(api.plugins()),
      safeCall(api.evolutionPolicyOverview({ limit: policyPageSize.value, offset: policyOffset })),
      safeCall(api.evolutionArchOverview()),
      safeCall(api.evolutionModelOverview()),
      safeCall(api.evolutionModelSamples({ limit: modelSamplePageSize.value, offset: sampleOffset }))
    ])
    overview.value = ov
    memoryTotal.value = Number(ov?.counts?.memories || 0)
    const memPages = Math.max(1, Math.ceil(memoryTotal.value / memoryPageSize.value))
    if (memoryPage.value > memPages) {
      memoryPage.value = memPages
      const rows = await safeCall(api.evolutionMemories({ limit: memoryPageSize.value, offset: (memPages - 1) * memoryPageSize.value }))
      memories.value = rows || []
    } else {
      memories.value = mem || []
    }
    activityTotal.value = Number(ov?.counts?.mutations || 0)
    const actPages = Math.max(1, Math.ceil(activityTotal.value / activityPageSize.value))
    if (activityPage.value > actPages) {
      activityPage.value = actPages
      const rows = await safeCall(api.evolutionActivity({ limit: activityPageSize.value, offset: (actPages - 1) * activityPageSize.value }))
      activity.value = rows || []
    } else {
      activity.value = act || []
    }
    skills.value = sk || []
    proposals.value = prop || []
    plugins.value = pl || []
    policy.value = pol || null
    if (pol) {
      const total = Number(pol.counts?.tools || 0)
      const pages = Math.max(1, Math.ceil(total / policyPageSize.value))
      if (policyPage.value > pages) {
        policyPage.value = pages
        const rows = await safeCall(api.evolutionPolicyOverview({ limit: policyPageSize.value, offset: (pages - 1) * policyPageSize.value }))
        if (rows) policy.value = rows
      }
    }
    architecture.value = arch || null
    modelLayer.value = mod || null
    modelSamples.value = ms || mod?.recent_samples || []
    const sampleTotal = Number(mod?.counts?.samples || 0)
    const samplePages = Math.max(1, Math.ceil(sampleTotal / modelSamplePageSize.value))
    if (modelSamplePage.value > samplePages) {
      modelSamplePage.value = samplePages
      const rows = await safeCall(api.evolutionModelSamples({ limit: modelSamplePageSize.value, offset: (samplePages - 1) * modelSamplePageSize.value }))
      modelSamples.value = rows || mod?.recent_samples || []
    }
    if (arch?.settings?.active_profile) selectedProfile.value = arch.settings.active_profile
  } catch (error) {
    toast(error.message, 'bad')
  } finally {
    loading.value = false
  }
}

async function loadMemories() {
  try {
    const offset = (memoryPage.value - 1) * memoryPageSize.value
    memories.value = (await api.evolutionMemories({ limit: memoryPageSize.value, offset })) || []
  } catch (error) {
    toast(error.message, 'bad')
  }
}

function changeMemoryPage(page) {
  memoryPage.value = page
  loadMemories()
}

function changeMemoryPageSize(size) {
  memoryPageSize.value = size
  memoryPage.value = 1
  loadMemories()
}

async function loadActivity() {
  try {
    const offset = (activityPage.value - 1) * activityPageSize.value
    activity.value = (await api.evolutionActivity({ limit: activityPageSize.value, offset })) || []
  } catch (error) {
    toast(error.message, 'bad')
  }
}

function changeActivityPage(page) {
  activityPage.value = page
  loadActivity()
}

function changeActivityPageSize(size) {
  activityPageSize.value = size
  activityPage.value = 1
  loadActivity()
}

function changeSkillPageSize(size) {
  skillPageSize.value = size
  skillPage.value = 1
}

function changeProposalPageSize(size) {
  proposalPageSize.value = size
  proposalPage.value = 1
}

async function loadPolicy() {
  try {
    const offset = (policyPage.value - 1) * policyPageSize.value
    policy.value = (await api.evolutionPolicyOverview({ limit: policyPageSize.value, offset })) || null
  } catch (error) {
    toast(error.message, 'bad')
  }
}

function changePolicyPage(page) {
  policyPage.value = page
  loadPolicy()
}

function changePolicyPageSize(size) {
  policyPageSize.value = size
  policyPage.value = 1
  loadPolicy()
}

async function loadModelSamples() {
  try {
    const offset = (modelSamplePage.value - 1) * modelSamplePageSize.value
    modelSamples.value = (await api.evolutionModelSamples({ limit: modelSamplePageSize.value, offset })) || []
  } catch (error) {
    toast(error.message, 'bad')
  }
}

function changeModelSamplePage(page) {
  modelSamplePage.value = page
  loadModelSamples()
}

function changeModelSamplePageSize(size) {
  modelSamplePageSize.value = size
  modelSamplePage.value = 1
  loadModelSamples()
}

async function toggleLayer(pluginName) {
  const plugin = pluginOf(pluginName)
  const next = !(plugin && plugin.enabled && plugin.loaded)
  layerBusy.value = pluginName
  try {
    const result = await api.togglePlugin(pluginName, next)
    toast(
      result?.error ? (result.message || result.error) : (next ? t('evolution.layerOnToast', {}, '自进化层已开启') : t('evolution.layerOffToast', {}, '自进化层已关闭')),
      result?.error ? 'warn' : 'good',
      5000
    )
    await load()
  } catch (error) {
    toast(error.message, 'bad')
  } finally {
    layerBusy.value = ''
  }
}

async function resetPolicy() {
  if (!window.confirm(t('evolution.resetPolicyConfirm', {}, '清空策略层统计数据？'))) return
  try {
    await api.evolutionPolicyReset()
    toast(t('evolution.policyReset', {}, '策略层统计已清空'), 'good')
    await load()
  } catch (error) {
    toast(error.message, 'bad')
  }
}

async function applyProfile() {
  if (!selectedProfile.value) return
  try {
    await api.evolutionArchSaveSettings({ active_profile: selectedProfile.value })
    toast(t('evolution.archSwitched', {}, '架构配置已切换'), 'good')
    await load()
  } catch (error) {
    toast(error.message, 'bad')
  }
}

async function rollbackArch() {
  try {
    await api.evolutionArchRollback()
    toast(t('evolution.archRolledBack', {}, '架构配置已回滚'), 'good')
    await load()
  } catch (error) {
    toast(error.message, 'bad')
  }
}

async function resolveArchSuggestion(item, apply) {
  try {
    if (apply) await api.evolutionArchApply(item.id)
    else await api.evolutionArchReject(item.id)
    toast(apply ? t('evolution.archSuggestionApplied', {}, '架构建议已应用') : t('evolution.archSuggestionRejected', {}, '架构建议已拒绝'), 'good')
    await load()
  } catch (error) {
    toast(error.message, 'bad')
  }
}

async function exportExperience() {
  try {
    const result = await api.evolutionModelExport()
    toast(t('evolution.samplesExported', { count: result?.count || 0 }, '已导出 {count} 条经验样本'), 'good')
    await load()
  } catch (error) {
    toast(error.message, 'bad')
  }
}

async function trainModel() {
  try {
    await api.evolutionModelTrain()
    toast(t('evolution.trainPending', {}, '模型层训练待优化上线（Demo 链路仅采集与导出样本）'), 'warn', 6000)
    await load()
  } catch (error) {
    toast(error.message, 'bad')
  }
}

async function toggleSetting(key) {
  const next = !settings.value[key]
  busy.value = key
  try {
    const data = await api.evolutionSaveSettings({ [key]: next })
    if (overview.value) overview.value.settings = data
    toast(next ? t('evolution.enabledToast', {}, '已开启') : t('evolution.disabledToast', {}, '已关闭'), 'good')
  } catch (error) {
    toast(error.message, 'bad')
  } finally {
    busy.value = ''
  }
}

async function addMemory() {
  const text = memoryForm.text.trim()
  if (!text) return
  busy.value = 'memory'
  try {
    await api.evolutionAddMemory({ text, scope: memoryForm.scope, workspace: memoryForm.workspace })
    memoryForm.text = ''
    memoryPage.value = 1
    toast(t('evolution.memorySaved', {}, '记忆已保存'), 'good')
    await load()
  } catch (error) {
    toast(error.message, 'bad')
  } finally {
    busy.value = ''
  }
}

async function togglePin(memory) {
  try {
    await api.evolutionUpdateMemory(memory.id, { pinned: !memory.pinned })
    await load()
  } catch (error) {
    toast(error.message, 'bad')
  }
}

async function removeMemory(memory) {
  if (!window.confirm(t('evolution.deleteMemoryConfirm', { text: memory.text.slice(0, 40) }, '删除这条记忆？'))) return
  try {
    await api.evolutionDeleteMemory(memory.id)
    toast(t('evolution.memoryDeleted', {}, '记忆已删除'), 'info')
    await load()
  } catch (error) {
    toast(error.message, 'bad')
  }
}

async function archiveSkill(skill) {
  if (!window.confirm(t('evolution.archiveSkillConfirm', { name: skill.title || skill.name }, '归档该技能？可随时恢复。'))) return
  try {
    await api.evolutionArchiveSkill(skill.name)
    toast(t('evolution.skillArchived', {}, '技能已归档'), 'info')
    await load()
  } catch (error) {
    toast(error.message, 'bad')
  }
}

async function restoreSkill(skill) {
  try {
    await api.evolutionRestoreSkill(skill.name)
    toast(t('evolution.skillRestored', {}, '技能已恢复'), 'good')
    await load()
  } catch (error) {
    toast(error.message, 'bad')
  }
}

async function rollbackSkill(skill) {
  if (!window.confirm(t('evolution.rollbackSkillConfirm', { name: skill.title || skill.name }, '回滚到上一版本？'))) return
  try {
    await api.evolutionRollbackSkill(skill.name)
    toast(t('evolution.skillRolledBack', {}, '技能已回滚'), 'good')
    await load()
  } catch (error) {
    toast(error.message, 'bad')
  }
}

async function approveProposal(item) {
  try {
    await api.evolutionApproveProposal(item.id)
    toast(t('evolution.proposalApproved', {}, '已采纳'), 'good')
    await load()
  } catch (error) {
    toast(error.message, 'bad')
  }
}

async function rejectProposal(item) {
  try {
    await api.evolutionRejectProposal(item.id)
    toast(t('evolution.proposalRejected', {}, '已拒绝'), 'info')
    await load()
  } catch (error) {
    toast(error.message, 'bad')
  }
}

async function runCurator() {
  busy.value = 'curator'
  try {
    const result = await api.evolutionRunCurator({})
    toast(t('evolution.curatorDone', { archived: result?.archived || 0 }, '整理完成'), 'good')
    await load()
  } catch (error) {
    toast(error.message, 'bad')
  } finally {
    busy.value = ''
  }
}

async function exportData() {
  try {
    const data = await api.evolutionExport()
    const blob = new Blob([JSON.stringify(data, null, 2)], { type: 'application/json' })
    const url = URL.createObjectURL(blob)
    const link = document.createElement('a')
    link.href = url
    link.download = 'haoyuan-evolution-export.json'
    document.body.appendChild(link)
    link.click()
    link.remove()
    URL.revokeObjectURL(url)
  } catch (error) {
    toast(error.message, 'bad')
  }
}

async function importFile(event) {
  const file = event.target.files?.[0]
  if (!file) return
  try {
    const text = await file.text()
    const data = JSON.parse(text)
    const result = await api.evolutionImport(data)
    toast(t('evolution.imported', { imported: result?.imported || 0, skipped: result?.skipped || 0 }, '导入完成'), 'good')
    await load()
  } catch (error) {
    toast(error.message, 'bad')
  } finally {
    if (fileInput.value) fileInput.value.value = ''
  }
}

function proposalTitle(item) {
  if (item.kind === 'memory') return t('evolution.proposalMemory', {}, '记忆候选')
  if (item.kind === 'skill') return t('evolution.proposalSkill', {}, '技能草稿')
  return item.kind
}

function proposalText(item) {
  const payload = item.payload || {}
  if (item.kind === 'memory') return payload.text || ''
  return `${payload.title || payload.name || ''} — ${payload.description || ''}`
}

function actionLabel(item) {
  return `${item.actor} · ${item.action}`
}

onMounted(load)
</script>

<template>
  <div class="page evo-page">
    <header class="evo-hero">
      <div class="hero-orb orb-a"></div>
      <div class="hero-orb orb-b"></div>
      <div class="hero-main">
        <div class="hero-copy">
          <span class="hero-eyebrow"><Icon name="sparkles" :size="13" /> {{ t('evolution.kicker', {}, '自进化') }} · HY-EVOLVE</span>
          <div class="hero-title-row">
            <h1>{{ t('evolution.title', {}, '进化中心') }}</h1>
            <span class="experimental-badge" :title="t('evolution.experimentalHint', {}, '实验性功能，仍在测试与演进中，可能不稳定或随时变更，请勿用于生产环境。')">
              {{ t('evolution.experimental', {}, '实验性') }}
            </span>
          </div>
          <p>{{ t('evolution.subtitle', {}, '豪源在成功任务后沉淀记忆与技能，全部可见、可编辑、可回滚。') }}</p>
          <p class="hero-experimental-note">{{ t('evolution.experimentalHint', {}, '实验性功能，仍在测试与演进中，可能不稳定或随时变更，请勿用于生产环境。') }}</p>
        </div>
        <div class="hero-actions">
          <button class="btn hero-btn primary" :disabled="busy === 'curator' || !enabled" @click="runCurator">
            <Icon name="play" :size="14" /> {{ t('evolution.runCurator', {}, '立即整理') }}
          </button>
          <button class="btn hero-btn" @click="exportData"><Icon name="download" :size="14" /> {{ t('evolution.export', {}, '导出') }}</button>
          <button class="btn hero-btn" @click="fileInput?.click()"><Icon name="plus" :size="14" /> {{ t('evolution.import', {}, '导入') }}</button>
          <input ref="fileInput" type="file" accept="application/json" style="display: none" @change="importFile" />
          <button class="btn hero-btn" @click="load"><Icon name="refresh" :size="14" /> {{ t('evolution.refresh', {}, '刷新') }}</button>
        </div>
      </div>
      <div class="hero-stats">
        <div class="hero-stat">
          <span class="hero-stat-icon"><Icon name="brain" :size="17" /></span>
          <div><b>{{ counts.memories || 0 }}</b><span>{{ t('evolution.memoryCount', {}, '长期记忆') }}</span></div>
        </div>
        <div class="hero-stat">
          <span class="hero-stat-icon color-b"><Icon name="sparkles" :size="17" /></span>
          <div><b>{{ counts.skills || 0 }}</b><span>{{ t('evolution.skillCount', {}, '生效技能') }}</span></div>
        </div>
        <div class="hero-stat">
          <span class="hero-stat-icon color-c"><Icon name="archive" :size="17" /></span>
          <div><b>{{ counts.proposals || 0 }}</b><span>{{ t('evolution.proposalCount', {}, '待确认提案') }}</span></div>
        </div>
        <div class="hero-stat">
          <span class="hero-stat-icon color-d"><Icon name="activity" :size="17" /></span>
          <div><b>{{ counts.signals || 0 }}</b><span>{{ t('evolution.signalCount', {}, '学习信号') }}</span></div>
        </div>
      </div>
    </header>

    <div v-if="!globalEnabled" class="evo-banner warn">
      <Icon name="shield" :size="16" />
      {{ t('evolution.globalOff', {}, '已通过环境变量 HAOYUAN_EVOLUTION=0 全局关闭；移除该变量并重启后可重新开启。') }}
    </div>

    <section class="evo-section">
      <div class="section-head">
        <div>
          <h2>{{ t('evolution.layersTitle', {}, '四层自进化') }}</h2>
          <p>{{ t('evolution.layersSubtitle', {}, '越往下越深：资产层记得更多，策略层选得更好，架构层改运行方式，模型层改权重。每层独立插件、独立开关。') }}</p>
        </div>
        <span class="section-chip" :class="{ on: enabled }">{{ enabled ? t('evolution.running', {}, '自进化运行中') : t('evolution.stopped', {}, '自进化已关闭') }}</span>
      </div>
      <div class="layer-grid">
        <article
          v-for="(layer, index) in layers"
          :key="layer.key"
          class="layer-card"
          :class="[`layer-${layer.key}`, { on: layer.active }]"
        >
          <div class="layer-head">
            <span class="layer-icon">
              <Icon
                :name="layer.key === 'asset' ? 'brain' : layer.key === 'policy' ? 'zap' : layer.key === 'architecture' ? 'layers' : 'sparkles'"
                :size="18"
              />
            </span>
            <span class="layer-index">0{{ index + 1 }}</span>
          </div>
          <div class="layer-title-row">
            <h3>{{ layer.name }}</h3>
            <span class="status-dot" :class="{ on: layer.active }"></span>
          </div>
          <p class="layer-object">{{ layer.object }}</p>
          <div class="layer-detail-pill">{{ layer.detail }}</div>
          <p class="layer-note">{{ layer.note }}</p>
          <button
            v-if="layer.key === 'asset'"
            class="layer-toggle"
            :class="{ off: !layer.active }"
            :disabled="!!busy || !globalEnabled"
            @click="toggleSetting('enabled')"
          >
            <span class="toggle-dot"></span>{{ layer.active ? t('evolution.enabledClickClose', {}, '已启用 · 点击关闭') : t('evolution.disabledClickOpen', {}, '已关闭 · 点击开启') }}
          </button>
          <button
            v-else
            class="layer-toggle"
            :class="{ off: !layer.active }"
            :disabled="layerBusy === layer.plugin"
            @click="toggleLayer(layer.plugin)"
          >
            <span class="toggle-dot"></span>{{ layerBusy === layer.plugin ? t('evolution.processing', {}, '处理中…') : layer.active ? t('evolution.enabledClickClose', {}, '已启用 · 点击关闭') : t('evolution.disabledClickOpen', {}, '已关闭 · 点击开启') }}
          </button>
        </article>
      </div>
    </section>

    <section class="evo-panel">
      <div class="panel-head">
        <div class="panel-title">
          <span class="panel-icon"><Icon name="brain" :size="16" /></span>
          <div>
            <h2>{{ t('evolution.assetConsole', {}, '资产层控制台') }}</h2>
            <p>{{ enabled ? t('evolution.assetConsoleOn', {}, '自动沉淀记忆与技能；任何变更都可编辑、归档或回滚。') : t('evolution.assetConsoleOff', {}, '资产层已关闭：不注入记忆、不生成技能、不采集学习信号。') }}</p>
          </div>
        </div>
        <div class="switch-row">
          <button class="mini-switch" :class="{ on: settings.enabled }" :disabled="!!busy || !globalEnabled" @click="toggleSetting('enabled')">
            <span class="ms-track"><span class="ms-knob"></span></span>{{ t('evolution.master', {}, '总开关') }}
          </button>
          <button class="mini-switch" :class="{ on: settings.memory_enabled }" :disabled="!!busy" @click="toggleSetting('memory_enabled')">
            <span class="ms-track"><span class="ms-knob"></span></span>{{ t('evolution.memorySwitch', {}, '长期记忆') }}
          </button>
          <button class="mini-switch" :class="{ on: settings.memory_auto }" :disabled="!!busy" @click="toggleSetting('memory_auto')">
            <span class="ms-track"><span class="ms-knob"></span></span>{{ t('evolution.memoryAutoShort', {}, '自动保存') }}
          </button>
          <button class="mini-switch" :class="{ on: settings.skills_enabled }" :disabled="!!busy" @click="toggleSetting('skills_enabled')">
            <span class="ms-track"><span class="ms-knob"></span></span>{{ t('evolution.skillsSwitch', {}, '技能自沉淀') }}
          </button>
          <button class="mini-switch" :class="{ on: settings.skills_auto }" :disabled="!!busy" @click="toggleSetting('skills_auto')">
            <span class="ms-track"><span class="ms-knob"></span></span>{{ t('evolution.skillsAutoShort', {}, '自动激活') }}
          </button>
        </div>
      </div>

      <div class="asset-grid">
        <section class="panel-card">
          <div class="card-head">
            <div>
              <h3>{{ t('evolution.memoryTitle', {}, '长期记忆') }}</h3>
              <p>{{ t('evolution.memoryDesc', {}, '偏好、纠错与项目约定；下次任务自动参考，可随时编辑或删除。') }}</p>
            </div>
            <span class="count-pill">{{ memoryTotal }}</span>
          </div>
          <div class="memory-form">
            <textarea v-model="memoryForm.text" class="input evo-input" rows="2" :placeholder="t('evolution.memoryPlaceholder', {}, '例如：以后回答默认用中文，代码注释保持简洁。')" />
            <div class="form-row">
              <select v-model="memoryForm.scope" class="input evo-input scope-select">
                <option value="user">{{ t('evolution.scopeUser', {}, '用户偏好') }}</option>
                <option value="project">{{ t('evolution.scopeProject', {}, '项目约定') }}</option>
              </select>
              <input v-if="memoryForm.scope === 'project'" v-model="memoryForm.workspace" class="input evo-input" :placeholder="t('evolution.workspacePlaceholder', {}, '项目工作区路径')" />
              <button class="btn primary add-btn" :disabled="busy === 'memory' || !memoryForm.text.trim()" @click="addMemory">
                <Icon name="plus" :size="14" /> {{ t('evolution.addMemory', {}, '添加记忆') }}
              </button>
            </div>
          </div>
          <div class="list">
            <div v-for="memory in memories" :key="memory.id" class="row-item">
              <div class="row-main">
                <div class="row-text">{{ memory.text }}</div>
                <div class="row-meta">
                  <span class="tag">{{ memory.scope === 'project' ? t('evolution.scopeProject', {}, '项目约定') : t('evolution.scopeUser', {}, '用户偏好') }}</span>
                  <span class="tag subtle">{{ memory.source }}</span>
                  <span v-if="memory.pinned" class="tag pin">{{ t('evolution.pinned', {}, '已置顶') }}</span>
                </div>
              </div>
              <div class="row-actions">
                <button class="icon-btn" :title="t('evolution.pin', {}, '置顶/取消')" @click="togglePin(memory)"><Icon name="sparkles" :size="14" /></button>
                <button class="icon-btn danger" :title="t('evolution.delete', {}, '删除')" @click="removeMemory(memory)"><Icon name="trash" :size="14" /></button>
              </div>
            </div>
            <div v-if="!memories.length" class="empty">
              <span class="empty-icon"><Icon name="brain" :size="20" /></span>
              <p>{{ t('evolution.noMemory', {}, '暂无记忆。告诉豪源“记住…”，或在任务后自动沉淀。') }}</p>
            </div>
          </div>
          <Pager
            :page="memoryPage"
            :pages="memoryPages"
            :total="memoryTotal"
            :page-size="memoryPageSize"
            :sizes="PAGE_SIZES"
            @update:page="changeMemoryPage"
            @change-size="changeMemoryPageSize"
          />
        </section>

        <section class="panel-card">
          <div class="card-head">
            <div>
              <h3>{{ t('evolution.skillsTitle', {}, '技能与自动沉淀') }}</h3>
              <p>{{ t('evolution.skillsDesc', {}, '成功任务会沉淀 SKILL.md；可归档、恢复或回滚上一版本。') }}</p>
            </div>
            <div class="segmented">
              <button :class="{ active: skillFilter === 'all' }" @click="skillFilter = 'all'">{{ t('evolution.all', {}, '全部') }}</button>
              <button :class="{ active: skillFilter === 'auto' }" @click="skillFilter = 'auto'">{{ t('evolution.autoLearned', {}, '自动学习') }}</button>
              <button :class="{ active: skillFilter === 'archived' }" @click="skillFilter = 'archived'">{{ t('evolution.archived', {}, '已归档') }}</button>
            </div>
          </div>
          <div class="list">
            <div v-for="skill in skillPager.items" :key="skill.name" class="row-item">
              <div class="row-main">
                <div class="row-title-line">
                  <span class="row-text">{{ skill.title || skill.name }}</span>
                  <span v-if="skill.auto_learned" class="tag gold">{{ t('evolution.autoLearned', {}, '自动学习') }}</span>
                </div>
                <div class="row-meta">
                  <span class="tag">{{ skill.source }}</span>
                  <span class="tag" :class="skill.status">{{ skill.status }}</span>
                  <span class="tag subtle">{{ t('evolution.usedTimes', { n: skill.use_count || 0 }, '使用 {n} 次') }}</span>
                </div>
                <div class="row-desc">{{ skill.description }}</div>
              </div>
              <div class="row-actions">
                <button v-if="skill.status !== 'archived'" class="icon-btn" :title="t('evolution.archive', {}, '归档')" @click="archiveSkill(skill)"><Icon name="archive" :size="14" /></button>
                <button v-else class="icon-btn" :title="t('evolution.restore', {}, '恢复')" @click="restoreSkill(skill)"><Icon name="rotate-ccw" :size="14" /></button>
                <button v-if="skill.auto_learned || skill.source === 'ai'" class="icon-btn" :title="t('evolution.rollback', {}, '回滚')" @click="rollbackSkill(skill)"><Icon name="rotate-ccw" :size="14" /></button>
              </div>
            </div>
            <div v-if="!filteredSkills.length" class="empty">
              <span class="empty-icon"><Icon name="sparkles" :size="20" /></span>
              <p>{{ t('evolution.noSkills', {}, '暂无技能。') }}</p>
            </div>
          </div>
          <Pager
            :page="skillPage"
            :pages="skillPager.pages"
            :total="skillPager.total"
            :page-size="skillPageSize"
            :sizes="PAGE_SIZES"
            @update:page="skillPage = $event"
            @change-size="changeSkillPageSize"
          />
        </section>

        <section class="panel-card">
          <div class="card-head">
            <div>
              <h3>{{ t('evolution.proposalsTitle', {}, '待确认提案') }}</h3>
              <p>{{ t('evolution.proposalsDesc', {}, '关闭“自动保存/自动激活”时，AI 的学习成果会先出现在这里。') }}</p>
            </div>
            <span class="count-pill" :class="{ warn: proposals.length }">{{ proposals.length }}</span>
          </div>
          <div class="list compact">
            <div v-for="item in proposalPager.items" :key="item.id" class="row-item">
              <div class="row-main">
                <div class="row-text">{{ proposalTitle(item) }}<span v-if="item.name"> · {{ item.name }}</span></div>
                <div class="row-desc">{{ proposalText(item) }}</div>
                <div class="row-meta"><span class="tag subtle">{{ item.reason }}</span></div>
              </div>
              <div class="row-actions">
                <button class="btn tiny primary" @click="approveProposal(item)">{{ t('evolution.approve', {}, '采纳') }}</button>
                <button class="btn tiny" @click="rejectProposal(item)">{{ t('evolution.reject', {}, '拒绝') }}</button>
              </div>
            </div>
            <div v-if="!proposals.length" class="empty">
              <span class="empty-icon"><Icon name="shield" :size="20" /></span>
              <p>{{ t('evolution.noProposals', {}, '暂无待确认提案。') }}</p>
            </div>
          </div>
          <Pager
            :page="proposalPage"
            :pages="proposalPager.pages"
            :total="proposalPager.total"
            :page-size="proposalPageSize"
            :sizes="PAGE_SIZES"
            @update:page="proposalPage = $event"
            @change-size="changeProposalPageSize"
          />
        </section>

        <section class="panel-card">
          <div class="card-head">
            <div>
              <h3>{{ t('evolution.activityTitle', {}, '最近动态') }}</h3>
              <p>{{ t('evolution.activityDesc', {}, '每一次记忆、技能、设置变更都有记录，可追溯可回滚。') }}</p>
            </div>
            <span class="count-pill">{{ activityTotal }}</span>
          </div>
          <div class="list compact">
            <div v-for="item in activity" :key="item.id" class="activity-row">
              <span class="activity-dot"></span>
              <span class="tag">{{ actionLabel(item) }}</span>
              <span class="activity-target">{{ item.target }}</span>
              <span class="activity-time">{{ item.created_at }}</span>
            </div>
            <div v-if="!activity.length" class="empty">
              <span class="empty-icon"><Icon name="activity" :size="20" /></span>
              <p>{{ t('evolution.noActivity', {}, '暂无动态。') }}</p>
            </div>
          </div>
          <Pager
            :page="activityPage"
            :pages="activityPages"
            :total="activityTotal"
            :page-size="activityPageSize"
            :sizes="PAGE_SIZES"
            @update:page="changeActivityPage"
            @change-size="changeActivityPageSize"
          />
        </section>
      </div>
    </section>

    <section class="evo-panel">
      <div class="panel-head">
        <div class="panel-title">
          <span class="panel-icon color-gold"><Icon name="zap" :size="16" /></span>
          <div>
            <h2>{{ t('evolution.policyTitle', {}, '策略层 · 行动选择与失败规避') }}</h2>
            <p>{{ t('evolution.policySubtitle', {}, '根据历史工具成功率/失败率生成安全提示并注入上下文；不修改内核决策逻辑。') }}</p>
          </div>
        </div>
        <div class="row" style="gap: 8px; align-items: center">
          <span class="section-chip" :class="{ on: layerPluginOn('evolution-policy') }">{{ layerPluginOn('evolution-policy') ? t('evolution.pluginLoaded', {}, '插件已加载') : t('evolution.pluginClosed', {}, '插件已关闭') }}</span>
          <button class="btn sm" :disabled="!policy" @click="resetPolicy">{{ t('evolution.clearStats', {}, '清空统计') }}</button>
        </div>
      </div>
      <template v-if="policy">
        <div class="mini-stats">
          <div><b>{{ policy.counts?.tools || 0 }}</b><span>{{ t('evolution.toolStats', {}, '工具统计') }}</span></div>
          <div><b>{{ policy.counts?.outcomes || 0 }}</b><span>{{ t('evolution.taskResults', {}, '任务结果') }}</span></div>
          <div><b>{{ policy.counts?.successes || 0 }}</b><span>{{ t('evolution.successCount', {}, '成功次数') }}</span></div>
        </div>
        <div class="hint-grid">
          <div v-for="row in policy.tool_stats || []" :key="`${row.task_type}-${row.tool}`" class="hint-card">
            <div class="hint-task">
              <span class="tag gold">{{ row.task_type }}</span>
              <span class="tag subtle">{{ row.tool }}</span>
            </div>
            <p>{{ t('evolution.policyStatLine', { attempts: row.attempts, successes: row.successes, failures: row.failures, rate: Math.round((row.success_rate || 0) * 100) }, '试验 {attempts} 次 · 成功 {successes} · 失败 {failures} · 成功率 {rate}%') }}</p>
          </div>
          <div v-if="!(policy.tool_stats || []).length" class="empty wide-empty">
            <span class="empty-icon"><Icon name="zap" :size="20" /></span>
            <p>{{ t('evolution.policyEmpty', {}, '暂无足够样本。完成同类任务后会自动学习工具成功率与失败规避策略。') }}</p>
          </div>
        </div>
        <Pager
          :page="policyPage"
          :pages="policyPages"
          :total="policyTotal"
          :page-size="policyPageSize"
          :sizes="PAGE_SIZES"
          @update:page="changePolicyPage"
          @change-size="changePolicyPageSize"
        />
      </template>
      <div v-else class="empty wide-empty">
        <span class="empty-icon"><Icon name="zap" :size="20" /></span>
        <p>{{ t('evolution.policyOffHint', {}, '策略层插件未启用。点击上方四层卡片中的“开启该层插件”。') }}</p>
      </div>
    </section>

    <section class="evo-panel">
      <div class="panel-head">
        <div class="panel-title">
          <span class="panel-icon color-teal"><Icon name="layers" :size="16" /></span>
          <div>
            <h2>{{ t('evolution.archTitle', {}, '架构层 · 运行 Playbook') }}</h2>
            <p>{{ t('evolution.archSubtitle', {}, '版本化运行架构，按任务类型分配，支持建议、切换与回滚。') }}</p>
          </div>
        </div>
        <div class="row" style="gap: 8px; align-items: center">
          <span class="section-chip" :class="{ on: layerPluginOn('evolution-architecture') }">{{ layerPluginOn('evolution-architecture') ? t('evolution.pluginLoaded', {}, '插件已加载') : t('evolution.pluginClosed', {}, '插件已关闭') }}</span>
          <button class="btn sm" :disabled="!architecture" @click="rollbackArch">{{ t('evolution.rollbackArch', {}, '回滚架构') }}</button>
        </div>
      </div>
      <template v-if="architecture">
        <div class="profile-grid">
          <button
            v-for="item in architecture.profiles"
            :key="item.name"
            class="profile-card"
            :class="{ selected: selectedProfile === item.name, current: architecture.settings?.active_profile === item.name }"
            @click="selectedProfile = item.name"
          >
            <div class="profile-head">
              <b>{{ item.title }}</b>
              <span v-if="architecture.settings?.active_profile === item.name" class="tag pin">{{ t('evolution.current', {}, '当前') }}</span>
            </div>
            <span class="profile-name">{{ item.name }}</span>
            <p>{{ t('evolution.profileDesc_' + item.name, {}, item.description) }}</p>
          </button>
        </div>
        <div class="profile-actions">
          <span>{{ t('evolution.currentProfile', {}, '当前架构') }}：<b>{{ architecture.settings?.active_profile || 'balanced' }}</b></span>
          <button class="btn primary sm" :disabled="selectedProfile === architecture.settings?.active_profile" @click="applyProfile">{{ t('evolution.applySelectedProfile', {}, '应用所选架构') }}</button>
        </div>
        <div v-if="architecture.suggestions?.length" class="suggestion-list">
          <div v-for="item in architecture.suggestions" :key="item.id" class="suggestion-row">
            <div>
              <b>{{ t('evolution.suggestionLine', { task: item.task_type, from: item.from_profile, to: item.to_profile }, '建议：{task} 从 {from} 切到 {to}') }}</b>
            </div>
            <div class="row-actions">
              <button class="btn tiny primary" @click="resolveArchSuggestion(item, true)">{{ t('evolution.apply', {}, '应用') }}</button>
              <button class="btn tiny" @click="resolveArchSuggestion(item, false)">{{ t('evolution.ignore', {}, '忽略') }}</button>
            </div>
          </div>
        </div>
      </template>
      <div v-else class="empty wide-empty">
        <span class="empty-icon"><Icon name="layers" :size="20" /></span>
        <p>{{ t('evolution.archOffHint', {}, '架构层插件未启用。点击上方四层卡片中的“开启该层插件”。') }}</p>
      </div>
    </section>

    <section class="evo-panel model-panel">
      <div class="panel-head">
        <div class="panel-title">
          <span class="panel-icon color-violet"><Icon name="sparkles" :size="16" /></span>
          <div>
            <h2>{{ t('evolution.modelTitle', {}, '模型层 · 本地模型自进化') }} <span class="demo-badge">{{ t('evolution.modelDemoBadge', {}, 'Demo · 待优化上线') }}</span></h2>
            <p>{{ t('evolution.modelPendingNote', {}, '模型层训练待优化上线：当前仅采集真实案例并导出 JSONL。') }}</p>
          </div>
        </div>
        <div class="row" style="gap: 8px; align-items: center">
          <span class="section-chip" :class="{ on: layerPluginOn('evolution-model') }">{{ layerPluginOn('evolution-model') ? t('evolution.pluginLoaded', {}, '插件已加载') : t('evolution.pluginClosed', {}, '插件已关闭') }}</span>
          <button class="btn sm" :disabled="!modelLayer" @click="exportExperience">{{ t('evolution.exportSamples', {}, '导出样本') }}</button>
          <button class="btn primary sm" :disabled="!modelLayer" @click="trainModel">{{ t('evolution.startTrainDemo', {}, '启动训练（占位）') }}</button>
        </div>
      </div>
      <template v-if="modelLayer">
        <div class="mini-stats">
          <div><b>{{ modelLayer.counts?.samples || 0 }}</b><span>{{ t('evolution.sampleCount', {}, '经验样本') }}</span></div>
          <div><b>{{ modelLayer.settings?.base_model || 'Qwen3.5-2B' }}</b><span>{{ t('evolution.targetModel', {}, '目标本地模型') }}</span></div>
          <div><b>{{ modelLayer.exports?.length || 0 }}</b><span>{{ t('evolution.exportRecords', {}, '导出记录') }}</span></div>
        </div>
        <div class="sample-list">
          <div v-for="row in modelSamples" :key="row.id" class="sample-row">
            <div class="sample-head">
              <span class="tag">{{ row.task_type }}</span>
              <span class="tag" :class="row.success ? 'good' : 'bad'">{{ row.success ? t('evolution.success', {}, '成功') : t('evolution.failed', {}, '失败') }}</span>
              <span class="activity-time">{{ row.created_at }}</span>
            </div>
            <p>{{ (row.user_text || '').slice(0, 160) }}</p>
          </div>
          <div v-if="!modelLayer.counts?.samples" class="empty wide-empty">
            <span class="empty-icon"><Icon name="sparkles" :size="20" /></span>
            <p>{{ t('evolution.modelEmpty', {}, '暂无样本。开启模型层插件后，完成真实任务会自动采集训练样本。') }}</p>
          </div>
        </div>
        <Pager
          :page="modelSamplePage"
          :pages="modelSamplePages"
          :total="modelSampleTotal"
          :page-size="modelSamplePageSize"
          :sizes="PAGE_SIZES"
          @update:page="changeModelSamplePage"
          @change-size="changeModelSamplePageSize"
        />
      </template>
      <div v-else class="empty wide-empty">
        <span class="empty-icon"><Icon name="sparkles" :size="20" /></span>
        <p>{{ t('evolution.modelOffHint', {}, '模型层插件未启用。点击上方四层卡片中的“开启该层插件”。') }}</p>
      </div>
    </section>
  </div>
</template>

<style scoped>
.evo-page { display: flex; flex-direction: column; gap: 14px; }
.evo-page > * { flex-shrink: 0; }
.evo-hero { position: relative; overflow: hidden; padding: 24px 26px 18px; border-radius: 24px; border: 1px solid color-mix(in srgb, var(--brand) 20%, var(--line)); background: linear-gradient(135deg, color-mix(in srgb, var(--brand) 10%, var(--surface)) 0%, var(--surface) 48%, color-mix(in srgb, var(--brand-2) 8%, var(--surface)) 100%); box-shadow: var(--shadow-card); }
.hero-orb { position: absolute; border-radius: 50%; filter: blur(8px); pointer-events: none; opacity: .55; }
.orb-a { width: 220px; height: 220px; right: -70px; top: -110px; background: radial-gradient(circle, color-mix(in srgb, var(--brand) 38%, transparent), transparent 68%); }
.orb-b { width: 180px; height: 180px; left: 38%; bottom: -120px; background: radial-gradient(circle, color-mix(in srgb, var(--brand-2) 28%, transparent), transparent 70%); }
.hero-main { position: relative; display: flex; align-items: flex-start; justify-content: space-between; gap: 16px; flex-wrap: wrap; }
.hero-copy { min-width: 260px; flex: 1; }
.hero-title-row { display: flex; align-items: center; gap: 10px; flex-wrap: wrap; }
.hero-title-row h1 { margin: 0; }
.experimental-badge { display: inline-flex; align-items: center; padding: 3px 9px; border-radius: 99px; font-size: 11px; font-weight: 650; letter-spacing: .02em; white-space: nowrap; color: #b8730f; background: color-mix(in srgb, #d98a1c 12%, var(--surface)); border: 1px solid color-mix(in srgb, #d98a1c 30%, var(--line)); cursor: help; }
.hero-experimental-note { margin: 5px 0 0; font-size: 11px; line-height: 1.55; color: #b8730f; }
.hero-eyebrow { display: inline-flex; align-items: center; gap: 6px; padding: 4px 10px; border-radius: 99px; font-size: 11px; font-weight: 650; letter-spacing: .04em; color: var(--brand); background: color-mix(in srgb, var(--brand) 12%, transparent); border: 1px solid color-mix(in srgb, var(--brand) 22%, transparent); }
.evo-hero h1 { margin: 10px 0 6px; font-size: clamp(26px, 3vw, 38px); letter-spacing: -.04em; line-height: 1.08; }
.evo-hero p { margin: 0; color: var(--muted); font-size: 13px; max-width: 640px; line-height: 1.65; }
.hero-actions { display: flex; gap: 8px; flex-wrap: wrap; align-items: center; }
.hero-btn { background: color-mix(in srgb, var(--surface) 78%, transparent); backdrop-filter: blur(8px); }
.hero-btn.primary { background: linear-gradient(135deg, var(--brand), color-mix(in srgb, var(--brand) 72%, var(--brand-2))); border-color: transparent; color: #fff; box-shadow: 0 6px 18px color-mix(in srgb, var(--brand) 28%, transparent); }
.hero-btn.primary:hover { filter: brightness(1.06); color: #fff; }
.hero-stats { position: relative; display: grid; grid-template-columns: repeat(4, 1fr); gap: 10px; margin-top: 18px; }
.hero-stat { display: flex; align-items: center; gap: 10px; padding: 11px 12px; border-radius: 14px; background: color-mix(in srgb, var(--surface) 82%, transparent); border: 1px solid color-mix(in srgb, var(--line) 80%, transparent); }
.hero-stat-icon { width: 34px; height: 34px; border-radius: 10px; display: grid; place-items: center; color: var(--brand); background: color-mix(in srgb, var(--brand) 12%, var(--surface)); flex: 0 0 34px; }
.hero-stat-icon.color-b { color: var(--brand-2); background: color-mix(in srgb, var(--brand-2) 12%, var(--surface)); }
.hero-stat-icon.color-c { color: #c27a16; background: color-mix(in srgb, #c27a16 13%, var(--surface)); }
.hero-stat-icon.color-d { color: var(--good); background: color-mix(in srgb, var(--good) 13%, var(--surface)); }
.hero-stat b { display: block; font-size: 20px; line-height: 1.1; letter-spacing: -.03em; }
.hero-stat span { display: block; font-size: 10.5px; color: var(--muted); margin-top: 2px; }
.evo-banner { display: flex; gap: 8px; align-items: center; padding: 11px 14px; border-radius: 13px; font-size: 12.5px; }
.evo-banner.warn { background: color-mix(in srgb, #c27a16 11%, var(--surface)); border: 1px solid color-mix(in srgb, #c27a16 32%, var(--line)); color: var(--ink-2); }
.evo-section { display: flex; flex-direction: column; gap: 10px; }
.section-head { display: flex; align-items: flex-end; justify-content: space-between; gap: 12px; flex-wrap: wrap; padding: 0 2px; }
.section-head h2, .panel-head h2 { margin: 0; font-size: 15px; letter-spacing: -.02em; }
.section-head p, .panel-head p { margin: 3px 0 0; color: var(--muted); font-size: 11.5px; line-height: 1.55; }
.section-chip { display: inline-flex; align-items: center; gap: 6px; padding: 4px 10px; border-radius: 99px; font-size: 11px; color: var(--muted); background: var(--surface-2); border: 1px solid var(--line); white-space: nowrap; }
.section-chip.on { color: var(--good); border-color: color-mix(in srgb, var(--good) 32%, var(--line)); background: color-mix(in srgb, var(--good) 10%, var(--surface)); }
.layer-grid { display: grid; grid-template-columns: repeat(4, 1fr); gap: 11px; }
.layer-card { --accent: var(--brand); position: relative; display: flex; flex-direction: column; gap: 7px; padding: 15px; border-radius: 18px; border: 1px solid var(--line); background: var(--surface); box-shadow: var(--shadow-card); transition: transform .18s ease, border-color .18s ease, box-shadow .18s ease; overflow: hidden; }
.layer-card::before { content: ""; position: absolute; inset: 0 0 auto 0; height: 3px; background: linear-gradient(90deg, var(--accent), color-mix(in srgb, var(--accent) 25%, transparent)); opacity: .35; }
.layer-card.on { border-color: color-mix(in srgb, var(--accent) 40%, var(--line)); }
.layer-card.on::before { opacity: 1; }
.layer-card:hover { transform: translateY(-2px); box-shadow: 0 12px 30px color-mix(in srgb, var(--accent) 12%, transparent); }
.layer-policy { --accent: #d98a1c; }
.layer-architecture { --accent: #0f9b8e; }
.layer-model { --accent: #8b5cf6; }
.layer-head { display: flex; align-items: center; justify-content: space-between; }
.layer-icon { width: 36px; height: 36px; border-radius: 11px; display: grid; place-items: center; color: var(--accent); background: color-mix(in srgb, var(--accent) 12%, var(--surface)); }
.layer-index { font-size: 11px; font-weight: 700; letter-spacing: .06em; color: var(--faint, var(--muted)); font-family: var(--font-mono, monospace); }
.layer-title-row { display: flex; align-items: center; justify-content: space-between; gap: 8px; }
.layer-title-row h3 { margin: 0; font-size: 14.5px; letter-spacing: -.01em; }
.status-dot { width: 8px; height: 8px; border-radius: 50%; background: var(--faint, #a0a8b8); box-shadow: 0 0 0 3px color-mix(in srgb, var(--faint, #a0a8b8) 18%, transparent); }
.status-dot.on { background: var(--good); box-shadow: 0 0 0 3px color-mix(in srgb, var(--good) 18%, transparent); }
.layer-object { margin: 0; font-size: 12px; font-weight: 600; color: var(--ink-2); }
.layer-detail-pill { align-self: flex-start; padding: 3px 8px; border-radius: 7px; font-size: 10.5px; color: var(--accent); background: color-mix(in srgb, var(--accent) 9%, var(--surface)); border: 1px solid color-mix(in srgb, var(--accent) 18%, transparent); }
.layer-note { margin: 0; font-size: 11px; color: var(--muted); line-height: 1.55; flex: 1; }
.layer-toggle { display: inline-flex; align-items: center; justify-content: center; gap: 7px; width: 100%; min-height: 34px; padding: 6px 10px; border-radius: 10px; border: 1px solid color-mix(in srgb, var(--accent) 30%, var(--line)); background: color-mix(in srgb, var(--accent) 10%, var(--surface)); color: var(--accent); font-size: 11.5px; font-weight: 650; cursor: pointer; transition: all .15s ease; }
.layer-toggle:hover { filter: brightness(1.05); }
.layer-toggle.off { border-color: var(--line); background: var(--surface-2); color: var(--muted); }
.layer-toggle:disabled { opacity: .55; cursor: not-allowed; }
.toggle-dot { width: 7px; height: 7px; border-radius: 50%; background: currentColor; }
.evo-panel { padding: 17px; border-radius: 20px; border: 1px solid var(--line); background: var(--surface); box-shadow: var(--shadow-card); }
.panel-head { display: flex; align-items: flex-start; justify-content: space-between; gap: 14px; flex-wrap: wrap; margin-bottom: 14px; }
.panel-title { display: flex; gap: 10px; align-items: flex-start; }
.panel-icon { width: 32px; height: 32px; border-radius: 10px; display: grid; place-items: center; color: var(--brand); background: color-mix(in srgb, var(--brand) 11%, var(--surface)); flex: 0 0 32px; }
.panel-icon.color-gold { color: #d98a1c; background: color-mix(in srgb, #d98a1c 13%, var(--surface)); }
.panel-icon.color-teal { color: #0f9b8e; background: color-mix(in srgb, #0f9b8e 13%, var(--surface)); }
.panel-icon.color-violet { color: #8b5cf6; background: color-mix(in srgb, #8b5cf6 13%, var(--surface)); }
.switch-row { display: flex; gap: 7px; flex-wrap: wrap; }
.mini-switch { display: inline-flex; align-items: center; gap: 6px; height: 30px; padding: 0 10px 0 7px; border-radius: 99px; border: 1px solid var(--line); background: var(--surface-2); color: var(--muted); font-size: 11px; cursor: pointer; transition: all .15s ease; }
.mini-switch:hover { border-color: var(--line-strong, var(--line)); color: var(--ink-2); }
.mini-switch.on { color: var(--ink); border-color: color-mix(in srgb, var(--brand) 35%, var(--line)); background: color-mix(in srgb, var(--brand) 8%, var(--surface)); }
.mini-switch:disabled { opacity: .55; cursor: not-allowed; }
.ms-track { width: 24px; height: 14px; border-radius: 99px; background: color-mix(in srgb, var(--faint, #a0a8b8) 35%, var(--surface)); position: relative; transition: background .15s ease; flex: 0 0 24px; }
.ms-knob { position: absolute; top: 2px; left: 2px; width: 10px; height: 10px; border-radius: 50%; background: var(--surface); box-shadow: 0 1px 3px rgba(0, 0, 0, .2); transition: transform .15s ease; }
.mini-switch.on .ms-track { background: var(--brand); }
.mini-switch.on .ms-knob { transform: translateX(10px); }
.asset-grid { display: grid; grid-template-columns: 1fr 1fr; gap: 12px; }
.panel-card { padding: 14px; border-radius: 15px; border: 1px solid var(--line); background: color-mix(in srgb, var(--surface-2) 45%, var(--surface)); display: flex; flex-direction: column; min-width: 0; }
.card-head { display: flex; align-items: flex-start; justify-content: space-between; gap: 10px; margin-bottom: 11px; }
.card-head h3 { margin: 0; font-size: 13.5px; letter-spacing: -.01em; }
.card-head p { margin: 3px 0 0; color: var(--muted); font-size: 11px; line-height: 1.5; max-width: 520px; }
.count-pill { display: inline-flex; align-items: center; justify-content: center; min-width: 26px; height: 24px; padding: 0 8px; border-radius: 99px; font-size: 11px; font-weight: 650; color: var(--muted); background: var(--surface); border: 1px solid var(--line); }
.count-pill.warn { color: #c27a16; border-color: color-mix(in srgb, #c27a16 35%, var(--line)); background: color-mix(in srgb, #c27a16 10%, var(--surface)); }
.segmented { display: inline-flex; padding: 2px; border-radius: 9px; background: var(--surface-2); border: 1px solid var(--line); flex-shrink: 0; }
.segmented button { height: 24px; padding: 0 8px; border: 0; border-radius: 7px; background: transparent; color: var(--muted); font-size: 10.5px; cursor: pointer; white-space: nowrap; }
.segmented button.active { background: var(--surface); color: var(--ink); box-shadow: 0 1px 4px rgba(0, 0, 0, .08); font-weight: 650; }
.memory-form { display: flex; flex-direction: column; gap: 8px; margin-bottom: 11px; }
.evo-input { border-radius: 10px; font-size: 12px; }
textarea.evo-input { width: 100%; resize: vertical; min-height: 58px; font-family: inherit; line-height: 1.55; padding: 9px 11px; }
.form-row { display: flex; gap: 7px; align-items: center; flex-wrap: wrap; }
.form-row .evo-input { flex: 1; min-width: 120px; height: 34px; }
.form-row .scope-select { flex: 0 0 120px; }
.add-btn { height: 34px; border-radius: 10px; font-size: 12px; padding: 0 12px; }
.list { display: flex; flex-direction: column; gap: 7px; max-height: 330px; overflow-y: auto; padding-right: 2px; }
.list.compact { max-height: 280px; }
.row-item { display: flex; gap: 9px; align-items: flex-start; padding: 10px 11px; border-radius: 11px; border: 1px solid var(--line); background: var(--surface); transition: border-color .15s ease, background .15s ease; }
.row-item:hover { border-color: color-mix(in srgb, var(--brand) 28%, var(--line)); background: color-mix(in srgb, var(--brand) 3%, var(--surface)); }
.row-main { flex: 1; min-width: 0; }
.row-title-line { display: flex; align-items: center; gap: 6px; flex-wrap: wrap; }
.row-text { font-size: 12.5px; font-weight: 550; color: var(--ink); line-height: 1.5; word-break: break-word; }
.row-desc { font-size: 11.5px; color: var(--muted); margin-top: 4px; line-height: 1.55; word-break: break-word; }
.row-meta { display: flex; gap: 5px; flex-wrap: wrap; margin-top: 6px; }
.tag { display: inline-flex; align-items: center; gap: 4px; padding: 2px 7px; border-radius: 6px; background: var(--surface-2); border: 1px solid transparent; color: var(--muted); font-size: 10px; line-height: 1.4; white-space: nowrap; }
.tag.subtle { background: transparent; border-color: var(--line); }
.tag.pin { color: var(--brand); border-color: color-mix(in srgb, var(--brand) 28%, var(--line)); background: color-mix(in srgb, var(--brand) 8%, var(--surface)); }
.tag.gold { color: #b8730f; background: color-mix(in srgb, #d98a1c 11%, var(--surface)); }
.tag.good { color: var(--good); background: color-mix(in srgb, var(--good) 11%, var(--surface)); }
.tag.bad { color: var(--bad, #c53030); background: color-mix(in srgb, var(--bad, #c53030) 10%, var(--surface)); }
.tag.archived { color: var(--faint, var(--muted)); }
.row-actions { display: flex; gap: 4px; flex-shrink: 0; align-items: center; }
.row-actions .icon-btn { width: 28px; height: 28px; border-radius: 8px; }
.row-actions .icon-btn:hover { background: var(--surface-2); color: var(--ink); }
.row-actions .icon-btn.danger:hover { color: var(--bad, #c53030); background: color-mix(in srgb, var(--bad, #c53030) 10%, var(--surface)); }
.btn.tiny { height: 26px; padding: 0 9px; font-size: 11px; border-radius: 8px; }
.btn.sm { height: 30px; padding: 0 11px; font-size: 11.5px; border-radius: 9px; }
.empty { display: flex; flex-direction: column; align-items: center; justify-content: center; gap: 7px; padding: 26px 12px; text-align: center; color: var(--faint, var(--muted)); font-size: 11.5px; line-height: 1.6; }
.empty p { margin: 0; max-width: 360px; }
.empty-icon { width: 38px; height: 38px; border-radius: 12px; display: grid; place-items: center; color: var(--muted); background: var(--surface-2); }
.wide-empty { width: 100%; padding: 20px 12px; }
.activity-row { display: flex; align-items: center; gap: 7px; padding: 8px 9px; border-radius: 9px; font-size: 11px; color: var(--muted); }
.activity-row:hover { background: var(--surface); }
.activity-dot { width: 6px; height: 6px; border-radius: 50%; background: var(--brand); flex: 0 0 6px; }
.activity-target { color: var(--ink-2); font-family: var(--font-mono, monospace); overflow: hidden; text-overflow: ellipsis; white-space: nowrap; flex: 1; }
.activity-time { color: var(--faint, var(--muted)); white-space: nowrap; font-size: 10px; }
.mini-stats { display: grid; grid-template-columns: repeat(3, 1fr); gap: 9px; margin-bottom: 12px; }
.mini-stats > div { padding: 10px 12px; border-radius: 12px; background: var(--surface-2); border: 1px solid var(--line); }
.mini-stats b { display: block; font-size: 16px; letter-spacing: -.02em; color: var(--ink); overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.mini-stats span { display: block; font-size: 10.5px; color: var(--muted); margin-top: 2px; }
.hint-grid { display: grid; grid-template-columns: repeat(2, 1fr); gap: 9px; }
.hint-card { padding: 12px 13px; border-radius: 12px; border: 1px solid var(--line); background: color-mix(in srgb, var(--surface-2) 50%, var(--surface)); }
.hint-task { margin-bottom: 7px; }
.hint-card p { margin: 0 0 6px; font-size: 11.5px; line-height: 1.6; color: var(--ink-2); }
.hint-card p:last-child { margin-bottom: 0; }
.profile-grid { display: grid; grid-template-columns: repeat(4, 1fr); gap: 9px; margin-bottom: 11px; }
.profile-card { text-align: left; padding: 12px 12px 11px; border-radius: 13px; border: 1px solid var(--line); background: color-mix(in srgb, var(--surface-2) 45%, var(--surface)); cursor: pointer; display: flex; flex-direction: column; gap: 4px; transition: all .15s ease; color: var(--ink-2); }
.profile-card:hover { border-color: color-mix(in srgb, var(--brand) 32%, var(--line)); }
.profile-card.selected { border-color: var(--brand); background: color-mix(in srgb, var(--brand) 9%, var(--surface)); box-shadow: 0 0 0 2px color-mix(in srgb, var(--brand) 14%, transparent); }
.profile-card.current { position: relative; }
.profile-head { display: flex; align-items: center; justify-content: space-between; gap: 6px; }
.profile-card b { font-size: 12.5px; color: var(--ink); }
.profile-name { font-size: 10px; font-family: var(--font-mono, monospace); color: var(--brand); }
.profile-card p { margin: 3px 0 0; font-size: 10.5px; color: var(--muted); line-height: 1.5; }
.profile-actions { display: flex; align-items: center; justify-content: space-between; gap: 10px; flex-wrap: wrap; padding: 9px 11px; border-radius: 11px; background: var(--surface-2); border: 1px solid var(--line); font-size: 11.5px; color: var(--muted); }
.profile-actions b { color: var(--ink); }
.suggestion-list { display: flex; flex-direction: column; gap: 7px; margin-top: 10px; }
.suggestion-row { display: flex; align-items: center; justify-content: space-between; gap: 10px; flex-wrap: wrap; padding: 10px 12px; border-radius: 11px; border: 1px solid color-mix(in srgb, #d98a1c 30%, var(--line)); background: color-mix(in srgb, #d98a1c 7%, var(--surface)); }
.suggestion-row b { display: block; font-size: 12px; color: var(--ink-2); }
.suggestion-row span { display: block; margin-top: 2px; font-size: 11px; color: var(--muted); }
.demo-badge { display: inline-flex; align-items: center; padding: 2px 7px; margin-left: 6px; border-radius: 6px; font-size: 10px; font-weight: 600; vertical-align: middle; color: #b8730f; background: color-mix(in srgb, #d98a1c 12%, var(--surface)); border: 1px solid color-mix(in srgb, #d98a1c 26%, var(--line)); }
.sample-list { display: flex; flex-direction: column; gap: 8px; max-height: 290px; overflow-y: auto; }
.sample-row { padding: 10px 12px; border-radius: 11px; border: 1px solid var(--line); background: color-mix(in srgb, var(--surface-2) 45%, var(--surface)); }
.sample-head { display: flex; align-items: center; gap: 6px; flex-wrap: wrap; }
.sample-head .activity-time { margin-left: auto; }
.sample-row p { margin: 6px 0 0; font-size: 11.5px; color: var(--ink-2); line-height: 1.55; word-break: break-word; }
@media (max-width: 1100px) {
  .layer-grid { grid-template-columns: repeat(2, 1fr); }
  .profile-grid { grid-template-columns: repeat(2, 1fr); }
}
@media (max-width: 760px) {
  .evo-hero { padding: 18px 15px 14px; border-radius: 18px; }
  .hero-stats { grid-template-columns: repeat(2, 1fr); gap: 7px; margin-top: 14px; }
  .hero-stat { padding: 9px 10px; }
  .hero-stat b { font-size: 17px; }
  .hero-actions { width: 100%; }
  .hero-btn { flex: 1; min-width: 70px; justify-content: center; }
  .layer-grid { grid-template-columns: 1fr; gap: 9px; }
  .layer-card { padding: 13px; }
  .evo-panel { padding: 13px; border-radius: 16px; }
  .panel-head { gap: 10px; }
  .switch-row { width: 100%; gap: 6px; }
  .mini-switch { flex: 1 1 auto; justify-content: center; }
  .asset-grid { grid-template-columns: 1fr; gap: 10px; }
  .hint-grid { grid-template-columns: 1fr; }
  .profile-grid { grid-template-columns: 1fr 1fr; }
  .mini-stats { gap: 6px; }
  .mini-stats > div { padding: 8px 9px; }
  .list { max-height: 300px; }
  .form-row .scope-select { flex: 0 0 100%; }
  .add-btn { width: 100%; }
  .segmented button { padding: 0 6px; }
  .suggestion-row { flex-direction: column; align-items: stretch; }
  .suggestion-row .row-actions { justify-content: flex-end; }
}
@media (max-width: 460px) {
  .hero-stats { grid-template-columns: 1fr 1fr; }
  .profile-grid { grid-template-columns: 1fr; }
  .card-head { flex-direction: column; }
  .segmented { align-self: flex-start; }
  .row-item { padding: 9px 9px; }
  .activity-row { flex-wrap: wrap; }
  .activity-time { width: 100%; padding-left: 13px; }
}
</style>
