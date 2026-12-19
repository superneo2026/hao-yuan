<script setup>
import { computed, onBeforeUnmount, onMounted, ref } from 'vue'
import { useRouter } from 'vue-router'
import { selectSession, startNewTask, state, supervisorAct, toast } from '../stores/app'
import { api } from '../api/client'
import { kindLabel, sessionTitle, t } from '../i18n'
import Icon from '../components/Icon.vue'
import StatusPill from '../components/StatusPill.vue'

const router = useRouter()
const filter = ref('all')
const loading = ref(false)
let timer = null

const goal = ref('')
const planning = ref(false)
const plan = ref(null)
const reviewOpen = ref(false)
const review = ref(null)
const reviewing = ref('')
const ignoringAll = ref(false)

const snapshot = computed(() => state.supervisor || { summary: {}, items: [], alerts: [] })
const summary = computed(() => snapshot.value.summary || {})
const items = computed(() => {
  const all = snapshot.value.items || []
  if (filter.value === 'active') return all.filter((item) => ['running', 'queued', 'waiting_input'].includes(item.status))
  if (filter.value === 'alerts') return all.filter((item) => ['stale', 'error'].includes(item.health) && !item.acknowledged)
  if (filter.value === 'done') return all.filter((item) => item.status === 'done')
  return all
})

async function load() {
  loading.value = true
  try {
    state.supervisor = await (await import('../api/client')).api.supervisorOverview()
  } catch (error) {
    toast(error.message, 'bad')
  } finally {
    loading.value = false
  }
}

function open(item) {
  selectSession(item.id)
  router.push(`/s/${encodeURIComponent(item.id)}`)
}

async function newSession() {
  const session = await startNewTask()
  if (session) router.push(`/s/${encodeURIComponent(session.id)}`)
}

async function act(item, action) {
  await supervisorAct(item.id, action)
}

async function ignoreAllAlerts() {
  if (!snapshot.value.alerts?.length || ignoringAll.value) return
  ignoringAll.value = true
  try {
    await supervisorAct('*', 'ack')
  } finally {
    ignoringAll.value = false
  }
}

async function proposePlan() {
  const text = goal.value.trim()
  if (!text) {
    toast(t('console.dispatchNeed', {}, '请先输入任务内容'), 'warn')
    return
  }
  planning.value = true
  try {
    plan.value = await api.dispatchPlan({ goal: text })
  } catch (error) {
    toast(error.message, 'bad')
  } finally {
    planning.value = false
  }
}

async function startPlan() {
  const session = await startNewTask()
  if (session) router.push(`/s/${encodeURIComponent(session.id)}`)
}

async function openReview(item) {
  reviewing.value = item.id
  try {
    review.value = await api.reviewSession(item.id)
    reviewOpen.value = true
  } catch (error) {
    toast(error.message, 'bad')
  } finally {
    reviewing.value = ''
  }
}

async function applySuggestion(suggestion) {
  try {
    await api.applySuggestion({
      target: suggestion.target,
      name: suggestion.name,
      change: suggestion.change
    })
    toast(t('console.suggestionApplied', {}, '已应用到角色/团队'), 'good')
  } catch (error) {
    toast(error.message, 'bad')
  }
}

function percent(item) {
  return item.plan_total ? Math.round((item.plan_done / item.plan_total) * 100) : 0
}

onMounted(() => {
  load()
  timer = setInterval(load, 12000)
})
onBeforeUnmount(() => clearInterval(timer))
</script>

