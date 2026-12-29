const BASE = import.meta.env.VITE_API_BASE || ''
const AUTH_TOKEN_KEY = 'hy.authToken'

export function getAuthToken() {
  try {
    return localStorage.getItem(AUTH_TOKEN_KEY) || ''
  } catch {
    return ''
  }
}

export function setAuthToken(token) {
  try {
    if (token) localStorage.setItem(AUTH_TOKEN_KEY, token)
    else localStorage.removeItem(AUTH_TOKEN_KEY)
  } catch {
    /* storage is best-effort */
  }
}

export function clearAuthToken() {
  setAuthToken('')
}

async function request(path, options = {}) {
  const headers = { ...(options.body instanceof FormData ? {} : { 'Content-Type': 'application/json' }), ...(options.headers || {}) }
  const token = getAuthToken()
  if (token) headers.Authorization = `Bearer ${token}`
  const response = await fetch(BASE + path, { ...options, headers })
  let payload = null
  try {
    payload = await response.json()
  } catch {
    payload = null
  }
  if (response.status === 401) {
    clearAuthToken()
    window.dispatchEvent(new CustomEvent('hy:unauthorized'))
  }
  if (!response.ok) {
    const message = payload?.message || payload?.detail || `HTTP ${response.status}`
    const error = new Error(message)
    error.code = payload?.code ?? response.status
    error.data = payload?.data
    throw error
  }
  if (payload && typeof payload.code === 'number' && payload.code !== 200) {
    const error = new Error(payload.message || 'Request failed')
    error.code = payload.code
    error.data = payload.data
    throw error
  }
  return payload?.data !== undefined ? payload.data : payload
}

function qs(params = {}) {
  const query = new URLSearchParams()
  Object.entries(params).forEach(([key, value]) => {
    if (value !== undefined && value !== null && value !== '') query.set(key, value)
  })
  const text = query.toString()
  return text ? `?${text}` : ''
}

function filenameFromResponse(response) {
  const header = response.headers.get('Content-Disposition') || ''
  const utf8 = header.match(/filename\*=UTF-8''([^;]+)/i)
  if (utf8) {
    try {
      return decodeURIComponent(utf8[1])
    } catch {
      return utf8[1]
    }
  }
  const plain = header.match(/filename="?([^";]+)"?/i)
  return plain ? plain[1] : 'document.md'
}

export async function supervisorChatStream({ message, chatId = '', model = '', onEvent, signal }) {
  const headers = { 'Content-Type': 'application/json' }
  const token = getAuthToken()
  if (token) headers.Authorization = `Bearer ${token}`
  const response = await fetch(`${BASE}/api/supervisor/chat/stream`, {
    method: 'POST',
    headers,
    body: JSON.stringify({ message, chat_id: chatId, model }),
    signal
  })
  if (response.status === 401) {
    clearAuthToken()
    window.dispatchEvent(new CustomEvent('hy:unauthorized'))
  }
  if (!response.ok || !response.body) {
    let detail = `HTTP ${response.status}`
    try {
      const payload = await response.json()
      detail = payload?.message || payload?.detail || detail
    } catch {
      /* ignore */
    }
    throw new Error(detail)
  }
  const reader = response.body.getReader()
  const decoder = new TextDecoder()
  let buffer = ''
  while (true) {
    const { value, done } = await reader.read()
    if (done) break
    buffer += decoder.decode(value, { stream: true })
    let boundary = buffer.indexOf('\n\n')
    while (boundary >= 0) {
      const chunk = buffer.slice(0, boundary)
      buffer = buffer.slice(boundary + 2)
      let event = 'message'
      let data = ''
      for (const line of chunk.split('\n')) {
        if (line.startsWith('event:')) event = line.slice(6).trim()
        else if (line.startsWith('data:')) data += line.slice(5).trim()
      }
      if (data) {
        try {
          onEvent?.(event, JSON.parse(data))
        } catch {
          /* skip malformed frames */
        }
      }
      boundary = buffer.indexOf('\n\n')
    }
  }
}

