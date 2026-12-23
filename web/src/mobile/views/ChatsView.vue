<script setup>
import { computed, onBeforeUnmount, onMounted, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { hideSession, loadSessions, purgeSession, renameSession, selectSession, state, toast } from '../../stores/app'
import { formatRelativeTime, kindLabel, sessionTitle, t } from '../../i18n'
import { agentClass, agentIcon } from '../../utils/agent'
import AiOrb from '../../components/AiOrb.vue'
import BrandLogo from '../../components/BrandLogo.vue'
import Icon from '../../components/Icon.vue'
import PwaInstallButton from '../../components/PwaInstallButton.vue'
import BottomSheet from '../components/BottomSheet.vue'

const route = useRoute()
const router = useRouter()
const query = ref('')
const searchOpen = ref(false)
const menuOpen = ref(false)
const menuSession = ref(null)
let refreshTimer = null

const quickKinds = [
  { id: 'dev', labelKey: 'newTask.coding', icon: 'terminal' },
  { id: 'plan', labelKey: 'newTask.plan', icon: 'document' },
  { id: 'general', labelKey: 'newTask.chat', icon: 'message' },
  { id: 'auto', labelKey: 'newTask.auto', icon: 'sparkles' }
]

const visibleSessions = computed(() => (state.sessions || []).filter((item) => !item.hidden))

const activeSessions = computed(() =>
  visibleSessions.value.filter((item) => ['running', 'queued', 'waiting_input'].includes(item.status))
)
const activeCount = computed(() => activeSessions.value.length)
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
  const today = []
  const earlier = []
  const now = new Date()
  const startOfToday = new Date(now.getFullYear(), now.getMonth(), now.getDate()).getTime()
  for (const session of filtered.value) {
    const ts = Date.parse(String(session.updated_at || '').replace(' ', 'T')) || 0
    if (ts >= startOfToday) today.push(session)
    else earlier.push(session)
  }
  return [
    { key: 'today', labelKey: 'nav.today', items: today },
    { key: 'earlier', labelKey: 'nav.earlier', items: earlier }
  ].filter((group) => group.items.length)
})

const connectionClass = computed(() => (state.connection === 'connected' ? 'done' : state.connection === 'connecting' ? 'running' : 'error'))

function dotClass(status) {
  if (status === 'waiting_input') return 'waiting'
  return status || 'idle'
}

function statusKey(status) {
  if (status === 'waiting_input') return 'status.approval'
  return `status.${status || 'idle'}`
}

function open(session) {
  if (session.hidden) return
  selectSession(session.id, false)
  router.push(`/m/c/${encodeURIComponent(session.id)}`)
}

