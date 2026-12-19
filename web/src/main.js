import { createApp } from 'vue'
import { initPwa } from './pwa'
import { tipDirective } from './utils/tooltip'
import { initI18n } from './i18n'
import './styles/theme.css'

initPwa()

if ('serviceWorker' in navigator && import.meta.env.PROD) {
  // A controller only exists when a previous service worker is already driving
  // the page. On the very first install there is none, so claiming the client
  // does not justify a reload (the page already loaded the latest build).
  const hadController = Boolean(navigator.serviceWorker.controller)
  // Register as early as possible so Chrome can surface beforeinstallprompt
  // on the first visit instead of waiting for a reload.
  navigator.serviceWorker.register('/sw.js').catch(() => {
    /* service worker is optional; ignore registration failures */
  })
  // When a *new* deploy takes over, reload once so the page uses the new hashed
  // assets instead of the previous build's index. Skipping this on first install
  // avoids a redundant second boot that doubled first-load time.
  let swRefreshing = false
  navigator.serviceWorker.addEventListener('controllerchange', () => {
    if (!hadController || swRefreshing) return
    swRefreshing = true
    window.location.reload()
  })
}

// Load the persisted locale chunk before importing app modules so any
// module-level t() call sees the right language on first paint.
initI18n()
  .catch(() => {})
  .then(async () => {
    const [{ default: App }, { default: router }] = await Promise.all([
      import('./App.vue'),
      import('./router')
    ])
    createApp(App).use(router).directive('tip', tipDirective).mount('#app')
  })
