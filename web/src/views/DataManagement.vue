<script setup>
import { computed, onMounted, reactive, ref, watch } from 'vue'
import { api } from '../api/client'
import { toast } from '../stores/app'
import { t } from '../i18n'
import Icon from '../components/Icon.vue'
import Modal from '../components/Modal.vue'
import Markdown from '../components/Markdown.vue'

const tab = ref('manage')

const overview = ref(null)
const loading = ref(false)
const busy = ref(false)
const vacuuming = ref(false)
const defaultDays = ref(7)
const quickDays = [1, 3, 5, 7, 30]
const selection = reactive({})
const results = ref(null)
const confirmOpen = ref(false)
const confirmPayload = ref(null)

const browseTable = ref('')
const browsePage = ref(1)
const browseSize = ref(50)
const browseData = ref(null)
const browseLoading = ref(false)
const browseJump = ref(1)

const conversations = ref(null)
const convLoading = ref(false)
const convQuery = ref('')
const convPage = ref(1)
const convSize = ref(20)
const convJump = ref(1)
const activeSessionId = ref('')
const activeSession = ref(null)
const convMessages = ref([])
const convMsgLoading = ref(false)
const convMsgPage = ref(1)
const convMsgPages = ref(1)
const convMsgTotal = ref(0)
const convMsgSize = ref(40)
const msgJump = ref(1)


const tables = computed(() => overview.value?.tables || [])
const selectableTables = computed(() => tables.value.filter((row) => !row.protected && row.time_column))
const selectedNames = computed(() =>
  tables.value.filter((row) => selection[row.name]?.checked && !row.protected).map((row) => row.name)
)
const selectedWipeCount = computed(() =>
  selectedNames.value.filter((name) => selection[name]?.wipe).length
)

function fmtBytes(value) {
  const size = Number(value || 0)
  if (!size) return '0 B'
  const units = ['B', 'KB', 'MB', 'GB', 'TB']
  let index = 0
  let current = size
  while (current >= 1024 && index < units.length - 1) {
    current /= 1024
    index += 1
  }
  return `${current.toFixed(index === 0 || current >= 10 ? 0 : 1)} ${units[index]}`
}
function fmtNum(value) {
  return Number(value || 0).toLocaleString()
}
function fmtTime(value) {
  return value ? String(value).replace('T', ' ').slice(0, 19) : '—'
}
function timeColumnLabel(row) {
  if (row.protected) return t('data.protected', {}, '受保护')
  if (!row.time_column) return t('data.noTimeColumn', {}, '无时间列')
  return row.time_column
}

async function load() {
  loading.value = true
  try {
    overview.value = await api.dataOverview()
    if (overview.value.keep_days) defaultDays.value = overview.value.keep_days
    syncSelection()
    if (!browseTable.value && tables.value.length) {
      const preferred = tables.value.find((row) => row.name === 'sessions') || tables.value[0]
      browseTable.value = preferred.name
      await loadRows()
    }
  } catch (error) {
    toast(error.message, 'bad')
  } finally {
    loading.value = false
  }
}

function syncSelection() {
  for (const row of tables.value) {
    if (!selection[row.name]) {
      selection[row.name] = {
        checked: !row.protected && Boolean(row.time_column),
        days: defaultDays.value,
        wipe: false
      }
    } else if (!row.protected && row.time_column && !selection[row.name].days) {
      selection[row.name].days = defaultDays.value
    }
  }
}

function setQuickDays(days) {
  defaultDays.value = days
  for (const row of tables.value) {
    if (selection[row.name]?.checked) selection[row.name].days = days
  }
}
function selectAll() {
  for (const row of selectableTables.value) selection[row.name].checked = true
}
function clearSelection() {
  for (const row of tables.value) if (selection[row.name]) selection[row.name].checked = false
}

function buildPayload(dryRun) {
  const perTable = {}
  const truncate = []
  for (const name of selectedNames.value) {
    const entry = selection[name] || {}
    perTable[name] = Number(entry.days) || defaultDays.value
    if (entry.wipe) truncate.push(name)
  }
  return {
    tables: selectedNames.value,
    per_table: perTable,
    truncate,
    keep_days: Number(defaultDays.value) || 0,
    dry_run: dryRun,
    confirm: !dryRun,
    vacuum: false
  }
}

async function preview() {
  if (!selectedNames.value.length) {
    toast(t('data.pickTable', {}, '请先选择要清理的数据表'), 'warn')
    return
  }
  busy.value = true
  try {
    results.value = await api.dataCleanup(buildPayload(true))
  } catch (error) {
    toast(error.message, 'bad')
  } finally {
    busy.value = false
  }
}

function askExecute() {
  if (!selectedNames.value.length) {
    toast(t('data.pickTable', {}, '请先选择要清理的数据表'), 'warn')
    return
  }
  confirmPayload.value = buildPayload(false)
  confirmOpen.value = true
}

async function execute() {
  if (busy.value) return
  busy.value = true
  try {
    results.value = await api.dataCleanup(confirmPayload.value)
    confirmOpen.value = false
    toast(t('data.cleanupDone', { n: results.value.deleted }, `已删除 ${results.value.deleted} 行数据`), 'good')
    await load()
    await loadRows()
  } catch (error) {
    toast(error.message, 'bad')
  } finally {
    busy.value = false
  }
}

async function vacuum() {
  if (vacuuming.value) return
  vacuuming.value = true
  try {
    await api.dataVacuum()
    toast(t('data.vacuumDone', {}, '数据库空间已回收'), 'good')
    await load()
    await loadRows()
  } catch (error) {
    toast(error.message, 'bad')
  } finally {
    vacuuming.value = false
  }
}

