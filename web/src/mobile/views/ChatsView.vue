<script setup>
import { computed, onBeforeUnmount, onMounted, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { hideSession, loadSessions, purgeSession, renameSession, selectSession, state, toast } from '../../stores/app'
import { formatRelativeTime, kindLabel, sessionTitle, t } from '../../i18n'
import Icon from '../../components/Icon.vue'
import PwaInstallButton from '../../components/PwaInstallButton.vue'
import BottomSheet from '../components/BottomSheet.vue'

const route = useRoute()
const router = useRouter()
const query = ref('')
const menuOpen = ref(false)
const menuSession = ref(null)
let refreshTimer = null

const visibleSessions = computed(() => (state.sessions || []).filter((item) => !item.hidden))

const filtered = computed(() => {
  const text = query.value.trim().toLowerCase()
  if (!text) return visibleSessions.value
  return visibleSessions.value.filter((item) => {
    const haystack = [
      sessionTitle(item),
      item.first_question || '',
      item.title || '',
      item.workspace || '',
      item.kind || ''
    ].join(' ').toLowerCase()
    return haystack.includes(text)
  })
})

const groups = computed(() => {
  const active = []
  const today = []
  const earlier = []
  const now = new Date()
  const startOfToday = new Date(now.getFullYear(), now.getMonth(), now.getDate()).getTime()
  for (const session of filtered.value) {
    if (['running', 'queued', 'waiting_input'].includes(session.status)) {
      active.push(session)
      continue
    }
    const ts = Date.parse(String(session.updated_at || '').replace(' ', 'T')) || 0
    if (ts >= startOfToday) today.push(session)
    else earlier.push(session)
  }
  return [
    { key: 'active', labelKey: 'nav.active', items: active },
    { key: 'today', labelKey: 'nav.today', items: today },
    { key: 'earlier', labelKey: 'nav.earlier', items: earlier }
  ].filter((group) => group.items.length)
})

const activeCount = computed(() => visibleSessions.value.filter((item) => ['running', 'queued', 'waiting_input'].includes(item.status)).length)
const connectionClass = computed(() => (state.connection === 'connected' ? 'done' : state.connection === 'connecting' ? 'running' : 'error'))

function dotClass(status) {
  if (status === 'waiting_input') return 'waiting'
  return status || 'idle'
}

function open(session) {
  if (session.hidden) return
  selectSession(session.id, false)
  router.push(`/m/c/${encodeURIComponent(session.id)}`)
}

function openMenu(session) {
  menuSession.value = session
  menuOpen.value = true
}

async function renameCurrent() {
  const session = menuSession.value
  if (!session) return
  const title = window.prompt(t('session.renamePrompt'), sessionTitle(session))
  menuOpen.value = false
  if (!title || !title.trim()) return
  if (state.currentId !== session.id) selectSession(session.id, false)
  await renameSession(title.trim())
}

async function hideCurrent() {
  const session = menuSession.value
  if (!session) return
  menuOpen.value = false
  await hideSession(session.id)
}

async function deleteCurrent() {
  const session = menuSession.value
  if (!session) return
  menuOpen.value = false
  if (!window.confirm(t('session.deleteConfirm', { title: sessionTitle(session) }))) return
  await purgeSession(session.id)
}

async function copyLink() {
  const session = menuSession.value
  if (!session) return
  menuOpen.value = false
  const href = `${window.location.origin}${window.location.pathname}#/m/c/${encodeURIComponent(session.id)}`
  try {
    await navigator.clipboard.writeText(href)
    toast(t('common.copied'), 'good', 1800)
  } catch {
    toast(href, 'info', 6000)
  }
}

function refresh() {
  loadSessions().catch(() => {})
}

function onVisible() {
  if (document.hidden) return
  clearTimeout(refreshTimer)
  refreshTimer = setTimeout(refresh, 400)
}

onMounted(() => {
  refresh()
  document.addEventListener('visibilitychange', onVisible)
  if (route.query.new === '1') {
    state.newTaskOpen = true
    router.replace({ path: '/m', query: {} })
  }
})
onBeforeUnmount(() => {
  clearTimeout(refreshTimer)
  document.removeEventListener('visibilitychange', onVisible)
})
</script>

<template>
  <section class="chats">
    <header class="chats-head">
      <div class="chats-brand">
        <div class="brand-mark">H</div>
        <div class="brand-copy">
          <b>{{ t('app.title') }}</b>
          <span><span class="status-dot" :class="connectionClass" /> {{ activeCount ? `${activeCount} ${t('nav.active')}` : t('app.tagline') }}</span>
        </div>
      </div>
      <div class="head-actions">
        <PwaInstallButton />
        <button class="head-icon" type="button" :title="t('nav.settings')" @click="router.push('/m/me')">
          <Icon name="user" :size="19" />
        </button>
      </div>
    </header>

    <div class="search-row">
      <div class="search-box">
        <Icon name="search" :size="16" />
        <input v-model="query" type="search" :placeholder="t('topbar.command')" enterkeyhint="search" />
        <button v-if="query" type="button" class="clear-search" @click="query = ''">
          <Icon name="close" :size="13" />
        </button>
      </div>
    </div>

    <div class="chats-scroll">
      <button type="button" class="quick-new" @click="state.newTaskOpen = true">
        <span class="quick-new-icon"><Icon name="plus" :size="17" /></span>
        <span class="quick-new-copy">
          <b>{{ t('session.newTitle') }}</b>
          <span>{{ t('session.newSubtitle') }}</span>
        </span>
        <Icon name="chevron-right" :size="15" class="quick-new-arrow" />
      </button>

      <div v-if="!filtered.length" class="chats-empty">
        <span class="empty-mark"><Icon name="message" :size="24" /></span>
        <b>{{ query ? t('session.noSessions') : t('session.noSessions') }}</b>
        <p>{{ t('session.commandTeamDesc') }}</p>
        <button class="btn primary" type="button" @click="state.newTaskOpen = true">
          <Icon name="plus" :size="15" /> {{ t('nav.newTask') }}
        </button>
      </div>

      <div v-for="group in groups" :key="group.key" class="session-group">
        <div class="group-label">{{ t(group.labelKey) }}</div>
        <div v-for="session in group.items" :key="session.id" class="session-row" @click="open(session)">
          <span class="session-state">
            <span v-if="['running', 'queued'].includes(session.status)" class="spinner" />
            <span v-else class="status-dot" :class="dotClass(session.status)" />
          </span>
          <div class="session-copy">
            <b class="truncate">{{ sessionTitle(session) }}</b>
            <span class="session-meta">
              <span>{{ kindLabel(session.kind) }}</span>
              <span class="meta-dot">·</span>
              <span>{{ formatRelativeTime(session.updated_at) }}</span>
              <template v-if="session.workspace">
                <span class="meta-dot">·</span>
                <span class="mono truncate">{{ session.workspace.split(/[\\/]/).pop() }}</span>
              </template>
            </span>
          </div>
          <button class="row-more" type="button" :aria-label="t('common.more', {}, t('nav.menu'))" @click.stop="openMenu(session)">
            <Icon name="more" :size="18" />
          </button>
        </div>
      </div>
      <div class="chats-bottom-space" />
    </div>

    <BottomSheet v-if="menuOpen" :title="menuSession ? sessionTitle(menuSession) : ''" @close="menuOpen = false">
      <div class="action-list">
        <button type="button" @click="menuOpen = false; menuSession && open(menuSession)">
          <Icon name="message" :size="17" /><span>{{ t('session.currentSession') }}</span>
        </button>
        <button type="button" @click="renameCurrent">
          <Icon name="edit" :size="17" /><span>{{ t('session.renamePrompt') }}</span>
        </button>
        <button type="button" @click="copyLink">
          <Icon name="link" :size="17" /><span>{{ t('supervisor.copyLink') }}</span>
        </button>
        <button type="button" @click="hideCurrent">
          <Icon name="archive" :size="17" /><span>{{ t('session.hide') }}</span>
        </button>
        <button type="button" class="danger" @click="deleteCurrent">
          <Icon name="trash" :size="17" /><span>{{ t('common.delete') }}</span>
        </button>
      </div>
    </BottomSheet>
  </section>
</template>

<style scoped>
.chats { flex: 1; min-height: 0; display: flex; flex-direction: column; background:
  radial-gradient(640px 340px at 85% -10%, var(--chat-wash-1), transparent 64%),
  radial-gradient(520px 300px at -10% 104%, var(--chat-wash-2), transparent 62%);
}
.chats-head {
  flex: 0 0 auto;
  display: flex;
  align-items: center;
  gap: 10px;
  padding: calc(12px + env(safe-area-inset-top, 0px)) 16px 10px;
}
.chats-brand { display: flex; align-items: center; gap: 11px; min-width: 0; flex: 1; }
.brand-mark { width: 40px; height: 40px; flex: 0 0 40px; border-radius: 13px; display: grid; place-items: center; color: #fff; font-size: 18px; font-weight: 820; letter-spacing: -.04em; background: var(--brand-gradient-vivid); box-shadow: 0 10px 24px color-mix(in srgb, var(--brand) 32%, transparent), inset 0 1px 0 rgba(255,255,255,.26); }
.brand-copy { display: flex; flex-direction: column; gap: 1px; min-width: 0; }
.brand-copy b { font-size: 18px; letter-spacing: -.03em; line-height: 1.15; }
.brand-copy span { display: flex; align-items: center; gap: 6px; min-width: 0; font-size: 10.5px; color: var(--muted); white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
.head-actions { display: flex; align-items: center; gap: 5px; }
.head-icon { width: 38px; height: 38px; display: grid; place-items: center; border: 1px solid var(--line); border-radius: 12px; background: color-mix(in srgb, var(--surface) 70%, transparent); color: var(--ink-2); }
.head-icon:active { background: var(--surface-3); }
.search-row { flex: 0 0 auto; padding: 0 16px 10px; }
.search-box { height: 42px; display: flex; align-items: center; gap: 8px; padding: 0 12px; border: 1px solid var(--line); border-radius: 14px; background: color-mix(in srgb, var(--surface) 78%, transparent); color: var(--faint); }
.search-box:focus-within { border-color: var(--brand-line); box-shadow: 0 0 0 3px var(--brand-soft); }
.search-box input { flex: 1; min-width: 0; border: 0; outline: 0; background: transparent; color: var(--ink); font-size: 16px; }
.search-box input::placeholder { color: var(--faint); font-size: 13px; }
.clear-search { width: 24px; height: 24px; border: 0; border-radius: 7px; display: grid; place-items: center; background: var(--surface-3); color: var(--muted); }
.chats-scroll { flex: 1; min-height: 0; overflow-y: auto; overscroll-behavior: contain; padding: 0 12px; -webkit-overflow-scrolling: touch; }
.quick-new {
  width: 100%;
  display: flex;
  align-items: center;
  gap: 11px;
  margin-bottom: 14px;
  padding: 13px 13px;
  border: 1px solid var(--brand-line);
  border-radius: 17px;
  background:
    linear-gradient(135deg, color-mix(in srgb, var(--brand) 13%, transparent), color-mix(in srgb, var(--brand-2) 7%, transparent)),
    var(--surface);
  color: var(--ink);
  text-align: left;
  box-shadow: 0 10px 28px color-mix(in srgb, var(--brand) 10%, transparent);
}
.quick-new:active { transform: scale(.99); }
.quick-new-icon { width: 36px; height: 36px; flex: 0 0 36px; display: grid; place-items: center; border-radius: 12px; background: var(--brand-gradient-vivid); color: #fff; box-shadow: 0 8px 18px color-mix(in srgb, var(--brand) 30%, transparent); }
.quick-new-copy { display: flex; flex-direction: column; gap: 2px; min-width: 0; flex: 1; }
.quick-new-copy b { font-size: 14px; letter-spacing: -.01em; }
.quick-new-copy span { font-size: 11px; color: var(--muted); overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.quick-new-arrow { color: var(--faint); }
.session-group { margin-bottom: 12px; }
.group-label { padding: 2px 6px 7px; font-size: 10.5px; font-weight: 680; letter-spacing: .12em; color: var(--faint); text-transform: uppercase; }
.session-row {
  display: flex;
  align-items: center;
  gap: 10px;
  min-height: 60px;
  padding: 9px 8px 9px 10px;
  border-radius: 14px;
  border: 1px solid transparent;
  background: transparent;
  transition: background .14s var(--ease), border-color .14s var(--ease);
}
.session-row:active { background: var(--surface-2); }
.session-row + .session-row { margin-top: 1px; }
.session-state { width: 18px; flex: 0 0 18px; display: grid; place-items: center; }
.session-state .spinner { width: 13px; height: 13px; }
.session-copy { flex: 1; min-width: 0; display: flex; flex-direction: column; gap: 3px; }
.session-copy b { font-size: 14px; font-weight: 620; letter-spacing: -.01em; color: var(--ink); }
.session-meta { display: flex; align-items: center; gap: 5px; min-width: 0; font-size: 10.5px; color: var(--faint); }
.session-meta .mono { max-width: 33%; }
.meta-dot { opacity: .55; }
.row-more { width: 32px; height: 32px; flex: 0 0 32px; display: grid; place-items: center; border: 0; border-radius: 9px; background: transparent; color: var(--faint); }
.row-more:active { background: var(--surface-3); color: var(--ink); }
.chats-bottom-space { height: 12px; }
.chats-empty { display: flex; flex-direction: column; align-items: center; text-align: center; padding: 52px 22px; }
.empty-mark { width: 58px; height: 58px; display: grid; place-items: center; border-radius: 18px; background: var(--surface-2); border: 1px solid var(--line); color: var(--faint); margin-bottom: 13px; }
.chats-empty b { font-size: 16px; letter-spacing: -.02em; }
.chats-empty p { margin: 6px 0 18px; max-width: 280px; color: var(--muted); font-size: 12.5px; line-height: 1.6; }
.chats-empty .btn { height: 42px; border-radius: 12px; padding: 0 18px; }
.action-list { display: flex; flex-direction: column; gap: 2px; }
.action-list button { display: flex; align-items: center; gap: 12px; width: 100%; min-height: 48px; padding: 0 12px; border: 0; border-radius: 12px; background: transparent; color: var(--ink-2); font-size: 14px; text-align: left; }
.action-list button:active { background: var(--surface-2); }
.action-list button svg { color: var(--muted); }
.action-list button.danger { color: var(--bad); }
.action-list button.danger svg { color: var(--bad); }
</style>
