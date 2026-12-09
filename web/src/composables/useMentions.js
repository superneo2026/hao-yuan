import { computed, ref } from 'vue'
import { api } from '../api/client'

export function useMentions() {
  const roleMentions = ref([])
  const docMentions = ref([])
  const pickerKind = ref('')
  const roleOptions = ref([])
  const docOptions = ref([])
  const rolesLoading = ref(false)
  const docsLoading = ref(false)
  let rolesLoaded = false
  let docsLoaded = false

  const selectedRoleKeys = computed(() => roleMentions.value.map((item) => item.name))
  const selectedDocKeys = computed(() => docMentions.value.map((item) => item.id))
  const mentionCount = computed(() => roleMentions.value.length + docMentions.value.length)

  async function ensureRoles() {
    if (rolesLoaded) return
    rolesLoading.value = true
    try {
      const res = await api.roles()
      const pool = [...(res.builtin || []), ...(res.installed?.roles || [])]
      const seen = new Set()
      const out = []
      for (const role of pool) {
        const name = role.name
        if (!name || seen.has(name)) continue
        seen.add(name)
        out.push({
          key: name,
          label: role.display_name || role.title || name,
          sub: role.description || ''
        })
      }
      roleOptions.value = out
      rolesLoaded = true
    } catch {
      /* roles are optional */
    } finally {
      rolesLoading.value = false
    }
  }

  async function ensureDocs(force = false) {
    if (docsLoading.value) return
    if (docsLoaded && !force) return
    docsLoading.value = true
    try {
      const res = await api.knowledgeAllDocs({ limit: 500 })
      docOptions.value = (res.docs || []).map((doc) => ({
        key: doc.id,
        label: doc.title || '未命名文档',
        sub: [doc.base_name, ...(Array.isArray(doc.tags) ? doc.tags : [])].filter(Boolean).join(' · '),
        base_name: doc.base_name || ''
      }))
      docsLoaded = true
    } catch {
      /* knowledge base is optional */
    } finally {
      docsLoading.value = false
    }
  }

  function open(kind) {
    pickerKind.value = kind === 'doc' ? 'doc' : 'role'
    if (pickerKind.value === 'role') ensureRoles()
    else ensureDocs(true)
  }

  function close() {
    pickerKind.value = ''
  }

  function toggleRole(option) {
    if (!option?.key) return
    const exists = roleMentions.value.some((item) => item.name === option.key)
    if (exists) {
      roleMentions.value = roleMentions.value.filter((item) => item.name !== option.key)
    } else {
      roleMentions.value = [...roleMentions.value, { name: option.key, label: option.label || option.key }]
    }
  }

  function toggleDoc(option) {
    if (!option?.key) return
    const exists = docMentions.value.some((item) => item.id === option.key)
    if (exists) {
      docMentions.value = docMentions.value.filter((item) => item.id !== option.key)
    } else {
      docMentions.value = [
        ...docMentions.value,
        { id: option.key, title: option.label || '未命名文档', base_name: option.base_name || '' }
      ]
    }
  }

  function removeRole(name) {
    roleMentions.value = roleMentions.value.filter((item) => item.name !== name)
  }

  function removeDoc(id) {
    docMentions.value = docMentions.value.filter((item) => item.id !== id)
  }

  function clear() {
    roleMentions.value = []
    docMentions.value = []
  }

  function payload() {
    const agents = roleMentions.value.map((item) => ({ name: item.name, label: item.label }))
    const docs = docMentions.value.map((item) => ({ id: item.id, title: item.title, base_name: item.base_name }))
    return { agent: agents.length === 1 ? agents[0].name : '', agents, docs }
  }

  return {
    roleMentions,
    docMentions,
    pickerKind,
    roleOptions,
    docOptions,
    rolesLoading,
    docsLoading,
    selectedRoleKeys,
    selectedDocKeys,
    mentionCount,
    open,
    close,
    toggleRole,
    toggleDoc,
    removeRole,
    removeDoc,
    clear,
    payload
  }
}