export async function knowledgeAiStream({ docId = '', action = 'ask', question = '', selection = '', content = '', language = '英语', onEvent, signal }) {
  const headers = { 'Content-Type': 'application/json' }
  const token = getAuthToken()
  if (token) headers.Authorization = `Bearer ${token}`
  const response = await fetch(`${BASE}/api/knowledge/ai/stream`, {
    method: 'POST',
    headers,
    body: JSON.stringify({
      doc_id: docId,
      action,
      question,
      selection,
      content,
      language
    }),
    signal
  })
  if (response.status === 401) {
    clearAuthToken()
    window.dispatchEvent(new CustomEvent('hy:unauthorized'))
  }
  if (!response.ok || !response.body) {
    let detail = `HTTP ${response.status}`
    try {
      const payload = await response.json()
      detail = payload?.message || payload?.detail || detail
    } catch {
      /* ignore */
    }
    throw new Error(detail)
  }
  const contentType = response.headers.get('Content-Type') || ''
  if (contentType.includes('application/json')) {
    const payload = await response.json()
    if (payload && typeof payload.code === 'number' && payload.code !== 200) {
      throw new Error(payload.message || 'AI 请求失败')
    }
    if (payload?.data?.text) onEvent?.('delta', { type: 'delta', text: payload.data.text })
    if (payload?.data) onEvent?.('done', { type: 'done', ...payload.data })
    return
  }
  const reader = response.body.getReader()
  const decoder = new TextDecoder()
  let buffer = ''
  const dispatch = (chunk) => {
    let event = 'message'
    let data = ''
    for (const line of chunk.split('\n')) {
      if (line.startsWith('event:')) event = line.slice(6).trim()
      else if (line.startsWith('data:')) data += line.slice(5).trim()
    }
    if (!data) return
    try {
      onEvent?.(event, JSON.parse(data))
    } catch {
      /* skip malformed frames */
    }
  }
  while (true) {
    const { value, done } = await reader.read()
    if (done) break
    buffer += decoder.decode(value, { stream: true })
    let boundary = buffer.indexOf('\n\n')
    while (boundary >= 0) {
      const chunk = buffer.slice(0, boundary)
      buffer = buffer.slice(boundary + 2)
      dispatch(chunk)
      boundary = buffer.indexOf('\n\n')
    }
  }
  buffer += decoder.decode()
  if (buffer.trim()) dispatch(buffer)
}

