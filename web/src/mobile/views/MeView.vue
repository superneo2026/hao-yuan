<script setup>
import { computed } from 'vue'
import { useRouter } from 'vue-router'
import { logoutAccount, setTheme, state, toast } from '../../stores/app'
import { t } from '../../i18n'
import { pwa, showPwaInstall, requestPwaInstall } from '../../pwa'
import { setLayoutPref } from '../../utils/layout'
import Icon from '../../components/Icon.vue'
import LanguageSelect from '../../components/LanguageSelect.vue'
import PwaInstallButton from '../../components/PwaInstallButton.vue'

const router = useRouter()

const accountName = computed(() => state.auth.username || t('auth.account'))
const version = computed(() => state.health?.version || '—')
const isDark = computed(() => state.theme === 'dark')
const installVisible = computed(() => showPwaInstall.value)

const menu = [
  { path: '/m/ide', labelKey: 'ide.title', icon: 'code' },
  { path: '/m/terminal', labelKey: 'terminal.title', icon: 'terminal' },
  { path: '/m/tasks', labelKey: 'nav.orchestrator', icon: 'network' },
  { path: '/m/skills', labelKey: 'nav.skills', icon: 'sparkles' },
  { path: '/m/plugins', labelKey: 'plugins.tabInstalled', icon: 'puzzle' },
  { path: '/m/connectors', labelKey: 'connectors.title', icon: 'key' },
  { path: '/m/usage', labelKey: 'nav.usage', icon: 'chart' },
  { path: '/m/data', labelKey: 'nav.data', icon: 'database' },
  { path: '/m/settings', labelKey: 'nav.settings', icon: 'settings' }
]

function toggleTheme() {
  setTheme(isDark.value ? 'light' : 'dark')
}

function openAccount() {
  if (state.auth.enabled && state.auth.configured) state.accountOpen = true
  else router.push('/m/settings')
}

async function installApp() {
  const outcome = await requestPwaInstall()
  if (outcome === 'installed') {
    toast(t('pwa.alreadyInstalled'), 'info', 4200)
    return
  }
  if (outcome === 'unavailable' || outcome === 'dismissed') {
    toast(pwa.ios ? t('pwa.iosHint') : t('pwa.androidHint'), 'info', 5600)
  }
}

function useDesktop() {
  setLayoutPref('desktop')
  router.push('/')
}

async function logout() {
  if (!window.confirm(t('auth.logout') + '?')) return
  await logoutAccount()
}
</script>

<template>
  <section class="me">
    <header class="me-head">
      <div class="me-profile" @click="openAccount">
        <div class="me-avatar">{{ (accountName || 'H').slice(0, 1).toUpperCase() }}</div>
        <div class="me-copy">
          <b>{{ accountName }}</b>
          <span>
            <Icon :name="state.auth.enabled ? 'shield' : 'database'" :size="11" />
            {{ state.auth.enabled ? t('auth.protectedBadge') : t('auth.localOnly') }}
          </span>
        </div>
        <Icon name="chevron-right" :size="16" class="me-arrow" />
      </div>
      <div class="me-actions">
        <PwaInstallButton />
        <span class="me-version mono">v{{ version }}</span>
      </div>
    </header>

    <div class="me-scroll">
      <section class="me-card">
        <button type="button" class="me-row" @click="toggleTheme">
          <span class="me-row-icon"><Icon :name="isDark ? 'moon' : 'sun'" :size="18" /></span>
          <span class="me-row-copy">
            <b>{{ isDark ? t('nav.switchLight') : t('nav.switchDark') }}</b>
            <span>{{ t('settings.appearance') }}</span>
          </span>
          <span class="me-switch" :class="{ on: isDark }"><span /></span>
        </button>

        <div class="me-row">
          <span class="me-row-icon"><Icon name="globe" :size="18" /></span>
          <span class="me-row-copy">
            <b>{{ t('nav.language') }}</b>
          </span>
          <LanguageSelect compact />
        </div>

        <button v-if="installVisible" type="button" class="me-row" @click="installApp">
          <span class="me-row-icon"><Icon name="install-app" :size="18" /></span>
          <span class="me-row-copy">
            <b>{{ t('pwa.install') }}</b>
            <span>{{ t('pwa.confirmDesc') }}</span>
          </span>
          <Icon name="chevron-right" :size="15" class="me-arrow" />
        </button>
      </section>

      <section class="me-card">
        <router-link v-for="item in menu" :key="item.path" :to="item.path" class="me-row">
          <span class="me-row-icon"><Icon :name="item.icon" :size="18" /></span>
          <span class="me-row-copy"><b>{{ t(item.labelKey) }}</b></span>
          <Icon name="chevron-right" :size="15" class="me-arrow" />
        </router-link>
      </section>

      <section class="me-card">
        <button type="button" class="me-row" @click="useDesktop">
          <span class="me-row-icon"><Icon name="panel" :size="18" /></span>
          <span class="me-row-copy">
            <b>{{ t('nav.workbench') }}</b>
            <span>{{ t('session.commandTeamDesc') }}</span>
          </span>
          <Icon name="external" :size="15" class="me-arrow" />
        </button>
        <button v-if="state.auth.enabled && state.auth.authenticated" type="button" class="me-row danger" @click="logout">
          <span class="me-row-icon"><Icon name="log-out" :size="18" /></span>
          <span class="me-row-copy"><b>{{ t('auth.logout') }}</b></span>
        </button>
      </section>

      <div class="me-foot">
        <span>HaoYuan · {{ t('app.tagline') }}</span>
        <span class="mono">v{{ version }}</span>
      </div>
    </div>
  </section>
