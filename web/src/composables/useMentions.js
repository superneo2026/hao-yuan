import { computed, ref } from 'vue'
import { api } from '../api/client'

function uniqueBy(items, keyFn) {
  const seen = new Set()
  const out = []
  for (const item of items) {
    const key = keyFn(item)
    if (!key || seen.has(key)) continue
    seen.add(key)
    out.push(item)
  }
  return out
}

export function useMentions() {
  const roleMentions = ref([])
  const teamMentions = ref([])
  const docMentions = ref([])
  const htmlMentions = ref([])
  const skillMentions = ref([])
  const connectorMentions = ref([])

  const pickerOpen = ref(false)
  const loading = ref(false)
  const roleOptions = ref([])
  const teamOptions = ref([])
  const docOptions = ref([])
  const htmlOptions = ref([])
  const skillOptions = ref([])
  const connectorOptions = ref([])

  let rolesLoaded = false
  let teamsLoaded = false
  let skillsLoaded = false
  let connectorsLoaded = false
  let docsLoaded = false
  let htmlLoaded = false
  let rolesRequest = null

  function fetchRoles() {
    if (!rolesRequest) {
      rolesRequest = api.roles({ market: false }).catch(() => {
        rolesRequest = null
        return null
      })
    }
    return rolesRequest
  }

  const selectedKeys = computed(() => [
    ...roleMentions.value.map((item) => `role:${item.name}`),
    ...teamMentions.value.map((item) => `team:${item.name}`),
    ...docMentions.value.map((item) => `doc:${item.id}`),
    ...htmlMentions.value.map((item) => `html:${item.id}`),
    ...skillMentions.value.map((item) => `skill:${item.name}`),
    ...connectorMentions.value.map((item) => `connector:${item.name}`)
  ])
  const mentionCount = computed(
    () =>
      roleMentions.value.length +
      teamMentions.value.length +
      docMentions.value.length +
      htmlMentions.value.length +
      skillMentions.value.length +
      connectorMentions.value.length
  )
  const options = computed(() => [
    ...roleOptions.value,
    ...teamOptions.value,
    ...docOptions.value,
    ...htmlOptions.value,
    ...skillOptions.value,
    ...connectorOptions.value
  ])

  async function loadRoles() {
    if (rolesLoaded) return
    try {
      const res = await fetchRoles()
      if (!res) return
      const roles = [...(res.builtin || []), ...(res.installed?.roles || [])]
      roleOptions.value = uniqueBy(roles, (role) => role.name).map((role) => ({
        key: `role:${role.name}`,
        kind: 'role',
        name: role.name,
        label: role.display_name || role.title || role.name,
        sub: role.description || '',
        memberCount: 0
      }))
      rolesLoaded = true
    } catch {
      /* roles are optional */
    }
  }

  async function loadTeams() {
    if (teamsLoaded) return
    try {
      const res = await fetchRoles()
      if (!res) return
      const teams = [
        ...(res.builtin_teams || []),
        ...(res.installed?.teams || []),
        ...(res.teams || [])
      ]
      teamOptions.value = uniqueBy(teams, (team) => team.name).map((team) => {
        const roster = team.team || {}
        const lead = roster.leadRoleId || roster.leadAgent || ''
        const members = (roster.memberRoleIds || roster.memberAgents || []).filter(Boolean)
        const all = lead ? [lead, ...members.filter((name) => name !== lead)] : members
        return {
          key: `team:${team.name}`,
          kind: 'team',
          name: team.name,
          label: team.display_name || team.title || team.name,
          sub: team.description || '',
          members: all,
          memberCount: all.length
        }
      })
      teamsLoaded = true
    } catch {
      /* teams are optional */
    }
  }

  async function loadDocs(force = false) {
    if (docsLoaded && !force) return
    try {
      const res = await api.knowledgeDocBriefs({ limit: 500 })
      docOptions.value = (res.docs || []).map((doc) => ({
        key: `doc:${doc.id}`,
        kind: 'doc',
        id: doc.id,
        label: doc.title || '未命名文档',
        sub: doc.base_name || '',
        base_name: doc.base_name || ''
      }))
      docsLoaded = true
    } catch {
      /* knowledge base is optional */
    }
  }

  async function loadHtmlPages(force = false) {
    if (htmlLoaded && !force) return
    try {
      const res = await api.knowledgeHtmlPages({ page: 1, page_size: 100 })
      htmlOptions.value = (res.items || res.pages || []).map((page) => ({
        key: `html:${page.id}`,
        kind: 'html',
        id: page.id,
        doc_id: page.doc_id || '',
        label: page.title || 'HTML 页面',
        sub: [page.base_name || '', page.description || ''].filter(Boolean).join(' · '),
        base_name: page.base_name || ''
      }))
      htmlLoaded = true
    } catch {
      /* html pages are optional */
    }
  }

  async function loadSkills() {
    if (skillsLoaded) return
    try {
      const res = await api.skills()
      skillOptions.value = (Array.isArray(res) ? res : []).map((skill) => ({
        key: `skill:${skill.name}`,
        kind: 'skill',
        name: skill.name,
        label: skill.title || skill.name,
        sub: skill.description || '',
        enabled: skill.enabled !== false
      }))
      skillsLoaded = true
    } catch {
      /* skills are optional */
    }
  }

  async function loadConnectors() {
    if (connectorsLoaded) return
    try {
      const res = await api.connectors()
      connectorOptions.value = (res.items || []).map((item) => ({
        key: `connector:${item.name}`,
        kind: 'connector',
        name: item.name,
        label: item.title || item.name,
        sub: item.description || '',
        enabled: !!item.enabled,
        configured: !!item.configured
      }))
      connectorsLoaded = true
    } catch {
      /* connectors are optional */
    }
  }

  async function loadAll(force = false) {
    if (force) {
      docsLoaded = false
      htmlLoaded = false
    }
    if (loading.value) return
    if (rolesLoaded && teamsLoaded && skillsLoaded && connectorsLoaded && docsLoaded && htmlLoaded) return
    loading.value = true
    try {
      await Promise.allSettled([loadRoles(), loadTeams(), loadDocs(force), loadHtmlPages(force), loadSkills(), loadConnectors()])
    } finally {
      loading.value = false
    }
  }

  function open() {
    pickerOpen.value = true
    loadAll(true)
  }

  function close() {
    pickerOpen.value = false
  }

  function toggle(option) {
    if (!option?.kind) return
    if (option.kind === 'role') {
      const exists = roleMentions.value.some((item) => item.name === option.name)
      roleMentions.value = exists
        ? roleMentions.value.filter((item) => item.name !== option.name)
        : [...roleMentions.value, { name: option.name, label: option.label || option.name }]
      return
    }
    if (option.kind === 'team') {
      const exists = teamMentions.value.some((item) => item.name === option.name)
      teamMentions.value = exists
        ? teamMentions.value.filter((item) => item.name !== option.name)
        : [
            ...teamMentions.value,
            {
              name: option.name,
              label: option.label || option.name,
              members: Array.isArray(option.members) ? [...option.members] : []
            }
          ]
      return
    }
    if (option.kind === 'doc') {
      const exists = docMentions.value.some((item) => item.id === option.id)
      docMentions.value = exists
        ? docMentions.value.filter((item) => item.id !== option.id)
        : [
            ...docMentions.value,
            { id: option.id, title: option.label || '未命名文档', base_name: option.base_name || '' }
          ]
      return
    }
    if (option.kind === 'html') {
      const exists = htmlMentions.value.some((item) => item.id === option.id)
      htmlMentions.value = exists
        ? htmlMentions.value.filter((item) => item.id !== option.id)
        : [
            ...htmlMentions.value,
            {
              id: option.id,
              title: option.label || 'HTML 页面',
              base_name: option.base_name || '',
              doc_id: option.doc_id || ''
            }
          ]
      return
    }
    if (option.kind === 'skill') {
      const exists = skillMentions.value.some((item) => item.name === option.name)
      skillMentions.value = exists
        ? skillMentions.value.filter((item) => item.name !== option.name)
        : [...skillMentions.value, { name: option.name, label: option.label || option.name }]
      return
    }
    if (option.kind === 'connector') {
      const exists = connectorMentions.value.some((item) => item.name === option.name)
      connectorMentions.value = exists
        ? connectorMentions.value.filter((item) => item.name !== option.name)
        : [...connectorMentions.value, { name: option.name, label: option.label || option.name }]
    }
  }

  function removeKind(kind, id) {
    if (kind === 'role') roleMentions.value = roleMentions.value.filter((item) => item.name !== id)
    else if (kind === 'team') teamMentions.value = teamMentions.value.filter((item) => item.name !== id)
    else if (kind === 'doc') docMentions.value = docMentions.value.filter((item) => item.id !== id)
    else if (kind === 'html') htmlMentions.value = htmlMentions.value.filter((item) => item.id !== id)
    else if (kind === 'skill') skillMentions.value = skillMentions.value.filter((item) => item.name !== id)
    else if (kind === 'connector') connectorMentions.value = connectorMentions.value.filter((item) => item.name !== id)
  }

  function removeRole(name) {
    removeKind('role', name)
  }

  function removeDoc(id) {
    removeKind('doc', id)
  }

  function clear() {
    roleMentions.value = []
    teamMentions.value = []
    docMentions.value = []
    htmlMentions.value = []
    skillMentions.value = []
    connectorMentions.value = []
  }

  function payload() {
    const agents = roleMentions.value.map((item) => ({ name: item.name, label: item.label }))
    const docs = docMentions.value.map((item) => ({ id: item.id, title: item.title, base_name: item.base_name }))
    const htmlPages = htmlMentions.value.map((item) => ({ id: item.id, title: item.title, base_name: item.base_name }))
    const skills = skillMentions.value.map((item) => ({ name: item.name, label: item.label }))
    const connectors = connectorMentions.value.map((item) => ({ name: item.name, label: item.label }))
    const teams = teamMentions.value.map((item) => ({
      name: item.name,
      label: item.label,
      members: [...(item.members || [])]
    }))
    // 团队只在规划阶段展开为成员角色，消息元数据保持团队这一条，展示更清爽。
    const agentMap = new Map()
    for (const agent of agents) agentMap.set(agent.name, agent)
    for (const team of teams) {
      for (const name of team.members) {
        if (name && !agentMap.has(name)) agentMap.set(name, { name, label: name })
      }
    }
    return {
      agents,
      planAgents: [...agentMap.values()],
      docs,
      htmlPages,
      skills,
      connectors,
      teams
    }
  }

  return {
    roleMentions,
    teamMentions,
    docMentions,
    htmlMentions,
    skillMentions,
    connectorMentions,
    pickerOpen,
    loading,
    options,
    selectedKeys,
    mentionCount,
    open,
    close,
    toggle,
    removeKind,
    removeRole,
    removeDoc,
    clear,
    payload,
    loadAll
  }
}
