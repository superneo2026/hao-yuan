<script setup>
import { computed, onMounted, ref } from 'vue'
import { pwa, showPwaInstall, markInstallGuided, triggerPwaInstall } from '../pwa'
import { t } from '../i18n'
import { toast } from '../stores/app'
import Icon from './Icon.vue'
import Modal from './Modal.vue'

const guideOpen = ref(false)
const busy = ref(false)
const graceElapsed = ref(false)

const hintText = computed(() => (pwa.ios ? t('pwa.iosHint') : t('pwa.androidHint')))
// On Chromium the native prompt fires shortly after load; wait for it before
// revealing the icon so a tap always triggers the real install flow.
const visible = computed(
  () => showPwaInstall.value && (pwa.canPrompt || pwa.installed || pwa.ios || graceElapsed.value)
)

onMounted(() => {
  window.setTimeout(() => {
    graceElapsed.value = true
  }, 2500)
})

function openGuide() {
  // Remember that this browser already saw the manual install steps. iOS has no
  // API to detect an installed PWA, so repeating the guide is what led to
  // duplicate home-screen icons.
  markInstallGuided()
  guideOpen.value = true
}

async function onInstallClick() {
  if (busy.value) return
  // No beforeinstallprompt means the browser has no native install UI to show.
  if (!pwa.canPrompt) {
    openGuide()
    return
  }
  busy.value = true
  try {
    const outcome = await triggerPwaInstall()
    if (outcome === 'unavailable') openGuide()
    else if (outcome === 'dismissed') toast(hintText.value, 'info', 5200)
  } finally {
    busy.value = false
  }
}
</script>

<template>
  <button
    v-if="visible"
    type="button"
    class="icon-btn pwa-install-btn"
    :class="{ 'is-busy': busy }"
    :disabled="busy"
    :title="pwa.canPrompt ? t('pwa.install') : t('pwa.confirmTitle')"
    :aria-label="pwa.canPrompt ? t('pwa.install') : t('pwa.confirmTitle')"
    @click="onInstallClick"
  >
    <Icon name="install-app" :size="17" />
    <span v-if="pwa.canPrompt" class="pwa-install-dot" />
  </button>

  <Modal v-if="guideOpen" :title="t('pwa.confirmTitle')" width="min(430px, calc(100vw - 32px))" @close="guideOpen = false">
    <div class="pwa-dialog">
      <div class="pwa-app-badge">
        <img src="/icons/icon-192.png" alt="豪源" width="56" height="56" />
      </div>
      <div class="pwa-dialog-copy">
        <p class="pwa-lead">{{ t('pwa.confirmDesc') }}</p>
        <ul class="pwa-benefits">
          <li><Icon name="zap" :size="14" />{{ t('pwa.benefitFast') }}</li>
          <li><Icon name="maximize" :size="14" />{{ t('pwa.benefitFullscreen') }}</li>
          <li><Icon name="sparkles" :size="14" />{{ t('pwa.benefitHome') }}</li>
        </ul>
        <p class="pwa-hint">
          <Icon name="compass" :size="14" />{{ hintText }}
        </p>
      </div>
    </div>
    <template #footer>
      <button class="btn" @click="guideOpen = false">{{ t('pwa.gotIt') }}</button>
    </template>
  </Modal>
</template>

<style scoped>
.pwa-install-btn {
  position: relative;
  color: var(--brand);
  background: var(--brand-soft);
  border-color: var(--brand-line);
}
.pwa-install-btn:hover {
  color: #fff;
  background: linear-gradient(140deg, var(--brand), var(--brand-2));
  border-color: transparent;
  box-shadow: 0 8px 20px color-mix(in srgb, var(--brand) 34%, transparent);
  transform: translateY(-1px);
}
.pwa-install-btn:active { transform: translateY(0); }
.pwa-install-btn:disabled { opacity: .7; cursor: default; transform: none; }
.pwa-install-dot {
  position: absolute;
  top: 5px;
  right: 5px;
  width: 6px;
  height: 6px;
  border-radius: 50%;
  background: var(--good);
  box-shadow: 0 0 0 2px var(--surface);
  animation: pwa-pulse 2.4s var(--ease) infinite;
}
@keyframes pwa-pulse {
  0%, 100% { opacity: 1; transform: scale(1); }
  50% { opacity: .45; transform: scale(.8); }
}
.pwa-dialog { display: flex; gap: 16px; align-items: flex-start; }
.pwa-app-badge {
  flex: 0 0 auto;
  width: 64px;
  height: 64px;
  display: grid;
  place-items: center;
  border-radius: 18px;
  background: var(--brand-gradient-soft);
  border: 1px solid var(--brand-line);
  box-shadow: 0 12px 28px color-mix(in srgb, var(--brand) 20%, transparent);
}
.pwa-app-badge img { display: block; border-radius: 14px; }
.pwa-dialog-copy { min-width: 0; }
.pwa-lead { margin: 0; font-size: 13px; line-height: 1.65; color: var(--ink-2); }
.pwa-benefits {
  list-style: none;
  margin: 14px 0 0;
  padding: 0;
  display: grid;
  gap: 8px;
}
.pwa-benefits li {
  display: flex;
  align-items: center;
  gap: 8px;
  font-size: 12.5px;
  color: var(--muted);
}
.pwa-benefits li svg { color: var(--brand); flex: 0 0 auto; }
.pwa-hint {
  margin: 14px 0 0;
  display: flex;
  align-items: flex-start;
  gap: 8px;
  padding: 10px 12px;
  border-radius: 10px;
  border: 1px solid var(--brand-line);
  background: var(--brand-soft);
  font-size: 12.5px;
  line-height: 1.55;
  color: var(--ink-2);
}
.pwa-hint svg { color: var(--brand); flex: 0 0 auto; margin-top: 2px; }
</style>