<template>
  <div class="page console-page">
    <header class="page-head">
      <div>
        <div class="page-kicker">{{ t('console.kicker') }}</div>
        <h1>{{ t('console.title') }}</h1>
        <p>{{ t('console.subtitle') }}</p>
      </div>
      <div class="row">
        <button class="btn" @click="load"><Icon name="refresh" :size="14" /> {{ t('common.refresh') }}</button>
        <button class="btn primary" @click="newSession"><Icon name="plus" :size="14" /> {{ t('console.newTask') }}</button>
      </div>
    </header>

    <section class="dispatch-card">
      <div class="dispatch-head">
        <span class="stat-icon"><Icon name="sparkles" :size="18" /></span>
        <div>
          <b>{{ t('console.dispatchTitle', {}, '让 AI 总管派活') }}</b>
          <p class="tiny muted">{{ t('console.dispatchHint', {}, '一句话描述任务，总管给出执行方案：角色/专家团、分工、预算与审批。') }}</p>
        </div>
      </div>
      <div class="dispatch-input">
        <input v-model="goal" :placeholder="t('console.dispatchPlaceholder', {}, '例如：调研 AI 角色市场并输出报告')" @keyup.enter="proposePlan" />
        <button class="btn primary" :disabled="planning" @click="proposePlan">
          <Icon name="sparkles" :size="14" /> {{ planning ? t('console.planning', {}, '规划中…') : t('console.dispatch', {}, '出方案') }}
        </button>
      </div>
      <div v-if="plan" class="plan-card">
        <div class="plan-row">
          <span class="tag">{{ plan.mode === 'team' ? t('console.planTeam', {}, '专家团') : t('console.planSingle', {}, '单角色') }}</span>
          <b>{{ plan.display_name || plan.team || plan.role }}</b>
          <span class="spacer" />
          <span class="tiny faint">{{ plan.budget.max_agents }} agents</span>
        </div>
        <p class="tiny muted">{{ plan.rationale }}</p>
        <div class="plan-actions">
          <button class="btn sm primary" @click="startPlan"><Icon name="play" :size="12" /> {{ t('console.planGo', {}, '新建任务开跑') }}</button>
          <button class="btn sm ghost" @click="plan = null">{{ t('console.planDismiss', {}, '收起') }}</button>
        </div>
      </div>
    </section>

    <div class="stat-grid">
      <div class="stat-card"><span class="stat-icon"><Icon name="activity" :size="18" /></span><div><b>{{ summary.total || 0 }}</b><span>{{ t('console.totalSessions') }}</span></div></div>
      <div class="stat-card"><span class="stat-icon" style="color: var(--brand-2)"><Icon name="zap" :size="18" /></span><div><b>{{ summary.active || 0 }}</b><span>{{ t('console.activeNow') }}</span></div></div>
      <div class="stat-card"><span class="stat-icon" style="color: var(--warn)"><Icon name="clock" :size="18" /></span><div><b>{{ summary.waiting || 0 }}</b><span>{{ t('console.waitingApproval') }}</span></div></div>
      <div class="stat-card"><span class="stat-icon" style="color: var(--bad)"><Icon name="alert" :size="18" /></span><div><b>{{ summary.alerts || 0 }}</b><span>{{ t('console.alerts') }}</span></div></div>
      <div class="stat-card"><span class="stat-icon" style="color: var(--good)"><Icon name="check" :size="18" /></span><div><b>{{ summary.done || 0 }}</b><span>{{ t('console.completed') }}</span></div></div>
    </div>

    <div v-if="snapshot.alerts?.length" class="alert-strip">
      <div class="alert-strip-head">
        <Icon name="alert" :size="15" style="color: var(--warn)" />
        <b>{{ t('console.alertsNeed', { n: snapshot.alerts.length }) }}</b>
        <span class="spacer" />
        <button class="btn sm" :disabled="ignoringAll" :title="t('console.dismissAll', {}, '一键忽略')" @click="ignoreAllAlerts">
          <Icon name="check" :size="12" /> {{ t('console.dismissAll', {}, '一键忽略') }}
        </button>
      </div>
      <div v-for="item in snapshot.alerts" :key="item.id" class="alert-row">
        <StatusPill :status="item.status" :health="item.health" />
        <span class="truncate" style="min-width: 0; flex: 1">{{ sessionTitle(item) }}</span>
        <span class="tiny muted truncate" style="max-width: 260px">{{ item.reason }}</span>
        <button class="btn sm" @click="open(item)">{{ t('console.open') }}</button>
        <button v-if="item.status === 'error'" class="btn sm" @click="act(item, 'resume')"><Icon name="refresh" :size="12" /> {{ t('common.resume') }}</button>
        <button v-else class="btn sm danger" @click="act(item, 'cancel')"><Icon name="square" :size="12" /> {{ t('common.stop') }}</button>
        <button class="btn sm" :title="t('console.dismissAlert')" @click="act(item, 'ack')"><Icon name="close" :size="12" /> {{ t('console.dismissAlert') }}</button>
      </div>
    </div>

    <div class="console-grid">
      <section>
        <div class="filter-row">
          <button v-for="option in ['all', 'active', 'alerts', 'done']" :key="option" class="filter-btn" :class="{ active: filter === option }" @click="filter = option">
            {{ t(`console.filter${option[0].toUpperCase()}${option.slice(1)}`) }}
          </button>
          <span class="spacer" />
          <span class="tiny faint">{{ snapshot.generated_at }}</span>
        </div>

        <div class="session-grid">
          <article v-for="item in items" :key="item.id" class="session-card" @click="open(item)">
            <div class="session-card-head">
              <StatusPill :status="item.status" :health="item.health" />
              <span class="badge">{{ kindLabel(item.kind) }}</span>
              <span class="spacer" />
              <span class="tiny faint">{{ item.updated_at?.slice(11, 16) }}</span>
            </div>
            <h3 class="truncate">{{ sessionTitle(item) }}</h3>
            <p class="session-question">{{ item.first_question || t('console.noUserMessage') }}</p>
            <div v-if="item.plan_total" class="mini-progress">
              <div class="mini-bar"><span :style="{ width: `${percent(item)}%` }" /></div>
              <span class="tiny faint">{{ item.plan_done }}/{{ item.plan_total }}</span>
            </div>
            <div class="session-card-foot">
              <span class="row" style="gap: 4px"><Icon name="database" :size="11" /> {{ (item.context_tokens / 1000).toFixed(1) }}k</span>
              <span v-if="item.skills_used?.length" class="row" style="gap: 4px"><Icon name="sparkles" :size="11" /> {{ item.skills_used.length }}</span>
              <span class="spacer" />
              <span v-if="item.health !== 'ok'" class="tiny" :style="{ color: item.health === 'stale' ? 'var(--warn)' : 'var(--bad)' }">{{ item.health }}</span>
              <button class="review-btn" :disabled="reviewing === item.id" :title="t('console.review', {}, '复盘')" @click.stop="openReview(item)">
                <Icon name="chart" :size="11" /> {{ t('console.review', {}, '复盘') }}
              </button>
              <Icon name="chevron-right" :size="13" style="color: var(--faint)" />
            </div>
          </article>
          <div v-if="!items.length" class="empty-card">
            <Icon name="activity" :size="22" />
            <b>{{ t('console.nothingHere') }}</b>
            <span>{{ t('console.nothingDesc') }}</span>
          </div>
        </div>
      </section>
    </div>

    <div v-if="reviewOpen && review" class="review-overlay" @click.self="reviewOpen = false">
      <div class="review-modal">
        <div class="dispatch-head">
          <span class="stat-icon"><Icon name="chart" :size="18" /></span>
          <div>
            <b>{{ t('console.reviewTitle', {}, '任务复盘') }}</b>
            <p class="tiny muted">{{ review.title }}</p>
          </div>
          <span class="spacer" />
          <button class="btn sm ghost" @click="reviewOpen = false">{{ t('common.close', {}, '关闭') }}</button>
        </div>
        <div class="review-metrics">
          <span class="tag">status: {{ review.outcome }}</span>
          <span class="tag">plan: {{ review.metrics.plan_done }}/{{ review.metrics.plan_total }}</span>
          <span class="tag">tokens: {{ review.metrics.tokens }}</span>
          <span class="tag">msgs: {{ review.metrics.messages }}</span>
          <span class="tag">{{ review.metrics.duration_sec }}s</span>
        </div>
        <template v-if="review.issues.length">
          <div class="detail-section-title">{{ t('console.reviewIssues', {}, '问题') }}</div>
          <p v-for="issue in review.issues" :key="issue" class="tiny muted">{{ issue }}</p>
        </template>
        <template v-if="review.suggestions.length">
          <div class="detail-section-title">{{ t('console.reviewSuggestions', {}, '建议') }}</div>
          <div v-for="(suggestion, index) in review.suggestions" :key="index" class="suggestion-row">
            <div><b>{{ suggestion.name }}</b> · <span class="tiny muted">{{ suggestion.reason }}</span></div>
            <button class="btn sm" @click="applySuggestion(suggestion)">{{ t('console.apply', {}, '采纳') }}</button>
          </div>
        </template>
        <p v-if="!review.issues.length && !review.suggestions.length" class="tiny muted">{{ t('console.reviewClean', {}, '暂无明显问题，继续保持。') }}</p>
      </div>
    </div>
  </div>