export const api = {
  health: () => request('/api/health'),
  updateCheck: () => request('/api/update/check'),
  updateApply: (force = false) => request('/api/update/apply', { method: 'POST', body: JSON.stringify({ confirm: true, force }) }),
  updateStatus: () => request('/api/update/status'),
  updateRestart: () => request('/api/update/restart', { method: 'POST', body: JSON.stringify({ confirm: true }) }),
  updateReminder: () => request('/api/update/reminder'),
  dismissUpdateReminder: () => request('/api/update/reminder/dismiss', { method: 'POST', body: JSON.stringify({}) }),
  info: () => request('/api/info'),
  models: () => request('/api/models'),
  config: () => request('/api/config'),
  configRaw: () => request('/api/config/raw'),
  discoverModels: (body) => request('/api/config/discover-models', { method: 'POST', body: JSON.stringify(body) }),
  saveConfig: (body) => request('/api/config', { method: 'PUT', body: JSON.stringify(body) }),
  agents: () => request('/api/agents'),
  tools: () => request('/api/tools'),

  sessions: (includeHidden = true) => request(`/api/sessions${qs({ include_hidden: includeHidden })}`),
  session: (id) => request(`/api/sessions/${id}`),
  createSession: (body) => request('/api/sessions', { method: 'POST', body: JSON.stringify(body), priority: 'high' }),
  patchSession: (id, body) => request(`/api/sessions/${id}`, { method: 'PATCH', body: JSON.stringify(body) }),
  hideSession: (id) => request(`/api/sessions/${id}`, { method: 'DELETE' }),
  unhideSession: (id) => request(`/api/sessions/${id}/unhide`, { method: 'POST' }),
  purgeSession: (id) => request(`/api/sessions/${id}/purge`, { method: 'DELETE' }),
  purgeAllSessions: () => request('/api/sessions', { method: 'DELETE' }),
  clearSession: (id) => request(`/api/sessions/${id}/clear`, { method: 'POST' }),
  messages: (id, { limit = 0, before = 0 } = {}) => request(`/api/sessions/${id}/messages${qs({ limit, before })}`),
  sendMessage: (id, content, locale = '', extra = {}) => request(`/api/sessions/${id}/messages`, { method: 'POST', body: JSON.stringify({ content, locale, ...extra }) }),
  uploadChatImage: (file) => {
    const form = new FormData()
    form.append('file', file)
    return request('/api/uploads/images', { method: 'POST', body: form })
  },
  events: (id, afterId = 0, { limit = 2000, run_id = '', tail = false } = {}) => request(`/api/sessions/${id}/events${qs({ after_id: afterId, limit, run_id, tail: tail ? 1 : '' })}`),
  cancel: (id) => request(`/api/sessions/${id}/cancel`, { method: 'POST' }),
  resume: (id) => request(`/api/sessions/${id}/resume`, { method: 'POST' }),
  confirm: (id, callId, ok) => request(`/api/sessions/${id}/confirm`, { method: 'POST', body: JSON.stringify({ call_id: callId, ok }) }),
  artifacts: (id) => request(`/api/sessions/${id}/artifacts`),
  snapshots: (id, limit = 200) => request(`/api/sessions/${id}/snapshots${qs({ limit })}`),
  revertStep: (id, step = null) => request(`/api/sessions/${id}/revert`, { method: 'POST', body: JSON.stringify(step == null ? {} : { step }) }),
  revertSnapshot: (id, snapshotId) => request(`/api/sessions/${id}/snapshots/${snapshotId}/revert`, { method: 'POST' }),

  approvals: (status = 'pending') => request(`/api/approvals${qs({ status })}`),
  resolveApproval: (id, approved, reason = '') => request(`/api/approvals/${id}/resolve`, { method: 'POST', body: JSON.stringify({ approved, reason }) }),

  skills: () => request('/api/skills'),
  skill: (name) => request(`/api/skills/${name}`),
  createSkill: (body) => request('/api/skills', { method: 'POST', body: JSON.stringify(body) }),
  updateSkill: (name, body) => request(`/api/skills/${name}`, { method: 'PUT', body: JSON.stringify(body) }),
  deleteSkill: (name) => request(`/api/skills/${name}`, { method: 'DELETE' }),
  uploadSkill: (file) => {
    const form = new FormData()
    form.append('file', file)
    return request('/api/skills/upload', { method: 'POST', body: form })
  },
  toggleSkill: (name, enabled) =>
    request(`/api/skills/${name}/toggle`, { method: 'POST', body: JSON.stringify({ enabled }) }),

  evolutionOverview: () => request('/api/evolution/overview'),
  evolutionMemories: (params = {}) => request(`/api/evolution/memories${qs(params)}`),
  evolutionAddMemory: (body) => request('/api/evolution/memories', { method: 'POST', body: JSON.stringify(body) }),
  evolutionUpdateMemory: (id, body) => request(`/api/evolution/memories/${encodeURIComponent(id)}`, { method: 'PUT', body: JSON.stringify(body) }),
  evolutionDeleteMemory: (id) => request(`/api/evolution/memories/${encodeURIComponent(id)}`, { method: 'DELETE' }),
  evolutionSkills: () => request('/api/evolution/skills'),
  evolutionSaveSkill: (body) => request('/api/evolution/skills', { method: 'POST', body: JSON.stringify(body) }),
  evolutionArchiveSkill: (name) => request(`/api/evolution/skills/${encodeURIComponent(name)}/archive`, { method: 'POST', body: JSON.stringify({}) }),
  evolutionRestoreSkill: (name) => request(`/api/evolution/skills/${encodeURIComponent(name)}/restore`, { method: 'POST', body: JSON.stringify({}) }),
  evolutionRollbackSkill: (name) => request(`/api/evolution/skills/${encodeURIComponent(name)}/rollback`, { method: 'POST', body: JSON.stringify({}) }),
  evolutionProposals: (params = {}) => request(`/api/evolution/proposals${qs(params)}`),
  evolutionApproveProposal: (id) => request(`/api/evolution/proposals/${encodeURIComponent(id)}/approve`, { method: 'POST', body: JSON.stringify({}) }),
  evolutionRejectProposal: (id) => request(`/api/evolution/proposals/${encodeURIComponent(id)}/reject`, { method: 'POST', body: JSON.stringify({}) }),
  evolutionActivity: (params = 50) => {
    const query = params && typeof params === 'object' ? params : { limit: params }
    return request(`/api/evolution/activity${qs(query)}`)
  },
  evolutionSettings: () => request('/api/evolution/settings'),
  evolutionSaveSettings: (body) => request('/api/evolution/settings', { method: 'PUT', body: JSON.stringify(body) }),
  evolutionRunCurator: (body = {}) => request('/api/evolution/curator/run', { method: 'POST', body: JSON.stringify(body) }),
  evolutionExport: () => request('/api/evolution/export'),
  evolutionImport: (payload) => request('/api/evolution/import', { method: 'POST', body: JSON.stringify({ payload }) }),

  evolutionPolicyOverview: (params = {}) => request(`/api/evolution-policy/overview${qs(params)}`),
  evolutionPolicySaveSettings: (body) => request('/api/evolution-policy/settings', { method: 'PUT', body: JSON.stringify(body) }),
  evolutionPolicyReset: () => request('/api/evolution-policy/reset', { method: 'POST', body: JSON.stringify({}) }),
  evolutionArchOverview: () => request('/api/evolution-architecture/overview'),
  evolutionArchSaveSettings: (body) => request('/api/evolution-architecture/settings', { method: 'PUT', body: JSON.stringify(body) }),
  evolutionArchAssign: (body) => request('/api/evolution-architecture/assign', { method: 'POST', body: JSON.stringify(body) }),
  evolutionArchApply: (id) => request(`/api/evolution-architecture/suggestions/${encodeURIComponent(id)}/apply`, { method: 'POST', body: JSON.stringify({}) }),
  evolutionArchReject: (id) => request(`/api/evolution-architecture/suggestions/${encodeURIComponent(id)}/reject`, { method: 'POST', body: JSON.stringify({}) }),
  evolutionArchRollback: () => request('/api/evolution-architecture/rollback', { method: 'POST', body: JSON.stringify({}) }),
  evolutionModelOverview: () => request('/api/evolution-model/overview'),
  evolutionModelSamples: (params = {}) => request(`/api/evolution-model/samples${qs(params)}`),
  evolutionModelSaveSettings: (body) => request('/api/evolution-model/settings', { method: 'PUT', body: JSON.stringify(body) }),
  evolutionModelExport: () => request('/api/evolution-model/export', { method: 'POST', body: JSON.stringify({}) }),
  evolutionModelTrain: () => request('/api/evolution-model/train', { method: 'POST', body: JSON.stringify({}) }),
  evolutionModelClear: () => request('/api/evolution-model/clear', { method: 'POST', body: JSON.stringify({}) }),

  plugins: () => request('/api/plugins'),
  pluginContributions: () => request('/api/plugins/contributions'),

  togglePlugin: (name, enabled) => request(`/api/plugins/${name}/toggle`, { method: 'POST', body: JSON.stringify({ enabled }) }),
  marketplace: (center = '') => request(`/api/marketplace/plugins${qs({ center })}`),
  installPlugin: (body) => request('/api/marketplace/install', { method: 'POST', body: JSON.stringify(body) }),
  uploadPlugin: (file, source = 'tracked') => {
    const form = new FormData()
    form.append('file', file)
    form.append('source', source)
    return request('/api/plugins/upload', { method: 'POST', body: form })
  },
  movePluginSource: (name, source) =>
    request(`/api/plugins/${name}/source`, { method: 'POST', body: JSON.stringify({ source }) }),
  uninstallPlugin: (name, purgeData = false) =>
    request(`/api/plugins/${name}?purge_data=${purgeData ? 'true' : 'false'}`, { method: 'DELETE' }),

  roles: (params = {}) => request(`/api/roles${qs(params)}`),
  installRole: (body) => request('/api/roles/install', { method: 'POST', body: JSON.stringify(body) }),
  uninstallRole: (type, name) => request(`/api/roles/${type}/${encodeURIComponent(name)}`, { method: 'DELETE' }),
  publishRole: (type, name) => request(`/api/roles/${type}/${encodeURIComponent(name)}/publish`, { method: 'POST' }),
  roleDetail: (type, name) => request(`/api/roles/${type}/${encodeURIComponent(name)}`),
  createRole: (body) => request('/api/roles/create', { method: 'POST', body: JSON.stringify(body) }),
  updateRole: (type, name, body) => request(`/api/roles/${type}/${encodeURIComponent(name)}`, { method: 'PUT', body: JSON.stringify(body) }),
  cloneRole: (source, to = '', type = 'role') => request('/api/roles/clone', { method: 'POST', body: JSON.stringify({ source, to, type }) }),
  roleTry: (type, name) => request(`/api/roles/${type}/${encodeURIComponent(name)}/try`, { method: 'POST' }),
  roleReferences: (type, name) => request(`/api/roles/${type}/${encodeURIComponent(name)}/references`),
  roleVersions: (type, name) => request(`/api/roles/${type}/${encodeURIComponent(name)}/versions`),
  rollbackRole: (type, name, version) => request(`/api/roles/${type}/${encodeURIComponent(name)}/rollback`, { method: 'POST', body: JSON.stringify({ version }) }),
  capabilitiesHealth: () => request('/api/capabilities/health'),
  dispatchPlan: (body) => request('/api/supervisor/dispatch', { method: 'POST', body: JSON.stringify(body) }),
  reviewSession: (sessionId) => request(`/api/supervisor/review/${encodeURIComponent(sessionId)}`, { method: 'POST' }),
  applySuggestion: (body) => request('/api/supervisor/apply-suggestion', { method: 'POST', body: JSON.stringify(body) }),
  saveAdhocTeam: (body) => request('/api/supervisor/adhoc/save', { method: 'POST', body: JSON.stringify(body) }),
  setDefaultRole: (name) => request('/api/roles/default', { method: 'POST', body: JSON.stringify({ name }) }),
  setDefaultExecutor: (value) => request('/api/roles/default-executor', { method: 'POST', body: JSON.stringify({ value }) }),
  setSelectedTeams: (teams) => request('/api/roles/selected-teams', { method: 'POST', body: JSON.stringify({ teams }) }),
  pickTeam: (body) => request('/api/roles/pick-team', { method: 'POST', body: JSON.stringify(body) }),
  setSessionAgent: (sessionId, agent) => request('/api/roles/session-agent', { method: 'POST', body: JSON.stringify({ session_id: sessionId, agent }) }),

  knowledgeConfig: () => request('/api/knowledge/config'),
  setKnowledgeConfig: (body) => request('/api/knowledge/config', { method: 'POST', body: JSON.stringify(body) }),
  knowledgeStats: () => request('/api/knowledge/stats'),
  knowledgeBases: () => request('/api/knowledge/bases'),
  createKnowledgeBase: (body) => request('/api/knowledge/bases', { method: 'POST', body: JSON.stringify(body) }),
  reorderKnowledgeBases: (ids) => request('/api/knowledge/bases/reorder', { method: 'POST', body: JSON.stringify({ ids }) }),
  updateKnowledgeBase: (id, body) => request(`/api/knowledge/bases/${id}`, { method: 'PUT', body: JSON.stringify(body) }),
  deleteKnowledgeBase: (id) => request(`/api/knowledge/bases/${id}`, { method: 'DELETE' }),
  knowledgeDocs: (id, params = {}) => request(`/api/knowledge/bases/${id}/docs${qs(params)}`),
  knowledgeAllDocs: (params = {}) => request(`/api/knowledge/docs${qs(params)}`),
  knowledgeDocBriefs: (params = {}) => request(`/api/knowledge/docs/brief${qs(params)}`),
  knowledgeTree: (id) => request(`/api/knowledge/bases/${id}/tree`),
  knowledgeStandaloneTree: () => request('/api/knowledge/standalone/tree'),
  moveKnowledgeNode: (body) => request('/api/knowledge/move', { method: 'POST', body: JSON.stringify(body) }),
  knowledgeFolders: (id) => request(`/api/knowledge/bases/${id}/folders`),
  createKnowledgeFolder: (id, body) => request(`/api/knowledge/bases/${id}/folders`, { method: 'POST', body: JSON.stringify(body) }),
  updateKnowledgeFolder: (id, body) => request(`/api/knowledge/folders/${id}`, { method: 'PUT', body: JSON.stringify(body) }),
  deleteKnowledgeFolder: (id) => request(`/api/knowledge/folders/${id}`, { method: 'DELETE' }),
  knowledgeDoc: (id) => request(`/api/knowledge/docs/${id}`),
  viewKnowledgeDoc: (id) => request(`/api/knowledge/docs/${id}/view`, { method: 'POST' }),
  starKnowledgeDoc: (id) => request(`/api/knowledge/docs/${id}/star`, { method: 'POST' }),
  relatedKnowledgeDocs: (id, limit = 6) => request(`/api/knowledge/docs/${id}/related${qs({ limit })}`),
  knowledgeDocVersions: (id) => request(`/api/knowledge/docs/${id}/versions`),
  knowledgeDocVersion: (id, versionId) => request(`/api/knowledge/docs/${id}/versions/${versionId}`),
  restoreKnowledgeDocVersion: (id, versionId) => request(`/api/knowledge/docs/${id}/versions/${versionId}/restore`, { method: 'POST' }),
  rollbackKnowledgeDoc: (id) => request(`/api/knowledge/docs/${id}/rollback`, { method: 'POST' }),
  downloadKnowledgeDoc: async (id) => {
    const token = getAuthToken()
    const response = await fetch(`${BASE}/api/knowledge/docs/${id}/download`, {
      headers: token ? { Authorization: `Bearer ${token}` } : {}
    })
    if (!response.ok) throw new Error(`HTTP ${response.status}`)
    return { blob: await response.blob(), filename: filenameFromResponse(response) }
  },
  addKnowledgeDocText: (id, body) =>
    id
      ? request(`/api/knowledge/bases/${id}/docs/text`, { method: 'POST', body: JSON.stringify(body) })
      : request('/api/knowledge/docs/text', { method: 'POST', body: JSON.stringify({ ...body, base_id: '' }) }),
  addKnowledgeDocFile: (id, file, title = '') => {
    const form = new FormData()
    form.append('file', file)
    if (title) form.append('title', title)
    if (!id) {
      form.append('base_id', '')
      return request('/api/knowledge/docs', { method: 'POST', body: form })
    }
    return request(`/api/knowledge/bases/${id}/docs`, { method: 'POST', body: form })
  },
  updateKnowledgeDoc: (id, body) => request(`/api/knowledge/docs/${id}`, { method: 'PUT', body: JSON.stringify(body) }),
  duplicateKnowledgeDoc: (id) => request(`/api/knowledge/docs/${id}/duplicate`, { method: 'POST' }),
  deleteKnowledgeDoc: (id) => request(`/api/knowledge/docs/${id}`, { method: 'DELETE' }),
  trashKnowledgeDoc: (id) => request(`/api/knowledge/docs/${id}/trash`, { method: 'POST' }),
  restoreKnowledgeDoc: (id) => request(`/api/knowledge/docs/${id}/restore`, { method: 'POST' }),
  knowledgeTrash: () => request('/api/knowledge/trash'),
  emptyKnowledgeTrash: () => request('/api/knowledge/trash', { method: 'DELETE' }),
  knowledgeTemplates: () => request('/api/knowledge/templates'),
  saveKnowledgeVersion: (id, body) => request(`/api/knowledge/docs/${id}/versions`, { method: 'POST', body: JSON.stringify(body) }),
  knowledgeComments: (id) => request(`/api/knowledge/docs/${id}/comments`),
  addKnowledgeComment: (id, body) => request(`/api/knowledge/docs/${id}/comments`, { method: 'POST', body: JSON.stringify(body) }),
  updateKnowledgeComment: (id, body) => request(`/api/knowledge/comments/${id}`, { method: 'PUT', body: JSON.stringify(body) }),
  deleteKnowledgeComment: (id) => request(`/api/knowledge/comments/${id}`, { method: 'DELETE' }),
  knowledgeSync: (id) => request(`/api/knowledge/sync/${id}`),
  saveKnowledgeSync: (id, content) => request(`/api/knowledge/sync/${id}`, { method: 'PUT', body: JSON.stringify({ content }) }),
  uploadKnowledgeAsset: (file) => {
    const form = new FormData()
    form.append('file', file)
    return request('/api/knowledge/assets', { method: 'POST', body: form })
  },
  knowledgeAi: (body) => request('/api/knowledge/ai', { method: 'POST', body: JSON.stringify(body) }),
  searchKnowledge: (body) => request('/api/knowledge/search', { method: 'POST', body: JSON.stringify(body) }),
  knowledgeHtmlPages: (params = {}) => request(`/api/knowledge/html-pages${qs(params)}`),
  knowledgeHtmlPage: (id) => request(`/api/knowledge/html-pages/${id}`),
  openKnowledgeHtmlPagesDir: () => request('/api/knowledge/html-pages/open-directory', { method: 'POST' }),
  openKnowledgeHtmlPageLocation: (id) => request(`/api/knowledge/html-pages/${id}/open-location`, { method: 'POST' }),
  deleteKnowledgeHtmlPage: (id) => request(`/api/knowledge/html-pages/${id}`, { method: 'DELETE' }),

  connectors: (params = {}) => request(`/api/connectors${qs(params)}`),
  connectorCategories: () => request('/api/connectors/categories'),
  connectorsAudit: (limit = 50) => request(`/api/connectors/audit${qs({ limit })}`),
  connectorMarket: (center = '') => request(`/api/connectors/market${qs({ center })}`),
  installConnectorUpdate: (body) =>
    request('/api/connectors/market/install', { method: 'POST', body: JSON.stringify(body) }),
  rollbackConnector: (name) =>
    request(`/api/connectors/${encodeURIComponent(name)}/rollback`, { method: 'POST' }),
  uninstallConnector: (name) =>
    request(`/api/connectors/${encodeURIComponent(name)}/uninstall`, { method: 'POST' }),
  connector: (name) => request(`/api/connectors/${encodeURIComponent(name)}`),
  connectConnector: (name, values, mode = '') =>
    request(`/api/connectors/${encodeURIComponent(name)}/connect`, {
      method: 'POST',
      body: JSON.stringify({ values, mode })
    }),
  testConnector: (name) =>
    request(`/api/connectors/${encodeURIComponent(name)}/test`, { method: 'POST' }),
  toggleConnector: (name, enabled) =>
    request(`/api/connectors/${encodeURIComponent(name)}/toggle`, {
      method: 'POST',
      body: JSON.stringify({ enabled })
    }),
  disconnectConnector: (name) =>
    request(`/api/connectors/${encodeURIComponent(name)}/disconnect`, { method: 'POST' }),
  connectorOauthStart: (name) =>
    request(`/api/connectors/${encodeURIComponent(name)}/oauth/start`),
  uploadConnector: (file) => {
    const form = new FormData()
    form.append('file', file)
    return request('/api/connectors/upload', { method: 'POST', body: form })
  },
  connectorsCustom: () => request('/api/connectors/custom/list'),
  saveCustomConnector: (body) =>
    request('/api/connectors/custom/save', { method: 'POST', body: JSON.stringify(body) }),
  deleteCustomConnector: (name) =>
    request(`/api/connectors/custom/${encodeURIComponent(name)}`, { method: 'DELETE' }),
  testCustomConnector: (name) =>
    request(`/api/connectors/custom/${encodeURIComponent(name)}/test`, { method: 'POST' }),
  invokeCustomConnector: (name, action, params = {}) =>
    request(`/api/connectors/custom/${encodeURIComponent(name)}/invoke`, {
      method: 'POST',
      body: JSON.stringify({ action, params })
    }),

  builderInfo: () => request('/api/builders/info'),
  buildSkill: (body) => request('/api/builders/skills', { method: 'POST', body: JSON.stringify(body) }),
  buildPlugin: (body) => request('/api/builders/plugins', { method: 'POST', body: JSON.stringify(body) }),
  buildConnector: (body) => request('/api/builders/connectors', { method: 'POST', body: JSON.stringify(body) }),
  buildHistory: (type, target) => request(`/api/builders/history${qs({ type, target })}`),
  buildRevert: (body) => request('/api/builders/revert', { method: 'POST', body: JSON.stringify(body) }),

  authStatus: () => request('/api/auth/status'),
  authSetup: (body) => request('/api/auth/setup', { method: 'POST', body: JSON.stringify(body) }),
  authLogin: (body) => request('/api/auth/login', { method: 'POST', body: JSON.stringify(body) }),
  authLogout: () => request('/api/auth/logout', { method: 'POST' }),
  authChange: (body) => request('/api/auth/change', { method: 'POST', body: JSON.stringify(body) }),
  authPolicy: (body) => request('/api/auth/policy', { method: 'PUT', body: JSON.stringify(body) }),
  authRecoveryRequest: (body) => request('/api/auth/recovery/request', { method: 'POST', body: JSON.stringify(body) }),
  authRecoveryReset: (body) => request('/api/auth/recovery/reset', { method: 'POST', body: JSON.stringify(body) }),
  authEmailGet: () => request('/api/auth/email'),
  authEmailSave: (body) => request('/api/auth/email', { method: 'PUT', body: JSON.stringify(body) }),
  authEmailTest: (body) => request('/api/auth/email/test', { method: 'POST', body: JSON.stringify(body || {}) }),

  settings: () => request('/api/settings'),
  saveGate: (mode, allow) => request('/api/settings/gate', { method: 'PUT', body: JSON.stringify({ mode, allow }) }),
  saveWorkspace: (workspace) => request('/api/settings/workspace', { method: 'PUT', body: JSON.stringify({ workspace }) }),
  saveSetting: (key, value) => request(`/api/settings/${key}`, { method: 'PUT', body: JSON.stringify({ value }) }),

  fsList: (path = '') => request(`/api/fs/list${qs({ path })}`),
  tree: (workspace, maxEntries = 2500) => request(`/api/workspace/tree${qs({ workspace, max_entries: maxEntries })}`),
  file: (workspace, path) => request(`/api/workspace/file${qs({ workspace, path })}`),
  changes: (workspace) => request(`/api/workspace/changes${qs({ workspace })}`),
  diff: (workspace, path = '') => request(`/api/workspace/diff${qs({ workspace, path })}`),
  saveFile: (payload) => request('/api/workspace/file', { method: 'PUT', body: JSON.stringify(payload) }),
  createPath: (payload) => request('/api/workspace/create', { method: 'POST', body: JSON.stringify(payload) }),
  movePath: (payload) => request('/api/workspace/move', { method: 'POST', body: JSON.stringify(payload) }),
  deletePath: (workspace, path, recursive = false) =>
    request(`/api/workspace/path${qs({ workspace, path, recursive: recursive ? 'true' : '' })}`, { method: 'DELETE' }),

  usageToday: () => request('/api/usage/today'),
  usageDaily: (days = 14) => request(`/api/usage/daily${qs({ days })}`),
  usageByModel: () => request('/api/usage/by-model'),

  dataOverview: () => request('/api/data/overview'),
  dataRows: (table, page = 1, pageSize = 50) =>
    request(`/api/data/rows${qs({ table, page, page_size: pageSize })}`),
  dataConversations: (params = {}) => request(`/api/data/conversations${qs(params)}`),
  dataConversationMessages: (id, params = {}) =>
    request(`/api/data/conversations/${encodeURIComponent(id)}/messages${qs(params)}`),
  dataCleanup: (body) => request('/api/data/cleanup', { method: 'POST', body: JSON.stringify(body) }),
  dataVacuum: () => request('/api/data/vacuum', { method: 'POST', body: JSON.stringify({ confirm: true }) }),

  supervisorOverview: () => request('/api/supervisor/overview'),
  supervisorConsole: (page = 1) => request(`/api/supervisor/console${qs({ page })}`),
  supervisorAct: (sessionId, action) => request('/api/supervisor/act', { method: 'POST', body: JSON.stringify({ session_id: sessionId, action }) }),
  supervisorChat: (message, chatId = '', model = '') => request('/api/supervisor/chat', { method: 'POST', body: JSON.stringify({ message, chat_id: chatId, model }) }),
  supervisorChats: () => request('/api/supervisor/chats'),
  supervisorMessages: (chatId) => request(`/api/supervisor/chats/${encodeURIComponent(chatId)}/messages`),
  supervisorCreateChat: () => request('/api/supervisor/chats', { method: 'POST' }),
  supervisorClearMessages: (chatId) => request(`/api/supervisor/chats/${encodeURIComponent(chatId)}/messages`, { method: 'DELETE' }),
  supervisorDeleteChat: (chatId) => request(`/api/supervisor/chats/${encodeURIComponent(chatId)}`, { method: 'DELETE' }),

  orchestrations: (params = {}) => request(`/api/orchestrations${qs(params)}`),
  orchestration: (id) => request(`/api/orchestrations/${id}`),
  createOrchestration: (body) => request('/api/orchestrations', { method: 'POST', body: JSON.stringify(body) }),
  planOrchestration: (body) => request('/api/orchestrations/plan', { method: 'POST', body: JSON.stringify(body) }),
  advanceOrchestration: (id) => request(`/api/orchestrations/${id}/advance`, { method: 'POST' }),
  appendOrchestration: (id, body) => request(`/api/orchestrations/${id}/append`, { method: 'POST', body: JSON.stringify(body) }),
  stopOrchestration: (id) => request(`/api/orchestrations/${id}/stop`, { method: 'POST' }),
  mergeOrchestration: (id) => request(`/api/orchestrations/${id}/merge`, { method: 'POST' })
}

