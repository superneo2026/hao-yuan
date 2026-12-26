import { createRouter, createWebHashHistory } from 'vue-router'
import { getLayoutPref, isMobileDevice, isMobilePath } from '../utils/layout'

const CHUNK_RELOAD_KEY = 'hy.chunk.reload.at'
const CHUNK_RELOAD_COOLDOWN = 15000

function isChunkLoadError(error) {
  const text = String((error && (error.message || error)) || '')
  return /Failed to fetch dynamically imported module|error loading dynamically imported module|Importing a module script failed|Loading chunk \d+ failed|ChunkLoadError|dynamically imported module/i.test(text)
}

async function recoverFromChunkError() {
  if (typeof window === 'undefined') return false
  let last = 0
  try {
    last = Number(sessionStorage.getItem(CHUNK_RELOAD_KEY) || 0)
  } catch {
    last = 0
  }
  if (Date.now() - last < CHUNK_RELOAD_COOLDOWN) return false
  try {
    sessionStorage.setItem(CHUNK_RELOAD_KEY, String(Date.now()))
  } catch {
    /* storage is best-effort */
  }
  try {
    if ('serviceWorker' in navigator) {
      const registrations = await navigator.serviceWorker.getRegistrations()
      await Promise.all(registrations.map((registration) => registration.unregister()))
    }
    if (window.caches && window.caches.keys) {
      const keys = await window.caches.keys()
      await Promise.all(keys.map((key) => window.caches.delete(key)))
    }
  } catch {
    /* best-effort cache reset */
  }
  const url = new URL(window.location.href)
  url.searchParams.set('__hy', String(Date.now()))
  window.location.replace(url.toString())
  return true
}

if (typeof window !== 'undefined') {
  // Vite fires this when a dynamic-import preload cannot be fetched (e.g. the
  // chunk was removed by a newer deploy while this tab still runs the old build).
  window.addEventListener('vite:preloadError', (event) => {
    event.preventDefault()
    recoverFromChunkError()
  })
}

const routes = [
  { path: '/m', name: 'mobile-chats', component: () => import('../mobile/views/ChatsView.vue') },
  { path: '/m/c/:id', name: 'mobile-chat', component: () => import('../mobile/views/ChatView.vue') },
  { path: '/m/supervisor', name: 'mobile-supervisor', component: () => import('../mobile/views/SupervisorView.vue') },
  { path: '/m/terminal', name: 'mobile-terminal', component: () => import('../mobile/views/MobileTerminalView.vue'), meta: { mobileTitle: 'terminal.title' } },
  { path: '/m/ide', name: 'mobile-ide', component: () => import('../mobile/views/MobileIdeView.vue'), meta: { mobileTitle: 'ide.title' } },
  { path: '/m/tasks', name: 'mobile-tasks', component: () => import('../views/Orchestrator.vue'), meta: { mobileTitle: 'nav.orchestrator', mobileBack: '/m/me' } },
  { path: '/m/me', name: 'mobile-me', component: () => import('../mobile/views/MeView.vue') },
  { path: '/m/settings', name: 'mobile-settings', component: () => import('../views/Settings.vue'), meta: { mobileTitle: 'nav.settings', mobileBack: '/m/me' } },
  { path: '/m/skills', name: 'mobile-skills', component: () => import('../views/Skills.vue'), meta: { mobileTitle: 'nav.skills', mobileBack: '/m/me' } },
  { path: '/m/plugins', name: 'mobile-plugins', component: () => import('../views/Plugins.vue'), meta: { mobileTitle: 'plugins.myPluginsTitle', mobileBack: '/m/me' } },
  { path: '/m/plugins/center', name: 'mobile-plugin-center', component: () => import('../views/Plugins.vue'), meta: { mobileTitle: 'plugins.centerTitle', mobileBack: '/m/me' } },
  { path: '/m/connectors', name: 'mobile-connectors', component: () => import('../views/Connectors.vue'), meta: { mobileTitle: 'connectors.title', mobileBack: '/m/me' } },
  { path: '/m/connectors/center', name: 'mobile-connector-center', component: () => import('../views/Connectors.vue'), meta: { mobileTitle: 'connectors.tabCenter', mobileBack: '/m/connectors' } },
  { path: '/m/usage', name: 'mobile-usage', component: () => import('../views/Usage.vue'), meta: { mobileTitle: 'nav.usage', mobileBack: '/m/me' } },
  { path: '/m/data', name: 'mobile-data', component: () => import('../views/DataManagement.vue'), meta: { mobileTitle: 'nav.data', mobileBack: '/m/me' } },

  { path: '/', name: 'workbench', component: () => import('../views/Workbench.vue') },
  { path: '/s/:id', name: 'session', component: () => import('../views/Workbench.vue') },
  { path: '/ide', name: 'ide', component: () => import('../views/IdeView.vue') },
  { path: '/console', name: 'console', component: () => import('../views/Console.vue') },
  { path: '/skills', name: 'skills', component: () => import('../views/Skills.vue') },
  { path: '/evolution', name: 'evolution', component: () => import('../views/Evolution.vue') },
  { path: '/roles', name: 'roles', component: () => import('../views/Roles.vue') },
  { path: '/teams', name: 'teams', component: () => import('../views/Roles.vue') },
  { path: '/roles/new', name: 'role-new', component: () => import('../views/RoleEditor.vue') },
  { path: '/roles/:name/edit', name: 'role-edit', component: () => import('../views/RoleEditor.vue') },
  { path: '/teams/new', name: 'team-new', component: () => import('../views/RoleEditor.vue') },
  { path: '/teams/:name/edit', name: 'team-edit', component: () => import('../views/RoleEditor.vue') },
  { path: '/knowledge', name: 'knowledge', component: () => import('../views/Knowledge.vue') },
  { path: '/knowledge/html', name: 'knowledge-html', component: () => import('../views/Knowledge.vue') },
  { path: '/knowledge/standalone', name: 'knowledge-standalone', component: () => import('../views/KnowledgeWorkspace.vue') },
  { path: '/knowledge/base/:baseId', name: 'knowledge-base', component: () => import('../views/KnowledgeWorkspace.vue') },
  { path: '/knowledge/doc/:docId', name: 'knowledge-doc', component: () => import('../views/KnowledgeWorkspace.vue') },
  { path: '/plugins', name: 'plugins', component: () => import('../views/Plugins.vue') },
  { path: '/plugins/center', name: 'plugin-center', component: () => import('../views/Plugins.vue') },
  { path: '/connectors', name: 'connectors', component: () => import('../views/Connectors.vue') },
  { path: '/connectors/center', name: 'connector-center', component: () => import('../views/Connectors.vue') },
  { path: '/settings', name: 'settings', component: () => import('../views/Settings.vue') },
  { path: '/usage', name: 'usage', component: () => import('../views/Usage.vue') },
  { path: '/data', name: 'data', component: () => import('../views/DataManagement.vue') },
  { path: '/plugin/:name', name: 'plugin-app', component: () => import('../views/PluginAppView.vue') }
]