</template>

<style scoped>
.me { flex: 1; min-height: 0; display: flex; flex-direction: column; background:
  radial-gradient(620px 340px at 90% -8%, var(--chat-wash-1), transparent 64%),
  radial-gradient(480px 280px at 0% 104%, var(--chat-wash-2), transparent 62%);
}
.me-head { flex: 0 0 auto; display: flex; align-items: center; gap: 10px; padding: calc(14px + env(safe-area-inset-top, 0px)) 16px 12px; }
.me-profile { flex: 1; min-width: 0; display: flex; align-items: center; gap: 11px; padding: 10px 12px; border: 1px solid var(--line); border-radius: 17px; background: color-mix(in srgb, var(--surface) 78%, transparent); }
.me-profile:active { background: var(--surface-2); }
.me-avatar { width: 44px; height: 44px; flex: 0 0 44px; display: grid; place-items: center; border-radius: 14px; color: #fff; font-size: 19px; font-weight: 800; background: var(--brand-gradient-vivid); box-shadow: 0 10px 24px color-mix(in srgb, var(--brand) 32%, transparent), inset 0 1px 0 rgba(255,255,255,.26); }
.me-copy { flex: 1; min-width: 0; display: flex; flex-direction: column; gap: 2px; }
.me-copy b { font-size: 15px; letter-spacing: -.02em; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.me-copy span { display: flex; align-items: center; gap: 4px; color: var(--muted); font-size: 10.5px; }
.me-arrow { color: var(--faint); }
.me-actions { display: flex; flex-direction: column; align-items: flex-end; gap: 5px; }
.me-version { color: var(--faint); font-size: 9px; }
.me-scroll { flex: 1; min-height: 0; overflow-y: auto; overscroll-behavior: contain; -webkit-overflow-scrolling: touch; padding: 2px 12px calc(16px + env(safe-area-inset-bottom, 0px)); }
.me-card { margin-bottom: 12px; border: 1px solid var(--line); border-radius: 17px; background: color-mix(in srgb, var(--surface) 82%, transparent); overflow: hidden; }
.me-row { display: flex; align-items: center; gap: 11px; width: 100%; min-height: 58px; padding: 9px 14px; border: 0; background: transparent; color: var(--ink-2); text-align: left; text-decoration: none; }
.me-row + .me-row { border-top: 1px solid var(--line); }
.me-row:active { background: var(--surface-2); }
.me-row-icon { width: 34px; height: 34px; flex: 0 0 34px; display: grid; place-items: center; border-radius: 10px; background: var(--surface-2); color: var(--muted); border: 1px solid var(--line); }
.me-row-copy { flex: 1; min-width: 0; display: flex; flex-direction: column; gap: 2px; }
.me-row-copy b { font-size: 13.5px; font-weight: 600; color: var(--ink); }
.me-row-copy span { color: var(--faint); font-size: 10.5px; line-height: 1.4; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.me-row.danger .me-row-copy b, .me-row.danger .me-row-icon { color: var(--bad); }
.me-row.danger .me-row-icon { background: var(--bad-soft); border-color: color-mix(in srgb, var(--bad) 22%, var(--line)); }
.me-switch { width: 42px; height: 25px; flex: 0 0 42px; border-radius: 99px; background: var(--surface-3); border: 1px solid var(--line); padding: 2px; transition: background .18s var(--ease); }
.me-switch span { display: block; width: 19px; height: 19px; border-radius: 50%; background: var(--surface); box-shadow: 0 2px 6px rgba(0,0,0,.2); transition: transform .18s var(--ease); }
.me-switch.on { background: var(--brand); border-color: transparent; }
.me-switch.on span { transform: translateX(17px); background: #fff; }
.me-row :deep(.select) { max-width: 150px; min-height: 34px; padding-top: 4px; padding-bottom: 4px; font-size: 12px; }
.me-foot { display: flex; align-items: center; justify-content: space-between; gap: 10px; padding: 6px 6px 0; color: var(--faint); font-size: 9.5px; }
</style>
