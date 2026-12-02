<script setup>
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { artifactUrl } from '../../api/client'
import { currentSession, hideSession, purgeSession, renameSession, selectSession, state, toast } from '../../stores/app'
import { sessionTitle, t } from '../../i18n'
import { agentClass } from '../../utils/agent'
import AiOrb from '../../components/AiOrb.vue'
import ApprovalCard from '../../components/ApprovalCard.vue'
import Icon from '../../components/Icon.vue'
import PlanPanel from '../../components/PlanPanel.vue'
import BottomSheet from '../components/BottomSheet.vue'
import MobileComposer from '../components/MobileComposer.vue'
import MobileMessageList from '../components/MobileMessageList.vue'

const route = useRoute()
const router = useRouter()
const menuOpen = ref(false)
const planOpen = ref(false)
const swipe = ref({ active: false, startX: 0, startY: 0, dx: 0 })

const session = computed(() => currentSession.value)
const title = computed(() => (session.value ? sessionTitle(session.value) : t('session.workbenchTitle')))
const artifacts = computed(() => state.artifacts || [])
const planSteps = computed(() => state.plan?.steps || [])
const connection = computed(() => (['running', 'queued', 'waiting_input'].includes(session.value?.status) ? 'running' : session.value?.status || 'idle'))

function artifactName(item) {
  return item?.name || String(item?.path || '').split(/[\\/]/).pop() || 'artifact'
}

function isImage(item) {
  return /\.(png|jpe?g|webp|gif)$/i.test(artifactName(item))
}

watch(
  [() => route.params.id, () => state.booted],
  ([id, booted]) => {
    if (!booted) return
    if (typeof id === 'string' && id && id !== state.currentId) selectSession(id, false)
  },
  { immediate: true }
)

watch(
  () => state.currentId,
  (id) => {
    if (!id || route.name !== 'mobile-chat') return
    const routed = typeof route.params.id === 'string' ? route.params.id : ''
    if (routed === id) return
    router.replace(`/m/c/${encodeURIComponent(id)}`)
  }
)

function goBack() {
  if (window.history.length > 1) router.back()
  else router.push('/m')
}

function openTerminal() {
  menuOpen.value = false
  router.push('/m/terminal')
}

function openIde() {
  menuOpen.value = false
  router.push('/m/ide')
}

async function rename() {
  menuOpen.value = false
  if (!session.value) return
  const value = window.prompt(t('session.renamePrompt'), title.value)
  if (!value || !value.trim()) return
  await renameSession(value.trim())
}

async function archive() {
  menuOpen.value = false
  if (!session.value) return
  await hideSession(session.value.id)
  router.replace('/m')
}

async function remove() {
  menuOpen.value = false
  if (!session.value) return
  if (!window.confirm(t('session.deleteConfirm', { title: title.value }))) return
  await purgeSession(session.value.id)
  router.replace('/m')
}

async function copyLink() {
  menuOpen.value = false
  if (!session.value) return
  const href = `${window.location.origin}${window.location.pathname}#/m/c/${encodeURIComponent(session.value.id)}`
  try {
    await navigator.clipboard.writeText(href)
    toast(t('common.copied'), 'good', 1800)
  } catch {
    toast(href, 'info', 6000)
  }
}

function openPlan() {
  menuOpen.value = false
  planOpen.value = true
}

function onTouchStart(event) {
  if (event.touches.length !== 1) return
  const touch = event.touches[0]
  if (touch.clientX > 26) return
  swipe.value = { active: true, startX: touch.clientX, startY: touch.clientY, dx: 0 }
}

function onTouchMove(event) {
  if (!swipe.value.active || event.touches.length !== 1) return
  const touch = event.touches[0]
  const dx = touch.clientX - swipe.value.startX
  const dy = Math.abs(touch.clientY - swipe.value.startY)
  if (dy > Math.abs(dx) + 12) {
    swipe.value.active = false
    return
  }
  swipe.value.dx = Math.max(0, dx)
}

function onTouchEnd() {
  if (!swipe.value.active) return
  const trigger = swipe.value.dx > 72
  swipe.value = { active: false, startX: 0, startY: 0, dx: 0 }
  if (trigger) goBack()
}

