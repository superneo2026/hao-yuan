import { createApp } from 'vue'
import App from './App.vue'
import router from './router'
import { initPwa } from './pwa'
import './styles/theme.css'

initPwa()

if ('serviceWorker' in navigator && import.meta.env.PROD) {
  // Register as early as possible so Chrome can surface beforeinstallprompt
  // on the first visit instead of waiting for a reload.
  navigator.serviceWorker.register('/sw.js').catch(() => {
    /* service worker is optional; ignore registration failures */
  })
}

createApp(App).use(router).mount('#app')
