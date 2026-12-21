import { reactive } from 'vue'

const state = reactive({
  tabs: [],
  activeId: '',
  counter: 0
})

export function openHtmlPreview(url, title = '') {
  if (!url) return ''
  const existing = state.tabs.find((tab) => tab.url === url)
  if (existing) {
    state.activeId = existing.id
    if (title) existing.title = title
    return existing.id
  }
  const id = `html-tab-${++state.counter}`
  state.tabs.push({
    id,
    url,
    title: title || 'HTML',
    nonce: 0
  })
  state.activeId = id
  return id
}

export function activateHtmlTab(id) {
  if (!id) {
    state.activeId = ''
    return
  }
  if (state.tabs.some((tab) => tab.id === id)) state.activeId = id
}

export function deactivateHtmlTab() {
  state.activeId = ''
}

export function closeHtmlTab(id) {
  const index = state.tabs.findIndex((tab) => tab.id === id)
  if (index < 0) return
  const wasActive = state.activeId === id
  state.tabs.splice(index, 1)
  if (wasActive) {
    const next = state.tabs[index] || state.tabs[index - 1] || null
    state.activeId = next ? next.id : ''
  }
}

export function reloadHtmlTab(id) {
  const tab = state.tabs.find((item) => item.id === id)
  if (tab) tab.nonce += 1
}

export function useHtmlPreview() {
  return {
    preview: state,
    openHtmlPreview,
    activateHtmlTab,
    deactivateHtmlTab,
    closeHtmlTab,
    reloadHtmlTab
  }
}