routes.push({ path: '/:pathMatch(.*)*', redirect: '/' })

function mobilePathFor(to) {
  if (to.name === 'session') return `/m/c/${encodeURIComponent(to.params.id || '')}`
  if (to.name === 'ide') return '/m/ide'
  if (to.name === 'console') return '/m/supervisor'
  if (to.name === 'settings') return '/m/me'
  if (to.name === 'skills') return '/m/skills'
  if (to.name === 'plugins') return '/m/plugins'
  if (to.name === 'plugin-center') return '/m/plugins/center'
  if (to.name === 'connectors') return '/m/connectors'
  if (to.name === 'connector-center') return '/m/connectors/center'
  if (to.name === 'usage') return '/m/usage'
  if (to.name === 'data') return '/m/data'
  return '/m'
}

const KNOWLEDGE_ROUTES = ['knowledge', 'knowledge-html', 'knowledge-base', 'knowledge-standalone', 'knowledge-doc']

function desktopPathFor(to) {
  if (to.name === 'mobile-chat') {
    const id = to.params.id
    return id ? `/s/${encodeURIComponent(id)}` : '/'
  }
  if (to.name === 'mobile-supervisor') return '/console'
  if (to.name === 'mobile-terminal') return '/'
  if (to.name === 'mobile-ide') return '/ide'
  if (to.name === 'mobile-tasks') return '/'
  if (to.name === 'mobile-me') return '/settings'
  if (to.name === 'mobile-settings') return '/settings'
  if (to.name === 'mobile-skills') return '/skills'
  if (to.name === 'mobile-plugins') return '/plugins'
  if (to.name === 'mobile-plugin-center') return '/plugins/center'
  if (to.name === 'mobile-connectors') return '/connectors'
  if (to.name === 'mobile-connector-center') return '/connectors/center'
  if (to.name === 'mobile-usage') return '/usage'
  if (to.name === 'mobile-data') return '/data'
  return '/'
}

const router = createRouter({
  history: createWebHashHistory(),
  routes,
  scrollBehavior: () => ({ top: 0 })
})

router.onError((error) => {
  if (isChunkLoadError(error)) recoverFromChunkError()
})

router.beforeEach((to) => {
  const pref = getLayoutPref()
  const mobileRoute = isMobilePath(to.path)

  // 知识库页面在手机端使用同一套自适应界面，不跳转到移动端会话页。
  if (KNOWLEDGE_ROUTES.includes(to.name)) return true

  if (!mobileRoute && (pref === 'mobile' || (pref === 'auto' && isMobileDevice()))) {
    return { path: mobilePathFor(to), query: to.query, hash: to.hash }
  }

  if (mobileRoute && (pref === 'desktop' || (pref === 'auto' && !isMobileDevice()))) {
    return { path: desktopPathFor(to), query: to.query, hash: to.hash }
  }

  return true
})

export default router