export function artifactUrl(id) {
  return `${BASE}/api/artifacts/${id}/file`
}

export function absoluteUrl(url) {
  if (!url) return ''
  if (/^(https?:|data:|blob:)/i.test(url)) return url
  if (typeof window === 'undefined' || !window.location) return url
  try {
    return new URL(url, window.location.href).href
  } catch {
    return url
  }
}

export function knowledgeHtmlPageUrl(page, kind = 'view') {
  const id = typeof page === 'string' ? page : page?.id || page?.html_page_id || ''
  if (!id) return ''
  return `${BASE}/api/knowledge/html-pages/${encodeURIComponent(id)}/${kind}`
}

export function knowledgeAssetUrl(url) {
  if (!url) return ''
  if (/^(https?:|data:|blob:)/i.test(url)) return url
  const token = getAuthToken()
  if (!token) return url
  return `${url}${url.includes('?') ? '&' : '?'}token=${encodeURIComponent(token)}`
}

export function chatImageUrl(image) {
  const id = typeof image === 'string' ? image : image?.id || ''
  if (!id) return ''
  const raw = String(image?.url || `/api/uploads/images/${encodeURIComponent(id)}`)
  const url = /^(https?:|data:|blob:)/i.test(raw) ? raw : `${BASE}${raw}`
  const token = getAuthToken()
  if (!token || /^(https?:|data:|blob:)/i.test(raw) || /[?&]token=/.test(url)) return url
  return `${url}${url.includes('?') ? '&' : '?'}token=${encodeURIComponent(token)}`
}

export function textArtifactUrl(id, download = false) {
  return `${BASE}/api/artifacts/${id}/file${download ? '?download=true' : ''}`
}

export async function listTerminalSessions() {
  return request('/api/terminal/sessions')
}

export async function killTerminalSession(sessionId) {
  if (!sessionId) return null
  return request(`/api/terminal/sessions/${encodeURIComponent(sessionId)}`, { method: 'DELETE' })
}