onMounted(() => {
  window.addEventListener('touchstart', onTouchStart, { passive: true })
  window.addEventListener('touchmove', onTouchMove, { passive: true })
  window.addEventListener('touchend', onTouchEnd, { passive: true })
})
onBeforeUnmount(() => {
  window.removeEventListener('touchstart', onTouchStart)
  window.removeEventListener('touchmove', onTouchMove)
  window.removeEventListener('touchend', onTouchEnd)
})
</script>

<template>
  <section class="chat-view" :class="agentClass(session?.kind)" :style="swipe.active && swipe.dx ? { transform: `translateX(${Math.min(swipe.dx, 48)}px)` } : null">
    <header class="chat-head">
      <button type="button" class="chat-icon-btn" :aria-label="t('common.back')" @click="goBack">
        <Icon name="chevron-left" :size="22" />
      </button>
      <AiOrb :status="session?.status || 'idle'" :size="34" />
      <div class="chat-title-wrap" @click="rename">
        <b class="chat-title truncate">{{ title }}</b>
        <span class="chat-sub">
          <span class="status-dot" :class="connection" />
          <span>{{ session?.model || t('session.model') }}</span>
          <span v-if="session?.workspace" class="chat-ws mono truncate">{{ session.workspace.split(/[\\/]/).filter(Boolean).pop() }}</span>
        </span>
      </div>
      <button type="button" class="chat-icon-btn" :aria-label="t('terminal.title')" :title="t('terminal.title')" @click="openTerminal">
        <Icon name="terminal" :size="20" />
      </button>
      <button type="button" class="chat-icon-btn" :class="{ active: planOpen }" :aria-label="t('session.planTitle')" @click="planOpen = true">
        <Icon name="layers" :size="20" />
      </button>
      <button type="button" class="chat-icon-btn" :aria-label="t('common.more', {}, t('nav.menu'))" @click="menuOpen = true">
        <Icon name="more" :size="21" />
      </button>
    </header>

    <MobileMessageList />
    <ApprovalCard />
    <MobileComposer />

    <BottomSheet v-if="menuOpen" :title="title" @close="menuOpen = false">
      <div class="chat-action-list">
        <button type="button" @click="openPlan">
          <Icon name="layers" :size="18" /><span>{{ t('session.planTitle') }}</span>
          <span v-if="planSteps.length" class="chat-action-count">{{ planSteps.length }}</span>
        </button>
        <button type="button" @click="openTerminal">
          <Icon name="terminal" :size="18" /><span>{{ t('terminal.title') }}</span>
        </button>
        <button type="button" @click="openIde">
          <Icon name="code" :size="18" /><span>{{ t('ide.title') }}</span>
        </button>
        <button type="button" @click="rename">
          <Icon name="edit" :size="18" /><span>{{ t('session.renamePrompt') }}</span>
        </button>
        <button type="button" @click="copyLink">
          <Icon name="link" :size="18" /><span>{{ t('supervisor.copyLink') }}</span>
        </button>
        <button type="button" @click="archive">
          <Icon name="archive" :size="18" /><span>{{ t('session.hide') }}</span>
        </button>
        <button type="button" class="danger" @click="remove">
          <Icon name="trash" :size="18" /><span>{{ t('common.delete') }}</span>
        </button>
      </div>
    </BottomSheet>

    <BottomSheet v-if="planOpen" :title="t('session.planTitle')" :subtitle="planSteps.length ? t('session.completeCount', { done: planSteps.filter((s) => s.s === 'done').length, total: planSteps.length }) : ''" full @close="planOpen = false">
      <div class="chat-plan-sheet">
        <PlanPanel />
        <section v-if="artifacts.length" class="chat-artifacts">
          <div class="chat-artifacts-head">
            <Icon name="package" :size="14" />
            <b>{{ t('artifacts.title', {}, 'Artifacts') }}</b>
            <span>{{ artifacts.length }}</span>
          </div>
          <ul>
            <li v-for="item in artifacts.slice(0, 30)" :key="item.id">
              <a :href="artifactUrl(item.id)" target="_blank" rel="noopener">
                <img v-if="isImage(item)" :src="artifactUrl(item.id)" :alt="artifactName(item)" loading="lazy" />
                <span v-else class="artifact-icon"><Icon name="document" :size="15" /></span>
                <span class="artifact-name mono truncate">{{ artifactName(item) }}</span>
                <Icon name="external" :size="13" />
              </a>
            </li>
          </ul>
        </section>
      </div>
    </BottomSheet>
  </section>
