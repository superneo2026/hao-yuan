import { createRouter, createWebHashHistory } from 'vue-router'
import { getLayoutPref, isMobileDevice, isMobilePath } from '../utils/layout'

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
  { path: '/roles', name: 'roles', component: () => import('../views/Roles.vue') },
  { path: '/knowledge', name: 'knowledge', component: () => import('../views/Knowledge.vue') },
  { path: '/knowledge/base/:baseId', name: 'knowledge-base', component: () => import('../views/Knowledge.vue') },
  { path: '/knowledge/doc/:docId', name: 'knowledge-doc', component: () => import('../views/Knowledge.vue') },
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

router.beforeEach((to) => {
  const pref = getLayoutPref()
  const mobileRoute = isMobilePath(to.path)

  if (!mobileRoute && (pref === 'mobile' || (pref === 'auto' && isMobileDevice()))) {
    return { path: mobilePathFor(to), query: to.query, hash: to.hash }
  }

  if (mobileRoute && (pref === 'desktop' || (pref === 'auto' && !isMobileDevice()))) {
    return { path: desktopPathFor(to), query: to.query, hash: to.hash }
  }

  return true
})

export default router