</template>

<style scoped>
.stat-grid { display: grid; grid-template-columns: repeat(5, 1fr); gap: 10px; margin-bottom: 20px; }
.stat-card { display: flex; gap: 11px; align-items: center; padding: 15px; background: var(--surface); border: 1px solid var(--line); border-radius: 14px; box-shadow: var(--shadow-card); }
.stat-icon { width: 36px; height: 36px; border-radius: 10px; background: var(--surface-2); display: grid; place-items: center; color: var(--brand); flex: 0 0 36px; }
.stat-card b { display: block; font-size: 22px; letter-spacing: -.03em; line-height: 1.1; }
.stat-card span { color: var(--muted); font-size: 11px; }
.alert-strip { border: 1px solid color-mix(in srgb, var(--warn) 32%, var(--line)); background: var(--warn-soft); border-radius: 14px; padding: 12px 14px; margin-bottom: 20px; }
.alert-strip-head { display: flex; align-items: center; gap: 7px; font-size: 12.5px; margin-bottom: 8px; }
.alert-row { display: flex; align-items: center; gap: 9px; padding: 7px 0; border-top: 1px solid color-mix(in srgb, var(--warn) 18%, transparent); font-size: 12px; }
.console-grid { display: grid; grid-template-columns: minmax(0, 1fr); gap: 20px; align-items: start; }
.filter-row { display: flex; align-items: center; gap: 5px; margin-bottom: 11px; }
.filter-btn { height: 29px; padding: 0 11px; border-radius: 8px; border: 1px solid transparent; background: transparent; color: var(--muted); font-size: 12px; }
.filter-btn:hover { color: var(--ink); }
.filter-btn.active { background: var(--brand-soft); border-color: var(--brand-line); color: var(--brand); }
.session-grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(290px, 1fr)); gap: 11px; }
.session-card { padding: 14px; background: var(--surface); border: 1px solid var(--line); border-radius: 14px; cursor: pointer; transition: all .16s var(--ease); }
.session-card:hover { border-color: var(--brand-line); transform: translateY(-2px); box-shadow: var(--shadow-card); }
.session-card-head { display: flex; align-items: center; gap: 6px; }
.session-card-head .badge { height: 18px; font-size: 9.5px; padding: 0 6px; }
.session-card h3 { margin: 9px 0 4px; font-size: 13.5px; letter-spacing: -.01em; }
.session-question { margin: 0; color: var(--muted); font-size: 11.5px; line-height: 1.5; min-height: 34px; display: -webkit-box; -webkit-line-clamp: 2; -webkit-box-orient: vertical; overflow: hidden; }
.mini-progress { display: flex; align-items: center; gap: 7px; margin-top: 9px; }
.mini-bar { flex: 1; height: 4px; border-radius: 99px; background: var(--surface-3); overflow: hidden; }
.mini-bar span { display: block; height: 100%; background: linear-gradient(90deg, var(--brand), var(--brand-2)); }
.session-card-foot { display: flex; align-items: center; gap: 9px; margin-top: 11px; padding-top: 9px; border-top: 1px solid var(--line); color: var(--faint); font-size: 10.5px; }
.empty-card { grid-column: 1 / -1; display: flex; flex-direction: column; align-items: center; gap: 6px; padding: 40px; border: 1px dashed var(--line); border-radius: 14px; color: var(--muted); font-size: 12px; }
.empty-card b { color: var(--ink-2); }
.dispatch-card { display: flex; flex-direction: column; gap: 10px; padding: 16px; margin-bottom: 18px; border: 1px solid var(--line); border-radius: 16px; background: linear-gradient(180deg, var(--brand-soft, transparent), transparent 70%), var(--surface); box-shadow: var(--shadow-card); }
.dispatch-head { display: flex; gap: 11px; align-items: center; }
.dispatch-head b { font-size: 14px; }
.dispatch-head p { margin: 2px 0 0; }
.dispatch-input { display: flex; gap: 8px; }
.dispatch-input input { flex: 1; min-width: 0; background: var(--surface-2); border: 1px solid var(--line); color: var(--ink); padding: 10px 12px; border-radius: 9px; font-size: 13px; font-family: inherit; }
.dispatch-input input:focus { outline: none; border-color: var(--brand); box-shadow: 0 0 0 3px var(--brand-soft); }
.plan-card { border: 1px solid var(--brand-line); background: var(--brand-soft); border-radius: 12px; padding: 12px; display: flex; flex-direction: column; gap: 6px; }
.plan-row { display: flex; align-items: center; gap: 8px; }
.plan-row b { font-size: 13px; }
.plan-actions { display: flex; gap: 8px; }
.review-btn { display: inline-flex; align-items: center; gap: 3px; border: 1px solid var(--line); background: var(--surface-2); color: var(--muted); border-radius: 7px; padding: 2px 7px; font-size: 10px; cursor: pointer; }
.review-btn:hover:not(:disabled) { color: var(--brand); border-color: var(--brand-line); }
.review-overlay { position: fixed; inset: 0; z-index: 80; display: grid; place-items: center; padding: 16px; background: rgba(0,0,0,.55); backdrop-filter: blur(3px); }
.review-modal { width: min(560px, 100%); max-height: 88vh; overflow: auto; display: flex; flex-direction: column; gap: 10px; padding: 18px 20px; background: var(--surface); border: 1px solid var(--line); border-radius: 18px; box-shadow: var(--shadow-soft); }
.review-metrics { display: flex; flex-wrap: wrap; gap: 6px; }
.suggestion-row { display: flex; align-items: center; justify-content: space-between; gap: 10px; padding: 8px 10px; border: 1px solid var(--line); border-radius: 10px; background: var(--surface-2); font-size: 12px; }
.detail-section-title { font-size: 12px; font-weight: 650; color: var(--muted); text-transform: uppercase; letter-spacing: .04em; margin-top: 4px; }
@media (max-width: 1100px) {
  .stat-grid { grid-template-columns: repeat(3, 1fr); }
}
@media (max-width: 640px) {
  .stat-grid { grid-template-columns: 1fr 1fr; }
}
</style>
