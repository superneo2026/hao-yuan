const AGENTS = {
  auto: { key: 'auto', icon: 'sparkles', labelKey: 'newTask.auto' },
  dev: { key: 'dev', icon: 'terminal', labelKey: 'newTask.coding' },
  coding: { key: 'dev', icon: 'terminal', labelKey: 'newTask.coding' },
  plan: { key: 'plan', icon: 'document', labelKey: 'newTask.plan' },
  general: { key: 'general', icon: 'message', labelKey: 'newTask.chat' },
  video: { key: 'video', icon: 'video', labelKey: 'newTask.auto' },
  robot: { key: 'robot', icon: 'cpu', labelKey: 'newTask.robot' },
  supervisor: { key: 'supervisor', icon: 'brain', labelKey: 'nav.supervisor' },
  orchestrator: { key: 'orchestrator', icon: 'network', labelKey: 'nav.orchestrator' }
}

export function agentInfo(kind) {
  return AGENTS[String(kind || '').toLowerCase()] || AGENTS.auto
}

export function agentClass(kind) {
  return `agent-${agentInfo(kind).key}`
}

export function agentIcon(kind) {
  return agentInfo(kind).icon
}

export function agentLabelKey(kind) {
  return agentInfo(kind).labelKey
}
