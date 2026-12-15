// Realtime chat client state with client_msg_id idempotent merge.
// Root cause fixed: local optimistic user message (local-*) was appended as a
// second bubble when the server echoed message.saved with a stored id.

export function createRealtimeStore() {
  const state = {
    messages: [],
    events: [],
    sessions: [],
    plan: { steps: [], current: 0 },
    tools: [],
    approvals: [],
    deliverable: null,
  }

  function findIndex(predicate) {
    return state.messages.findIndex(predicate)
  }

  function upsertUserMessage(message) {
    const clientId = message.client_msg_id || message.clientMsgId || ''
    let index = clientId ? findIndex((item) => item.client_msg_id === clientId) : -1
    if (index < 0 && message.role === 'user') {
      // Fall back to the latest pending optimistic user message with same text.
      index = findIndex(
        (item) =>
          item.role === 'user' &&
          item.pending &&
          !item.client_msg_id?.startsWith('srv-') &&
          (message.client_msg_id ? true : item.text === message.text)
      )
    }
    if (index >= 0) {
      state.messages[index] = {
        ...state.messages[index],
        ...message,
        pending: false,
        client_msg_id: clientId || state.messages[index].client_msg_id,
      }
      return state.messages[index]
    }
    const entry = { ...message, pending: false }
    state.messages.push(entry)
    return entry
  }

  function sendUserMessage(text, send) {
    const clientMsgId = `c_${Date.now()}_${Math.random().toString(36).slice(2, 8)}`
    const optimistic = {
      id: `local-${clientMsgId}`,
      client_msg_id: clientMsgId,
      role: 'user',
      text,
      content: text,
      pending: true,
    }
    state.messages.push(optimistic)
    return send({ text, client_msg_id: clientMsgId })
  }

  function applyServerMessage(message) {
    if (!message || !message.role) return null
    const normalized = {
      id: message.id || `srv-${message.client_msg_id || Date.now()}`,
      client_msg_id: message.client_msg_id || '',
      role: message.role,
      text: message.text ?? message.content ?? '',
      content: message.content ?? message.text ?? '',
      pending: false,
    }
    if (normalized.role === 'user') {
      return upsertUserMessage({ ...normalized, pending: false })
    }
    const existing = normalized.id ? findIndex((item) => item.id === normalized.id) : -1
    if (existing >= 0) {
      state.messages[existing] = { ...state.messages[existing], ...normalized }
      return state.messages[existing]
    }
    state.messages.push(normalized)
    return normalized
  }

  function applyEvent(event, payload = {}) {
    state.events.push({ event, payload, time: Date.now() })
    if (event === 'message.saved') return applyServerMessage(payload)
    if (event === 'plan.updated') state.plan = { steps: payload.steps || [], current: payload.current || 0 }
    if (event === 'tool.start') state.tools.push({ call_id: payload.call_id, tool: payload.tool, args: payload.args, running: true })
    if (event === 'tool.end') {
      const index = state.tools.findIndex((item) => item.call_id === payload.call_id)
      const entry = { ...payload, running: false }
      if (index >= 0) state.tools[index] = { ...state.tools[index], ...entry }
      else state.tools.push(entry)
    }
    if (event === 'approval.requested') state.approvals.push(payload)
    if (event === 'approval.resolved') state.approvals = state.approvals.filter((item) => item.call_id !== payload.call_id)
    if (event === 'delivery.updated' || event === 'done') state.deliverable = payload.delivery || state.deliverable
    return null
  }

  return { state, sendUserMessage, applyServerMessage, applyEvent }
}
