import { createApp } from 'vue'
import App from './App.vue'
import router from './router'
import { initPwa } from './pwa'
import { tipDirective } from './utils/tooltip'
import './styles/theme.css'

initPwa()

if ('serviceWorker' in navigator && import.meta.env.PROD) {
  // Register as early as possible so Chrome can surface beforeinstallprompt
  // on the first visit instead of waiting for a reload.
  navigator.serviceWorker.register('/sw.js').catch(() => {
    /* service worker is optional; ignore registration failures */
  })
  // When a new deploy activates, reload once so the page uses the new hashed
  // assets instead of the previous build's index.
  let swRefreshing = false
  navigator.serviceWorker.addEventListener('controllerchange', () => {
    if (swRefreshing) return
    swRefreshing = true
    window.location.reload()
  })
}

createApp(App).use(router).directive('tip', tipDirective).mount('#app')