async function loadRows() {
  if (!browseTable.value) return
  browseLoading.value = true
  try {
    browseData.value = await api.dataRows(browseTable.value, browsePage.value, browseSize.value)
    browseJump.value = browseData.value.page
  } catch (error) {
    toast(error.message, 'bad')
  } finally {
    browseLoading.value = false
  }
}

function gotoPage(page) {
  if (!browseData.value) return
  const target = Math.min(Math.max(1, Number(page) || 1), browseData.value.pages)
  browsePage.value = target
  browseJump.value = target
  loadRows()
}

function statusLabel(status) {
  if (status === 'ok') return t('data.resultKept', {}, '已按天删除')
  if (status === 'truncate') return t('data.resultWipe', {}, '已清空')
  if (status === 'skipped') return t('data.resultSkipped', {}, '已跳过')
  return t('data.resultError', {}, '失败')
}

watch(browseTable, () => {
  browsePage.value = 1
  loadRows()
})
watch(browseSize, () => {
  browsePage.value = 1
  loadRows()
})
watch(convMsgSize, () => {
  if (activeSessionId.value) loadConversationPage(convMsgPage.value)
})

function switchTab(next) {
  tab.value = next
  if (next === 'chat' && !conversations.value) loadConversations(1)
}

async function loadConversations(page = convPage.value) {
  convLoading.value = true
  convPage.value = page
  try {
    conversations.value = await api.dataConversations({
      page,
      page_size: convSize.value,
      q: convQuery.value
    })
    convPage.value = conversations.value.page
    convJump.value = conversations.value.page
  } catch (error) {
    toast(error.message, 'bad')
  } finally {
    convLoading.value = false
  }
}

function searchConversations() {
  loadConversations(1)
}

function convGoto(page) {
  const target = Math.min(Math.max(1, Number(page) || 1), conversations.value?.pages || 1)
  loadConversations(target)
}

async function openConversation(item) {
  activeSessionId.value = item.id
  activeSession.value = item
  convMsgLoading.value = true
  try {
    const data = await api.dataConversationMessages(item.id, { tail: 1, page_size: convMsgSize.value })
    activeSession.value = data.session
    convMessages.value = data.messages
    convMsgPage.value = data.page
    convMsgPages.value = data.pages
    convMsgTotal.value = data.total
    msgJump.value = data.page
  } catch (error) {
    toast(error.message, 'bad')
  } finally {
    convMsgLoading.value = false
  }
}

async function loadConversationPage(page) {
  if (!activeSessionId.value) return
  const target = Math.min(Math.max(1, Number(page) || 1), convMsgPages.value)
  convMsgLoading.value = true
  try {
    const data = await api.dataConversationMessages(activeSessionId.value, {
      page: target,
      page_size: convMsgSize.value
    })
    convMessages.value = data.messages
    convMsgPage.value = data.page
    convMsgPages.value = data.pages
    convMsgTotal.value = data.total
    msgJump.value = data.page
  } catch (error) {
    toast(error.message, 'bad')
  } finally {
    convMsgLoading.value = false
  }
}

function roleLabel(role) {
  if (role === 'user') return t('data.roleUser', {}, '用户')
  if (role === 'assistant') return t('data.roleAssistant', {}, '助手')
  if (role === 'system') return t('data.roleSystem', {}, '系统')
  return role || '—'
}

function convStamp(value) {
  const text = value ? String(value).replace('T', ' ') : ''
  return text.length >= 16 ? text.slice(5, 16) : text || '—'
}

onMounted(load)
</script>