function startTask(kind = '') {
  state.newTaskKind = kind
  state.newTaskOpen = true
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
    state.newTaskKind = ''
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
        <BrandLogo :size="46" />
        <div class="brand-copy">
          <b>{{ t('app.title') }}</b>
          <span>
            <span class="status-dot" :class="connectionClass" />
            {{ t('conn.live') }}
            <template v-if="activeCount">
              <span class="brand-sep">·</span>
              {{ activeCount }} {{ t('nav.active') }}
            </template>
          </span>
        </div>
      </div>
      <div class="head-actions">
        <button class="head-icon" type="button" :class="{ active: searchOpen }" :title="t('topbar.command')" @click="searchOpen = !searchOpen">
          <Icon name="search" :size="19" />
        </button>
        <PwaInstallButton />
        <button class="head-icon" type="button" :title="t('nav.settings')" @click="router.push('/m/me')">
          <Icon name="user" :size="19" />
        </button>
      </div>
    </header>

    <transition name="search">
      <div v-if="searchOpen" class="search-row">
        <div class="search-box">
          <Icon name="search" :size="16" />
          <input v-model="query" type="search" :placeholder="t('topbar.command')" enterkeyhint="search" autofocus />
          <button v-if="query" type="button" class="clear-search" @click="query = ''">
            <Icon name="close" :size="13" />
          </button>
        </div>
      </div>
    </transition>

    <div class="chats-scroll">
      <section class="hero-card">
        <div class="hero-orb"><BrandLogo :size="118" /></div>
        <span class="hero-kicker">
          <span class="hero-live-dot" />
          {{ t('conn.live') }} · {{ t('app.tagline') }}
        </span>
        <h1>{{ t('chat.whatBuild') }}</h1>
        <p>{{ t('session.commandTeamDesc') }}</p>
        <button type="button" class="hero-cta" @click="startTask()">
          <span class="hero-cta-icon"><Icon name="plus" :size="15" :stroke="2.2" /></span>
          <span>{{ t('nav.newTask') }}</span>
          <Icon name="arrow-right" :size="15" class="hero-cta-arrow" />
        </button>
        <div class="hero-chips">
          <button v-for="kind in quickKinds" :key="kind.id" type="button" class="hero-chip" :class="agentClass(kind.id)" @click="startTask(kind.id)">
            <Icon :name="kind.icon" :size="12" />
            {{ t(kind.labelKey) }}
          </button>
        </div>
      </section>

      <section v-if="activeSessions.length" class="missions">
        <div class="section-head">
          <span>{{ t('nav.active') }}</span>
          <span class="section-count">{{ activeSessions.length }}</span>
        </div>
        <div class="mission-scroller">
          <button v-for="session in activeSessions" :key="session.id" type="button" class="mission-card" :class="agentClass(session.kind)" @click="open(session)">
            <div class="mission-top">
              <AiOrb :status="session.status" :size="30" :rings="false" :class="agentClass(session.kind)" />
              <span class="mission-status">{{ t(statusKey(session.status)) }}</span>
              <span class="spacer" />
              <span class="status-dot" :class="dotClass(session.status)" />
            </div>
            <b class="truncate">{{ sessionTitle(session) }}</b>
            <span class="mission-meta">
              <Icon :name="agentIcon(session.kind)" :size="11" />
              {{ kindLabel(session.kind) }} · {{ formatRelativeTime(session.updated_at) }}
            </span>
            <span class="mission-flow" />
          </button>
        </div>
      </section>

      <section class="recent">
        <div class="section-head">
          <span>{{ t('nav.sessions') }}</span>
          <span v-if="filtered.length" class="section-count">{{ filtered.length }}</span>
        </div>

        <div v-if="!filtered.length" class="chats-empty">
          <span class="empty-mark"><Icon name="message" :size="22" /></span>
          <b>{{ t('session.noSessions') }}</b>
          <p>{{ t('session.noSessionDesc') }}</p>
        </div>

        <div v-for="group in groups" :key="group.key" class="session-group">
          <div class="group-label">{{ t(group.labelKey) }}</div>
          <div
            v-for="session in group.items"
            :key="session.id"
            class="session-row"
            role="button"
            tabindex="0"
            @click="open(session)"
            @keydown.enter.prevent="open(session)"
          >
            <span class="session-icon" :class="[agentClass(session.kind), { active: ['running', 'queued', 'waiting_input'].includes(session.status) }]">
              <Icon :name="agentIcon(session.kind)" :size="17" />
              <span v-if="['running', 'queued'].includes(session.status)" class="session-ping" />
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
            <span class="session-tail">
              <span v-if="session.status === 'waiting_input'" class="session-badge warn">{{ t('status.approval') }}</span>
              <span v-else-if="session.status === 'running'" class="session-badge brand">{{ t('status.running') }}</span>
              <span v-else-if="session.status === 'error'" class="session-badge bad">{{ t('status.error') }}</span>
              <button class="row-more" type="button" :aria-label="t('common.more', {}, t('nav.menu'))" @click.stop="openMenu(session)">
                <Icon name="more" :size="18" />
              </button>
            </span>
          </div>
        </div>
      </section>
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
.chats {
  flex: 1;
  min-height: 0;
  display: flex;
  flex-direction: column;
  background:
    radial-gradient(760px 380px at 88% -10%, var(--chat-wash-1), transparent 64%),
    radial-gradient(540px 320px at -12% 102%, var(--chat-wash-2), transparent 62%);
}
.chats-head {
  flex: 0 0 auto;
  display: flex;
  align-items: center;
  gap: 10px;
  padding: calc(11px + env(safe-area-inset-top, 0px)) 14px 8px;
}
.chats-brand { display: flex; align-items: center; gap: 10px; min-width: 0; flex: 1; }
.chats-brand .brand-logo { filter: drop-shadow(0 6px 14px color-mix(in srgb, var(--brand) 30%, transparent)); }
.brand-copy { display: flex; flex-direction: column; gap: 1px; min-width: 0; }
.brand-copy b { font-size: 19px; letter-spacing: -.04em; line-height: 1.12; }
.brand-copy span { display: flex; align-items: center; gap: 5px; min-width: 0; font-size: 10px; color: var(--muted); white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
.brand-sep { color: var(--faint); }
.head-actions { display: flex; align-items: center; gap: 5px; }
.head-icon { width: 38px; height: 38px; display: grid; place-items: center; border: 1px solid var(--line); border-radius: 12px; background: color-mix(in srgb, var(--surface) 68%, transparent); color: var(--muted); transition: color .15s var(--ease), background .15s var(--ease), border-color .15s var(--ease); }
.head-icon:active, .head-icon.active { background: var(--brand-soft); border-color: var(--brand-line); color: var(--brand); }
.search-row { flex: 0 0 auto; padding: 2px 14px 8px; }
.search-box { height: 42px; display: flex; align-items: center; gap: 8px; padding: 0 12px; border: 1px solid var(--brand-line); border-radius: 14px; background: var(--surface); color: var(--faint); box-shadow: 0 8px 24px color-mix(in srgb, var(--brand) 8%, transparent); }
.search-box input { flex: 1; min-width: 0; border: 0; outline: 0; background: transparent; color: var(--ink); font-size: 16px; }
.search-box input::placeholder { color: var(--faint); font-size: 13px; }
.clear-search { width: 24px; height: 24px; border: 0; border-radius: 7px; display: grid; place-items: center; background: var(--surface-3); color: var(--muted); }
.search-enter-active, .search-leave-active { transition: opacity .16s var(--ease), transform .16s var(--ease); }
.search-enter-from, .search-leave-to { opacity: 0; transform: translateY(-4px); }
.chats-scroll { flex: 1; min-height: 0; overflow-y: auto; overscroll-behavior: contain; padding: 0 12px; -webkit-overflow-scrolling: touch; }

.hero-card {
  position: relative;
  overflow: hidden;
  margin-bottom: 16px;
  padding: 18px 16px 15px;
  border: 1px solid var(--agent-line, var(--brand-line));
  border-radius: 26px;
  background:
    radial-gradient(320px 190px at 92% 2%, color-mix(in srgb, var(--agent, var(--brand)) 24%, transparent), transparent 68%),
    radial-gradient(280px 200px at 0% 110%, var(--accent-soft), transparent 70%),
    linear-gradient(150deg, color-mix(in srgb, var(--surface) 92%, var(--brand) 8%), var(--surface));
  box-shadow: 0 22px 54px color-mix(in srgb, var(--agent, var(--brand)) 14%, transparent), var(--shadow-card);
}
.hero-card::after {
  content: "";
  position: absolute;
  inset: 0 0 auto 0;
  height: 1px;
  background: linear-gradient(90deg, transparent, color-mix(in srgb, var(--agent, var(--brand)) 60%, transparent), color-mix(in srgb, var(--agent-2, var(--brand-2)) 40%, transparent), transparent);
  opacity: .8;
}
.hero-orb { position: absolute; top: -20px; right: -24px; opacity: .88; pointer-events: none; filter: saturate(1.08); }
.hero-kicker { position: relative; display: inline-flex; align-items: center; gap: 5px; padding: 3px 8px; border: 1px solid var(--agent-line, var(--brand-line)); border-radius: 999px; background: var(--agent-soft, var(--brand-soft)); color: var(--agent, var(--brand)); font-size: 9px; font-weight: 680; letter-spacing: .08em; text-transform: uppercase; }
.hero-live-dot { width: 5px; height: 5px; border-radius: 50%; background: var(--agent, var(--brand)); box-shadow: 0 0 0 3px color-mix(in srgb, var(--agent, var(--brand)) 16%, transparent); animation: pulse 1.8s infinite; }
.hero-card h1 { position: relative; margin: 12px 0 6px; max-width: 250px; font-size: 27px; line-height: 1.12; letter-spacing: -.045em; color: var(--ink); }
.hero-card p { position: relative; margin: 0; max-width: 254px; color: var(--muted); font-size: 11.5px; line-height: 1.6; }
.hero-cta {
  position: relative;
  display: inline-flex;
  align-items: center;
  gap: 8px;
  height: 42px;
  margin-top: 15px;
  padding: 0 13px 0 8px;
  border: 0;
  border-radius: 14px;
  background: linear-gradient(135deg, var(--agent, var(--brand)), var(--agent-2, var(--brand-2)));
  color: #fff;
  font-size: 13px;
  font-weight: 640;
  box-shadow: 0 12px 26px color-mix(in srgb, var(--agent, var(--brand)) 32%, transparent), inset 0 1px 0 rgba(255,255,255,.25);
  transition: transform .16s var(--ease), filter .16s var(--ease);
}
.hero-cta:active { transform: scale(.98); }
.hero-cta-icon { width: 28px; height: 28px; display: grid; place-items: center; border-radius: 9px; background: rgba(255,255,255,.18); }
.hero-cta-arrow { margin-left: 2px; opacity: .9; }
.hero-chips { position: relative; display: flex; flex-wrap: wrap; gap: 6px; margin-top: 13px; }
.hero-chip { display: inline-flex; align-items: center; gap: 4px; height: 27px; padding: 0 9px; border: 1px solid var(--line); border-radius: 999px; background: color-mix(in srgb, var(--surface) 72%, transparent); color: var(--muted); font-size: 10.5px; font-weight: 560; }
.hero-chip:active { border-color: var(--agent-line, var(--brand-line)); background: var(--agent-soft, var(--brand-soft)); color: var(--agent, var(--brand)); }
.hero-chip svg { color: var(--agent, var(--brand)); }

.section-head { display: flex; align-items: center; gap: 7px; padding: 0 5px 8px; color: var(--faint); font-size: 10px; font-weight: 700; letter-spacing: .13em; text-transform: uppercase; }
.section-count { display: inline-grid; place-items: center; min-width: 18px; height: 16px; padding: 0 5px; border-radius: 5px; background: var(--surface-3); color: var(--muted); font-size: 9px; letter-spacing: 0; }
.missions { margin-bottom: 16px; }
.mission-scroller { display: flex; gap: 9px; overflow-x: auto; padding: 1px 2px 5px; scroll-snap-type: x mandatory; scrollbar-width: none; }
.mission-scroller::-webkit-scrollbar { display: none; }
.mission-card {
  position: relative;
  flex: 0 0 212px;
  min-height: 124px;
  overflow: hidden;
  padding: 12px;
  border: 1px solid var(--line);
  border-radius: 18px;
  background: linear-gradient(155deg, color-mix(in srgb, var(--surface) 92%, var(--agent, var(--brand)) 8%), var(--surface));
  color: var(--ink);
  text-align: left;
  box-shadow: var(--shadow-card);
  scroll-snap-align: start;
  transition: transform .16s var(--ease), border-color .16s var(--ease);
}
.mission-card { border-color: var(--agent-line, var(--line)); }
.mission-card:active { transform: scale(.985); }
.mission-top { display: flex; align-items: center; gap: 6px; margin-bottom: 10px; }
.mission-status { color: var(--muted); font-size: 9px; font-weight: 650; letter-spacing: .04em; }
.mission-card b { display: block; max-width: 180px; font-size: 13.5px; letter-spacing: -.02em; line-height: 1.35; }
.mission-meta { display: flex; align-items: center; gap: 4px; margin-top: 5px; color: var(--faint); font-size: 9.5px; }
.mission-flow { position: absolute; left: 12px; right: 12px; bottom: 10px; height: 2px; overflow: hidden; border-radius: 99px; background: var(--surface-3); }
.mission-flow::after { content: ""; display: block; width: 46%; height: 100%; border-radius: inherit; background: linear-gradient(90deg, transparent, var(--agent, var(--brand)), var(--agent-2, var(--brand-2)), transparent); animation: mission-flow 2.4s var(--ease) infinite; }
@keyframes mission-flow { from { transform: translateX(-100%); } to { transform: translateX(260%); } }

.recent { padding-bottom: 8px; }
.session-group { margin-bottom: 9px; }
.group-label { padding: 2px 6px 6px; font-size: 9.5px; font-weight: 680; letter-spacing: .13em; color: var(--faint); text-transform: uppercase; }
.session-row { display: flex; align-items: center; gap: 10px; min-height: 62px; padding: 8px 6px 8px 8px; border: 1px solid transparent; border-radius: 15px; transition: background .14s var(--ease), border-color .14s var(--ease); }
.session-row:active { background: var(--surface); border-color: var(--line); }
.session-row + .session-row { margin-top: 1px; }
.session-icon { position: relative; width: 38px; height: 38px; flex: 0 0 38px; display: grid; place-items: center; border-radius: 12px; background: var(--surface-2); border: 1px solid var(--line); color: var(--muted); }
.session-icon { color: var(--agent, var(--muted)); border-color: color-mix(in srgb, var(--agent, var(--line)) 18%, var(--line)); }
.session-icon.active { background: var(--agent-soft, var(--brand-soft)); border-color: var(--agent-line, var(--brand-line)); color: var(--agent, var(--brand)); }
.session-ping { position: absolute; top: 5px; right: 5px; width: 6px; height: 6px; border-radius: 50%; background: var(--agent, var(--brand)); box-shadow: 0 0 0 3px color-mix(in srgb, var(--agent, var(--brand)) 18%, transparent); animation: pulse 1.8s infinite; }
.session-copy { flex: 1; min-width: 0; display: flex; flex-direction: column; gap: 2px; }
.session-copy b { font-size: 13.5px; font-weight: 620; letter-spacing: -.01em; color: var(--ink); }
.session-meta { display: flex; align-items: center; gap: 5px; min-width: 0; font-size: 10px; color: var(--faint); }
.session-meta .mono { max-width: 32%; }
.meta-dot { opacity: .55; }
.session-tail { display: flex; align-items: center; gap: 5px; flex: 0 0 auto; }
.session-badge { height: 18px; padding: 0 6px; display: inline-flex; align-items: center; border-radius: 5px; font-size: 9px; font-weight: 620; }
.session-badge.brand { background: var(--brand-soft); color: var(--brand); }
.session-badge.warn { background: var(--warn-soft); color: var(--warn); }
.session-badge.bad { background: var(--bad-soft); color: var(--bad); }
.row-more { width: 32px; height: 32px; display: grid; place-items: center; border: 0; border-radius: 9px; background: transparent; color: var(--faint); }
.row-more:active { background: var(--surface-3); color: var(--ink); }
.chats-bottom-space { height: 12px; }
.chats-empty { display: flex; flex-direction: column; align-items: center; text-align: center; padding: 34px 22px 46px; }
.empty-mark { width: 54px; height: 54px; display: grid; place-items: center; border-radius: 17px; background: var(--surface); border: 1px solid var(--line); color: var(--faint); margin-bottom: 12px; box-shadow: var(--shadow-card); }
.chats-empty b { font-size: 15px; letter-spacing: -.02em; }
.chats-empty p { margin: 5px 0 0; max-width: 260px; color: var(--muted); font-size: 11.5px; line-height: 1.6; }
.action-list { display: flex; flex-direction: column; gap: 2px; }
.action-list button { display: flex; align-items: center; gap: 12px; width: 100%; min-height: 48px; padding: 0 12px; border: 0; border-radius: 12px; background: transparent; color: var(--ink-2); font-size: 14px; text-align: left; }
.action-list button:active { background: var(--surface-2); }
.action-list button svg { color: var(--muted); }
.action-list button.danger { color: var(--bad); }
.action-list button.danger svg { color: var(--bad); }
@media (prefers-reduced-motion: reduce) {
  .mission-flow::after, .hero-live-dot, .session-ping { animation: none; }
}
</style>
