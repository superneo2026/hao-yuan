<script setup>
import { computed, onMounted, reactive, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import {
  connectConnector,
  deleteCustomConnector,
  disconnectConnector,
  installConnectorUpdate,
  loadConnectorMarket,
  loadConnectors,
  saveCustomConnector,
  state,
  testConnector,
  testCustomConnector,
  toast,
  toggleConnector,
  uninstallConnector
} from '../stores/app'
import { api } from '../api/client'
import { t } from '../i18n'
import AiBuildModal from '../components/AiBuildModal.vue'
import Icon from '../components/Icon.vue'
import Modal from '../components/Modal.vue'

const route = useRoute()
const router = useRouter()
const tab = computed(() => (['connector-center', 'mobile-connector-center'].includes(route.name) ? 'official' : 'mine'))
const category = ref('all')
const sourceFilter = ref('all')
const query = ref('')
const busy = ref('')
const auditItems = ref([])
const aiOpen = ref(false)
const fileInput = ref(null)
const uploading = ref(false)

const items = computed(() => state.connectors.items)
const mine = computed(() => items.value)
const localCount = computed(() => items.value.filter((item) => item.origin === 'local').length)
const customList = computed(() => state.connectors.custom || [])

const officialCards = computed(() => {
  const market = state.connectors.market.items || []
  if (!market.length) return items.value
  const localMap = Object.fromEntries(items.value.map((item) => [item.name, item]))
  const cards = market.map((entry) => {
    const local = localMap[entry.name]
    if (local) return { ...local, _market: entry }
    return {
      name: entry.name,
      title: entry.title || entry.name,
      description: entry.description || '',
      category: entry.category || 'other',
      version: entry.version || '',
      scope: 'official',
      configured: false,
      enabled: false,
      loaded: false,
      tools: entry.manifest?.connector?.tools || [],
      source: 'official',
      origin: '',
      marketOnly: true,
      _market: entry
    }
  })
  const seen = new Set(market.map((entry) => entry.name))
  return [...cards, ...items.value.filter((item) => !seen.has(item.name))]
})
const connectedCount = computed(() => items.value.filter((item) => item.configured).length)
const categories = computed(() => ['all', ...(state.connectors.categories || []).map((item) => item.id)])
const marketMap = computed(() =>
  Object.fromEntries((state.connectors.market.items || []).map((item) => [item.name, item]))
)
const updatesCount = computed(() =>
  (state.connectors.market.items || []).filter((item) => item.update_available).length
)

function marketFor(item) {
  return marketMap.value[item.name]
}

function hasUpdate(item) {
  const info = marketFor(item)
  return !!(info && info.update_available)
}

async function checkUpdates() {
  const result = await loadConnectorMarket()
  if (!result.online) {
    toast(t('connectors.marketOffline', {}, '连接器市场暂不可用'), 'warn', 6000)
    return
  }
  if (result.items.some((item) => item.update_available)) {
    toast(t('connectors.updatesFound', { n: updatesCount.value }, '发现 {n} 个连接器可更新'), 'good', 5000)
  } else {
    toast(t('connectors.noUpdates', {}, '所有连接器都是最新版本'), 'info')
  }
}

async function runUpdate(item) {
  const info = marketFor(item)
  if (!info) return
  busy.value = item.name
  try {
    await installConnectorUpdate(info)
  } catch (error) {
    toast(error.message, 'bad')
  } finally {
    busy.value = ''
  }
}

async function runUninstall(item) {
  if (!window.confirm(t('connectors.confirmUninstall', { name: item.title }, '删除 {name}？删除后可从官方连接器重新下载。'))) return
  busy.value = item.name
  try {
    await uninstallConnector(item.name)
  } catch (error) {
    toast(error.message, 'bad')
  } finally {
    busy.value = ''
  }
}

const tabs = computed(() => [
  {
    id: 'mine',
    icon: 'key',
    label: t('connectors.tabMine', {}, '我的连接器'),
    short: t('connectors.tabMineShort', {}, '我的'),
    count: mine.value.length
  },
  {
    id: 'official',
    icon: 'cloud',
    label: t('connectors.tabCenter', {}, '连接器中心'),
    short: t('connectors.tabCenterShort', {}, '中心'),
    count: officialCards.value.length
  }
])

function setTab(id) {
  router.push(id === 'official' ? '/connectors/center' : '/connectors')
}

function sourceOf(item) {
  return item.origin === 'local' ? 'local' : 'repo'
}

function sourceLabel(item) {
  return sourceOf(item) === 'local'
    ? t('connectors.sourceLocal', {}, '本地连接器')
    : t('connectors.sourceRepo', {}, '仓库连接器')
}

async function uploadConnectorFile(event) {
  const file = event.target.files?.[0]
  if (!file) return
  uploading.value = true
  try {
    await api.uploadConnector(file)
    await loadConnectors()
    toast(t('connectors.uploadDone', {}, '连接器已上传'), 'good')
  } catch (error) {
    toast(error.message, 'bad')
  } finally {
    uploading.value = false
    if (fileInput.value) fileInput.value.value = ''
  }
}

function categoryLabel(id) {
  const map = {
    code: t('connectors.catCode', {}, '代码与制品'),
    collaboration: t('connectors.catCollab', {}, '协作与知识'),
    other: t('connectors.catOther', {}, '其他')
  }
  return map[id] || id
}

function categoryClass(id) {
  return id === 'code' ? 'code' : id === 'collaboration' ? 'collab' : 'other'
}

function matched(list) {
  const text = query.value.trim().toLowerCase()
  return list.filter((item) => {
    const okCategory = category.value === 'all' || item.category === category.value
    const haystack = [item.name, item.title, item.description, item.category].join(' ').toLowerCase()
    return okCategory && (!text || haystack.includes(text))
  })
}

const visible = computed(() => {
  if (tab.value === 'official') return matched(officialCards.value)
  return matched(mine.value).filter((item) => sourceFilter.value === 'all' || sourceOf(item) === sourceFilter.value)
})

function iconFor(item) {
  if (item.scope === 'custom') return item.type === 'mcp' ? 'network' : 'link'
  const map = { gitee: 'git', github: 'git', npm: 'puzzle', feishu: 'document', larksuite: 'document', wecom: 'send' }
  return map[item.name] || 'key'
}

async function loadAudit() {
  try {
    auditItems.value = await api.connectorsAudit(50)
  } catch {
    auditItems.value = []
  }
}

const connectOpen = ref(false)
const active = ref(null)
const form = reactive({})
const mode = ref('')
const opening = ref(false)
const oauthUrl = ref('')

function openConnect(item) {
  active.value = item
  const config = item.config || {}
  mode.value = config._mode || item.auth?.default || 'token'
  oauthUrl.value = ''
  Object.keys(form).forEach((key) => delete form[key])
  for (const field of item.auth?.fields || []) {
    if (field.secret) {
      form[field.key] = ''
    } else if (config[field.key] !== undefined && config[field.key] !== null) {
      form[field.key] = config[field.key]
    } else {
      form[field.key] = field.default ?? ''
    }
  }
  connectOpen.value = true
}

function fieldPlaceholder(field) {
  if (field.secret && active.value?.config?.[field.key]) {
    return t(
      'connectors.secretKeepHint',
      { mask: active.value.config[field.key] },
      `已保存（${active.value.config[field.key]}），留空保持不变`
    )
  }
  return field.placeholder
}

async function submitConnect() {
  if (!active.value) return
  opening.value = true
  try {
    await connectConnector(active.value.name, { ...form }, mode.value)
    connectOpen.value = false
    loadAudit()
    if (mode.value === 'oauth') {
      try {
        const data = await api.connectorOauthStart(active.value.name)
        if (data?.authorize_url) {
          oauthUrl.value = data.authorize_url
          window.open(data.authorize_url, '_blank', 'noopener')
          toast(t('connectors.oauthHint', {}, '已打开授权页面，授权完成后点击“测试连接”'), 'info', 8000)
        }
      } catch (error) {
        toast(error.message, 'warn', 7000)
      }
    }
  } catch (error) {
    toast(error.message, 'bad')
  } finally {
    opening.value = false
  }
}

async function runTest(item) {
  busy.value = item.name
  try {
    if (item.scope === 'custom') await testCustomConnector(item.name)
    else await testConnector(item.name)
    loadAudit()
  } catch (error) {
    toast(error.message, 'bad')
  } finally {
    busy.value = ''
  }
}

async function runToggle(item) {
  busy.value = item.name
  try {
    await toggleConnector(item.name, !item.enabled)
    loadAudit()
  } catch (error) {
    toast(error.message, 'bad')
  } finally {
    busy.value = ''
  }
}

async function runDisconnect(item) {
  busy.value = item.name
  try {
    await disconnectConnector(item.name)
    loadAudit()
  } catch (error) {
    toast(error.message, 'bad')
  } finally {
    busy.value = ''
  }
}

const customOpen = ref(false)
const custom = reactive({
  name: '',
  title: '',
  description: '',
  category: 'other',
  type: 'http',
  base_url: '',
  token: '',
  actions: '{\n  "list": { "method": "GET", "path": "/items" }\n}',
  mcp: '{\n  "transport": "http",\n  "url": ""\n}'
})

function resetCustom() {
  custom.name = ''
  custom.title = ''
  custom.description = ''
  custom.category = 'other'
  custom.type = 'http'
  custom.base_url = ''
  custom.token = ''
  custom.actions = '{\n  "list": { "method": "GET", "path": "/items" }\n}'
  custom.mcp = '{\n  "transport": "http",\n  "url": ""\n}'
}

function openCustom() {
  resetCustom()
  customOpen.value = true
}

function editCustom(item) {
  resetCustom()
  custom.name = item.name
  custom.title = item.title || ''
  custom.description = item.description || ''
  custom.category = item.category || 'other'
  custom.type = item.type || 'http'
  custom.base_url = item.base_url || ''
  custom.actions = JSON.stringify(item.action_defs || {}, null, 2)
  custom.mcp = JSON.stringify(item.mcp || {}, null, 2)
  customOpen.value = true
}

async function submitCustom() {
  let actions = {}
  let mcp = {}
  try {
    actions = JSON.parse(custom.actions || '{}')
  } catch {
    toast(t('connectors.actionsInvalid', {}, 'actions JSON 格式无效'), 'bad')
    return
  }
  try {
    mcp = JSON.parse(custom.mcp || '{}')
  } catch {
    toast(t('connectors.mcpInvalid', {}, 'MCP JSON 格式无效'), 'bad')
    return
  }
  try {
    await saveCustomConnector({
      name: custom.name.trim(),
      title: custom.title.trim(),
      description: custom.description.trim(),
      category: custom.category.trim() || 'other',
      type: custom.type,
      base_url: custom.base_url.trim(),
      token: custom.token,
      actions,
      mcp
    })
    customOpen.value = false
    loadAudit()
  } catch (error) {
    toast(error.message, 'bad')
  }
}

async function removeCustom(item) {
  if (!window.confirm(t('connectors.confirmDelete', { name: item.title }, '确定删除连接器 {name}？'))) return
  try {
    await deleteCustomConnector(item.name)
    loadAudit()
  } catch (error) {
    toast(error.message, 'bad')
  }
}

function goChat() {
  router.push('/')
}

function onConnectorBuilt() {
  loadConnectors()
  loadConnectorMarket()
  aiOpen.value = false
}

onMounted(() => {
  loadConnectors()
  loadAudit()
  loadConnectorMarket()
})
</script>

<template>
  <div class="page connectors-page">
    <header class="conn-hero">
      <div class="hero-orbs" aria-hidden="true"><span /><span /><span /></div>
      <div class="hero-copy">
        <div class="page-kicker">{{ t('connectors.kicker', {}, 'CONNECTORS') }}</div>
        <h1>{{ t('connectors.title', {}, '连接器') }}</h1>
        <p>{{ t('connectors.subtitle', {}, '把外部服务安全接入豪源：凭据只保存在本机，智能体通过工具调用，不会看到密钥。') }}</p>
        <div class="hero-stats">
          <span><b>{{ connectedCount }}</b>{{ t('connectors.connected', {}, '已连接') }}</span>
          <span><b>{{ items.filter((item) => item.origin === 'installed').length }}</b>{{ t('connectors.sourceRepo', {}, '仓库连接器') }}</span>
          <span><b>{{ localCount }}</b>{{ t('connectors.sourceLocal', {}, '本地连接器') }}</span>
        </div>
      </div>
      <div class="hero-actions">
        <button class="btn hero-btn" :disabled="state.connectors.market.loading" @click="checkUpdates">
          <Icon name="cloud" :size="15" />
          {{ t('connectors.checkUpdates', {}, '检查更新') }}
          <span v-if="updatesCount" class="update-dot">{{ updatesCount }}</span>
        </button>
        <button class="btn hero-btn" :disabled="state.connectors.loading" @click="loadConnectors()">
          <Icon name="refresh" :size="15" /> {{ t('connectors.refresh', {}, '刷新') }}
        </button>
        <button class="btn hero-btn" @click="aiOpen = true">
          <Icon name="sparkles" :size="15" /> {{ t('connectors.aiConnector', {}, 'AI 开发连接器') }}
        </button>
        <button class="btn primary hero-btn" :disabled="uploading" @click="fileInput?.click()">
          <Icon name="upload" :size="15" /> {{ uploading ? t('connectors.uploading', {}, '上传中…') : t('connectors.uploadConnector', {}, '上传连接器') }}
        </button>
        <input ref="fileInput" type="file" accept=".zip" class="hidden-file" @change="uploadConnectorFile" />
      </div>
    </header>

    <div class="conn-tabs">
      <button
        v-for="item in tabs"
        :key="item.id"
        class="conn-tab"
        :class="{ active: tab === item.id }"
        @click="setTab(item.id)"
      >
        <Icon :name="item.icon" :size="15" />
        <span class="tab-label-full">{{ item.label }}</span>
        <span class="tab-label-short">{{ item.short }}</span>
        <span class="tab-count">{{ item.count }}</span>
      </button>
      <span class="spacer" />
      <span class="badge good local-badge">
        <Icon name="lock" :size="12" /> {{ t('connectors.localOnly', {}, '凭据仅存本地') }}
      </span>
    </div>

    <div class="conn-toolbar">
      <label class="search-box">
        <Icon name="search" :size="15" />
        <input v-model="query" class="search-input" :placeholder="t('connectors.search', {}, '搜索连接器')" />
      </label>
      <div class="category-row">
        <button
          v-for="item in categories"
          :key="item"
          class="category-chip"
          :class="{ active: category === item }"
          @click="category = item"
        >
          {{ item === 'all' ? t('connectors.allCategories', {}, '全部分类') : categoryLabel(item) }}
        </button>
      </div>
      <div v-if="tab === 'mine'" class="category-row">
        <button
          v-for="item in [{ id: 'all', label: t('connectors.allSources', {}, '全部来源') }, { id: 'repo', label: t('connectors.sourceRepo', {}, '仓库连接器') }, { id: 'local', label: t('connectors.sourceLocal', {}, '本地连接器') }]"
          :key="item.id"
          class="category-chip"
          :class="{ active: sourceFilter === item.id }"
          @click="sourceFilter = item.id"
        >
          {{ item.label }}
        </button>
      </div>
    </div>

    <div v-if="state.connectors.error" class="conn-error">{{ state.connectors.error }}</div>
    <div v-if="tab === 'official' && state.connectors.market.error" class="conn-warn">
      <Icon name="cloud" :size="14" />
      {{ t('connectors.marketOfflineHint', {}, '连接器市场暂不可用，请稍后重试或检查扩展中心地址。') }}
    </div>

    <div v-if="!visible.length" class="conn-empty">
      <span class="empty-icon"><Icon name="key" :size="26" /></span>
      <b>{{ tab === 'mine' ? t('connectors.emptyMine', {}, '还没有连接任何服务') : t('connectors.empty', {}, '暂无连接器') }}</b>
      <p>{{ t('connectors.emptyHint', {}, '到“连接器中心”下载官方连接器，或上传/AI 开发一个本地连接器。') }}</p>
      <div class="empty-actions">
        <button v-if="tab !== 'official'" class="btn primary" @click="setTab('official')">
          <Icon name="cloud" :size="14" /> {{ t('connectors.browseCenter', {}, '浏览连接器中心') }}
        </button>
        <button class="btn" @click="fileInput?.click()">
          <Icon name="upload" :size="14" /> {{ t('connectors.uploadConnector', {}, '上传连接器') }}
        </button>
        <button class="btn" @click="aiOpen = true">
          <Icon name="sparkles" :size="14" /> {{ t('connectors.aiConnector', {}, 'AI 开发连接器') }}
        </button>
      </div>
    </div>

    <div v-else class="conn-grid">
      <article
        v-for="item in visible"
        :key="item.name"
        class="conn-card"
        :class="[`cat-${categoryClass(item.category)}`, { connected: item.configured, failed: item.error }]"
      >
        <div class="card-top">
          <span class="card-icon"><Icon :name="iconFor(item)" :size="20" /></span>
          <div class="card-head">
            <div class="card-title-row">
              <h3>{{ item.title }}</h3>
              <span class="status" :class="{ on: item.configured }">
                <span class="dot" />{{ item.marketOnly ? t('connectors.notDownloaded', {}, '未下载') : item.configured ? t('connectors.connected', {}, '已连接') : t('connectors.disconnected', {}, '未连接') }}
              </span>
            </div>
            <span class="card-meta mono">{{ item.name }}<template v-if="item.version"> · v{{ item.version }}</template></span>
          </div>
        </div>

        <p class="card-desc">{{ item.description }}</p>

        <div class="card-tags">
          <span class="badge brand">{{ categoryLabel(item.category) }}</span>
          <template v-if="item.scope === 'custom'">
            <span class="badge">{{ item.type === 'mcp' ? 'MCP' : 'HTTP' }}</span>
            <span class="badge">{{ (item.actions || []).length }} actions</span>
          </template>
          <template v-else>
            <span class="badge">{{ (item.tools || []).length }} tools</span>
            <span class="badge">{{ item.marketOnly ? t('connectors.cloud', {}, '云端') : sourceLabel(item) }}</span>
            <span v-if="hasUpdate(item)" class="badge warn">
              {{ t('connectors.updateAvailable', {}, '可更新') }} v{{ marketFor(item).version }}
            </span>
          </template>
        </div>

        <div v-if="item.error" class="card-error"><Icon name="alert" :size="13" /> {{ item.error }}</div>

        <div class="card-foot">
          <template v-if="item.scope === 'custom'">
            <button class="btn sm" :disabled="busy === item.name" @click="runTest(item)">
              <Icon name="check" :size="13" /> {{ t('connectors.test', {}, '测试') }}
            </button>
            <button class="btn sm" @click="editCustom(item)">
              <Icon name="edit" :size="13" /> {{ t('connectors.edit', {}, '编辑') }}
            </button>
            <span class="spacer" />
            <button class="btn sm danger" @click="removeCustom(item)">
              <Icon name="trash" :size="13" /> {{ t('connectors.delete', {}, '删除') }}
            </button>
          </template>
          <template v-else>
            <template v-if="item.marketOnly">
              <button class="btn sm primary" :disabled="busy === item.name" @click="runUpdate(item)">
                <Icon name="cloud" :size="13" /> {{ t('connectors.download', {}, '下载') }}
              </button>
              <span class="spacer" />
              <span class="badge">{{ t('connectors.cloud', {}, '云端') }}</span>
            </template>
            <template v-else>
              <button v-if="!item.configured" class="btn sm primary" @click="openConnect(item)">
                <Icon name="plus" :size="13" /> {{ t('connectors.connect', {}, '连接') }}
              </button>
              <button v-else class="btn sm" :disabled="busy === item.name" @click="runTest(item)">
                <Icon name="check" :size="13" /> {{ t('connectors.test', {}, '测试') }}
              </button>
              <button v-if="item.configured" class="btn sm" :disabled="busy === item.name" @click="runToggle(item)">
                <Icon :name="item.enabled ? 'square' : 'play'" :size="13" />
                {{ item.enabled ? t('connectors.disable', {}, '停用') : t('connectors.enable', {}, '启用') }}
              </button>
              <button v-if="item.configured" class="btn sm" @click="openConnect(item)">
                <Icon name="edit" :size="13" /> {{ t('connectors.edit', {}, '编辑') }}
              </button>
              <button v-if="hasUpdate(item)" class="btn sm primary" :disabled="busy === item.name" @click="runUpdate(item)">
                <Icon name="cloud" :size="13" /> {{ t('connectors.update', {}, '更新') }}
              </button>
              <span class="spacer" />
              <button v-if="tab === 'mine' && ['installed', 'local'].includes(item.origin)" class="btn sm danger" :disabled="busy === item.name" @click="runUninstall(item)">
                <Icon name="trash" :size="13" /> {{ t('connectors.delete', {}, '删除') }}
              </button>
              <button v-if="item.configured" class="btn sm danger" :disabled="busy === item.name" @click="runDisconnect(item)">
                {{ t('connectors.disconnect', {}, '断开') }}
              </button>
              <button class="btn sm ghost" @click="goChat">
                {{ t('connectors.goChat', {}, '去对话') }}
              </button>
            </template>
          </template>
        </div>
      </article>
    </div>

    <section class="conn-audit">
      <div class="audit-head">
        <div class="audit-title">
          <Icon name="activity" :size="15" />
          <b>{{ t('connectors.auditTitle', {}, '最近操作') }}</b>
          <span class="badge">{{ auditItems.length }}</span>
        </div>
        <button class="btn sm" @click="loadAudit">
          <Icon name="refresh" :size="13" /> {{ t('connectors.refresh', {}, '刷新') }}
        </button>
      </div>
      <div v-if="!auditItems.length" class="audit-empty">{{ t('connectors.auditEmpty', {}, '暂无操作记录') }}</div>
      <ul v-else class="audit-list">
        <li v-for="(entry, index) in auditItems" :key="index" :class="{ failed: !entry.ok }">
          <span class="audit-time mono">{{ entry.ts }}</span>
          <span class="audit-connector">{{ entry.connector }}</span>
          <span class="audit-action mono">{{ entry.action }}</span>
          <span class="audit-ok">{{ entry.ok ? 'OK' : 'FAIL' }}</span>
          <span v-if="entry.detail" class="audit-detail">{{ entry.detail }}</span>
        </li>
      </ul>
    </section>

    <AiBuildModal v-if="aiOpen" mode="connector" @close="aiOpen = false" @done="onConnectorBuilt" />

    <Modal v-if="connectOpen" :title="active ? active.title : ''" hide-footer @close="connectOpen = false">
      <div class="conn-form">
        <label v-if="(active?.auth?.modes || []).length > 1" class="form-field">
          <span>{{ t('connectors.mode', {}, '接入模式') }}</span>
          <select v-model="mode" class="select">
            <option v-for="value in active.auth.modes" :key="value" :value="value">
              {{ value === 'tenant' ? t('connectors.modeTenant', {}, '企业自建应用') : value === 'oauth' ? t('connectors.modeOauth', {}, '用户 OAuth 授权') : value }}
            </option>
          </select>
        </label>
        <label v-for="field in active?.auth?.fields || []" :key="field.key" class="form-field">
          <span>{{ field.label }}<em v-if="field.required">*</em></span>
          <input
            v-model="form[field.key]"
            class="field"
            :type="field.secret ? 'password' : field.type === 'number' ? 'number' : 'text'"
            :placeholder="fieldPlaceholder(field)"
          />
          <small v-if="field.help">{{ field.help }}</small>
        </label>
        <p v-if="mode === 'oauth'" class="form-hint">
          {{ t('connectors.oauthHelp', { name: active?.title || '飞书' }, `保存后会自动打开${active?.title || '飞书'}授权页；授权完成后回来点击“测试连接”。`) }}
        </p>
        <div class="form-actions">
          <button class="btn" @click="connectOpen = false">{{ t('connectors.cancel', {}, '取消') }}</button>
          <button class="btn primary" :disabled="opening" @click="submitConnect">
            {{ opening ? t('connectors.saving', {}, '保存中…') : t('connectors.save', {}, '保存') }}
          </button>
        </div>
        <a v-if="oauthUrl" :href="oauthUrl" class="oauth-link" target="_blank" rel="noopener">
          {{ t('connectors.openOauth', {}, '重新打开授权页面') }}
        </a>
      </div>
    </Modal>

  </div>
</template>

<style scoped>
.connectors-page {
  max-width: 1420px;
  padding-top: 26px;
  min-width: 0;
  overflow-x: hidden;
}

/* Hero */
.conn-hero {
  position: relative;
  overflow: hidden;
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 26px;
  padding: 30px 32px 28px;
  margin-bottom: 18px;
  border: 1px solid color-mix(in srgb, var(--brand) 18%, var(--line));
  border-radius: 24px;
  background: linear-gradient(125deg, color-mix(in srgb, var(--brand) 13%, var(--surface)) 0%, color-mix(in srgb, var(--brand-2) 7%, var(--surface)) 46%, var(--surface) 100%);
  box-shadow: 0 24px 60px color-mix(in srgb, var(--brand) 9%, transparent);
  animation: hy-rise 0.45s var(--ease) both;
}
.conn-hero::before {
  content: "";
  position: absolute;
  inset: 0;
  background:
    radial-gradient(420px 240px at 8% -10%, color-mix(in srgb, var(--brand) 22%, transparent), transparent 64%),
    radial-gradient(360px 220px at 92% 130%, color-mix(in srgb, var(--brand-2) 18%, transparent), transparent 66%);
  pointer-events: none;
}
.hero-orbs {
  position: absolute;
  inset: 0;
  pointer-events: none;
}
.hero-orbs span {
  position: absolute;
  border-radius: 50%;
  filter: blur(1px);
  opacity: 0.65;
}
.hero-orbs span:nth-child(1) {
  width: 190px;
  height: 190px;
  right: 140px;
  top: -110px;
  background: radial-gradient(circle, color-mix(in srgb, var(--brand) 28%, transparent), transparent 68%);
}
.hero-orbs span:nth-child(2) {
  width: 120px;
  height: 120px;
  right: 36px;
  bottom: -68px;
  background: radial-gradient(circle, color-mix(in srgb, var(--brand-2) 26%, transparent), transparent 68%);
}
.hero-orbs span:nth-child(3) {
  width: 74px;
  height: 74px;
  right: 330px;
  bottom: -42px;
  background: radial-gradient(circle, color-mix(in srgb, var(--good) 20%, transparent), transparent 70%);
}
.hero-copy {
  position: relative;
  z-index: 1;
  min-width: 0;
}
.conn-hero .page-kicker {
  margin-bottom: 8px;
  letter-spacing: 0.18em;
}
.conn-hero h1 {
  margin: 0 0 10px;
  font-size: clamp(30px, 3.1vw, 42px);
  line-height: 1.05;
  letter-spacing: -0.045em;
  background: linear-gradient(120deg, var(--ink) 18%, color-mix(in srgb, var(--brand) 58%, var(--ink)) 100%);
  -webkit-background-clip: text;
  background-clip: text;
  color: transparent;
}
.conn-hero p {
  margin: 0;
  max-width: 660px;
  color: var(--muted);
  font-size: 13px;
  line-height: 1.7;
}
.hero-stats {
  display: flex;
  gap: 7px;
  flex-wrap: wrap;
  margin-top: 18px;
}
.hero-stats span {
  display: inline-flex;
  align-items: baseline;
  gap: 6px;
  padding: 6px 12px;
  border-radius: 99px;
  border: 1px solid color-mix(in srgb, var(--brand) 18%, var(--line));
  background: color-mix(in srgb, var(--surface) 58%, transparent);
  color: var(--muted);
  font-size: 10.5px;
  backdrop-filter: blur(8px);
}
.hero-stats b {
  font-size: 15px;
  color: var(--ink);
  letter-spacing: -0.02em;
}
.hero-actions {
  position: relative;
  z-index: 1;
  display: flex;
  gap: 8px;
  flex-wrap: wrap;
  flex: 0 0 auto;
  padding-top: 4px;
}
.hero-btn {
  height: 38px;
  border-radius: 11px;
  white-space: nowrap;
}
.update-dot {
  display: inline-grid;
  place-items: center;
  min-width: 18px;
  height: 18px;
  padding: 0 5px;
  border-radius: 99px;
  background: var(--warn);
  color: #fff;
  font-size: 10px;
  font-weight: 700;
}

/* Tabs */
.conn-tabs {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
  margin-bottom: 16px;
  padding: 5px;
  background: color-mix(in srgb, var(--surface) 72%, transparent);
  border: 1px solid var(--line);
  border-radius: 14px;
  backdrop-filter: blur(14px);
  box-shadow: 0 10px 30px color-mix(in srgb, #000 4%, transparent);
  animation: hy-rise 0.45s 0.04s var(--ease) both;
}
.conn-tab {
  display: inline-flex;
  align-items: center;
  gap: 7px;
  height: 36px;
  padding: 0 14px;
  border-radius: 10px;
  border: 1px solid transparent;
  background: transparent;
  color: var(--muted);
  font-size: 12.5px;
  font-weight: 600;
  transition: all 0.16s var(--ease);
}
.conn-tab .icon {
  color: var(--faint);
  transition: color 0.16s var(--ease);
}
.conn-tab:hover {
  color: var(--ink);
  background: var(--surface-2);
}
.conn-tab.active {
  color: var(--ink);
  background: linear-gradient(120deg, color-mix(in srgb, var(--brand) 17%, var(--surface)), color-mix(in srgb, var(--brand-2) 9%, var(--surface)));
  border-color: color-mix(in srgb, var(--brand) 26%, var(--line));
  box-shadow: 0 6px 18px color-mix(in srgb, var(--brand) 12%, transparent);
}
.conn-tab.active .icon {
  color: var(--brand);
}
.tab-count {
  display: inline-grid;
  place-items: center;
  min-width: 20px;
  height: 18px;
  padding: 0 5px;
  border-radius: 99px;
  background: var(--surface-3);
  font-size: 10px;
}
.conn-tab.active .tab-count {
  background: color-mix(in srgb, var(--brand) 16%, transparent);
  color: var(--brand);
}
.tab-label-short {
  display: none;
}
.local-badge {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  margin-right: 6px;
}

/* Toolbar */
.conn-toolbar {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 11px;
  margin-bottom: 18px;
  animation: hy-rise 0.45s 0.06s var(--ease) both;
}
.search-box {
  display: flex;
  align-items: center;
  gap: 8px;
  flex: 1;
  min-width: 220px;
  height: 42px;
  padding: 0 13px;
  border-radius: 12px;
  border: 1px solid var(--line);
  background: color-mix(in srgb, var(--surface) 78%, transparent);
  color: var(--faint);
  transition: all 0.18s var(--ease);
}
.search-box:focus-within {
  border-color: var(--brand-line);
  background: var(--surface);
  box-shadow: 0 0 0 3px var(--brand-soft);
}
.search-input {
  flex: 1;
  min-width: 0;
  border: none;
  outline: none;
  background: transparent;
  font-size: 13px;
}
.category-row {
  display: flex;
  gap: 6px;
  flex-wrap: wrap;
}
.category-chip {
  height: 32px;
  padding: 0 13px;
  border-radius: 99px;
  border: 1px solid var(--line);
  background: color-mix(in srgb, var(--surface) 78%, transparent);
  color: var(--muted);
  font-size: 11.5px;
  transition: all 0.16s var(--ease);
}
.category-chip:hover {
  color: var(--ink);
  border-color: var(--line-strong);
  background: var(--surface);
}
.category-chip.active {
  color: var(--brand);
  background: var(--brand-soft);
  border-color: var(--brand-line);
}
.hidden-file {
  display: none;
}
.conn-error {
  display: flex;
  gap: 8px;
  align-items: center;
  margin-bottom: 14px;
  padding: 11px 14px;
  border: 1px solid color-mix(in srgb, var(--bad) 30%, var(--line));
  background: var(--bad-soft);
  color: var(--bad);
  border-radius: 12px;
  font-size: 12.5px;
}
.conn-warn {
  display: flex;
  gap: 8px;
  align-items: center;
  margin-bottom: 14px;
  padding: 11px 14px;
  border: 1px solid color-mix(in srgb, var(--warn) 32%, var(--line));
  background: var(--warn-soft);
  color: var(--warn);
  border-radius: 12px;
  font-size: 12.5px;
}

/* Grid + cards */
.conn-grid {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(340px, 1fr));
  gap: 14px;
  margin-bottom: 24px;
  animation: hy-rise 0.5s 0.08s var(--ease) both;
}
.conn-card {
  position: relative;
  overflow: hidden;
  display: flex;
  flex-direction: column;
  gap: 11px;
  padding: 18px;
  border: 1px solid var(--line);
  border-radius: 18px;
  background: linear-gradient(180deg, var(--surface), color-mix(in srgb, var(--surface-2) 40%, var(--surface)));
  transition: transform 0.2s var(--ease), border-color 0.2s var(--ease), box-shadow 0.2s var(--ease);
}
.conn-card::before {
  content: "";
  position: absolute;
  inset: 0 0 auto;
  height: 1px;
  background: linear-gradient(90deg, transparent, color-mix(in srgb, var(--brand) 34%, transparent), transparent);
  opacity: 0;
  transition: opacity 0.2s var(--ease);
}
.conn-card:hover {
  border-color: var(--line-strong);
  transform: translateY(-3px);
  box-shadow: 0 22px 48px color-mix(in srgb, var(--brand) 10%, transparent);
}
.conn-card:hover::before {
  opacity: 1;
}
.conn-card.failed {
  border-color: color-mix(in srgb, var(--bad) 40%, var(--line));
}
.card-top {
  display: flex;
  align-items: flex-start;
  gap: 11px;
}
.card-icon {
  width: 46px;
  height: 46px;
  flex: 0 0 46px;
  display: grid;
  place-items: center;
  border-radius: 14px;
  border: 1px solid color-mix(in srgb, var(--brand) 20%, var(--line));
  background: linear-gradient(140deg, color-mix(in srgb, var(--brand) 18%, var(--surface)), color-mix(in srgb, var(--brand-2) 10%, var(--surface)));
  color: var(--brand);
  box-shadow: inset 0 1px 0 rgba(255, 255, 255, 0.12);
}
.conn-card.cat-code .card-icon {
  color: var(--brand);
}
.conn-card.cat-collab .card-icon {
  color: var(--good);
  border-color: color-mix(in srgb, var(--good) 22%, var(--line));
  background: linear-gradient(140deg, color-mix(in srgb, var(--good) 16%, var(--surface)), color-mix(in srgb, var(--brand-2) 9%, var(--surface)));
}
.conn-card.cat-other .card-icon {
  color: var(--warn);
  border-color: color-mix(in srgb, var(--warn) 22%, var(--line));
  background: linear-gradient(140deg, color-mix(in srgb, var(--warn) 15%, var(--surface)), color-mix(in srgb, var(--brand) 9%, var(--surface)));
}
.card-head {
  flex: 1;
  min-width: 0;
}
.card-title-row {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
}
.card-title-row h3 {
  margin: 0;
  font-size: 14.5px;
  letter-spacing: -0.015em;
}
.card-meta {
  display: block;
  margin-top: 2px;
  color: var(--faint);
  font-size: 10.5px;
}
.status {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  padding: 2px 8px;
  border-radius: 99px;
  border: 1px solid var(--line);
  background: var(--surface-2);
  color: var(--muted);
  font-size: 10.5px;
  white-space: nowrap;
}
.status .dot {
  width: 6px;
  height: 6px;
  border-radius: 50%;
  background: var(--faint);
}
.status.on {
  color: var(--good);
  border-color: color-mix(in srgb, var(--good) 30%, var(--line));
  background: var(--good-soft);
}
.status.on .dot {
  background: var(--good);
  box-shadow: 0 0 0 3px color-mix(in srgb, var(--good) 18%, transparent);
}
.card-desc {
  margin: 0;
  flex: 1;
  font-size: 12px;
  line-height: 1.6;
  color: var(--muted);
  display: -webkit-box;
  -webkit-line-clamp: 3;
  -webkit-box-orient: vertical;
  overflow: hidden;
}
.card-tags {
  display: flex;
  flex-wrap: wrap;
  gap: 5px;
}
.card-error {
  display: flex;
  gap: 6px;
  align-items: center;
  padding: 6px 8px;
  border-radius: 8px;
  background: var(--bad-soft);
  color: var(--bad);
  font-size: 11px;
}
.card-foot {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 6px;
  padding-top: 11px;
  border-top: 1px solid var(--line);
}
.card-foot .spacer {
  flex: 1;
}

/* Empty */
.conn-empty {
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 8px;
  padding: 56px 24px;
  margin-bottom: 24px;
  border: 1px dashed var(--line-strong);
  border-radius: 20px;
  background: color-mix(in srgb, var(--surface-2) 60%, transparent);
  text-align: center;
  animation: hy-rise 0.45s var(--ease) both;
}
.empty-icon {
  width: 56px;
  height: 56px;
  display: grid;
  place-items: center;
  border-radius: 16px;
  border: 1px solid var(--brand-line);
  background: var(--brand-soft);
  color: var(--brand);
  margin-bottom: 4px;
}
.conn-empty b {
  font-size: 15px;
  letter-spacing: -0.01em;
}
.conn-empty p {
  margin: 0;
  max-width: 420px;
  color: var(--muted);
  font-size: 12.5px;
}
.empty-actions {
  display: flex;
  gap: 8px;
  flex-wrap: wrap;
  justify-content: center;
  margin-top: 8px;
}

/* Audit */
.conn-audit {
  border: 1px solid var(--line);
  border-radius: 16px;
  background: color-mix(in srgb, var(--surface) 82%, transparent);
  padding: 14px 16px;
  animation: hy-rise 0.5s 0.1s var(--ease) both;
}
.audit-head {
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 10px;
  margin-bottom: 8px;
}
.audit-title {
  display: flex;
  align-items: center;
  gap: 7px;
  color: var(--ink-2);
}
.audit-title .icon {
  color: var(--brand);
}
.audit-title b {
  font-size: 13px;
}
.audit-empty {
  font-size: 12.5px;
  color: var(--faint);
  padding: 8px 0;
}
.audit-list {
  list-style: none;
  margin: 0;
  padding: 0;
  display: flex;
  flex-direction: column;
  max-height: 260px;
  overflow: auto;
  font-size: 12px;
}
.audit-list li {
  display: flex;
  gap: 10px;
  align-items: baseline;
  padding: 5px 2px;
  border-bottom: 1px dashed var(--line);
}
.audit-list li:last-child {
  border-bottom: none;
}
.audit-time {
  color: var(--faint);
  white-space: nowrap;
  font-size: 10.5px;
}
.audit-connector {
  font-weight: 600;
  color: var(--ink-2);
  min-width: 72px;
}
.audit-action {
  color: var(--muted);
  font-size: 11px;
}
.audit-ok {
  color: var(--good);
  font-weight: 700;
  font-size: 10.5px;
}
.audit-list li.failed .audit-ok {
  color: var(--bad);
}
.audit-detail {
  color: var(--faint);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

/* Forms */
.conn-form {
  display: flex;
  flex-direction: column;
  gap: 13px;
}
.form-row {
  display: flex;
  gap: 12px;
}
.form-field {
  display: flex;
  flex-direction: column;
  gap: 6px;
  flex: 1;
  font-size: 12.5px;
  color: var(--ink-2);
}
.form-field em {
  color: var(--bad);
  font-style: normal;
  margin-left: 2px;
}
.form-field small {
  color: var(--faint);
  font-size: 11px;
  line-height: 1.5;
}
.form-hint {
  margin: 0;
  color: var(--muted);
  font-size: 11.5px;
  line-height: 1.55;
}
.form-actions {
  display: flex;
  justify-content: flex-end;
  gap: 8px;
  padding-top: 4px;
}
.oauth-link {
  color: var(--brand);
  font-size: 12px;
}

@keyframes hy-rise {
  from {
    opacity: 0;
    transform: translateY(12px);
  }
  to {
    opacity: 1;
    transform: translateY(0);
  }
}

@media (max-width: 860px) {
  .conn-hero {
    flex-direction: column;
    align-items: stretch;
  }
  .hero-actions {
    width: 100%;
    flex-wrap: wrap;
  }
  .hero-actions .btn {
    flex: 1 1 auto;
    min-width: 118px;
  }
}

@media (max-width: 720px) {
  .connectors-page {
    padding-top: 18px;
    width: 100%;
    max-width: 100%;
  }
  .conn-hero {
    flex-direction: column;
    align-items: stretch;
    padding: 22px 20px;
    border-radius: 20px;
    min-width: 0;
    max-width: 100%;
  }
  .hero-copy {
    min-width: 0;
  }
  .conn-hero h1 {
    font-size: 30px;
  }
  .conn-hero p {
    word-break: break-word;
  }
  .hero-stats {
    margin-top: 14px;
  }
  .conn-tabs {
    gap: 6px;
    flex-wrap: nowrap;
    overflow-x: auto;
    scrollbar-width: none;
  }
  .conn-tabs::-webkit-scrollbar {
    display: none;
  }
  .conn-tabs .spacer,
  .conn-tabs .local-badge {
    display: none;
  }
  .conn-tab {
    flex: 1 1 0;
    min-width: 0;
    justify-content: center;
    padding: 0 8px;
    font-size: 11.5px;
  }
  .tab-label-full {
    display: none;
  }
  .tab-label-short {
    display: inline;
  }
  .conn-toolbar {
    align-items: stretch;
  }
  .search-box {
    min-width: 0;
    width: 100%;
  }
  .category-row {
    width: 100%;
    overflow-x: auto;
    padding-bottom: 2px;
    flex-wrap: nowrap;
    scrollbar-width: none;
  }
  .category-row::-webkit-scrollbar {
    display: none;
  }
  .category-chip {
    flex: 0 0 auto;
  }
  .conn-grid {
    grid-template-columns: minmax(0, 1fr);
  }
  .conn-card {
    min-width: 0;
  }
  .card-top {
    min-width: 0;
  }
  .card-head {
    min-width: 0;
  }
  .card-foot {
    min-width: 0;
  }
  .form-row {
    flex-direction: column;
  }
  .card-foot .spacer {
    display: none;
  }
  .audit-connector {
    min-width: 0;
  }
  .audit-detail {
    display: none;
  }
}
</style>