<template>
  <div class="page data-page">
    <header class="page-head">
      <div>
        <div class="page-kicker">{{ t('data.kicker', {}, '运维监控') }}</div>
        <h1>{{ t('data.title', {}, '数据管理') }}</h1>
        <p>{{ t('data.subtitle', {}, '查看本地数据库规模，按天或按表清理旧数据，并分页浏览数据内容。') }}</p>
      </div>
      <div class="row wrap">
        <button class="btn" :disabled="loading" @click="load"><Icon name="refresh" :size="14" /> {{ t('common.refresh', {}, '刷新') }}</button>
        <button class="btn danger" :disabled="vacuuming" @click="vacuum">
          <Icon name="database" :size="14" /> {{ vacuuming ? t('data.vacuuming', {}, '回收中…') : t('data.vacuum', {}, '回收空间') }}
        </button>
      </div>
    </header>

    <div class="tabbar">
      <button type="button" class="tab-btn" :class="{ active: tab === 'manage' }" @click="switchTab('manage')">
        <Icon name="database" :size="14" /> {{ t('data.tabManage', {}, '概览与清理') }}
      </button>
      <button type="button" class="tab-btn" :class="{ active: tab === 'chat' }" @click="switchTab('chat')">
        <Icon name="message" :size="14" /> {{ t('data.tabChat', {}, '对话浏览') }}
      </button>
    </div>

    <template v-if="tab === 'manage'">
    <div class="stat-grid">
      <div class="stat-card">
        <span class="stat-icon"><Icon name="database" :size="18" /></span>
        <div><b>{{ fmtBytes(overview?.db_size) }}</b><span>{{ t('data.dbFile', {}, '数据库文件') }}</span></div>
      </div>
      <div class="stat-card">
        <span class="stat-icon" style="color: var(--brand-2)"><Icon name="activity" :size="18" /></span>
        <div><b>{{ fmtBytes(overview?.wal_size) }}</b><span>{{ t('data.wal', {}, 'WAL 日志') }}</span></div>
      </div>
      <div class="stat-card">
        <span class="stat-icon" style="color: var(--brand)"><Icon name="layers" :size="18" /></span>
        <div><b>{{ fmtNum(overview?.table_count) }}</b><span>{{ t('data.tables', {}, '数据表') }}</span></div>
      </div>
      <div class="stat-card">
        <span class="stat-icon" style="color: var(--good)"><Icon name="check" :size="18" /></span>
        <div><b>{{ fmtNum(overview?.total_rows) }}</b><span>{{ t('data.rows', {}, '总行数') }}</span></div>
      </div>
      <div class="stat-card">
        <span class="stat-icon" style="color: var(--warn)"><Icon name="clock" :size="18" /></span>
        <div>
          <b>{{ overview?.span_days ?? '—' }}</b>
          <span>{{ t('data.daysSpan', {}, '数据跨度（天）') }}</span>
        </div>
      </div>
      <div class="stat-card">
        <span class="stat-icon" style="color: var(--bad)"><Icon name="trash" :size="18" /></span>
        <div>
          <b>{{ fmtBytes(overview?.reclaimable_bytes) }}</b>
          <span>{{ t('data.reclaimable', {}, '可回收空间') }}</span>
        </div>
      </div>
    </div>

    <section class="panel">
      <div class="panel-head">
        <div>
          <b>{{ t('data.infoTitle', {}, '数据库概况') }}</b>
          <span>{{ t('data.infoDesc', {}, '当前本地存储只保存在本机；清理前建议先预览删除数量。') }}</span>
        </div>
        <span class="badge">{{ overview?.journal_mode || '—' }}</span>
      </div>
      <div class="info-grid">
        <div class="path-item">
          <span>{{ t('data.path', {}, '文件路径') }}</span>
          <b class="mono path-value" tabindex="0" :aria-label="overview?.db_path || ''">{{ overview?.db_path || '—' }}</b>
          <div v-if="overview?.db_path" class="path-tip" role="tooltip">
            <span class="path-tip-label">{{ t('data.path', {}, '文件路径') }}</span>
            <code>{{ overview.db_path }}</code>
          </div>
        </div>
        <div><span>{{ t('data.pageSize', {}, '页大小') }}</span><b>{{ fmtBytes(overview?.page_size) }}</b></div>
        <div><span>{{ t('data.pageCount', {}, '页数量') }}</span><b>{{ fmtNum(overview?.page_count) }}</b></div>
        <div><span>{{ t('data.freelist', {}, '空闲页') }}</span><b>{{ fmtNum(overview?.freelist_count) }}</b></div>
        <div><span>{{ t('data.effective', {}, '有效数据') }}</span><b>{{ fmtBytes(overview?.effective_bytes) }}</b></div>
        <div><span>{{ t('data.reclaimable', {}, '可回收空间') }}</span><b style="color: var(--bad)">{{ fmtBytes(overview?.reclaimable_bytes) }}</b></div>
        <div><span>{{ t('data.oldest', {}, '最早数据') }}</span><b>{{ fmtTime(overview?.oldest) }}</b></div>
        <div><span>{{ t('data.newest', {}, '最新数据') }}</span><b>{{ fmtTime(overview?.newest) }}</b></div>
      </div>
    </section>

    <section class="panel">
      <div class="panel-head">
        <div>
          <b>{{ t('data.retentionTitle', {}, '按天保留 / 清理') }}</b>
          <span>{{ t('data.retentionDesc', {}, '保留最近 N 天数据，删除更早的行；也可以单独指定某张表的保留天数或清空整表。') }}</span>
        </div>
        <span class="badge brand">{{ t('data.selected', { n: selectedNames.length }, `已选 ${selectedNames.length} 张表`) }}</span>
      </div>

      <div class="retention-bar">
        <span class="tiny muted">{{ t('data.quickKeep', {}, '保留最近') }}</span>
        <button
          v-for="days in quickDays"
          :key="days"
          class="btn sm"
          :class="{ primary: Number(defaultDays) === days }"
          @click="setQuickDays(days)"
        >{{ days }} {{ t('data.dayUnit', {}, '天') }}</button>
        <label class="custom-days">
          <span class="tiny muted">{{ t('data.custom', {}, '自定义') }}</span>
          <input v-model.number="defaultDays" type="number" min="1" max="3650" class="field sm-field" />
          <span class="tiny muted">{{ t('data.dayUnit', {}, '天') }}</span>
        </label>
        <span class="spacer" />
        <button class="btn sm" @click="selectAll">{{ t('data.selectAll', {}, '全选可清理表') }}</button>
        <button class="btn sm ghost" @click="clearSelection">{{ t('data.clearSelect', {}, '清空选择') }}</button>
      </div>

      <div class="table-wrap">
        <table class="data-table">
          <thead>
            <tr>
              <th class="col-check"></th>
              <th>{{ t('data.colTable', {}, '数据表') }}</th>
              <th class="num">{{ t('data.colRows', {}, '行数') }}</th>
              <th>{{ t('data.colTime', {}, '时间列') }}</th>
              <th>{{ t('data.colOldest', {}, '最早') }}</th>
              <th>{{ t('data.colNewest', {}, '最新') }}</th>
              <th class="num">{{ t('data.colSize', {}, '大小') }}</th>
              <th class="num">{{ t('data.colKeep', {}, '保留天数') }}</th>
              <th>{{ t('data.colWipe', {}, '清空整表') }}</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="row in tables" :key="row.name" :class="{ disabled: row.protected || !row.time_column }">
              <td class="col-check">
                <input
                  v-model="selection[row.name].checked"
                  type="checkbox"
                  :disabled="row.protected || !row.time_column"
                />
              </td>
              <td>
                <span class="mono">{{ row.name }}</span>
                <span v-if="row.protected" class="badge warn" style="margin-left: 6px">{{ t('data.protected', {}, '受保护') }}</span>
              </td>
              <td class="num">{{ fmtNum(row.rows) }}</td>
              <td class="muted">{{ timeColumnLabel(row) }}</td>
              <td class="muted">{{ fmtTime(row.oldest) }}</td>
              <td class="muted">{{ fmtTime(row.newest) }}</td>
              <td class="num muted">{{ row.size_bytes ? fmtBytes(row.size_bytes) : '—' }}</td>
              <td class="num">
                <input
                  v-model.number="selection[row.name].days"
                  type="number"
                  min="1"
                  max="3650"
                  class="field sm-field"
                  :disabled="row.protected || !row.time_column || !selection[row.name].checked || selection[row.name].wipe"
                />
              </td>
              <td>
                <input
                  v-model="selection[row.name].wipe"
                  type="checkbox"
                  :disabled="row.protected || !row.time_column || !selection[row.name].checked"
                />
              </td>
            </tr>
            <tr v-if="!tables.length">
              <td colspan="9" class="empty-cell">{{ t('data.emptyTables', {}, '暂无数据表') }}</td>
            </tr>
          </tbody>
        </table>
      </div>

      <div class="retention-actions">
        <span v-if="selectedWipeCount" class="tiny" style="color: var(--bad)">
          {{ t('data.wipeWarn', { n: selectedWipeCount }, `注意：${selectedWipeCount} 张表将整表清空`) }}
        </span>
        <span class="spacer" />
        <button class="btn" :disabled="busy" @click="preview"><Icon name="activity" :size="14" /> {{ t('data.preview', {}, '预览删除') }}</button>
        <button class="btn danger" :disabled="busy" @click="askExecute"><Icon name="trash" :size="14" /> {{ t('data.execute', {}, '执行清理') }}</button>
      </div>

      <div v-if="results" class="result-box">
        <div class="row wrap">
          <b>{{ results.dry_run ? t('data.previewResult', {}, '预览结果（未删除）') : t('data.cleanResult', {}, '清理结果') }}</b>
          <span class="badge" :class="results.dry_run ? '' : 'good'">
            {{ results.dry_run ? t('data.willDelete', { n: results.results.reduce((s, r) => s + (r.deleted || 0), 0) }, `预计删除 ${results.results.reduce((s, r) => s + (r.deleted || 0), 0)} 行`) : t('data.deleted', { n: results.deleted }, `已删除 ${results.deleted} 行`) }}
          </span>
          <span class="spacer" />
          <span class="tiny faint">{{ t('data.keepDaysNote', { n: results.keep_days }, `保留 ${results.keep_days} 天`) }}</span>
        </div>
        <div v-if="!results.dry_run" class="row wrap tiny muted">
          <span>{{ t('data.dbNow', { size: fmtBytes(results.db_size) }, `当前文件 ${fmtBytes(results.db_size)}`) }}</span>
          <span v-if="results.vacuumed" class="badge good">{{ t('data.reclaimed', {}, '已回收空间') }}</span>
          <span v-else-if="results.reclaimable_bytes > 0" class="badge warn">
            {{ t('data.canReclaim', { size: fmtBytes(results.reclaimable_bytes) }, `可回收 ${fmtBytes(results.reclaimable_bytes)}，点右上角“回收空间”缩小文件`) }}
          </span>
        </div>
        <table class="data-table compact">
          <thead>
            <tr>
              <th>{{ t('data.colTable', {}, '数据表') }}</th>
              <th>{{ t('data.colStatus', {}, '状态') }}</th>
              <th>{{ t('data.colCutoff', {}, '截止时间') }}</th>
              <th class="num">{{ t('data.colDeleted', {}, '删除行数') }}</th>
              <th>{{ t('data.colReason', {}, '说明') }}</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="item in results.results" :key="item.table + item.status">
              <td class="mono">{{ item.table }}</td>
              <td>
                <span class="badge" :class="{ good: item.status === 'ok' || item.status === 'truncate', warn: item.status === 'skipped', bad: item.status === 'error' }">
                  {{ statusLabel(item.status) }}
                </span>
              </td>
              <td class="muted">{{ item.cutoff || '—' }}</td>
              <td class="num">{{ fmtNum(item.deleted) }}</td>
              <td class="muted">{{ item.reason || (item.keep_days ? `${item.keep_days} ${t('data.dayUnit', {}, '天')}` : '') }}</td>
            </tr>
          </tbody>
        </table>
      </div>
    </section>

    <section class="panel">
      <div class="panel-head">
        <div>
          <b>{{ t('data.browseTitle', {}, '数据浏览') }}</b>
          <span>{{ t('data.browseDesc', {}, '按表分页查看数据内容；超长字段会被截断显示。') }}</span>
        </div>
        <div class="row wrap">
          <select v-model="browseTable" class="select sm-select">
            <option v-for="row in tables" :key="row.name" :value="row.name">{{ row.name }} ({{ fmtNum(row.rows) }})</option>
          </select>
          <select v-model.number="browseSize" class="select sm-select">
            <option :value="20">20</option>
            <option :value="50">50</option>
            <option :value="100">100</option>
            <option :value="200">200</option>
          </select>
          <button class="btn sm" :disabled="browseLoading" @click="loadRows"><Icon name="refresh" :size="13" /> {{ t('common.refresh', {}, '刷新') }}</button>
        </div>
      </div>

      <div class="table-wrap browse">
        <table class="data-table compact">
          <thead>
            <tr>
              <th v-for="column in browseData?.columns || []" :key="column">{{ column }}</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="(row, index) in browseData?.rows || []" :key="index">
              <td v-for="column in browseData?.columns || []" :key="column" class="cell" :title="String(row[column] ?? '')">
                {{ row[column] === null || row[column] === undefined ? '—' : row[column] }}
              </td>
            </tr>
            <tr v-if="!(browseData?.rows || []).length">
              <td :colspan="Math.max(1, (browseData?.columns || []).length)" class="empty-cell">{{ t('data.emptyRows', {}, '暂无数据') }}</td>
            </tr>
          </tbody>
        </table>
      </div>

      <div class="pager">
        <span class="tiny muted">
          {{ t('data.pageInfo', { page: browseData?.page || 1, pages: browseData?.pages || 1, total: fmtNum(browseData?.total) }, `第 ${browseData?.page || 1} / ${browseData?.pages || 1} 页 · 共 ${fmtNum(browseData?.total)} 行`) }}
        </span>
        <span class="spacer" />
        <button class="btn sm" :disabled="browseLoading || (browseData?.page || 1) <= 1" @click="gotoPage(1)">{{ t('data.first', {}, '首页') }}</button>
        <button class="btn sm" :disabled="browseLoading || (browseData?.page || 1) <= 1" @click="gotoPage((browseData?.page || 1) - 1)">{{ t('data.prev', {}, '上一页') }}</button>
        <input v-model.number="browseJump" type="number" min="1" :max="browseData?.pages || 1" class="field page-jump" @keyup.enter="gotoPage(browseJump)" />
        <span class="tiny muted">/ {{ browseData?.pages || 1 }}</span>
        <button class="btn sm" :disabled="browseLoading || (browseData?.page || 1) >= (browseData?.pages || 1)" @click="gotoPage((browseData?.page || 1) + 1)">{{ t('data.next', {}, '下一页') }}</button>
        <button class="btn sm" :disabled="browseLoading || (browseData?.page || 1) >= (browseData?.pages || 1)" @click="gotoPage(browseData?.pages || 1)">{{ t('data.last', {}, '末页') }}</button>
      </div>
    </section>
    </template>

    <template v-else>
      <section class="panel chat-panel">
        <div class="panel-head">
          <div>
            <b>{{ t('data.chatTitle', {}, '对话浏览') }}</b>
            <span>{{ t('data.chatDesc', {}, '按会话查看数据库里保存的完整对话；默认展示最近的消息。') }}</span>
          </div>
          <div class="row wrap">
            <input v-model="convQuery" class="field sm-search" :placeholder="t('data.chatSearch', {}, '搜索标题或消息内容…')" @keyup.enter="searchConversations" />
            <button class="btn sm" :disabled="convLoading" @click="searchConversations"><Icon name="search" :size="13" /> {{ t('data.search', {}, '搜索') }}</button>
            <button class="btn sm ghost" :disabled="convLoading" @click="loadConversations(convPage)"><Icon name="refresh" :size="13" /> {{ t('common.refresh', {}, '刷新') }}</button>
          </div>
        </div>

        <div class="chat-grid">
          <div class="conv-list">
            <button
              v-for="item in conversations?.items || []"
              :key="item.id"
              type="button"
              class="conv-item"
              :class="{ active: item.id === activeSessionId }"
              @click="openConversation(item)"
            >
              <div class="conv-top">
                <span class="conv-title truncate">{{ item.title || item.id }}</span>
                <span class="badge" :class="{ good: item.status === 'done', bad: item.status === 'error', warn: item.status === 'running' }">{{ item.status || 'idle' }}</span>
              </div>
              <div class="conv-preview">{{ item.last_content || t('data.noMessage', {}, '（无消息）') }}</div>
              <div class="conv-meta">
                <span>{{ t('data.msgCount', { n: item.message_count }, `${item.message_count} 条消息`) }}</span>
                <span class="spacer" />
                <span>{{ convStamp(item.last_at || item.updated_at) }}</span>
              </div>
            </button>
            <div v-if="!(conversations?.items || []).length" class="empty-cell">
              {{ convLoading ? t('data.loading', {}, '加载中…') : t('data.emptyConversations', {}, '没有匹配的对话') }}
            </div>
          </div>

          <div class="chat-view">
            <div v-if="!activeSession" class="chat-placeholder">
              <Icon name="message" :size="28" />
              <span>{{ t('data.pickConversation', {}, '从左侧选择一个会话查看对话') }}</span>
            </div>
            <template v-else>
              <div class="chat-view-head">
                <div class="chat-head-copy">
                  <b class="truncate">{{ activeSession.title || activeSession.id }}</b>
                  <span class="tiny faint">{{ activeSession.id }} · {{ activeSession.provider }}/{{ activeSession.model }}</span>
                </div>
                <span class="spacer" />
                <select v-model.number="convMsgSize" class="select sm-select" style="min-width: 84px">
                  <option :value="20">20</option>
                  <option :value="40">40</option>
                  <option :value="100">100</option>
                  <option :value="200">200</option>
                </select>
                <span class="tiny muted">{{ t('data.msgTotal', { n: convMsgTotal }, `共 ${convMsgTotal} 条消息`) }}</span>
              </div>
              <div class="chat-scroll">
                <div v-if="convMsgLoading" class="empty-cell">{{ t('data.loading', {}, '加载中…') }}</div>
                <template v-for="msg in convMessages" :key="msg.id">
                  <div
                    v-if="msg.role !== 'tool'"
                    class="bubble-row"
                    :class="msg.role === 'user' ? 'from-user' : 'from-ai'"
                  >
                    <div class="bubble">
                      <div class="bubble-meta">
                        <span class="bubble-role">{{ roleLabel(msg.role) }}</span>
                        <span class="tiny faint">{{ convStamp(msg.created_at) }}</span>
                      </div>
                      <Markdown v-if="msg.text" :content="msg.text" />
                      <div v-if="msg.tool_calls && msg.tool_calls.length" class="tool-calls">
                        <div v-for="(call, ci) in msg.tool_calls" :key="ci" class="tool-call">
                          <div class="tool-call-name"><Icon name="zap" :size="12" /> {{ call.name }}</div>
                          <pre class="tool-args">{{ call.arguments || '（无参数）' }}</pre>
                        </div>
                      </div>
                      <span v-if="!msg.text && (!msg.tool_calls || !msg.tool_calls.length)" class="tiny faint">{{ t('data.emptyMessage', {}, '（空消息）') }}</span>
                    </div>
                  </div>
                  <div v-else class="tool-row">
                    <div class="tool-card" :class="{ ok: msg.ok === true, bad: msg.ok === false }">
                      <div class="tool-card-head">
                        <Icon name="terminal" :size="13" />
                        <b>{{ msg.tool_name || 'tool' }}</b>
                        <span v-if="msg.ok === true" class="badge good">{{ t('data.toolOk', {}, '成功') }}</span>
                        <span v-else-if="msg.ok === false" class="badge bad">{{ t('data.toolFail', {}, '失败') }}</span>
                        <span class="spacer" />
                        <span class="tiny faint">{{ convStamp(msg.created_at) }}</span>
                      </div>
                      <div class="tool-call-args" v-if="msg.arguments">
                        <span class="tiny faint">参数</span>
                        <pre class="tool-args">{{ msg.arguments }}</pre>
                      </div>
                      <details>
                        <summary>{{ t('data.toolResult', {}, '查看结果') }} · {{ (msg.text || '').length }} {{ t('data.charsUnit', {}, '字符') }}</summary>
                        <pre class="tool-output">{{ msg.text }}</pre>
                      </details>
                    </div>
                  </div>
                </template>
                <div v-if="!convMsgLoading && !convMessages.length" class="empty-cell">{{ t('data.emptyMessages', {}, '该会话没有可显示的消息') }}</div>
              </div>
              <div class="pager">
                <span class="tiny muted">{{ t('data.pageInfo', { page: convMsgPage, pages: convMsgPages, total: fmtNum(convMsgTotal) }, `第 ${convMsgPage} / ${convMsgPages} 页 · 共 ${fmtNum(convMsgTotal)} 行`) }}</span>
                <span class="spacer" />
                <button class="btn sm" :disabled="convMsgLoading || convMsgPage <= 1" @click="loadConversationPage(1)">{{ t('data.first', {}, '首页') }}</button>
                <button class="btn sm" :disabled="convMsgLoading || convMsgPage <= 1" @click="loadConversationPage(convMsgPage - 1)">{{ t('data.prev', {}, '上一页') }}</button>
                <input v-model.number="msgJump" type="number" min="1" :max="convMsgPages" class="field page-jump" @keyup.enter="loadConversationPage(msgJump)" />
                <span class="tiny muted">/ {{ convMsgPages }}</span>
                <button class="btn sm" :disabled="convMsgLoading || convMsgPage >= convMsgPages" @click="loadConversationPage(convMsgPage + 1)">{{ t('data.next', {}, '下一页') }}</button>
                <button class="btn sm" :disabled="convMsgLoading || convMsgPage >= convMsgPages" @click="loadConversationPage(convMsgPages)">{{ t('data.last', {}, '末页') }}</button>
              </div>
            </template>
          </div>
        </div>

        <div class="pager">
          <span class="tiny muted">{{ t('data.convPageInfo', { page: conversations?.page || 1, pages: conversations?.pages || 1, total: fmtNum(conversations?.total) }, `会话 ${conversations?.page || 1} / ${conversations?.pages || 1} · 共 ${fmtNum(conversations?.total)} 个`) }}</span>
          <span class="spacer" />
          <button class="btn sm" :disabled="convLoading || (conversations?.page || 1) <= 1" @click="convGoto(1)">{{ t('data.first', {}, '首页') }}</button>
          <button class="btn sm" :disabled="convLoading || (conversations?.page || 1) <= 1" @click="convGoto((conversations?.page || 1) - 1)">{{ t('data.prev', {}, '上一页') }}</button>
          <input v-model.number="convJump" type="number" min="1" :max="conversations?.pages || 1" class="field page-jump" @keyup.enter="convGoto(convJump)" />
          <span class="tiny muted">/ {{ conversations?.pages || 1 }}</span>
          <button class="btn sm" :disabled="convLoading || (conversations?.page || 1) >= (conversations?.pages || 1)" @click="convGoto((conversations?.page || 1) + 1)">{{ t('data.next', {}, '下一页') }}</button>
          <button class="btn sm" :disabled="convLoading || (conversations?.page || 1) >= (conversations?.pages || 1)" @click="convGoto(conversations?.pages || 1)">{{ t('data.last', {}, '末页') }}</button>
        </div>
      </section>
    </template>

    <Modal
      v-if="confirmOpen"
      :title="t('data.confirmTitle', {}, '确认清理数据')"
      :subtitle="t('data.confirmSub', {}, '该操作会永久删除数据，无法撤销。')"
      width="460px"
      @close="confirmOpen = false"
    >
      <p class="confirm-copy">
        {{ t('data.confirmBody', { n: selectedNames.length, days: confirmPayload?.keep_days }, `将从 ${selectedNames.length} 张表删除超过 ${confirmPayload?.keep_days} 天的数据。`) }}
      </p>
      <p v-if="selectedWipeCount" class="confirm-copy" style="color: var(--bad)">
        {{ t('data.confirmWipe', { n: selectedWipeCount }, `其中 ${selectedWipeCount} 张表会被整表清空。`) }}
      </p>
      <template #footer>
        <button class="btn" @click="confirmOpen = false">{{ t('common.cancel', {}, '取消') }}</button>
        <button class="btn danger" :disabled="busy" @click="execute">
          <Icon name="trash" :size="14" /> {{ busy ? t('data.cleaning', {}, '清理中…') : t('data.confirmDo', {}, '确认删除') }}
        </button>
      </template>
    </Modal>
  </div>