</template>

<style scoped>
.chat-view { flex: 1; min-height: 0; display: flex; flex-direction: column; background:
  radial-gradient(760px 420px at 86% -12%, var(--chat-wash-1), transparent 64%),
  radial-gradient(620px 360px at -8% 108%, var(--chat-wash-2), transparent 62%),
  radial-gradient(420px 260px at 50% 44%, color-mix(in srgb, var(--brand) 4%, transparent), transparent 72%);
  transition: transform .16s var(--ease);
}
.chat-head {
  position: relative;
  flex: 0 0 auto;
  display: flex;
  align-items: center;
  gap: 2px;
  min-height: calc(56px + env(safe-area-inset-top, 0px));
  padding: env(safe-area-inset-top, 0px) 8px 0 2px;
  border-bottom: 1px solid color-mix(in srgb, var(--line) 78%, transparent);
  background: color-mix(in srgb, var(--surface) 82%, transparent);
  backdrop-filter: blur(20px) saturate(145%);
  z-index: 20;
}
.chat-head::after { content: ""; position: absolute; left: 0; right: 0; bottom: -1px; height: 1px; background: linear-gradient(90deg, transparent, color-mix(in srgb, var(--brand) 34%, transparent), transparent); pointer-events: none; }
.chat-head > :deep(.ai-orb) { margin: 0 1px; }
.chat-icon-btn { width: 40px; height: 40px; flex: 0 0 40px; display: grid; place-items: center; border: 0; border-radius: 12px; background: transparent; color: var(--ink-2); }
.chat-icon-btn:active { background: var(--surface-3); }
.chat-icon-btn.active { color: var(--brand); background: var(--brand-soft); }
.chat-title-wrap { flex: 1; min-width: 0; display: flex; flex-direction: column; gap: 1px; padding: 0 2px; }
.chat-title { font-size: 14.5px; letter-spacing: -.02em; line-height: 1.25; }
.chat-sub { display: flex; align-items: center; gap: 5px; min-width: 0; color: var(--faint); font-size: 9.5px; }
.chat-sub .status-dot { width: 5px; height: 5px; flex-basis: 5px; }
.chat-ws { max-width: 42%; }
.chat-action-list { display: flex; flex-direction: column; gap: 2px; }
.chat-action-list button { display: flex; align-items: center; gap: 12px; width: 100%; min-height: 48px; padding: 0 12px; border: 0; border-radius: 12px; background: transparent; color: var(--ink-2); font-size: 14px; text-align: left; }
.chat-action-list button:active { background: var(--surface-2); }
.chat-action-list button svg { color: var(--muted); }
.chat-action-list button.danger { color: var(--bad); }
.chat-action-list button.danger svg { color: var(--bad); }
.chat-action-count { margin-left: auto; padding: 0 6px; height: 18px; display: inline-flex; align-items: center; border-radius: 5px; background: var(--surface-3); color: var(--faint); font-size: 10px; }
.chat-plan-sheet { display: flex; flex-direction: column; gap: 18px; }
.chat-artifacts { padding-top: 14px; border-top: 1px solid var(--line); }
.chat-artifacts-head { display: flex; align-items: center; gap: 7px; margin-bottom: 9px; color: var(--muted); font-size: 11px; }
.chat-artifacts-head b { color: var(--ink-2); font-size: 12px; }
.chat-artifacts-head span { margin-left: auto; color: var(--faint); font-size: 10px; }
.chat-artifacts ul { list-style: none; margin: 0; padding: 0; display: flex; flex-direction: column; gap: 6px; }
.chat-artifacts a { display: flex; align-items: center; gap: 9px; padding: 7px; border: 1px solid var(--line); border-radius: 10px; background: var(--surface); color: var(--ink-2); text-decoration: none; }
.chat-artifacts a:active { background: var(--surface-2); }
.chat-artifacts img { width: 42px; height: 30px; object-fit: cover; border-radius: 5px; border: 1px solid var(--line); }
.artifact-icon { width: 30px; height: 30px; flex: 0 0 30px; display: grid; place-items: center; border-radius: 7px; background: var(--surface-2); color: var(--muted); }
.artifact-name { flex: 1; min-width: 0; font-size: 10.5px; }
.chat-artifacts a > svg { color: var(--faint); }
</style>