</template>

<style scoped>
.stat-grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(150px, 1fr)); gap: 10px; margin-bottom: 16px; }
.stat-card { display: flex; gap: 11px; align-items: center; padding: 15px; background: var(--surface); border: 1px solid var(--line); border-radius: 14px; box-shadow: var(--shadow-card); }
.stat-icon { width: 36px; height: 36px; border-radius: 10px; background: var(--surface-2); display: grid; place-items: center; color: var(--brand); flex: 0 0 36px; }
.stat-card b { display: block; font-size: 21px; letter-spacing: -.03em; line-height: 1.15; }
.stat-card span { color: var(--muted); font-size: 11px; }

.panel { padding: 17px; background: var(--surface); border: 1px solid var(--line); border-radius: 15px; margin-bottom: 14px; }
.panel-head { display: flex; align-items: flex-start; justify-content: space-between; gap: 12px; margin-bottom: 14px; }
.panel-head b { display: block; font-size: 13px; }
.panel-head span { color: var(--muted); font-size: 12px; }

.info-grid { display: grid; grid-template-columns: repeat(3, 1fr); gap: 10px 18px; }
.info-grid > div { display: flex; flex-direction: column; gap: 3px; min-width: 0; }
.info-grid span { color: var(--faint); font-size: 11px; }
.info-grid b { font-size: 12.5px; font-weight: 560; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.path-item { position: relative; cursor: default; }
.path-value { display: block; border-radius: 6px; outline: none; transition: color .15s ease, background .15s ease; }
.path-item:hover .path-value, .path-item:focus-within .path-value { color: var(--brand); }
.path-item:focus-within .path-value { box-shadow: 0 0 0 2px var(--brand-line); }
.path-tip { position: absolute; left: 0; top: calc(100% + 8px); z-index: 40; display: flex; flex-direction: column; gap: 5px; min-width: 280px; max-width: min(640px, calc(100vw - 64px)); padding: 10px 12px; border: 1px solid var(--line-strong, var(--line)); border-radius: 11px; background: var(--surface); box-shadow: var(--shadow-card), 0 16px 36px rgba(15, 23, 42, .18); text-align: left; white-space: normal; opacity: 0; visibility: hidden; transform: translateY(-4px); transition: opacity .15s ease, transform .15s ease, visibility .15s ease; pointer-events: none; }
.path-tip::before { content: ''; position: absolute; left: 18px; top: -5px; width: 9px; height: 9px; transform: rotate(45deg); background: var(--surface); border-left: 1px solid var(--line-strong, var(--line)); border-top: 1px solid var(--line-strong, var(--line)); }
.path-item:hover .path-tip, .path-item:focus-within .path-tip { opacity: 1; visibility: visible; transform: translateY(0); }
.path-tip-label { font-size: 10.5px; font-weight: 600; letter-spacing: .04em; color: var(--faint); }
.path-tip code { font-family: var(--font-mono); font-size: 11.5px; line-height: 1.6; color: var(--ink); white-space: pre-wrap; overflow-wrap: anywhere; word-break: break-all; }

.retention-bar { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; margin-bottom: 12px; }
.custom-days { display: flex; align-items: center; gap: 6px; }
.sm-field { width: 72px; height: 28px; padding: 0 8px; font-size: 12px; border-radius: 8px; }
.sm-select { height: 30px; padding: 0 26px 0 9px; font-size: 12px; border-radius: 8px; min-width: 130px; }

.table-wrap { overflow: auto; border: 1px solid var(--line); border-radius: 11px; }
.table-wrap.browse { max-height: 420px; }
.data-table { width: 100%; border-collapse: collapse; font-size: 12px; }
.data-table th, .data-table td { padding: 8px 10px; text-align: left; white-space: nowrap; border-bottom: 1px solid var(--line); }
.data-table th { position: sticky; top: 0; background: var(--surface-2); color: var(--muted); font-weight: 560; font-size: 11px; z-index: 1; }
.data-table tbody tr:hover { background: var(--surface-2); }
.data-table tbody tr.disabled { opacity: .55; }
.data-table .num { text-align: right; }
.data-table .col-check { width: 34px; text-align: center; }
.data-table.compact th, .data-table.compact td { padding: 6px 9px; }
.data-table .cell { max-width: 260px; overflow: hidden; text-overflow: ellipsis; }
.empty-cell { text-align: center; color: var(--faint); padding: 22px; }

.retention-actions { display: flex; align-items: center; gap: 9px; margin-top: 12px; flex-wrap: wrap; }
.result-box { margin-top: 14px; padding: 12px; border: 1px solid var(--line); border-radius: 12px; background: var(--surface-2); display: flex; flex-direction: column; gap: 10px; }

.pager { display: flex; align-items: center; gap: 9px; margin-top: 12px; }
.confirm-copy { margin: 0 0 10px; font-size: 13px; line-height: 1.6; }

.tabbar { display: flex; gap: 4px; margin-bottom: 16px; padding: 4px; background: var(--surface-2); border: 1px solid var(--line); border-radius: 12px; width: fit-content; }
.tab-btn { display: inline-flex; align-items: center; gap: 7px; height: 32px; padding: 0 14px; border: none; background: transparent; color: var(--muted); border-radius: 9px; font-size: 12.5px; font-weight: 560; cursor: pointer; }
.tab-btn:hover { color: var(--ink); }
.tab-btn.active { background: var(--surface); color: var(--ink); box-shadow: var(--shadow-card); }

.sm-search { width: 220px; height: 30px; padding: 0 10px; font-size: 12px; border-radius: 8px; }

.chat-panel { display: flex; flex-direction: column; }
.chat-grid { display: grid; grid-template-columns: 320px 1fr; gap: 12px; }
.conv-list { display: flex; flex-direction: column; gap: 6px; max-height: 560px; overflow: auto; padding-right: 2px; }
.conv-item { text-align: left; background: var(--surface); border: 1px solid var(--line); border-radius: 11px; padding: 10px; cursor: pointer; display: flex; flex-direction: column; gap: 5px; font: inherit; color: inherit; }
.conv-item:hover { background: var(--surface-2); }
.conv-item.active { border-color: var(--brand-line); background: var(--brand-soft); }
.conv-top { display: flex; align-items: center; gap: 8px; }
.conv-title { font-size: 12.5px; font-weight: 600; flex: 1; min-width: 0; }
.conv-preview { font-size: 11.5px; color: var(--muted); overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.conv-meta { display: flex; align-items: center; gap: 6px; font-size: 10.5px; color: var(--faint); }
.chat-view { display: flex; flex-direction: column; border: 1px solid var(--line); border-radius: 12px; overflow: hidden; background: var(--surface-2); min-height: 480px; }
.chat-view-head { display: flex; align-items: center; gap: 8px; padding: 10px 12px; border-bottom: 1px solid var(--line); background: var(--surface); }
.chat-head-copy { display: flex; flex-direction: column; gap: 2px; min-width: 0; }
.chat-head-copy b { font-size: 13px; }
.chat-scroll { flex: 1; overflow: auto; padding: 12px; display: flex; flex-direction: column; gap: 10px; max-height: 520px; }
.chat-placeholder { flex: 1; display: flex; flex-direction: column; gap: 10px; align-items: center; justify-content: center; color: var(--faint); font-size: 12.5px; min-height: 300px; }
.bubble-row { display: flex; }
.bubble-row.from-user { justify-content: flex-end; }
.bubble-row.from-ai { justify-content: flex-start; }
.bubble { max-width: 82%; padding: 9px 12px; border-radius: 12px; background: var(--surface); border: 1px solid var(--line); font-size: 13px; line-height: 1.6; overflow-wrap: anywhere; }
.bubble-row.from-user .bubble { background: var(--brand-soft); border-color: var(--brand-line); }
.bubble-meta { display: flex; align-items: center; gap: 8px; margin-bottom: 4px; }
.bubble-role { font-size: 10.5px; font-weight: 650; color: var(--brand); }
.bubble :deep(.markdown) { font-size: 13px; }
.bubble :deep(.markdown > :first-child) { margin-top: 0; }
.bubble :deep(.markdown > :last-child) { margin-bottom: 0; }

.page-jump { width: 56px; height: 28px; padding: 0 6px; font-size: 12px; border-radius: 8px; text-align: center; }
.pager { flex-wrap: wrap; }
.tool-row { display: flex; }
.tool-card { width: 100%; border: 1px solid var(--line); border-left: 3px solid var(--brand); border-radius: 10px; background: var(--surface); padding: 8px 10px; font-size: 12px; }
.tool-card.ok { border-left-color: var(--good); }
.tool-card.bad { border-left-color: var(--bad); }
.tool-card-head { display: flex; align-items: center; gap: 7px; color: var(--muted); }
.tool-card-head b { font-size: 12px; color: var(--ink); }
.tool-calls { margin-top: 6px; display: flex; flex-direction: column; gap: 6px; }
.tool-call { border: 1px dashed var(--line-strong); border-radius: 8px; padding: 6px 8px; background: var(--surface-2); }
.tool-call-name { display: flex; align-items: center; gap: 5px; font-size: 11.5px; font-weight: 600; color: var(--brand); margin-bottom: 4px; }
.tool-args { margin: 0; font-family: var(--font-mono); font-size: 11px; color: var(--muted); white-space: pre-wrap; word-break: break-all; max-height: 160px; overflow: auto; }
.tool-card details { margin-top: 6px; }
.tool-card summary { cursor: pointer; font-size: 11.5px; color: var(--brand); }
.tool-call-args { margin-top: 6px; }
.tool-output { margin: 6px 0 0; font-family: var(--font-mono); font-size: 11px; white-space: pre-wrap; word-break: break-all; max-height: 320px; overflow: auto; background: var(--surface-2); border-radius: 8px; padding: 8px; }

@media (max-width: 900px) {
  .stat-grid { grid-template-columns: 1fr 1fr; }
  .info-grid { grid-template-columns: 1fr 1fr; }
  .chat-grid { grid-template-columns: 1fr; }
  .conv-list { max-height: 240px; }
  .sm-search { width: 100%; }
}
@media (max-width: 640px) {
  .stat-grid { grid-template-columns: 1fr; }
  .info-grid { grid-template-columns: 1fr; }
  .path-tip { min-width: 0; width: min(340px, calc(100vw - 56px)); }
  .tabbar { width: 100%; }
  .tab-btn { flex: 1; justify-content: center; }
}
</style>
